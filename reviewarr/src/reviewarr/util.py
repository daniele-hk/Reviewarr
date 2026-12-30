import contextlib
import contextvars
import json
import os
import re
import tempfile
import threading
import unicodedata
from datetime import datetime, timezone

DATA = os.environ.get("DATA_DIR", "/data")
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the src folder
STATIC = os.path.join(HERE, "static")

DB_PATH = os.path.join(DATA, "reviews.db")
HISTORY_DB = os.path.join(DATA, "history.db")
LIB_PATH = os.path.join(DATA, "library.json")
SETTINGS_PATH = os.path.join(DATA, "settings.json")
SCAN_HISTORY_PATH = os.path.join(DATA, "scan_history.json")
SECRET_PATH = os.path.join(DATA, "secret.key")        # signs the session cookie
MASTER_PATH = os.path.join(DATA, "master.key")        # encrypts the stored API keys
CSV_PATH = os.path.join(DATA, "ratings.csv")
CSV_META_PATH = os.path.join(DATA, "ratings.meta.json")
SKIP_PATH = os.path.join(DATA, "skipped.json")
TMDB_PATH = os.path.join(DATA, "tmdb.json")
BACKUP_DIR = os.path.join(DATA, "backups")
CACHE_DIR = os.path.join(DATA, "cache")

lock = threading.RLock()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def local_now():
    return datetime.now().astimezone()


_libc = {}


def give_back():
    """0.9.6: hands the memory no longer used back to the system. Python and the C library keep it for later: after a
    scan of a large library that was more than what the app was using. Only on Linux with glibc (the container)."""
    import gc
    gc.collect()
    if "trim" not in _libc:
        try:
            import ctypes
            _libc["trim"] = ctypes.CDLL(None).malloc_trim
            _libc["trim"].argtypes, _libc["trim"].restype = [ctypes.c_size_t], ctypes.c_int
        except (AttributeError, OSError, TypeError):   # Windows, musl
            _libc["trim"] = None
    if _libc["trim"]:
        _libc["trim"](0)


def finite(v):
    """A number of another server's answer, or None: not a text, not true / false, and not the endless ones JSON lets through."""
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) < 1e15 else None


SCAN_MAX = 1000000   # titles of one library: a server that never says "that was the last page" would be read for ever


