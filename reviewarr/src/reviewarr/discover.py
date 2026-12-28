"""0.8.6 Discover: rows of titles from outside the library, laid out as in Seerr, in Reviewarr's style.

- Movies and shows from TMDB (the admin's key); anime from AniList (public, no key), from Jikan (MyAnimeList) when
  AniList does not answer. Shows and movies that are Japanese animation are left to the Anime rows.
- The rows are the same for everyone and kept 3 hours in memory; what each poster shows (in the library, waiting in
  Radarr / Sonarr) is worked out at every request, so it is never stale.
- Only public data come in: titles, years, plots and picture paths. The pictures go through Reviewarr's own proxies
  (/api/tmdb-img, /api/mal-img), which accept only TMDB paths and MAL / AniList picture addresses.
"""
import datetime
import html
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import arr, mal, netguard, tmdb
from .colls import al_img, mal_img
from .library import lib

TTL = 3 * 3600
RETRY = 300   # a source that failed is asked again after 5 minutes, meanwhile the last good row is kept
STALE = 86400   # a row up to a day past its time is still shown once, while it is read again
_cache = {}
_refreshing = set()
_lock = threading.Lock()

KINDS = ("all", "movie", "show", "anime")

# Fixed cards, as in Seerr (TMDB company and network ids, AniList studio ids)
STUDIOS = [(41077, "A24"), (174, "Warner Bros. Pictures"), (33, "Universal Pictures"), (4, "Paramount"), (2, "Walt Disney Pictures"),
           (3, "Pixar"), (420, "Marvel Studios"), (10342, "Studio Ghibli"), (90733, "Neon"), (127929, "Searchlight Pictures"),
           (1632, "Lionsgate"), (5, "Columbia Pictures"), (521, "DreamWorks Animation"), (3172, "Blumhouse"), (923, "Legendary")]
NETWORKS = [(213, "Netflix"), (49, "HBO"), (2552, "Apple TV+"), (1024, "Prime Video"), (2739, "Disney+"), (453, "Hulu"),
            (4, "BBC One"), (88, "FX"), (174, "AMC"), (4330, "Paramount+"), (3353, "Peacock"), (67, "Showtime"), (19, "FOX"), (6, "NBC")]
AL_GENRES = ["Action", "Adventure", "Comedy", "Drama", "Fantasy", "Horror", "Mecha", "Music", "Mystery", "Psychological",
             "Romance", "Sci-Fi", "Slice of Life", "Sports", "Supernatural", "Thriller"]
AL_STUDIOS = [(569, "MAPPA"), (2, "Kyoto Animation"), (4, "Bones"), (858, "Wit Studio"), (43, "ufotable"), (11, "Madhouse"),
              (803, "Trigger"), (10, "Production I.G"), (1835, "CloverWorks"), (561, "A-1 Pictures"), (18, "Toei Animation"), (44, "Shaft")]

_POSTER = re.compile(r"/[A-Za-z0-9_\-]+\.(jpg|jpeg|png|webp)")
_TAGS = re.compile(r"<[^>]{0,200}>")
MAX_ROWS = 300   # lists kept in memory


def _cached(k, fetch, ttl=TTL):
    """The value kept under k, fetched again once older than ttl. A failure (exception or None) keeps the last good value."""
    with _lock:
        hit = _cache.get(k)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    if hit and hit[1] and time.time() - hit[0] < ttl + STALE:   # 0.8.19: yesterday's row at once, a fresh one behind it
        with _lock:
            busy = k in _refreshing
            _refreshing.add(k)
        if not busy:
            threading.Thread(target=_again, args=(k, fetch, ttl, hit), daemon=True, name="discover").start()
        return hit[1]
    return _read(k, fetch, ttl, hit)


def _again(k, fetch, ttl, hit):
    try:
        _read(k, fetch, ttl, hit)
    finally:
        with _lock:
            _refreshing.discard(k)


