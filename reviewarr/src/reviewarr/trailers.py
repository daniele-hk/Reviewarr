"""Trailers for the calendar (0.6.7), so every release has one:
- movies: Radarr's trailer, else TMDB's;
- shows: the trailer of the season the episode belongs to, else the show's (TMDB);
- anime: the trailer of the AniList entry of that season first (AniList entries are usually one per season), then TMDB.

Never looked up inside a request: calendar_events() only reads the cache and queues what is missing; one background
thread asks TMDB and AniList (public services, through util.urlopen / netguard) and keeps the answer in the TMDB meta
cache: found for 14 days, not found for 3 days. Only 11 character YouTube ids are ever kept."""
import json
import queue
import re
import threading
import urllib.error
import urllib.request

from . import netguard, tmdb
from .logs import log
from .util import describe, urlopen

FOUND_TTL, MISSING_TTL = 14 * 86400, 3 * 86400
YT = re.compile(r"[A-Za-z0-9_-]{11}")
_q = queue.Queue(maxsize=400)
_busy = set()
_lock = threading.Lock()
_thread = {"t": None}
_names = {}             # queued key -> title, for Background activity
_cur = {"label": ""}    # the title being looked up now


def _yt(v):
    v = str(v or "").strip()
    return v if YT.fullmatch(v) else ""


def _cached(k):
    hit = tmdb._meta_get(k, FOUND_TTL)
    if hit is None:
        return None
    if not hit.get("y") and tmdb._meta_get(k, MISSING_TTL) is None:
        return None   # "not found" is asked again sooner than "found"
    return hit


# --------------------------------------------------------------------------
# lookups (background thread only)
# --------------------------------------------------------------------------
def _cands(videos, lang):
    """Up to 5 YouTube trailers (then teasers) of a title, best first: original language, official, English. Each with the
    country TMDB gives for it, so the viewer's country can come first (some uploaders block other countries)."""
    vids = [v for v in videos if v.get("site") == "YouTube" and v.get("type") in ("Trailer", "Teaser") and _yt(v.get("key"))]

    def score(v):
        return (v.get("type") == "Trailer", (v.get("iso_639_1") == lang) * 4 + bool(v.get("official")) * 2 + (v.get("iso_639_1") == "en"),
                v.get("published_at") or "")
    out = []
    for v in sorted(vids, key=score, reverse=True):
        if v["key"] not in [x[0] for x in out]:
            out.append([v["key"], str(v.get("iso_3166_1") or "")[:2].upper()])
    return out[:5]


def _movie(tmdb_id):
    lang = (tmdb.movie_info(tmdb_id) or {}).get("lang") or ""
    v = _cands(_videos("/movie/%d/videos" % int(tmdb_id), lang), lang)
    if not v:
        t = (tmdb.movie_info(tmdb_id) or {}).get("trailer") or {}
        v = [[_yt(t.get("key")), ""]] if _yt(t.get("key")) else []
    return {"v": v, "src": "movie"}


def _tv_id(tmdb_tv, imdb, tvdb):
    if str(tmdb_tv or "").isdigit() and int(tmdb_tv):
        return str(int(tmdb_tv))
    if imdb:
        tid = tmdb._resolve("tv", "", imdb)
        if tid:
            return tid
    return tmdb.tv_from_tvdb(tvdb)


def _videos(path, lang):
    langs = ",".join(dict.fromkeys(x for x in ("en", lang, "null") if x))
    try:
        return tmdb.tmdb_get(path, include_video_language=langs).get("results") or []
    except urllib.error.HTTPError as e:
        if e.code == 404:   # a season TMDB does not have (anime seasons are often numbered differently than on TVDB)
            return []
        raise


def _tv(tmdb_tv, imdb, tvdb, season):
    """The season's trailers first, then the show's (the others stay as alternatives)."""
    if not tmdb.key():
        return {"v": []}
    tid = _tv_id(tmdb_tv, imdb, tvdb)
    if not tid:
        return {"v": []}
    lang = (tmdb.tv_info(tid) or {}).get("lang") or ""
    v = _cands(_videos("/tv/%d/season/%d/videos" % (int(tid), int(season)), lang), lang) if int(season or 0) > 0 else []
    src = "season" if v else "show"
    for x in _cands(_videos("/tv/%d/videos" % int(tid), lang), lang):
        if x[0] not in [y[0] for y in v]:
            v.append(x)
    return {"v": v[:5], "src": src}


