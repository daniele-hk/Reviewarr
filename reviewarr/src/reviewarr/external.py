"""0.8.6 Title pages for shows and anime that are not in the library, opened from Discover.
Like library.external_item() for movies, each record has the shape of a library item, so the title page, the review,
the draft and the notes work the same way; nothing is ever marked watched, and nothing is written anywhere.

Keys (digits only, bounded):
- tmdb:tv:<id>, tmdb:tv:<id>:s<n>, tmdb:tv:<id>:s<n>e<m>: a show, one of its seasons, one episode (TMDB);
- mal:<id>: a MyAnimeList entry (MAL / Jikan for the page), with TMDB artwork and episodes when the Kometa table
  (mal2tvdb) and TMDB /find know the show; an anime movie may borrow its TMDB movie.
When the title is in the library (by TMDB / TVDB / IMDb id, or a MAL match), the library item is used instead.
The refs follow the library's (show IMDb id, then :s<n> and :s<n>e<m>), so a review written here stays with the title
once it reaches the library."""
import re
import threading
import time

from .logs import log

TV_RE = re.compile(r"tmdb:tv:(\d{1,10})(?::s(\d{1,3})(?:e(\d{1,4}))?)?")
MAL_RE = re.compile(r"mal:(\d{1,9})")
# AniList describes a MAL entry when MAL / Jikan does not answer (Jikan can be down for hours): remembered one hour,
# so the page does not wait for MAL's timeout again at every visit
_AL_ONE = ("query ($m: Int) { Media(idMal: $m, type: ANIME) { format title { romaji english } startDate { year month day } "
           "episodes duration description(asHtml: false) genres coverImage { large } } }")
_AL_TYPES = {"TV": "TV", "TV_SHORT": "TV", "MOVIE": "Movie", "OVA": "OVA", "ONA": "ONA", "SPECIAL": "Special", "MUSIC": "Music"}
_al_seen = {}
_al_lock = threading.Lock()


def _items():
    from .library import lib
    return lib["items"]


def _label(title, year):
    return "%s (%s)" % (title, year) if year else title


def _lib_show(tid="", tvdb="", imdb=""):
    for i in _items().values():
        if i["level"] == "show" and ((tid and str(i.get("tmdb") or "") == str(tid)) or (tvdb and str(i.get("tvdb") or "") == str(tvdb))
                                     or (imdb and i.get("imdb") == imdb)):
            return i
    return None


def _lib_part(show, season, episode=None):
    for i in _items().values():
        if i.get("show_key") == show["key"] and i.get("season") == season and (
                (episode is None and i["level"] == "season") or (episode is not None and i["level"] == "episode" and i.get("episode") == episode)):
            return i
    return None


def _countries(info):
    return ["Japan" if c.get("iso") == "JP" else c.get("name") or "" for c in info.get("countries") or [] if isinstance(c, dict)]


def _base(key, level, title, year):
    label = _label(title, year)
    return {"key": key, "level": level, "title": title, "label": label, "short": label, "year": year, "imdb": "", "tmdb": "",
            "ref": key, "watched": False, "watched_at": "", "external": True, "discover": True, "genres": [], "summary": "",
            "minutes": None, "directors": [], "actors": [], "released": "", "aud": {}, "anime": False, "show_key": "",
            "season_key": "", "season": None, "episode": None, "show_title": "", "show_imdb": "", "poster_path": "",
            "backdrop_path": "", "poster_url": "", "eps_total": None, "eps_seen": 0, "trailer": None, "mal_id": 0, "tvdb": ""}


# ---------------------------------------------------------------- TMDB shows
def _show(tid):
    from . import tmdb
    from .plex import is_anime
    d = tmdb.tv_info(tid)
    if not d.get("name"):
        return None
    first = d.get("first") or ""
    year = int(first[:4]) if first[:4].isdigit() else ""
    imdb = tmdb.tv_imdb(tid) or ""
    r = _base("tmdb:tv:%d" % int(tid), "show", d["name"][:300], year)
    seasons = [s for s in d.get("seasons_list") or [] if isinstance(s.get("n"), int)]
    r.update(imdb=imdb, tmdb=str(int(tid)), ref=imdb or r["key"], genres=d.get("genres") or [], summary=d.get("overview") or "",
             minutes=d.get("runtime"), directors=d.get("created") or [], released=first,
             actors=[p["name"] for p in tmdb.tv_cast(tid)[:4] if p.get("name")],
             anime=is_anime(d.get("genres") or [], _countries(d), ""), poster_path=d.get("poster") or "",
             backdrop_path=d.get("backdrop") or "", eps_total=sum(int(s.get("episodes") or 0) for s in seasons) or None,
             networks=d.get("networks") or [], tv_status=d.get("status") or "", seasons_list=seasons)
    from .library import tmdb_vote
    r["aud"] = tmdb_vote(d)
    return r


