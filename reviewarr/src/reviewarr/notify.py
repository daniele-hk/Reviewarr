"""Notifications: channels (sent through Apprise), followed titles, per-user rules, in-app notices.

Channel addresses carry tokens: they are stored encrypted with the master key, never sent back to the page,
and every error message is redacted before it reaches the page or the log."""
import contextvars
import json
import logging
import os
import re
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta, timezone

from .db import change_prefs, db, get_prefs
from .secretbox import decrypt, encrypt, for_channel
from .util import DATA, local_now, masking, now, redact, register_own, write_file

KINDS = ("discord", "telegram", "ntfy", "email", "apprise")
RULES = ("episodes", "cinema", "digital", "digest", "review", "season", "recap", "headlines",
         # 0.8.10: what used to ring only the bell reaches the channels too; the admin_* rows are for admins
         "requests", "leaving", "reports", "comments", "admin_requests", "admin_care", "admin_issues", "admin_tracearr", "admin_ai", "admin_update")
ADMIN_RULES = ("admin_requests", "admin_care", "admin_issues", "admin_tracearr", "admin_ai", "admin_update")
DEFAULT_RULES = {
    "episodes": {"on": True, "app": True, "channels": ["*"]},
    "cinema": {"on": True, "app": True, "days": 7, "channels": ["*"]},
    "digital": {"on": True, "app": True, "channels": ["*"]},
    "digest": {"on": False, "app": True, "channels": ["*"]},
    "review": {"on": True, "app": True, "days": 2, "channels": ["*"]},
    "season": {"on": True, "app": True, "channels": ["*"]},
    "recap": {"on": True, "app": True, "channels": ["*"]},   # 0.9.1: the year in review, once a year
    "headlines": {"on": True, "app": True, "channels": ["*"]},
    "requests": {"on": True, "app": True, "channels": ["*"]},
    "leaving": {"on": True, "app": True, "channels": ["*"]},
    "reports": {"on": True, "app": True, "channels": ["*"]},
    "comments": {"on": True, "app": True, "channels": ["*"]},   # 0.9.7: under the reviews people share
    "admin_requests": {"on": True, "app": True, "channels": ["*"]},
    "admin_care": {"on": True, "app": True, "channels": ["*"]},
    "admin_issues": {"on": True, "app": True, "channels": ["*"]},
    "admin_tracearr": {"on": True, "app": True, "channels": ["*"]},
    "admin_ai": {"on": True, "app": True, "channels": ["*"]},
    "admin_update": {"on": True, "app": True, "channels": ["*"]},
    "quiet": {"on": True, "from": "23:00", "to": "08:00"},
    "autofollow": {"on": False},
}
DAY_CHOICES = (1, 2, 3, 5, 7, 14, 30)
# Custom Apprise addresses (admins only): an allowlist of remote notification services. Schemes that act on the machine
# itself (file, syslog, dbus, desktop notifications...) are never accepted.
APPRISE_SCHEMES = {
    "apprise", "apprises", "bark", "barks", "discord", "gotify", "gotifys", "hassio", "hassios", "ifttt", "join", "json", "jsons",
    "mailto", "mailtos", "matrix", "matrixs", "mmost", "mmosts", "msteams", "ntfy", "ntfys", "pbul", "pover", "pushed", "rocket",
    "rockets", "signal", "signals", "slack", "tgram", "twilio", "whatsapp", "xml", "xmls", "form", "forms", "zulip", "lametric",
    "lametrics", "line", "nctalk", "nctalks", "ncloud", "nclouds", "opsgenie", "pagerduty", "pushme", "spush", "threema", "wxteams",
}
MAX_CHANNELS = 10
MAX_FOLLOWS = 500
PER_ROUND = 20      # messages to one user every ten minutes
_lock = threading.Lock()
_tick = {"at": 0.0}


# --------------------------------------------------------------------------
# Channels
# --------------------------------------------------------------------------
class ChannelError(ValueError):
    pass


def _host_ok(host):
    return bool(re.fullmatch(r"[A-Za-z0-9.-]{1,253}(:\d{1,5})?", host or ""))


def _ntfy_public(host):
    """A ntfy server of a user (not an admin) must be on the internet: notifications cannot be used to probe the local network."""
    from .netguard import NetError, vetted
    m = re.fullmatch(r"(.+?)(?::(\d+))?", host)
    try:
        vetted(m.group(1), int(m.group(2) or 0))
        return True
    except NetError:
        return False


ICON_RE = re.compile(r"https://[^\s\"'<>]{4,500}")


def with_params(url, **params):
    """The same Apprise address with some query parameters set (None removes one)."""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
    p = urlsplit(url)
    q = dict(parse_qsl(p.query, keep_blank_values=True))
    for k, v in params.items():
        if v is None:
            q.pop(k, None)
        else:
            q[k] = v
    return urlunsplit((p.scheme, p.netloc, p.path, urlencode(q), p.fragment))


def icon_params(kind, icon):
    """Apprise sends its own logo by default: never, unless the user picked an icon."""
    if icon and not ICON_RE.fullmatch(icon):
        raise ChannelError("The icon must be an https:// address of an image on the internet")
    if kind == "discord":
        return {"avatar": "yes", "avatar_url": icon} if icon else {"avatar": "no", "avatar_url": None}
    if kind == "ntfy":
        return {"image": "yes", "avatar_url": icon} if icon else {"image": "no", "avatar_url": None}
    return {}


def build_url(kind, f, admin):
    """The Apprise address for the form fields, and a hint that is safe to show (no tokens)."""
    if not isinstance(f, dict):   # a list, a number or a string sent on purpose gave a 500 (0.8.13, hardening)
        raise ChannelError("Fill in the details of the channel")
    f = {k: str(v or "").strip() for k, v in f.items()}
    url, hint = _build_url(kind, f, admin)
    extra = icon_params(kind, f.get("icon", ""))
    return (with_params(url, **extra) if extra else url), hint


def _build_url(kind, f, admin):
    if kind == "discord":
        m = re.fullmatch(r"https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/(\d{5,25})/([A-Za-z0-9_\-]{20,100})/?", f.get("webhook", ""))
        if not m:
            raise ChannelError("Paste the whole webhook address from Discord (Server settings › Integrations › Webhooks › Copy webhook URL)")
        return "discord://%s/%s/" % m.groups(), "Discord webhook …%s" % m.group(1)[-4:]
    if kind == "telegram":
        tok, chat = f.get("token", ""), f.get("chat", "")
        if not re.fullmatch(r"\d{5,15}:[A-Za-z0-9_\-]{20,60}", tok):
            raise ChannelError("The bot token looks wrong: it is the long code BotFather gave you (numbers, a colon, then letters)")
        if not re.fullmatch(r"-?\d{3,20}|@[A-Za-z0-9_]{4,40}", chat):
            raise ChannelError("The chat id is a number (it can start with a minus) or a public @channel name")
        return "tgram://%s/%s/" % (tok, chat), "Telegram chat %s" % (chat if chat.startswith("@") else "…" + chat[-4:])
    if kind == "ntfy":
        server = (f.get("server") or "https://ntfy.sh").rstrip("/")
        m = re.fullmatch(r"(https?)://([^/\s]+)", server)
        if not m or not _host_ok(m.group(2)):
            raise ChannelError("The server must be an address like https://ntfy.sh")
        if not admin and not _ntfy_public(m.group(2)):   # one message whatever the reason (no hints about the network)
            raise ChannelError("This server cannot be used: only ntfy servers on the internet (an admin can use a local one)")
        topic = f.get("topic", "")
        if not re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", topic):
            raise ChannelError("The topic can only use letters, numbers, - and _")
        token = f.get("token", "")
        if token and not re.fullmatch(r"[A-Za-z0-9_\-]{8,80}", token):
            raise ChannelError("The access token looks wrong")
        url = "%s://%s/%s" % ("ntfys" if m.group(1) == "https" else "ntfy", m.group(2), topic)
        if token:
            url += "?token=" + token
        return url, "ntfy on %s" % m.group(2)
    if kind == "email":
        return _email_url(f, admin)
    if kind == "apprise":
        if not admin:
            raise ChannelError("Only an admin can add a custom Apprise address")
        url = f.get("url", "")
        parts = [p for p in re.split(r"[,\s]+", url) if p]   # Apprise accepts several addresses in one: each is checked
        schemes = []
        for part in parts:
            m = re.fullmatch(r"([A-Za-z][A-Za-z0-9+.\-]{1,20})://\S{1,1000}", part)
            if not m or m.group(1).lower() not in APPRISE_SCHEMES:
                raise ChannelError("Use an Apprise address for a notification service, like pover://user@token")
            if _names_file(part):
                raise ChannelError("This address names a file to read (template, attach, config): that is not allowed here")
            schemes.append(m.group(1).lower())
        if not parts or len(parts) > 5 or len(url) > 1000:
            raise ChannelError("Use an Apprise address for a notification service, like pover://user@token")
        return " ".join(parts), "Apprise · %s" % ", ".join(sorted(set(schemes)))
    raise ChannelError("Unknown kind of channel")


