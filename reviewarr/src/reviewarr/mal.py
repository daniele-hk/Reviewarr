"""MyAnimeList: scores, entries and relations of anime, matched to the library.

Data comes from the official MAL API when a Client ID is set (Settings › Integrations), otherwise from Jikan
(a public read-only service: no setup, slower, less reliable). Anime are matched to MAL entries season by season
with the public ID table used by Kometa (TVDB show + season → MAL), then by title and year; a match can be changed
by hand. Episodes are never matched (MAL episode pages are empty)."""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

from . import netguard
from .db import db
from .secretbox import get_secret
from .util import CACHE_DIR, now, read_json, safe_error, urlopen, write_json

API = "https://api.myanimelist.net/v2"
JIKAN = "https://api.jikan.moe/v4"
IDS_URL = "https://raw.githubusercontent.com/Kometa-Team/Anime-IDs/master/anime_ids.json"
IDS_PATH = os.path.join(CACHE_DIR, "anime_ids.json")
CACHE_PATH = os.path.join(CACHE_DIR, "mal.json")
FIELDS = ("id,title,alternative_titles,start_date,mean,num_scoring_users,rank,media_type,status,num_episodes,"
          "average_episode_duration,main_picture,related_anime,synopsis,genres,studios,end_date,source,start_season,num_list_users,popularity,rating")
FRANCHISE_RELATIONS = {"sequel", "prequel", "side_story", "parent_story", "full_story"}
TYPES = {"tv": "TV", "movie": "Movie", "ova": "OVA", "ona": "ONA", "special": "Special", "music": "Music", "tv_special": "Special"}

state = {"running": False, "last": 0.0, "error": "", "done": 0, "phase": "", "total": 0}
_net = threading.Lock()
_pace = {"at": 0.0}
_cache = {"data": None, "dirty": 0.0}
_cache_lock = threading.Lock()
_ids = {"tvdb": {}, "imdb": {}, "mal2al": {}, "mal2tvdb": {}, "mal2season": {}, "at": 0.0}


def client_id():
    return get_secret("mal_client_id")


def source():
    return "api" if client_id() else "jikan"


def enabled():
    from .settings import load_settings
    return bool(load_settings()["integrations"].get("mal_enabled", True))


# --------------------------------------------------------------------------
# Network
# --------------------------------------------------------------------------
def _get(url, headers=None):
    """One request at a time; Jikan allows about 3 a second and 60 a minute."""
    netguard.waits()   # before the line, not at its end: standing in it holds a thread too
    with _net:
        wait = (0.35 if source() == "api" else 1.1) - (time.time() - _pace["at"])
        if wait > 0:
            time.sleep(wait)
        _pace["at"] = time.time()
        req = urllib.request.Request(url, headers=dict({"Accept": "application/json", "User-Agent": "Reviewarr"}, **(headers or {})))
        try:
            with urlopen(req, timeout=20) as r:
                return json.loads(r.read(4 * 1024 * 1024))
        except urllib.error.HTTPError as e:
            if e.code == 429:   # rate limited: wait and try once more
                time.sleep(3)
                _pace["at"] = time.time()
                with urlopen(req, timeout=20) as r:
                    return json.loads(r.read(4 * 1024 * 1024))
            try:   # MAL explains the problem in the body ({"error": "...", "message": "..."})
                info = json.loads(e.read(2000) or b"{}")
                e.msg = "%s (%s)" % (e.msg, info.get("message") or info.get("error") or "")
            except Exception:  # noqa: BLE001
                pass
            raise


def _api(path, **params):
    return _get("%s%s?%s" % (API, path, urllib.parse.urlencode(params)), {"X-MAL-CLIENT-ID": client_id()})


def _jikan(path, **params):
    return _get("%s%s%s" % (JIKAN, path, ("?" + urllib.parse.urlencode(params)) if params else ""))


def _norm_api(d):
    pic = d.get("main_picture") or {}
    start = d.get("start_date") or ""
    return {"id": d["id"], "title": d.get("title") or "", "title_en": ((d.get("alternative_titles") or {}).get("en") or ""),
            "type": TYPES.get(d.get("media_type") or "", (d.get("media_type") or "").upper()), "start": start,
            "year": int(start[:4]) if start[:4].isdigit() else None, "episodes": d.get("num_episodes") or None,
            "minutes": round((d.get("average_episode_duration") or 0) / 60) or None, "score": d.get("mean"),
            "votes": d.get("num_scoring_users"), "rank": d.get("rank"), "status": d.get("status") or "",
            "picture": pic.get("large") or pic.get("medium") or "",
            "synopsis": (d.get("synopsis") or "")[:1500], "genres": [g.get("name") for g in d.get("genres") or [] if g.get("name")][:6],
            "studios": [s.get("name") for s in d.get("studios") or [] if s.get("name")][:3],
            "end": d.get("end_date") or "", "source": (d.get("source") or "").replace("_", " "), "members": d.get("num_list_users"),
            "popularity": d.get("popularity"), "age": (d.get("rating") or "").replace("_", " ").upper(),
            "season": ("%s %s" % ((d.get("start_season") or {}).get("season", ""), (d.get("start_season") or {}).get("year", ""))).strip().title(),
            "related": [{"id": r["node"]["id"], "rel": r.get("relation_type") or ""} for r in d.get("related_anime") or [] if r.get("node")]}