def _anilist(mal_id):
    """The trailer of an AniList entry, by its MAL id. AniList asks for one request every two seconds: mal.py's pace is shared."""
    from .mal import _al
    import time
    gql = "query ($m: Int) { Media(idMal: $m, type: ANIME) { trailer { id site } } }"
    body = json.dumps({"query": gql, "variables": {"m": int(mal_id)}}).encode()
    netguard.waits()
    with _al["lock"]:
        wait = 2 - (time.time() - _al["last"])
        if wait > 0:
            time.sleep(wait)
        try:
            req = urllib.request.Request("https://graphql.anilist.co", data=body, method="POST",
                                         headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "Reviewarr"})
            with urlopen(req, timeout=20) as r:
                media = (json.loads(r.read(256 * 1024)).get("data") or {}).get("Media") or {}
        except urllib.error.HTTPError as e:
            if e.code == 404:   # AniList answers 404 for an id it does not know
                media = {}
            else:
                raise
        finally:
            _al["last"] = time.time()
    t = media.get("trailer") or {}
    y = _yt(t.get("id")) if (t.get("site") or "").lower() == "youtube" else ""
    return {"v": [[y, ""]] if y else [], "src": "anilist"}


def _anime(mal_id, tmdb_tv, imdb, tvdb, season):
    """AniList's trailer of that season first; TMDB's as alternatives (or instead, when AniList has none)."""
    r = _anilist(mal_id) if mal_id else {"v": []}
    if not r["v"]:
        return _tv(tmdb_tv, imdb, tvdb, season)
    try:   # only extras: whatever goes wrong with TMDB, AniList's trailer stays
        t = _tv(tmdb_tv, imdb, tvdb, season)
    except Exception as e:  # noqa: BLE001
        log("system", "Trailer alternatives not found: " + describe(e), "info")
        t = {"v": []}
    return {"v": (r["v"] + [x for x in t.get("v", []) if x[0] != r["v"][0][0]])[:5], "src": "anilist"}


def _work():
    while True:
        k, fn, args = _q.get()
        with _lock:
            _cur["label"] = _names.pop(k, "")
        try:
            res = fn(*args)
            v = [[_yt(x[0]), str(x[1] or "")[:2]] for x in res.get("v") or [] if _yt(x[0])][:5]
            tmdb._meta_put(k, {"y": v[0][0] if v else "", "v": v, "src": res.get("src", "") if v else ""})
        except Exception as e:  # noqa: BLE001 - one bad title never stops the others; it is asked again on a later visit
            log("system", "Trailer lookup failed: " + describe(e), "warning")
        finally:
            with _lock:
                _busy.discard(k)
                _cur["label"] = ""
            _q.task_done()


def _name(k, label):
    """The title of a queued lookup, shown in Background activity while it is looked up."""
    with _lock:
        if label and k in _busy and len(_names) < 500:
            _names[k] = str(label)[:120]


def _queue(k, fn, *args):
    with _lock:
        if k in _busy:
            return
        try:
            _q.put_nowait((k, fn, args))
        except queue.Full:
            return
        _busy.add(k)
        if not _thread["t"] or not _thread["t"].is_alive():
            _thread["t"] = threading.Thread(target=_work, name="trailers", daemon=True)
            _thread["t"].start()


# --------------------------------------------------------------------------
# what calendar_events() calls
# --------------------------------------------------------------------------
_table = {"asked": 0.0}


def _ids_table(fetch=True):
    """The anime ID table (MAL <-> TVDB seasons) shared with the MAL integration. Read from memory or disk only; when it is
    missing it is downloaded once in the background (at most every 30 minutes), never inside a request."""
    import time
    from .mal import load_ids
    t = load_ids(download=False).get("tvdb") or {}
    if not t and fetch and time.time() - _table["asked"] > 1800:
        _table["asked"] = time.time()
        threading.Thread(target=lambda: load_ids(download=True), name="anime-ids", daemon=True).start()
    return t


def _anime_mal(table, tvdb, season, episode):
    """The MAL entry of this season and episode (an anime season can be split in several MAL entries)."""
    try:
        rows = table.get((str(int(tvdb)), int(season)))
    except (TypeError, ValueError):
        return 0
    best = 0
    for off, mid in rows or []:   # sorted by offset: the last entry that starts before this episode
        if off < int(episode or 1):
            best = mid
    return best or (rows[0][1] if rows else 0)