_FILES = {"template", "attach", "attachment", "config", "include"}


def _names_file(url):
    """Whether an Apprise address has a parameter that reads a file, however it is written: Apprise splits at ; too, and
    reads names with %xx in them."""
    from urllib.parse import unquote_plus
    for part in re.split(r"[?&;]", str(url or "").replace("%3f", "?").replace("%3F", "?").replace("%26", "&").replace("%3b", ";").replace("%3B", ";")):
        name = part.split("=", 1)[0]
        for _ in range(3):
            name = unquote_plus(name)
        if name.strip().lower().lstrip("+-:") in _FILES:
            return True
    return False


_USUAL = {"mailto": {25, 465, 587}, "mailtos": {25, 465, 587}, "lametric": {8080, 4343}, "lametrics": {8080, 4343}}   # ports of the services that are not a web page


_saying = contextvars.ContextVar("reviewarr_saying", default=None)   # Apprise sends from a thread of its own, which carries this along


class _Said(logging.Handler):
    """What Apprise logs for this very message: its log is one for everybody, and the line of somebody else's channel could
    be shown to this user."""

    def __init__(self):
        super().__init__(logging.WARNING)
        self.lines = []

    def emit(self, record):
        if _saying.get() is self:
            self.lines.append(record.getMessage())


def _clean(text):
    text = re.sub(r"[A-Za-z][A-Za-z0-9+.\-]{1,20}://\S+", "[address]", redact(text or ""))
    return text.strip()[:200]


NOT_LOCAL = "This server cannot be used: only ntfy servers on the internet (an admin can use a local one)"
AT_HOME = "This server is on the home network of Reviewarr: only an admin's channel can use it"
NOT_LOCAL_MAIL = "This mail server cannot be used: only mail servers on the internet (an admin can use a local one)"
NOT_LOCAL_APPRISE = ("Stopped: Apprise was sent to an address that is not the server written in the channel "
                     "(a redirect, or a server given elsewhere in the address). Write that server as the address itself.")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){0,8}\.[A-Za-z]{2,24}")
MAIL_PORTS = {"ssl": 465, "starttls": 587, "none": 25}


def _email_url(f, admin):
    """0.6.8: an email channel. Sent by Reviewarr itself (smtplib through netguard), never by Apprise, so the connection
    goes to the checked address. The details are kept as one encrypted value, like the other channels."""
    host = f.get("server", "").lower().removeprefix("smtp://").removeprefix("smtps://").strip("/")
    if not re.fullmatch(r"[a-z0-9-]{1,63}(?:\.[a-z0-9-]{1,63}){0,8}", host):
        raise ChannelError("The server must be a name like smtp.gmail.com (no port, no address)")
    sec = f.get("security") or "starttls"
    if sec not in MAIL_PORTS:
        raise ChannelError("Choose the security of the connection")
    port = f.get("port") or str(MAIL_PORTS[sec])
    if not re.fullmatch(r"[0-9]{1,5}", port) or not 0 < int(port) < 65536:
        raise ChannelError("The port must be a number, usually 587 (STARTTLS) or 465 (SSL/TLS)")
    port = int(port)
    user, password = f.get("user", ""), f.get("password", "")
    if len(user) > 200 or len(password) > 200 or re.search(r"[\x00-\x1f\x7f]", user + password):
        raise ChannelError("The user name or the password look wrong")
    if password and not user:
        raise ChannelError("Enter the user name of the password")
    if sec == "none":
        if not admin:
            raise ChannelError("Only an admin can send email without encryption (a relay on the home network)")
        if password:
            raise ChannelError("A password is never sent without encryption: choose STARTTLS or SSL/TLS")
    to, frm = f.get("to", ""), f.get("from", "") or (user if EMAIL_RE.fullmatch(user) else "")
    if not EMAIL_RE.fullmatch(to):
        raise ChannelError("Enter the address the notifications go to, like you@example.com")
    if not EMAIL_RE.fullmatch(frm):
        raise ChannelError("Enter the sender address, like reviewarr@example.com")
    if not admin and not _ntfy_public("%s:%d" % (host, port)):
        raise ChannelError(NOT_LOCAL_MAIL)
    register_own(password)
    cfg = {"host": host, "port": port, "sec": sec, "user": user, "password": password, "from": frm, "to": to}
    name, dom = to.split("@", 1)
    return "rvmail://" + json.dumps(cfg, separators=(",", ":")), "Email to %s…@%s via %s" % (name[:1], dom, host)


MAIL_TOTAL, MAIL_SAYS = 45, 64 * 1024   # seconds and bytes for one email


class _Lines:
    """The answers of a mail server, line by line, counted for the whole connection (box.said)."""

    def __init__(self, f, box):
        self._f, self._box = f, box

    def readline(self, n=-1):
        line = self._f.readline(n)
        self._box.said += len(line)
        if self._box.said > MAIL_SAYS:
            raise OSError("The mail server says too much")
        return line

    def close(self):
        self._f.close()


