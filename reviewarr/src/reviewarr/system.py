"""Settings › System: what the app keeps on disk, the automatic clean-up of caches, and the developer's measurements.

Measuring is for developing Reviewarr and is off unless the container sets REVIEWARR_DEVELOPER=1: nothing is recorded,
shown or downloadable without it. Even then it is local only: request times stay in memory on this server, nothing
is sent anywhere, and only admins can read them.
"""
import functools
import os
import re
import threading
import time

from .util import CACHE_DIR, DATA, saved

MEASURING = os.environ.get("REVIEWARR_DEVELOPER", "").strip() == "1"
KEEP = 24 * 3600
_req = {}          # endpoint → [(time, seconds)]
_lock = threading.Lock()
_started = time.time()
_pruned = {"at": 0.0, "files": 0, "bytes": 0}

# caches of pictures from other sites: they come back by themselves when needed, so old ones can go
CACHES = [
    ("img", "Posters and backdrops (your media server, TMDB)", 180),
    ("tmdb_img", "TMDB pictures (Soon in theaters, people, collections)", 90),
    ("mal_img", "MyAnimeList and AniList pictures", 90),
    ("cast", "Cast photos", 90),
    ("arr_img", "Radarr and Sonarr pictures (calendar)", 30),
    ("news_img", "Headline pictures", 3),
]
FILES = [
    ("cache/tmdb_meta.json", "TMDB details (kept in memory, saved every 30 s)"),
    ("cache/mal.json", "MyAnimeList entries"),
    ("cache/mal_franchises.json", "Anime franchises"),
    ("cache/anime_ids.json", "Anime ID table (Kometa)"),
    ("library.json", "Library (from your media server)"),
    ("reviews.db", "Reviews, users, notifications, headlines"),
    ("logs.db", "Logs"),
    ("history.db", "Watch history"),
]


def record(endpoint, seconds):
    if not MEASURING or not endpoint:
        return
    now = time.time()
    with _lock:
        lst = _req.setdefault(endpoint, [])
        lst.append((now, seconds))
        if len(lst) > 3000 or (lst and now - lst[0][0] > KEEP):
            _req[endpoint] = [x for x in lst[-3000:] if now - x[0] <= KEEP]


def _pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(len(xs) * p))] if xs else 0


def timings():
    now = time.time()
    with _lock:
        snap = {k: [s for t, s in v if now - t <= KEEP] for k, v in _req.items()}
    rows = [{"endpoint": k, "calls": len(v), "median": round(_pct(v, .5), 3), "p95": round(_pct(v, .95), 3), "max": round(max(v), 3)}
            for k, v in snap.items() if v]
    rows.sort(key=lambda r: -r["p95"])
    allv = [s for v in snap.values() for s in v]
    return {"rows": rows[:25], "median": round(_pct(allv, .5), 3), "calls": len(allv)}


def _walk(path):
    n = size = 0
    oldest = None
    for root, _, files in os.walk(path):
        for name in files:
            try:
                st = os.stat(os.path.join(root, name))
            except OSError:
                continue
            n += 1
            size += st.st_size
            oldest = st.st_mtime if oldest is None else min(oldest, st.st_mtime)
    return n, size, oldest


def memory():
    """Memory of this process in bytes (Linux), 0 when unknown."""
    try:
        with open("/proc/self/status", encoding="ascii") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    return 0


def report():
    """What every admin sees: the picture caches."""
    caches = []
    for d, label, days in CACHES:
        n, size, oldest = _walk(os.path.join(CACHE_DIR, d))
        caches.append({"id": d, "label": label, "files": n, "bytes": size, "days": days, "oldest": oldest})
    return {"caches": caches, "pruned": dict(_pruned), "measuring": MEASURING}


def developer_report():
    """The same, with the numbers that only help to develop Reviewarr (MEASURING)."""
    from .db import db
    files = []
    for rel, label in FILES:
        p = os.path.join(DATA, rel)
        try:
            files.append({"name": rel, "label": label, "bytes": os.path.getsize(p)})
        except OSError:
            continue
    counts = {}
    try:
        with db() as c:
            for name, q in (("headlines", "SELECT COUNT(*) FROM feed_items"), ("notices", "SELECT COUNT(*) FROM notices"),
                            ("reviews", "SELECT COUNT(*) FROM reviews")):
                try:
                    counts[name] = c.execute(q).fetchone()[0]
                except Exception:  # noqa: BLE001
                    pass
    except Exception:  # noqa: BLE001
        pass
    from . import tmdb
    from .library import lib
    counts["tmdb_details"] = len(tmdb._meta["data"] or {})
    counts["library_items"] = len(lib["items"])
    return dict(report(), files=files, counts=counts, memory=memory(), uptime=int(time.time() - _started),
                threads=threading.active_count(), timings=timings())


