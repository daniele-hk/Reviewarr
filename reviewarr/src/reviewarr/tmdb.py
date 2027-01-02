"""TMDB: ongoing / ended status and next episode dates for shows."""
import json
import threading
import urllib.error
import urllib.parse
import urllib.request

from . import netguard
from .util import urlopen as _urlopen
from datetime import datetime, timedelta, timezone

from .secretbox import get_secret
from .tidy import TMDB, tidy
from .util import TMDB_PATH, now, read_json, safe_error, write_json

tmdb_cache = {"shows": {}, "last_run": None, "error": ""}
tmdb_lock = threading.Lock()
ONGOING = {"Returning Series", "In Production", "Planned", "Pilot"}


def key():
    return get_secret("tmdb_key")


def load_tmdb():
    data = read_json(TMDB_PATH, {})
    tmdb_cache.update(shows=data.get("shows") or {}, last_run=data.get("last_run"), error=data.get("error", ""))


def tmdb_get(path, **params):
    k = key()
    headers = {"accept": "application/json"}
    if k.startswith("eyJ"):
        headers["Authorization"] = "Bearer " + k
    else:
        params["api_key"] = k
    url = "https://api.themoviedb.org/3%s?%s" % (path, urllib.parse.urlencode(params))
    with _urlopen(urllib.request.Request(url, headers=headers), timeout=20) as r:
        d = json.load(r)
    if not isinstance(d, dict):
        raise ValueError("TMDB: unexpected answer")
    return tidy(d, TMDB)


# --------------------------------------------------------------------------
# Clean artwork and release dates per country (cached on disk)
# --------------------------------------------------------------------------
import os as _os
import re as _re
import time as _time
import datetime as _dt

from .util import CACHE_DIR as _CACHE_DIR

_META_PATH = _os.path.join(_CACHE_DIR, "tmdb_meta.json")
_meta = {"data": None}
_meta_lock = threading.Lock()


def _meta_load():
    """The kept answers, {key: JSON text}: read back only when asked for. 0.9.6: as text a large library's 24,000
    answers take about a third of the memory they took as objects."""
    if _meta["data"] is None:
        d = read_json(_META_PATH, {})
        d = d if isinstance(d, dict) else {}
        for k, v in d.items():   # one at a time: never both forms of everything at once
            d[k] = json.dumps(v)
        _meta["data"] = d
    return _meta["data"]


def _meta_text(data):
    """The file as before ({key: answer}), from the texts already made."""
    return "{%s}" % ", ".join("%s: %s" % (json.dumps(k), v) for k, v in data.items())


def _meta_get(k, max_age):
    with _meta_lock:
        v = _meta_load().get(k)
    v = json.loads(v) if v else None
    if not v:
        return None
    age, only = _time.time() - v.get("at", 0), netguard.kept()
    if age < max_age:
        return v
    if only and age < 365 * 86400:   # 0.9.8: nobody may be asked now: better old than nothing
        only.stale = True
        return v
    return None


_dirty = {"since": 0.0}


def _meta_put(k, v):
    """Kept in memory; written to disk at most every 30 seconds (one write per lookup was far too slow)."""
    with _meta_lock:
        _meta_load()[k] = json.dumps(dict(v, at=_time.time()))
        if not _dirty["since"]:
            _dirty["since"] = _time.time()
    flush_meta()


def meta_cap():
    """0.8.13: how many answers the cache keeps, by the size of the library (a title has several: details, trailer,
    keywords, artwork...). A fixed 20000 was too few for a big library: the oldest answers (the trailers looked up
    ahead, first of all) were thrown away and asked again without end."""
    from .library import lib
    titles = sum(1 for i in (lib.get("items") or {}).values() if i.get("level") in ("movie", "show", "season"))
    return max(20000, 10 * titles)


