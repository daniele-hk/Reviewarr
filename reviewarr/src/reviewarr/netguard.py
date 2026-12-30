"""Every outgoing HTTP request of Reviewarr (feeds, articles, pictures, ntfy, integrations, public services).

- Only http and https, redirects included.
- The host is resolved once and checked when the connection opens; the connection then goes to that same checked
  address (the name is kept for the Host header and the HTTPS certificate). So a name that answers with a public address
  at the check and with a local one a moment later (DNS rebinding) cannot reach the local network.
- Only global addresses (ipaddress.is_global): no loopback, private, link-local, carrier-grade NAT / Tailscale
  (100.64.0.0/10), multicast or reserved ones. The only exceptions are the exact origins (host AND port) an admin chose
  on purpose: the integrations in Settings, an admin's local feed or ntfy server (allow_local = a set of origins).
- Every answer is read with a maximum size (max_bytes) and every connection has a timeout.
- Libraries that open their own connections (Apprise) run inside `guarded()`: the same checks when each connection opens.
"""
import contextlib
import contextvars
import http.client
import io
import ipaddress
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_MAX = 32 * 1024 * 1024
ERROR_MAX = 64 * 1024   # of the page that comes with an error code


class NetError(ValueError):
    pass


def origin(url):
    """(host, port) of an http(s) address, lower case; None when it is not one."""
    try:
        u = urllib.parse.urlparse((url or "").strip())
        if u.scheme not in ("http", "https") or not u.hostname:
            return None
        return (u.hostname.lower(), u.port or (443 if u.scheme == "https" else 80))
    except ValueError:
        return None


def _addresses(host):
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise NetError("The address cannot be found") from None
    out = []
    for info in infos:
        try:
            out.append((info[0], ipaddress.ip_address(info[4][0].split("%")[0])))
        except ValueError:
            continue
    if not out:
        raise NetError("The address cannot be found")
    return out


# IPv6 forms that carry an IPv4 address inside: a NAT64 gateway, a 6to4 or Teredo relay or an old IPv4-compatible
# address may lead to that IPv4 (audit 0.7.0). The embedded IPv4 must be public too; the local-use NAT64 prefix, 6to4 and
# Teredo are refused.
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_NAT64_LOCAL = ipaddress.ip_network("64:ff9b:1::/48")
_V4COMPAT = ipaddress.ip_network("::/96")
_V4TRANSLATED = ipaddress.ip_network("::ffff:0:0:0/96")   # SIIT: ::ffff:0:a00:1 is 10.0.0.1 (audit 0.8.0)
_NOT_GLOBAL = (ipaddress.ip_network("fec0::/10"), ipaddress.ip_network("5f00::/16"))   # old site-local, SRv6 SIDs


def _embedded_v4(ip):
    if ip.ipv4_mapped:
        return ip.ipv4_mapped
    if ip in _NAT64 or ip in _V4COMPAT or ip in _V4TRANSLATED:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return None


def is_public(ip):
    if isinstance(ip, ipaddress.IPv6Address):
        if ip in _NAT64_LOCAL or ip.sixtofour or ip.teredo:   # relays: refused as before, whatever they carry
            return False
        if any(ip in n for n in _NOT_GLOBAL):
            return False
        v4 = _embedded_v4(ip)
        if v4 is not None:
            return v4.is_global and not v4.is_multicast and not v4.is_unspecified
    return ip.is_global and not ip.is_multicast


def _own_networks():
    """The IPv6 networks this machine is on (Linux): their addresses are global, but they are the devices of the house."""
    out = []
    try:
        with open("/proc/net/if_inet6", encoding="ascii") as f:
            for line in f:
                raw, _n, bits, scope = line.split()[:4]
                if scope == "00":   # global
                    out.append(ipaddress.ip_network("%s/%d" % (ipaddress.IPv6Address(int(raw, 16)), min(64, int(bits, 16))), strict=False))
    except (OSError, ValueError):
        pass
    return out


# Cloudflare's published addresses: a Reviewarr opened through it shares them with a good part of the internet
_SHARED = [ipaddress.ip_network(n) for n in (
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "141.101.64.0/18", "108.162.192.0/18", "190.93.240.0/20",
    "188.114.96.0/20", "197.234.240.0/22", "198.41.128.0/17", "162.158.0.0/15", "104.16.0.0/13", "104.24.0.0/14", "172.64.0.0/13",
    "131.0.72.0/22", "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32", "2405:b500::/32", "2405:8100::/32", "2a06:98c0::/29", "2c0f:f248::/32")]