def prune(only=None, everything=False):
    """Removes cached pictures older than their limit (or all of one cache with everything=True)."""
    files = size = 0
    for d, _, days in CACHES:
        if only and d != only:
            continue
        limit = time.time() - days * 86400
        for root, _, names in os.walk(os.path.join(CACHE_DIR, d)):
            for name in names:
                p = os.path.join(root, name)
                try:
                    st = os.stat(p)
                    if everything or st.st_mtime < limit:
                        os.remove(p)
                        files += 1
                        size += st.st_size
                except OSError:
                    continue
    if not only or only == "img":
        try:
            from . import images
            images._missing.clear()
        except Exception:  # noqa: BLE001
            pass
    _pruned.update(at=time.time(), files=_pruned["files"] + files, bytes=_pruned["bytes"] + size)
    return {"files": files, "bytes": size}


CAP_AFTER = 256 * 1024 ** 2   # new pictures worth this much: the caches are measured again without waiting for the hour
CACHE_CAP = 2 * 1024 ** 3   # bytes per picture cache: past this the oldest pictures go (audit 0.7.0: pictures fetched
_capped = {"at": 0.0}       # for any user were only removed by age, so a disk could fill before the daily clean-up)


def cap_sizes(cap=CACHE_CAP):
    """Keeps every picture cache under cap, removing the oldest pictures first."""
    removed = 0
    for d, _, _days in CACHES:
        rows, total = [], 0
        for root, _, names in os.walk(os.path.join(CACHE_DIR, d)):
            for name in names:
                p = os.path.join(root, name)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                rows.append((st.st_mtime, st.st_size, p))
                total += st.st_size
        if total <= cap:
            continue
        for _m, sz, p in sorted(rows):
            if total <= cap * 0.9:
                break
            try:
                os.remove(p)
                total -= sz
                removed += 1
            except OSError:
                continue
    return removed


def tick():
    """From the scheduler: once a day the old cached pictures go; every hour, or sooner when many new pictures
    came in, no cache may pass its size cap."""
    if time.time() - _pruned["at"] > 86400:
        prune()
    if time.time() - _capped["at"] > 3600 or saved["bytes"] > CAP_AFTER:
        _capped["at"], saved["bytes"] = time.time(), 0
        cap_sizes()


# ---------------------------------------------------------------- 0.8.14: the performance report (developer only, local)
# The performance report of Settings › System, to tune Reviewarr on real use: every request, the slow ones with
# what else was going on, the outgoing requests per service, the shape of the library and the background workers.
# Nothing personal: no user names, no titles, no addresses of the home network, no query strings, no keys.
import collections as _collections
import re as _re

_inflight = {"n": 0}
_slow = _collections.deque(maxlen=400)   # the slow requests, newest last
SLOW = 0.3
_out = {}                                 # (service, path) -> [(time, seconds, ok)]
_since = {"at": time.time()}


def enter():
    with _lock:
        _inflight["n"] += 1
        return _inflight["n"]


def leave():
    with _lock:
        _inflight["n"] = max(0, _inflight["n"] - 1)


def _busy():
    """The background work going on right now (cheap flags only)."""
    out = []
    checks = (
        ("scan", lambda: __import__("reviewarr.library", fromlist=["x"]).scan_state.get("status") == "running"),
        ("artwork", lambda: __import__("reviewarr.images", fromlist=["x"]).art_job.get("status") == "running"),
        ("pictures", lambda: len(__import__("reviewarr.images", fromlist=["x"])._queue) > 0),
        ("trailers", lambda: __import__("reviewarr.trailers", fromlist=["x"])._q.qsize() > 0 or bool(__import__("reviewarr.trailers", fromlist=["x"])._warm.get("pos"))),
        ("tmdb", lambda: __import__("reviewarr.tmdb", fromlist=["x"]).tmdb_lock.locked()),
        ("mdblist", lambda: __import__("reviewarr.mdblist", fromlist=["x"]).lock.locked()),
        ("omdb", lambda: __import__("reviewarr.omdb", fromlist=["x"]).lock.locked()),
        ("feeds", lambda: __import__("reviewarr.feeds", fromlist=["x"])._lock.locked()),
    )
    for name, fn in checks:
        try:
            if fn():
                out.append(name)
        except Exception:  # noqa: BLE001
            pass
    return out


