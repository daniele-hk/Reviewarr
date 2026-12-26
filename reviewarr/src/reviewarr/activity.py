"""Background activity (0.6.9, Settings › System, admins only): what every background worker is doing, what is queued,
progress and an estimate; Run now for all of them, Pause for a few.

A pause is kept in settings.json, so it survives restarts and updates of the container until an admin resumes it
(a pause made on purpose must never undo itself). Only state already in memory is read
here: no outgoing request, nothing slow inside the request thread (Run now starts the work in its own thread)."""
import threading
import time
from datetime import datetime, timezone

from .settings import load_settings, update_section
from .util import lock

PAUSABLE = ("trailers", "mal", "tmdb", "mdblist", "omdb", "notify")
ORDER = ("trailers", "scan", "artwork", "tmdb", "mdblist", "omdb", "mal", "collections", "feeds", "spotlight", "notify", "backup", "tautulli")
NAMES = {"trailers": "Trailer warm-up", "scan": "Library scan", "artwork": "Artwork refresh", "tmdb": "TMDB refresh", "mdblist": "Ratings (MDBList)", "omdb": "Awards (OMDb)",
         "mal": "MyAnimeList matching", "collections": "Collections", "feeds": "Headlines (feeds)",
         "spotlight": "Spotlight lists", "notify": "Notifications", "backup": "Backup", "tautulli": "Viewing history"}
_seen = {}   # worker -> (time first seen running, done at that time): the estimate is measured on the run itself


# --------------------------------------------------------------------------
# pause (persistent)
# --------------------------------------------------------------------------
def paused(name):
    """Is this worker paused by an admin? Cheap enough for the scheduler (settings.json is small)."""
    if name not in PAUSABLE:
        return None
    try:
        return load_settings()["paused"].get(name) or None
    except Exception:  # noqa: BLE001 - a broken settings file must not stop the workers
        return None


def set_paused(name, on, who=""):
    if name not in PAUSABLE:
        return False
    with lock:
        cur = dict(load_settings()["paused"])
        cur[name] = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "by": str(who)[:64]} if on else None
        update_section("paused", **cur)
    return True


# --------------------------------------------------------------------------
# Run now
# --------------------------------------------------------------------------
def _bg(fn):
    threading.Thread(target=fn, daemon=True).start()


def run_now(name):
    """Starts a worker at once (or ends its rest). Returns (ok, message)."""
    from . import backups, colls, feeds, images, mal, news, notify, tautulli, tmdb, trailers
    from .library import media_configured, start_scan
    if name not in ORDER:
        return False, "Unknown worker"
    if paused(name):
        return False, "It is paused: resume it first"
    if name == "trailers":
        if not tmdb.key():
            return False, "Set the TMDB key first"
        trailers._warm.update(at=0.0, done_at=0.0)
        _bg(trailers.warm_tick)
    elif name == "scan":
        if not media_configured():
            return False, "Set up a media server first"
        if not start_scan(bool(load_settings()["schedule"]["include_episodes"]), "manual"):
            return False, "A scan is already running"
    elif name == "artwork":
        if images.art_job["status"] == "running":
            return False, "Already running"
        if not images.start_refresh():
            return True, "No artwork is missing"
    elif name == "tmdb":
        if not tmdb.key():
            return False, "Set the TMDB key first"
        _bg(lambda: tmdb.tmdb_refresh(limit=None))
    elif name == "mdblist":
        from . import mdblist
        if not mdblist.key():
            return False, "Set the MDBList key first"
        mdblist.run_now()   # 0.8.1: every title again (it did nothing while every title was up to date)
        _bg(lambda: mdblist.refresh(batches=5))
    elif name == "omdb":
        from . import omdb
        if not omdb.key():
            return False, "Set the OMDb key first"
        omdb.run_now()
    elif name == "mal":
        if not mal.enabled():
            return False, "MyAnimeList is switched off"
        _bg(lambda: mal.tick(force=True))
    elif name == "collections":
        if not tmdb.key():
            return False, "Set the TMDB key first"
        if not colls.tick(start_now=True):
            return True, "Every collection is already known"
    elif name == "feeds":
        _bg(lambda: feeds.tick(force=True))
    elif name == "spotlight":
        _bg(lambda: news.tick(force=True))
    elif name == "notify":
        _bg(lambda: notify.tick(force=True))
    elif name == "backup":
        _bg(lambda: backups.run_backup("manual"))
    elif name == "tautulli":   # 0.8.10: the viewing history, from Tautulli or Tracearr
        from . import tracearr
        src = tracearr.source()
        if not src:
            return False, "Set up Tautulli or Tracearr first"
        if src == "tracearr":
            tracearr._next[0] = 0.0
            _bg(tracearr.tick)
        else:
            tautulli._tt_next[0] = 0.0
            _bg(tautulli.tautulli_tick)
    return True, "Started"