_own = {"at": 0.0, "name": "", "nets": [], "ips": set(), "state": ""}   # state: "" known, "missing" no address written, "shared" a proxy's, "error"
OWN_AGAIN, OWN_RETRY = 3600, 60
own_allowed = contextvars.ContextVar("netguard_own_allowed", default=False)   # a notification server at home, by its public name


def is_own(ip):
    """0.9.8: an address of this house that counts as public: the IPv6 of its devices, and the address people open Reviewarr
    at from outside (Settings › Users): from inside, the router may answer there with pages it never shows to the internet."""
    _read_own()
    same = {ip, _plain(ip)}
    return bool(same & _own["ips"]) or any(i.version == n.version and i in n for n in _own["nets"] for i in same)


def _plain(ip):
    """The IPv4 an IPv6 form carries (::ffff:8.8.4.4 is 8.8.4.4), else the address itself."""
    return (_embedded_v4(ip) if isinstance(ip, ipaddress.IPv6Address) else None) or ip


def _read_own():
    from .settings import load_settings
    name = (origin(load_settings()["share"]["address"]) or ("",))[0]
    if time.monotonic() - _own["at"] <= OWN_AGAIN and _own["at"] and name == _own["name"]:
        return
    at, state = time.monotonic(), "" if name else "missing"
    try:
        found = {_plain(a) for _f, a in _addresses(name)} if name else set()
        ips = {a for a in found if not any(a.version == n.version and a in n for n in _SHARED)}
        if found and not ips:
            state = "shared"
    except NetError:   # the names do not answer now: the addresses of before stay, and it is asked again soon
        ips, state, at = (_own["ips"] if name == _own["name"] else set()), "error", at - OWN_AGAIN + OWN_RETRY
    _own.update(at=at, name=name, nets=_own_networks(), ips=ips, state=state)


def own_state():
    """Whether the address of this house on the internet is known: "" yes, else why not (see _own)."""
    _read_own()
    return "" if _own["ips"] else _own["state"]


def elsewhere(new, old):
    """A key saved for the address old would go to another place at new: another host or port, or no longer encrypted."""
    return origin(new) != origin(old) or (str(old or "").strip().lower().startswith("https:") and str(new or "").strip().lower().startswith("http:"))


def _local_ok(host, port, allow_local):
    """Only exact (host, port) pairs chosen by an admin may be on the local network."""
    if not allow_local:
        return False
    return ((host or "").lower(), port) in {(h.lower(), p) for h, p in allow_local}


def is_link_local(ip):
    """169.254.0.0/16 and fe80::/10, also inside an IPv6 form that carries an IPv4 (::ffff:169.254.169.254)."""
    if isinstance(ip, ipaddress.IPv6Address):
        if ip in _NAT64_LOCAL or ip.sixtofour or ip.teredo:   # relays: whatever they carry, no home server lives there
            return True
        v4 = _embedded_v4(ip)
        if v4 is not None:
            return v4.is_link_local
    return ip.is_link_local


LINK_LOCAL_MSG = "Link-local addresses (169.254.x.x, fe80::) cannot be used, not even by an admin"


OWN_MSG = "Only public internet addresses: this one is of the network Reviewarr is on"


def vetted(host, port, allow_local=None):
    """(family, address) to connect to: every address of the host must be public, unless (host, port) is allowed.
    Link-local addresses never: no home server lives there, only things like a cloud's metadata service (0.8.13).
    The local network and loopback chosen by an admin stay allowed."""
    addrs = _addresses(host)
    if any(is_link_local(ip) for _, ip in addrs):
        raise NetError(LINK_LOCAL_MSG)
    if not _local_ok(host, port, allow_local) and not all(is_public(ip) for _, ip in addrs):
        raise NetError("Only public internet addresses: the local network is not allowed")
    if not _local_ok(host, port, allow_local) and not own_allowed.get() and any(is_own(ip) for _, ip in addrs):
        raise NetError(OWN_MSG)
    v4 = [a for a in addrs if a[1].version == 4]   # IPv4 first (as the rest of the app)
    return (v4 or addrs)[0]