def _send_email(url, title, body, local_ok):
    import smtplib
    import ssl
    from email.message import EmailMessage
    from email.utils import formatdate, make_msgid
    from . import netguard
    try:
        cfg = json.loads(url.split("://", 1)[1])
        host, port, sec = cfg["host"], int(cfg["port"]), cfg["sec"]
        if sec not in MAIL_PORTS or not EMAIL_RE.fullmatch(cfg["to"]) or not EMAIL_RE.fullmatch(cfg["from"]):
            raise ValueError
    except (ValueError, KeyError, TypeError, IndexError):
        return False, "This channel is damaged: remove it and add it again"
    if sec == "none" and not local_ok:
        return False, "Paused: only an admin can send email without encryption"
    allow = {(host, port)} if local_ok else None   # an admin's own mail server: that exact host and port only
    msg = EmailMessage()
    msg["Subject"] = re.sub(r"[\r\n]+", " ", title)[:250]
    msg["From"], msg["To"] = cfg["from"], cfg["to"]
    msg["Date"], msg["Message-ID"] = formatdate(localtime=True), make_msgid(domain=cfg["from"].split("@", 1)[1])
    msg.set_content(body[:20000])
    ctx = ssl.create_default_context()   # certificates and host names checked

    limit = netguard.Deadline(MAIL_TOTAL)   # the whole exchange, however slowly the server answers

    class Timed:
        """The TLS settings as smtplib uses them, with every handshake inside the time limit."""
        def wrap_socket(self, sock, server_hostname=None):
            return limit.wrap(ctx, sock, server_hostname)

    class Short:
        """What the server says, at most MAIL_SAYS bytes in all: smtplib keeps every line of an answer."""
        said = 0

        def getreply(self):
            if self.file is None:
                self.file = _Lines(self.sock.makefile("rb"), self)
            return super().getreply()

    class Plain(Short, smtplib.SMTP):
        def _get_socket(self, h, p, timeout):
            return limit.add(netguard.connect(h, p, timeout, allow))

    class Tls(Short, smtplib.SMTP_SSL):
        def _get_socket(self, h, p, timeout):
            return limit.wrap(ctx, limit.add(netguard.connect(h, p, timeout, allow)), self._host)
    try:
        with (Tls(host, port, timeout=20, context=ctx) if sec == "ssl" else Plain(host, port, timeout=20)) as s:
            if sec == "starttls":
                s.starttls(context=Timed())
            if cfg.get("user") and sec != "none":
                s.login(cfg["user"], cfg.get("password") or "")
            s.send_message(msg)
        return True, "Sent"
    except smtplib.SMTPAuthenticationError:
        return False, "The mail server refused the user name or password (Gmail and Outlook want an app password)"
    except smtplib.SMTPNotSupportedError:
        return False, "The mail server does not offer STARTTLS here: try SSL/TLS on port 465"
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused):
        return False, "The mail server refused the sender or the recipient"
    except netguard.NetError as e:
        if str(e) == netguard.OWN_MSG:
            return False, AT_HOME
        return False, NOT_LOCAL_MAIL if not local_ok else "Could not connect to the mail server (check the server and the port)"
    except ssl.SSLError:
        return False, "The secure connection failed (check the port and the security: 587 = STARTTLS, 465 = SSL/TLS)"
    except (smtplib.SMTPException, OSError, ValueError):
        return False, "Could not connect to the mail server (check the server, the port and the security)"
    finally:
        limit.cancel()


def _send_ntfy(url, title, body, local_ok):
    """ntfy is sent by Reviewarr itself (JSON publish), through netguard: the connection goes to the address that was
    checked, redirects included, so a user's server name cannot be turned towards the local network (0.6.1)."""
    import urllib.error
    from urllib.parse import parse_qsl, urlsplit
    from . import netguard
    p = urlsplit(url)
    q = dict(parse_qsl(p.query))
    msg = {"topic": p.path.strip("/"), "title": title[:250], "message": body[:1900]}
    if q.get("image") == "yes" and ICON_RE.fullmatch(q.get("avatar_url") or ""):
        msg["icon"] = q["avatar_url"]
    headers = {"Content-Type": "application/json", "User-Agent": "Reviewarr"}
    if q.get("token"):
        headers["Authorization"] = "Bearer " + q["token"]
    base = "%s://%s/" % ("https" if p.scheme == "ntfys" else "http", p.netloc)
    allow = {netguard.origin(base)} if local_ok else None   # an admin's own server: that exact host and port only
    try:
        with netguard.open_url(base, headers, 15, allow, data=json.dumps(msg).encode(), method="POST", max_bytes=64 * 1024, total=30) as r:
            r.read(2000)
        return True, "Sent"
    except urllib.error.HTTPError as e:
        code = e.code
        e.close()
        if code in (401, 403):
            return False, "The service refused the token or webhook (unauthorized)"
        if code == 404:
            return False, "The service does not know this webhook, chat or topic (not found)"
        return False, "The service did not accept the message (check the details)"
    except netguard.NetError as e:
        if str(e) == netguard.OWN_MSG:
            return False, AT_HOME
        return False, NOT_LOCAL if not local_ok else "Could not connect to the service (check the server address and that it is reachable)"
    except (OSError, ValueError):
        return False, "Could not connect to the service (check the server address and that it is reachable)"


_LINES = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")


def _secrets(url):
    """The address of a channel never reaches a log line, and neither do the pieces that are its secret (a webhook's
    token on its own, as Discord writes it in its errors; the password of an email)."""
    url = str(url or "")
    out = [url] + [p for p in re.split(r"[/:@?&=]+", url) if len(p) >= 16 and "." not in p]
    if url.startswith("rvmail://"):
        try:
            out.append(str(json.loads(url.split("://", 1)[1]).get("password") or ""))
        except (ValueError, AttributeError):
            pass
    return out


def _mask(url):
    """The same, for the rest of this web request."""
    for v in _secrets(url):
        register_own(v)


def send(url, title, body, local_ok=True):
    """(ok, message); never raises: a title no service can carry must not stop the queue."""
    from .netguard import own_allowed
    with masking(_secrets(url)):
        old = own_allowed.set(bool(local_ok))   # a server at home reached by its public name: an admin's channels only
        try:
            ok, msg = _send(url, _LINES.sub(" ", str(title or "")), str(body or ""), local_ok)
            return ok, redact(msg)
        except Exception as e:  # noqa: BLE001
            from .logs import log
            from .util import describe
            log("app", "Notification not sent: %s" % describe(e), "warn")
            return False, "Sending failed (the log has the details)"
        finally:
            own_allowed.reset(old)


def _send(url, title, body, local_ok=True):
    """(ok, message). Errors are reduced to a short reason without addresses or tokens.
    local_ok=False (a channel of a user who is not an admin): ntfy only to internet servers, and only the kinds a user
    may create (Discord, Telegram, ntfy): a custom Apprise channel of an admin who became a user stays paused."""
    scheme = (url or "").split("://", 1)[0].lower()
    if scheme in ("ntfy", "ntfys"):
        return _send_ntfy(url, title, body, local_ok)
    if scheme == "rvmail":
        return _send_email(url, title, body, local_ok)
    if not local_ok and scheme not in ("discord", "tgram"):
        return False, "Paused: only an admin can use this kind of channel"
    if scheme == "discord":   # words of another user (a comment, a report) never ping anybody
        title, body = title.replace("@", "@\u200b"), body.replace("@", "@\u200b")
    try:
        import apprise
    except ImportError:
        return False, "Apprise is not installed in this container"
    from . import netguard
    a = apprise.Apprise(asset=apprise.AppriseAsset(http_redirects=False))   # a key in a header would follow to another server
    if not a.add(url):
        return False, "This address is not understood by Apprise"
    if not local_ok and len(a) != 1:   # another service hidden behind a Discord or Telegram address
        return False, "Paused: only an admin can use this kind of channel"
    if _names_file(url):
        return False, "This channel names a file to read: remove it and add it again without that part"
    # 0.8.13 (hardening): Apprise connects through the network guard. Only the servers an admin wrote in the address (as
    # Apprise reads them: host, and port when given) may be on the local network; anything else it reaches (a redirect,
    # mailto's smtp=, another service) must be on the internet. A user's Discord or Telegram: internet only.
    hosts = {}
    for s in (a if local_ok else ()):
        port = getattr(s, "port", None)
        hosts.setdefault(str(getattr(s, "host", "") or ""), set()).update(
            {port} if isinstance(port, int) and not isinstance(port, bool) else _USUAL.get(scheme) or {443 if getattr(s, "secure", False) else 80})
    out = _Said()
    apprise.logger.addHandler(out)
    mine = _saying.set(out)
    with netguard.guarded(hosts) as g:
        try:
            ok = bool(a.notify(title=title[:250], body=body[:1900], body_format=apprise.NotifyFormat.TEXT))
        except Exception as e:  # noqa: BLE001
            from .logs import log
            log("app", "Notification not sent: %s" % _clean(str(e)), "warn")
            ok = False
            if not g["refused"]:
                return False, "Sending failed (the log has the details)"
        finally:
            _saying.reset(mine)
            apprise.logger.removeHandler(out)
    if g["refused"]:
        from .logs import log
        log("security", "Notification stopped: Apprise tried to reach a local address that is not the server of the channel", "warn")
        return False, NOT_LOCAL_APPRISE if local_ok else "This service cannot be used: only services on the internet"
    if ok:
        return True, "Sent"
    lines = [ln for ln in out.lines if ln.strip()]
    reason = _clean(lines[-1]) if lines else ""
    low = reason.lower()
    if re.search(r"\berror=30[1-8]\b", low):
        return False, NOT_LOCAL_APPRISE
    if "connection error" in low or "connectionerror" in low:
        reason = "Could not connect to the service (check the server address and that it is reachable)"
    elif re.search(r"\b(401|403)\b|unauthori[sz]ed|forbidden", low):
        reason = "The service refused the token or webhook (unauthorized)"
    elif re.search(r"\b404\b|not found", low):
        reason = "The service does not know this webhook, chat or topic (not found)"
    return False, reason or "The service did not accept the message (check the details)"