def record_slow(endpoint, seconds, inflight, role):
    if not MEASURING or seconds < SLOW:
        return
    _slow.append({"at": int(time.time()), "request": endpoint, "ms": round(seconds * 1000), "together": inflight,
                  "role": role, "busy": _busy()})


_ID = _re.compile(r"^(?=.*\d)[\w.~:-]{3,}$")   # an id; a short version such as /3/ stays


def _service(url):
    """A name for where a request went: the integration it belongs to, a public site by its host name, or
    'local address' (never an address of the home network)."""
    import urllib.parse
    try:
        from . import netguard
        from .settings import integ
        o = netguard.origin(url)
        for name in ("plex", "jellyfin", "emby", "silo", "tautulli", "tracearr", "radarr", "sonarr", "compatible"):
            u = integ(name + "_url")
            if u and netguard.origin(u) == o:
                return name
        host = urllib.parse.urlsplit(url).hostname or ""
    except Exception:  # noqa: BLE001
        return "unknown"
    if not host or _re.fullmatch(r"[\d.]+|\[?[0-9a-f:]+\]?", host) or host.endswith((".local", ".lan", ".home", ".internal")) or "." not in host:
        return "local address"
    return host


@functools.lru_cache(maxsize=1)
def _words():
    """The words Reviewarr itself writes in the addresses it asks ("/3/movie/%s/credits"), read once from its own files."""
    out = set()
    for name in os.listdir(os.path.dirname(os.path.abspath(__file__))):
        if name.endswith(".py"):
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), name), encoding="utf-8") as f:
                for s in re.findall(r"""["'][^"'\n]*/[^"'\n]*["']""", f.read()):
                    out.update(re.findall(r"(?:(?<=/)|(?<=[\"']))[A-Za-z][\w.-]*(?=[/?\"'])", s))
    return frozenset(out)


def _path(url):
    """The path with ids replaced ({id}) and no query: /3/movie/{id}/credits. 0.9.8: anything that is not a word of
    Reviewarr's own is left out ({...}): it can be the name of a person, of a list or of a title."""
    import urllib.parse
    p = urllib.parse.urlsplit(url).path or "/"
    parts = [x if not x or len(x) < 3 and x.isdigit() else "{id}" if _ID.match(x) else x if x in _words() else "{...}" for x in p.split("/")]
    return "/".join(parts)[:120]


def record_out(url, seconds, ok):
    if not MEASURING:
        return
    k = (_service(url), _path(url))
    now = time.time()
    with _lock:
        lst = _out.setdefault(k, [])
        lst.append((now, seconds, ok))
        if len(lst) > 2000:
            _out[k] = lst[-2000:]
        if len(_out) > 600:   # bounded: the least used paths go first
            for key in sorted(_out, key=lambda x: len(_out[x]))[:100]:
                _out.pop(key, None)


def reset():
    """Measures start again (after an update, to compare)."""
    with _lock:
        _req.clear()
        _out.clear()
        _slow.clear()
        _since["at"] = time.time()


def _stats(xs):
    return {"calls": len(xs), "p50": round(_pct(xs, .5) * 1000), "p75": round(_pct(xs, .75) * 1000), "p95": round(_pct(xs, .95) * 1000),
            "p99": round(_pct(xs, .99) * 1000), "max": round(max(xs) * 1000) if xs else 0, "total_s": round(sum(xs), 1)}


