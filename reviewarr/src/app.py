"""Reviewarr entry point (gunicorn app:app)."""
import contextlib
import gzip
import mimetypes
import os
import re
import secrets
import stat
import sys
import time
import warnings

os.umask(0o027)   # before the first file: databases, logs and photos are not for the other users of the server

import defusedxml
from datetime import timedelta

from flask import Flask, Response, g, has_request_context, jsonify, request, send_from_directory
from flask.json.provider import DefaultJSONProvider
from flask.sessions import SecureCookieSessionInterface
from itsdangerous import BadSignature
from werkzeug.exceptions import HTTPException
from werkzeug.routing import IntegerConverter

from reviewarr import VERSION, ai, auth, backups, care, intake, netguard, notify, routes, routes_admin, routes_care, routes_diary, routes_library, routes_me, routes_media, routes_notify, routes_recap, routes_requests, routes_security, routes_shared, routes_tools, routes_tracearr, secretbox, siloserver, system
from reviewarr.logs import log, one_line
from reviewarr.db import db, init_db
from reviewarr.library import load_lib
from reviewarr.settings import check_file, load_settings, save_settings
from reviewarr.tmdb import load_tmdb
from reviewarr.util import DATA, SECRET_PATH, STATIC, now, prefer_ipv4, redact


def load_cookie_secret():
    """Signs the session cookie: an HKDF sub-key of the master key (so it is not a file in the data folder).
    Only when the master key cannot be read, a random key kept in data/secret.key."""
    if secretbox.master_ok():
        try:
            os.remove(SECRET_PATH)   # the old file from before 0.6.0
        except OSError:
            pass
        return secretbox.subkey(secretbox.master_key(), "cookie").hex()
    try:
        with open(SECRET_PATH, encoding="utf-8") as f:
            s = f.read().strip()
        if s:
            return s
    except OSError:
        pass
    s = secrets.token_hex(32)
    os.makedirs(DATA, exist_ok=True)
    fd = os.open(SECRET_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(s)
    return s


class _Sessions(SecureCookieSessionInterface):
    """The cookie only carries the random session id and the CSRF token; it is marked Secure by itself on HTTPS
    (directly or through a trusted reverse proxy), or always with COOKIE_SECURE=1."""
    def get_cookie_secure(self, app_):
        return has_request_context() and auth.secure_cookies()

    def should_set_cookie(self, app_, session_):
        """Never with a file of the page: a shared cache in front could keep the cookie together with it."""
        if has_request_context() and request.path.startswith("/static/"):
            return False
        return super().should_set_cookie(app_, session_)

    def get_cookie_name(self, app_):
        name = super().get_cookie_name(app_)
        return auth.cookie_name(name) if has_request_context() else name

    def open_session(self, app_, request_):
        """Flask's own, with the name the browser sent (auth.sent_cookie)."""
        val = auth.sent_cookie(app_.config["SESSION_COOKIE_NAME"])
        try:
            return self.session_class(self.get_signing_serializer(app_).loads(val, max_age=int(app_.permanent_session_lifetime.total_seconds())) if val else None)
        except BadSignature:
            return self.session_class()


prefer_ipv4()   # IPv6 announced but broken in the container must not slow every outgoing call
with warnings.catch_warnings():   # defusedxml warns about its old cElementTree alias while patching
    warnings.simplefilter("ignore", DeprecationWarning)
    defusedxml.defuse_stdlib()   # any XML parsed through the standard library (feeds, libraries) goes through defusedxml (no entity tricks)
app = Flask(__name__, static_folder=None)
app.secret_key = load_cookie_secret()
app.session_interface = _Sessions()
app.config.update(SESSION_COOKIE_NAME="reviewarr_sid", SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  PERMANENT_SESSION_LIFETIME=timedelta(days=auth.SESSION_DAYS), MAX_CONTENT_LENGTH=60 * 1024 * 1024, JSON_SORT_KEYS=False,
                  SESSION_REFRESH_EACH_REQUEST=False)   # sent again only when it changes: a late answer would bring back the one from before


class _Id(IntegerConverter):
    """<int:...> in every route: at most what SQLite can hold (64 bits). A longer number is no id: 404, not a 500
    (0.8.13, hardening). Set before the blueprints, so every rule uses it."""
    def __init__(self, url_map, *args, **kwargs):
        kwargs.setdefault("max", 2 ** 63 - 1)
        super().__init__(url_map, *args, **kwargs)


def _no_constant(name):
    raise ValueError("NaN and Infinity are not JSON values")


def _finite(text):
    v = float(text)
    if v != v or v in (float("inf"), float("-inf")):   # 1e400 is read as infinity
        raise ValueError("number out of range")
    return v


class _StrictJSON(DefaultJSONProvider):
    """Request bodies: NaN, Infinity and numbers too large for a float are refused like broken JSON (json_body() then
    gives {}). Python reads them, and int(inf) raised OverflowError in routes that expect a number (0.8.13, hardening)."""
    def loads(self, s, **kwargs):
        kwargs.setdefault("parse_constant", _no_constant)
        kwargs.setdefault("parse_float", _finite)
        return super().loads(s, **kwargs)


app.url_map.converters["int"] = _Id
app.json = _StrictJSON(app)
app.register_blueprint(auth.bp)
app.register_blueprint(routes.bp)
app.register_blueprint(routes_admin.bp)
app.register_blueprint(routes_me.bp)
app.register_blueprint(routes_security.bp)
app.register_blueprint(routes_notify.bp)
app.register_blueprint(routes_media.bp)
app.register_blueprint(routes_requests.bp)   # 0.8.7: requests
app.register_blueprint(routes_care.bp)   # 0.8.9: Library care
app.register_blueprint(routes_tracearr.bp)   # 0.8.10: Tracearr
app.register_blueprint(routes_tools.bp)   # 0.8.14: Ratings sync for every user
app.register_blueprint(routes_diary.bp)   # 0.9.0: the Diary
app.register_blueprint(routes_library.bp)   # 0.9.5: Library › Select
app.register_blueprint(routes_shared.bp)   # 0.9.7: reviews shared between users
app.register_blueprint(routes_recap.bp)   # 0.9.1: the year in review

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; "
       # the calendar's Day view plays a trailer only after a click, and only from YouTube's no-cookie player
       "frame-src https://www.youtube-nocookie.com")


