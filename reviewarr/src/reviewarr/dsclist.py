"""0.8.6 Discover, delivery 5: the full lists behind "See all ›" and the genre / studio / network
cards, an endless grid with sort and filters on TMDB data (AniList for anime), the user's saved filter sets, the TMDB
keyword search, and the "For you" row (TMDB recommendations of the titles the user rated highest).

Every parameter is checked here (whole numbers in a range, two-letter codes, known names), so only clean values reach
TMDB / AniList; pages are kept one hour in a bounded memory cache (the same filters asked twice are one request)."""
import datetime
import re
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from . import discover, mal, netguard, tmdb

LIST_KINDS = ("movie", "show", "anime", "all")
SORTS = ("popularity", "date", "rating", "title")
SOURCES = ("discover", "trending", "popular", "upcoming", "season", "next", "foryou", "search")   # search: 0.8.8, from Ctrl+K
TTL, MAX_CACHE = 3600, 400
_cache = OrderedDict()
_lock = threading.Lock()
_CODE2 = re.compile(r"[a-z]{2}")
_CERT = re.compile(r"[A-Za-z0-9+\-]{1,8}")


def _get(k, fetch, ttl=TTL):
    with _lock:
        hit = _cache.get(k)
        if hit and time.time() - hit[0] < ttl:
            _cache.move_to_end(k)
            return hit[1]
    val = fetch()
    with _lock:
        _cache[k] = (time.time(), val)
        while len(_cache) > MAX_CACHE:
            _cache.popitem(last=False)
    return val


def clear():
    with _lock:
        _cache.clear()


# ---------------------------------------------------------------- the filters
def _int(v, lo, hi):
    s = str(v or "").strip()
    if not re.fullmatch(r"\d{1,6}", s):
        return None
    n = int(s)
    return n if lo <= n <= hi else None


def _ids(v, n=5):
    out = []
    for x in str(v or "").split(","):
        i = _int(x, 1, 10 ** 9)
        if i is not None and i not in out:
            out.append(i)
    return out[:n]


def clean(args, kind):
    """The filters of a request, checked; unknown or wrong values are dropped (never sent)."""
    year = datetime.date.today().year + 3
    f = {"src": args.get("src") if args.get("src") in SOURCES else "discover",
         "sort": args.get("sort") if args.get("sort") in SORTS else "popularity"}
    if f["src"] == "search":   # 0.8.8: words typed in the global search (only sent to TMDB / AniList as a query value)
        q = " ".join(str(args.get("q") or "").split())[:100]
        if len(q) < 2:
            f["src"] = "discover"
        else:
            f["q"] = q
            return f
    for k, lo, hi in (("year_from", 1900, year), ("year_to", 1900, year), ("rt_min", 0, 600), ("rt_max", 0, 600), ("rating", 1, 9)):
        v = _int(args.get(k), lo, hi)
        if v is not None:
            f[k] = v
    if kind == "anime":
        g = [x for x in str(args.get("genre") or "").split(",") if x in discover.AL_GENRES][:3]
        if g:
            f["genre"] = g
        st = _int(args.get("studio"), 1, 10 ** 7)
        if st:
            f["studio"] = st
        return f
    g = _ids(args.get("genre"), 3)
    if g:
        f["genre"] = g
    lang = str(args.get("lang") or "")
    if _CODE2.fullmatch(lang):
        f["lang"] = lang
    country = str(args.get("country") or "")
    if re.fullmatch(r"[A-Z]{2}", country):
        f["country"] = country
    for k in ("keywords", "provider"):
        v = _ids(args.get(k))
        if v:
            f[k] = v
    if kind == "movie":
        cert = str(args.get("cert") or "")
        if _CERT.fullmatch(cert):
            f["cert"] = cert
        c = _int(args.get("company"), 1, 10 ** 7)
        if c:
            f["company"] = c
    if kind == "show":
        n = _int(args.get("network"), 1, 10 ** 7)
        if n:
            f["network"] = n
    return f


def as_query(f):
    """The filters as a query string (saved filter sets keep exactly this)."""
    parts = []
    for k, v in sorted(f.items()):
        if v in (None, "", []):
            continue
        parts.append("%s=%s" % (k, ",".join(str(x) for x in v) if isinstance(v, list) else v))
    return "&".join(parts)