def _season(show, n, title=None):
    from .library import season_name
    s = next((x for x in show.get("seasons_list") or [] if x.get("n") == n), None)
    if s is None:
        return None
    name = season_name(n)
    key = "tmdb:tv:%s:s%d" % (show["tmdb"], n)
    r = dict(show, key=key, level="season", title=title or s.get("name") or name, label="%s · %s" % (show["title"], name),
             short=title or name, ref="%s:s%d" % (show["imdb"] or "tmdb:tv:%s" % show["tmdb"], n), imdb="", summary="",
             show_key="tmdb:tv:%s" % show["tmdb"], season=n, show_title=show["title"], show_imdb=show["imdb"],
             released=s.get("date") or "", poster_path=s.get("poster") or show["poster_path"], eps_total=int(s.get("episodes") or 0),
             year=show["year"])
    return r


def _episode(season, e):
    n, m = season["season"], e["n"]
    title = e.get("title") or "Episode %d" % m
    return dict(season, key="tmdb:tv:%s:s%de%d" % (season["tmdb"], n, m), level="episode", title=title,
                label="%s · S%02dE%02d · %s" % (season["show_title"], n, m, title), short="E%02d · %s" % (m, title),
                ref="%s:s%de%d" % (season["show_imdb"] or "tmdb:tv:%s" % season["tmdb"], n, m), summary=e.get("summary") or "",
                released=e.get("air") or "", minutes=e.get("minutes"), season_key="tmdb:tv:%s:s%d" % (season["tmdb"], n),
                episode=m, poster_path=e.get("still") or season["poster_path"], eps_total=None)


def tv_item(tid, n=None, m=None):
    from . import tmdb
    tid = int(tid)
    lib_show = _lib_show(tid=tid)
    if lib_show:   # it arrived in the library meanwhile: use that
        if n is None:
            return lib_show
        part = _lib_part(lib_show, n, m)
        if part:
            return part
    show = _show(tid)
    if not show or n is None:
        return show
    season = _season(show, n)
    if not season or m is None:
        return season
    e = next((x for x in tmdb.tv_season(tid, n) if x["n"] == m), None)
    return _episode(season, e) if e else None


# ---------------------------------------------------------------- MyAnimeList entries
def _reverse_imdb(ids, mid):
    return next((k for k, v in (ids.get("imdb") or {}).items() if v == mid), "")


def _from_anilist(mid):
    """MAL's entry in the shape of mal.get(), described by AniList (by its MAL id), or None."""
    from . import mal
    from .colls import al_img
    from .discover import _plain
    try:
        m = (mal.anilist(_AL_ONE, {"m": mid}) or {}).get("Media")
    except Exception as e:  # noqa: BLE001
        log("discover", "MAL %d: AniList did not answer either (%s)" % (mid, type(e).__name__), "warning")
        return None
    if not isinstance(m, dict):
        return None
    t, sd = m.get("title") or {}, m.get("startDate") or {}
    num = lambda v: v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else None  # noqa: E731
    y, mo, dd = num(sd.get("year")), num(sd.get("month")), num(sd.get("day"))
    title = t.get("romaji") or t.get("english")
    if not isinstance(title, str) or not title.strip():
        return None
    return {"id": mid, "title": title.strip()[:300], "title_en": str(t.get("english") or "").strip()[:300],
            "type": _AL_TYPES.get(str(m.get("format") or ""), ""), "year": y, "episodes": num(m.get("episodes")),
            "start": "%04d-%02d-%02d" % (y, mo, dd) if y and mo and dd else "", "minutes": num(m.get("duration")),
            "synopsis": _plain(m.get("description"), 1500), "picture": "",
            "genres": [g[:40] for g in m.get("genres") or [] if isinstance(g, str)][:6],
            "al_poster": al_img(str((m.get("coverImage") or {}).get("large") or ""))}


def _mal_entry(mid):
    from . import mal
    with _al_lock:
        hit = _al_seen.get(mid)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    d = mal.get(mid)
    if d and d.get("title"):
        return d
    if d is not None and d.get("id"):   # MAL removed it (remembered empty by mal.get): nothing to show
        return None
    d = _from_anilist(mid)
    with _al_lock:
        if len(_al_seen) > 300:
            _al_seen.clear()
        _al_seen[mid] = (time.time(), d)
    return d


