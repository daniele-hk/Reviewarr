"""Users, roles, sign-in, sessions, CSRF protection and two-factor authentication (TOTP).

Security model (0.6.0, after the audit of 0.5.12):
- Sign-in is always required. With no user yet, the first admin can be created only in the first 15 minutes after
  the app starts and only from a home address name, or with the one-time setup code written to the container log (so
  whoever finds a forgotten install on the network cannot claim it). Everything else stays closed until then.
- Sessions live on the server: the cookie only carries a random id whose hash is in the database; signing out,
  changing the password or the two-factor settings really ends them.
- Failed attempts slow down the pair (address, account), so nobody can lock someone else out; every endpoint that
  checks a secret is limited. Behind a reverse proxy the client address is read from X-Forwarded-For only when the
  proxy is declared in TRUSTED_PROXIES.
- 0.6.1: a browser that signed in successfully becomes a "known device" (OWASP device cookie): it has its own counter
  and is never slowed down by others (same address, NAT, untrusted proxy). Unknown devices share a limit per account,
  so many addresses cannot multiply the guesses. The "waiting for the 2FA code" state lives on the server.
  With data already in the database (after a reset), the first admin needs the setup code: no 15-minute window.
- 0.6.2: the cookie carries only random ids (sid, CSRF token, 2FA ticket); "last seen" and the TOTP secret being set
  up stay on the server. Known devices are revoked with the sessions. The setup code (80 bits) is only in memory and
  in the container log, never in the data folder. Counters in memory are bounded.
"""
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import sqlite3
import struct
import threading
import time
from functools import wraps

from flask import Blueprint, g, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from .db import adopt_orphans, db
from .logs import log
from .secretbox import decrypt, encrypt, for_mfa
from .util import DATA, json_body, now

bp = Blueprint("auth", __name__)

USERNAME_RE = re.compile(r"[A-Za-z0-9_.-]{3,32}")
MIN_PASSWORD = 8
_DUMMY_HASH = generate_password_hash("not-a-real-password")
OPEN_API = {"/api/auth/status", "/api/auth/login", "/api/auth/logout", "/api/auth/mfa", "/api/version",
            "/api/auth/invite", "/api/auth/invite/check"}   # 0.8.10: an invite link (invites.py), throttled
ISSUER = "Reviewarr"
SESSION_DAYS = 30

STARTED, BOOT = time.time(), time.monotonic()   # two clocks: the one of the server may be set back while the app runs
SETUP_WINDOW = 15 * 60
OLD_SETUP_PATH = os.path.join(DATA, "setup-code.txt")   # written by 0.6.0 / 0.6.1: removed at start
_setup = {"code": None}


def password_problem(pw, user=""):
    """None when the password is acceptable, otherwise what is missing."""
    pw = pw or ""
    if len(pw) < MIN_PASSWORD:
        return "Password must be at least %d characters" % MIN_PASSWORD
    if len(pw) > 256:
        return "Password is too long"
    if not re.search(r"\d", pw):
        return "Password must contain at least one number"
    if not re.search(r"[^A-Za-z0-9]", pw):
        return "Password must contain at least one special character (for example ! ? # @)"
    bare = _bare(pw)
    if bare in COMMON or (user and bare == _bare(user)):
        return "This password is too easy to guess: choose another one"
    return None


# the words most used as a password, whatever number and sign they are dressed with (P@ssw0rd1!, Welcome2026!)
COMMON = frozenset("""password passwort passwords passw mypassword newpassword qwerty qwertyuiop azerty asdf asdfgh asdfghjkl zxcvbn zxcvbnm welcome
 welcomeback letmein admin administrator administrador root user guest test testing login changeme change default secret master iloveyou monkey dragon
 football baseball basketball superman batman princess sunshine shadow michael jordan hello helloworld freedom whatever trustno starwars pokemon
 summer winter spring autumn abc abcd abcdef abcabc aaa aaaa computer internet server plex jellyfin emby silo unraid docker reviewarr radarr
 sonarr ciao ciaociao amore amoremio juventus inter milan napoli segreto segreta benvenuto benvenuta""".split()) | {""}


def _bare(pw):
    """Only the letters, as a list of common passwords would have them: 0 is o, @ is a, and the numbers and signs around go."""
    s = re.sub(r"^[^a-z@$]+|[^a-z@$]+$", "", str(pw).lower())
    return re.sub(r"[^a-z]", "", s.translate(str.maketrans("013457$@", "oleastsa")))


# --------------------------------------------------------------------------
# The client: its address (trusted reverse proxy) and whether it came over HTTPS
# --------------------------------------------------------------------------
def _trusted():
    out = []
    for part in re.split(r"[,\s]+", os.environ.get("TRUSTED_PROXIES", "").strip()):
        if part:
            try:
                out.append(ipaddress.ip_network(part, strict=False))
            except ValueError:
                continue
    return out


def _from_proxy():
    try:
        addr = ipaddress.ip_address(request.remote_addr or "")
    except ValueError:
        return False
    return any(addr in n for n in _trusted())


def client_ip():
    """The real client address: X-Forwarded-For is read only when the request comes from a declared trusted proxy
    (otherwise anyone could pretend to be any address). The last address that is not a trusted proxy wins."""
    remote = request.remote_addr or "?"
    if not _from_proxy():
        return remote
    nets = _trusted()
    hops, last = [h.strip() for h in (request.headers.get("X-Forwarded-For") or "").split(",") if h.strip()], remote
    for h in reversed(hops):
        port = re.fullmatch(r"\[([0-9A-Fa-f:.]+)\](?::\d{1,5})?|(\d{1,3}(?:\.\d{1,3}){3}):\d{1,5}", h)   # some proxies write the port too
        try:
            ip = ipaddress.ip_address((port.group(1) or port.group(2)) if port else h)
        except ValueError:
            return last   # what stands before something unreadable may be the visitor's own words
        last = str(ip)
        if not any(ip in n for n in nets):
            return last
    return remote


def is_https():
    """HTTPS directly, or through a trusted proxy that says so."""
    if request.is_secure:
        return True
    return _from_proxy() and (request.headers.get("X-Forwarded-Proto") or "").lower() == "https"


def wants_secure():
    """Cookies are marked Secure also when an undeclared proxy says the visitor uses HTTPS: harmless if the header is
    fake (only that client's own cookie would not travel over plain HTTP), and it protects setups that forgot TRUSTED_PROXIES."""
    return is_https() or (request.headers.get("X-Forwarded-Proto") or "").lower() == "https"


def secure_cookies():
    return os.environ.get("COOKIE_SECURE") == "1" or wants_secure()


def cookie_name(name):
    """0.9.8: over HTTPS the names start with __Host-: the browser takes such a cookie only from this very address over
    HTTPS, so another app on the same host cannot plant one. The develop container has names of its own: two Reviewarr
    on one host (cookies do not know ports) signed each other out."""
    from . import CHANNEL
    return ("__Host-" if secure_cookies() else "") + name + ("_develop" if CHANNEL == "develop" else "")


def sent_cookie(name):
    """The cookie of the browser. One without the prefix is ignored over HTTPS, where another app could have planted it. Only
    behind a proxy that TRUSTED_PROXIES does not name (is it HTTPS? only a header says so) it still counts, when the other
    is not there: nobody is locked out by a proxy half set up."""
    got = request.cookies.get(cookie_name(name))
    if got is None and secure_cookies() and not is_https():
        got = request.cookies.get(cookie_name(name).removeprefix("__Host-"))
    return got or ""


def public_base():
    """The address of this page for a link sent to somebody else (invites): the one an admin wrote in Settings › Users,
    else the one in use. Behind a proxy the web server itself sees plain http: the scheme comes from what the proxy says
    about the visitor."""
    from .settings import load_settings
    return load_settings()["share"]["address"] or _in_use()


def _in_use():
    base = request.host_url.rstrip("/")
    return "https://" + base[7:] if base.startswith("http://") and wants_secure() else base


HOME_NAMES = (".local", ".lan", ".home", ".internal", ".localhost", ".home.arpa", ".test")


def home_only(base):
    """0.9.6: an address that opens only on the home network, so an invite to somebody outside would not work. A VPN's
    own range (100.64.0.0/10, Tailscale) is for people outside."""
    import urllib.parse
    from . import netguard
    host = (urllib.parse.urlsplit(base).hostname or "").lower()
    try:
        ip = ipaddress.ip_address(host)
        return not netguard.is_public(ip) and not (ip.version == 4 and ip in ipaddress.ip_network("100.64.0.0/10"))
    except ValueError:
        return "." not in host or host.endswith(HOME_NAMES)


def home_name():
    """Whether this page was opened by a name nobody outside can own: an address of a home network in numbers, a name of a home network, or one
    the container was told (ALLOWED_HOSTS). A page of the internet can make its own name lead here (DNS rebinding), never
    one of these."""
    import urllib.parse
    from . import netguard
    host = (urllib.parse.urlsplit(request.host_url).hostname or "").lower()
    if any(request.headers.get(h) for h in ("X-Forwarded-For", "X-Real-IP", "Forwarded", "CF-Connecting-IP")):
        return False   # through a proxy: the name it writes here says nothing about where the page was opened
    try:
        return not netguard.is_public(ipaddress.ip_address(host))
    except ValueError:
        pass
    allowed = {h.strip().strip("[]").lower() for h in os.environ.get("ALLOWED_HOSTS", "").split(",") if h.strip()}
    return bool(host) and (home_only(request.host_url) or host in allowed)