def channels(who, with_secret=False):
    with db() as c:
        rows = c.execute("SELECT id, kind, name, secret, hint, enabled, created, last_ok, last_error, sent FROM channels WHERE owner = ? ORDER BY id",
                         (who,)).fetchall()
    out = []
    for r in rows:
        d = {"id": r[0], "kind": r[1], "name": r[2], "hint": r[4], "enabled": bool(r[5]), "created": r[6], "last_ok": r[7], "last_error": r[8],
             "icon": bool(icon_file(r[0])[0]), "sent": r[9] or 0}
        if with_secret or (r[1] == "discord" and not d["icon"] and r[0] not in _avatar_tried):
            try:
                url = decrypt(r[3], name=for_channel(who))
                _mask(url)
            except Exception:  # noqa: BLE001  another master key: unusable
                url = ""
            if with_secret:
                d["url"] = url
            if r[1] == "discord" and not d["icon"] and url and r[0] not in _avatar_tried:
                threading.Thread(target=fetch_discord_avatar, args=(r[0], url), daemon=True).start()
        out.append(d)
    return out


def add_channel(who, kind, name, fields, admin):
    url, hint = build_url(kind, fields, admin)
    _mask(url)
    name = (str(name or "").strip() or {"discord": "Discord", "telegram": "Telegram", "ntfy": "ntfy", "email": "Email", "apprise": "Apprise"}[kind])[:40]
    with db() as c:
        if c.execute("SELECT COUNT(*) FROM channels WHERE owner = ?", (who,)).fetchone()[0] >= MAX_CHANNELS:
            raise ChannelError("You can keep up to %d channels" % MAX_CHANNELS)
        cur = c.execute("INSERT INTO channels (owner, kind, name, secret, hint, created) VALUES (?,?,?,?,?,?)",
                        (who, kind, name, encrypt(url, name=for_channel(who)), hint, now()))
        c.commit()
    clear_icon(cur.lastrowid)   # 0.9.8: after a restore a number can come round again: never with somebody else's picture
    return cur.lastrowid


def channel_url(who, cid):
    for ch in channels(who, True):
        if ch["id"] == cid:
            return ch
    return None


def mark_channel(cid, ok, msg):
    with db() as c:
        if ok:
            c.execute("UPDATE channels SET last_ok = ?, last_error = '', sent = sent + 1 WHERE id = ?", (now(), cid))
        else:
            c.execute("UPDATE channels SET last_error = ? WHERE id = ?", (_clean(msg), cid))
        c.commit()


def _store_url(who, cid, url):
    register_own(url)
    with db() as c:
        c.execute("UPDATE channels SET secret = ? WHERE id = ? AND owner = ?", (encrypt(url, name=for_channel(who)), cid, who))
        c.commit()


def set_icon_url(who, cid, icon):
    """Changes the icon address of a Discord or ntfy channel ('' = no icon)."""
    ch = channel_url(who, cid)
    if not ch or not ch["url"]:
        raise ChannelError("Channel not found")
    extra = icon_params(ch["kind"], icon)
    if not extra:
        raise ChannelError("This kind of channel has no icon setting here")
    _store_url(who, cid, with_params(ch["url"], **extra))
    clear_icon(cid)


MAGIC = {b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg", b"GIF87a": "image/gif", b"GIF89a": "image/gif"}


def upload_discord_icon(who, cid, data):
    """Sets the picture of the Discord webhook itself (Discord keeps it: no public address needed)."""
    import base64
    import urllib.error
    import urllib.request
    from . import VERSION
    from .util import urlopen
    ch = channel_url(who, cid)
    if not ch or ch["kind"] != "discord" or not ch["url"]:
        raise ChannelError("Only a Discord channel can take an uploaded icon")
    if not data or len(data) > 1024 * 1024:
        raise ChannelError("Use an image up to 1 MB")
    mime = next((m for sig, m in MAGIC.items() if data.startswith(sig)), None)
    if not mime:
        raise ChannelError("Use a PNG, JPG or GIF image")
    m = re.match(r"discord://(\d+)/([A-Za-z0-9_\-]+)/", ch["url"])
    if not m:
        raise ChannelError("This channel cannot be changed")
    body = json.dumps({"avatar": "data:%s;base64,%s" % (mime, base64.b64encode(data).decode())}).encode()
    req = urllib.request.Request("https://discord.com/api/webhooks/%s/%s" % m.groups(), data=body, method="PATCH",
                                 headers={"Content-Type": "application/json", "User-Agent": "DiscordBot (https://github.com/reviewarr, %s)" % VERSION})
    try:
        with urlopen(req, timeout=20) as r:
            r.read()
    except urllib.error.HTTPError as e:
        raise ChannelError("Discord refused the image (HTTP %s)" % e.code) from None
    except Exception as e:  # noqa: BLE001
        log_error = _clean(str(e))
        from .logs import log
        log("app", "Discord icon upload failed: %s" % log_error, "warn")
        raise ChannelError("Discord cannot be reached, try again later") from None
    _store_url(who, cid, with_params(ch["url"], avatar="no", avatar_url=None))   # the webhook's own picture from now on
    clear_icon(cid)
    write_file(os.path.join(ICON_DIR, "%d.%s" % (cid, mime.split("/")[1])), data)   # shown next to the channel


ICON_DIR = os.path.join(DATA, "channel_icons")


def icon_file(cid):
    for ext in ("png", "jpeg", "gif"):
        p = os.path.join(ICON_DIR, "%d.%s" % (int(cid), ext))
        if os.path.exists(p):
            return p, "image/" + ext
    return None, None


_avatar_tried = set()


def fetch_discord_avatar(cid, url):
    """The picture of a Discord webhook (set in Discord, or uploaded before Reviewarr kept a copy): saved once, shown in the list."""
    import urllib.request
    from .util import urlopen
    m = re.match(r"discord://(\d+)/([A-Za-z0-9_\-]+)/", url or "")
    if not m or cid in _avatar_tried:
        return
    _avatar_tried.add(cid)
    try:
        req = urllib.request.Request("https://discord.com/api/webhooks/%s/%s" % m.groups(), headers={"User-Agent": "DiscordBot (https://github.com/reviewarr, 1)"})
        with masking(_secrets(url)), urlopen(req, timeout=15) as r:
            info = json.loads(r.read(100000))
        if not info.get("avatar") or not re.fullmatch(r"(a_)?[0-9a-f]{32}", info["avatar"]):
            return
        with urlopen(urllib.request.Request("https://cdn.discordapp.com/avatars/%s/%s.png?size=128" % (m.group(1), info["avatar"]),
                                            headers={"User-Agent": "Reviewarr"}), timeout=15) as r:
            data = r.read(1024 * 1024 + 1)
        if data.startswith(b"\x89PNG") and len(data) <= 1024 * 1024:
            write_file(os.path.join(ICON_DIR, "%d.png" % cid), data)
    except Exception:  # noqa: BLE001  no picture, or Discord unreachable: the platform logo stays
        pass


def sweep_icons():
    """The pictures of channels that are gone (a user deleted)."""
    if not os.path.isdir(ICON_DIR):
        return
    with db() as c:
        ids = {str(r[0]) for r in c.execute("SELECT id FROM channels")}
    for f in os.listdir(ICON_DIR):
        if f.split(".")[0].isdigit() and f.split(".")[0] not in ids:
            os.remove(os.path.join(ICON_DIR, f))


def clear_icon(cid):
    p, _ = icon_file(cid)
    if p:
        os.remove(p)


def delete_channel(who, cid):
    with db() as c:
        n = c.execute("DELETE FROM channels WHERE owner = ? AND id = ?", (who, cid)).rowcount
        c.commit()
    if n:
        clear_icon(cid)
    return n


def set_channel_enabled(who, cid, on):
    with db() as c:
        n = c.execute("UPDATE channels SET enabled = ? WHERE owner = ? AND id = ?", (1 if on else 0, who, cid)).rowcount
        c.commit()
    return n


# --------------------------------------------------------------------------
# Rules
# --------------------------------------------------------------------------
def rules(who):
    saved = get_prefs(who).get("notify") or {}
    out = {}
    for k, d in DEFAULT_RULES.items():
        r = dict(d)
        r.update({x: y for x, y in (saved.get(k) or {}).items() if x in d})
        out[k] = r
    out["since"] = saved.get("since") or ""
    return out


def _hhmm(v, default):
    v = str(v or "")
    return v if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v) else default