def scan_on(n):
    """Called with the titles read so far: raises when there are too many (a scan cut short would look like titles removed)."""
    if n > SCAN_MAX:
        raise ValueError("the server keeps sending titles without an end")


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def read_choices(path):
    """0.9.8: a JSON file of choices made by people, about to be written again. {} when it is not there; when it is there
    but cannot be read now, OSError: nothing is saved over it. Damaged for good: kept aside as .damaged, and logged."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        return {}
    except ValueError:
        os.replace(path, path + ".damaged")
        from .logs import log
        log("app", "%s was damaged: kept aside as %s.damaged, and started again" % ((os.path.basename(path),) * 2), "error", user="")
        return {}
    return d if isinstance(d, dict) else {}


def change_json(path, change):
    """Reads such a file, lets change(data) alter it and writes it, all under the lock: two saves at once are both kept."""
    with lock:
        d = read_choices(path)
        change(d)
        write_json(path, d)
        return d


_write_locks = {}
_write_locks_lock = threading.Lock()
_file_locks = {}   # cached pictures (write_file)
saved = {"bytes": 0}   # pictures saved since the caches were last measured (system.tick)


def write_file(path, data):
    """Bytes (a cached picture) to a temporary file of its own, then swapped in: two requests saving the same picture
    at once no longer share one ".tmp" (audit 0.8.0). The temporary name ends in .tmp (cleanup.py knows it)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".%s." % os.path.basename(path)[:40], suffix=".tmp")
    with _write_locks_lock:
        lk = _file_locks.setdefault(path, threading.Lock())
        if len(_file_locks) > 20000:   # one lock per picture: forget the old ones (bounded; the JSON locks stay)
            _file_locks.clear()
            _file_locks[path] = lk
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        with lk:
            os.replace(tmp, path)
        saved["bytes"] += len(data)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def write_json(path, data, private=False, dump=json.dumps):
    """Writes to a temporary file of its own in the same folder, then swaps it in: two threads saving the same file
    at once no longer share one ".tmp" (audit 0.7.0); one lock per path keeps the writes in order."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with _write_locks_lock:
        lk = _write_locks.setdefault(path, threading.Lock())
    with lk:
        text = dump(data)   # serialised first: a dict changed by another thread fails here, not halfway into the file
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
            if private:
                os.chmod(tmp, 0o600)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise


DEEP = 60   # lists and objects one inside the other: the pages send three or four


def _too_deep(v):
    level = [v] if isinstance(v, (dict, list)) else []
    for _ in range(DEEP):
        if not level:
            return False
        level = [x for o in level for x in (o.values() if isinstance(o, dict) else o) if isinstance(x, (dict, list))]
    return bool(level)


def json_body():
    """The JSON body of the request when it is an object, else {} (a list, a number or broken JSON gave 500s:
    audit 0.7.0)."""
    from flask import abort, request
    try:
        b = request.get_json(silent=True)
    except RecursionError:   # lists inside lists, thousands deep
        return {}
    if _too_deep(b):   # newer versions of Python read them all the same, and stumble later on
        return {}
    if b and _HALF.search(request.get_data()):   # half of an emoji: Python reads it, then nothing can store it
        try:
            json.dumps(b, ensure_ascii=False).encode()
        except UnicodeEncodeError:
            abort(400, "The text holds a broken character (half of an emoji): delete it and try again")
    return b if isinstance(b, dict) else {}


_HALF = re.compile(rb"\\u[dD][89a-fA-F]")


def plain_title(t):
    """A title to compare: small letters and digits of every alphabet, with single spaces and without accents. "" when
    nothing is left: such a title is like no other."""
    t = unicodedata.normalize("NFKD", str(t or "")).casefold()
    if not t.isascii():   # é is e; the marks of other alphabets (Japanese, Hindi...) make another letter, and stay
        t = unicodedata.normalize("NFC", re.sub("[\u0300-\u036f]", "", t))
    return " ".join("".join(ch if unicodedata.category(ch)[0] in "LNM" else " " for ch in t).split())


def text(v, n=None):
    """A string from a JSON field, "" for anything else (a list, a number or an object sent on purpose gave 500s:
    audit 0.8.0). n: at most that many characters."""
    v = v if isinstance(v, str) else ""
    return v[:n] if n else v


def mapping(v):
    """A JSON object field, {} for anything else."""
    return v if isinstance(v, dict) else {}


def listing(v):
    """A JSON list field, [] for anything else."""
    return v if isinstance(v, list) else []


def whole(v, default=None, lo=0, hi=10 ** 9):
    """A whole number from a JSON field (an int, or digits in a string) between lo and hi, else default (floats,
    huge numbers, booleans and lists gave 500s: audit 0.8.0)."""
    if isinstance(v, bool):
        return default
    if isinstance(v, str) and re.fullmatch(r"-?[0-9]{1,11}", v.strip()):   # not isdigit(): it is true for "²" too
        v = int(v.strip())
    return v if isinstance(v, int) and lo <= v <= hi else default


# --------------------------------------------------------------------------
# Redaction: secrets must never reach a page, a log line or an error message
# --------------------------------------------------------------------------
_secret_values = set()
_URL_SECRET = re.compile(r"(?i)((?:api_?key|apikey|token|x-plex-token|key|access_token|password)=)[^&\s'\"]+")
_BEARER = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]+")


# 0.9.8: what a user chooses (a key of their own, the address of a channel) is always masked in the lines their own request, or
# the sending to that channel, writes. In everybody's lines only when it looks like a key, and up to a number of them: any
# text would be a way to blacken words of the log.
_KEY_LIKE = re.compile(r"(?=[^0-9]*[0-9])(?=[^A-Za-z]*[A-Za-z])[A-Za-z0-9_\-]{20,}")
MAX_OWN = 500
_own_everywhere = set()
_masked_here = contextvars.ContextVar("redact_here", default=())


@contextlib.contextmanager
def masking(values):
    old = _masked_here.set(_masked_here.get() + tuple(v for v in values if v and len(v) >= 6))
    try:
        yield
    finally:
        _masked_here.reset(old)


def register_own(value):
    """A secret typed or stored by a user: masked until this web request ends, and everywhere when it looks like a key."""
    from flask import g, has_request_context
    if value and _KEY_LIKE.fullmatch(value) and len(_own_everywhere) < MAX_OWN:
        _own_everywhere.add(value)
        register_secret(value)
    if value and len(value) >= 6 and has_request_context():
        g.setdefault("rv_masked", set()).add(value)


def _own_values():
    from flask import g, has_request_context
    return set(_masked_here.get()) | (g.get("rv_masked", set()) if has_request_context() else set())


def register_secret(value):
    if value and len(value) >= 6 and (len(_secret_values) < 5000 or value in _secret_values):
        _secret_values.add(value)


def redact(text):
    text = str(text or "")
    for v in sorted(_secret_values | _own_values(), key=len, reverse=True):
        text = text.replace(v, "***")
    text = _URL_SECRET.sub(r"\1***", text)
    return _BEARER.sub(r"\1***", text)


def prefer_ipv4():
    """Outgoing connections try IPv4 addresses first. In many Docker setups IPv6 is announced but does not work: every
    connection then waited for the IPv6 attempt to time out before trying IPv4 (20-30 seconds to open an article).
    Where IPv6 works, IPv4 works too, so nothing is lost. Done once, at start."""
    import socket
    if getattr(socket.getaddrinfo, "_v4first", False):
        return
    orig = socket.getaddrinfo

    def getaddrinfo(*a, **k):
        res = orig(*a, **k)
        return sorted(res, key=lambda r: 0 if r[0] == socket.AF_INET else 1)
    getaddrinfo._v4first = True
    socket.getaddrinfo = getaddrinfo


INTEGRATION_URLS = ("plex_url", "jellyfin_url", "emby_url", "silo_url", "tautulli_url", "tracearr_url", "radarr_url", "sonarr_url", "compatible_url")
_origins = {"at": 0.0, "set": frozenset()}


def integration_origins():
    """The exact (host, port) of the integrations an admin configured (Settings or container variables): the only
    local addresses Reviewarr itself talks to. Re-read every 10 seconds."""
    import time
    if time.time() - _origins["at"] > 10:
        from .netguard import origin
        from .settings import integ
        _origins["set"] = frozenset(o for o in (origin(integ(n)) for n in INTEGRATION_URLS) if o)
        _origins["at"] = time.time()
    return _origins["set"]


def forget_origins():
    _origins["at"] = 0.0


def urlopen(req, timeout, extra_origin=None, max_bytes=None, total=120, own_origins=None):
    """Every request of the integrations and public services goes through netguard: http/https only, the checked
    address is the one connected to, redirects checked again, public addresses only except the configured
    integrations (exact host and port), answers read with a size limit.
    own_origins (0.7.4): a request made for one user with their own AI key. The admin's integrations never count
    for it: only the origins given here (the ones an admin approved for that user, often none) may be local."""
    import urllib.request
    url = req.full_url if isinstance(req, urllib.request.Request) else str(req)
    import time as _time
    t0 = _time.perf_counter()
    try:
        resp = _open(req, url, timeout, extra_origin, max_bytes, total, own_origins)
    except Exception:
        _timed(url, t0, False)
        raise
    _timed(url, t0, True)
    return resp


def _timed(url, t0, ok):
    """Developer measurements (off by default): how long another site took to answer (Settings › System report). Never raises."""
    try:
        import time as _time
        from .system import record_out
        record_out(url, _time.perf_counter() - t0, ok)
    except Exception:  # noqa: BLE001
        pass


def _open(req, url, timeout, extra_origin, max_bytes, total, own_origins):
    from . import netguard
    try:
        if own_origins is not None:
            allow = {o for o in own_origins if o == netguard.origin(url)} or None
            return netguard.open_url(req, timeout=timeout, allow_local=allow, max_bytes=max_bytes or netguard.DEFAULT_MAX, total=total)
        allow = set(integration_origins())
        if extra_origin:   # an admin testing an address typed in the form
            allow.add(extra_origin)
        start = netguard.origin(url)
        # only the origin the request starts at may be local: a redirect from one integration (or a hostile AI provider
        # reached through the shared keys) never leads to another one (audit 0.8.0)
        allow = {start} if start in allow else None   # None: a public service, public addresses only, redirects included
        return netguard.open_url(req, timeout=timeout, allow_local=allow, max_bytes=max_bytes or netguard.DEFAULT_MAX, total=total)
    except Exception as e:
        _verbose_failure(req, url, e)
        raise


def _verbose_failure(req, url, e):
    """0.8.13: with the detailed log on (Settings › Security & log), a refused or failed outgoing request is written
    down: method, host and path (never the query, where some services carry keys), and the answer. Never raises."""
    try:
        from .settings import load_settings
        if not load_settings()["logs"].get("verbose"):
            return
        import urllib.parse
        from .logs import log
        u = urllib.parse.urlsplit(url)
        at = u.netloc.rpartition("@")[2]   # never a name and password written in the address
        method = req.get_method() if hasattr(req, "get_method") else "GET"
        code = getattr(e, "code", None)
        what = ("HTTP %s %s" % (code, getattr(e, "reason", "") or "")) if code else describe(e)
        log("app", "Detail: %s %s%s failed: %s" % (method, at, u.path[:160], what), "warn")
    except Exception:  # noqa: BLE001
        pass


def describe(e):
    """The exception, redacted, for the LOG only (never for a page)."""
    reason = getattr(e, "reason", None)
    msg = "%s: %s" % (e.__class__.__name__, reason if reason else e)
    return re.sub(r"https?://\S+", "[url]", redact(msg)).strip()[:300]


def safe_error(e, prefix=""):
    """A fixed, plain reason for the UI (0.6.2: never the text of the exception, which can name hosts, ports or
    paths). The details are logged where needed with describe()."""
    names = {c.__name__ for c in type(e).__mro__} if isinstance(e, BaseException) else set()
    code = getattr(e, "code", None) if "HTTPError" in names else None
    if names & {"ConnectionError", "NewConnectionError", "MaxRetryError", "ConnectionRefusedError", "NetError", "URLError", "gaierror"} and not code:
        msg = "could not connect to the server (check the address and that it is running)"
    elif names & {"Timeout", "ReadTimeout", "ConnectTimeout", "TimeoutError", "timeout"}:
        msg = "the server did not answer in time"
    elif code in (401, 403) or "Unauthorized" in names:
        msg = "the server refused the token or key (unauthorized)"
    elif code == 404 or "NotFound" in names:
        msg = "the server does not know this address (not found)"
    elif code == 429:
        msg = "the server asks to slow down (try again in a minute)"
    elif code:
        msg = "the server answered with an error (HTTP %d)" % int(code)
    else:
        msg = "unexpected answer (the log has the details)"
    return prefix + msg