def _norm_jikan(d):
    start = ((d.get("aired") or {}).get("from") or "")[:10]
    rel = []
    for r in d.get("relations") or []:
        kind = (r.get("relation") or "").lower().replace(" ", "_")
        rel += [{"id": e["mal_id"], "rel": kind} for e in r.get("entry") or [] if e.get("type") == "anime"]
    m = re.match(r"(\d+) min", d.get("duration") or "")
    hr = re.match(r"(\d+) hr(?: (\d+) min)?", d.get("duration") or "")
    minutes = int(hr.group(1)) * 60 + int(hr.group(2) or 0) if hr else int(m.group(1)) if m else None
    status = {"Currently Airing": "currently_airing", "Finished Airing": "finished_airing", "Not yet aired": "not_yet_aired"}.get(d.get("status"), "")
    return {"id": d["mal_id"], "title": d.get("title") or "", "title_en": d.get("title_english") or "",
            "type": {"TV Special": "Special"}.get(d.get("type") or "", d.get("type") or ""), "start": start,
            "year": int(start[:4]) if start[:4].isdigit() else None, "episodes": d.get("episodes"), "minutes": minutes,
            "score": d.get("score"), "votes": d.get("scored_by"), "rank": d.get("rank"), "status": status,
            "picture": ((d.get("images") or {}).get("jpg") or {}).get("large_image_url") or "", "related": rel,
            "synopsis": (d.get("synopsis") or "")[:1500], "genres": [g.get("name") for g in d.get("genres") or [] if g.get("name")][:6],
            "studios": [s.get("name") for s in d.get("studios") or [] if s.get("name")][:3],
            "end": ((d.get("aired") or {}).get("to") or "")[:10], "source": (d.get("source") or "").lower(), "members": d.get("members"),
            "popularity": d.get("popularity"), "age": (d.get("rating") or "").split(" - ")[0],
            "season": ("%s %s" % (d.get("season") or "", d.get("year") or "")).strip().title()}


def fetch(mal_id):
    mal_id = int(mal_id)
    if source() == "api":
        return _norm_api(_api("/anime/%d" % mal_id, fields=FIELDS))
    return _norm_jikan((_jikan("/anime/%d/full" % mal_id) or {}).get("data") or {"mal_id": mal_id})


def search_query(q):
    """MAL rejects long queries ("Bad Request"): keep at most 60 characters, cut at a word, without punctuation that is not needed."""
    q = re.sub(r"\s+", " ", re.sub(r"[^\w\s'!?.-]", " ", q or "")).strip()
    if len(q) > 60:
        q = q[:60].rsplit(" ", 1)[0]
    return q


def search(q, limit=8):
    q = search_query(q)
    if len(q) < 3:
        return []
    if source() == "api":
        rows = _api("/anime", q=q, limit=limit, fields="id,title,alternative_titles,start_date,media_type,mean,main_picture").get("data") or []
        return [_norm_api(dict(r["node"], related_anime=[])) for r in rows]
    rows = _jikan("/anime", q=q, limit=limit).get("data") or []
    return [_norm_jikan(dict(r, relations=[])) for r in rows]


def test(cid=None):
    """Tries the official API with a Client ID (the one typed, or the stored one) on a well known entry."""
    cid = (cid or client_id() or "").strip()
    try:
        if cid:
            d = _get("%s/anime/52991?fields=title,mean" % API, {"X-MAL-CLIENT-ID": cid})
            return {"ok": True, "msg": "MyAnimeList answered (%s, %s)" % (d.get("title"), d.get("mean")), "source": "api"}
        d = (_jikan("/anime/52991") or {}).get("data") or {}
        return {"ok": True, "msg": "Jikan answered (%s, %s)" % (d.get("title"), d.get("score")), "source": "jikan"}
    except urllib.error.HTTPError as e:
        return {"ok": False, "msg": "MyAnimeList refused the Client ID (HTTP %s)" % e.code if e.code in (400, 401, 403) else "HTTP %s" % e.code}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "msg": safe_error(e)}


# --------------------------------------------------------------------------
# Cache of entries (scores refreshed daily while airing or new, monthly otherwise)
# --------------------------------------------------------------------------
def _load():
    with _cache_lock:
        if _cache["data"] is None:
            _cache["data"] = read_json(CACHE_PATH, {})
        return _cache["data"]


def flush(force=False):
    with _cache_lock:
        if not _cache["dirty"] or (not force and time.time() - _cache["dirty"] < 30):
            return
        _cache["dirty"] = 0.0
        snap = dict(_cache["data"] or {})
    write_json(CACHE_PATH, snap)


def _fresh(entry):
    d = entry.get("d") or {}
    age = time.time() - entry.get("at", 0)
    recent = d.get("status") in ("currently_airing", "not_yet_aired") or (d.get("start") or "") >= (date.today() - timedelta(days=90)).isoformat()
    return age < (86400 if recent else 30 * 86400)


def cached(mal_id):
    e = _load().get(str(mal_id))
    return (e or {}).get("d")


MAX_OUTSIDE = 3000   # entries kept that are neither of the library nor of its franchises (pages opened from Discover)