def check_url(url, allow_local=None):
    url = (url or "").strip()
    if len(url) > 2000:
        raise NetError("The address is too long")
    at = origin(url)   # None too for a port that is no port, an IPv6 address that is none
    u = urllib.parse.urlparse(url) if at else None
    if not at or u.username or u.password:
        raise NetError("Use an http:// or https:// address")
    vetted(*at, allow_local)
    return url


def connect(host, port, timeout, allow_local=None):
    """A TCP connection to the checked address of host (also used for email: SMTP is not HTTP)."""
    fam, ip = vetted(host, port, allow_local)
    sock = socket.socket(fam, socket.SOCK_STREAM)
    sock.settimeout(timeout if isinstance(timeout, (int, float)) else 20)
    try:
        sock.connect((str(ip), port))
    except OSError:
        sock.close()
        raise
    return sock


def _connect(conn, allow_local):
    return connect(conn.host, conn.port, conn.timeout, allow_local)


_SAFE_HEADERS = {"user-agent", "accept", "accept-language"}


def _site(url):
    u = urllib.parse.urlparse(url)
    return (u.scheme, (u.hostname or "").lower(), u.port or (443 if u.scheme == "https" else 80))


class Deadline:
    """0.9.8: a time limit on a whole exchange with another server, whatever it sends meanwhile (the timeout of a
    connection is per read: one byte every few seconds went on for ever). When it is over every connection added is cut,
    the encrypted ones too."""

    def __init__(self, total):
        self.late, self._socks, self._lock = False, [], threading.Lock()
        self._timer = threading.Timer(total or 0, self._cut)
        self._timer.daemon = True
        if total is not None:
            self._timer.start()

    def _cut(self):
        with self._lock:
            self.late = True
            for sk in self._socks:
                try:
                    sk.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def add(self, sock):
        with self._lock:
            if not self.late:
                self._socks.append(sock)
                return sock
        sock.close()
        raise NetError("The answer is too slow")

    def wrap(self, context, sock, host):
        """sock encrypted. Python moves the connection into a new object: that one is added, and before the handshake,
        which can be slow as well."""
        return self.shake(context.wrap_socket(sock, server_hostname=host, do_handshake_on_connect=False))

    def shake(self, tls):
        self.add(tls)
        try:
            tls.do_handshake()
        except BaseException:
            tls.close()
            raise
        return tls

    def cancel(self):
        self._timer.cancel()
        with self._lock:
            self._socks = []

    def end(self):
        """Everything still open is cut now, and closed."""
        self._timer.cancel()
        self._cut()
        with self._lock:
            for sk in self._socks:
                sk.close()
            self._socks = []


def _opener(allow_local, limit=None):
    """limit: the Deadline every connection of the request belongs to (none: no time limit)."""
    limit = limit or Deadline(None)

    class PinnedHTTP(http.client.HTTPConnection):
        def connect(self):
            self.sock = limit.add(_connect(self, allow_local))

    class PinnedHTTPS(http.client.HTTPSConnection):
        def connect(self):
            self.sock = limit.wrap(self._context, limit.add(_connect(self, allow_local)), self.host)

    class HTTPHandler(urllib.request.HTTPHandler):
        def http_open(self, req):
            return self.do_open(PinnedHTTP, req)

    class HTTPSHandler(urllib.request.HTTPSHandler):
        def https_open(self, req):
            return self.do_open(PinnedHTTPS, req, context=self._context)

    class Redirects(urllib.request.HTTPRedirectHandler):
        max_redirections = 5

        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if urllib.parse.urlparse(newurl).scheme not in ("http", "https"):
                raise NetError("Redirected to an address that is not http(s)")
            new = super().redirect_request(req, fp, code, msg, headers, newurl)
            if new is not None and _site(req.full_url) != _site(new.full_url):
                # another site, or https to http: keys and tokens in the headers (X-Api-Key, X-Plex-Token,
                # Authorization...) stay behind; only the harmless ones go on (audit 0.7.0)
                new.headers = {k: v for k, v in new.headers.items() if k.lower() in _SAFE_HEADERS}
                new.unredirected_hdrs = {}
                if own_allowed.get():   # only the server that was chosen may be at home, not where it sends to (the caller puts it back)
                    own_allowed.set(False)
            if new is not None and fp is not None:
                fp.close()   # urllib would read the whole body of the 3xx answer, with no size limit (audit 0.8.0)
            return new

    o = urllib.request.OpenerDirector()
    for h in (urllib.request.UnknownHandler(), HTTPHandler(), HTTPSHandler(), urllib.request.HTTPDefaultErrorHandler(),
              Redirects(), urllib.request.HTTPErrorProcessor()):
        o.add_handler(h)
    return o