_hits = {}          # client address -> [minute, requests in that minute]
UPLOADS = {"/api/backups/import": backups.IMPORT_MAX, "/api/tools/upload": 21 * 1024 * 1024, "/api/import/read": 21 * 1024 * 1024, "/api/me/avatar": 3 * 1024 * 1024,
           "/api/notify/channels/icon": 2 * 1024 * 1024}   # every other request: at most SMALL_BODY
SMALL_BODY = 256 * 1024
OPEN_BODY = 16 * 1024   # before signing in: a name, a password, a code
# optional ALLOWED_HOSTS="reviewarr.lan,192.168.1.10": names (no port) the API answers to; empty = any
ALLOWED_HOSTS = {h.strip().strip("[]").lower() for h in os.environ.get("ALLOWED_HOSTS", "").split(",") if h.strip()}


def _host_name(host):
    """The name of a Host header without its port; an IPv6 literal ([::1] or [::1]:8099) without its brackets."""
    host = (host or "").strip().lower()
    if host.startswith("["):
        return host[1:host.find("]")] if "]" in host else ""
    return host.rsplit(":", 1)[0]
API_PER_MINUTE = 1500   # generous (a page loads many pictures): only stops floods and scripted guessing


# the routes that send a picture: their waits for other sites are counted apart (netguard.PICS_MAX)
PICTURES = re.compile(r"/api/(img/.+|cast-img/.+|person-img|headlines/img|arr-img|mal-img|tmdb-img)")