def _this_computer(base):
    """localhost: it opens only on the very computer Reviewarr runs on."""
    return bool(re.match(r"https?://(localhost|127\.|\[::1\])", base))


def addresses():
    """Where people open Reviewarr: {home, outside}, what an admin wrote in Settings › Users, else the address in use for
    the one it is. The container cannot know the server's own address: only the browser tells it."""
    from .settings import load_settings
    kept, cur = load_settings()["share"], _in_use()
    at_home = home_only(cur)
    return {"home": kept["home"] or (cur if at_home else ""), "outside": kept["address"] or ("" if at_home else cur)}


def invite_links(token):
    """The same one-time invite at both addresses: which one to send is chosen when copying."""
    a = addresses()
    return dict({k: v + "/#/invite/" + token if v else "" for k, v in a.items()}, only_here=not a["outside"] and _this_computer(a["home"]))


def clean_address(v):
    """The public address as scheme://host[:port], "" for none, None when it is not one (a path, a user name, anything else)."""
    v = (v if isinstance(v, str) else "").strip().rstrip("/")
    if not v:
        return ""
    m = re.fullmatch(r"(https?)://([A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?|\[[0-9A-Fa-f:.]{2,45}\])(?::(\d{1,5}))?", v, re.I)
    return v.lower() if m and 0 < int(m.group(3) or 1) < 65536 else None


def proxy_info():
    """For Settings › Security & log: what Reviewarr sees of the connection."""
    return {"trusted_proxies": [str(n) for n in _trusted()], "remote": request.remote_addr or "", "client": client_ip(),
            "https": is_https(), "forwarded": bool(request.headers.get("X-Forwarded-For")), "from_proxy": _from_proxy()}


# --------------------------------------------------------------------------
# Failed attempts: slow down the pair (address, account), and each address overall
# --------------------------------------------------------------------------
_att = {}   # key -> [times of failures]
ATT_MAX = 20000                     # keys kept at most (anyone can add keys by failing with made-up names)
PAIR_MAX, PAIR_WINDOW = 5, 300      # 5 wrong tries for one account from one address (or one known device): wait
ADDR_MAX, ADDR_WINDOW = 30, 900     # an address trying many accounts (unknown devices only)
ACC_MAX, ACC_WINDOW = 10, 900       # all unknown devices together, for one account (many addresses cannot multiply the tries)
DEVICE_COOKIE = "reviewarr_device"
DEVICE_DAYS = 365


def _recent(key, window):
    lst = [t for t in _att.get(key, []) if time.time() - t < window]
    if lst:
        _att[key] = lst
    else:
        _att.pop(key, None)
    return lst


def _wait(key, limit, window):
    """Seconds still to wait for this counter: after `limit` failures, 1, 2, 4... times the window (at most an hour)."""
    lst = _recent(key, window * 4)
    if len(lst) < limit:
        return 0
    wait = min(window * 2 ** (len(lst) - limit), 3600)
    return max(0, wait - (time.time() - lst[-1]))


def _dev_hash(token):
    return hashlib.sha256(("reviewarr-device:" + token).encode()).hexdigest()


def known_device(user):
    """The id of this browser when it already signed in to this account successfully (device cookie), else None."""
    tok, u = sent_cookie(DEVICE_COOKIE), (user or "").strip()
    if not tok or not u or len(tok) > 100:
        return None
    h = _dev_hash(tok)
    with db() as c:
        r = c.execute("SELECT 1 FROM devices WHERE hash = ? AND username = ? AND created > datetime('now', ?)",
                      (h, u, "-%d days" % DEVICE_DAYS)).fetchone()
    return h if r else None


def _device_of_session(username):
    """An open session in a browser without its device cookie: it gets one again. 0.9.8: a session has one known device
    at a time and the new one takes over the failures of the one before. Each brought new tries at the password, so
    whoever had copied a session could go on guessing for ever."""
    tok, sid, u = secrets.token_urlsafe(32), _sid_hash(session["sid"]), username.lower()
    h = _dev_hash(tok)
    with db() as c:
        c.execute("BEGIN IMMEDIATE")   # one at a time: requests sent together cannot leave a device each
        r = c.execute("SELECT device FROM sessions WHERE sid = ?", (sid,)).fetchone()
        if not r:
            c.rollback()
            return
        if r[0]:
            c.execute("DELETE FROM devices WHERE hash = ? AND username = ?", (r[0], username))
        c.execute("INSERT INTO devices (hash, username, created) VALUES (?,?,?)", (h, username, now()))
        c.execute("UPDATE sessions SET device = ? WHERE sid = ?", (h, sid))
        c.commit()
    with _att_lock:
        before = _att.get(("d", r[0], u))
        if before:
            _att[("d", h, u)] = list(before)
    g.rv_device = tok


def remember_device(username):
    """After a full sign-in: this browser becomes a known device of the account (the cookie is set after the request)."""
    old = sent_cookie(DEVICE_COOKIE)
    tok = secrets.token_urlsafe(32)   # always a new one: a cookie planted in this browser is never adopted (audit 0.7.0)
    h = _dev_hash(tok)
    with db() as c:
        if old and len(old) <= 100:
            c.execute("DELETE FROM devices WHERE hash = ? AND username = ?", (_dev_hash(old), username))
        c.execute("INSERT OR REPLACE INTO devices (hash, username, created) VALUES (?,?,?)", (h, username, now()))
        if session.get("sid"):   # which session made it: ending that session forgets the device too (audit 0.8.0)
            c.execute("UPDATE sessions SET device = ? WHERE sid = ?", (h, _sid_hash(session["sid"])))
        c.execute("""DELETE FROM devices WHERE username = ? AND hash NOT IN
                     (SELECT hash FROM devices WHERE username = ? ORDER BY created DESC LIMIT 20)""", (username, username))
        c.commit()
    g.rv_device = tok


def _counter_ip():
    """The client address for the counters: an IPv6 address counts as its /64 (one home or one server gets a whole
    /64, so changing the last bits must not give new tries)."""
    ip = client_ip()
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if isinstance(a, ipaddress.IPv6Address) and not a.ipv4_mapped:
        return str(ipaddress.ip_network("%s/64" % a, strict=False))
    return str(a.ipv4_mapped or a) if isinstance(a, ipaddress.IPv6Address) else str(a)


def _keys(user):
    """The counters this attempt is checked against: a known device has only its own; an unknown one its address,
    the pair (address, account) and the shared counter of the account. The setup code (80 bits, only in the container
    log) counts per address only: a shared counter would let anyone with a few addresses lock the owner out before the
    first admin exists (audit 0.7.0); the code cannot be guessed in any useful time anyway. Invite links (256-bit
    tokens) count per address too (0.8.13, hardening): with a shared counter, ten made-up links from ten addresses
    stopped every real invitee for 15 minutes."""
    ip, u = _counter_ip(), (user or "").lower()[:64]
    if u in ("(setup)", "(invite)"):
        return [(("a", ip), ADDR_MAX, ADDR_WINDOW), (("p", ip, u), PAIR_MAX, PAIR_WINDOW)], None
    dev = known_device(u) if u else None
    if dev:
        return [(("d", dev, u), PAIR_MAX, PAIR_WINDOW)], dev
    if u and owner().lower() == u:   # 0.9.8: confirmations from an open session, without the device cookie: counted for that session
        return [(("s", _sid_hash(session["sid"]), u), PAIR_MAX, PAIR_WINDOW)], None
    if u.startswith(("jellyfin-link:", "emby-link:")):   # audit 0.8.0: wrong Jellyfin (0.8.11: Emby) passwords never slow down the Reviewarr sign-in
        return [(("a-link", ip), ADDR_MAX, ADDR_WINDOW), (("p", ip, u), PAIR_MAX, PAIR_WINDOW), (("u", u), ACC_MAX, ACC_WINDOW)], None
    return [(("a", ip), ADDR_MAX, ADDR_WINDOW), (("p", ip, u), PAIR_MAX, PAIR_WINDOW), (("u", u), ACC_MAX, ACC_WINDOW)], None