# --------------------------------------------------------------------------
# the table
# --------------------------------------------------------------------------
def _eta(name, running, done, total):
    """Seconds left, from the pace of this run (after at least 5 items); None while unknown."""
    if not running or not total:
        _seen.pop(name, None)
        return None
    t0, d0 = _seen.setdefault(name, (time.time(), done))
    if done < d0:   # a new round started
        _seen[name] = (time.time(), done)
        return None
    step = done - d0
    if step < 5:
        return None
    return int((total - done) * (time.time() - t0) / step)


def _ts(v):
    """An ISO date or a time.time() number as epoch seconds (None when unknown)."""
    if not v:
        return None
    if isinstance(v, (int, float)):
        return int(v)
    try:
        d = datetime.fromisoformat(str(v))
        return int((d if d.tzinfo else d.astimezone()).timestamp())
    except ValueError:
        return None


_memo = {}   # 0.8.14: {name: (at, value)} of the counts that walk the whole library (once a minute is enough)


def _cached(name, fn, ttl=60):
    hit = _memo.get(name)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    v = fn()
    _memo[name] = (time.time(), v)
    return v


def _scan_copy():
    """scan_state without waiting for the library lock (a scan or a save can hold it for seconds)."""
    from .library import scan_state
    for _ in range(3):
        try:
            return dict(scan_state)
        except RuntimeError:   # changed while copied: once more
            continue
    with lock:
        return dict(scan_state)


def _row(name, state, sub="", what="", done=0, total=0, now="", last=None, nxt=None, error=""):
    return {"id": name, "name": NAMES[name], "sub": sub, "state": state, "what": what, "done": int(done or 0),
            "total": int(total or 0), "now": str(now or "")[:120], "last": _ts(last), "next": _ts(nxt), "error": error,
            "eta": _eta(name, state == "running", done or 0, total or 0),
            "can_pause": name in PAUSABLE, "can_run": state not in ("off", "paused")}


def _trailers(t):
    from . import tmdb, trailers
    from .library import lib
    if not tmdb.key():
        return _row("trailers", "off", "library", "Needs the TMDB key")
    items = lib.get("items") or {}
    total = _cached("trailers", lambda: sum(1 for i in items.values() if i.get("level") in ("movie", "show", "season")))
    w, q = trailers._warm, trailers._q.qsize()
    pos = min(w["pos"], total)
    resting = bool(w["done_at"]) and t - w["done_at"] < trailers.WARM_REST and not pos
    cur = trailers._cur.get("label") or ""
    if resting:
        return _row("trailers", "resting", "library, every 6 hours", "Whole library looked up", last=w["done_at"],
                    nxt=w["done_at"] + trailers.WARM_REST, now=cur)
    if pos or q:
        return _row("trailers", "running", "library", "%d in queue" % q if q else "", pos, total, now=cur)
    return _row("trailers", "queued", "library", "Starts when the queue is idle", 0, total, nxt=w["at"] + trailers.WARM_EVERY)


def _scan(t):
    from .library import lib, media_configured
    sch = load_settings()["schedule"]
    sc = _scan_copy()
    sub = ("automatic, " + str(sch.get("mode") or "")) if sch.get("enabled") else "manual only"
    if not media_configured():
        return _row("scan", "off", sub, "Set up a media server in Integrations")
    if sc.get("status") == "running":
        return _row("scan", "running", sub, sc.get("msg") or "Scanning", sc.get("done"), sc.get("total"), last=lib.get("scanned_at"))
    nxt = _ts(sch.get("next_run")) if sch.get("enabled") else None
    err = sc.get("msg") if sc.get("status") == "error" else ""
    state = "error" if err else "queued" if nxt and nxt - t < 3600 else "resting" if nxt else "idle"
    return _row("scan", state, sub, "%d titles" % len(lib.get("items") or {}), last=lib.get("scanned_at"), nxt=nxt, error=err)