def save_rules(who, data, channel_ids):
    data = data if isinstance(data, dict) else {}
    cur = rules(who)
    out = {"since": cur["since"] or now()}
    for k in RULES:
        r, src = dict(cur[k]), data.get(k) if isinstance(data.get(k), dict) else {}
        if "on" in src:
            r["on"] = bool(src["on"])
        if "app" in src:
            r["app"] = bool(src["app"])
        if "days" in r and "days" in src:
            try:
                d = int(src["days"])
            except (TypeError, ValueError):
                d = r["days"]
            r["days"] = d if d in DAY_CHOICES else r["days"]
        if "channels" in src and isinstance(src["channels"], list):
            r["channels"] = ["*"] if "*" in src["channels"] else [int(x) for x in src["channels"][:MAX_CHANNELS]
                                                                      if re.fullmatch(r"[0-9]{1,15}", str(x)) and int(x) in channel_ids]
        out[k] = r
    q, src = dict(cur["quiet"]), data.get("quiet") if isinstance(data.get("quiet"), dict) else {}
    q["on"] = bool(src.get("on", q["on"]))
    q["from"], q["to"] = _hhmm(src.get("from"), q["from"]), _hhmm(src.get("to"), q["to"])
    out["quiet"] = q
    af = data.get("autofollow") if isinstance(data.get("autofollow"), dict) else {}
    out["autofollow"] = {"on": bool(af.get("on", cur["autofollow"]["on"]))}
    change_prefs(who, lambda p: p.update(notify=out))
    return rules(who)


def in_quiet(q, at=None):
    if not q.get("on"):
        return False
    at = (at or local_now()).strftime("%H:%M")
    a, b = q.get("from", "23:00"), q.get("to", "08:00")
    return (a <= at < b) if a <= b else (at >= a or at < b)


# --------------------------------------------------------------------------
# Followed titles
# --------------------------------------------------------------------------
def fkey_of(kind, tmdb, imdb):
    return "%s:%s" % (kind, ("tmdb" + str(tmdb)) if tmdb else imdb)


def follows(who):
    with db() as c:
        rows = c.execute("SELECT fkey, kind, tmdb, imdb, title, year, poster, item_key, created, muted, steps FROM follows WHERE owner = ? ORDER BY title COLLATE NOCASE",
                         (who,)).fetchall()
    out = [dict(zip(("fkey", "kind", "tmdb", "imdb", "title", "year", "poster", "key", "created", "muted", "steps"), r)) for r in rows]
    for f in out:
        f["steps"] = [s for s in (f["steps"] or "cinema,digital,physical").split(",") if s in STEPS]
    return out


STEPS = ("cinema", "digital", "physical")


def set_steps(who, fkey, steps):
    """The releases of a followed movie to be told about (cinema, digital, physical); at least nothing = muted for releases."""
    steps = [s for s in STEPS if s in (steps or [])]
    with db() as c:
        n = c.execute("UPDATE follows SET steps = ? WHERE owner = ? AND fkey = ?", (",".join(steps) or "none", who, fkey)).rowcount
        c.commit()
    return n, steps


def is_muted(f, at=None):
    m = f.get("muted") or ""
    return m == "forever" or bool(m and m > (at or now()))


def set_muted(who, fkey, days):
    """days: 0 = unmute, -1 = always, otherwise for that many days. The title stays followed."""
    if days == 0:
        val = ""
    elif days < 0:
        val = "forever"
    else:
        from datetime import timezone
        val = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(timespec="seconds")
    with db() as c:
        n = c.execute("UPDATE follows SET muted = ? WHERE owner = ? AND fkey = ?", (val, who, fkey)).rowcount
        c.commit()
    return n, val