def flush_meta(force=False):
    with _meta_lock:
        if not _dirty["since"] or (not force and _time.time() - _dirty["since"] < 30):
            return
        data = _meta["data"]
        cap = meta_cap()
        if len(data) > cap:
            for old in sorted(data, key=lambda x: json.loads(data[x]).get("at", 0))[:len(data) - cap + cap // 10]:
                data.pop(old, None)
        _dirty["since"] = 0.0
        snapshot = dict(data)
    write_json(_META_PATH, snapshot, dump=_meta_text)


def _resolve(media, tmdb_id, imdb):
    if tmdb_id:
        return str(tmdb_id)
    if not imdb:
        return ""
    hit = _meta_get("find:" + imdb, 90 * 86400)
    if hit:
        return hit.get("id", "")
    found = tmdb_get("/find/" + imdb, external_source="imdb_id")
    rows = found.get("movie_results" if media == "movie" else "tv_results") or []
    tid = str(rows[0]["id"]) if rows else ""
    _meta_put("find:" + imdb, {"id": tid})
    return tid


def art_path(media, tmdb_id, imdb, season=None, kind="poster"):
    """TMDB image path ('/abc.jpg') of a movie, show or season, or ''."""
    try:
        tid = _resolve(media, tmdb_id, imdb)
        if not tid:
            return ""
        ck = "art:%s:%s:%s" % (media, tid, season if season is not None else "")
        hit = _meta_get(ck, 30 * 86400)
        if not hit:
            if season is not None and media == "tv":
                d = tmdb_get("/tv/%s/season/%s" % (tid, int(season)))
                show = _meta_get("art:tv:%s:" % tid, 30 * 86400) or {}
                hit = {"poster": d.get("poster_path") or show.get("poster") or "", "backdrop": show.get("backdrop") or ""}
                if not hit["backdrop"]:
                    s = tmdb_get("/tv/%s" % tid)
                    hit["backdrop"] = s.get("backdrop_path") or ""
            else:
                d = tmdb_get("/%s/%s" % (media, tid))
                hit = {"poster": d.get("poster_path") or "", "backdrop": d.get("backdrop_path") or ""}
            _meta_put(ck, hit)
        return hit.get(kind) or ""
    except Exception:  # noqa: BLE001
        return ""


def fetch_image(path, size):
    if not _re.fullmatch(r"/[A-Za-z0-9_\-]+\.(jpg|jpeg|png|webp)", path or "") or size not in ("w342", "w500", "w780", "w1280"):
        raise ValueError("unexpected image path")
    with _urlopen(urllib.request.Request("https://image.tmdb.org/t/p/%s%s" % (size, path)), timeout=20) as r:
        ctype = r.headers.get("Content-Type", "")
        data = r.read(6 * 1024 * 1024 + 1)
    from .feeds import picture_type
    if not ctype.startswith("image/") or not picture_type(data) or len(data) > 6 * 1024 * 1024:
        raise ValueError("not an image")
    return data


RELEASE_TYPES = {1: "Premiere", 2: "Limited release", 3: "In cinemas", 4: "Digital release", 5: "Physical release", 6: "On TV"}


def ahead(jobs, workers=6):
    """0.8.19: [(function, argument)] asked together, before a page reads them one by one: each answer lands in the
    cache the page reads right after. An error is left to the page (it asks again and handles it)."""
    from concurrent.futures import ThreadPoolExecutor
    if len(jobs) < 2:   # one alone gains nothing
        return
    netguard.waits()
    with ThreadPoolExecutor(max_workers=min(workers, len(jobs))) as pool:
        for fn, arg in jobs:
            pool.submit(fn, arg)


DATES_AGE = 3 * 86400


DATES_EARLY = DATES_AGE - 12 * 3600   # 0.9.6: the background round renews them before they are due, so no page does
_dates_down = {}   # movie -> when TMDB did not answer: for five minutes pages use the older dates instead of waiting again


def dates_ahead(ids, age=DATES_AGE):
    """The jobs of ahead() for the release dates not in the cache yet (or older than age)."""
    if not key():
        return []
    return [(lambda i: release_dates(i, age), i) for i in dict.fromkeys(ids) if i and not _meta_get("rel:%s" % i, age)]


def release_dates(tmdb_id, age=DATES_AGE):
    """{country: {type: 'YYYY-MM-DD'}} for a movie (earliest date per type), cached for 3 days."""
    if not key() or not tmdb_id:
        return {}
    ck = "rel:%s" % tmdb_id
    hit = _meta_get(ck, age)
    if hit:
        return hit.get("dates") or {}
    older = lambda: (_meta_get(ck, 365 * 86400) or {}).get("dates") or {}  # noqa: E731
    if _time.time() - _dates_down.get(ck, 0) < 300:
        return older()
    try:
        d = tmdb_get("/movie/%s/release_dates" % int(tmdb_id))
    except Exception:  # noqa: BLE001
        if len(_dates_down) > 2000:
            _dates_down.clear()
        _dates_down[ck] = _time.time()
        return older()
    _dates_down.pop(ck, None)
    out = {}
    for c in d.get("results") or []:
        per = {}
        for r in c.get("release_dates") or []:
            t, day = r.get("type"), (r.get("release_date") or "")[:10]
            if t and day and (str(t) not in per or day < per[str(t)]):
                per[str(t)] = day
        if per:
            out[c.get("iso_3166_1") or "?"] = per
    _meta_put(ck, {"dates": out})
    return out


def _pick_trailer(videos, orig):
    """The official trailer in the original language, else the best one available."""
    vids = [v for v in videos if v.get("site") == "YouTube" and v.get("type") == "Trailer" and _re.fullmatch(r"[A-Za-z0-9_\-]{6,20}", v.get("key") or "")]

    def score(v):
        return ((v.get("iso_639_1") == orig) * 4 + bool(v.get("official")) * 2 + (v.get("iso_639_1") == "en"), v.get("published_at") or "")
    if not vids:
        return None
    ranked = sorted(vids, key=score, reverse=True)
    best = ranked[0]
    # 0.6.8: the next best ones, tried by the theatre when YouTube refuses the first (not in this country, removed...)
    alt = [v["key"] for v in ranked[1:] if _re.fullmatch(r"[A-Za-z0-9_\-]{11}", v["key"]) and v["key"] != best["key"]]
    return {"key": best["key"], "name": (best.get("name") or "Trailer")[:120], "lang": best.get("iso_639_1") or "",
            "alt": list(dict.fromkeys(alt))[:3]}


def prefetch(ids, workers=6):
    """Reads the details of several movies at once (a big collection opened for the first time)."""
    from concurrent.futures import ThreadPoolExecutor
    ids = [i for i in dict.fromkeys(ids) if i and not _movie_kept(int(i))] if key() else []
    if len(ids) > 1:
        netguard.waits()   # the page stands still until they are back
        with ThreadPoolExecutor(max_workers=workers) as ex:
            list(ex.map(movie_info, ids))


def _made(d):
    """Countries (ISO codes and names), spoken languages and production companies of a TMDB movie or show."""
    countries = [{"iso": c.get("iso_3166_1") or "", "name": c.get("name") or ""} for c in d.get("production_countries") or [] if c.get("name")][:4]
    if not countries:   # shows often give only their country of origin
        countries = [{"iso": c, "name": ""} for c in d.get("origin_country") or [] if isinstance(c, str)][:4]
    return {"countries": countries,
            "languages": [x.get("english_name") or x.get("name") or "" for x in d.get("spoken_languages") or [] if x.get("english_name") or x.get("name")][:4],
            "companies": [x.get("name") for x in d.get("production_companies") or [] if x.get("name")][:4]}


def _movie_kept(tid):
    """What movie_info keeps of a movie, while it is still good; else None."""
    hit = _meta_get("movie:%s" % tid, 30 * 86400)
    if hit and (hit.get("info") or {}).get("v") == 4:   # older entries lack writers, budget, gross, photos (3), certification, countries (4)
        inf = hit.get("info") or {}
        old = (inf.get("released") or "9999") < (_dt.date.today() - _dt.timedelta(days=365)).isoformat()
        if old or _time.time() - (inf.get("at") or 0) < 3 * 86400:
            return inf
        if netguard.kept():
            netguard.kept().stale = True
            return inf
    return None


def movie_info(tmdb_id):
    """Details of a movie that may not be in the library (title page, Soon in theaters, collections).
    Cached 3 days for recent movies (dates and ratings still move), 30 days for movies out for more than a year."""
    if not key() or not tmdb_id:
        return {}
    tid = int(tmdb_id)
    ck = "movie:%s" % tid
    inf = _movie_kept(tid)
    if inf:
        return inf
    try:
        d = tmdb_get("/movie/%s" % tid, language="en-US", append_to_response="release_dates,videos,external_ids,credits",
                     include_video_language="en,null")
    except Exception:  # noqa: BLE001
        return {}
    orig = d.get("original_language") or ""
    videos = (d.get("videos") or {}).get("results") or []
    if orig and orig != "en" and not any(v.get("iso_639_1") == orig and v.get("type") == "Trailer" for v in videos):
        try:
            videos = videos + (tmdb_get("/movie/%s/videos" % tid, language=orig).get("results") or [])
        except Exception:  # noqa: BLE001
            pass
    dates, cert_us = {}, ""
    for c in (d.get("release_dates") or {}).get("results") or []:
        per = {}
        for r in c.get("release_dates") or []:
            if c.get("iso_3166_1") == "US" and not cert_us and (r.get("certification") or "").strip():
                cert_us = r["certification"].strip()[:12]
            t, day = r.get("type"), (r.get("release_date") or "")[:10]
            if t and day and (str(t) not in per or day < per[str(t)]):
                per[str(t)] = day
        if per:
            dates[c.get("iso_3166_1") or "?"] = per
    _meta_put("rel:%s" % tid, {"dates": dates})
    credits = d.get("credits") or {}
    released = d.get("release_date") or ""
    info = {"tmdb": tid, "title": d.get("title") or d.get("original_title") or "", "original": d.get("original_title") or "",
            "lang": orig, "year": int(released[:4]) if released[:4].isdigit() else None, "released": released,
            "overview": (d.get("overview") or "")[:2000], "poster": d.get("poster_path") or "", "backdrop": d.get("backdrop_path") or "",
            "genres": [g["name"] for g in d.get("genres") or [] if g.get("name")][:6], "minutes": d.get("runtime") or None,
            "directors": [p["name"] for p in credits.get("crew") or [] if p.get("job") == "Director"][:3],
            "actors": [p["name"] for p in (credits.get("cast") or [])[:4]],
            "imdb": next((x for x in ((d.get("external_ids") or {}).get("imdb_id"), d.get("imdb_id")) if x and _re.fullmatch(r"tt\d{5,12}", x)), ""),
            "trailer": _pick_trailer(videos, orig), "vote": d.get("vote_average") or None,
            "writers": list(dict.fromkeys(p["name"] for p in credits.get("crew") or [] if p.get("department") == "Writing"))[:4],
            "budget": d.get("budget") or None, "revenue": d.get("revenue") or None, "v": 4, "at": _time.time(),
            # 0.8.2 Details: the US certification, where it was made, its languages and companies
            "cert_us": cert_us, **_made(d),
            # the people of the movie with their photos (for "Faces of the saga")
            "people": [{"name": p["name"], "role": "Director", "photo": p.get("profile_path") or ""} for p in credits.get("crew") or [] if p.get("job") == "Director"][:3]
                      + [{"name": p["name"], "role": "Writer", "photo": p.get("profile_path") or ""} for p in credits.get("crew") or []
                         if p.get("department") == "Writing" and p.get("job") in ("Screenplay", "Writer", "Story", "Characters", "Novel")][:4]
                      + [{"name": p["name"], "role": "Actor", "photo": p.get("profile_path") or ""} for p in (credits.get("cast") or [])[:8]]}
    _meta_put(ck, {"info": info})
    return info


def tv_info(tmdb_id):
    """A few facts about a TV show for its page (creators, network, seasons, status). Cached 7 days."""
    if not key() or not tmdb_id:
        return {}
    ck = "tvinfo3:%s" % int(tmdb_id)   # 2: seasons, next episode, pictures (0.5.8); 3: rating, countries (0.8.2); 2 days: the next episode moves
    hit = _meta_get(ck, 2 * 86400)
    if hit is not None:
        return hit.get("i") or {}
    try:
        d = tmdb_get("/tv/%s" % int(tmdb_id), language="en-US", append_to_response="content_ratings")
    except Exception:  # noqa: BLE001
        return {}
    rating_us = next(((r.get("rating") or "").strip()[:12] for r in (d.get("content_ratings") or {}).get("results") or []
                      if r.get("iso_3166_1") == "US" and (r.get("rating") or "").strip()), "")
    info = {"rating_us": rating_us, **_made(d),"created": [p.get("name") for p in d.get("created_by") or [] if p.get("name")][:3],
            "networks": [n.get("name") for n in d.get("networks") or [] if n.get("name")][:2],
            "seasons": d.get("number_of_seasons"), "episodes": d.get("number_of_episodes"), "status": d.get("status") or "",
            "vote": d.get("vote_average") or None,   # 0.8.15: shown on a page from Discover when MDBList has nothing
            "first": d.get("first_air_date") or "", "last": d.get("last_air_date") or "", "lang": d.get("original_language") or "",
            "runtime": (d.get("episode_run_time") or [None])[0], "overview": (d.get("overview") or "")[:1500],
            "poster": d.get("poster_path") or "", "backdrop": d.get("backdrop_path") or "", "name": d.get("name") or "",
            "genres": [g["name"] for g in d.get("genres") or [] if g.get("name")][:4],
            "seasons_list": [{"n": s.get("season_number"), "name": s.get("name") or "", "date": s.get("air_date") or "", "episodes": s.get("episode_count") or 0,
                              "poster": s.get("poster_path") or "", "vote": s.get("vote_average") or None}
                             for s in d.get("seasons") or [] if (s.get("season_number") or 0) > 0],
            "next": {"s": (d.get("next_episode_to_air") or {}).get("season_number"), "e": (d.get("next_episode_to_air") or {}).get("episode_number"),
                     "date": (d.get("next_episode_to_air") or {}).get("air_date") or "", "name": (d.get("next_episode_to_air") or {}).get("name") or ""}
            if d.get("next_episode_to_air") else None}
    _meta_put(ck, {"i": info})
    return info


_POSTER_PATH = _re.compile(r"/[A-Za-z0-9_\-]+\.(?:jpg|jpeg|png|webp)")   # a TMDB picture path, nothing else


def movie_cast(tmdb_id):
    """0.8.7: the cast of a movie with their characters, and its directors and writers (Cast of a movie outside the
    library). Cached 7 days."""
    if not key() or not tmdb_id:
        return {}
    ck = "mvcast:%s" % int(tmdb_id)
    hit = _meta_get(ck, 7 * 86400)
    if hit is not None:
        return hit.get("c") or {}
    try:
        d = tmdb_get("/movie/%s/credits" % int(tmdb_id), language="en-US")
    except Exception:  # noqa: BLE001
        return {}
    crew = d.get("crew") or []
    out = {"cast": [{"name": str(p.get("name") or "")[:80], "role": str(p.get("character") or "Actor")[:40],
                     "photo": "/api/tmdb-img?p=" + p["profile_path"] if _POSTER_PATH.fullmatch(str(p.get("profile_path") or "")) else ""}
                    for p in (d.get("cast") or [])[:15] if isinstance(p, dict) and p.get("name")],
           "directors": list(dict.fromkeys(str(p["name"])[:80] for p in crew if isinstance(p, dict) and p.get("job") == "Director" and p.get("name")))[:3],
           "writers": list(dict.fromkeys(str(p["name"])[:80] for p in crew if isinstance(p, dict) and p.get("department") == "Writing" and p.get("name")))[:4]}
    _meta_put(ck, {"c": out})
    return out


def _count(p):
    n = p.get("total_episode_count")
    return n if isinstance(n, int) and not isinstance(n, bool) else 0


def tv_cast(tmdb_id):
    """The main cast of a show over all its seasons, with how many episodes each one is in (TMDB). Cached 7 days."""
    if not key() or not tmdb_id:
        return []
    ck = "tvcast:%s" % int(tmdb_id)
    hit = _meta_get(ck, 7 * 86400)
    if hit is not None:
        return hit.get("c") or []
    try:
        d = tmdb_get("/tv/%s/aggregate_credits" % int(tmdb_id), language="en-US")
    except Exception:  # noqa: BLE001
        return []
    cast = sorted(d.get("cast") or [], key=lambda p: -_count(p))[:9]
    out = [{"name": p.get("name") or "", "role": ((p.get("roles") or [{}])[0].get("character") or "Actor")[:40], "n": _count(p),
            "photo": "/api/tmdb-img?p=" + p["profile_path"] if p.get("profile_path") else ""} for p in cast if p.get("name")]
    _meta_put(ck, {"c": out})
    return out


def cached_lang(kind, tmdb_id):
    """The original language only when it is already known (no request to TMDB): for pages that must stay fast."""
    try:
        tid = int(tmdb_id)
    except (TypeError, ValueError):
        return ""
    if kind == "movie":
        hit = _meta_get("movie:%s" % tid, 365 * 86400) or {}
        return (hit.get("info") or {}).get("lang") or ""
    hit = _meta_get("lang:tv:%s" % tid, 365 * 86400) or {}
    return hit.get("l") or ""


ISO_NAMES = {"JP": "Japan", "KR": "South Korea", "CN": "China", "TW": "Taiwan", "US": "United States of America",
             "GB": "United Kingdom", "FR": "France", "CA": "Canada", "DE": "Germany", "IT": "Italy", "ES": "Spain"}


def countries_of(kind, tmdb_id):
    """0.8.13: the production countries of a movie or show, main one first ('Japan', ...), [] when unknown. For a
    server that gives none (Silo): anime is decided by the country, the same way on every server. Cached a year."""
    if not key() or not str(tmdb_id or "").isdigit():
        return []
    ck = "cty:%s:%s" % ("movie" if kind == "movie" else "tv", int(tmdb_id))
    hit = _meta_get(ck, 365 * 86400)
    if hit is not None:
        return list(hit.get("c") or [])
    try:
        d = tmdb_get("/%s/%s" % ("movie" if kind == "movie" else "tv", int(tmdb_id)))
    except Exception:  # noqa: BLE001
        return []
    out = [str(c.get("name"))[:60] for c in d.get("production_countries") or [] if isinstance(c, dict) and c.get("name")][:4]
    if kind != "movie":   # a show's country of origin is the better first one
        first = [ISO_NAMES.get(c, c) for c in d.get("origin_country") or [] if isinstance(c, str)][:2]
        out = list(dict.fromkeys(first + out))[:4]
    _meta_put(ck, {"c": out})
    return out


def orig_lang(kind, tmdb_id):
    """Original language of a movie or show ('ja', 'en'...), '' when unknown. Cached 90 days."""
    if not key() or not tmdb_id:
        return ""
    if kind == "movie":
        return (movie_info(tmdb_id) or {}).get("lang") or ""
    ck = "lang:tv:%s" % int(tmdb_id)
    hit = _meta_get(ck, 90 * 86400)
    if hit is not None:
        return hit.get("l") or ""
    try:
        lang = tmdb_get("/tv/%s" % int(tmdb_id)).get("original_language") or ""
    except Exception:  # noqa: BLE001
        return ""
    _meta_put(ck, {"l": lang})
    return lang


def tv_imdb(tmdb_id):
    """IMDb id of a TMDB show (cached 30 days), or ''."""
    if not key() or not tmdb_id:
        return ""
    ck = "tvimdb:%s" % int(tmdb_id)
    hit = _meta_get(ck, 30 * 86400)
    if hit:
        return hit.get("imdb") or ""
    try:
        imdb = tmdb_get("/tv/%s/external_ids" % int(tmdb_id)).get("imdb_id") or ""
    except Exception:  # noqa: BLE001
        return ""
    imdb = imdb if _re.fullmatch(r"tt\d{5,12}", imdb) else ""
    _meta_put(ck, {"imdb": imdb})
    return imdb


def tv_tvdb(tmdb_id):
    """0.8.6: TVDB id of a TMDB show (Sonarr adds series by it), cached 30 days, or ''."""
    if not key() or not tmdb_id:
        return ""
    ck = "tvtvdb:%s" % int(tmdb_id)
    hit = _meta_get(ck, 30 * 86400)
    if hit:
        return hit.get("tvdb") or ""
    try:
        v = tmdb_get("/tv/%s/external_ids" % int(tmdb_id)).get("tvdb_id")
    except Exception:  # noqa: BLE001
        return ""
    tvdb = str(v) if isinstance(v, int) and not isinstance(v, bool) and v > 0 else ""
    _meta_put(ck, {"tvdb": tvdb})
    return tvdb


_LOGO = _re.compile(r"/[A-Za-z0-9_\-]{1,80}\.(jpg|jpeg|png|webp)")
WATCH_KINDS = (("flatrate", "Stream"), ("free", "Free"), ("ads", "With ads"), ("rent", "Rent"), ("buy", "Buy"))


def watch_providers(kind, tmdb_id, region):
    """0.8.6 Where to watch (TMDB, data by JustWatch): {"link", "groups": [{"kind", "label", "items": [{"name", "logo"}]}]}
    for one country; cached 1 day. kind: 'movie' or 'show'."""
    if not key() or not tmdb_id or not _re.fullmatch(r"[A-Z]{2}", region or ""):
        return {"link": "", "groups": []}
    ck = "watch:%s:%d:%s" % (kind, int(tmdb_id), region)
    hit = _meta_get(ck, 86400)
    if hit is not None:
        return hit.get("w") or {"link": "", "groups": []}
    try:
        d = tmdb_get("/%s/%d/watch/providers" % ("movie" if kind == "movie" else "tv", int(tmdb_id)))
    except Exception:  # noqa: BLE001
        return {"link": "", "groups": []}
    r = ((d.get("results") or {}).get(region)) or {}
    link = r.get("link") if isinstance(r.get("link"), str) and r["link"].startswith("https://www.themoviedb.org/") else ""
    groups = []
    for k, label in WATCH_KINDS:
        items = []
        for x in sorted((x for x in r.get(k) or [] if isinstance(x, dict)), key=lambda x: x.get("display_priority") or 999)[:12]:
            name = x.get("provider_name")
            if isinstance(name, str) and name.strip():
                logo = x.get("logo_path") if isinstance(x.get("logo_path"), str) and _LOGO.fullmatch(x["logo_path"]) else ""
                items.append({"name": name.strip()[:80], "logo": "/api/tmdb-img?p=" + logo if logo else ""})
        if items:
            groups.append({"kind": k, "label": label, "items": items})
    w = {"link": link[:300], "groups": groups}
    _meta_put(ck, {"w": w})
    return w


def tv_from_tvdb(tvdb):
    """The TMDB id of a show by its TVDB id (cached 90 days), or ''."""
    if not key() or not str(tvdb or "").isdigit():
        return ""
    k = "findtvdb:%s" % int(tvdb)
    hit = _meta_get(k, 90 * 86400)
    if hit:
        return hit.get("id", "")
    rows = tmdb_get("/find/%s" % int(tvdb), external_source="tvdb_id").get("tv_results") or []
    tid = str(rows[0]["id"]) if rows and str(rows[0].get("id", "")).isdigit() else ""
    _meta_put(k, {"id": tid})
    return tid


def tv_season(tmdb_id, n):
    """0.8.6: the episodes of one season of a show that may not be in the library (Discover pages). Cached 2 days;
    [] when TMDB does not have that season."""
    if not key() or not tmdb_id:
        return []
    ck = "tvseason:%d:%d" % (int(tmdb_id), int(n))
    hit = _meta_get(ck, 2 * 86400)
    if hit is not None:
        return hit.get("e") or []
    try:
        d = tmdb_get("/tv/%d/season/%d" % (int(tmdb_id), int(n)), language="en-US")
    except Exception:  # noqa: BLE001
        return []
    txt = lambda v, n: v[:n] if isinstance(v, str) else ""  # noqa: E731
    eps = [{"n": e["episode_number"], "title": txt(e.get("name"), 300), "air": txt(e.get("air_date"), 10),
            "summary": txt(e.get("overview"), 2000), "still": txt(e.get("still_path"), 80),
            "minutes": e.get("runtime") if isinstance(e.get("runtime"), int) else None}
           for e in (d.get("episodes") or [])[:500] if isinstance(e, dict) and isinstance(e.get("episode_number"), int)]
    _meta_put(ck, {"e": eps})
    return eps


def movie_search(title, year=None):
    """[(tmdb id, title, year)] for a movie title (TMDB search, also matches original and alternative titles). Cached 7 days."""
    if not key() or not title:
        return []
    ck = "msearch:%s:%s" % (title.lower()[:120], year or "")
    hit = _meta_get(ck, 7 * 86400)
    if hit is not None:
        return [tuple(x) for x in hit.get("r") or []]
    try:
        params = {"query": title[:120], "include_adult": "false"}
        if year:
            params["year"] = int(year)
        rows = tmdb_get("/search/movie", **params).get("results") or []
    except Exception:  # noqa: BLE001
        return []
    out = [(r["id"], r.get("title") or r.get("original_title") or "", int((r.get("release_date") or "0")[:4] or 0)) for r in rows[:8] if r.get("id")]
    _meta_put(ck, {"r": out})
    return out


def multi_search(q):
    """0.8.3 Add a title: movies and shows matching the words, most popular first (cached 1 day):
    [{"kind": movie|show, "tmdb", "title", "year", "poster" (TMDB path), "anime"}]."""
    if not key() or not q:
        return []
    ck = "msearch2:%s" % q.lower()[:100]
    hit = _meta_get(ck, 86400)
    if hit is not None:
        return hit.get("r") or []
    try:
        rows = tmdb_get("/search/multi", query=q[:100], include_adult="false", language="en-US").get("results") or []
    except Exception:  # noqa: BLE001
        return []
    out = []
    for r in rows[:20]:
        kind = {"movie": "movie", "tv": "show"}.get(r.get("media_type"))
        tid = r.get("id")
        if not kind or not isinstance(tid, int) or tid <= 0:
            continue
        day = (r.get("release_date") if kind == "movie" else r.get("first_air_date")) or ""
        poster = r.get("poster_path") or ""
        out.append({"kind": kind, "tmdb": tid, "title": str(r.get("title") or r.get("name") or "")[:200],
                    "year": int(day[:4]) if day[:4].isdigit() else None,
                    "poster": poster if _re.fullmatch(r"/[A-Za-z0-9_\-]+\.(jpg|jpeg|png|webp)", poster) else "",
                    "anime": 16 in (r.get("genre_ids") or []) and "JP" in (r.get("origin_country") or [r.get("original_language") == "ja" and "JP"])})
    _meta_put(ck, {"r": out})
    return out


def person_search(name):
    """TMDB person for a name (cached 30 days): {'id', 'name', 'photo', 'dept'} or {}."""
    if not key() or not name:
        return {}
    ck = "person:" + name.lower()[:80]
    hit = _meta_get(ck, 30 * 86400)
    if hit:
        return hit.get("p") or {}
    try:
        rows = tmdb_get("/search/person", query=name[:80], include_adult="false").get("results") or []
    except Exception:  # noqa: BLE001
        return {}
    rows = [r for r in rows if r.get("id")]
    exact = [r for r in rows if (r.get("name") or "").lower() == name.lower()] or rows
    p = {"id": exact[0]["id"], "name": exact[0].get("name") or name, "photo": exact[0].get("profile_path") or "",
         "dept": exact[0].get("known_for_department") or ""} if exact else {}
    _meta_put(ck, {"p": p})
    return p


def person_upcoming(pid):
    """Movies of a person not out yet: as director, or in the main cast (cached one day)."""
    if not key() or not pid:
        return []
    ck = "pcred:%s" % pid
    hit = _meta_get(ck, 86400)
    if not hit:
        try:
            d = tmdb_get("/person/%s/movie_credits" % int(pid), language="en-US")
        except Exception:  # noqa: BLE001
            return []
        today = datetime.now().date().isoformat()
        out = {}
        for c in d.get("crew") or []:
            if c.get("job") == "Director" and (not c.get("release_date") or c["release_date"] >= today):
                out[c["id"]] = {"tmdb": c["id"], "title": c.get("title") or "", "date": c.get("release_date") or "", "role": "Directed by them",
                                "poster": c.get("poster_path") or ""}
        for c in d.get("cast") or []:
            if (c.get("order") or 99) < 6 and (not c.get("release_date") or c["release_date"] >= today) and c["id"] not in out:
                out[c["id"]] = {"tmdb": c["id"], "title": c.get("title") or "", "date": c.get("release_date") or "",
                                "role": "As %s" % c["character"] if c.get("character") else "In the cast", "poster": c.get("poster_path") or ""}
        hit = {"m": sorted(out.values(), key=lambda m: m["date"] or "9999")[:12]}
        _meta_put(ck, hit)
    return hit.get("m") or []


def show_next(tmdb_id, imdb=""):
    """Next episode of a show that may not be in the library, cached for 12 hours."""
    if not key():
        return {}
    try:
        tid = _resolve("tv", tmdb_id, imdb)
        if not tid:
            return {}
        ck = "next:%s" % tid
        hit = _meta_get(ck, 12 * 3600)
        if not hit:
            d = tmdb_get("/tv/%s" % int(tid))
            n = d.get("next_episode_to_air") or {}
            hit = {"date": n.get("air_date") or "", "season": n.get("season_number"), "episode": n.get("episode_number"),
                   "name": n.get("name") or "", "status": d.get("status") or ""}
            _meta_put(ck, hit)
        return {k: hit.get(k) for k in ("date", "season", "episode", "name", "status")}
    except Exception:  # noqa: BLE001
        return {}


# --------------------------------------------------------------------------
# Soon in theaters: built in the background, cached per country for 6 hours
# --------------------------------------------------------------------------
_theaters = {}
_theaters_lock = threading.Lock()
_genres = {"at": 0.0, "map": {}}


def _genre_map():
    if _genres["map"] and _time.time() - _genres["at"] < 7 * 86400:
        return _genres["map"]
    try:
        _genres["map"] = {g["id"]: g["name"] for g in tmdb_get("/genre/movie/list", language="en-US").get("genres") or [] if g.get("id")}
        _genres["at"] = _time.time()
    except Exception:  # noqa: BLE001
        pass
    return _genres["map"]


# the countries of Settings (app.js, COUNTRIES): any two letters used to start a list of their own
COUNTRIES = frozenset("IT US GB DE FR ES CH AT NL BE PT IE SE NO DK FI PL CZ GR CA MX BR AR AU NZ JP KR IN ZA".split())
THEATERS_KEPT = 12        # lists in memory
_theaters_turn = threading.Lock()


def _build_theaters(region):
    """One country at a time, whoever asks."""
    with _theaters_turn:
        _read_theaters(region)


def _read_theaters(region):
    from concurrent.futures import ThreadPoolExecutor
    today = datetime.now().date()
    end = today + timedelta(days=92)
    found = {}
    try:
        for page in range(1, 6):
            params = {"language": "en-US", "sort_by": "popularity.desc", "include_adult": "false", "page": page,
                      "with_release_type": "2|3", "release_date.gte": today.isoformat(), "release_date.lte": end.isoformat()}
            if region:
                params["region"] = region
            d = tmdb_get("/discover/movie", **params)
            for m in d.get("results") or []:
                if m.get("id") and m["id"] not in found:
                    found[m["id"]] = m
            if page >= (d.get("total_pages") or 1):
                break
        genres = _genre_map()

        def one(m):
            when = (m.get("release_date") or "")[:10]
            info = movie_info(m["id"])   # one call: imdb id, trailer and the dates per country
            if region:
                per = release_dates(m["id"]).get(region) or {}
                when = per.get("3") or per.get("2") or ""
            if not when or not (today.isoformat() <= when <= end.isoformat()):
                return None
            return {"tmdb": m["id"], "imdb": info.get("imdb") or "", "trailer": (info.get("trailer") or {}).get("key") or "",
                    "trailer_alt": list((info.get("trailer") or {}).get("alt") or [])[:3],
                    "title": m.get("title") or m.get("original_title") or "", "original": m.get("original_title") or "",
                    "date": when, "year": int(when[:4]), "poster": m.get("poster_path") or "", "backdrop": m.get("backdrop_path") or "",
                    "overview": (m.get("overview") or "")[:400], "genres": [genres.get(g, "") for g in (m.get("genre_ids") or [])[:3] if genres.get(g)],
                    "popularity": m.get("popularity") or 0, "vote": m.get("vote_average") or None, "limited": False}
        with ThreadPoolExecutor(max_workers=6) as pool:
            items = [x for x in pool.map(one, found.values()) if x]
        items.sort(key=lambda x: (x["date"], -x["popularity"]))
        with _theaters_lock:
            _theaters[region] = {"at": _time.time(), "items": items, "building": False, "error": ""}
        flush_meta(force=True)
    except Exception as e:  # noqa: BLE001
        with _theaters_lock:
            old = _theaters.get(region) or {}
            _theaters[region] = {"at": old.get("at", 0), "items": old.get("items") or [], "building": False,
                                 "error": safe_error(e, "Could not reach TMDB: ")}


def theaters(region):
    """{'items': [...], 'building': bool, 'error': str}. Starts a rebuild when the list is older than 6 hours."""
    region = (region or "").upper()
    region = region if region in COUNTRIES else ""
    if not key():
        return {"items": [], "building": False, "error": "", "enabled": False}
    with _theaters_lock:
        cur = _theaters.get(region)
        stale = not cur or _time.time() - cur["at"] > 6 * 3600
        if stale and not (cur and cur.get("building")):
            for old in sorted((r for r, t in _theaters.items() if r != region and not t.get("building")), key=lambda r: _theaters[r]["at"])[:max(0, len(_theaters) + 1 - THEATERS_KEPT)]:
                del _theaters[old]
            _theaters[region] = dict(cur or {"at": 0, "items": [], "error": ""}, building=True)
            threading.Thread(target=_build_theaters, args=(region,), daemon=True).start()
        cur = dict(_theaters[region])
    return {"items": cur["items"], "building": cur["building"], "error": cur.get("error", ""), "enabled": True}


def tmdb_lookup(imdb):
    found = tmdb_get("/find/" + imdb, external_source="imdb_id").get("tv_results") or []
    if not found:
        return {"status": "", "next": "", "fetched": now()}
    d = tmdb_get("/tv/%s" % found[0]["id"])
    nxt = d.get("next_episode_to_air") or {}
    last = d.get("last_episode_to_air") or {}
    # 0.6.9: the latest aired episode of each season, kept across refreshes (see tmdb_refresh): the finale date of a
    # season that aired while Reviewarr was watching, for "Season finished, review already written"
    ends = {}
    if isinstance(last.get("season_number"), int) and isinstance(last.get("episode_number"), int) and _re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(last.get("air_date") or "")):
        ends[str(last["season_number"])] = {"date": last["air_date"], "ep": last["episode_number"]}
        if last.get("episode_type") == "finale":   # 0.9.9
            ends[str(last["season_number"])]["finale"] = True
    seasons = {str(s["season_number"]): s["episode_count"] for s in (d.get("seasons") or [])
               if isinstance(s, dict) and isinstance(s.get("season_number"), int) and isinstance(s.get("episode_count"), int)}
    return {"tmdb_id": found[0]["id"], "status": d.get("status", ""), "next": nxt.get("air_date") or "",
            "next_ep": {"season": nxt.get("season_number"), "episode": nxt.get("episode_number"), "name": nxt.get("name") or ""},
            "last_air": d.get("last_air_date") or "", "seasons": seasons, "ends": ends, "fetched": now()}