def _artwork(t):
    from . import images
    j, pend = images.art_job, len(images._queue)
    if j["status"] == "running":
        src = {"tmdb": "TMDB", "jellyfin": "Jellyfin", "emby": "Emby", "silo": "Silo"}.get(j.get("source"), "Plex")
        return _row("artwork", "running", "from " + src, "Stopping" if j.get("stopping") else "", j["done"], j["total"])
    if pend:
        return _row("artwork", "running", "pictures asked by pages", "%d pictures downloading" % pend)
    return _row("artwork", "idle", "posters of movies and shows", "Nothing missing")


def _tmdb(t, p):
    from . import tmdb
    from .library import lib
    if not tmdb.key():
        return _row("tmdb", "off", "show details", "Needs the TMDB key")
    if p:
        return _row("tmdb", "paused", "show details", last=tmdb.tmdb_cache.get("last_run"))
    at = datetime.now(timezone.utc)
    due = _cached("tmdb", lambda: sum(1 for i in list(lib["items"].values()) if i["level"] == "show" and i.get("imdb")
                                      and tmdb.tmdb_due(tmdb.tmdb_cache["shows"].get(i["imdb"]), at)))
    err = tmdb.tmdb_cache.get("error") or ""
    state = "running" if tmdb.tmdb_lock.locked() else "error" if err else "queued" if due else "resting"
    return _row("tmdb", state, "show details, 25 every 20 s", "%d shows due" % due, last=tmdb.tmdb_cache.get("last_run"), error=err)


def _mdblist(t, p):
    from . import mdblist
    if not mdblist.key():
        return _row("mdblist", "off", "IMDb, Rotten Tomatoes, Metacritic and more", "Needs the MDBList key")
    if p:
        return _row("mdblist", "paused", "IMDb, Rotten Tomatoes, Metacritic and more", last=mdblist.state.get("last_run"))
    n = _cached("mdblist", lambda: len(mdblist.todo()))
    err = mdblist.state.get("error") or ""
    wait = mdblist.state.get("until") or 0
    st = "running" if mdblist.lock.locked() else "error" if err else "queued" if n else "resting"
    rated, nf = _cached("mdblist-counts", mdblist.counts)
    what = "%d titles with ratings · %d not on MDBList (asked again after a week)" % (rated, nf) + (" · %d due" % n if n else "")
    return _row("mdblist", st, "200 titles every 20 s, new titles every 6 hours, older ones less often", what,
                last=mdblist.state.get("last_run"), nxt=wait if wait > t else None, error=err)


def _omdb(t, p):
    from . import omdb
    sub = "awards, and ratings nobody else gave"
    if not omdb.key():
        return _row("omdb", "off", sub, "Needs the OMDb key")
    if p:
        return _row("omdb", "paused", sub, last=omdb.state.get("last_run"))
    n, (read, nf) = _cached("omdb", lambda: len(omdb.todo())), _cached("omdb-counts", omdb.counts)
    err, wait = omdb.state.get("error") or "", omdb.state.get("until") or 0
    today = n and not omdb.left()   # the rest goes on tomorrow
    st = "running" if omdb.lock.locked() else "error" if err else "queued" if n and not today and wait <= t else "resting"
    what = "%d titles read" % read + (" · %d not on OMDb" % nf if nf else "") + (" · %d to read%s" % (n, ", it goes on tomorrow" if today else "") if n else "")
    return _row("omdb", st, sub + ", up to %d titles a day" % omdb.DAY_CAP, what, last=omdb.state.get("last_run"),
                nxt=wait if wait > t else None, error=err)


def _mal(t, p):
    from . import mal
    if not mal.enabled():
        return _row("mal", "off", "seasons and franchises", "Switched off in Integrations")
    s = mal.state
    if p:
        return _row("mal", "paused", "seasons and franchises", s.get("phase") or "", s.get("done"), s.get("total"), last=s.get("last"))
    if s.get("running"):
        return _row("mal", "running", "seasons and franchises", s.get("phase") or "", s.get("done"), s.get("total"), last=s.get("last"))
    err = s.get("error") or ""
    return _row("mal", "error" if err else "resting", "seasons and franchises", "", last=s.get("last") or None,
                nxt=(s["last"] + 60) if s.get("last") else None, error=err)


