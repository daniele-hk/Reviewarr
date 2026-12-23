"""Admin security: master key (shown once), session policy, hardening checklist, event log."""
import os
import tempfile
import threading

from flask import Blueprint, jsonify, request

from . import secretbox
from . import auth
from .auth import admin_required, current_user, reauth_problem
from .logs import log, query
from .settings import load_settings, update_section
from .util import HERE, json_body, now

bp = Blueprint("security", __name__)
IDLE_CHOICES = (0, 1, 3, 7, 14, 30, 90)


def _writable(path):
    try:
        with tempfile.NamedTemporaryFile(dir=path):
            return True
    except OSError:
        return False


def _key_long():
    try:
        return len(secretbox.raw_master()) >= 32
    except secretbox.MasterKeyError:
        return False


def hardening():
    """What can be checked from inside the container."""
    uid = os.getuid() if hasattr(os, "getuid") else -1
    src = secretbox.master_source()
    stuck = secretbox.unreadable()
    return [
        {"id": "nonroot", "ok": uid != 0, "label": "Runs as a normal user, not root", "help": "container",
         "tip": "Even if something went wrong inside Reviewarr, it could not change your server."},
        {"id": "readonly", "ok": not _writable(HERE), "label": "Application files are read-only", "help": "container",
         "tip": "Nobody can modify the program while it runs: only the data folder can be written."},
        {"id": "keyfile", "ok": src == "file", "label": "Master key in a separate read-only file", "help": "master-key",
         "tip": "The key that locks your API keys lives outside the data folder and the container settings, so a copy of either reveals nothing.",
         "hint": "" if src == "file" else "Set REVIEWARR_MASTER_KEY_FILE (see the guide)"},
        {"id": "keyok", "ok": secretbox.master_ok() and not stuck, "label": "Master key opens the stored keys", "help": "master-key",
         "tip": "If this is red, the master key is missing or is not the one the stored keys were saved with: they cannot be used until it is back.",
         "hint": "%d stored %s cannot be opened. Connect the old master key file again, or enter the API keys again." % (
             stuck, "key" if stuck == 1 else "keys") if stuck else ""},
        {"id": "keylen", "ok": _key_long(), "label": "Master key at least 32 characters long", "help": "master-key",
         "tip": "A short key is easier to guess. The update script creates a 64 character one; a key written by hand should be as long."},
        {"id": "nodatakey", "ok": src != "data", "label": "No master key stored in the data folder", "help": "master-key",
         "tip": "A key kept next to the data it protects is like a key under the doormat."},
        {"id": "https", "ok": auth.is_https() or os.environ.get("COOKIE_SECURE") == "1",
         "label": "This connection uses HTTPS (needed when Reviewarr is reachable from outside your network)",
         "optional": True, "help": "reverse-proxy",
         "tip": "At home or through Tailscale plain HTTP is fine. From the internet, put Reviewarr behind a reverse proxy with HTTPS: the cookie then becomes HTTPS-only by itself."},
    ]


@bp.get("/api/security")
@admin_required
def security_get():
    s = load_settings()["security"]
    return jsonify(master_source=secretbox.master_source(), master_ok=secretbox.master_ok(), unreadable=secretbox.unreadable(), key_revealed=bool(s["key_revealed"]),
                   key_revealed_at=s["key_revealed_at"], acknowledged=bool(s["acknowledged"]), idle_days=s["idle_days"],
                   idle_choices=IDLE_CHOICES, checks=hardening(), connection=auth.proxy_info())


_reveal_lock = threading.Lock()


@bp.post("/api/security/reveal")
@admin_required
def security_reveal():
    me = current_user()
    b = json_body()
    if not me:
        return jsonify(ok=False, msg="Create an admin account first"), 400
    with _reveal_lock:   # checked and marked together: two requests at once cannot both get it (audit 0.8.0)
        if load_settings()["security"]["key_revealed"]:
            return jsonify(ok=False, msg="The master key was already shown once. Read it from where you stored it."), 409
        problem = reauth_problem(b, "show the master key")   # password (+ 2FA), slowed down after failures
        if problem:
            return jsonify(ok=False, msg=problem), 400
        try:
            raw = secretbox.raw_master().decode("utf-8", "replace")
        except secretbox.MasterKeyError:
            return jsonify(ok=False, msg="The master key cannot be read"), 500
        update_section("security", key_revealed=True, key_revealed_at=now())
    log("security", "Master key shown (this happens only once)", "warn")
    return jsonify(ok=True, key=raw, source=secretbox.master_source())


@bp.post("/api/security/ack")
@admin_required
def security_ack():
    update_section("security", acknowledged=True)
    log("security", "Master key notice acknowledged")
    return jsonify(ok=True)


@bp.post("/api/security/settings")
@admin_required
def security_settings():
    b = json_body()
    try:
        idle = int(b.get("idle_days", 0))
    except (TypeError, ValueError):
        idle = -1
    if idle not in IDLE_CHOICES:
        return jsonify(ok=False, msg="Invalid value"), 400
    update_section("security", idle_days=idle)
    log("security", "Inactivity sign-out set to %s" % ("off" if not idle else "%d days" % idle))
    return jsonify(ok=True)


@bp.get("/api/logs")
@admin_required
def logs_get():
    a = request.args
    try:
        before = int(a.get("before")) if a.get("before") else None
    except ValueError:
        before = None
    if before is not None and not 0 < before < 2 ** 63:   # a number SQLite cannot hold gave a 500 (0.8.13, hardening)
        before = None
    return jsonify(events=query(a.get("cat", ""), a.get("level", ""), a.get("q", ""), before, 150),
                   verbose=bool(load_settings()["logs"].get("verbose")))


@bp.post("/api/logs/verbose")
@admin_required
def logs_verbose():
    """0.8.13: the detailed log on or off (every refused or failed outgoing request is written down, with its answer)."""
    on = json_body().get("on") is True
    update_section("logs", verbose=on)
    log("security", "Detailed event log %s" % ("on" if on else "off"))
    return jsonify(ok=True, verbose=on)