def _read(k, fetch, ttl, hit):
    try:
        val = fetch()
    except Exception:  # noqa: BLE001
        val = None
    if val is None:
        old = hit[1] if hit else []
        with _lock:
            _cache[k] = (time.time() - ttl + RETRY, old)
        return old
    with _lock:
        if len(_cache) >= MAX_ROWS and k not in _cache:   # rows per country, per page of a list...: the oldest half goes
            for old in sorted(_cache, key=lambda x: _cache[x][0])[:MAX_ROWS // 2]:
                _cache.pop(old, None)
        _cache[k] = (time.time(), val)
    return val


def clear():
    with _lock:
        _cache.clear()


# ---------------------------------------------------------------- TMDB
def _is_anime(r):
    return (r.get("original_language") == "ja" or "JP" in (r.get("origin_country") or [])) and 16 in (r.get("genre_ids") or [])


def _tm(r, kind):
    when = (r.get("release_date") if kind == "movie" else r.get("first_air_date")) or ""
    p = r.get("poster_path") or ""
    return {"src": "tmdb", "kind": kind, "tmdb": int(r["id"]), "title": str(r.get("title") or r.get("name") or "")[:200],
            "year": str(when)[:4] if re.match(r"\d{4}", str(when)) else "", "plot": str(r.get("overview") or "")[:700],
            "poster": p if _POSTER.fullmatch(p) else ""}


def _tmdb_rows(path, kind, **params):
    """One TMDB list as poster items (Japanese animation left out, it has its own rows). None when TMDB failed.
    0.8.7: two pages (40 titles), so that a row still has 20 posters when "Hide what is in my library" is on."""
    res = []
    for page in (1, 2):
        try:
            res += tmdb.tmdb_get(path, language="en-US", include_adult="false", page=page, **params).get("results") or []
        except Exception:  # noqa: BLE001 - the second page is a bonus: page 1 failing still fails the row
            if page == 1:
                raise
    out, seen = [], set()
    for r in res:
        if not isinstance(r, dict) or not isinstance(r.get("id"), int) or _is_anime(r):
            continue
        k = kind if kind != "mixed" else {"movie": "movie", "tv": "show"}.get(r.get("media_type"))
        if k and (k, r["id"]) not in seen:   # a title that moved up between the two pages comes once
            seen.add((k, r["id"]))
            out.append(_tm(r, k))
    return out


def _genres(kind):
    """TMDB genres of movies or shows: [{id, name}] (kept a week)."""
    def fetch():
        g = tmdb.tmdb_get("/genre/%s/list" % ("movie" if kind == "movie" else "tv"), language="en-US").get("genres") or []
        return [{"id": int(x["id"]), "name": str(x["name"])[:60]} for x in g if isinstance(x.get("id"), int) and x.get("name")] or None
    return _cached("genres:" + kind, fetch, 7 * 86400)


def _dates(days=90):
    t = datetime.date.today()
    return t.isoformat(), (t + datetime.timedelta(days=days)).isoformat()


def _movie_rows(region):
    start, end = _dates()
    up = dict(sort_by="popularity.desc", with_release_type="2|3")
    if region:
        up.update(region=region, **{"release_date.gte": start, "release_date.lte": end})
    else:
        up.update(**{"primary_release_date.gte": start, "primary_release_date.lte": end})
    return {
        "trending": lambda: _tmdb_rows("/trending/movie/week", "movie"),
        "popular": lambda: _tmdb_rows("/movie/popular", "movie", **({"region": region} if region else {})),
        "upcoming": lambda: _tmdb_rows("/discover/movie", "movie", **up),
    }


def _show_rows():
    start, end = _dates()
    return {
        "trending": lambda: _tmdb_rows("/trending/tv/week", "show"),
        "popular": lambda: _tmdb_rows("/discover/tv", "show", sort_by="popularity.desc", without_genres="10763,10767"),   # no news, no talk shows
        "upcoming": lambda: _tmdb_rows("/discover/tv", "show", sort_by="popularity.desc", without_genres="10763,10767",
                                       **{"first_air_date.gte": start, "first_air_date.lte": end}),
    }


# ---------------------------------------------------------------- AniList, Jikan
def season_of(day=None):
    """The anime season of a day and the next one, as MyAnimeList and AniList list them: Winter starts in January, Spring in
    April, Summer in July, Fall in October. It follows the calendar by itself."""
    d = day or datetime.date.today()
    names = ["WINTER", "SPRING", "SUMMER", "FALL"]
    n, year = (d.month - 1) // 3, d.year
    nxt, nyear = (n + 1) % 4, year + (1 if n == 3 else 0)
    return (names[n], year), (names[nxt], nyear)


_AL_FIELDS = "id idMal format title { romaji english } startDate { year } seasonYear description(asHtml: false) coverImage { large }"
_AL_QUERY = ("query ($s: MediaSeason, $y: Int, $ns: MediaSeason, $ny: Int) {"
             " trending: Page(perPage: 24) { media(type: ANIME, sort: TRENDING_DESC, isAdult: false) { %(f)s } }"
             " season: Page(perPage: 24) { media(type: ANIME, season: $s, seasonYear: $y, sort: POPULARITY_DESC, isAdult: false) { %(f)s } }"
             " next: Page(perPage: 24) { media(type: ANIME, season: $ns, seasonYear: $ny, sort: POPULARITY_DESC, isAdult: false) { %(f)s } }"
             " popular: Page(perPage: 24) { media(type: ANIME, sort: POPULARITY_DESC, isAdult: false) { %(f)s } } }") % {"f": _AL_FIELDS}


def _plain(s, n=700):
    return html.unescape(_TAGS.sub("", str(s or ""))).replace("\r", "").strip()[:n]


def _al(m):
    if not isinstance(m, dict) or not isinstance(m.get("idMal"), int):
        return None   # the title page of an anime is its MyAnimeList entry
    t = m.get("title") or {}
    y = (m.get("startDate") or {}).get("year") or m.get("seasonYear")
    return {"src": "anilist", "kind": "anime", "mal": m["idMal"], "format": str(m.get("format") or "")[:12],
            "title": str(t.get("english") or t.get("romaji") or "")[:200], "year": str(y) if isinstance(y, int) else "",
            "plot": _plain(m.get("description")), "poster": al_img((m.get("coverImage") or {}).get("large") or "")}


def _jk(m):
    if not isinstance(m, dict) or not isinstance(m.get("mal_id"), int):
        return None
    y = m.get("year") or (((m.get("aired") or {}).get("prop") or {}).get("from") or {}).get("year")
    return {"src": "jikan", "kind": "anime", "mal": m["mal_id"], "format": str(m.get("type") or "")[:12],
            "title": str(m.get("title_english") or m.get("title") or "")[:200], "year": str(y) if isinstance(y, int) else "",
            "plot": _plain(m.get("synopsis")), "poster": mal_img(((m.get("images") or {}).get("jpg") or {}).get("large_image_url") or "")}


def _anime_rows():
    """{trending, season, next, popular}: one AniList query for the four rows; Jikan row by row when AniList fails."""
    (s, y), (ns, ny) = season_of()

    def fetch():
        try:
            d = mal.anilist(_AL_QUERY, {"s": s, "y": y, "ns": ns, "ny": ny})
            out = {k: [x for x in map(_al, ((d.get(k) or {}).get("media") or [])) if x] for k in ("trending", "season", "next", "popular")}
            if any(out.values()):
                return out
        except Exception:  # noqa: BLE001
            pass
        out = {}
        for k, (path, params) in {"trending": ("/top/anime", {"filter": "airing"}), "season": ("/seasons/now", {}),
                                  "next": ("/seasons/upcoming", {}), "popular": ("/top/anime", {"filter": "bypopularity"})}.items():
            try:
                out[k] = [x for x in map(_jk, mal._jikan(path, sfw="true", limit=24).get("data") or []) if x]
            except Exception:  # noqa: BLE001
                out[k] = []
        return out if any(out.values()) else None
    return _cached("anime:%s:%d" % (s, y), fetch), (s, y), (ns, ny)   # 0.9.7: a new season never shows the titles of the old one


# ---------------------------------------------------------------- what each poster shows
def _have():
    """What is already here: library items by (kind, TMDB id) and by MAL id; Radarr and Sonarr ids."""
    by_tmdb, by_mal = {}, {}
    items = lib["items"]
    for i in items.values():
        if i["level"] in ("movie", "show") and i.get("tmdb"):
            by_tmdb.setdefault(("movie" if i["level"] == "movie" else "show", str(i["tmdb"])), i["key"])
    try:
        for k, m in mal.matches().items():
            if m.get("mal") and k in items:
                by_mal.setdefault(int(m["mal"]), items[k].get("show_key") or k)
    except Exception:  # noqa: BLE001
        pass
    netguard.waits()
    with ThreadPoolExecutor(max_workers=2) as pool:
        radarr = pool.submit(arr.radarr_tmdb_ids)
        sonarr = pool.submit(arr._series_ids)
        radarr, sonarr = radarr.result(), sonarr.result()
    try:   # 0.8.7: requested (waiting) and downloading titles
        from .reqs import marks
        req = marks()
    except Exception:  # noqa: BLE001
        req = {}
    return {"req": req, "tmdb": by_tmdb, "mal": by_mal, "radarr": {str(x) for x in radarr},
            "sonarr_tmdb": {str(m) for _, m in sonarr if m}, "sonarr_tvdb": {str(t) for t, _ in sonarr if t},
            "mal2tvdb": mal._ids.get("mal2tvdb") or {}}


def decorate(it, have):
    """A poster item for the page: its link, picture and mark ("lib" in the library, "wait" in Radarr / Sonarr,
    0.8.7: "req" requested, "dl" downloading)."""
    d = {k: it[k] for k in ("kind", "title", "year", "plot") if k in it}
    if it["kind"] == "anime":
        d["mal"] = it["mal"]
        key = have["mal"].get(it["mal"])
        tvdb = have["mal2tvdb"].get(it["mal"])
        waiting = bool(tvdb) and str(tvdb) in have["sonarr_tvdb"]
        d["poster"] = it.get("poster") or ""
        d["link"] = "#/title/" + key if key else "#/title/mal:%d" % it["mal"]
    else:
        d["tmdb"] = it["tmdb"]
        key = have["tmdb"].get((it["kind"], str(it["tmdb"])))
        waiting = str(it["tmdb"]) in (have["radarr"] if it["kind"] == "movie" else have["sonarr_tmdb"])
        d["poster"] = "/api/tmdb-img?p=" + it["poster"] if it.get("poster") else ""
        d["link"] = "#/title/" + key if key else "#/title/tmdb:%s:%d" % ("movie" if it["kind"] == "movie" else "tv", it["tmdb"])
    d["mark"] = "lib" if key else "wait" if waiting else ""
    if not key:   # 0.8.7: a request: "req" while it waits, "dl" while Radarr / Sonarr download it
        rm = (have.get("req") or {}).get((it["kind"], it["mal"] if it["kind"] == "anime" else it["tmdb"]))
        if rm in ("req", "dl"):
            d["mark"] = rm
    return d


def _mix(a, b, every=3):
    """a with one item of b after every `every` - 1 of a (the Trending row of All: TMDB with some anime)."""
    out, b = [], list(b)
    for n, x in enumerate(a, 1):
        out.append(x)
        if n % (every - 1) == 0 and b:
            out.append(b.pop(0))
    return out


_SEASON = {"WINTER": "Winter", "SPRING": "Spring", "SUMMER": "Summer", "FALL": "Fall"}


def page(kind, region=""):
    """The rows of the Discover page for one choice of the big switch (all, movie, show, anime)."""
    if kind not in KINDS:
        raise ValueError("unknown kind")
    has_key = bool(tmdb.key())
    region = region if re.fullmatch(r"[A-Z]{2}", region or "") else ""
    jobs = {}
    if has_key and kind in ("all", "movie"):
        for k, f in _movie_rows(region).items():
            jobs["movie:" + k] = ("movie:%s:%s" % (k, region if k != "trending" else ""), f)
        jobs["movie:genres"] = (None, lambda: _genres("movie"))
    if has_key and kind in ("all", "show"):
        for k, f in _show_rows().items():
            jobs["show:" + k] = ("show:" + k, f)
        jobs["show:genres"] = (None, lambda: _genres("show"))
    if has_key and kind == "all":
        jobs["all:trending"] = ("all:trending", lambda: _tmdb_rows("/trending/all/week", "mixed"))
    if kind in ("all", "anime"):
        jobs["anime"] = (None, _anime_rows)
    jobs["have"] = (None, _have)
    netguard.waits()
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = {n: pool.submit(f if ck is None else (lambda ck=ck, f=f: _cached(ck, f))) for n, (ck, f) in jobs.items()}
        got = {n: fu.result() for n, fu in futs.items()}
    have = got.pop("have")
    anime, (s, y), (ns, ny) = got.pop("anime", ({}, ("", 0), ("", 0)))
    anime = anime or {}

    def posters(rid, title, items, note="", more=None):
        return {"id": rid, "type": "posters", "title": title, "note": note, "more": more or rid,
                "items": [decorate(i, have) for i in (items or [])][:40]}

    def tiles(rid, title, kind_, items):
        return {"id": rid, "type": "tiles", "title": title, "kind": kind_, "items": items or []}

    rows = []
    if kind == "all":
        rows.append(posters("trending", "Trending", _mix(got.get("all:trending") or [], anime.get("trending") or []), "this week"))
    if kind == "movie":
        rows.append(posters("movie:trending", "Trending movies", got.get("movie:trending"), "this week"))
    if kind in ("all", "movie"):
        rows += [posters("movie:popular", "Popular movies", got.get("movie:popular")),
                 tiles("movie:genres", "Movie genres", "genre", got.get("movie:genres")),
                 posters("movie:upcoming", "Upcoming movies", got.get("movie:upcoming"), "in " + region if region else ""),
                 tiles("movie:studios", "Studios", "studio", [{"id": i, "name": n} for i, n in STUDIOS])]
    if kind == "show":
        rows.append(posters("show:trending", "Trending shows", got.get("show:trending"), "this week"))
    if kind in ("all", "show"):
        rows += [posters("show:popular", "Popular shows", got.get("show:popular")),
                 tiles("show:genres", "Show genres", "genre", got.get("show:genres")),
                 posters("show:upcoming", "Upcoming shows", got.get("show:upcoming"), "first episode in the next 3 months"),
                 tiles("show:networks", "Networks", "network", [{"id": i, "name": n} for i, n in NETWORKS])]
    if kind == "anime":
        rows.append(posters("anime:trending", "Trending anime", anime.get("trending")))
    if kind in ("all", "anime"):
        rows += [posters("anime:season", "Anime this season", anime.get("season"), "%s %s" % (_SEASON.get(s, ""), y)),
                 posters("anime:popular", "Popular anime", anime.get("popular")),
                 posters("anime:next", "Next season", anime.get("next"), "%s %s" % (_SEASON.get(ns, ""), ny)),
                 tiles("anime:genres", "Anime genres", "genre", [{"id": g, "name": g} for g in AL_GENRES]),
                 tiles("anime:studios", "Anime studios", "studio", [{"id": i, "name": n} for i, n in AL_STUDIOS])]
    rows = [r for r in rows if r["items"] and (has_key or r["id"].startswith("anime"))]   # no TMDB key: no studio / network cards either
    return {"ok": True, "kind": kind, "tmdb": has_key, "region": region, "rows": rows}