def season_airing(season):
    """0.6.5: True when TMDB says a season of the library still has episodes to come: its next episode belongs to
    that season, or the show is still on air and TMDB counts more episodes than the server has. Without TMDB
    data nothing is known and False is returned."""
    from .library import lib
    show = lib["items"].get(season.get("show_key") or "") or {}
    e = tmdb_cache["shows"].get(show.get("imdb") or "")
    n = season.get("season")
    if not e or not isinstance(n, int):
        return False
    if (e.get("next_ep") or {}).get("season") == n:
        return True
    total = (e.get("seasons") or {}).get(str(n))
    return bool(e.get("status") in ONGOING and isinstance(total, int) and total > (season.get("eps_total") or 0))


def tmdb_due(entry, at):
    if not entry:
        return True
    try:
        age = at - datetime.fromisoformat(entry["fetched"])
    except (KeyError, ValueError):
        return True
    return age > (timedelta(hours=24) if entry.get("status") in ONGOING or not entry.get("status") else timedelta(days=14))


def tmdb_refresh(limit=25, force=False):
    from .library import lib
    if not key() or not tmdb_lock.acquire(blocking=False):
        return 0
    done = 0
    try:
        at = datetime.now(timezone.utc)
        todo = [i["imdb"] for i in lib["items"].values() if i["level"] == "show" and i.get("imdb")
                and (force or tmdb_due(tmdb_cache["shows"].get(i["imdb"]), at))]
        for imdb in todo[:limit] if limit else todo:
            try:
                old = tmdb_cache["shows"].get(imdb) or {}
                e = tmdb_lookup(imdb)
                e["ends"] = dict(old.get("ends") or {}, **(e.get("ends") or {}))
                tmdb_cache["shows"][imdb] = e
                tmdb_cache["error"] = ""
                done += 1
            except urllib.error.HTTPError as e:
                tmdb_cache["error"] = "TMDB error %s" % e.code
                if e.code in (401, 403, 429):
                    break
            except (urllib.error.URLError, TimeoutError, ValueError, OSError) as e:
                tmdb_cache["error"] = safe_error(e, "Could not reach TMDB: ")
                break
        if done or tmdb_cache["error"]:
            tmdb_cache["last_run"] = now()
            write_json(TMDB_PATH, tmdb_cache)
            from .logs import log
            if tmdb_cache["error"]:
                log("app", tmdb_cache["error"], "warn", user="", ip="")
            elif done >= 10 or force:
                log("app", "TMDB: %d shows updated" % done, user="", ip="")
    finally:
        tmdb_lock.release()
    return done


