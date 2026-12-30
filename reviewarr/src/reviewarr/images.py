"""Artwork proxy with a disk cache: the browser never talks to the media server, so tokens stay on the server."""
import contextlib
import hashlib
import os
import threading
import time

from . import emby, jellyfin, netguard, plex, silo
from .util import CACHE_DIR

SIZES = {"poster": (300, 450), "backdrop": (1280, 720), "still": (480, 270)}
_missing = {}          # path -> time of the last failure (avoid hammering the server)
_sem = threading.BoundedSemaphore(4)


@contextlib.contextmanager
def _slot():
    """A place to download one picture: a job of the background waits for its turn, a web request is never kept waiting
    in line (netguard.Busy, the page asks again): twelve of them would stop the whole app."""
    t = netguard.ticket()
    if t:
        t.take()
        yield
    else:
        with _sem:
            yield


def _path_for(item, kind):
    from .library import lib
    lv = item["level"]
    show = lib["items"].get(item.get("show_key") or "")
    season = lib["items"].get(item.get("season_key") or "")
    if kind == "poster":
        if lv == "episode":
            return (season or {}).get("thumb") or (show or {}).get("thumb") or ""
        return item.get("thumb") or (show or {}).get("thumb") or ""
    if kind == "backdrop":
        return item.get("art") or (show or {}).get("art") or ""
    if kind == "still":
        return item.get("thumb") if lv == "episode" else ""
    return ""


def cache_file(item, kind, path, source="plex"):
    h = hashlib.sha256(path.encode()).hexdigest()[:12]
    return os.path.join(CACHE_DIR, "img", kind, "%s-%s%s.jpg" % (item["key"], "" if source == "plex" else source + "-", h))


SOURCES = {"plex": "Plex (your artwork, with any overlay)", "jellyfin": "Jellyfin (your artwork on Jellyfin)",
           "emby": "Emby (your artwork on Emby)", "silo": "Silo (your posters on Silo)",
           "tmdb": "TMDB (clean, original posters)", "local": "Local folder (your own images in /data/artwork)"}


_src = {"v": None, "at": 0.0}


def sources():
    if _src["v"] is None or time.time() - _src["at"] > 10:
        from .settings import load_settings
        im = load_settings()["images"]
        order = [s for s in (im.get("sources") or ["plex"]) if s in SOURCES]
        if "local" not in order and not im.get("local_off"):   # 0.8.4: on unless the admin unticked it
            order.insert(0, "local")
        _src.update(v=order or ["plex"], at=time.time(), first=im.get("local_first", True) is not False)
    return _src["v"]


def local_first():
    """0.8.4: a title's own image in the local folder wins over every other source (Settings toggle, on by default)."""
    sources()
    return _src.get("first", True)


def ready(src):
    """The source can give artwork now (its server or key is set up)."""
    if src == "plex":
        return plex.configured()
    if src == "jellyfin":
        return jellyfin.configured()
    if src == "emby":
        return emby.configured()
    if src == "silo":
        return silo.configured()
    if src == "local":
        from . import localart
        return localart.count() > 0
    from . import tmdb
    return bool(tmdb.key())


def available():
    """Names of the sources for Settings (0.7.1). 0.8.11: only the ones set up (a media server or TMDB
    that is not configured is not offered at all); the local folder is always there."""
    out = {k: v for k, v in SOURCES.items() if k == "local" or ready(k)}
    from . import localart
    n = localart.count()
    out["local"] = SOURCES["local"] + (" · %d found" % n if n else " · empty for now")
    return out


def _tmdb_ids(item):
    """(kind 'movie'|'tv', tmdb id, season number or None) for TMDB artwork."""
    from .library import lib
    lv = item["level"]
    top = item if lv in ("movie", "show") else lib["items"].get(item.get("show_key") or "")
    if not top:
        return None
    kind = "movie" if top["level"] == "movie" else "tv"
    season = item.get("season") if lv in ("season", "episode") else None
    return kind, top.get("tmdb") or "", top.get("imdb") or "", season


def type_of(f):
    """The kind of a kept picture, from its own first bytes."""
    from .feeds import picture_type
    try:
        with open(f, "rb") as h:
            return picture_type(h.read(16)) or "image/jpeg"
    except OSError:
        return "image/jpeg"


def _store(f, data):
    from .util import write_file
    write_file(f, data)


def _fresh(f):
    if os.path.exists(f):
        try:
            os.utime(f, None)   # last use: unused files are cleaned up eventually
        except OSError:
            pass
        return True
    return False