def _prune():
    """Keeps _att bounded: first forget counters idle for more than an hour (the longest wait), then single failures
    against made-up names. Never everything at once: that would lift the waits in force."""
    if len(_att) <= ATT_MAX:
        return
    limit = time.time() - 3600
    for k in [k for k, v in list(_att.items()) if not v or v[-1] < limit]:
        _att.pop(k, None)
    if len(_att) > ATT_MAX:
        singles = sorted((v[-1], k) for k, v in list(_att.items()) if len(v) == 1 and k[0] in ("p", "u", "a", "a-link"))
        for _t, k in singles[:len(_att) - ATT_MAX + ATT_MAX // 10]:
            _att.pop(k, None)
    if len(_att) > ATT_MAX * 2:   # hard cap (many addresses): the counters idle the longest go first
        for _t, k in sorted((v[-1] if v else 0, k) for k, v in list(_att.items()))[:len(_att) - ATT_MAX]:
            _att.pop(k, None)


_att_lock = threading.Lock()


def throttled(user=""):
    """A message when this attempt must wait, else None. The wait grows with the failures (5, 10, 20... minutes).
    An attempt allowed through is counted at once, as if it failed, under a lock, and given back at the end of the
    request unless failed() keeps it: requests sent in parallel cannot all pass before the first failure is written
    (audit 0.7.0)."""
    keys, _ = _keys(user)
    with _att_lock:
        wait = max(_wait(k, n, w) for k, n, w in keys)
        if wait:
            return "Too many failed attempts. Try again in %d minutes." % max(1, round(wait / 60))
        t = time.time()
        for k, _n, _w in keys:
            _att.setdefault(k, []).append(t)
    g.setdefault("rv_att", []).append(((user or "").lower()[:64], [k for k, _n, _w in keys], t))
    return None


def give_back(_exc=None):
    """End of the request: attempts reserved by throttled() and not kept by failed() were not failures."""
    pend = g.pop("rv_att", None)
    if not pend:
        return
    with _att_lock:
        for _u, keys, t in pend:
            for k in keys:
                lst = _att.get(k)
                if lst and t in lst:
                    lst.remove(t)
                    if not lst:
                        _att.pop(k, None)


bp.teardown_app_request(give_back)


def failed(user="", what="sign-in", say=True):
    """Counts a wrong secret and writes it in the security log (every time, and once more when a wait starts).
    say=False: a second counter of the same try, already written."""
    keys, dev = _keys(user)
    who = (user or "").lower()[:64] or "(empty)"
    if ":" in who and owner():   # a counter of Reviewarr's own (jellyfin-link:...): who is trying is the user signed in
        who = owner().lower()
    elif not who.startswith("(") and not get_user(user):   # what was typed there may be a password
        who = "an unknown name"
    src = "a known device" if dev else client_ip()
    if say:
        log("security", "Failed %s for %s from %s" % (what, who, src), "warn", user=who)
    pend = g.get("rv_att") or []
    mine = next((x for x in pend if x[0] == (user or "").lower()[:64]), None)
    for k, n, w in keys:
        with _att_lock:
            if not (mine and k in mine[1]):   # already counted by throttled(): kept, not given back
                _att.setdefault(k, []).append(time.time())
            count = len(_recent(k, w * 4))
        if count == n:
            log("security", "Failed %s for %s from %s: slowed down (%s)" % (what, who, src, {"a": "this address", "a-link": "this address", "p": "this address and account",
                "u": "every unknown device of the account", "d": "this device", "s": "this session"}[k[0]]), "warn", user=who)
    if mine:
        pend.remove(mine)
    with _att_lock:
        _prune()


_uses = {}   # (action, user) -> [times]: small per-user limits on actions that make the server send or fetch


def too_often(action, limit=10, window=60):
    """True when the signed-in user did this action `limit` times in `window` seconds (bounded memory)."""
    k = (action, owner().lower())
    lst = [t for t in _uses.get(k, []) if time.time() - t < window]
    if len(lst) >= limit:
        _uses[k] = lst
        return True
    lst.append(time.time())
    _uses[k] = lst
    if len(_uses) > 5000:
        for key in [key for key, v in list(_uses.items()) if not v or time.time() - v[-1] > 3600]:
            _uses.pop(key, None)
    return False


def tmdb_often():
    """0.9.8: the pages that ask TMDB by being opened: plenty for a person, few for a script."""
    return not is_admin() and too_often("tmdb-look", 120, 60)


BUSY_MSG = "Reviewarr is waiting for other sites on too many requests right now. Try again in a moment."


def outbound_slot():
    """A place among the requests that wait for another site (netguard.lane), counted for the signed-in user."""
    from . import netguard
    return _Slot(netguard.lane(owner().lower() or "ip:" + client_ip()), netguard.ticket())


class _Slot:
    """The place, once for the whole request: what goes out inside it takes no second one."""

    def __init__(self, place, ticket):
        self.place, self.ticket = None if ticket and (ticket.held or ticket.inside) else place, ticket

    def __enter__(self):
        if self.place:
            self.place.__enter__()
        if self.ticket:
            self.ticket.inside += 1
        return self

    def __exit__(self, *exc):
        if self.ticket:
            self.ticket.inside -= 1
        if self.place:
            self.place.__exit__()
        return False


def busy(why=None):
    """No place now: the page asks again by itself (Retry-After: app.js, imgretry.js). why: the netguard.Busy; one with
    words of its own (too many in a minute) is only shown."""
    said = str(why or "")
    resp = jsonify(ok=False, msg=said or BUSY_MSG)
    resp.status_code = 429
    if said:
        return resp
    resp.headers["Retry-After"] = "1"
    return resp


def outbound(fn):
    """For routes that wait for another site while the browser waits: refused at once (429) when too many already do,
    so slow sites can never hold every worker thread (0.8.13, hardening). Since 0.9.8 every request to another site takes
    a place anyway (netguard.Ticket): this one is for the routes that change something, refused before they start."""
    from . import netguard

    @wraps(fn)
    def wrap(*a, **kw):
        try:
            with outbound_slot():
                return fn(*a, **kw)
        except netguard.Busy as e:
            return busy(e)
    return wrap


def succeeded(user=""):
    keys, _ = _keys(user)
    for k, _n, _w in keys:
        if k[0] not in ("a", "a-link"):   # the address counters are never given back by a success
            with _att_lock:
                _att.pop(k, None)


def forget_waits(user):
    """The account has a new secret (a temporary password, an invite used): the wrong tries at the old one no longer make
    its owner wait. The waits of an address stay."""
    u = (user or "").lower()[:64]
    with _att_lock:
        for k in [k for k in _att if k[0] in ("p", "u") and k[-1] == u]:
            _att.pop(k, None)


# --------------------------------------------------------------------------
# Users
# --------------------------------------------------------------------------
USER_FIELDS = "username, pw, created, role, epoch, mfa_secret, mfa_enabled, mfa_last, recovery, must_change, tautulli_user, temp_until, tracearr_user"
TEMP_HOURS = 72


def user_count():
    with db() as c:
        return c.execute("SELECT COUNT(*) FROM users").fetchone()[0]


def get_user(name):
    if not name:
        return None
    with db() as c:
        r = c.execute("SELECT %s FROM users WHERE username = ?" % USER_FIELDS, (name,)).fetchone()  # nosec B608 (fixed column list)
    if not r:
        return None
    return dict(zip([f.strip() for f in USER_FIELDS.split(",")], r))


def users_list():
    with db() as c:
        return [{"username": r[0], "created": r[1], "role": r[2], "mfa": bool(r[3]), "tautulli_user": r[4] or "", "must_change": bool(r[5]),
                 "last_seen": r[6] or "", "tracearr_user": r[7] or ""}
                for r in c.execute("SELECT username, created, role, mfa_enabled, tautulli_user, must_change, last_seen, tracearr_user FROM users ORDER BY rowid")]


INVITED = "invite"   # temp_until of an account whose password nobody chose yet (0.9.8)
# the admins sure to be able to sign in: not one still invited, nor one with a temporary password, which ends by itself.
# ?: a name left out
ABLE = ("(SELECT COUNT(*) FROM users a WHERE a.role = 'admin' AND a.username != ? AND COALESCE(a.temp_until, '') != 'invite' "
        "AND COALESCE(a.must_change, 0) = 0)")


def admin_count():
    """Admins who can sign in."""
    with db() as c:
        return c.execute("SELECT " + ABLE, ("",)).fetchone()[0]


def _others_left(u):
    """Whether an admin who can sign in stays when this one goes (checked again in the change itself)."""
    able = u["role"] == "admin" and u.get("temp_until") != INVITED and not u.get("must_change")
    return admin_count() > (1 if able else 0)


# --------------------------------------------------------------------------
# Sessions (on the server)
# --------------------------------------------------------------------------
def _sid_hash(sid):
    return hashlib.sha256(("reviewarr-session:" + sid).encode()).hexdigest()


def current_user():
    """The signed-in user of this request (looked up once per request)."""
    if "rv_user" in g:
        return g.rv_user
    u, idle = None, 0
    sid = session.get("sid")
    if sid and isinstance(sid, str):
        with db() as c:
            r = c.execute("SELECT username, created, seen, born FROM sessions WHERE sid = ?", (_sid_hash(sid),)).fetchone()
            if r:
                created, u = _ts(r[1]), get_user(r[0])
                idle = _idle_days()   # looked at before "last seen" is written again: any earlier request would hide the pause
                idle = idle if idle and _ts(r[2]) and time.time() - _ts(r[2]) > idle * 86400 else 0
                # it belonged to somebody who had the same name before: another account, whatever the clock said (from before
                # 0.9.8: older than the account)
                other = u and (r[3] != u["created"] if r[3] else created < _ts(u["created"]))
                if time.time() - created > SESSION_DAYS * 86400 or not u or other or idle:
                    if u and idle:
                        g.rv_idle = True
                        log("security", "Signed out after %d days without activity" % idle, user=u["username"])
                    u = None
                    c.execute("DELETE FROM sessions WHERE sid = ?", (_sid_hash(sid),))
                    c.commit()
                else:
                    g.rv_seen = _ts(r[2])   # "last seen" lives on the server (inactivity sign-out)
                    stale = time.time() - g.rv_seen > 300
                    if u and stale:   # written at most every 5 minutes
                        c.execute("UPDATE sessions SET seen = ?, ip = ? WHERE sid = ?", (now(), client_ip()[:64], _sid_hash(sid)))
                        c.execute("UPDATE users SET last_seen = ? WHERE username = ?", (now(), u["username"]))   # 0.7.4
                        c.commit()
    g.rv_user = u
    if u and "rv_device" not in g and (not sent_cookie(DEVICE_COOKIE) or (stale and not known_device(u["username"]))):
        _device_of_session(u["username"])
    return u


def forget_user():
    """Who asks is looked up again: the request took a while, and the session or the role may have gone meanwhile."""
    g.pop("rv_user", None)
    g.pop("rv_seen", None)


def _ts(iso):
    from datetime import datetime
    try:
        return datetime.fromisoformat((iso or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0


GONE_MSG = "This account has just been changed. Sign in again."


def login_session(u):
    """A new session for u (the old cookie content is dropped, the CSRF token renewed). u: the account as it was when
    its password was checked. When it changed meanwhile (deleted, another password, role or 2FA) there is no session, and
    the answer is False: those changes end every session, and one opened just after them would have stayed."""
    _drop_this_session()   # the one this browser had: nobody can use it any more
    session.clear()
    sid = secrets.token_urlsafe(32)
    with db() as c:
        made = c.execute("""INSERT INTO sessions (sid, username, created, seen, agent, ip, born) SELECT ?, username, ?, ?, ?, ?, created FROM users
                            WHERE username = ? AND pw = ? AND epoch = ? AND created = ? AND role = ? AND mfa_enabled = ? AND COALESCE(mfa_secret, '') = ?""",
                         (_sid_hash(sid), now(), now(), (request.headers.get("User-Agent") or "")[:200], client_ip()[:64],
                          u["username"], u["pw"], u["epoch"], u["created"], u["role"], u["mfa_enabled"], u["mfa_secret"] or "")).rowcount
        if not made:
            c.commit()
            session["csrf"] = secrets.token_urlsafe(32)
            g.rv_user = None
            return False
        c.execute("UPDATE users SET last_seen = ? WHERE username = ?", (now(), u["username"]))   # 0.7.4: Settings › Users
        c.execute("DELETE FROM sessions WHERE created < datetime('now', ?)", ("-%d days" % SESSION_DAYS,))
        c.commit()
    session["sid"], session["csrf"] = sid, secrets.token_urlsafe(32)
    session.permanent = True
    g.rv_user = get_user(u["username"])
    remember_device(u["username"])
    return True


@bp.after_app_request
def _device_cookie(resp):
    tok = g.pop("rv_device", None)
    if tok:
        resp.set_cookie(cookie_name(DEVICE_COOKIE), tok, max_age=DEVICE_DAYS * 86400, httponly=True, samesite="Lax",
                        secure=secure_cookies())
    return resp


def _this_device():
    tok = sent_cookie(DEVICE_COOKIE)
    return _dev_hash(tok) if tok and len(tok) <= 100 else ""


def end_sessions(username, keep_current=False):
    """Signs the user out everywhere and forgets their known devices (password, two-factor or role change, temporary
    password, deletion), except this browser when keep_current: its session goes on under another id, with a new CSRF
    token and a new known device, so a copy of its cookies made before is worth nothing."""
    keep = _sid_hash(session["sid"]) if keep_current and session.get("sid") else ""
    keep_dev = _this_device() if keep_current else ""
    with db() as c:
        c.execute("DELETE FROM sessions WHERE username = ? AND sid != ?", (username, keep))
        c.execute("DELETE FROM devices WHERE username = ? AND hash != ?", (username, keep_dev))
        c.execute("UPDATE users SET epoch = epoch + 1 WHERE username = ?", (username,))
        sid, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        moved = c.execute("UPDATE sessions SET sid = ? WHERE sid = ? AND username = ?", (_sid_hash(sid), keep, username)).rowcount if keep else 0
        c.commit()
    if moved:
        session["sid"], session["csrf"] = sid, csrf
        remember_device(username)
    for k in [k for k, v in list(_pending.items()) if v[0].lower() == username.lower()]:   # waiting for their 2FA code
        _pending.pop(k, None)
    g.pop("rv_user", None)


def bump_epoch(username):
    end_sessions(username)


def owner():
    """Whose data this request works on: the signed-in user."""
    u = current_user()
    return u["username"] if u else ""


def is_admin():
    u = current_user()
    return bool(u and u["role"] == "admin")


_refused = {}   # user -> last time a refused admin request was logged (bounded)


def log_refused():
    """A signed-in user calling an admin route leaves a trace: one line per user every 10 minutes (audit 0.8.0)."""
    u = current_user()
    if not u:
        return
    k, t = u["username"].lower(), time.time()
    if t - _refused.get(k, 0) < 600:
        return
    if len(_refused) > 5000:
        _refused.clear()
    _refused[k] = t
    log("security", "Admin request refused for %s (%s %s)" % (u["username"], request.method, request.path[:80]), "warn",
        user=u["username"])


def admin_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if not is_admin():
            log_refused()
            return jsonify(ok=False, msg="Only an admin can do this"), 403
        return fn(*a, **kw)
    wrapper.admin_only = True   # the route list test checks every one of these refuses users
    return wrapper


# --------------------------------------------------------------------------
# First admin: the first 15 minutes after start, or the setup code from the log
# --------------------------------------------------------------------------
def setup_code():
    """The one-time code to create the first admin (80 bits). Only in memory and in the container log (printed at
    start): never in the data folder, so reading the data folder gives no way in. A restart makes a new one."""
    if user_count():
        return None
    if not _setup["code"]:
        raw = base64.b32encode(secrets.token_bytes(10)).decode()   # 16 characters
        _setup["code"] = "-".join(raw[i:i + 4] for i in range(0, 16, 4))
    return _setup["code"]


def _norm_setup(code):
    return re.sub(r"[\s-]", "", _text(code).upper())[:32]


def has_data():
    """Something the first admin would inherit: anything a user wrote or chose, stored keys, backups, the viewing
    history, keys given as container variables, or addresses of integrations. Then the 15-minute window does not apply and the setup code is needed."""
    from .secretbox import SECRET_ENV
    from .settings import integ
    if any(os.environ.get(v, "").strip() for v in SECRET_ENV.values()):
        return True
    if any(integ(n) for n in ("plex_url", "jellyfin_url", "emby_url", "silo_url", "tautulli_url", "tracearr_url", "radarr_url", "sonarr_url", "compatible_url")):
        return True
    from .backups import backup_files
    from .history import any_plays
    if backup_files() or any_plays():   # a restore would bring back the accounts and the reviews of who was here before
        return True
    with db() as c:
        have = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        return any(c.execute("SELECT EXISTS(SELECT 1 FROM %s)" % t).fetchone()[0]  # nosec B608 (fixed table names)
                   for t in USER_TABLES + ("secrets", "requests", "request_votes", "request_lists", "issues", "care_added", "care_plan", "care_history") if t in have)


def setup_left():
    """Seconds left to create the first admin without a code (0 when closed or not needed)."""
    if user_count() or has_data():
        return 0
    return max(0, int(SETUP_WINDOW - max(time.time() - STARTED, time.monotonic() - BOOT)))


def _setup_done():
    _setup["code"] = None


# --------------------------------------------------------------------------
# Request guard: sign-in + CSRF
# --------------------------------------------------------------------------
def csrf_token():
    if not session.get("csrf"):
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


MUST_CHANGE_OK = {"/api/users/password"}
_csrf_logged = {}   # address (an IPv6 /64 counts as one) -> last time a refused CSRF token was logged (bounded)
_csrf_budget = {"minute": 0, "n": 0}   # every address together: at most CSRF_LOG_PER_MINUTE events a minute
CSRF_LOG_PER_MINUTE = 20


def _log_csrf():
    ip = _counter_ip()
    now = time.time()
    if now - _csrf_logged.get(ip, 0) < 60:
        return
    minute = int(now // 60)
    if _csrf_budget["minute"] != minute:
        _csrf_budget["minute"], _csrf_budget["n"] = minute, 0
    if _csrf_budget["n"] >= CSRF_LOG_PER_MINUTE:
        return   # many addresses at once must not push the real security events out of the log
    _csrf_budget["n"] += 1
    if len(_csrf_logged) > 5000:
        for k in sorted(_csrf_logged, key=_csrf_logged.get)[:2500]:
            _csrf_logged.pop(k, None)
    _csrf_logged[ip] = now
    log("security", "Request refused: missing or wrong CSRF token (%s %s)" % (request.method, request.path[:80]), "warn")


def temp_expired(u):
    return bool(u and u.get("must_change") and u.get("temp_until") and _ts(u["temp_until"]) < time.time())


def guard():
    p = request.path
    if not p.startswith("/api/"):
        return None
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        sent = request.headers.get("X-CSRF-Token", "")
        good = session.get("csrf")
        # a header that is not plain ASCII made compare_digest raise (a 500 and a log line, anonymously): audit 0.7.0
        bad = not sent or not isinstance(good, str) or len(sent) > 200 or not sent.isascii()
        if bad or not hmac.compare_digest(sent.encode(), good.encode()):
            _log_csrf()
            return jsonify(ok=False, msg="Your session expired. Reload the page.", csrf=True), 403
    if p in OPEN_API:
        return None
    if user_count() == 0:   # nothing but the creation of the first admin until it exists
        if p == "/api/users" and request.method == "POST":
            return None
        return jsonify(ok=False, msg="Create the first admin account", setup=True), 401
    u = current_user()
    if not u:   # the cookie is left as it is: this may be a late request of a browser that has a new session meanwhile
        return jsonify(ok=False, msg="Signed out after a period of inactivity" if g.get("rv_idle") else "Login required", login=True), 401
    if temp_expired(u):   # the temporary password expired while this session was open
        log("security", "Session of an expired temporary password ended", "warn")
        _drop_this_session()
        return jsonify(ok=False, msg="This temporary password has expired: ask an admin for a new one", login=True), 401
    if u.get("must_change") and p not in MUST_CHANGE_OK and not (p == "/api/users" and request.method == "GET"):
        return jsonify(ok=False, msg="Choose a new password first", must_change=True), 403
    return None


def closed():
    """True when a page outside /api must not answer: nobody signed in, a temporary password over or still to be changed."""
    u = current_user()
    return not u or temp_expired(u) or bool(u.get("must_change"))


def _drop_this_session():
    sid = session.get("sid")
    if sid:
        with db() as c:
            c.execute("DELETE FROM sessions WHERE sid = ?", (_sid_hash(sid),))
            c.commit()
    session.pop("sid", None)
    g.pop("rv_user", None)


def _idle_days():
    from .settings import load_settings
    try:
        return int(load_settings()["security"].get("idle_days") or 0)
    except (TypeError, ValueError):
        return 0


# --------------------------------------------------------------------------
# TOTP (RFC 6238) and recovery codes
# --------------------------------------------------------------------------
def totp_at(secret_b32, counter):
    key = base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8), casefold=True)
    h = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    return "%06d" % ((struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 1000000)


def totp_check(secret_b32, code, last=0, at=None):
    """Returns the matching time step (to block replays) or 0."""
    code = re.sub(r"\s", "", str(code or ""))
    if not re.fullmatch(r"\d{6}", code):
        return 0
    step = int((at or time.time()) // 30)
    for s in (step - 1, step, step + 1):
        if s > last and hmac.compare_digest(totp_at(secret_b32, s), code):
            return s
    return 0


def _norm_code(code):
    return (code or "").replace("-", "").replace(" ", "").lower()[:32]


def _hash_code(code, salt=None):
    """Recovery codes: salted scrypt ("s1:salt:hash"); codes made before 0.6.0 were a plain SHA-256 and still work."""
    salt = salt or secrets.token_hex(8)
    h = hashlib.scrypt(_norm_code(code).encode(), salt=salt.encode(), n=2 ** 14, r=8, p=1, dklen=32).hex()
    return "s1:%s:%s" % (salt, h)


def _code_matches(stored, code):
    if stored.startswith("s1:"):
        _, salt, _h = stored.split(":", 2)
        return hmac.compare_digest(stored, _hash_code(code, salt))
    old = hashlib.sha256(("reviewarr-recovery:" + _norm_code(code)).encode()).hexdigest()
    return hmac.compare_digest(stored, old)


def new_recovery_codes():
    codes = ["%s-%s" % (secrets.token_hex(3), secrets.token_hex(3)) for _ in range(10)]
    return codes, [_hash_code(c) for c in codes]


def _text(v):
    """A string from a JSON field, "" for anything else (a number or a list sent on purpose gave a 500)."""
    return v if isinstance(v, str) else ""


KEY_CHANGED = ("The codes of your authenticator app cannot be checked: the master key of this server has changed or is missing. "
               "Use a recovery code, or have the master key file connected again (container settings).")


def code_problem(u, default):
    """The message for a refused two-factor code: says so when no code could be right, because the secret does not open
    with the current master key. Only for who has already given the right password; the code stays required."""
    try:
        decrypt(u["mfa_secret"], name=for_mfa(u["username"]))
        return default
    except Exception:  # noqa: BLE001
        return KEY_CHANGED if u["mfa_secret"] else default


def verify_second_factor(u, code):
    """True when code is a valid TOTP code or an unused recovery code (which is then consumed)."""
    code = _text(code).strip()[:32]
    if u["mfa_enabled"] and u["mfa_secret"]:
        try:
            secret = decrypt(u["mfa_secret"], name=for_mfa(u["username"]))
        except Exception:  # noqa: BLE001
            secret = ""
        if secret:
            step = totp_check(secret, code, u["mfa_last"])
            if step:
                with db() as c:   # only one request can move mfa_last past this step (audit 0.7.0: parallel replay)
                    n = c.execute("UPDATE users SET mfa_last = ? WHERE username = ? AND COALESCE(mfa_last, 0) < ?",
                                  (step, u["username"], step)).rowcount
                    c.commit()
                if n == 1:
                    return True
    if not re.fullmatch(r"[0-9a-fA-F]{6}-?[0-9a-fA-F]{6}", code):
        return False
    hashes = json.loads(u["recovery"] or "[]")
    hit = next((h for h in hashes if _code_matches(h, code)), None)
    if hit:
        with db() as c:   # removed from the stored list in one statement: two requests cannot both use it (audit 0.7.0)
            row = c.execute("SELECT recovery FROM users WHERE username = ?", (u["username"],)).fetchone()
            now_list = json.loads((row[0] if row else None) or "[]")
            if hit not in now_list:
                return False
            left = [h for h in now_list if h != hit]
            n = c.execute("UPDATE users SET recovery = ? WHERE username = ? AND recovery = ?",
                          (json.dumps(left), u["username"], row[0])).rowcount
            c.commit()
        if n != 1:
            return False
        log("security", "Recovery code used (%d left)" % len(left), "warn", user=u["username"])
        return True
    return False


def reauth_problem(b, action):
    """Sensitive actions ask again for the password (and the 2FA code when it is on).
    Returns None when confirmed, otherwise a message."""
    me = current_user()
    if not me:
        return "Sign in again"
    wait = throttled(me["username"])
    if wait:
        return wait
    if not check_password_hash(me["pw"], _text(b.get("password"))[:256]):
        failed(me["username"], "password to confirm: %s" % action)
        return "Wrong password"
    if me["mfa_enabled"] and not verify_second_factor(me, b.get("code")):
        failed(me["username"], "two-factor code to confirm: %s" % action)
        return code_problem(me, "Wrong two-factor code")
    # checking a password takes a while: still the same session, role and password as when the request came in?
    forget_user()
    again = current_user()
    if not again or any(again[k] != me[k] for k in ("username", "pw", "role", "epoch", "mfa_enabled")):
        return "Sign in again"
    succeeded(me["username"])
    return None


# --------------------------------------------------------------------------
# Routes: sign-in
# --------------------------------------------------------------------------
@bp.get("/api/auth/status")
def auth_status():
    from . import CHANNEL, COMMIT, VERSION
    from .settings import load_settings
    setup = user_count() == 0
    u = None if setup else current_user()
    sec = load_settings()["security"]
    onboard = bool(u and u["role"] == "admin" and not sec.get("acknowledged"))
    at_home = home_name()
    left = setup_left() if setup and at_home else 0
    # version, channel and commit only after sign-in (audit 0.7.0). The version alone is no secret: the page's own files carry it
    ver = dict(version=VERSION, channel=CHANNEL, commit=COMMIT) if u else dict(version=None, channel=None, commit=None)
    return jsonify(required=True, setup=setup, setup_open=bool(left), setup_minutes=-(-left // 300) * 5 if left else 0,
                   code_only=bool(setup and (has_data() or not at_home)), code_name=bool(setup and not at_home and not has_data()),
                   user=u["username"] if u else None,
                   csrf=csrf_token(), **ver, role=u["role"] if u else None, mfa=bool(u and u["mfa_enabled"]),
                   onboard=onboard, must_change=bool(u and u.get("must_change")))


@bp.post("/api/auth/login")
def auth_login():
    b = json_body()
    name = _text(b.get("username")).strip()[:64]
    if re.search(r"[:()]", name):   # never a user name: the names of the internal counters look like this
        name = "?" + re.sub(r"[:()]", "_", name)[:60]
    wait = throttled(name)
    if wait:
        return jsonify(ok=False, msg=wait), 429
    u = get_user(name)
    good = check_password_hash(u["pw"] if u else _DUMMY_HASH, _text(b.get("password"))[:256]) and u is not None
    if not good:
        failed(name)
        return jsonify(ok=False, msg="Wrong username or password"), 401
    if temp_expired(u):
        log("security", "Expired temporary password used", "warn", user=u["username"])
        return jsonify(ok=False, msg="This temporary password has expired: ask an admin for a new one"), 401
    if u["mfa_enabled"]:
        session.clear()
        tok = secrets.token_urlsafe(32)   # the password was right: only a random ticket goes to the browser
        for k in [k for k, v in list(_pending.items()) if time.time() - v[1] > 300]:
            _pending.pop(k, None)
        if len(_pending) > 2000:   # only reachable with right passwords, bounded anyway
            for k in sorted(_pending, key=lambda k: _pending[k][1])[:1000]:
                _pending.pop(k, None)
        _pending[tok] = (u["username"], time.time(), u["pw"], u["epoch"])
        session.update(csrf=secrets.token_urlsafe(32), mfa_tok=tok)
        return jsonify(ok=False, mfa=True, msg="Enter the code from your authenticator app", csrf=session["csrf"])
    if not login_session(u):
        return jsonify(ok=False, msg=GONE_MSG, csrf=session["csrf"]), 401
    succeeded(name)
    log("security", "Signed in", user=u["username"])
    return jsonify(ok=True, user=u["username"], role=u["role"], csrf=session["csrf"], must_change=bool(u.get("must_change")))


_pending = {}   # ticket -> (username, time, password hash, epoch): the password was right, the 2FA code is still to come (kept on the server)


@bp.post("/api/auth/mfa")
def auth_mfa():
    tok = session.get("mfa_tok") or ""
    name, at, pw, epoch = _pending.get(tok, ("", 0, "", 0)) if isinstance(tok, str) else ("", 0, "", 0)
    if not name or time.time() - at > 300:
        _pending.pop(tok, None)
        return jsonify(ok=False, msg="Sign in again", restart=True), 401
    wait = throttled(name)
    if wait:
        return jsonify(ok=False, msg=wait), 429
    u = get_user(name)
    if not u or (u["pw"], u["epoch"]) != (pw, epoch):   # the password given before is not the account's any more
        _pending.pop(tok, None)
        return jsonify(ok=False, msg="Sign in again", restart=True), 401
    code = json_body().get("code")
    if not u or not verify_second_factor(u, code):
        failed(name, "two-factor code")
        return jsonify(ok=False, msg=code_problem(u, "Wrong code") if u else "Wrong code"), 401
    _pending.pop(tok, None)
    if not login_session(u):
        return jsonify(ok=False, msg=GONE_MSG, restart=True, csrf=session["csrf"]), 401
    succeeded(name)
    log("security", "Signed in with two-factor authentication", user=name)
    return jsonify(ok=True, user=u["username"], role=u["role"], csrf=session["csrf"], must_change=bool(u.get("must_change")))


@bp.post("/api/auth/logout")
def auth_logout():
    if current_user():
        log("security", "Signed out")
    _drop_this_session()
    session.clear()
    session["csrf"] = secrets.token_urlsafe(32)   # a new token: the old one dies with the session
    return jsonify(ok=True, csrf=session["csrf"])


# --------------------------------------------------------------------------
# Routes: your sessions
# --------------------------------------------------------------------------
@bp.get("/api/me/sessions")
def my_sessions():
    me = current_user()
    mine = _sid_hash(session.get("sid") or "")
    with db() as c:
        rows = c.execute("SELECT sid, created, seen, agent, ip FROM sessions WHERE username = ? ORDER BY seen DESC", (me["username"],)).fetchall()
    return jsonify(items=[{"id": r[0][:16], "created": r[1], "seen": r[2], "agent": r[3], "ip": r[4], "current": r[0] == mine} for r in rows])


@bp.post("/api/me/sessions/end")
def my_sessions_end():
    """Ends one of your other sessions (by the start of its id), or all of them but this one."""
    me = current_user()
    b = json_body()
    mine = _sid_hash(session.get("sid") or "")
    with db() as c:
        if b.get("others"):   # "sign out everywhere else": the other browsers are no longer known devices either
            n = c.execute("DELETE FROM sessions WHERE username = ? AND sid != ?", (me["username"], mine)).rowcount
            c.execute("DELETE FROM devices WHERE username = ? AND hash != ?", (me["username"], _this_device()))
        else:
            sid = str(b.get("id") or "")
            if not re.fullmatch(r"[0-9a-f]{16}", sid):
                return jsonify(ok=False, msg="Unknown session"), 400
            devs = [r[0] for r in c.execute("SELECT device FROM sessions WHERE username = ? AND sid LIKE ? AND sid != ?",
                                            (me["username"], sid + "%", mine)) if r[0] and r[0] != _this_device()]
            n = c.execute("DELETE FROM sessions WHERE username = ? AND sid LIKE ? AND sid != ?", (me["username"], sid + "%", mine)).rowcount
            for d in devs:   # that browser is no longer a known device either (audit 0.8.0)
                c.execute("DELETE FROM devices WHERE username = ? AND hash = ?", (me["username"], d))
        c.commit()
    log("security", "%d other session(s) ended" % n)
    return jsonify(ok=True, count=n)


# --------------------------------------------------------------------------
# Routes: users
# --------------------------------------------------------------------------
def _home_field():
    """What the page writes in Home address: the one saved, else the one in use when it is a home address."""
    from .settings import load_settings
    a = addresses()["home"]
    return a if load_settings()["share"]["home"] or not _this_computer(a) else ""


@bp.get("/api/users")
def users_get():
    me = current_user()
    admin = is_admin()
    users = users_list() if admin else [u for u in users_list() if me and u["username"].lower() == me["username"].lower()]
    from .settings import load_settings
    tt = load_settings()["tautulli"].get("users") or [] if admin else []
    from .tracearr import identities_for_users, source
    tr = identities_for_users() if admin else []   # 0.8.10: names and server accounts only (never the emails)
    if admin:   # 0.7.3: which media server account each user linked (names only)
        from .medialinks import summary
        from .aikeys import own_providers, shared_drafts
        links, shared = summary(), shared_drafts()
        from .medialinks import server_owners
        owners = server_owners()
        from .invites import pending
        waiting = pending()   # 0.8.10: invited, no password chosen yet
        for x in users:
            x["invite"] = waiting.get(x["username"].lower(), 0)
            x["media"] = links.get(x["username"].lower(), [])
            x["server_owner"] = x["username"].lower() in owners   # 0.8.15: the crown in Settings › Users
            x["own_ai"] = own_providers(x["username"])   # 0.7.4: names only, never a key
            x["shared_drafts"] = shared.get(x["username"].lower(), 0)
    from .ai import month_limit   # 0.7.4: the monthly limit of the shared keys
    return jsonify(users=users, me=me["username"] if me else None, auth=True, admin=admin, tautulli_users=tt,
                   address=load_settings()["share"]["address"] if admin else "",
                   home_address=_home_field() if admin else "",
                   tracearr_users=tr, watch_source=source() if admin else "",
                   ai_limit=month_limit() if admin else 0,
                   mfa=bool(me and me["mfa_enabled"]), recovery_left=len(json.loads(me["recovery"] or "[]")) if me else 0,
                   recovery_old=sum(1 for h in json.loads(me["recovery"] or "[]") if not h.startswith("s1:")) if me else 0)


@bp.post("/api/users")
def users_create():
    first = user_count() == 0
    b = json_body()
    if first:
        # the first admin: in the first 15 minutes after start, or with the setup code from the container log
        code = _norm_setup(b.get("setup_code"))
        at_home = home_name()   # else always the code
        if not setup_left() or not at_home:
            wait = throttled("(setup)")   # only when a code is checked
            if wait:
                return jsonify(ok=False, msg=wait), 429
            good = _norm_setup(setup_code())
            if not code or not good or not hmac.compare_digest(code, good):
                failed("(setup)", "setup code")
                msg = ("Enter the setup code from the container log" if has_data() or not at_home else
                       "The 15 minutes to create the first admin are over: restart the container, or enter the setup code")
                return jsonify(ok=False, msg=msg, setup_closed=True), 403
    elif not is_admin():
        log_refused()
        return jsonify(ok=False, msg="Only an admin can do this"), 403
    elif b.get("role") == "admin":   # a new admin: ask the admin's own password (and code) again
        problem = reauth_problem({"password": b.get("admin_password"), "code": b.get("code")}, "create an admin")
        if problem:
            return jsonify(ok=False, msg=problem, reauth=True), 403
    name, pw = _text(b.get("username")).strip(), _text(b.get("password"))
    role = "admin" if first or b.get("role") == "admin" else "user"
    if not USERNAME_RE.fullmatch(name):
        return jsonify(ok=False, msg="Username: 3 to 32 characters, letters, numbers, dot, dash or underscore"), 400
    invite = not first and b.get("invite") is True   # 0.9.6: no password from the admin, a link to choose one's own
    if invite:
        pw = secrets.token_urlsafe(32)   # nobody knows it: only the link opens the account
    problem = None if invite else password_problem(pw, name)
    if problem:
        return jsonify(ok=False, msg=problem), 400
    if get_user(name):
        return jsonify(ok=False, msg="That username already exists"), 409
    hashed = generate_password_hash(pw)
    with db() as c:
        try:
            made = c.execute("INSERT INTO users (username, pw, created, role, temp_until, must_change) SELECT ?,?,?,?,?,? WHERE ? = 0 OR NOT EXISTS (SELECT 1 FROM users)",
                             (name, hashed, now(), role, INVITED if invite else "", int(not first and not invite), int(first))).rowcount   # a password known to an admin opens the door once
        except sqlite3.IntegrityError:
            return jsonify(ok=False, msg="That username already exists"), 409
        if not made:   # two first admins at once: only one is made
            return jsonify(ok=False, msg="The first admin has just been created: sign in"), 409
        if first:
            adopt_orphans(c, name)
        c.commit()
    from . import leavers, onboard
    if not first:
        leavers.start_clean(name)
    onboard.mark_new(name)   # 0.8.18: the first sign-in opens the setup
    if first:
        _setup_done()
        login_session(get_user(name))
        log("security", "First admin %s created" % name, user=name)
        return jsonify(ok=True, first=True, csrf=session["csrf"])
    log("security", "User %s created (%s%s)" % (name, role, ", invite" if invite else ""))
    if invite:
        from . import invites
        token = invites.create(name, owner())
        if not token:   # the role went meanwhile
            return jsonify(ok=False, msg="Only an admin can do this"), 403
        return jsonify(ok=True, first=False, username=name, hours=invites.HOURS, links=invite_links(token))
    return jsonify(ok=True, first=False)


@bp.post("/api/users/address")
@admin_required
def users_address():
    """0.9.6: the addresses invite links use, at home and from outside. Admins only, with their password: the next
    invites carry their one-time code to these addresses."""
    b = json_body()
    address, home = clean_address(b.get("address")), clean_address(b.get("home"))
    if address is None or home is None:
        return jsonify(ok=False, msg="Write %s, without anything after it" % ("Outside address like https://reviewarr.example.com" if address is None
                                                                             else "Home address like http://192.168.1.20:8099")), 400
    from .settings import load_settings, update_section
    old = load_settings()["share"]
    if (old["address"], old["home"]) == (address, home):
        return jsonify(ok=True, address=address, home=home, same=True)
    problem = reauth_problem(b, "change the addresses of the invite links")
    if problem:
        return jsonify(ok=False, msg=problem, reauth=True), 403
    update_section("share", address=address, home=home)
    log("security", "Addresses for invite links: outside %s, home %s" % (address or "none", home or "none"), "warn")
    return jsonify(ok=True, address=address, home=home)


USER_TABLES = ("reviews", "review_older", "drafts", "draft_more", "tags", "seen", "prefs", "channels", "follows", "notices", "media_links", "media_watched", "ai_hosts", "ai_usage", "notes",
               "manual_titles", "manual_watch", "manual_kept", "manual_moved", "discover_hidden", "user_discover", "sync_files", "sync_skips", "media_ratings",
               "local_marks", "diary_pages", "diary_stickers", "review_comments")   # fixed names


@bp.post("/api/users/delete")
@admin_required
def users_delete():
    """Deletes the account and everything that belongs to it (a new account with the same name starts empty).
    Asks the admin's password (and code) again."""
    b = json_body()
    problem = reauth_problem(b, "delete a user")
    if problem:
        return jsonify(ok=False, msg=problem, reauth=True), 403
    target = get_user(_text(b.get("username")).strip())
    if not target:
        return jsonify(ok=False, msg="User not found"), 404
    if user_count() <= 1:
        return jsonify(ok=False, msg="You cannot delete the last user"), 400
    if target["role"] == "admin" and not _others_left(target):
        return jsonify(ok=False, msg="You cannot delete the last admin who can sign in"), 400
    from . import leavers, medialinks
    keys = medialinks.keys_of(target["username"])   # to close them on their servers, once the account is gone
    with db() as c:
        # one statement checks and deletes (audit 0.8.0): two deletions at once can never leave no admin or no user
        gone = c.execute("""DELETE FROM users WHERE username = ? AND (SELECT COUNT(*) FROM users) > 1
                            AND (role != 'admin' OR """ + ABLE + " > 0)",  # nosec B608 (fixed text)
                         (target["username"], target["username"])).rowcount
        if not gone:
            c.commit()
            return jsonify(ok=False, msg="You cannot delete the last admin who can sign in"), 400
        c.execute("DELETE FROM devices WHERE username = ?", (target["username"],))
        c.execute("CREATE TABLE IF NOT EXISTS invites (hash TEXT PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE, created TEXT, expires REAL NOT NULL, by TEXT DEFAULT '')")
        c.execute("DELETE FROM invites WHERE username = ? OR by = ? COLLATE NOCASE", (target["username"],) * 2)   # 0.8.10: an unused invite goes too, and those they made
        from .history import ACC_DDL
        c.execute(ACC_DDL)
        from .history import NAMES_DDL
        c.execute(NAMES_DDL)
        c.execute("DELETE FROM server_names WHERE account IN (SELECT account FROM history_accounts WHERE username = ? COLLATE NOCASE)", (target["username"],))
        c.execute("DELETE FROM history_accounts WHERE username = ? COLLATE NOCASE", (target["username"],))   # 0.9.7: a new user with the same name never gets their plays
        from .comments import leave, sweep
        leave(c, target["username"])
        for table in USER_TABLES:
            c.execute("DELETE FROM %s WHERE owner = ?" % table, (target["username"],))  # nosec B608 (fixed table names)
        sweep(c)   # 0.9.7: what the others wrote under their reviews
        leavers.drop_rows(c, target["username"])   # 0.9.8: all in one step, keys and requests too
        c.commit()
    end_sessions(target["username"])
    leavers.finish(target["username"])   # files, plays, an import still running, what is in memory
    notes = [medialinks.revoke(target["username"], s, k, at) for s, (k, at) in keys.items()]
    log("security", "User %s deleted with everything of theirs in Reviewarr" % target["username"], "warn")
    return jsonify(ok=True, note=" ".join(n for n in notes if n))


@bp.post("/api/users/role")
@admin_required
def users_role():
    b = json_body()
    target, role = get_user(_text(b.get("username")).strip()), b.get("role")
    if not target or role not in ("admin", "user"):
        return jsonify(ok=False, msg="Invalid request"), 400
    problem = reauth_problem(b, "change a role")
    if problem:
        return jsonify(ok=False, msg=problem, reauth=True), 403
    if target["role"] == "admin" and role == "user" and not _others_left(target):
        return jsonify(ok=False, msg="At least one admin who can sign in is needed"), 400
    with db() as c:
        # one statement checks and demotes (audit 0.8.0): two demotions at once can never leave no admin
        done = c.execute("""UPDATE users SET role = ? WHERE username = ?
                            AND (? = 'admin' OR role != 'admin' OR """ + ABLE + " > 0)",  # nosec B608 (fixed text)
                         (role, target["username"], role, target["username"])).rowcount
        c.commit()
    if not done:
        return jsonify(ok=False, msg="At least one admin who can sign in is needed"), 400
    me = current_user() or {}
    end_sessions(target["username"], keep_current=me.get("username", "").lower() == target["username"].lower())
    from .invites import forget, forget_by
    n = forget(target["username"]) + (forget_by(target["username"]) if role == "user" else 0)
    cookie = {"csrf": session["csrf"]} if me.get("username", "").lower() == target["username"].lower() else {}
    log("security", "Role of %s changed to %s%s" % (target["username"], role, " (unused invites cancelled: %d)" % n if n else ""), "warn")
    return jsonify(ok=True, **cookie)


@bp.post("/api/users/tautulli")
@admin_required
def users_tautulli():
    """Which Tautulli user's history is this Reviewarr user's (each one sees only their own)."""
    b = json_body()
    target = get_user(_text(b.get("username")).strip())
    tid = str(b.get("tautulli_user") or "").strip()
    if not target or (tid and not re.fullmatch(r"\d{1,12}", tid)):
        return jsonify(ok=False, msg="Invalid request"), 400
    from .history import Shared, set_person
    try:
        set_person(target["username"], "tautulli_user", tid, shared=b.get("shared") is True)
    except Shared as e:
        return jsonify(ok=False, need="shared", msg=str(e)), 409
    log("security", "Tautulli history of %s set to %s" % (target["username"], tid or "none"))
    return jsonify(ok=True)


@bp.post("/api/users/tracearr")
@admin_required
def users_tracearr():
    """0.8.10: which Tracearr identity's history is this Reviewarr user's (each one sees only their own)."""
    from .tracearr import UUID
    b = json_body()
    target = get_user(_text(b.get("username")).strip())
    tid = str(b.get("tracearr_user") or "").strip().lower()
    if not target or (tid and not UUID.fullmatch(tid)):
        return jsonify(ok=False, msg="Invalid request"), 400
    from .history import Shared, set_person
    try:
        set_person(target["username"], "tracearr_user", tid, shared=b.get("shared") is True)
    except Shared as e:
        return jsonify(ok=False, need="shared", msg=str(e)), 409
    log("security", "Tracearr history of %s set to %s" % (target["username"], tid or "none"))
    return jsonify(ok=True)


@bp.post("/api/users/password")
def users_password():
    me = current_user()
    b = json_body()
    if not me:
        return jsonify(ok=False, msg="Not signed in"), 400
    if temp_expired(me):
        return jsonify(ok=False, msg="This temporary password has expired: ask an admin for a new one"), 401
    wait = throttled(me["username"])
    if wait:
        return jsonify(ok=False, msg=wait), 429
    if not check_password_hash(me["pw"], _text(b.get("current"))[:256]):
        failed(me["username"], "password change")
        return jsonify(ok=False, msg="Current password is wrong"), 400
    new = _text(b.get("new"))
    problem = password_problem(new, me["username"])
    if problem:
        return jsonify(ok=False, msg=problem), 400
    if check_password_hash(me["pw"], new[:256]):
        return jsonify(ok=False, msg="Choose a password different from the current one"), 400
    if me["mfa_enabled"] and not verify_second_factor(me, b.get("code")):   # last: a code works once
        failed(me["username"], "two-factor code to change the password")
        return jsonify(ok=False, msg=code_problem(me, "Wrong two-factor code"), code=True), 400
    succeeded(me["username"])
    if not _new_password(me["username"], new, 0, "", was=me):
        return _changed_meanwhile()
    end_sessions(me["username"], keep_current=True)   # this browser stays signed in, the others are signed out
    log("security", "Password changed (other devices signed out)")
    return jsonify(ok=True, csrf=session["csrf"])


def _as_before(me):
    """(SQL, values): only while the account and this session are what they were when the request was checked. A password
    takes a while to check: a session closed meanwhile (a temporary password given by an admin) must not write any more."""
    return (" AND pw = ? AND epoch = ? AND created = ? AND role = ? AND EXISTS (SELECT 1 FROM sessions s WHERE s.sid = ? AND s.username = users.username)",
            (me["pw"], me["epoch"], me["created"], me["role"], _sid_hash(session.get("sid") or "")))


def _changed_meanwhile():
    g.pop("rv_user", None)
    return jsonify(ok=False, msg=GONE_MSG, login=True), 401


def _new_password(username, password, must, until, was=None, **kw):
    """0.8.13 (hardening): a password set another way ends an unused invite (a link still around, in a forwarded or
    shared mailbox, could otherwise set the password again and sign in as that user). 0.9.8: in the same step.
    was: the account as it was when its owner was checked (_as_before). False when it is not the same any more."""
    from .invites import _ensure
    hashed = generate_password_hash(password)
    same, vals = _as_before(was) if was else ("", ())
    with db() as c:
        _ensure(c)
        if not c.execute("UPDATE users SET pw = ?, must_change = ?, temp_until = ? WHERE username = ?" + same, (hashed, must, until, username, *vals)).rowcount:  # nosec B608 (fixed text)
            c.commit()
            return False
        n = c.execute("DELETE FROM invites WHERE username = ?", (username,)).rowcount
        c.commit()
    if n:
        log("security", "Unused invite of %s cancelled: the password was set another way" % username, **kw)
    return True


def temporary_password():
    """A temporary password that follows the rules (letters, numbers, a special character)."""
    return "%s-%s-%d!" % (secrets.token_urlsafe(5), secrets.token_urlsafe(5), secrets.randbelow(90) + 10)


@bp.post("/api/users/set-password")
@admin_required
def users_set_password():
    """An admin gives another user a temporary password (to be changed at the next sign-in); asks the admin's own
    password again. The user is signed out everywhere."""
    b = json_body()
    problem = reauth_problem(b, "temporary password")
    if problem:
        return jsonify(ok=False, msg=problem), 403
    target = get_user(_text(b.get("username")).strip())
    if not target:
        return jsonify(ok=False, msg="User not found"), 404
    temp = temporary_password()
    _new_password(target["username"], temp, 1, _temp_until())
    end_sessions(target["username"])
    forget_waits(target["username"])   # who tried to guess the old one does not keep them out of the new one
    log("security", "Temporary password set for %s by an admin" % target["username"], "warn")
    return jsonify(ok=True, password=temp, hours=TEMP_HOURS)


def _temp_until():
    from datetime import datetime, timedelta, timezone
    return (datetime.now(timezone.utc) + timedelta(hours=TEMP_HOURS)).isoformat(timespec="seconds")


@bp.post("/api/users/reset-mfa")
@admin_required
def users_reset_mfa():
    """Turns off someone's 2FA; asks the admin's own password (and code) again, like the temporary password."""
    b = json_body()
    problem = reauth_problem(b, "reset two-factor authentication")
    if problem:
        return jsonify(ok=False, msg=problem), 403
    target = get_user(_text(b.get("username")).strip())
    if not target:
        return jsonify(ok=False, msg="User not found"), 404
    with db() as c:
        c.execute("UPDATE users SET mfa_secret = '', mfa_enabled = 0, recovery = '[]' WHERE username = ?", (target["username"],))
        c.commit()
    me = current_user() or {}
    end_sessions(target["username"], keep_current=me.get("username", "").lower() == target["username"].lower())
    log("security", "Two-factor authentication reset for %s by an admin" % target["username"], "warn")
    return jsonify(ok=True, **({"csrf": session["csrf"]} if me.get("username", "").lower() == target["username"].lower() else {}))


# --------------------------------------------------------------------------
# Routes: two-factor authentication for the signed-in user
# --------------------------------------------------------------------------
_mfa_setup = {}   # session hash -> (encrypted secret being set up, time): kept on the server, never in the cookie


def _mfa_key():
    return _sid_hash(session.get("sid") or "")


@bp.post("/api/mfa/setup")
def mfa_setup():
    """Starts turning 2FA on: asks the password first (a stolen session cannot lock the owner out)."""
    me = current_user()
    if not me:
        return jsonify(ok=False, msg="Sign in first"), 400
    if me["mfa_enabled"]:
        return jsonify(ok=False, msg="Two-factor authentication is already on"), 400
    problem = reauth_problem(json_body(), "turn on two-factor authentication")
    if problem:
        return jsonify(ok=False, msg=problem, reauth=True), 403
    secret = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
    for k in [k for k, v in list(_mfa_setup.items()) if time.time() - v[1] > 900]:
        _mfa_setup.pop(k, None)
    if len(_mfa_setup) > 1000:   # only signed-in users after their password: never full in practice
        for k in sorted(_mfa_setup, key=lambda k: _mfa_setup[k][1])[:500]:
            _mfa_setup.pop(k, None)
    _mfa_setup[_mfa_key()] = (encrypt(secret), time.time())
    uri = "otpauth://totp/%s:%s?secret=%s&issuer=%s&digits=6&period=30" % (ISSUER, me["username"], secret, ISSUER)
    try:
        import segno
        qr = segno.make(uri, error="m").svg_data_uri(scale=5, dark="#000", light="#fff")
    except Exception:  # noqa: BLE001
        qr = ""
    return jsonify(ok=True, secret=secret, uri=uri, qr_img=qr)


@bp.post("/api/mfa/enable")
def mfa_enable():
    me = current_user()
    pending, at = _mfa_setup.get(_mfa_key(), ("", 0))
    if not me or not pending or time.time() - at > 900:
        return jsonify(ok=False, msg="Start the setup again"), 400
    wait = throttled(me["username"])
    if wait:
        return jsonify(ok=False, msg=wait), 429
    secret = decrypt(pending)
    step = totp_check(secret, _text(json_body().get("code")))
    if not step:
        failed(me["username"], "two-factor setup")
        return jsonify(ok=False, msg="Wrong code. Check the time on your phone and try again."), 400
    codes, hashes = new_recovery_codes()
    same, vals = _as_before(me)
    with db() as c:
        done = c.execute("UPDATE users SET mfa_secret = ?, mfa_enabled = 1, mfa_last = ?, recovery = ? WHERE username = ? AND mfa_enabled = 0" + same,  # nosec B608 (fixed text)
                         (encrypt(secret, name=for_mfa(me["username"])), step, json.dumps(hashes), me["username"], *vals)).rowcount
        c.commit()
    _mfa_setup.pop(_mfa_key(), None)
    if not done:
        return _changed_meanwhile()
    end_sessions(me["username"], keep_current=True)
    log("security", "Two-factor authentication turned on")
    return jsonify(ok=True, recovery=codes, csrf=session["csrf"])


@bp.post("/api/mfa/disable")
def mfa_disable():
    me = current_user()
    b = json_body()
    if not me or not me["mfa_enabled"]:
        return jsonify(ok=False, msg="Two-factor authentication is off"), 400
    wait = throttled(me["username"])
    if wait:
        return jsonify(ok=False, msg=wait), 429
    right = check_password_hash(me["pw"], _text(b.get("password"))[:256])
    if not right or not verify_second_factor(me, b.get("code")):
        failed(me["username"], "two-factor change")
        return jsonify(ok=False, msg=code_problem(me, "Wrong password or code") if right else "Wrong password or code"), 400
    succeeded(me["username"])
    same, vals = _as_before(me)
    with db() as c:
        done = c.execute("UPDATE users SET mfa_secret = '', mfa_enabled = 0, recovery = '[]' WHERE username = ?" + same, (me["username"], *vals)).rowcount  # nosec B608 (fixed text)
        c.commit()
    if not done:
        return _changed_meanwhile()
    end_sessions(me["username"], keep_current=True)
    log("security", "Two-factor authentication turned off", "warn")
    return jsonify(ok=True, csrf=session["csrf"])


@bp.post("/api/mfa/recovery")
def mfa_recovery():
    me = current_user()
    b = json_body()
    if not me or not me["mfa_enabled"]:
        return jsonify(ok=False, msg="Two-factor authentication is off"), 400
    problem = reauth_problem(b, "new recovery codes")
    if problem:
        return jsonify(ok=False, msg=problem, reauth=True), 400
    codes, hashes = new_recovery_codes()
    same, vals = _as_before(me)
    with db() as c:
        done = c.execute("UPDATE users SET recovery = ? WHERE username = ? AND mfa_enabled = 1" + same, (json.dumps(hashes), me["username"], *vals)).rowcount  # nosec B608 (fixed text)
        c.commit()
    if not done:
        return _changed_meanwhile()
    log("security", "New recovery codes made")
    return jsonify(ok=True, recovery=codes)


# --------------------------------------------------------------------------
# Command line (on the server: proof of ownership)
# --------------------------------------------------------------------------
def cli_reset_password(username):
    u = get_user(username)
    if not u:
        return None
    temp = temporary_password()
    _new_password(u["username"], temp, 1, _temp_until(), user="", ip="")
    with db() as c:
        c.execute("DELETE FROM sessions WHERE username = ?", (u["username"],))
        c.execute("DELETE FROM devices WHERE username = ?", (u["username"],))
        c.commit()
    forget_waits(u["username"])
    log("security", "Temporary password set for %s from the command line" % u["username"], "warn")
    return temp


def cli_reset_2fa(username):
    u = get_user(username)
    if not u:
        return False
    with db() as c:
        c.execute("UPDATE users SET mfa_secret = '', mfa_enabled = 0, recovery = '[]' WHERE username = ?", (u["username"],))
        c.execute("DELETE FROM sessions WHERE username = ?", (u["username"],))
        c.execute("DELETE FROM devices WHERE username = ?", (u["username"],))
        c.commit()
    log("security", "Two-factor authentication reset for %s from the command line" % u["username"], "warn")
    return True