def set_follow(who, kind, tmdb, imdb, title, year, poster, item_key, on):
    tmdb = str(tmdb or "").strip()
    imdb = str(imdb or "").strip()
    if kind not in ("movie", "show", "person") or not (re.fullmatch(r"\d{1,10}", tmdb) or (kind != "person" and re.fullmatch(r"tt\d{5,12}", imdb))):
        raise ValueError("This title cannot be followed (no TMDB or IMDb id)")
    if tmdb and not re.fullmatch(r"\d{1,10}", tmdb):
        tmdb = ""
    if imdb and not re.fullmatch(r"tt\d{5,12}", imdb):
        imdb = ""
    if poster and not re.fullmatch(r"/[A-Za-z0-9_\-]+\.(jpg|jpeg|png|webp)", poster):
        poster = ""
    key = fkey_of(kind, tmdb, imdb)
    with db() as c:
        # the same title may have been followed from another page with the other id
        conds = ["fkey = ?"]
        args = [key]
        if tmdb:
            conds.append("(kind = ? AND tmdb = ?)"); args += [kind, tmdb]
        if imdb:
            conds.append("(kind = ? AND imdb = ?)"); args += [kind, imdb]
        c.execute("DELETE FROM follows WHERE owner = ? AND (%s)" % " OR ".join(conds), [who] + args)  # nosec B608
        if on:
            if c.execute("SELECT COUNT(*) FROM follows WHERE owner = ?", (who,)).fetchone()[0] >= MAX_FOLLOWS:
                raise ValueError("You can follow up to %d titles" % MAX_FOLLOWS)
            try:
                year = int(year) if year else None
            except (TypeError, ValueError):
                year = None
            c.execute("INSERT INTO follows (owner, fkey, kind, tmdb, imdb, title, year, poster, item_key, created) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (who, key, kind, tmdb, imdb, str(title or "")[:200] or "Untitled", year, poster, str(item_key or "")[:40], now()))
        c.commit()
    return key


def is_followed(who, kind, tmdb, imdb):
    with db() as c:
        return bool(c.execute("SELECT 1 FROM follows WHERE owner = ? AND kind = ? AND ((tmdb != '' AND tmdb = ?) OR (imdb != '' AND imdb = ?))",
                              (who, kind, str(tmdb or ""), str(imdb or ""))).fetchone())


# --------------------------------------------------------------------------
# Notices (in-app) and delivery
# --------------------------------------------------------------------------
def add_notice(who, kind, title, body, link, dkey, chans, app=True):
    """Creates the notice once (dkey is unique per user). Returns True when it is new.
    app=False: only sent to the channels, never listed under the bell (it is still kept, so it is never sent twice)."""
    with db() as c:
        try:
            c.execute("INSERT INTO notices (owner, at, kind, title, body, link, dkey, pending, app, read) "
                      "SELECT ?,?,?,?,?,?,?,?,?,? WHERE EXISTS (SELECT 1 FROM users WHERE username = ?)",   # not for who was deleted meanwhile
                      (who, now(), kind, title[:200], body[:1500], link[:300], dkey[:200], json.dumps(chans), 1 if app else 0, 0 if app else 1, who))
            new = c.execute("SELECT changes()").fetchone()[0] == 1
            c.commit()
            return new
        except sqlite3.IntegrityError:   # already there
            return False
        except sqlite3.Error as e:   # busy, full: lost, but not in silence
            from .logs import log
            log("app", "A notice for %s was not kept: %s" % (who, type(e).__name__), "error", user="", ip="")
            return False


# 0.8.10: which row of What to tell you a notice belongs to, by the start of its key
EVENT_RULES = (("care-soon:", "leaving"), ("care-gone:", "leaving"), ("care-", "admin_care"), ("req-new:", "admin_requests"),
               ("list-sus:", "requests"), ("list-on:", "requests"), ("list-", "admin_requests"), ("req-", "requests"),
               ("issue-fix:", "reports"), ("issue-", "admin_issues"), ("tralert:", "admin_tracearr"), ("trnew:", "admin_tracearr"),
               ("ai-host:", "admin_ai"), ("update:", "admin_update"), ("recap:", "recap"),
               ("comment:", "comments"))


def event(who, kind, title, body, link, dkey, rule=None):
    """A notice of Reviewarr itself (requests, Library care, issues, Tracearr, AI servers): the user's row in What to
    tell you says whether it rings the bell, reaches the channels, or neither. A key without a row: the bell only."""
    rule = rule or next((r for p, r in EVENT_RULES if dkey.startswith(p)), None)
    if not rule:
        return add_notice(who, kind, title, body, link, dkey, [])
    r = rules(who).get(rule) or {}
    if not r.get("on", True):
        return False
    targets = _targets(r, channels(who))
    app = r.get("app", True)
    if not app and not targets:
        return False
    return add_notice(who, kind, title, body, link, dkey, targets, app)


def notices(who, limit=40):
    """0.8.16 (the bell's New and Read tabs): every unread notice (at most 100) and the last `limit` read
    ones, newest first; limit 0 = only the count."""
    from .comments import told
    may = told()   # 0.9.8: nothing about a comment that cannot be read any more, not even who wrote it
    with db() as c:
        rows = [] if not limit else c.execute(
            "SELECT id, at, kind, title, body, link, read, dkey FROM notices n WHERE owner = ? AND app = 1 AND read = 0 AND " + may + " ORDER BY id DESC LIMIT 100", (who,)).fetchall() + c.execute(  # nosec B608 (fixed text)
            "SELECT id, at, kind, title, body, link, read, dkey FROM notices n WHERE owner = ? AND app = 1 AND read != 0 AND " + may + " ORDER BY id DESC LIMIT ?", (who, limit)).fetchall()  # nosec B608
        unread = c.execute("SELECT COUNT(*) FROM notices n WHERE owner = ? AND app = 1 AND read = 0 AND " + may, (who,)).fetchone()[0]  # nosec B608
    out = [dict(zip(("id", "at", "kind", "title", "body", "link", "read"), r)) for r in rows]
    for n, r in zip(out, rows):
        if n["kind"] == "comment" and n["body"]:   # 0.9.7: only while the comment can still be read
            from .comments import notice_text
            n["body"] = notice_text(who, n["link"], r[7])
    return out, unread


def mark_read(who, nid=None):
    with db() as c:
        if nid:
            c.execute("UPDATE notices SET read = 1 WHERE owner = ? AND id = ?", (who, nid))
        else:
            c.execute("UPDATE notices SET read = 1 WHERE owner = ?", (who,))
        c.commit()


def _targets(rule, chans):
    on = [ch for ch in chans if ch["enabled"]]
    sel = rule.get("channels") or []
    return [ch["id"] for ch in on] if "*" in sel else [ch["id"] for ch in on if ch["id"] in sel]


WAIT_MOST = timedelta(days=1)


def deliver(who, at=None):
    """Sends what is waiting, unless it is quiet time for this user."""
    if in_quiet(rules(who)["quiet"], at):
        return 0
    with db() as c:
        rows = c.execute("SELECT id, title, body, pending, kind, link, dkey, at FROM notices WHERE owner = ? AND sent_at = '' AND pending != '[]' "
                         "ORDER BY kind = 'headlines', id LIMIT 500", (who,)).fetchall()
    if not rows:
        return 0
    waiting = {}   # 0.9.8: the comments of one review leave as one message, so that many of them hold back nothing else
    for r in rows:
        waiting.setdefault("/".join(r[5].split("/")[:3]) if r[4] == "comment" else r[0], []).append(r)
    rows = list(waiting.values())[:PER_ROUND]
    chans = {ch["id"]: ch for ch in channels(who, True)}
    from .auth import get_user
    adm = (get_user(who) or {}).get("role") == "admin"
    sent, slow = 0, set()
    for group in rows:
        nids, oldest = [r[0] for r in group], min(r[7] or "" for r in group)
        if group[0][4] == "comment":   # 0.9.7: it may have waited for the end of the quiet hours
            from .comments import notice_text, readable
            group = [r for r in group if readable(r[6])]   # 0.9.8: gone or private again: its title, with the names, is not sent either
        _, title, body, pending, kind, link, dkey, _at = group[-1] if group else (0, "", "", "[]", "", "", "", "")
        if kind == "comment":
            body = body and notice_text(who, link, dkey)
            if len(group) > 1:
                title = "%s (and %d more)" % (title, len(group) - 1)
        try:
            ids = json.loads(pending or "[]")
        except ValueError:
            ids = []
        waits = []
        for cid in ids:
            ch = chans.get(cid)
            if not ch or not ch["enabled"] or not ch["url"]:
                continue
            if cid in slow:   # 0.9.8: never tried: it waits for the next round, for a day at most
                if oldest > (datetime.now(timezone.utc) - WAIT_MOST).isoformat(timespec="seconds"):
                    waits.append(cid)
                else:
                    from .logs import log
                    log("app", "Notification to %s (%s) given up: the channel has not answered for a day" % (ch["name"], who), "warn", user="", ip="")
                continue
            t0 = time.monotonic()
            ok, msg = send(ch["url"], title, body, local_ok=adm)
            if not ok and time.monotonic() - t0 > 10:   # one slow server must not hold everybody's notifications notice after notice
                slow.add(cid)
            mark_channel(cid, ok, msg)
            if not ok:
                from .logs import log
                log("app", "Notification to %s (%s) failed: %s" % (ch["name"], who, msg), "warn", user="", ip="")
                if msg == AT_HOME:   # 0.9.8: made before servers at home were for admins only
                    add_notice(who, "care", "Your channel %s cannot be used any more" % ch["name"], msg + ". Your notifications stay here, under the bell: "
                               "add another channel in Settings \u203a Notifications to get them elsewhere too.", "#/settings/notifications", "channel-home:%d" % cid, [])
            sent += ok
        with db() as c:
            if waits:
                c.executemany("UPDATE notices SET pending = ? WHERE id = ?", [(json.dumps(waits), n) for n in nids])
            else:
                c.executemany("UPDATE notices SET sent_at = ? WHERE id = ?", [(now(), n) for n in nids])
            c.commit()
    return sent


# --------------------------------------------------------------------------
# What is due today
# --------------------------------------------------------------------------
def _d(s):
    try:
        return date.fromisoformat((s or "")[:10])
    except ValueError:
        return None


def movie_dates(tmdb_id, regions):
    """(cinema date, digital date) for the user's countries; '' country = the earliest anywhere."""
    from . import tmdb
    rel = tmdb.release_dates(tmdb_id) if tmdb_id else {}

    def pick(country, types):
        found = []
        for c, per in rel.items():
            if country and c != country:
                continue
            for t in types:
                if per.get(t):
                    found.append(per[t])
                    break
        return _d(min(found)) if found else None
    return pick((regions.get("cinema") or "").upper(), ("3", "2")), pick((regions.get("digital") or "").upper(), ("4",))


def movie_physical(tmdb_id, regions):
    """The physical (disc) release in the user's digital country, or the earliest anywhere."""
    from . import tmdb
    rel = tmdb.release_dates(tmdb_id) if tmdb_id else {}
    country = (regions.get("digital") or "").upper()
    found = [per["5"] for c, per in rel.items() if per.get("5") and (not country or c == country)]
    return _d(min(found)) if found else None


def step_status(tmdb_id, regions):
    """For the Following page: each release step with its date in the user's countries, or why there is none."""
    from . import tmdb
    rel = tmdb.release_dates(tmdb_id) if tmdb_id else {}
    cin, dig = movie_dates(tmdb_id, regions)
    phys = movie_physical(tmdb_id, regions)
    out = []
    for key, label, d, types, region in (("cinema", "Cinema", cin, ("3", "2"), regions.get("cinema")), ("digital", "Digital", dig, ("4",), regions.get("digital")),
                                         ("physical", "Physical", phys, ("5",), regions.get("digital"))):
        elsewhere = any(per.get(t) for per in rel.values() for t in types)
        note = "" if d else ("not in %s" % region.upper() if region and elsewhere else "not announced")
        out.append({"key": key, "what": label, "date": d.isoformat() if d else "", "note": note})
    return out


def show_next(f):
    """Next episode of a followed show: {'date','season','episode','name'} or {}."""
    from . import tmdb
    from .tmdb import tmdb_cache
    if f.get("imdb") and tmdb_cache["shows"].get(f["imdb"], {}).get("next"):
        e = tmdb_cache["shows"][f["imdb"]]
        ep = e.get("next_ep") or {}
        return {"date": e["next"], "season": ep.get("season"), "episode": ep.get("episode"), "name": ep.get("name") or ""}
    return tmdb.show_next(f.get("tmdb"), f.get("imdb"))


def _ep_label(n):
    return "S%02dE%02d" % (n.get("season") or 0, n.get("episode") or 0) + (" · " + n["name"] if n.get("name") and n["name"] != "TBA" else "")


def due_for(who, at=None):
    """Creates today's notices for one user. Returns how many are new."""
    from .library import lib, plex_watched_at, status_of
    from .routes import user_regions
    from .db import review_rows
    at = at or local_now()
    today = at.date()
    r = rules(who)
    chans = channels(who)
    regions = user_regions(who)
    made = 0

    def new(rule, kind, title, body, link, dkey):
        nonlocal made
        targets = _targets(r[rule], chans)
        if not r[rule].get("app", True) and not targets:
            return    # nowhere to show it
        if add_notice(who, kind, title, body, link, dkey, targets, r[rule].get("app", True)):
            made += 1
    fl = [f for f in follows(who) if not is_muted(f)]   # a muted title stays followed but stays quiet
    for f in fl:
        link = ("#/title/" + f["key"] if f["key"] and f["key"] in lib["items"]
                else "#/title/tmdb:movie:%s" % f["tmdb"] if f["kind"] == "movie" and f["tmdb"] else "#/following")
        if f["kind"] == "person" and r["cinema"]["on"]:   # a director or actor you follow: a new movie of theirs
            from .tmdb import person_upcoming
            for m in person_upcoming(f["tmdb"]):
                new("cinema", "person", "New from %s: %s" % (f["title"], m["title"]),
                    "%s%s." % (m["role"], " · out " + _d(m["date"]).strftime("%d %B %Y") if m["date"] else " · no date yet"),
                    "#/title/tmdb:movie:%s" % m["tmdb"], "person:%s:%s" % (f["tmdb"], m["tmdb"]))
            continue
        if f["kind"] == "show" and r["episodes"]["on"]:
            n = show_next(f)
            if n.get("date") == today.isoformat():
                new("episodes", "episode", "New episode today: %s" % f["title"], "%s is out today." % _ep_label(n), link,
                    "ep:%s:%s:%s" % (f["fkey"], n.get("season"), n.get("episode")))
        if f["kind"] == "movie" and f["tmdb"] and (r["cinema"]["on"] or r["digital"]["on"]):
            cin, dig = movie_dates(f["tmdb"], regions)
            # only the releases chosen for this movie on the Following page
            cin = cin if "cinema" in f["steps"] else None
            dig = dig if "digital" in f["steps"] else None
            phys = movie_physical(f["tmdb"], regions) if "physical" in f["steps"] else None
            if phys and r["digital"]["on"] and phys == today:
                new("digital", "digital", "Out today on disc: %s" % f["title"], "%s can be bought on DVD / Blu-ray from today." % f["title"], link,
                    "phys:%s:%s" % (f["fkey"], phys))
            where = " in %s" % regions["cinema"] if regions.get("cinema") else ""
            if cin and r["cinema"]["on"]:
                days = (cin - today).days
                if days == 0:
                    new("cinema", "cinema", "In cinemas today: %s" % f["title"], "%s opens today%s." % (f["title"], where), link, "cin:%s:%s" % (f["fkey"], cin))
                elif 0 < days <= r["cinema"]["days"]:
                    new("cinema", "cinema", "%s: in cinemas in %d day%s" % (f["title"], days, "" if days == 1 else "s"),
                        "It opens on %s%s." % (cin.strftime("%A %d %B"), where), link, "cin-soon:%s:%s" % (f["fkey"], cin))
            if dig and r["digital"]["on"] and dig == today:
                new("digital", "digital", "Out today on digital: %s" % f["title"], "%s can be bought or rented from today." % f["title"], link,
                    "dig:%s:%s" % (f["fkey"], dig))
    if r["autofollow"]["on"]:
        made += autofollow(who, r, new)
    since = r["since"]
    if not since:   # reminders start from the first run: nothing watched before is ever nagged about
        since = now()
        change_prefs(who, lambda p: p.setdefault("notify", {}).update(since=since))
    from datetime import timezone
    from . import airing   # a show still on air is up to date, not finished: no reminder before its last episode
    airing.drop_early(who, today)
    recent_limit = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="seconds")
    plex_mine = _plex_account_of(who)   # what Plex says was watched belongs to the server's account (its admins)
    if (r["review"]["on"] or r["season"]["on"]) and plex_mine:
        reviewed = {x["ref"] for x in review_rows(who) if x["told"]}
        for i in list(lib["items"].values()):
            w = plex_watched_at(i)[:19]
            if not w or w < since[:19] or w < recent_limit or i["ref"] in reviewed or status_of(i) != "watched":
                continue
            wd = _d(w)
            if r["review"]["on"] and i["level"] in ("movie", "show") and wd and (today - wd).days >= r["review"]["days"] and not airing.to_come(i, today):
                new("review", "review", "Time to review %s?" % i["label"],
                    "You finished it %d days ago and it has no review yet." % (today - wd).days, "#/title/%s" % i["key"], "rev:%s" % i["ref"])
            if r["season"]["on"] and i["level"] == "season" and not airing.to_come(i, today):
                new("season", "season", "Season finished: %s" % i["label"], "You watched the whole season. Ready to write about it?",
                    "#/title/%s" % i["key"], "season:%s" % i["ref"])
    from . import manual
    byhand = [i for i in manual.tops(who) if status_of(i) == "watched"]   # 0.9.6: added by hand and marked watched; not watched = nothing to review
    if byhand:
        told = {x["ref"] for x in review_rows(who) if x["told"]}
        byhand = [i for i in byhand if i["ref"] not in told]
    if r["review"]["on"]:
        for i in byhand:
            w = (i.get("watched_at") or "")[:10]
            if (w and w >= since[:10] and w >= recent_limit[:10] and _d(w) and (today - _d(w)).days >= r["review"]["days"]
                    and not airing.to_come(i, today, manual.items(who))):
                new("review", "review", "Time to review %s?" % i["label"],
                    "You watched it %d days ago and it has no review yet." % (today - _d(w)).days, "#/title/%s" % i["key"], "rev:%s" % i["ref"])
    if r["season"]["on"]:   # built on the user's own reviews and TMDB: every user, not only the Plex account
        season_reviews_due(who, today, new)
    if r["digest"]["on"] and at.weekday() == 0 and at.hour >= 9:
        week = at.strftime("%G-W%V")
        lines = []
        for f in fl:
            if f["kind"] == "show":
                n = show_next(f)
                d = _d(n.get("date"))
                if d and 0 <= (d - today).days < 7:
                    lines.append((d, "%s · %s %s" % (d.strftime("%a %d"), f["title"], _ep_label(n))))
            elif f["kind"] == "movie" and f["tmdb"]:
                cin, dig = movie_dates(f["tmdb"], regions)
                for d, what in ((cin, "in cinemas"), (dig, "on digital")):
                    if d and 0 <= (d - today).days < 7:
                        lines.append((d, "%s · %s %s" % (d.strftime("%a %d"), f["title"], what)))
        from .routes import queue_items
        todo = len(queue_items(who)) if plex_mine else len(byhand)
        body = "\n".join(x[1] for x in sorted(lines)) or "Nothing you follow comes out this week."
        if todo:
            body += "\n\n%d title%s waiting for a review." % (todo, "" if todo == 1 else "s")
        new("digest", "digest", "Your week in Reviewarr", body, "#/calendar/week", "digest:%s" % week)
    return made