def _from_plex(item, kind):
    from .library import is_plex
    path = _path_for(item, kind) if is_plex(item) else ""
    if not path or not plex.configured():
        return None
    f = cache_file(item, kind, path)
    if _fresh(f):
        return f
    if time.time() - _missing.get(path, 0) < 3600:
        return None
    with _slot():
        if os.path.exists(f):
            return f
        try:
            data = plex.fetch_image(path, *SIZES[kind])
        except Exception:  # noqa: BLE001
            _missing[path] = time.time()
            return None
        _store(f, data)
    return f


def _jf_target(item, kind, fields=("jf", "jf_p", "jf_b")):
    """(Jellyfin id, kind) of the image to show for an item: like _path_for, the season's or show's poster for an
    episode, the show's backdrop for a season or episode. None when Jellyfin has none. fields: Emby's (0.8.11)."""
    from .library import lib
    fid, fp, fb = fields
    show = lib["items"].get(item.get("show_key") or "") or {}
    season = lib["items"].get(item.get("season_key") or "") or {}
    lv = item["level"]
    if kind == "poster":
        chain = [season, show] if lv == "episode" else [item, show]
        for x in chain:
            if x.get(fid) and x.get(fp):
                return x[fid], "poster"
    elif kind == "backdrop":
        for x in (item, show):
            if x.get(fid) and x.get(fb):
                return x[fid], "backdrop"
    elif kind == "still" and lv == "episode" and item.get(fid) and item.get(fp):
        return item[fid], "still"
    return None


def _em_target(item, kind):
    return _jf_target(item, kind, emby.SERVER.fields)


def _si_target(item, kind):   # 0.8.13
    return _jf_target(item, kind, silo.SERVER.fields)


def _from_jellyfin(item, kind, srv=None):
    srv = srv or jellyfin.SERVER
    target = _jf_target(item, kind, srv.fields)
    if not target or not srv.configured():
        return None
    jid, jkind = target
    f = os.path.join(CACHE_DIR, "img", kind, "%s-%s-%s.jpg" % (item["key"], srv.source, jid[:12]))
    if _fresh(f):
        return f
    marker = "%s:%s:%s" % (srv.prefix, jid, jkind)
    if time.time() - _missing.get(marker, 0) < 3600:
        return None
    with _slot():
        if os.path.exists(f):
            return f
        try:
            data = srv.fetch_image(jid, jkind, *SIZES[kind])
        except Exception:  # noqa: BLE001
            _missing[marker] = time.time()
            return None
        _store(f, data)
    return f


def _from_local(item, kind):
    from . import localart
    return localart.get(item, kind)


def _from_emby(item, kind):
    return _from_jellyfin(item, kind, emby.SERVER)


def _from_silo(item, kind):
    return _from_jellyfin(item, kind, silo.SERVER)


_DIRECT = {"plex": _from_plex, "jellyfin": _from_jellyfin, "emby": _from_emby, "silo": _from_silo, "local": _from_local}


def names_for(item, kind, local=True):
    """{source: file name} of every cached picture an item may have for one kind (cleanup keeps them; 0.8.13: the
    key move renames them)."""
    from .library import is_plex
    names = {}
    path = _path_for(item, kind) if is_plex(item) else ""
    if path:
        names["plex"] = os.path.basename(cache_file(item, kind, path))
    for src, target in (("jellyfin", _jf_target), ("emby", _em_target), ("silo", _si_target)):
        t = target(item, kind)
        if t:
            names[src] = "%s-%s-%s.jpg" % (item["key"], src, t[0][:12])
    if kind != "still":
        names["tmdb"] = "%s-tmdb.jpg" % item["key"]
    if local:   # 0.8.4: the copy of the title's image from the local folder
        from . import localart
        n = localart.cache_name(item, kind)
        if n:
            names["local"] = n
    return names


def forget(key):
    """0.8.13 (Fix match): a title's ids changed: its pictures are looked for again now, not after the wait of a
    failed try, and a TMDB picture of the old match goes."""
    for kind in SIZES:
        _missing.pop("tmdb:%s:%s" % (key, kind), None)
        try:
            os.remove(os.path.join(CACHE_DIR, "img", kind, "%s-tmdb.jpg" % key))
        except OSError:
            pass


def _tmdb_file(item, kind):
    return os.path.join(CACHE_DIR, "img", kind, "%s-tmdb.jpg" % item["key"])


def _tmdb_fetch(item, kind):
    """Download one TMDB image (slow: several requests). Only called by the background workers."""
    from . import tmdb
    if kind == "still" or not tmdb.key():
        return None
    f = _tmdb_file(item, kind)
    if os.path.exists(f):
        return f
    marker = "tmdb:%s:%s" % (item["key"], kind)
    if time.time() - _missing.get(marker, 0) < 6 * 3600:
        return None
    ids = _tmdb_ids(item)
    path = tmdb.art_path(ids[0], ids[1], ids[2], ids[3], kind=kind) if ids else ""
    if not path:
        _missing[marker] = time.time()
        return None
    try:
        data = tmdb.fetch_image(path, "w342" if kind == "poster" else "w1280")
    except Exception:  # noqa: BLE001
        _missing[marker] = time.time()
        return None
    _store(f, data)
    with _qlock:
        _done_log.append((time.time(), item["key"], kind))
    return f