class Limited:
    """The answer, read at most max_bytes: read() and read(n) both stop there (an answer that is too big is an error).
    The whole answer must also arrive within `total` seconds: a server sending one byte at a time can no longer hold a
    thread for hours (the timeout of the connection is per read; audit 0.7.0)."""

    def __init__(self, resp, max_bytes, total=120, limit=None):
        self._r, self._left, self._max = resp, max_bytes, max_bytes
        self._until, self._limit = time.monotonic() + total, limit

    def _late(self):
        return time.monotonic() > self._until or bool(self._limit and self._limit.late)

    def read(self, n=-1):
        want = self._left + 1 if n is None or n < 0 or n > self._left else n
        part = getattr(self._r, "read1", None) or self._r.read   # read1: what has arrived, one network read at a time
        out = bytearray()
        while len(out) < want:
            if self._late():
                raise NetError("The answer is too slow")
            try:
                chunk = part(min(64 * 1024, want - len(out)))
            except Exception:
                if self._late():
                    raise NetError("The answer is too slow") from None
                raise
            if not chunk:
                if self._late():   # cut by the deadline: that looks like the end of the answer
                    raise NetError("The answer is too slow")
                break
            out += chunk
        if len(out) > self._left:
            raise NetError("The answer is too large")
        self._left -= len(out)
        return bytes(out)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def close(self):
        if self._limit:
            self._limit.cancel()
        self._r.close()

    def __getattr__(self, name):   # headers, status, getcode(), geturl()...
        return getattr(self._r, name)


def open_url(url, headers=None, timeout=20, allow_local=None, data=None, method=None, max_bytes=DEFAULT_MAX, total=120):
    """Opens url (a string or a urllib Request) with the checks above; each redirect is checked again when its
    connection opens. allow_local: None, or a set of exact (host, port) origins an admin chose."""
    waits()
    if isinstance(url, urllib.request.Request):
        req = url
        check_url(req.full_url, allow_local)
    else:
        check_url(url, allow_local)
        req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    # the deadline counts from now: connecting, the headers and every redirect too, not only the body (audit 0.8.0).
    # A server that drips its headers one byte at a time has its connection cut when the time is up.
    # It goes on until the answer is closed (Limited).
    start, limit = time.monotonic(), Deadline(total)
    try:
        resp = _opener(allow_local, limit).open(req, timeout=timeout)   # nosec B310 (http/https only, checked above)
    except urllib.error.HTTPError as e:   # the page of an error is read here, a little of it and in the same time
        try:
            with Limited(e, ERROR_MAX, max(0.1, total - (time.monotonic() - start)), limit) as r:
                said = r.read(ERROR_MAX)
        except Exception:  # noqa: BLE001  only the code matters then
            said = b""
        raise urllib.error.HTTPError(e.url, e.code, e.msg, e.headers, io.BytesIO(said)) from None
    except Exception:
        limit.cancel()
        if limit.late:
            raise NetError("The answer is too slow") from None
        raise
    if limit.late:   # cut while the headers came in: on Linux that looks like a short, complete answer
        resp.close()
        raise NetError("The answer is too slow")
    return Limited(resp, max_bytes, max(0.1, total - (time.monotonic() - start)), limit)