SEASON_KEEP_MAX = 500
SEASON_RECENT_DAYS = 60   # a finale older than this is never brought up


def season_finales(show, today):
    """Seasons of a show (library item) whose last episode aired, by TMDB: {season number: finale date}.
    Only seasons Reviewarr saw air (their finale is in the TMDB cache), finished in the last SEASON_RECENT_DAYS days."""
    from .tmdb import tmdb_cache
    e = tmdb_cache["shows"].get((show or {}).get("imdb") or "") or {}
    nxt = (e.get("next_ep") or {}).get("season")
    out = {}
    for n, end in (e.get("ends") or {}).items():
        d = _d((end or {}).get("date") if isinstance(end, dict) else "")
        total = (e.get("seasons") or {}).get(str(n))
        if (not d or not re.fullmatch(r"[0-9]{1,6}", str(n)) or int(n) < 1 or str(nxt) == str(n) or not isinstance(total, int)
                or not isinstance(end.get("ep"), int) or end["ep"] < total):
            continue    # still airing, or not all of its episodes are out yet
        if 0 <= (today - d).days <= SEASON_RECENT_DAYS:
            out[int(n)] = d
    return out


def season_keep_key(ref, n):
    return "%s#%d" % (ref, n)


def season_reviews_due(who, today, new):
    """0.6.9 "Season finished, review already written": a review of a season (or of its show) last edited before
    the season's final episode aired. One notice per season with Update / Keep as it is; Keep is remembered."""
    from .db import review_rows
    from .library import find, lib, status_of
    keep = set((get_prefs(who).get("season_keep") or []))
    for rv in review_rows(who):
        if rv["level"] not in ("season", "show") or not rv["told"]:
            continue
        item = find(rv["plex_key"], rv["ref"])
        if not item:
            continue
        show = item if item["level"] == "show" else lib["items"].get(item.get("show_key") or "")
        if not show:
            continue
        fin = season_finales(show, today)
        if item["level"] == "season":
            fin = {n: d for n, d in fin.items() if n == item.get("season")}
        elif fin:   # a review of the whole show: only seasons the user watched to the end (viewing data: the Plex account)
            seen = {s.get("season") for s in lib["items"].values() if s["level"] == "season"
                    and s.get("show_key") == show["key"] and status_of(s) == "watched"} if _plex_account_of(who) else set()
            fin = {n: d for n, d in fin.items() if n in seen}
        written = _d((rv["updated"] or "")[:10])
        for n, d in sorted(fin.items()):
            if not written or written >= d or season_keep_key(rv["ref"], n) in keep:
                continue
            what = "your review of %s" % (rv["label"] if item["level"] == "season" else "the show")
            new("season", "seasonrev", "Season %d finished: %s" % (n, show["title"]),
                "The last episode aired on %s, after you wrote %s. Update it, or keep it as it is." % (d.strftime("%d %B %Y"), what),
                "#/title/%s/edit" % item["key"], "seasonrev:%s" % season_keep_key(rv["ref"], n))