def _trim(data):
    """The oldest entries of outside go, a third at a time, once there are too many."""
    if len(data) <= MAX_OUTSIDE:
        return
    ours = {str(m["mal"]) for m in matches().values() if m.get("mal")} | set(franchises().get("by_id") or {})
    out = sorted((k for k in data if k not in ours), key=lambda k: data[k].get("at", 0))
    if len(out) > MAX_OUTSIDE:
        for k in out[:len(out) - MAX_OUTSIDE * 2 // 3]:
            del data[k]


def get(mal_id, refresh=False):
    """The entry (from cache when fresh enough); None when MAL cannot be reached and nothing is cached."""
    key = str(int(mal_id))
    e = _load().get(key)
    only = netguard.kept()
    if e and not refresh and (only or _fresh(e)):
        if only and not _fresh(e):
            only.stale = True
        return e["d"]
    try:
        d = fetch(mal_id)
    except urllib.error.HTTPError as ex:
        if ex.code != 404:
            state["error"] = safe_error(ex, "MyAnimeList: ")
            return e["d"] if e else None
        # an entry MAL removed: remember it as empty so it is not asked again and again
        d = {"id": int(mal_id), "title": "", "title_en": "", "type": "", "start": "", "year": None, "episodes": None, "minutes": None,
             "score": None, "votes": None, "rank": None, "status": "", "picture": "", "related": []}
    except Exception as ex:  # noqa: BLE001
        state["error"] = safe_error(ex, "MyAnimeList: ")
        return e["d"] if e else None
    state["error"] = ""
    with _cache_lock:
        _cache["data"][key] = {"at": time.time(), "d": d}
        _trim(_cache["data"])
        if not _cache["dirty"]:
            _cache["dirty"] = time.time()
    return d


def renew(item):
    """0.9.7 Refresh on a title page: the anime's entry read now. True = read, False = no answer, None = nothing to ask."""
    mid = mal_of(item) if enabled() and item.get("level") != "episode" else None
    if not mid:
        return None
    t = time.time()
    get(mid, refresh=True)
    return ((_load().get(str(int(mid))) or {}).get("at") or 0) >= t


# --------------------------------------------------------------------------
# The public ID table (refreshed weekly)
# --------------------------------------------------------------------------
def load_ids(download=True):
    if _ids["at"] and time.time() - _ids["at"] < 7 * 86400:
        return _ids
    data = None
    if os.path.exists(IDS_PATH) and time.time() - os.path.getmtime(IDS_PATH) < 7 * 86400:
        data = read_json(IDS_PATH, None)
    if data is None and download:
        try:
            # the ID table is big (about 30 MB): its own size limit and more time than an ordinary answer
            with urlopen(urllib.request.Request(IDS_URL, headers={"User-Agent": "Reviewarr"}), timeout=60,
                         max_bytes=40 * 1024 * 1024, total=900) as r:
                raw = r.read(40 * 1024 * 1024)
            data = json.loads(raw)
            if not isinstance(data, dict) or not _read_ids(data)["tvdb"]:   # the last good one stays
                raise ValueError("unexpected ID table")
            os.makedirs(CACHE_DIR, exist_ok=True)
            write_json(IDS_PATH, data)
        except Exception as e:  # noqa: BLE001
            state["error"] = safe_error(e, "ID table: ")
            data = read_json(IDS_PATH, {})
    _ids.update(_read_ids(data or {}), at=time.time() if data else 0.0)
    return _ids


def _whole(v):
    """A number of the table, None when it is not one (a list of ids, a word): that row does without."""
    try:
        return int(v)
    except (TypeError, ValueError, OverflowError):
        return None


def _read_ids(data):
    tvdb, imdb, mal2al, mal2tvdb, mal2season = {}, {}, {}, {}, {}
    for v in data.values() if isinstance(data, dict) else ():
        if not isinstance(v, dict) or not isinstance(v.get("mal_id"), int):
            continue
        v = dict(v, tvdb_id=_whole(v.get("tvdb_id")), tvdb_season=_whole(v.get("tvdb_season")), tvdb_epoffset=_whole(v.get("tvdb_epoffset")))
        if isinstance(v.get("anilist_id"), int):
            mal2al[v["mal_id"]] = v["anilist_id"]
        if v.get("tvdb_id"):
            mal2tvdb.setdefault(v["mal_id"], int(v["tvdb_id"]))
            if v.get("tvdb_season") is not None:
                mal2season.setdefault(v["mal_id"], (str(v["tvdb_id"]), int(v["tvdb_season"])))
        if v.get("tvdb_id") and v.get("tvdb_season") is not None:
            tvdb.setdefault((str(v["tvdb_id"]), int(v["tvdb_season"])), []).append((int(v.get("tvdb_epoffset") or 0), v["mal_id"]))
        for i in str(v.get("imdb_id") or "").split(","):
            if re.fullmatch(r"tt\d{5,12}", i.strip()):
                imdb.setdefault(i.strip(), v["mal_id"])
    for k in tvdb:
        tvdb[k].sort()
    return {"tvdb": tvdb, "imdb": imdb, "mal2al": mal2al, "mal2tvdb": mal2tvdb, "mal2season": mal2season}


# --------------------------------------------------------------------------
# Matching library items (shows, seasons, movies) to MAL entries
# --------------------------------------------------------------------------
_mm = {"map": None, "at": 0.0}   # 0.8.15: the whole table in memory (read for every anime title: 390 reads per minute)
_broken = set()   # library keys whose matching failed for a reason of Reviewarr's own
MATCH_TTL = 30   # every write here forgets it at once; the time only covers writes from elsewhere (keys.move_db)


def matches():
    """{library key: {"mal": id, "source": how}}. Shared and read-only: callers never change it."""
    m = _mm["map"]
    if m is not None and time.time() - _mm["at"] < MATCH_TTL:
        return m
    with db() as c:
        m = {k: {"mal": mid, "source": s} for k, mid, s in c.execute("SELECT item_key, mal_id, source FROM mal_match")}
    _mm.update(map=m, at=time.time())
    return m


def forget_matches():
    _mm["map"] = None


def set_match(key, mal_id, src):
    with db() as c:
        c.execute("INSERT INTO mal_match (item_key, mal_id, source, at) VALUES (?,?,?,?) ON CONFLICT(item_key) DO UPDATE SET "
                  "mal_id = excluded.mal_id, source = excluded.source, at = excluded.at", (key, int(mal_id or 0), src, now()))
        c.commit()
        forget_matches()


def anime_items():
    """Anime shows, their seasons (not specials) and anime movies."""
    from .library import lib
    items = lib["items"]
    out = []
    for i in items.values():
        if i["level"] in ("movie", "show") and i.get("anime"):
            out.append(i)
        elif i["level"] == "season" and (items.get(i.get("show_key") or "") or {}).get("anime") and (i.get("season") or 0) > 0:
            out.append(i)
    return out


def _clean(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


# words that say nothing about which entry it is ("the Garden of sinners Chapter 1: Overlooking View" = "The Garden of Sinners: Overlooking View")
_FILLER = {"the", "a", "an", "of", "and", "no", "movie", "film", "the movie", "chapter", "part", "gekijouban", "gekijoban"}


def _words(s):
    return [w for w in _clean(s).split() if w not in _FILLER and not w.isdigit()]


def _similar(t, names):
    """3: the same title; 2: one title is most of the other (not a short word inside a long title), or every meaningful
    word of one is in the other (at least three words, so "Pluto" never lands on "Pluto Nash"); 1: otherwise."""
    t = _clean(t)
    best = 1
    tw = set(_words(t))
    for n in names:
        n = _clean(n)
        if not t or not n:
            continue
        if t == n:
            return 3
        short, long_ = sorted((t, n), key=len)
        if short in long_ and len(short) >= 0.6 * len(long_):
            best = 2
        nw = set(_words(n))
        few, many = sorted((tw, nw), key=len)
        if len(few) >= 3 and few <= many and len(few) >= 0.6 * len(many):
            best = 2
    return best


# a library "movie" can be a TV special or an OVA on MAL (One Piece: Episode of Skypiea), a "show" an OVA or ONA
_KINDS = {"Movie": {"Movie": 0, "Special": 1, "OVA": 1, "ONA": 1}, "TV": {"TV": 0, "ONA": 0, "OVA": 1, "Special": 1}}


def _plausible(r, year, kind):
    """A kind that fits (TV / Movie) and, when both years are known, within one year."""
    if r.get("type") not in _KINDS.get(kind, {r.get("type"): 0}):
        return False
    return not (year and r.get("year") and abs(int(r["year"]) - int(year)) > 1)


def _strict(r, year, kind):
    """An entry of the 'other' kinds (a special for a movie) only counts with the same year."""
    return _KINDS.get(kind, {}).get(r.get("type"), 0) == 1 and not (year and r.get("year") and int(r["year"]) == int(year))


def _by_search(title, year, kind):
    """Best search result: same kind, the year within one, a title that really is the same.
    Without a year only an identical title is accepted (a short title like "Pluto" must not land on an older series
    that merely has the word in its name)."""
    best, score = None, 0
    for r in search(title):
        if not _plausible(r, year, kind) or _strict(r, year, kind):
            continue
        s = _similar(title, (r["title"], r["title_en"]))
        s += 1 if year and r["year"] and int(r["year"]) == int(year) else 0
        s += 0.5 if _KINDS.get(kind, {}).get(r["type"]) == 0 else 0   # the very same kind wins a tie
        if s > score:
            best, score = r, s
    if not best:
        return 0
    if not year:
        return best["id"] if _similar(title, (best["title"], best["title_en"])) == 3 else 0
    return best["id"] if score >= 3 else 0


_al = {"last": 0.0, "lock": threading.Lock()}


def anilist(gql, variables=None, max_bytes=2 * 1024 * 1024):
    """0.8.6: one AniList GraphQL query (public API, no key), paced with the other AniList lookups of this module
    (one every two seconds). Returns its "data"; raises when AniList does not answer or reports errors."""
    body = json.dumps({"query": gql, "variables": variables or {}}).encode()
    netguard.waits()
    with _al["lock"]:
        wait = 2 - (time.time() - _al["last"])
        if wait > 0:
            time.sleep(wait)
        try:
            req = urllib.request.Request("https://graphql.anilist.co", data=body, method="POST",
                                         headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "Reviewarr"})
            with urlopen(req, timeout=20, max_bytes=max_bytes) as r:
                d = json.loads(r.read(max_bytes))
        finally:
            _al["last"] = time.time()
    if not isinstance(d, dict) or d.get("errors") or not isinstance(d.get("data"), dict):
        raise ValueError("AniList did not answer")
    return d["data"]


def _by_anilist(title, year, kind, query=None):
    """AniList's search knows romaji, English, native titles and synonyms much better than MAL's: its entries carry the MAL id.
    The same checks apply (kind, year within one, same title). Public API, no key; one request every two seconds."""
    q = search_query(query or title)
    if len(q) < 2:
        return 0
    gql = ("query ($s: String) { Page(perPage: 8) { media(search: $s, type: ANIME) { idMal format episodes "
           "startDate { year } title { romaji english native } synonyms } } }")
    body = json.dumps({"query": gql, "variables": {"s": q}}).encode()
    netguard.waits()
    with _al["lock"]:
        wait = 2 - (time.time() - _al["last"])
        if wait > 0:
            time.sleep(wait)
        try:
            req = urllib.request.Request("https://graphql.anilist.co", data=body, method="POST",
                                         headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "Reviewarr"})
            with urlopen(req, timeout=20) as r:
                rows = ((json.loads(r.read(2 * 1024 * 1024)).get("data") or {}).get("Page") or {}).get("media") or []
        finally:
            _al["last"] = time.time()
    fmt = {"TV": "TV", "TV_SHORT": "TV", "ONA": "ONA", "MOVIE": "Movie", "OVA": "OVA", "SPECIAL": "Special", "MUSIC": "Music"}
    best, score = None, 0
    for m in rows:
        if not m.get("idMal"):
            continue
        r = {"type": fmt.get(m.get("format") or "", ""), "year": (m.get("startDate") or {}).get("year")}
        if not _plausible(r, year, kind) or _strict(r, year, kind):
            continue
        t = m.get("title") or {}
        s = _similar(title, [t.get("romaji"), t.get("english"), t.get("native")] + list(m.get("synonyms") or []))
        s += 1 if year and r["year"] and int(r["year"]) == int(year) else 0
        s += 0.5 if _KINDS.get(kind, {}).get(r["type"]) == 0 else 0   # the very same kind wins a tie
        if s > score:
            best, score = m, s
    if not best:
        return 0
    if not year:
        t = best.get("title") or {}
        return best["idMal"] if _similar(title, [t.get("romaji"), t.get("english"), t.get("native")] + list(best.get("synonyms") or [])) == 3 else 0
    return best["idMal"] if score >= 3 else 0