@app.before_request
def _guard():
    g._t0 = time.perf_counter()
    netguard.set_ticket(netguard.Ticket(lambda: auth.owner().lower() or "ip:" + auth.client_ip(),
                                        pictures=PICTURES.fullmatch(request.path) is not None, refuse=request.method in ("GET", "HEAD")))
    if not request.path.startswith("/api/") and (request.content_length or "chunked" in (request.headers.get("Transfer-Encoding") or "").lower()):
        return jsonify(ok=False, msg="The request is too large"), 413   # pages and files only: nothing there takes a body, it is not read
    if request.path.startswith("/api/"):
        g._together = system.enter()   # developer measurements: how many requests run at the same time
        if ALLOWED_HOSTS and _host_name(request.host) not in ALLOWED_HOSTS:
            return jsonify(ok=False, msg="Unknown host name"), 400   # optional: blocks DNS rebinding (audit 0.7.0)
        # who is signed in counts as themselves: visitors who share their address (a proxy not declared in
        # TRUSTED_PROXIES) cannot use up their requests. Everybody else by address, an IPv6 one as its /64
        me, minute = auth.owner().lower(), int(time.time() // 60)
        ip = ("user", me) if me else auth._counter_ip()
        h = _hits.get(ip)
        if not h or h[0] != minute:
            if len(_hits) > 5000:   # bounded: forget the addresses of past minutes first
                for k in [k for k, v in list(_hits.items()) if v[0] != minute]:
                    _hits.pop(k, None)
                if len(_hits) > 50000:   # hard cap (audit 0.7.0): a flood rate, not a security counter
                    _hits.clear()
            h = _hits[ip] = [minute, 0]
        h[1] += 1
        if h[1] > API_PER_MINUTE:
            return jsonify(ok=False, msg="Too many requests. Wait a minute."), 429
        limit = UPLOADS.get(request.path, SMALL_BODY)
        if limit > UPLOADS["/api/tools/upload"] and not auth.is_admin():   # only an admin restores a backup
            limit = SMALL_BODY
        if (request.content_length or 0) > (OPEN_BODY if request.path in auth.OPEN_API else limit):   # no big bodies where none is expected
            return jsonify(ok=False, msg="The request is too large"), 413
        request.max_content_length = limit   # also for a body sent without Content-Length (chunked): audit 0.7.0
    return auth.guard() or _body_in() or _restoring()


def _restoring():
    """0.9.8: while a backup takes the place of the database nothing is saved: it would be lost without a word."""
    if request.method not in ("GET", "HEAD", "OPTIONS") and backups.busy():
        return jsonify(ok=False, msg="A backup is being restored: try again in a moment"), 503
    return None


def _body_in():
    """0.9.8: the whole body is read here, then who asks is looked up again. A request left half sent used to be
    carried out with the rights its sender had when it started, even after losing them."""
    size = request.content_length
    if not size and "chunked" not in (request.headers.get("Transfer-Encoding") or "").lower():
        return None
    big = size is None or size > intake.WHOLE
    if big and size is None and request.path in auth.OPEN_API:
        return jsonify(ok=False, msg="The length of the request is missing"), 411
    try:
        with intake.big_body(auth.owner().lower()) if big else contextlib.nullcontext():
            if request.mimetype in ("multipart/form-data", "application/x-www-form-urlencoded"):
                request.files   # noqa: B018  read and kept by Flask
            else:
                request.get_data(cache=True)
    except intake.Full:
        return jsonify(ok=False, msg="Too many uploads at once. Try again in a moment."), 429
    request.environ.get("reviewarr.body_in", lambda: None)()
    auth.forget_user()
    return auth.guard()


@app.after_request
def _headers(resp):
    h = resp.headers
    h["Content-Security-Policy"] = CSP
    h["X-Content-Type-Options"] = "nosniff"
    h["X-Frame-Options"] = "DENY"
    h["Referrer-Policy"] = "no-referrer"
    h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
    h["Cross-Origin-Opener-Policy"] = "same-origin"
    if auth.is_https():
        h["Strict-Transport-Security"] = "max-age=31536000"
    if resp.mimetype == "application/json":
        h["Cache-Control"] = "no-store"
    elif request.path.startswith("/api/") and "Cache-Control" not in h:   # a file with somebody's reviews: kept nowhere
        h["Cache-Control"] = "no-store"
    elif request.path in ("/", "/index.html"):   # the page always asks again: after an update it loads the new app.js / app.css
        h["Cache-Control"] = "no-cache"
    if getattr(g, "_t0", None) and request.url_rule is not None and not request.path.startswith("/static/"):
        took = time.perf_counter() - g._t0
        system.record(request.method + " " + request.url_rule.rule, took)   # developer measurements (off by default), local only
        system.record_slow(request.method + " " + request.url_rule.rule, took, getattr(g, "_together", 0),
                           "admin" if auth.is_admin() else "user" if auth.owner() else "anonymous")
    return resp


def _dispatch(*a, **kw):
    """The page asked for, or "busy" when it needs another site and every place is taken (netguard.Busy)."""
    try:
        return Flask.dispatch_request(app, *a, **kw)
    except netguard.Busy as e:
        return auth.busy(e)


app.dispatch_request = _dispatch


@app.teardown_request
def _done(_exc):
    netguard.set_ticket(None)   # its place among the requests that wait for other sites is free again
    if getattr(g, "_together", None) is not None:   # 0.8.14: the request counted by _guard ends (even on an error)
        system.leave()


@app.errorhandler(Exception)
def _error(e):
    if isinstance(e, HTTPException):
        if e.code == 413:
            return jsonify(ok=False, msg="The file is too large"), 413
        return jsonify(ok=False, msg=e.description or e.name), e.code
    if _error_log_ok():
        app.logger.error("Unhandled error: %s", _what(e))
        log("app", "Server error: %s" % _what(e), "error")
    return jsonify(ok=False, msg="Something went wrong on the server"), 500


def _what(e):
    """An unexpected error for the logs: its kind, where it happened and a few words. Never the whole text of the
    error: it can hold what a user wrote, or a key, and be as long as they like."""
    import traceback
    at = traceback.extract_tb(e.__traceback__)[-6:]
    if isinstance(e, UnicodeError):   # its text is the text that could not be written
        said = "%s in a text" % (getattr(e, "reason", "") or "characters not allowed")
    else:
        said = str(e)
    return "%s: %s (%s)" % (type(e).__name__, one_line(redact(said[:2000]))[:200], " < ".join("%s:%s" % (os.path.basename(f.filename), f.lineno) for f in reversed(at)))


_err_seen = {}   # client address -> [minute, errors logged in it]


def _error_log_ok():
    """At most 5 "Server error" lines a minute per address in the event log and in the container's: errors caused on
    purpose cannot flood them (audit 0.7.0)."""
    ip, minute = auth._counter_ip(), int(time.time() // 60)
    seen = _err_seen.get(ip)
    if not seen or seen[0] != minute:
        if len(_err_seen) > 5000:
            _err_seen.clear()
        seen = _err_seen[ip] = [minute, 0]
    seen[1] += 1
    return seen[1] <= 5


@app.get("/")
def index():
    # 0.6.7: a develop image adds its commit to the ?v= of scripts and stylesheets, so every new develop build is loaded
    # at once (they are cached for an hour, and all the builds of a version share the same ?v=)
    import reviewarr
    if reviewarr.CHANNEL != "develop" or not reviewarr.COMMIT:
        return send_from_directory(STATIC, "index.html", max_age=0)
    with open(os.path.join(STATIC, "index.html"), encoding="utf-8") as f:
        html = f.read().replace('?v=%s"' % VERSION, '?v=%s-%s"' % (VERSION, reviewarr.COMMIT))
    return Response(html, mimetype="text/html")


@app.get("/static/<path:name>")
def static_files(name):
    # 0.9.5: an address with the ?v= of this very build never changes what it holds: kept for a year. A local build has no
    # commit (its files change under the same ?v=) and an old page asking with an old ?v= gets an hour, as before.
    import reviewarr
    mine = VERSION + ("-" + reviewarr.COMMIT if reviewarr.CHANNEL == "develop" else "")
    final = bool(reviewarr.COMMIT) and request.args.get("v") == mine
    return _gzipped(send_from_directory(STATIC, name, max_age=31536000 if final else 3600, conditional=False))


mimetypes.add_type("application/manifest+json", ".webmanifest")   # not known to every system


# 0.9.5: the app's own text files leave compressed (less than a third of the size). Only these: they are the same for
# everybody and hold nothing private. Answers of the API are never compressed, so their length tells nothing about a secret.
_GZ_TYPES = {"text/css", "text/html", "text/javascript", "application/javascript", "image/svg+xml", "application/manifest+json"}
_gz_cache = {}   # ETag of the file (its time and size) -> compressed bytes; as many as the files in STATIC


def _gzipped(resp):
    if resp.status_code != 200 or resp.mimetype not in _GZ_TYPES:
        return resp.make_conditional(request)
    resp.vary.add("Accept-Encoding")
    tag = resp.get_etag()[0]
    if tag and "Range" not in request.headers and request.accept_encodings.quality("gzip") > 0:
        data = _gz_cache.get(tag)
        if data is None:
            resp.direct_passthrough = False
            if len(_gz_cache) > 400:   # files changed under a running local build
                _gz_cache.clear()
            data = _gz_cache[tag] = gzip.compress(resp.get_data(), 6, mtime=0)
        resp.close()   # the open file
        resp.direct_passthrough = False
        resp.set_data(data)
        resp.headers["Content-Encoding"] = "gzip"
        resp.set_etag(tag + "-gz")
    return resp.make_conditional(request)


@app.get("/api/version")
def version():
    # open for the container's health check, which only needs an answer: the number itself after sign-in (audit 0.7.0)
    return jsonify(ok=True, version=VERSION if auth.current_user() else None)


def _for_the_app_alone():
    """0.9.8: databases made by older versions could be read by every account of the server: they become like new ones."""
    for name in ("reviews.db", "history.db", "logs.db"):
        for end in ("", "-journal", "-wal", "-shm"):
            path = os.path.join(DATA, name + end)
            try:
                mode = os.lstat(path).st_mode
                if stat.S_ISREG(mode) and mode & 0o007:
                    os.chmod(path, stat.S_IMODE(mode) & ~0o007)
            except OSError:   # not there, or a disk without permissions
                pass


def startup():
    init_db()
    _for_the_app_alone()
    read = check_file()
    if read:
        text = "The settings file cannot be read: " + ("the copy of the last good one is used" if read == "copy" else
                                                       "sharing reviews and recording the viewing history stay off until an admin looks at Settings")
        log("security", text, "error", user="", ip="")
        print("Reviewarr: " + text, flush=True)
        for who in care._admins():
            notify.add_notice(who, "care", "Check the settings", text + ".", "#/settings/security", "settings-file:" + now(), [])
    backups.sweep_tmp()
    load_lib()
    load_tmdb()
    if not secretbox.master_ok():
        log("security", "Master key file missing or unreadable: stored keys cannot be used", "error", user="", ip="")
    moved = secretbox.rekey()
    if moved:
        log("security", "%d stored keys moved to the new master key" % moved, "warn", user="", ip="")
    try:
        os.remove(auth.OLD_SETUP_PATH)   # 0.6.0 / 0.6.1 kept the setup code in the data folder
    except OSError:
        pass
    upgraded = secretbox.upgrade_v1()
    if upgraded:
        log("security", "%d stored keys tied to their place in the database" % upgraded, user="", ip="")
    stuck = secretbox.unreadable()
    if stuck:
        text = ("%d stored keys (API keys, two-factor secrets) cannot be opened with the current master key: it has changed or "
                "is missing. If the container was reinstalled, connect the old master key file again" % stuck)
        log("security", text, "error", user="", ip="")
        print("Reviewarr: " + text, flush=True)   # in the container's log too: maybe nobody can sign in
    secretbox.register_all()
    siloserver.at_start()
    if auth.user_count() == 0:   # only on the server: proof that whoever creates the first admin owns the install
        code = auth.setup_code()
        when = "with this setup code" if auth.has_data() else "in the next 15 minutes, or later with this setup code"
        print("=" * 64 + "\nReviewarr: no account yet. Create the first admin from the web page %s:\n%s\n"
              "(a new code is made at every restart)\n" % (when, code) + "=" * 64, flush=True)
    s = load_settings()
    if "legacy_ai" in s:   # one shared assistant config from the old app: becomes the first user's
        with db() as c:
            r = c.execute("SELECT username FROM users ORDER BY rowid LIMIT 1").fetchone()
        ai.migrate_legacy(r[0] if r else "", s["legacy_ai"])
        save_settings(s)


startup()

if __name__ == "__main__":
    def _arg(flag):
        i = sys.argv.index(flag)
        return sys.argv[i + 1] if len(sys.argv) > i + 1 else ""

    if "--reset-password" in sys.argv:
        name = _arg("--reset-password")
        temp = auth.cli_reset_password(name)
        print("Temporary password for %s: %s\nIt must be changed at the next sign-in." % (name, temp) if temp else "User not found: %s" % name)
    elif "--reset-2fa" in sys.argv or "--reset-mfa" in sys.argv:
        name = _arg("--reset-2fa" if "--reset-2fa" in sys.argv else "--reset-mfa")
        print("Two-factor authentication turned off for %s." % name if auth.cli_reset_2fa(name) else "User not found: %s" % name)

    else:
        app.run(host="127.0.0.1", port=8099)
elif os.environ.get("DISABLE_SCHEDULER") != "1":
    from reviewarr import scheduler
    scheduler.start()