# ---------------------------------------------------------------- TMDB
_TMDB_SORT = {"movie": {"popularity": "popularity.desc", "date": "primary_release_date.desc", "rating": "vote_average.desc", "title": "original_title.asc"},
              "show": {"popularity": "popularity.desc", "date": "first_air_date.desc", "rating": "vote_average.desc", "title": "name.asc"}}


def _tmdb_params(kind, f, wregion):
    p = {"sort_by": _TMDB_SORT[kind][f["sort"]], "include_adult": "false"}
    d = "primary_release_date" if kind == "movie" else "first_air_date"
    if f["sort"] == "rating":
        p["vote_count.gte"] = 200   # a 10 from three votes is not a top title
    if f["sort"] == "date":
        p[d + ".lte"] = (datetime.date.today() + datetime.timedelta(days=365)).isoformat()
    if f.get("year_from"):
        p[d + ".gte"] = "%d-01-01" % f["year_from"]
    if f.get("year_to"):
        p[d + ".lte"] = "%d-12-31" % f["year_to"]
    if f.get("rt_min") is not None:
        p["with_runtime.gte"] = f["rt_min"]
    if f.get("rt_max"):
        p["with_runtime.lte"] = f["rt_max"]
    if f.get("rating"):
        p["vote_average.gte"] = f["rating"]
        p.setdefault("vote_count.gte", 50)
    if f.get("genre"):
        p["with_genres"] = ",".join(map(str, f["genre"]))
    if f.get("lang"):
        p["with_original_language"] = f["lang"]
    if f.get("country"):
        p["with_origin_country"] = f["country"]
    if f.get("keywords"):
        p["with_keywords"] = "|".join(map(str, f["keywords"]))
    if f.get("provider") and wregion:
        p["with_watch_providers"] = "|".join(map(str, f["provider"]))
        p["watch_region"] = wregion
    if f.get("cert"):
        p["certification_country"], p["certification"] = "US", f["cert"]
    if f.get("company"):
        p["with_companies"] = str(f["company"])
    if f.get("network"):
        p["with_networks"] = str(f["network"])
    if kind == "show":
        p.setdefault("without_genres", "10763,10767")   # no news, no talk shows (as the rows)
    return p


def _tmdb_page(path, kind, page, keep_anime=False, **params):
    """One page of a TMDB list: (items, pages, total). Japanese animation stays in the Anime lists (except in a search
    of all titles)."""
    def fetch():
        d = tmdb.tmdb_get(path, language="en-US", page=page, **params)
        out = []
        for r in d.get("results") or []:
            if not isinstance(r, dict) or not isinstance(r.get("id"), int) or (discover._is_anime(r) and not keep_anime):
                continue
            k = kind if kind != "mixed" else {"movie": "movie", "tv": "show"}.get(r.get("media_type"))
            if k:
                out.append(discover._tm(r, k))
        pages = d.get("total_pages") if isinstance(d.get("total_pages"), int) else 1
        total = d.get("total_results") if isinstance(d.get("total_results"), int) else len(out)
        return out, min(max(pages, 1), 500), total
    return _get("tmdb:%s:%s:%d:%s:%s" % (path, kind, page, keep_anime, sorted(params.items())), fetch)


def _tmdb_list(kind, f, page, region, wregion):
    if f["src"] == "search":
        path = {"movie": "/search/movie", "show": "/search/tv", "all": "/search/multi"}[kind]
        return _tmdb_page(path, "mixed" if kind == "all" else kind, page, keep_anime=kind == "all", query=f["q"], include_adult="false")
    if f["src"] == "trending":
        return _tmdb_page("/trending/%s/week" % {"movie": "movie", "show": "tv", "all": "all"}[kind], "mixed" if kind == "all" else kind, page)
    if kind == "all":
        raise ValueError("unknown list")
    if f["src"] == "popular" and kind == "movie":
        return _tmdb_page("/movie/popular", "movie", page, **({"region": region} if region else {}))
    p = _tmdb_params(kind, f, wregion)
    if f["src"] == "upcoming":
        start, end = discover._dates()
        if kind == "movie":
            p.update(with_release_type="2|3", sort_by="popularity.desc")
            if region:
                p.update(region=region, **{"release_date.gte": start, "release_date.lte": end})
            else:
                p.update(**{"primary_release_date.gte": start, "primary_release_date.lte": end})
        else:
            p.update(sort_by="popularity.desc", **{"first_air_date.gte": start, "first_air_date.lte": end})
    return _tmdb_page("/discover/%s" % ("movie" if kind == "movie" else "tv"), kind, page, **p)