class Later(Exception):
    """A service is busy (too many requests, a server error): the title is tried in a later round, not marked as not found."""


def _busy(e):
    return isinstance(e, urllib.error.HTTPError) and (e.code == 429 or e.code >= 500)


def aired(mal_id):
    """Episodes out so far of a series still on air (MyAnimeList does not know the total yet): AniList's next airing
    episode minus one. Cached 12 hours; 0 when unknown."""
    from .tmdb import _meta_get, _meta_put
    ck = "al-aired:%s" % int(mal_id)
    hit = _meta_get(ck, 12 * 3600)
    if hit is not None:
        return hit.get("n") or 0
    gql = "query ($id: Int) { Media(idMal: $id, type: ANIME) { episodes nextAiringEpisode { episode } } }"
    n = 0
    netguard.waits()
    try:
        with _al["lock"]:
            wait = 2 - (time.time() - _al["last"])
            if wait > 0:
                time.sleep(wait)
            try:
                req = urllib.request.Request("https://graphql.anilist.co", data=json.dumps({"query": gql, "variables": {"id": int(mal_id)}}).encode(),
                                             method="POST", headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "Reviewarr"})
                with urlopen(req, timeout=15) as r:
                    m = (json.loads(r.read(256 * 1024)).get("data") or {}).get("Media") or {}
            finally:
                _al["last"] = time.time()
        nxt = (m.get("nextAiringEpisode") or {}).get("episode")
        n = (nxt - 1) if nxt else (m.get("episodes") or 0)
    except Exception:  # noqa: BLE001
        return 0   # not cached: try again next time
    _meta_put(ck, {"n": n})
    return n