def busy():
    """0.9.9: covers are being downloaded now."""
    return bool(_queued) or art_job["status"] == "running"


def recent(since):
    """Images that became available after `since` (the page swaps them in without a reload)."""
    with _qlock:
        out = [(k, kind) for t, k, kind in _done_log if t > since]
    return out[-500:]


# --------------------------------------------------------------------------
# Background downloads: a page never waits for TMDB. Four workers, a small queue.
# --------------------------------------------------------------------------
_queue, _queued, _qlock = [], set(), threading.Condition()
_done_log = __import__("collections").deque(maxlen=6000)


def _enqueue(item, kind):
    k = (item["key"], kind)
    with _qlock:
        if k in _queued or len(_queue) > 5000:
            return
        _queued.add(k)
        _queue.append(k)
        _qlock.notify()


def _worker():
    from .library import lib
    while True:
        with _qlock:
            while not _queue:
                _qlock.wait()
            key, kind = _queue.pop(0)
        try:
            item = lib["items"].get(key)
            if item:
                _tmdb_fetch(item, kind)
        except Exception:  # noqa: BLE001
            pass
        finally:
            with _qlock:
                _queued.discard((key, kind))


_started = []


def _ensure_workers():
    if not _started:
        _started.append(True)
        for _ in range(4):
            threading.Thread(target=_worker, daemon=True).start()


def get_image(item, kind):
    """(path, final) of a cached JPEG. Uses the admin's source order; when the preferred source is still
    being downloaded in the background, the Plex image is served meanwhile (final=False: short browser cache)."""
    if kind not in SIZES:
        return None, False
    from . import tmdb
    waiting = False
    order = sources()
    if "local" in order and local_first():   # 0.8.4: your own image first, whatever the order
        order = ["local"] + [x for x in order if x != "local"]
    for src in order:
        if src == "tmdb":
            f = _tmdb_file(item, kind)
            if kind != "still" and os.path.exists(f):
                _fresh(f)
                return f, True
            if kind != "still" and tmdb.key() and time.time() - _missing.get("tmdb:%s:%s" % (item["key"], kind), 0) > 6 * 3600:
                _ensure_workers()
                _enqueue(item, kind)
                waiting = True
        else:
            f = _DIRECT[src](item, kind)
            if f:
                return f, not waiting
    for src in ("plex", "jellyfin", "emby", "silo"):   # nothing from the chosen sources yet: the media servers as a stand-in
        f = _DIRECT[src](item, kind)
        if f:
            return f, False
    if "tmdb" not in order and kind != "still" and tmdb.key():   # 0.8.13: no server has it: TMDB, the same for everybody
        f = _tmdb_file(item, kind)
        if os.path.exists(f):
            _fresh(f)
            return f, True
        if time.time() - _missing.get("tmdb:%s:%s" % (item["key"], kind), 0) > 6 * 3600:
            _ensure_workers()
            _enqueue(item, kind)
    return None, False


_ep = {"v": 0, "at": 0.0}


def epoch():
    """Version of the artwork: part of every image URL, so browsers drop old images after a change."""
    if time.time() - _ep["at"] > 10:
        from .settings import load_settings
        _ep.update(v=int(load_settings()["images"].get("epoch") or 0), at=time.time())
    return _ep["v"]


def bump_epoch():
    from .settings import load_settings, update_section
    update_section("images", epoch=int(load_settings()["images"].get("epoch") or 0) + 1)
    _ep["at"] = 0
    _src["at"] = 0
    _missing.clear()


# --------------------------------------------------------------------------
# Artwork refresh job (after changing the sources or clearing the cache): posters of every movie and show
# --------------------------------------------------------------------------
art_job = {"status": "idle", "done": 0, "total": 0, "source": "", "pending": 0, "ended": 0.0}
_job_lock = threading.Lock()
_stop = threading.Event()          # 0.7.2: Stop in Settings › Library & scans
_job = {"thread": None}


def job_state():
    """The refresh job for /api/state: 'stopped' only for a minute after a Stop, then 'idle' again."""
    j = dict(art_job, pending=len(_queue))
    if j["status"] == "stopped" and time.time() - j.get("ended", 0) > 60:
        j["status"] = "idle"
    return j


def stop_refresh():
    """Stop a running refresh: the titles not reached yet are skipped (what was downloaded stays). True if one ran."""
    if art_job["status"] != "running":
        return False
    _stop.set()
    art_job["stopping"] = True   # 0.7.3: the top bar says so at once (the downloads under way end first)
    return True