# --------------------------------------------------------------------------
# Waiting for another site inside a web request: a few at a time (0.8.13, hardening)
# --------------------------------------------------------------------------
# gunicorn runs 12 threads. A request that waits for a slow site (a feed, an article, a picture, an AI provider, a
# notification server) holds one of them until the site answers or its deadline passes. Without a cap a single user
# could keep all 12 busy and Reviewarr would stop answering everyone. With it, at most LANE_MAX threads wait at once
# (LANE_PER_USER of them for one user); the next request is refused at once instead of waiting.
# 0.9.8: the place is taken where the outgoing request starts (open_url), so no route can forget it: app.py gives each web
# request a Ticket, and the first request to another site takes the place, kept until the answer to the browser is ready.
# Pictures have places of their own, or a page full of covers would refuse everything else. The page asks again by itself
# when it was refused (429 with Retry-After: app.js, imgretry.js).
LANE_MAX, LANE_PER_USER = 6, 3
PICS_MAX, PICS_PER_USER = 5, 4
_lane = {"all": 0, "who": {}}
_pics = {"all": 0, "who": {}}
_lane_lock = threading.Lock()


class Busy(BaseException):
    """Every place for requests that wait for other sites is taken (for everybody, or for this user). Not an Exception on
    purpose: "the site did not answer" (`except Exception`, often remembered for hours) must never swallow it.
    With words of its own (Busy("...")) the page shows them instead of asking again by itself."""


class lane:   # noqa: N801  used as `with netguard.lane(who):`
    def __init__(self, who, pictures=False, refuse=True):
        self.who, self.refuse = str(who or "?"), refuse
        self.of, self.most = (_pics, (PICS_MAX, PICS_PER_USER)) if pictures else (_lane, (LANE_MAX, LANE_PER_USER))

    def __enter__(self):
        with _lane_lock:
            mine = self.of["who"].get(self.who, 0)
            if self.refuse and (self.of["all"] >= self.most[0] or mine >= self.most[1]):
                raise Busy()
            self.of["all"] += 1
            self.of["who"][self.who] = mine + 1
        return self

    def __exit__(self, *exc):
        with _lane_lock:
            self.of["all"] = max(0, self.of["all"] - 1)
            left = self.of["who"].get(self.who, 1) - 1
            if left > 0:
                self.of["who"][self.who] = left
            else:
                self.of["who"].pop(self.who, None)
        return False


class Ticket:
    """The place of one web request. who: a function, asked only when a place is needed. refuse=False (a request that
    changes something, and may have changed it already): counted, never refused half way; the ones that go out by nature
    are refused before they start (auth.outbound)."""

    def __init__(self, who, pictures=False, refuse=True):
        self.who, self.pictures, self.refuse, self.held, self.inside = who, pictures, refuse, None, 0

    def take(self):
        if self.held or self.inside:
            return
        place = lane(self.who(), self.pictures, self.refuse)
        place.__enter__()
        self.held = place

    def close(self):
        place, self.held = self.held, None
        if place:
            place.__exit__()


_ticket = contextvars.ContextVar("netguard_ticket", default=None)


def ticket():
    """The Ticket of the web request being answered; None in a job of the background."""
    return _ticket.get()


def set_ticket(t):
    old = _ticket.get()
    if old:
        old.close()
    _ticket.set(t)


class kept_only:   # noqa: N801  used as `with netguard.kept_only() as k:`
    """Inside it no other site is asked: what would ask one raises Busy, and the caches answer with what they have,
    however old (k.stale says it was)."""

    def __init__(self):
        self.stale = False

    def __enter__(self):
        self._token = _kept.set(self)
        return self

    def __exit__(self, *exc):
        _kept.reset(self._token)
        return False


_kept = contextvars.ContextVar("netguard_kept", default=None)


def kept():
    """The kept_only of now, or None."""
    return _kept.get()


def waits():
    """Said before the work is given to other threads (a pool), and before standing in line for a lock held while a site is
    asked: the request of the browser waits all the same, so it takes its place first."""
    if _kept.get():
        raise Busy()
    t = _ticket.get()
    if t:
        t.take()


# --------------------------------------------------------------------------
# Libraries that open their own connections: Apprise (0.8.13, hardening)
# --------------------------------------------------------------------------
# Apprise sends with requests (urllib3) and smtplib, not with open_url, so before 0.8.13 an admin's Apprise address went
# around every check above. Inside `with netguard.guarded(hosts):` each new TCP connection opened by that code, and by
# the worker threads Apprise starts with a copy of the context, goes through vetted() like the rest of Reviewarr: only
# public addresses, except the hosts written in the address by an admin (hosts: {host: set of ports, None = the port the
# service picks}). A redirect, a server named elsewhere in the address (mailto's smtp=) or a name that changes its answer
# is checked when its connection opens. Proxies from the environment are not used there (Reviewarr never uses them, and a
# proxy would hide the real destination from the check). Outside guarded() nothing changes.
_guard = contextvars.ContextVar("netguard_guard", default=None)
_patched = {"done": False}
_patch_lock = threading.Lock()