def attach(events, day="", region=""):
    """Fills e["trailer"] (and e["trailer_alt"], tried when YouTube refuses one) from the cache, the viewer's country first;
    queues the lookups still missing, only for the releases of `day` (the one on screen: a whole month at once would keep
    it waiting behind the others). Returns how many of them are still looked up."""
    region = str(region or "").upper()[:2]
    pending = 0
    table = None
    any_anime = any(e.get("anime") for e in events)   # the table is downloaded only for someone who has anime coming
    for e in events:
        own = _yt(e.get("trailer"))   # Radarr's own trailer stays first; TMDB's are its alternatives
        e["trailer"], e["trailer_alt"] = own, []
        if e.get("kind") == "movie":
            if not str(e.get("tmdb") or "").isdigit() or not tmdb.key():
                continue
            k, fn, args = "trl2:m:%s" % int(e["tmdb"]), _movie, (int(e["tmdb"]),)
        else:
            tvdb, imdb, season = e.get("tvdb") or "", e.get("imdb") or "", int(e.get("season") or 0)
            ident = ("tvdb%s" % tvdb) if str(tvdb).isdigit() else imdb
            if not ident:
                continue
            mal_id = 0
            if str(tvdb).isdigit():
                table = _ids_table(any_anime) if table is None else table
                mal_id = _anime_mal(table, tvdb, season, e.get("episode"))
            if e.get("anime") and str(tvdb).isdigit() and not table:
                if e.get("date") == day:
                    pending += 1   # the ID table is on its way: asked again in a moment, nothing remembered as "not found"
                continue
            if mal_id:   # the ID table knows this season: an anime, whatever its type in Sonarr
                k, fn, args = "trl2:a:%s:%d:%d" % (ident, mal_id, season), _anime, (mal_id, e.get("tmdb_tv"), imdb, tvdb, season)
            else:
                if not tmdb.key():
                    continue
                k, fn, args = "trl2:t:%s:%d" % (ident, season), _tv, (e.get("tmdb_tv"), imdb, tvdb, season)
        hit = _cached(k)
        if hit is not None:
            v = hit.get("v") or ([[hit["y"], ""]] if _yt(hit.get("y")) else [])
            head = v[:1] if hit.get("src") == "anilist" else []   # AniList's trailer is the one of that very season: it stays first
            ids = [x[0] for x in head + sorted(v[len(head):], key=lambda x: region and x[1] != region) if _yt(x[0])]   # stable: the viewer's country first
            ids = ([own] if own else []) + [i for i in ids if i != own]
            if ids:
                e["trailer"], e["trailer_alt"] = ids[0], ids[1:4]
                if not own and e.get("kind") != "movie":
                    e["trailer_of"] = hit.get("src", "")
            continue
        if day and e.get("date") != day:
            continue
        _queue(k, fn, *args)
        _name(k, e.get("label") or e.get("title"))
        if not own:
            pending += 1
    return pending


# --------------------------------------------------------------------------
# 0.6.8: title pages. The Trailer button is shown with the others as soon as the page opens, so the trailers of the
# whole library are looked up ahead, a few at a time, while the queue is idle (the calendar's lookups go first).
# --------------------------------------------------------------------------
def event_for(item, show=None):
    """The lookup of a library item, in the calendar's shape: a movie by its TMDB id; a show, season or episode by the
    show's ids and the season (an episode shares its season's trailer); anime through the AniList table."""
    if not item or (item.get("external") and item.get("level") == "movie"):   # those carry their own (TMDB)
        return None
    if item.get("level") == "movie":
        return {"kind": "movie", "tmdb": item.get("tmdb") or "", "date": "title", "label": item.get("label") or ""} if str(item.get("tmdb") or "").isdigit() else None
    top = item if item.get("level") == "show" else show
    if not top:
        return None
    return {"kind": "episode", "tvdb": top.get("tvdb") or "", "imdb": top.get("imdb") or "", "tmdb_tv": top.get("tmdb") or "",
            "season": item.get("season") or 0, "episode": item.get("episode") or 1, "anime": bool(top.get("anime")), "date": "title",
            "label": item.get("label") or ""}


def for_title(item, show=None, region=""):
    """(id, alternatives) from the cache only; a title not looked up yet is queued and has no button this time."""
    e = event_for(item, show)
    if not e:
        return "", []
    attach([e], "title", region)
    return e.get("trailer") or "", e.get("trailer_alt") or []


WARM_BATCH, WARM_EVERY, WARM_REST = 12, 20, 6 * 3600   # 0.8.13: a big library in hours, not a day (only while the queue is idle)
_warm = {"at": 0.0, "pos": 0, "done_at": 0.0}


def warm_tick(now=None):
    """Called by the scheduler: while nothing else waits, queues the next few library titles whose trailer is not in
    the cache. One full round of the library, then a rest of six hours (found trailers are kept 14 days)."""
    import time
    from .library import lib
    now = now or time.time()
    if not tmdb.key() or now - _warm["at"] < WARM_EVERY or not _q.empty():
        return 0
    from .activity import paused
    if paused("trailers"):   # 0.6.9: paused by an admin (kept after restarts); title pages still ask for their own
        return 0
    if _warm["done_at"] and now - _warm["done_at"] < WARM_REST:
        return 0
    _warm["at"] = now
    items = lib.get("items") or {}
    keys = sorted(k for k, i in items.items() if i.get("level") in ("movie", "show", "season"))
    if _warm["pos"] >= len(keys):
        _warm["pos"], _warm["done_at"] = 0, now
        return 0
    queued = 0
    while _warm["pos"] < len(keys) and queued < WARM_BATCH:
        i = items.get(keys[_warm["pos"]]) or {}
        _warm["pos"] += 1
        e = event_for(i, items.get(i.get("show_key") or ""))
        if e:
            before = _q.qsize()
            attach([e], "title")
            queued += _q.qsize() > before
    return queued