def _by_anilist_q(query, title, year, kind):
    return _by_anilist(title, year, kind, query=query)


def _variants(title):
    """Other ways to search a long title: without "the Movie", the part after the colon or dash, without trailing numbers
    ("Fate/Grand Order the Movie: Divine Realm of the Round Table: Camelot 1 Wandering; Agateram")."""
    out = []
    t = re.sub(r"(?i)\b(the movie|movie|gekijouban)\b", " ", title)
    t = re.sub(r"\s+", " ", t).strip(" :-")
    for v in (t, re.split(r"\s[-–:]\s|:\s", title)[-1], re.sub(r"\s\d+\s", " ", t)):
        v = v.strip(" :-;")
        if len(v) >= 4 and v.lower() != title.lower() and v not in out:
            out.append(v)
    return out[:2]


def _find(title, year, kind):
    """The title, then its variants: MAL search first, then AniList; (0, 'none') when nothing is sure. The checks
    (same kind, year, same title) are always made against the full title. A busy service raises Later."""
    m, src = _find_one(title, year, kind)
    if m:
        return m, src
    for v in _variants(title):
        try:
            rows = search(v)
        except Exception as e:  # noqa: BLE001
            if _busy(e) or _network_down(e):
                raise Later() from e
            rows = []
        best = 0
        for r in rows:   # a result found with the short query must still look like the full title
            if _plausible(r, year, kind) and not _strict(r, year, kind) and _similar(title, (r["title"], r["title_en"])) >= 2 \
                    and (not year or not r.get("year") or int(r["year"]) == int(year)):
                best = r["id"]
                break
        if best:
            return best, "search"
        try:
            m = _by_anilist_q(v, title, year, kind)
        except Exception as e:  # noqa: BLE001
            if _busy(e):
                raise Later() from e
            m = 0
        if m:
            return m, "anilist"
    return 0, "none"


