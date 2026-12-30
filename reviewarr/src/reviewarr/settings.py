"""Instance settings (not secret) kept in data/settings.json. Container variables are used as defaults."""
import json
import os
import re

from .util import SETTINGS_PATH, lock, read_json, write_json

INTERVALS = {"1h": 1, "6h": 6, "12h": 12, "24h": 24}
DEFAULTS = {
    "schedule": {"enabled": False, "mode": "24h", "cron": "0 4 * * *", "include_episodes": True, "next_run": None, "last_run": None,
                 "servers": [],    # 0.8.13: the media servers a scan reads ([] = every one set up)
                 "primary": "", "forgotten": []},   # 0.8.13: the server shown first; servers whose kept titles were forgotten
    "backup": {"enabled": True, "keep": 14, "last": None, "result": None},
    "tautulli": {"user_id": "", "scan_on_new": True, "last_sync": None, "error": "", "users": [],
                 "rev": 0},   # 0.8.13: 2 = read once in full for player and direct play / transcode
    # 0.8.10 Tracearr (tracearr.py): the other source of the viewing history; "watch" says which one is used (never both)
    "tracearr": {"user_id": "", "scan_on_new": True, "last_sync": None, "error": "", "users": [], "servers": [], "version": "",
                 "alerts_seen": "", "alerted": {}, "alerts_notify": True, "known": [], "new_notify": True,
                 "rev": 0},   # 0.8.13: 2 = read once in full for player, direct play / transcode and quality
    "watch": {"source": ""},
    "share": {"address": "", "home": ""},   # 0.9.6: where people open Reviewarr from outside and at home, for the invite links (auth.invite_links); "" = the address in use
    # 0.8.13 the viewing history Reviewarr records itself (playlog.py): on at first; where the servers' own history was read up to
    "history": {"record": True, "plex_after": 0, "silo_after": "", "silo_rev": 0},
    "people": {"reviews": True},   # 0.9.7: users can share reviews with each other (shared.py); every review starts private
    "siloserver": {"at": "", "since": ""},   # 0.9.8: the address the Silo links and plays belong to (siloserver.py)
    "plexserver": {"at": "", "id": "", "other": ""},   # 0.9.8: the id the Plex server at this address gave first (plex.same_server)
    "updates": {"check": True},   # 0.9.0: asks GitHub once a day whether a newer version is out (updates.py)
    "logs": {"verbose": False},   # 0.8.13: detailed event log (every refused outgoing request, with its reason)
    "discover_rows": {"order": {}, "hidden": [], "custom": []},   # 0.8.17: the admin's Discover rows, for everyone (dscrows.py)
    "filedelete": {"on": False, "by": "", "at": ""},   # 0.8.10: Delete from title pages (filedelete.py), off at first
    "integrations": {"plex_client_id": "", "plex_url": "", "plex_web_url": "", "jellyfin_url": "", "jellyfin_web_url": "", "emby_url": "", "emby_web_url": "", "silo_url": "", "silo_web_url": "", "tautulli_url": "", "tracearr_url": "",
                     "anthropic_model": "", "openai_model": "", "gemini_model": "",
                     "compatible_url": "", "compatible_model": "", "compatible_name": "",
                     "radarr_url": "", "sonarr_url": "", "mal_enabled": True},
    "radarr_add": {"who": "admin", "profile": 0, "root": "", "search": True},
    "sonarr_add": {"who": "admin", "profile": 0, "root": "", "search": True},
    # 0.8.7 requests: the permissions of new users (and of those without their own) and the anime quality
    "requests": {"defaults": {}, "anime_profile": 0, "anime_root": ""},
    # 0.8.9 Library care (care.py): the daily run, its guard and the rules
    "care": {"hour": 4, "preview_only": True, "ask_first": True, "guard": True, "guard_pct": 20, "rules": [], "setup": False,
             "last_run": "", "last_result": {}, "adopted": False},   # adopted: what the lists had added before Library care was looked at once
    "images": {"keep_days": 180, "sources": ["plex", "tmdb"], "epoch": 0, "prev_sources": [],
               "local_first": True, "local_off": False},   # 0.8.4: the local artwork folder
    "security": {"idle_days": 0, "key_revealed": False, "key_revealed_at": None, "acknowledged": False},
    "ai_api": {"share": False, "month_limit": 0},   # 0.7.4: drafts a month per user with the shared keys (0 = no limit)
    # 0.6.9: workers paused by an admin ({"at", "by"} or None); kept until resumed, also after restarts
    "paused": {"trailers": None, "mal": None, "tmdb": None, "mdblist": None, "omdb": None, "notify": None},   # 0.6.2: the admin's AI keys are used by the other users only when shared on purpose
}
ENV_DEFAULTS = {"plex_url": "PLEX_URL", "plex_web_url": "PLEX_WEB_URL", "jellyfin_url": "JELLYFIN_URL",
                "jellyfin_web_url": "JELLYFIN_WEB_URL", "emby_url": "EMBY_URL", "emby_web_url": "EMBY_WEB_URL", "silo_url": "SILO_URL", "silo_web_url": "SILO_WEB_URL", "tautulli_url": "TAUTULLI_URL", "tracearr_url": "TRACEARR_URL",
                "anthropic_model": "ANTHROPIC_MODEL"}