def mal_item(mid):
    from . import mal, tmdb
    from .colls import mal_img
    mid = int(mid)
    lib = _items()
    try:
        for k, x in mal.matches().items():   # matched to a library item: that one
            if x.get("mal") == mid and k in lib:
                return lib[k]
    except Exception:  # noqa: BLE001
        pass
    d = _mal_entry(mid)
    if not d or not d.get("title"):
        return None
    ids = mal.load_ids(download=False)
    title = (d.get("title_en") or d["title"])[:300]
    year = d.get("year") if isinstance(d.get("year"), int) else ""
    r = _base("mal:%d" % mid, "movie" if d.get("type") == "Movie" else "show", title, year)
    r.update(anime=True, mal_id=mid, genres=d.get("genres") or [], summary=d.get("synopsis") or "", released=d.get("start") or "",
             poster_url=mal_img(d.get("picture") or "") or d.get("al_poster") or "", eps_total=d.get("episodes") if isinstance(d.get("episodes"), int) else None)
    if r["level"] == "movie":
        r.update(minutes=d.get("minutes"), eps_total=None)
        imdb = _reverse_imdb(ids, mid)
        tid = ""
        try:
            tid = tmdb._resolve("movie", "", imdb) if imdb and tmdb.key() else ""
        except Exception as e:  # noqa: BLE001
            log("discover", "MAL %d: TMDB movie not found (%s)" % (mid, type(e).__name__), "warning")
        if tid:
            for i in lib.values():
                if i["level"] == "movie" and (str(i.get("tmdb") or "") == str(tid) or i.get("imdb") == imdb):
                    return i
            m = tmdb.movie_info(tid)
            r.update(tmdb=str(tid), imdb=m.get("imdb") or imdb, ref=m.get("imdb") or imdb or r["key"], poster_path=m.get("poster") or "",
                     backdrop_path=m.get("backdrop") or "", directors=m.get("directors") or [], actors=m.get("actors") or [],
                     trailer=m.get("trailer"), minutes=r["minutes"] or m.get("minutes"))
            if r["poster_path"]:
                r["poster_url"] = ""
        return r
    tvdb = (ids.get("mal2tvdb") or {}).get(mid)
    season = (ids.get("mal2season") or {}).get(mid)
    n = season[1] if season else None
    tid = ""
    try:
        tid = tmdb.tv_from_tvdb(tvdb) if tvdb else ""
    except Exception as e:  # noqa: BLE001
        log("discover", "MAL %d: TMDB show not found (%s)" % (mid, type(e).__name__), "warning")
    r["tvdb"] = str(tvdb or "")
    if tid:
        lib_show = _lib_show(tid=tid, tvdb=tvdb)
        if lib_show:
            return (_lib_part(lib_show, n) if n else None) or lib_show
        show = _show(tid)
        if show:
            show["anime"] = True
            part = _season(show, n, title) if n else None
            if part:   # one season of a TMDB show: the season's page, with MAL's text and the season's episodes
                own = part["poster_path"] != show["poster_path"] or not r["poster_url"]   # the season's own TMDB poster, else MAL's
                return dict(part, key=r["key"], mal_id=mid, anime=True, summary=r["summary"] or show["summary"], genres=r["genres"] or show["genres"],
                            label=title, short=title, released=r["released"] or part["released"], tvdb=r["tvdb"], eps_total=part["eps_total"] or r["eps_total"],
                            poster_path=part["poster_path"] if own else "", poster_url="" if own else r["poster_url"])
            r.update(tmdb=show["tmdb"], imdb=show["imdb"], ref=show["imdb"] or r["key"], backdrop_path=show["backdrop_path"],
                     directors=show["directors"], actors=show["actors"], seasons_list=show["seasons_list"], tv_status=show["tv_status"],
                     networks=show["networks"], minutes=d.get("minutes") or show["minutes"])
            if not r["poster_url"]:
                r["poster_path"] = show["poster_path"]
    return r


# ---------------------------------------------------------------- the entry points (library.find, children, siblings)
def item(key):
    """A record for an external show / anime key, a library item when the title is there, or None."""
    key = str(key or "")
    try:
        m = TV_RE.fullmatch(key)
        if m:
            return tv_item(m.group(1), int(m.group(2)) if m.group(2) else None, int(m.group(3)) if m.group(3) else None)
        m = MAL_RE.fullmatch(key)
        if m:
            return mal_item(m.group(1))
    except Exception as e:  # noqa: BLE001  a page from outside never breaks the app
        log("discover", "Title page of %s not built (%s)" % (key, type(e).__name__), "warning")
    return None


def children(parent):
    """The seasons of an external show, or the episodes of an external season (TMDB, read-only)."""
    from . import tmdb
    if not parent.get("external") or not str(parent.get("tmdb") or "").isdigit():
        return []
    if parent["level"] == "show":
        # a MAL entry lists the seasons of its TMDB show (their pages belong to the show)
        show = parent if parent["key"].startswith("tmdb:tv:") else _show(parent["tmdb"])
        if not show:
            return []
        out = [_season(show, s["n"]) for s in show.get("seasons_list") or []]
        return [s for s in out if s]
    if parent["level"] == "season":
        return [_episode(parent, e) for e in tmdb.tv_season(parent["tmdb"], parent["season"])]
    return []