def full_report():
    """The downloadable report (Settings › System › Download report). Times in milliseconds."""
    import gc
    import platform
    import sys
    from . import VERSION
    now = time.time()
    with _lock:
        req = {k: [(t, s) for t, s in v if now - t <= KEEP] for k, v in _req.items()}
        out = {k: list(v) for k, v in _out.items()}
        slow = list(_slow)
    rows = [dict(request=k, **_stats([s for _, s in v])) for k, v in req.items() if v]
    rows.sort(key=lambda r: -r["total_s"])
    hours = {}
    for v in req.values():
        for t, s in v:
            hours.setdefault(time.localtime(t).tm_hour, []).append(s)
    by_hour = [dict(hour=h, **_stats(hours[h])) for h in sorted(hours)]
    outgoing = [dict(service=k[0], path=k[1], errors=sum(1 for _, _, ok in v if not ok), **_stats([s for _, s, _ in v])) for k, v in out.items() if v]
    outgoing.sort(key=lambda r: -r["total_s"])
    try:
        load = os.getloadavg()
    except (OSError, AttributeError):
        load = None
    names = _collections.Counter(_re.sub(r"[-_ ]?\d+$", "", t.name) for t in threading.enumerate())
    cpu = os.times()
    base = developer_report()
    return {
        "made": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "version": VERSION, "measured_since": int(now - max(_since["at"], _started)),
        "uptime": int(now - _started), "python": sys.version.split()[0], "platform": platform.system(), "cpus": os.cpu_count(),
        "load": load, "memory": memory(), "cpu_s": {"user": round(cpu.user, 1), "system": round(cpu.system, 1)},
        "threads": dict(names.most_common(30)), "gc": gc.get_count(),
        "requests": rows, "by_hour": by_hour, "slow": slow[-300:], "outgoing": outgoing[:200],
        "library": _library_shape(), "background": _background(), "scans": _scans(),
        "caches": [[c["id"], c["files"], c["bytes"]] for c in base["caches"]], "files": [[f["name"], f["bytes"]] for f in base["files"]],
        "counts": base["counts"], "setup": _setup(),
    }


def _library_shape():
    from .library import lib
    items = lib.get("items") or {}
    levels = _collections.Counter(i.get("level") for i in items.values())
    servers = {f: sum(1 for i in items.values() if i.get(f) and i.get("level") in ("movie", "show")) for f in ("px", "jf", "em", "si")}
    out = {"levels": dict(levels), "titles_per_server": servers,
           "with_tmdb": sum(1 for i in items.values() if i.get("tmdb") and i.get("level") in ("movie", "show")),
           "anime": sum(1 for i in items.values() if i.get("anime") and i.get("level") in ("movie", "show"))}
    try:
        from contextlib import closing
        from .tautulli import hdb
        with closing(hdb()) as c:
            out["plays"] = dict(c.execute("SELECT COALESCE(source, ''), COUNT(*) FROM plays GROUP BY 1").fetchall())
    except Exception:  # noqa: BLE001
        pass
    try:
        from .db import db
        with db() as c:
            for name, q in (("users", "SELECT COUNT(*) FROM users"), ("follows", "SELECT COUNT(*) FROM follows"),
                            ("media_links", "SELECT COUNT(*) FROM media_links"), ("notes", "SELECT COUNT(*) FROM notes")):
                try:
                    out[name] = c.execute(q).fetchone()[0]
                except Exception:  # noqa: BLE001
                    pass
    except Exception:  # noqa: BLE001
        pass
    return out


def _background():
    try:
        from . import activity
        rows = [{k: r.get(k) for k in ("id", "state", "what", "done", "total", "eta", "last", "next", "paused") if k in r} for r in activity.table()]
        return [dict(r, paused=bool(r.get("paused"))) for r in rows]   # not who paused it
    except Exception:  # noqa: BLE001
        return []


def _scans():
    from .util import SCAN_HISTORY_PATH, read_json
    keep = ("at", "trigger", "ok", "seconds", "items", "first", "watched_n", "ratings_n", "added_n", "removed_n", "jf", "em", "si", "px")
    return [{k: e.get(k) for k in keep if k in e} for e in (read_json(SCAN_HISTORY_PATH, []) or [])[:10] if isinstance(e, dict)]


def _setup():
    """Which parts are set up (yes / no only) and the settings that change the load."""
    try:
        from . import emby, jellyfin, mdblist, omdb, plex, silo, tmdb
        from .settings import load_settings
        s = load_settings()
        return {"servers": {n: bool(m.configured()) for n, m in (("plex", plex), ("jellyfin", jellyfin), ("emby", emby), ("silo", silo))},
                "tmdb": bool(tmdb.key()), "mdblist": bool(mdblist.key()), "omdb": bool(omdb.key()),
                "schedule": {k: s["schedule"].get(k) for k in ("enabled", "mode", "include_episodes")},
                "images": {k: v for k, v in s["images"].items() if isinstance(v, (bool, int, str)) and len(str(v)) < 40}}
    except Exception:  # noqa: BLE001
        return {}