def renew(item, season=None):
    """0.9.7 Refresh on a title page: what TMDB said about this title counts as old, so the page asks again (and keeps the old
    answer if TMDB is down); the state of a show is read now. True = done, False = no answer, None = nothing to ask."""
    if not key() or item.get("level") not in ("movie", "show"):
        return None
    movie, imdb = item["level"] == "movie", item.get("imdb") or ""
    tid = str(item.get("tmdb") or (tmdb_cache["shows"].get(imdb) or {}).get("tmdb_id") or "")
    if not tid.isdigit():
        return None
    if not movie and imdb and not item.get("external"):
        try:
            e = tmdb_lookup(imdb)
        except Exception:  # noqa: BLE001
            return False
        with tmdb_lock:
            e["ends"] = dict((tmdb_cache["shows"].get(imdb) or {}).get("ends") or {}, **(e.get("ends") or {}))
            tmdb_cache["shows"][imdb] = e
            write_json(TMDB_PATH, tmdb_cache)
    names = ["rel:%s", "movie:%s", "mvcast:%s", "cty:movie:%s"] if movie else ["tvinfo3:%s", "tvcast:%s", "cty:tv:%s", "next:%s"]
    if not movie and isinstance(season, int):
        names.append("tvseason:%%s:%d" % season)
    old = _time.time() - 60 * 86400   # past every age pages accept, still there as the last known answer
    with _meta_lock:
        d = _meta_load()
        for k in (n % tid for n in names):
            if k in d:
                d[k] = json.dumps(dict(json.loads(d[k]), at=old))
                _dirty["since"] = _dirty["since"] or _time.time()
    return True