def _find_one(title, year, kind):
    """MAL search first, then AniList; (0, 'none') when neither is sure. A busy service raises Later:
    before 0.5.3 a 'too many requests' answer was saved as 'not found', which is why Try them again found so little."""
    try:
        m = _by_search(title, year, kind)
    except Exception as e:  # noqa: BLE001
        if _busy(e) or _network_down(e):
            raise Later() from e
        m = 0   # MAL refused the query (a Bad Request on odd titles): AniList still gets its chance
    if m:
        return m, "search"
    try:
        m = _by_anilist(title, year, kind)
    except Exception as e:  # noqa: BLE001
        if _busy(e):
            raise Later() from e
        m = 0
    return (m, "anilist") if m else (0, "none")


def _absolute(show, n, ids):
    """Long shows that MAL keeps as one entry (One Piece, Naruto, Bleach): the ID table lists them under season -1 with the
    episode where each MAL entry starts. Season n starts after the episodes of the seasons before it."""
    rows = ids["tvdb"].get((str(show.get("tvdb") or ""), -1))
    if not rows:
        return 0
    from .library import lib
    before = sum(int(s.get("eps_total") or 0) for s in lib["items"].values()
                 if s["level"] == "season" and s.get("show_key") == show.get("key") and 0 < int(s.get("season") or 0) < n)
    pick = rows[0][1]
    for off, mid in rows:
        if off <= before:
            pick = mid
    return pick


def _ordinal(n):
    return "%d%s" % (n, "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th"))


def _nth_tv_sequel(start, steps, limit=12):
    """From a TV entry, walk 'sequel' links (skipping movies, OVAs and specials) and return the entry `steps` TV seasons later."""
    cur, seen, left = int(start), set(), steps
    while left > 0 and len(seen) < limit:
        seen.add(cur)
        d = get(cur) or {}
        nxt = [r["id"] for r in d.get("related") or [] if r["rel"] == "sequel" and r["id"] not in seen]
        if not nxt:
            return 0
        cur = nxt[0]
        e = get(cur) or {}
        if e.get("type") in ("TV", "ONA"):
            left -= 1
    return cur if left == 0 else 0


def match_one(i):
    """(mal_id, source) for one library item; (0, 'none') when nothing fits."""
    from .library import lib
    ids = load_ids()
    if i["level"] == "season":
        show = lib["items"].get(i.get("show_key") or "") or {}
        n = int(i.get("season") or 0)
        hit = ids["tvdb"].get((str(show.get("tvdb") or ""), n))
        if hit:
            return hit[0][1], "table"
        m = _absolute(show, n, ids)
        if m:
            return m, "table"
        first = (matches().get(show.get("key") or "") or {}).get("mal")
        if n == 1 and first:
            return first, "show"
        if n > 1 and first:   # follow the TV sequels of season 1: the Nth TV entry of the chain
            m = _nth_tv_sequel(first, n - 1)
            if m:
                return m, "sequel"
        if n > 1:
            year = i.get("year")
            for q in ("%s Season %d" % (show.get("title", ""), n), "%s %s Season" % (show.get("title", ""), _ordinal(n)), "%s %d" % (show.get("title", ""), n)):
                m, src = _find(q, year, "TV")
                if m and m != first:
                    return m, src
        return 0, "none"
    if i["level"] == "show":
        hit = ids["tvdb"].get((str(i.get("tvdb") or ""), 1)) or ids["tvdb"].get((str(i.get("tvdb") or ""), -1))
        if hit:
            return hit[0][1], "table"
        if i.get("imdb") in ids["imdb"]:
            return ids["imdb"][i["imdb"]], "table"
        return _find(i["title"], i.get("year"), "TV")
    if i.get("imdb") in ids["imdb"]:
        return ids["imdb"][i["imdb"]], "table"
    return _find(i["title"], i.get("year"), "Movie")


def mal_of(i):
    """MAL id of a library item, or 0 (an episode uses nothing: MAL episode pages are empty)."""
    if not i or i["level"] == "episode":
        return 0
    if i.get("external"):   # 0.8.6: an anime opened from Discover carries its own
        return int(i.get("mal_id") or 0)
    m = matches().get(i["key"])
    return m["mal"] if m else 0


def season_parts(i):
    """All MAL entries of one season (a long season can be split in parts on MAL)."""
    from .library import lib
    show = lib["items"].get(i.get("show_key") or "") or {}
    return [m for _, m in load_ids(download=False)["tvdb"].get((str(show.get("tvdb") or ""), int(i.get("season") or 0)), [])]


# --------------------------------------------------------------------------
# Franchises: entries linked by sequel / prequel / side story / parent story
# --------------------------------------------------------------------------
FR_PATH = os.path.join(CACHE_DIR, "mal_franchises.json")
_fr = {"data": None}


def franchises():
    if _fr["data"] is None:
        _fr["data"] = read_json(FR_PATH, {"by_id": {}, "groups": {}})
    return _fr["data"]