# ---------------------------------------------------------------- AniList
_AL_SORT = {"popularity": "POPULARITY_DESC", "date": "START_DATE_DESC", "rating": "SCORE_DESC", "title": "TITLE_ROMAJI"}
_AL_PAGE = ("query ($p: Int, $sort: [MediaSort], $g: [String], $from: FuzzyDateInt, $to: FuzzyDateInt, $score: Int, $dmin: Int, "
            "$dmax: Int, $season: MediaSeason, $sy: Int) { Page(page: $p, perPage: 40) { pageInfo { lastPage total } "
            "media(type: ANIME, isAdult: false, sort: $sort, genre_in: $g, startDate_greater: $from, startDate_lesser: $to, "
            "averageScore_greater: $score, duration_greater: $dmin, duration_lesser: $dmax, season: $season, seasonYear: $sy) { %s } } }") % discover._AL_FIELDS
_AL_STUDIO = ("query ($id: Int, $p: Int, $sort: [MediaSort]) { Studio(id: $id) { media(page: $p, perPage: 40, sort: $sort, isMain: true) { "
              "pageInfo { lastPage total } nodes { %s } } } }") % discover._AL_FIELDS


_AL_SEARCH = ("query ($p: Int, $q: String) { Page(page: $p, perPage: 40) { pageInfo { lastPage total } "
              "media(type: ANIME, isAdult: false, search: $q, sort: [SEARCH_MATCH, POPULARITY_DESC]) { %s } } }") % discover._AL_FIELDS


def _anime_search(q, page):
    def fetch():
        d = (mal.anilist(_AL_SEARCH, {"p": page, "q": q}) or {}).get("Page") or {}
        info = d.get("pageInfo") or {}
        items = [x for x in map(discover._al, d.get("media") or []) if x]
        last = info.get("lastPage") if isinstance(info.get("lastPage"), int) else 1
        return items, min(max(last, 1), 500), info.get("total") if isinstance(info.get("total"), int) else len(items)
    return _get("al-search:%d:%s" % (page, q), fetch)


def _anime_list(f, page):
    if f["src"] == "search":
        return _anime_search(f["q"], page)
    sort = ["TRENDING_DESC"] if f["src"] == "trending" else [_AL_SORT[f["sort"]]]
    v = {"p": page, "sort": sort}
    if f["src"] in ("season", "next"):
        now, nxt = discover.season_of()
        v["season"], v["sy"] = now if f["src"] == "season" else nxt
        v["sort"] = ["POPULARITY_DESC"]
    if f.get("genre"):
        v["g"] = f["genre"]
    if f.get("year_from"):
        v["from"] = f["year_from"] * 10000
    if f.get("year_to"):
        v["to"] = (f["year_to"] + 1) * 10000
    elif f["sort"] == "date" and f["src"] == "discover":   # newest first, but not entries announced years ahead (as TMDB)
        d = datetime.date.today() + datetime.timedelta(days=365)
        v["to"] = d.year * 10000 + d.month * 100 + d.day
    if f.get("rating"):
        v["score"] = f["rating"] * 10
    if f.get("rt_min"):
        v["dmin"] = f["rt_min"]
    if f.get("rt_max"):
        v["dmax"] = f["rt_max"]

    def fetch():
        if f.get("studio") and f["src"] == "discover":
            d = ((mal.anilist(_AL_STUDIO, {"id": f["studio"], "p": page, "sort": v["sort"]}) or {}).get("Studio") or {}).get("media") or {}
            media = d.get("nodes") or []
        else:
            d = (mal.anilist(_AL_PAGE, v) or {}).get("Page") or {}
            media = d.get("media") or []
        info = d.get("pageInfo") or {}
        items = [x for x in map(discover._al, media) if x]
        last = info.get("lastPage") if isinstance(info.get("lastPage"), int) else 1
        return items, min(max(last, 1), 500), info.get("total") if isinstance(info.get("total"), int) else len(items)
    return _get("al:%s:%s" % (page, sorted((k, str(x)) for k, x in v.items()) + [("studio", f.get("studio"))]), fetch)