def keep_season_review(who, nid):
    """Keep as it is: the season is remembered for this user (never asked again) and the notice goes away."""
    with db() as c:
        row = c.execute("SELECT dkey FROM notices WHERE owner = ? AND id = ? AND kind = 'seasonrev'", (who, nid)).fetchone()
        if not row or not row[0].startswith("seasonrev:"):
            return False
        c.execute("DELETE FROM notices WHERE owner = ? AND id = ?", (who, nid))
        c.commit()
    k = row[0][len("seasonrev:"):]
    change_prefs(who, lambda p: p.update(season_keep=([x for x in (p.get("season_keep") or []) if x != k] + [k])[-SEASON_KEEP_MAX:]))
    return True


def _plex_account_of(who):
    """True when this user has watched marks of their own: their own Plex / Jellyfin link (0.7.3), or an admin's
    server account. Other users get no reminders or auto-follow built on someone else's viewing (0.6.2)."""
    from .library import personal, viewing_as
    with viewing_as(who):
        return personal()


def autofollow(who, r, new):
    """Shows (and anime) you finished: followed as soon as TMDB says they continue (renewed, a new season in production).
    One that ended is checked again at every refresh, so a surprise renewal is caught too."""
    from .library import lib, plex_watched_at, status_of
    from .tmdb import ONGOING, tmdb_cache
    if not _plex_account_of(who):
        return 0
    have = {(f["imdb"] or "-") for f in follows(who) if f["kind"] == "show"} | {(f["tmdb"] or "-") for f in follows(who) if f["kind"] == "show"}
    done = 0
    for i in list(lib["items"].values()):
        if i["level"] != "show" or status_of(i) != "watched" or not i.get("imdb"):
            continue
        st = (tmdb_cache["shows"].get(i["imdb"]) or {}).get("status")
        if st not in ONGOING or i["imdb"] in have or str(i.get("tmdb") or "-") in have:
            continue
        try:
            set_follow(who, "show", i.get("tmdb"), i["imdb"], i["title"], i.get("year"), "", i["key"], True)
        except ValueError:
            continue
        new("episodes", "autofollow", "Now following %s" % i["title"], "You finished it and it continues (%s): you will hear about the new episodes." % st,
            "#/title/%s" % i["key"], "autofollow:%s" % i["key"])
        done += 1
    return done


def tick(force=False):
    """Every 10 minutes from the scheduler: new notices for everybody, then delivery."""
    if not force and time.time() - _tick["at"] < 600:
        return 0
    if not _lock.acquire(blocking=False):
        return 0
    try:
        _tick["at"] = time.time()
        from .auth import users_list
        from .library import viewing_as
        from .recap import tell
        names = [u["username"] for u in users_list()] or [""]
        made = 0
        for who in names:
            try:
                with viewing_as(who):   # 0.7.3: the watched marks of that user
                    made += due_for(who) + tell(who)
                deliver(who)
            except Exception as e:  # noqa: BLE001
                from .logs import log
                log("app", "Notifications for %s: %s" % (who or "default user", _clean(str(e))), "warn", user="", ip="")
        return made
    finally:
        _lock.release()


def cleanup():
    limit = (datetime.utcnow() - timedelta(days=90)).isoformat(timespec="seconds")
    with db() as c:
        c.execute("DELETE FROM notices WHERE at < ?", (limit,))
        c.commit()