class Refused(OSError):
    """A connection refused by guarded(): an OSError, so a library reports it like any connection that failed."""


ANSWER_MAX = 1024 * 1024   # of a notification service: it is only looked at for an error
SEND_TOTAL = 120           # seconds for the whole message, whatever the service sends meanwhile


def _norm_host(host):
    return str(host or "").strip().strip("[]").lower()


def _guarded_connect(address, timeout, g):
    host, port = address[0], int(address[1])
    ports = g["hosts"].get(_norm_host(host))
    allow = {(host, port)} if ports is not None and (None in ports or port in ports) else None
    try:
        sock = connect(host, port, timeout, allow)
    except NetError as e:
        if "cannot be found" in str(e):
            raise socket.gaierror(socket.EAI_NONAME, str(e)) from None
        g["refused"] += 1
        raise Refused(str(e)) from None
    try:
        g["limit"].add(sock.dup())   # the same connection under another number: it is cut also once the library made it encrypted
    except NetError as e:   # the time is over already
        sock.close()
        raise OSError(str(e)) from None
    return sock


def _install():
    """Puts the checks in front of the two ways Apprise opens connections, once. They act only inside guarded()."""
    with _patch_lock:
        if _patched["done"]:
            return
        import requests.sessions
        import requests.utils
        import urllib3.util.connection as u3c
        orig_socket, orig_u3 = socket.create_connection, u3c.create_connection

        def socket_create_connection(address, *args, **kwargs):   # smtplib (Apprise's mailto)
            g = _guard.get()
            if g is None:
                return orig_socket(address, *args, **kwargs)
            return _guarded_connect(address, args[0] if args else kwargs.get("timeout"), g)

        def u3_create_connection(address, *args, **kwargs):   # requests / urllib3 (every HTTP service)
            g = _guard.get()
            if g is None:
                return orig_u3(address, *args, **kwargs)
            sock = _guarded_connect(address, args[0] if args else kwargs.get("timeout"), g)
            for opt in (args[2] if len(args) > 2 else kwargs.get("socket_options")) or ():
                sock.setsockopt(*opt)
            return sock

        import requests.adapters
        orig_send = requests.adapters.HTTPAdapter.send

        def send(self, request, *args, **kwargs):   # the library reads the whole answer, whatever its size: read here, a little of it
            resp = orig_send(self, request, *args, **kwargs)
            if _guard.get() is None:
                return resp
            said = bytearray()
            for part in resp.iter_content(16 * 1024):
                said += part
                if len(said) > ANSWER_MAX:
                    resp.close()
                    raise requests.exceptions.ConnectionError("The answer is too large")
            resp._content, resp._content_consumed = bytes(said), True
            return resp

        def without_proxies(orig):
            def get_environ_proxies(*args, **kwargs):
                return {} if _guard.get() is not None else orig(*args, **kwargs)
            return get_environ_proxies

        socket.create_connection = socket_create_connection
        u3c.create_connection = u3_create_connection
        requests.adapters.HTTPAdapter.send = send
        requests.sessions.get_environ_proxies = without_proxies(requests.sessions.get_environ_proxies)
        requests.utils.get_environ_proxies = without_proxies(requests.utils.get_environ_proxies)
        _patched["done"] = True


@contextlib.contextmanager
def guarded(hosts=None):
    """Runs a library that opens its own connections with the checks above. hosts: {host: set of ports or {None}}
    that may be on the local network (an admin's own servers); empty: everything must be public. Yields a dict whose
    "refused" counts the connections that were stopped."""
    _install()
    g = {"hosts": {_norm_host(h): set(p) for h, p in (hosts or {}).items() if _norm_host(h)}, "refused": 0, "limit": Deadline(SEND_TOTAL)}
    token = _guard.set(g)
    try:
        yield g
    finally:
        _guard.reset(token)
        g["limit"].end()   # also a sender the library stopped waiting for: its thread ends too