# ---------------------------------------------------------------- the grid
def title_of(kind, f):
    """The page's heading: the row it came from, or the genre / studio / network it shows."""
    names = {"movie": "movies", "show": "shows", "anime": "anime", "all": "titles"}[kind]
    src = {"trending": "Trending", "popular": "Popular", "upcoming": "Upcoming", "season": "This season's", "next": "Next season's",
           "foryou": "For you"}.get(f["src"])
    if src == "For you":
        return "For you"
    if f["src"] == "search":
        return "Results for “%s”" % f["q"]
    if src:
        return "%s %s" % (src, names)
    if f.get("studio"):
        return dict(discover.AL_STUDIOS).get(f["studio"], "Studio") + " anime"
    if f.get("company"):
        return dict(discover.STUDIOS).get(f["company"], "Studio") + " movies"
    if f.get("network"):
        return dict(discover.NETWORKS).get(f["network"], "Network") + " shows"
    if f.get("genre") and len(f["genre"]) == 1:
        g = f["genre"][0]
        name = g if kind == "anime" else next((x["name"] for x in discover._genres(kind) or [] if x["id"] == g), "")
        if name:
            return "%s %s" % (name, names)
    return names[:1].upper() + names[1:]


def grid(kind, f, page, region="", wregion=""):
    """(items, pages, total) of one page; raises when the source does not answer."""
    if kind == "anime":
        return _anime_list(f, page)
    if not tmdb.key():
        return [], 1, 0
    return _tmdb_list(kind, f, page, region, wregion)


# ---------------------------------------------------------------- For you
_fy = OrderedDict()
FY_TTL = 6 * 3600
FY_FIRST = 6   # 0.8.7: the first answer uses the best 6 movies / shows; the rest (12, anime included) comes in the background
_fy_busy = set()
_AL_RECS = ("query ($id: Int) { Media(idMal: $id, type: ANIME) { recommendations(sort: RATING_DESC, perPage: 20) { nodes { "
            "mediaRecommendation { %s } } } } }") % discover._AL_FIELDS


def seeds(who, n=12):
    """The titles the user rated highest (8 or more), newest first: [(kind, id, rating)]: ("movie" / "show", TMDB id)
    or, for an anime TMDB does not know (0.8.7), ("anime", MyAnimeList id)."""
    from . import mal
    from .db import review_rows
    from .library import find
    out = []
    rows = sorted((r for r in review_rows(who) if r["rating"] is not None and r["rating"] >= 8 and r["level"] in ("movie", "show")),
                  key=lambda r: (r["rating"], r["updated"] or ""), reverse=True)
    for r in rows:
        i = find(r["plex_key"], r["ref"])
        if not i or i["level"] not in ("movie", "show"):
            continue
        tid = str(i.get("tmdb") or "")
        if tid.isdigit():
            k = ("movie" if i["level"] == "movie" else "show", int(tid), r["rating"])
        elif i.get("anime") and mal.mal_of(i):
            k = ("anime", int(mal.mal_of(i)), r["rating"])
        else:
            continue
        if k[:2] not in [x[:2] for x in out]:
            out.append(k)
        if len(out) >= n:
            break
    return out


def _recs(s):
    """(seed, [poster items]) of one seed: TMDB's recommendations, AniList's for an anime."""
    kind, tid, _ = s
    try:
        if kind == "anime":
            d = mal.anilist(_AL_RECS, {"id": tid}) or {}
            nodes = (((d.get("Media") or {}).get("recommendations") or {}).get("nodes") or [])[:20]
            return s, [x for x in (discover._al((n or {}).get("mediaRecommendation")) for n in nodes) if x]
        res = tmdb.tmdb_get("/%s/%d/recommendations" % ("movie" if kind == "movie" else "tv", tid), language="en-US").get("results") or []
        return s, [discover._tm(r, kind) for r in res[:20] if isinstance(r, dict) and isinstance(r.get("id"), int)]
    except Exception:  # noqa: BLE001
        return s, []