def build_franchise(start_id, limit=40):
    seen, todo, nodes = set(), [int(start_id)], []
    while todo and len(seen) < limit:
        mid = todo.pop(0)
        if mid in seen:
            continue
        seen.add(mid)
        d = get(mid)
        if not d:
            continue
        nodes.append(mid)
        todo += [r["id"] for r in d.get("related") or [] if r["rel"] in FRANCHISE_RELATIONS and r["id"] not in seen]
    fid = str(min(nodes)) if nodes else str(start_id)
    data = franchises()
    data["groups"][fid] = {"ids": sorted(nodes), "at": time.time()}
    for n in nodes:
        data["by_id"][str(n)] = fid
    write_json(FR_PATH, data)
    return fid


def franchise_of(mal_id):
    return franchises()["by_id"].get(str(mal_id)) if mal_id else None


def group_ids(fid):
    """The entries of a franchise, without the ones removed by hand."""
    data = franchises()
    out = set((data.get("excluded") or {}).get(str(fid)) or [])
    return [x for x in (data["groups"].get(str(fid)) or {}).get("ids") or [] if x not in out]


def exclude(fid, mal_id, on=True):
    """Removes an entry from a franchise (it stays out when the franchise is built again), or puts it back."""
    data = franchises()
    ex = data.setdefault("excluded", {}).setdefault(str(fid), [])
    if on and int(mal_id) not in ex:
        ex.append(int(mal_id))
    elif not on and int(mal_id) in ex:
        ex.remove(int(mal_id))
    write_json(FR_PATH, data)


RECHECK_FLAG = os.path.join(CACHE_DIR, "mal_recheck_v2")
RETRY_FLAG = os.path.join(CACHE_DIR, "mal_retry_v3")


SEASONS_FLAG = os.path.join(CACHE_DIR, "mal_seasons_v4")


def recheck_long_shows():
    """Once (0.5.5): seasons of long shows that MAL keeps as one entry (Bleach, One Piece) were matched by older
    versions to the sequel of season 1 (Bleach season 2 → Thousand-Year Blood War). They are matched again with the
    ID table's episode numbers. Matches set by hand stay."""
    if os.path.exists(SEASONS_FLAG):
        return 0
    from .library import lib
    ids = load_ids()
    longs = {k[0] for k in ids["tvdb"] if k[1] == -1}
    keys = [i["key"] for i in lib["items"].values() if i["level"] == "season"
            and str((lib["items"].get(i.get("show_key") or "") or {}).get("tvdb") or "") in longs]
    n = 0
    with db() as c:
        for k in keys:
            n += c.execute("DELETE FROM mal_match WHERE item_key = ? AND source != 'manual'", (k,)).rowcount
        c.commit()
        forget_matches()
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(SEASONS_FLAG, "w", encoding="utf-8") as f:
        f.write(now())
    return n


def reclassify(limit=40):
    """Not every animation is anime. A title counted as anime only because it is animated and Japan is among its
    countries (The Super Mario Bros. Movie, The War of the Rohirrim), that MyAnimeList does not know, goes back to
    Movies / Shows when its original language is not Japanese (TMDB). Titles moved by hand are never touched."""
    from . import tmdb
    from .library import kind_overrides, lib, set_auto_kind
    known, manual = matches(), kind_overrides()
    moved = 0
    for i in [x for x in lib["items"].values() if x["level"] in ("movie", "show") and x.get("anime")][:5000]:
        if i["key"] in manual or (known.get(i["key"]) or {}).get("mal"):
            continue
        if i["key"] not in known:   # not tried yet: MyAnimeList first
            continue
        genres = {g.lower() for g in i.get("genres") or []}
        if "anime" in genres or "anime" in (i.get("section") or "").lower():
            continue   # anime by its library or its genre: keep it
        lang = tmdb.orig_lang(i["level"], i.get("tmdb"))
        if lang and lang != "ja":
            set_auto_kind(i["key"], False)
            moved += 1
        limit -= 1
        if limit <= 0:
            break
    return moved


def rematch_all():
    """Forgets every match that was not set by hand: the whole anime library is matched again."""
    with db() as c:
        n = c.execute("DELETE FROM mal_match WHERE source != 'manual'").rowcount
        c.commit()
        forget_matches()
    return n


def recheck_search_matches():
    """Once, after the stricter title rules of 0.5.1: titles matched by a loose search are matched again
    (a short title such as "Pluto" could land on an older series that only has the word in its name). Hand-made matches stay."""
    if not os.path.exists(RETRY_FLAG):   # 0.5.3: new strategies, and the "busy" answers once saved as not found
        retry_not_found()
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(RETRY_FLAG, "w", encoding="utf-8") as f:
            f.write(now())
    if os.path.exists(RECHECK_FLAG):
        return 0
    with db() as c:
        n = c.execute("DELETE FROM mal_match WHERE source = 'search'").rowcount
        c.commit()
        forget_matches()
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(RECHECK_FLAG, "w", encoding="utf-8") as f:
        f.write(now())
    return n


# --------------------------------------------------------------------------
# Background work (scheduler, about once a minute): match, refresh scores, build franchises
# --------------------------------------------------------------------------
def _network_down(e):
    return isinstance(e, (urllib.error.URLError, TimeoutError, OSError)) and not isinstance(e, urllib.error.HTTPError)