def _collections(t):
    from . import colls, tmdb
    s = colls._state
    if not tmdb.key():
        return _row("collections", "off", "TMDB collections", "Needs the TMDB key")
    if s.get("running"):
        return _row("collections", "running", "TMDB collections", "", s.get("done"), s.get("total"), last=s.get("last"))
    err = s.get("error") or ""
    return _row("collections", "error" if err else "resting", "TMDB collections", "", last=s.get("last") or None, error=err)


def _feeds(t):
    from . import feeds
    s = feeds._state
    fs = s.get("feeds") or {}
    bad = [u for u, f in fs.items() if not f.get("ok")]
    err = ("%d feed%s did not answer" % (len(bad), "" if len(bad) == 1 else "s")) if bad else ""
    if feeds._lock.locked():
        return _row("feeds", "running", "every 30 minutes", "Reading %d feeds" % len(fs), last=s.get("at") or None)
    return _row("feeds", "error" if err else "resting", "every 30 minutes", "%d feeds" % len(fs), last=s.get("at") or None,
                nxt=(s["at"] + 1800) if s.get("at") else None, error=err)


def _ticked(name, sub, mod, every, p=None):
    at = mod._tick["at"] or None
    if p:
        return _row(name, "paused", sub, last=at)
    state = "running" if mod._lock.locked() else "resting"
    return _row(name, state, sub, "", last=at, nxt=(at + every) if at else None)


def _backup(t):
    bk = load_settings()["backup"]
    if not bk.get("enabled"):
        return _row("backup", "off", "daily", "Switched off in Backups")
    last = _ts(bk.get("last"))
    res = bk.get("result") or {}
    err = (res.get("msg") or "Last backup failed") if isinstance(res, dict) and res and not res.get("ok") else ""
    return _row("backup", "error" if err else "resting", "daily, keep %s" % bk.get("keep"), "", last=last,
                nxt=(last + 86400) if last else None, error=err)


def _tautulli(t):
    from . import tautulli, tracearr
    src = tracearr.source()
    if not src:
        return _row("tautulli", "off", "who watched what", "Add Tautulli or Tracearr in Integrations")
    s = load_settings()[src]
    err = s.get("error") or ""
    return _row("tautulli", "error" if err else "resting", "every 5 minutes (%s)" % src.capitalize(), "", last=s.get("last_sync"),
                nxt=(tracearr._next[0] if src == "tracearr" else tautulli._tt_next[0]) or None, error=err)


def table():
    """Every worker as a row, in a fixed order; each row is built on its own (one broken worker never hides the others)."""
    from . import news, notify
    t = time.time()
    pz = {n: paused(n) for n in PAUSABLE}
    build = {"trailers": lambda: _trailers(t), "scan": lambda: _scan(t), "artwork": lambda: _artwork(t),
             "tmdb": lambda: _tmdb(t, pz["tmdb"]), "mdblist": lambda: _mdblist(t, pz["mdblist"]), "omdb": lambda: _omdb(t, pz["omdb"]), "mal": lambda: _mal(t, pz["mal"]), "collections": lambda: _collections(t),
             "feeds": lambda: _feeds(t), "spotlight": lambda: _ticked("spotlight", "every 6 hours", news, 6 * 3600),
             "notify": lambda: _ticked("notify", "rules and digest, every 10 minutes", notify, 600, pz["notify"]),
             "backup": lambda: _backup(t), "tautulli": lambda: _tautulli(t)}
    rows = []
    for name in ORDER:
        try:
            r = build[name]()
        except Exception:  # noqa: BLE001
            r = _row(name, "error", "", "", error="Status not available")
        if pz.get(name):   # shown even when the worker is off: a pause is never forgotten
            r.update(state="paused", can_run=False, eta=None)
        r["paused"] = pz.get(name)
        rows.append(r)
    return rows


_brief = {"at": 0, "v": ""}


def brief():
    """For the sidebar dot (admins): "run" while something works, "paused" when something is paused, else "".
    0.8.14: kept 10 seconds (every page asks it with /api/state)."""
    if time.time() - _brief["at"] < 10:
        return _brief["v"]
    try:
        rows = table()
    except Exception:  # noqa: BLE001
        return ""
    _brief.update(at=time.time(), v="run" if any(r["state"] == "running" for r in rows) else "paused" if any(r["state"] == "paused" for r in rows) else "")
    return _brief["v"]
    if any(r["state"] == "running" for r in rows):
        return "run"
    return "paused" if any(r["state"] == "paused" for r in rows) else ""