def parent(i, which="show_key"):
    """The show (or season) of an external season / episode."""
    k = i.get(which) or ""
    return item(k) if k else None


# ---------------------------------------------------------------- 0.8.7: Cast of a title outside the library
_AL_CAST = ("query ($id: Int) { Media(idMal: $id, type: ANIME) { characters(sort: [ROLE, RELEVANCE], perPage: 15) { edges { role "
            "node { name { full } } voiceActors(language: JAPANESE, sort: RELEVANCE) { name { full } image { medium } } } } } }")


def _anilist_cast(mid):
    """The voice actors of an anime (AniList, by its MAL id) with their characters. Cached 7 days."""
    from . import mal, tmdb
    from .colls import al_img
    ck = "alcast:%d" % int(mid)
    hit = tmdb._meta_get(ck, 7 * 86400)
    if hit is not None:
        return hit.get("c") or []
    try:
        d = mal.anilist(_AL_CAST, {"id": int(mid)}) or {}
    except Exception as e:  # noqa: BLE001
        log("discover", "AniList cast of MAL %d not read (%s)" % (int(mid), type(e).__name__), "warning")
        return []
    out = []
    for e in (((d.get("Media") or {}).get("characters") or {}).get("edges") or [])[:15]:
        va = ((e or {}).get("voiceActors") or [None])[0] or {}
        name = str(((va.get("name") or {}).get("full")) or "")[:80]
        if not name or any(x["name"] == name for x in out):
            continue
        out.append({"name": name, "role": str((((e.get("node") or {}).get("name") or {}).get("full")) or "Voice")[:40],
                    "photo": al_img(str((va.get("image") or {}).get("medium") or ""))})
    tmdb._meta_put(ck, {"c": out})
    return out


def cast(i):
    """{cast: [{name, role, img}], directors, writers, studio} for a title page outside the library (TMDB; anime that
    TMDB does not know: their voice actors from AniList). Every picture goes through Reviewarr's own proxies."""
    from . import tmdb
    tid = str(i.get("tmdb") or "")
    level = i.get("level")
    people, directors, writers = [], list(i.get("directors") or [])[:3], []
    if tid.isdigit() and level == "movie":
        c = tmdb.movie_cast(tid)
        people, directors, writers = c.get("cast") or [], c.get("directors") or directors, c.get("writers") or []
    elif tid.isdigit() and level in ("show", "season"):
        people = tmdb.tv_cast(tid)
    elif i.get("mal_id"):
        people = _anilist_cast(i["mal_id"])
    cast_ = [{"name": p["name"], "role": p.get("role") or "", "img": p.get("photo") or ""} for p in people if p.get("name")][:15]
    studio = ", ".join((i.get("networks") or [])[:2])
    return {"cast": cast_, "directors": directors, "writers": writers, "studio": studio}


def outside_like(i, who, n=20):
    """0.8.7 More like this on a page outside the library: TMDB's recommendations of the title that are not in the
    library (the library ones come from similar.candidates), as Discover posters with their marks; nothing the user
    marked Not interested and nothing on the Blocklist."""
    from . import discover, dschide, tmdb
    tid = str(i.get("tmdb") or "")
    if not tid.isdigit() or not tmdb.key():
        return []
    kind = "movie" if i.get("level") == "movie" else "show"
    ck = "like:%s:%s" % (kind, tid)
    hit = tmdb._meta_get(ck, 3 * 86400)
    if hit is None:
        try:
            res = tmdb.tmdb_get("/%s/%s/recommendations" % ("movie" if kind == "movie" else "tv", tid), language="en-US").get("results") or []
        except Exception as e:  # noqa: BLE001
            log("discover", "Recommendations of %s %s not read (%s)" % (kind, tid, type(e).__name__), "warning")
            return []
        rows = [discover._tm(r, kind) for r in res[:40] if isinstance(r, dict) and isinstance(r.get("id"), int)]
        tmdb._meta_put(ck, {"r": rows})
    else:
        rows = hit.get("r") or []
    have = discover._have()
    items = [discover.decorate(x, have) for x in rows if isinstance(x, dict) and x.get("kind") in ("movie", "show") and isinstance(x.get("tmdb"), int)]
    items = [x for x in items if x.get("mark") != "lib"]
    row = dschide.filter_rows([{"type": "posters", "items": items}], dschide.hidden_ids(who) | dschide.blocked_ids())[0]
    return row["items"][:n]

