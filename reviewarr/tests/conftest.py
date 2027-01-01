import os
import sys
import tempfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="reviewarr-test-")
os.environ["DATA_DIR"] = TMP
os.environ["DISABLE_SCHEDULER"] = "1"
for k in ("PLEX_URL", "PLEX_TOKEN", "TAUTULLI_URL", "TAUTULLI_API_KEY", "TMDB_API_KEY", "ANTHROPIC_API_KEY", "REVIEWARR_MASTER_KEY"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import app as appmod  # noqa: E402
from reviewarr import library, secretbox  # noqa: E402
from reviewarr.db import db  # noqa: E402

import fakelib  # noqa: E402


OWNER, OWNER_PW = "owner", "Passw0rd!x"


def _fresh():
    from reviewarr.history import ACC_DDL
    with db() as c:
        c.execute(ACC_DDL)
        c.execute("DELETE FROM history_accounts")
        for t in ("users", "sessions", "devices", "reviews", "review_older", "seen", "tags", "drafts", "draft_more", "prefs", "secrets", "channels", "follows", "notices", "review_comments", "mal_match", "media_links", "media_watched", "ai_hosts", "ai_usage", "notes", "manual_titles", "manual_watch", "manual_kept", "discover_hidden", "discover_blocklist", "requests", "request_votes", "user_discover", "request_lists", "issues", "care_added", "care_plan", "care_history", "leavers"):
            c.execute("DELETE FROM %s" % t)
        if c.execute("SELECT 1 FROM sqlite_master WHERE name = 'invites'").fetchone():
            c.execute("DELETE FROM invites")
        c.commit()
    secretbox.clear_cache()
    from reviewarr import library as _library
    _library._marks["hit"] = (None, None)   # a test changes the titles by hand
    from reviewarr import mal as _mal   # 0.8.15: MAL matches kept in memory
    _mal.forget_matches()
    from reviewarr import manual
    manual.forget_all()
    from reviewarr import titlerefresh   # 0.9.7: a title refreshed by an earlier test
    titlerefresh._last.clear()
    from reviewarr import auth
    auth._att.clear()
    auth._pending.clear()
    auth._uses.clear()
    auth._csrf_logged.clear()
    from reviewarr import aikeys, reqs
    aikeys._reads.clear()   # drafts asked by an earlier test in the same minute
    reqs._progress.clear()
    auth._csrf_budget.update(minute=0, n=0)
    auth._refused.clear()
    auth._mfa_setup.clear()
    auth.STARTED, auth.BOOT = __import__("time").time(), __import__("time").monotonic()   # the first-run window is open
    auth._setup["code"] = None
    appmod._hits.clear()
    for f in ("settings.json", "key-aliases.json", "match_override.json", "kind_override.json"):
        p = os.path.join(TMP, f)
        if os.path.exists(p):
            os.remove(p)
    from reviewarr import medialinks   # 0.8.13: a new link's first read runs in the background; the tests read at once
    medialinks.BACKGROUND_READ = False
    import shutil   # 0.8.13: a server's kept titles stay in the library until forgotten: none from an earlier test
    shutil.rmtree(os.path.join(TMP, "scan-servers"), ignore_errors=True)
    shutil.rmtree(os.path.join(TMP, "ratingsync"), ignore_errors=True)   # 0.8.14: each user's Ratings sync file
    with db() as c:
        for t in ("sync_files", "sync_skips", "media_ratings", "local_marks", "manual_moved", "diary_pages", "diary_stickers"):
            c.execute("DELETE FROM %s" % t)
        c.commit()
    # 0.9.8: "no account yet" is a new installation only when nothing of an earlier test is left: backups, viewing history
    shutil.rmtree(os.path.join(TMP, "backups"), ignore_errors=True)
    from reviewarr import tautulli
    with tautulli.hdb() as h:
        for t in ("plays", "live_plays"):
            if h.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (t,)).fetchone():
                h.execute("DELETE FROM %s" % t)
        h.commit()
    from reviewarr import activity, ratesync, stats
    ratesync._cache.clear()
    activity._memo.clear()   # 0.8.14: counts kept a minute, the sidebar dot 10 seconds, the plays until they change
    activity._brief.update(at=0, v="")
    stats._plays_cache["hit"] = (None, None)
    tautulli._count_cache["at"] = 0   # kept 30 seconds: a play written by a test was not seen after another test
    stats._about_cache.clear()   # 0.8.16: its key holds id(lib["items"]), which a later test can get again
    from reviewarr import serverstats, watchlists
    serverstats._cache.clear()
    watchlists._plex.clear()
    fakelib.install(library)
    library._mm["at"] = 0
    c = appmod.app.test_client()
    c.csrf = c.get("/api/auth/status").json["csrf"]
    return c


@pytest.fixture()
def anon():
    """No account yet (first run)."""
    return _fresh()


@pytest.fixture()
def client():
    """Signed in as the first admin, "owner"."""
    c = _fresh()
    r = post(c, "/api/users", {"username": OWNER, "password": OWNER_PW})
    assert r.json["ok"] and r.json["first"]
    c.csrf = c.get("/api/auth/status").json["csrf"]
    return c


def new_client(c):
    o = c.application.test_client()
    o.csrf = o.get("/api/auth/status").json["csrf"]
    return o


def post(c, path, body=None, **kw):
    r = c.post(path, json=body or {}, headers={"X-CSRF-Token": c.csrf}, **kw)
    if path.startswith(("/api/users", "/api/mfa")) and r.is_json and isinstance(r.json, dict) and isinstance(r.json.get("csrf"), str):   # as the page does (app.js, api)
        c.csrf = r.json["csrf"]
    if path == "/api/users" and r.is_json and r.json.get("ok") and (body or {}).get("password") and not r.json.get("first"):
        with db() as d:   # as if they had already chosen their own password (0.9.8: test_v098_choices.py checks that they must)
            d.execute("UPDATE users SET must_change = 0 WHERE username = ?", (body["username"].strip(),))
            d.commit()
    return r


def login(c, user, pw):
    r = post(c, "/api/auth/login", {"username": user, "password": pw})
    c.csrf = c.get("/api/auth/status").json["csrf"]
    return r


def by_id(field, sid):
    """0.8.13: the library title a media server's own id belongs to ('px' Plex, 'jf', 'em', 'si'): library keys are
    no longer server ids."""
    from reviewarr.library import lib
    return next(i for i in lib["items"].values() if str(i.get(field) or "") == str(sid))


def lkey(field, sid):
    return by_id(field, sid)["key"]