def tmdb_air(i):
    e = tmdb_cache["shows"].get(i.get("imdb")) if i["level"] == "show" and i.get("imdb") else None
    if not e or not e.get("status"):
        return {"state": "", "next": ""}
    return {"state": "ongoing" if e["status"] in ONGOING else "ended", "next": e.get("next", "")}


def upcoming():
    from .library import lib, status_of, img_url
    today = datetime.now(timezone.utc).date()
    soon, waiting = [], []
    for i in lib["items"].values():
        e = tmdb_cache["shows"].get(i.get("imdb")) if i["level"] == "show" and i.get("imdb") else None
        if not e or e.get("status") not in ONGOING or status_of(i) == "unwatched":
            continue
        row = {"key": i["key"], "label": i["label"], "status": e["status"], "progress": status_of(i), "poster": img_url(i)}
        try:
            d = datetime.strptime(e.get("next", ""), "%Y-%m-%d").date()
        except ValueError:
            waiting.append(row)
            continue
        if d >= today:
            ep = e.get("next_ep") or {}
            soon.append(dict(row, next=e["next"], days=(d - today).days, season=ep.get("season"), episode=ep.get("episode"), name=ep.get("name", "")))
    soon.sort(key=lambda r: (r["next"], r["label"]))
    waiting.sort(key=lambda r: r["label"])
    return {"enabled": bool(key()), "upcoming": soon, "waiting": waiting, "cached": len(tmdb_cache["shows"]),
            "last_run": tmdb_cache["last_run"], "error": tmdb_cache["error"]}