def start_refresh(after_stop=False):
    """Download the posters of every movie and show from the first source. after_stop: a refresh that is ending
    after a Stop is awaited first (Undo), in the background."""
    from .library import lib
    t = _job["thread"]
    if after_stop and art_job["status"] == "running" and t is not None and t.is_alive():
        def later():
            t.join(120)
            start_refresh()
        threading.Thread(target=later, daemon=True).start()
        return True
    if art_job["status"] == "running":
        return False
    first = next((s for s in sources() if s != "local" and ready(s)), None)   # 0.7.1: a source not set up is skipped; 0.8.4: local files need no download
    if not first:
        return False
    items = [i for i in lib["items"].values() if i["level"] in ("movie", "show")]
    if first == "tmdb":   # what is already there needs no work: only count the missing ones
        items = [i for i in items if not os.path.exists(_tmdb_file(i, "poster"))]
    if not items:
        return False
    _stop.clear()
    art_job.update(status="running", done=0, total=len(items), source=first, stopping=False)

    def run():
        from concurrent.futures import ThreadPoolExecutor

        def one(i):
            if _stop.is_set():
                return
            try:
                if first == "tmdb":
                    _tmdb_fetch(i, "poster")
                else:
                    _DIRECT[first](i, "poster")
            except Exception:  # noqa: BLE001
                pass
            with _job_lock:
                art_job["done"] += 1
        with ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(one, items))
        stopped = _stop.is_set()
        art_job.update(status="stopped" if stopped else "done", ended=time.time(), stopping=False)
        from .logs import log
        if stopped:
            log("app", "Artwork refresh from %s stopped: %d of %d titles" % (first, art_job["done"], len(items)), user="", ip="")
        else:
            log("app", "Artwork refreshed from %s: %d titles" % (first, len(items)), user="", ip="")
    _job["thread"] = threading.Thread(target=run, daemon=True)
    _job["thread"].start()
    return True


def get_person(url, side=200):
    """Photo of an actor (0.9.1: side 600 for a page that shows it large). Plex (or Jellyfin, 'jfp:<person id>'; Emby, 'emp:<person id>') fetches and resizes it (we
    never connect to arbitrary hosts ourselves)."""
    srv = next((s for s in (jellyfin.SERVER, emby.SERVER) if isinstance(url, str) and url.startswith(s.photo)), None)
    jfp = url[len(srv.photo):] if srv else ""
    if srv:
        if not srv.ID.fullmatch(jfp) or not srv.configured():
            return None
    elif not url or not plex.configured() or not (url.startswith("/") or url.startswith("https://") or url.startswith("http://")):
        return None
    f = os.path.join(CACHE_DIR, "img", "person", hashlib.sha256(url.encode()).hexdigest()[:20] + ("" if side == 200 else "-%d" % side) + ".jpg")
    if os.path.exists(f):
        return f
    if time.time() - _missing.get(url, 0) < 3600:
        return None
    with _slot():
        try:
            data = srv.fetch_image(jfp, "poster", side, side) if srv else plex.fetch_image(url, side, side)
        except Exception:  # noqa: BLE001
            _missing[url] = time.time()
            return None
        _store(f, data)
    return f


_stats = {"at": 0, "v": None}


def cache_stats():
    """{files, bytes} of the picture cache. 0.8.14: counted at most every 5 minutes (thousands of files, read on
    every visit of Settings), with scandir (one call per folder instead of one per file)."""
    if _stats["v"] is not None and time.time() - _stats["at"] < 300:
        return dict(_stats["v"])
    total = n = 0
    stack = [os.path.join(CACHE_DIR, "img")]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            total += e.stat(follow_symlinks=False).st_size
                            n += 1
                    except OSError:
                        pass
        except OSError:
            pass
    _stats.update(at=time.time(), v={"files": n, "bytes": total})
    return {"files": n, "bytes": total}


MAX_CACHE = 8 * 1024 ** 3   # bytes: the ones used longest ago go first


def clean_cache(keep_days=180, everything=False):
    limit = time.time() - keep_days * 86400
    removed, kept = 0, []
    for root, _, files in os.walk(os.path.join(CACHE_DIR, "img")):
        for name in files:
            p = os.path.join(root, name)
            try:
                st = os.stat(p)
                if everything or st.st_mtime < limit:
                    os.remove(p)
                    removed += 1
                else:
                    kept.append((st.st_mtime, st.st_size, p))
            except OSError:
                pass
    over = sum(x[1] for x in kept) - MAX_CACHE
    for _at, size, p in sorted(kept) if over > 0 else ():
        if over <= 0:
            break
        try:
            os.remove(p)
            over, removed = over - size, removed + 1
        except OSError:
            pass
    _missing.clear()
    _stats["v"] = None   # counted again at the next visit
    return removed