def _rank(picks):
    score, seen = {}, {}
    mine = {(x[0], x[1]) for x in picks}
    netguard.waits()
    with ThreadPoolExecutor(max_workers=4) as pool:
        for (kind, tid, rating), items in pool.map(_recs, picks):
            for n, it in enumerate(items):
                key = (it["kind"], it.get("mal") if it["kind"] == "anime" else it.get("tmdb"))
                if key in mine:
                    continue
                score[key] = score.get(key, 0) + rating * (1 - n / 40)
                seen.setdefault(key, it)
    return [seen[x] for x in sorted(score, key=lambda x: -score[x])][:40]


def _put(k, out, full):
    with _lock:
        _fy[k] = (time.time(), out, full)
        _fy.move_to_end(k)
        while len(_fy) > 200:
            _fy.popitem(last=False)


def _full(who, k):
    try:
        _put(k, _rank(seeds(who)), True)
    except Exception:  # noqa: BLE001  the quick answer stays
        pass
    finally:
        with _lock:
            _fy_busy.discard(k)


def for_you(who):
    """Up to 40 titles: the recommendations of the user's best rated titles (TMDB; AniList for anime), the most
    recommended first (each one weighted by the rating that brought it); what is already in the library is left out
    by the caller's marks. 0.8.7: the first answer is quick (6 movies / shows), the whole one follows in the
    background and replaces it."""
    if not tmdb.key() or not who:
        return []
    k = who.lower()
    with _lock:
        hit = _fy.get(k)
    if hit and time.time() - hit[0] < FY_TTL:
        if not hit[2]:
            _background(who, k)
        return hit[1]
    picks = seeds(who)
    quick = [p for p in picks if p[0] != "anime"][:FY_FIRST]
    out = _rank(quick)
    _put(k, out, len(quick) == len(picks))
    if len(quick) < len(picks):
        _background(who, k)
    return out


def _background(who, k):
    with _lock:
        if k in _fy_busy:
            return
        _fy_busy.add(k)
    threading.Thread(target=_full, args=(who, k), daemon=True).start()


def forget(who):
    """A new or changed rating: For you is worked out again the next time (0.8.7: called when a review is saved)."""
    with _lock:
        _fy.pop((who or "").lower(), None)


def forget_all():
    with _lock:
        _fy.clear()


# ---------------------------------------------------------------- keyword search
def keywords(q):
    q = re.sub(r"\s+", " ", str(q or "")).strip()[:60]
    if len(q) < 2 or not tmdb.key():
        return []

    def fetch():
        d = tmdb.tmdb_get("/search/keyword", query=q, page=1)
        return [{"id": r["id"], "name": str(r.get("name") or "")[:60]} for r in d.get("results") or []
                if isinstance(r, dict) and isinstance(r.get("id"), int) and r.get("name")][:10]
    return _get("kw:" + q.lower(), fetch, 86400)


# ---------------------------------------------------------------- saved filter sets (per user, in their prefs)
MAX_SETS = 20


def sets_of(prefs):
    return [s for s in prefs.get("dsc_sets") or [] if isinstance(s, dict)][:MAX_SETS]


def save_set(prefs, name, kind, args):
    """Adds or replaces a saved filter set (by name). Returns the new list, or None when it is full."""
    name = re.sub(r"\s+", " ", str(name or "")).strip()[:40]
    if not name or kind not in ("movie", "show", "anime"):
        raise ValueError("name")
    f = clean(args, kind)
    f.pop("src", None)
    item = {"name": name, "kind": kind, "q": as_query(dict(f, src="discover"))[:600]}
    cur = [s for s in sets_of(prefs) if s.get("name", "").lower() != name.lower()]
    if len(cur) >= MAX_SETS:
        return None
    return cur + [item]