def tick(budget=None, force=False):
    """Matches, then scores, then franchises, for up to `budget` seconds (about 50 with the official API, 25 with Jikan).
    A title that MyAnimeList refuses is marked as not found and skipped; if MAL cannot be reached the run stops and
    retries a minute later. Progress is in `state` for the Settings page."""
    if state["running"] or (not force and time.time() - state["last"] < 60) or not enabled():
        return 0
    from .library import lib
    if not lib["items"]:
        return 0
    budget = budget or (50 if source() == "api" else 25)
    state.update(running=True, last=time.time(), error="", phase="matching")
    end, done = time.time() + budget, 0
    try:
        recheck_search_matches()
        recheck_long_shows()
        known = matches()
        todo = [i for i in anime_items() if i["key"] not in known and i["key"] not in _broken]
        todo.sort(key=lambda i: {"show": 0, "movie": 1, "season": 2}[i["level"]])
        state["total"] = len(anime_items())
        for i in todo:
            if time.time() > end:
                break
            try:
                mid, src = match_one(i)
            except Later:
                state["error"] = "MyAnimeList or AniList is busy: the rest is tried in the next round."
                break
            except Exception as e:  # noqa: BLE001
                state["error"] = safe_error(e, "MyAnimeList: ")
                if _network_down(e):
                    return done
                if isinstance(e, (TypeError, KeyError, IndexError, AttributeError, ValueError)):
                    _broken.add(i["key"])   # Reviewarr's own mistake says nothing about the title: tried again after a restart
                    continue
                mid, src = 0, "none"
            set_match(i["key"], mid, src)
            done += 1
        try:   # animated titles that are not anime go back to Movies / Shows
            reclassify()
        except Exception:  # noqa: BLE001
            pass
        state["phase"] = "scores"
        known = matches()
        ids = sorted({m["mal"] for m in known.values() if m["mal"]})
        data = _load()
        for m in [m for m in ids if not data.get(str(m)) or not _fresh(data[str(m)])]:
            if time.time() > end:
                break
            if get(m, refresh=True) is None and state["error"]:
                return done
            done += 1
        state["phase"] = "franchises"
        fr = franchises()
        for m in ids:
            if time.time() > end:
                break
            if str(m) not in fr["by_id"] and cached(m):
                build_franchise(m)
                done += 1
        state["done"] += done
    except Exception as e:  # noqa: BLE001
        state["error"] = safe_error(e, "MyAnimeList: ")
    finally:
        state["running"], state["phase"] = False, ""
        flush(force=bool(done))
    return done


def pending():
    """Is there work for the background loop? (titles to match, scores to read, franchises to build)"""
    known = matches()
    if any(i["key"] not in known and i["key"] not in _broken for i in anime_items()):
        return True
    ids = {m["mal"] for m in known.values() if m["mal"]}
    data, fr = _load(), franchises()["by_id"]
    return any(not data.get(str(m)) or not _fresh(data[str(m)]) for m in ids) or any(str(m) not in fr and data.get(str(m)) for m in ids)


def not_found():
    """Titles MAL could not match, grouped by show (seasons) for the Settings list."""
    from .library import lib
    known = matches()
    out = []
    for i in anime_items():
        m = known.get(i["key"])
        if m and not m["mal"] and m["source"] != "manual":   # "No MAL entry" set by hand is an answer, not a miss
            show = lib["items"].get(i.get("show_key") or "") or {}
            out.append({"key": i["key"], "level": i["level"], "title": i["title"], "label": i["label"],
                        "show": show.get("title") or i["title"], "season": i.get("season"), "year": i.get("year") or show.get("year")})
    out.sort(key=lambda r: (r["show"].lower(), r["season"] or 0))
    return out


def retry_not_found():
    """Forgets the 'not found' results (never the matches set by hand) so the next run tries again with every strategy."""
    with db() as c:
        n = c.execute("DELETE FROM mal_match WHERE mal_id = 0 AND source != 'manual'").rowcount
        c.commit()
        forget_matches()
    return n


def reset(key):
    """Undoes a match set by hand: the title is matched again automatically in the next round."""
    with db() as c:
        n = c.execute("DELETE FROM mal_match WHERE item_key = ?", (str(key),)).rowcount
        c.commit()
        forget_matches()
    return n


def manual_list():
    from .library import lib
    out = []
    for k, m in matches().items():
        i = lib["items"].get(k)
        if i and m["source"] == "manual":
            d = cached(m["mal"]) if m["mal"] else None
            out.append({"key": k, "label": i["label"], "mal": m["mal"], "mal_title": (d or {}).get("title_en") or (d or {}).get("title") or ""})
    return sorted(out, key=lambda r: r["label"].lower())


def stats():
    known = matches()
    keys = {i["key"] for i in anime_items()}
    mine = {k: m for k, m in known.items() if k in keys}
    return {"matched": sum(1 for m in mine.values() if m["mal"]), "missing": sum(1 for m in mine.values() if not m["mal"] and m["source"] != "manual"),
            "manual": sum(1 for m in mine.values() if m["source"] == "manual"), "todo": max(0, len(keys) - len(mine)), "total": len(keys),
            "source": source(), "error": state["error"], "franchises": len(franchises()["groups"]),
            "franchise_todo": sum(1 for m in {x["mal"] for x in mine.values() if x["mal"]} if str(m) not in franchises()["by_id"]),
            "running": state["running"], "phase": state.get("phase") or ""}