BUILTIN = {"anthropic_model": "claude-sonnet-5-5"}


COPY_PATH = SETTINGS_PATH + ".last"   # the last settings that were read or saved well
# a settings file that cannot be read, and no copy: what can be closed stays closed until an admin opens it again
CLOSED = {"people": {"reviews": False}, "security": {"key_revealed": True}, "history": {"record": False}}
_raw = {"hit": (None, None, {}), "gen": 0, "good": {}, "bad": False}   # hit: (generation, file stamp, data) in ONE value; good: the last read that worked


def _load_file(path=""):
    with open(path or SETTINGS_PATH, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("not settings")
    return data


def check_file():
    """At the start: "" when the settings are read, "copy" when only the copy of them is, "closed" when neither."""
    try:
        data = _load_file()
    except FileNotFoundError:
        return ""   # a new installation
    except (OSError, ValueError):
        try:
            _raw["good"] = _load_file(COPY_PATH)
            return "copy"
        except (OSError, ValueError):
            _raw["good"] = CLOSED
            return "closed"
    try:
        write_json(COPY_PATH, data, private=True)
    except OSError:
        pass
    return ""


def _read():
    """0.8.14: the settings file read again only when it changed (it was read several times per request). Every
    save starts a new generation, so a file stamp that did not change (1-second clocks) never hides a save."""
    import copy
    gen = _raw["gen"]
    try:
        st = os.stat(SETTINGS_PATH)
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        stamp = None
    g, s_, data = _raw["hit"]
    if stamp is None or g != gen or s_ != stamp:
        try:
            data = _load_file()
        except FileNotFoundError:
            data = {}
        except (OSError, ValueError):   # there, but not readable now: the last good settings, never the defaults
            _raw["bad"] = True
            return copy.deepcopy(_raw["good"])
        _raw["bad"], _raw["good"] = False, data
        if _raw["gen"] == gen and stamp is not None:
            _raw["hit"] = (gen, stamp, data)
    return copy.deepcopy(data)


def load_settings():
    data = _read()
    out = {}
    for section, defaults in DEFAULTS.items():
        d = dict(defaults)
        d.update({k: v for k, v in (data.get(section) or {}).items() if k in defaults})
        out[section] = d
    if "ai" in data:   # old versions kept the review assistant here: migrated to the first user's preferences
        out["legacy_ai"] = data["ai"]
    return out


def save_settings(settings):
    with lock:
        if os.path.exists(SETTINGS_PATH):   # a file that cannot be read is never written over
            try:
                _load_file()
            except ValueError:   # damaged for good: kept aside, then the last good settings are saved
                os.replace(SETTINGS_PATH, SETTINGS_PATH + ".damaged")
        keep = {k: v for k, v in settings.items() if k in DEFAULTS}
        write_json(SETTINGS_PATH, keep, private=True)
        _raw["gen"] += 1
        try:
            write_json(COPY_PATH, keep, private=True)
        except OSError:   # the copy is only a help
            pass


def update_section(section, **kw):
    with lock:
        s = load_settings()
        s[section].update(kw)
        save_settings(s)
        return s[section]


def change_section(section, change):
    """0.9.8: change(section as it is now) alters it, under the lock: for a list kept in the settings, so that two admins who
    save at the same moment both keep what they wrote. Returns what change returned; nothing is saved when it raises."""
    with lock:
        s = load_settings()
        out = change(s[section])
        save_settings(s)
        return out


def integ(name):
    """An integration setting: value set in the app, else container variable, else built-in default."""
    return effective(name, load_settings()["integrations"].get(name))


def effective(name, value):
    """What the setting would be with that value saved in the app ("" leaves it to the container variable)."""
    v = (value or "").strip()
    if not v and name in ENV_DEFAULTS:
        v = os.environ.get(ENV_DEFAULTS[name], "").strip()
    if not v:
        v = BUILTIN.get(name, "")
    return v.rstrip("/") if name.endswith("_url") else v


URL_RE = re.compile(r"^https?://[^\s/$.?#][^\s]*$", re.I)


def valid_url(u):
    """http(s), and no name and password written inside: they would be shown and logged with the address."""
    return not u or bool(URL_RE.match(u) and "@" not in re.split(r"[/?#]", u.split("://", 1)[1], maxsplit=1)[0])
