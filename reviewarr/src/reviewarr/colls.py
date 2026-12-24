"""Collections: TMDB collections for movies, MyAnimeList franchises for anime (both in release order)."""
import time
from datetime import date, datetime, timedelta

from . import tmdb
from .library import personal, plex_eps_seen, plex_watched, plex_watched_at  # viewing data of the Plex account: admins only
from .tmdb import _meta_get, _meta_put

_state = {"last": 0.0, "running": False, "done": 0, "total": 0, "error": ""}


def collection_of(tmdb_id):
    """{'id', 'name'} of the TMDB collection of a movie, {} when it has none; cached 60 days. None = not looked up yet."""
    hit = _meta_get("mcoll:%s" % tmdb_id, 60 * 86400)
    return (hit.get("c") or {}) if hit else None


def _lookup(tmdb_id):
    d = tmdb.tmdb_get("/movie/%s" % int(tmdb_id), language="en-US")
    c = d.get("belongs_to_collection") or {}
    _meta_put("mcoll:%s" % tmdb_id, {"c": {"id": c["id"], "name": c.get("name") or ""} if c.get("id") else {}})


def collection(cid, fetch=True):
    """The parts of a TMDB collection in release order, cached 7 days (fetch=False: only what is cached)."""
    hit = _meta_get("coll:%s" % cid, 7 * 86400) or (None if fetch else _meta_get("coll:%s" % cid, 10 ** 9))
    if hit:
        return hit.get("c") or {}
    if not fetch or not tmdb.key():
        return {}
    try:
        d = tmdb.tmdb_get("/collection/%s" % int(cid), language="en-US")
    except Exception:  # noqa: BLE001
        return {}
    parts = [{"tmdb": p["id"], "title": p.get("title") or "", "date": p.get("release_date") or "", "poster": p.get("poster_path") or ""}
             for p in d.get("parts") or [] if p.get("id")]
    parts.sort(key=lambda p: p["date"] or "9999")
    c = {"id": int(cid), "name": d.get("name") or "", "overview": (d.get("overview") or "")[:800], "poster": d.get("poster_path") or "",
         "backdrop": d.get("backdrop_path") or "", "parts": parts}
    _meta_put("coll:%s" % cid, {"c": c})
    return c


def describe(cid, c):
    """A short description for a collection TMDB leaves empty: Wikipedia's summary of the film series, or one made from its parts.
    Cached 60 days."""
    import json
    import re
    import urllib.parse
    import urllib.request
    from .util import urlopen
    hit = _meta_get("cdesc:%s" % cid, 60 * 86400)
    if hit:
        return hit.get("d") or ""
    base = re.sub(r"\s*(Collection|Saga|Series|Trilogy)$", "", c.get("name") or "", flags=re.I).strip()
    text = ""
    if base:
        try:
            ua = {"User-Agent": "Reviewarr/0.5 (self-hosted review journal)"}
            url = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
                {"action": "query", "list": "search", "srsearch": "%s film series" % base, "srlimit": 3, "format": "json"})
            with urlopen(urllib.request.Request(url, headers=ua), timeout=15) as r:
                hits = json.loads(r.read(1024 * 1024)).get("query", {}).get("search") or []
            words = set(re.findall(r"\w+", base.lower())) - {"the", "a", "of", "and"}
            for h in hits:
                t = h.get("title") or ""
                # only an article that really is about this series (its title carries the series' own words)
                if words and len(words & set(re.findall(r"\w+", t.lower()))) >= max(1, len(words) * 2 // 3):
                    url = "https://en.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(t.replace(" ", "_"), safe="")
                    with urlopen(urllib.request.Request(url, headers=ua), timeout=15) as r:
                        s = json.loads(r.read(1024 * 1024))
                    if s.get("type") == "standard" and s.get("extract"):
                        text = s["extract"][:700]
                    break
        except Exception:  # noqa: BLE001
            text = ""
    if not text:
        parts = c.get("parts") or []
        years = [p["date"][:4] for p in parts if p.get("date")]
        if len(parts) > 1:
            text = ("A series of %d movies released between %s and %s, from %s to %s." % (len(parts), years[0], years[-1], parts[0]["title"], parts[-1]["title"])
                    if years else "A series of %d movies, from %s to %s." % (len(parts), parts[0]["title"], parts[-1]["title"]))
    _meta_put("cdesc:%s" % cid, {"d": text})
    return text


def _movies(who=None):
    """The movies with a TMDB id: the library's and, 0.9.6, the ones added by hand: this user's own, or with no user (the
    background lookup) everybody's, without whose they are. The library's first: a movie in both counts once."""
    from . import manual
    from .library import lib
    out = [i for i in list(lib["items"].values()) if i["level"] == "movie" and i.get("tmdb")]
    have = {str(i["tmdb"]) for i in out}
    return out + [i for i in (manual.tops(who) if who else manual.everyone()) if i["level"] == "movie" and i.get("tmdb") and str(i["tmdb"]) not in have]


def todo():
    return [i["tmdb"] for i in _movies()
            if i["level"] == "movie" and not i.get("anime") and i.get("tmdb") and collection_of(i["tmdb"]) is None]


def _run(ids):
    """Looks up many movies at once (6 at a time: TMDB allows about 40 requests a second).
    A movie TMDB does not know is recorded as having no collection; if TMDB cannot be reached the run stops."""
    import urllib.error
    from concurrent.futures import ThreadPoolExecutor
    from .util import safe_error
    _state.update(total=len(ids), done=0, error="")

    def one(tid):
        if _state.get("stop"):
            return
        try:
            _lookup(tid)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                _meta_put("mcoll:%s" % tid, {"c": {}})
            elif e.code in (401, 429):
                _state["stop"], _state["error"] = True, safe_error(e, "TMDB: ")
        except Exception as e:  # noqa: BLE001
            _state["stop"], _state["error"] = True, safe_error(e, "TMDB: ")
        _state["done"] += 1
    try:
        _state["stop"] = False
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(one, ids))
            # then the parts of every collection found, so the page never waits for TMDB
            cids = {c["id"] for c in (collection_of(i["tmdb"]) for i in _movies()) if c}
            list(pool.map(collection, [c for c in cids if not _meta_get("coll:%s" % c, 7 * 86400)]))
        tmdb.flush_meta(force=True)
    finally:
        _state["running"] = False


def tick(start_now=False):
    """Scheduler (and the Collections page): starts a background lookup when movies are missing.
    Only the first time takes a while (a couple of minutes for a few thousand movies); later only new movies."""
    if _state["running"] or not tmdb.key() or (not start_now and time.time() - _state["last"] < 60):
        return 0
    _state["last"] = time.time()
    ids = todo()
    if not ids:
        return 0
    import threading
    _state["running"] = True
    threading.Thread(target=_run, args=(ids,), daemon=True).start()
    return len(ids)


def progress():
    return {"running": _state["running"], "done": _state.get("done", 0), "total": _state.get("total", 0), "error": _state.get("error", "")}


# --------------------------------------------------------------------------
# What the pages show
# --------------------------------------------------------------------------
def _state_of(i, reviewed):
    from .library import audience, status_of
    r = reviewed.get(i["ref"])
    src, val, _ = audience(i)
    return {"key": i["key"], "status": status_of(i), "reviewed": bool(r and r["told"]), "my_rating": r["rating"] if r else None,
            "aud": val, "aud_src": src or "", "lib_minutes": i.get("minutes") or None, "watched_at": plex_watched_at(i)}


def _distinct(urls):
    out = []
    for u in urls:
        if u and u not in out:
            out.append(u)
    return out


def movie_collections(who, by_hand=True):
    """by_hand: the movies the user added by hand count too (not where Discover looks for what the servers miss)."""
    from .library import img_url, is_told, reviewed_map
    rv = reviewed_map(who)
    groups = {}
    for i in _movies(who):
        if i.get("anime") or (i.get("manual") and not by_hand):
            continue
        c = collection_of(i["tmdb"])
        if c:
            groups.setdefault(c["id"], {"name": c["name"], "items": []})["items"].append(i)
    out = []
    today = date.today().isoformat()
    for cid, g in groups.items():
        c = collection(cid, fetch=False)
        total = len(c.get("parts") or []) or len(g["items"])
        if total < 2:
            continue
        owned = sorted(g["items"], key=lambda i: i.get("released") or str(i.get("year") or ""))
        nxt = next((p for p in c.get("parts") or [] if p["date"] and p["date"] >= today), None)
        # three different covers: what you have first, then the TMDB posters of the other parts
        posters = _distinct([img_url(i) for i in owned] + ["/api/tmdb-img?p=" + p["poster"] for p in c.get("parts") or [] if p.get("poster")
                                                            and str(p["tmdb"]) not in {str(i.get("tmdb")) for i in owned}])
        out.append({"id": "m%s" % cid, "name": c.get("name") or g["name"], "total": total, "owned": len(owned),
                    "watched": sum(1 for i in owned if plex_watched(i)), "posters": posters[:3],
                    "upcoming": bool(nxt), "complete": len(owned) >= total, "year": (owned[0].get("released") or str(owned[0].get("year") or ""))[:4],
                    "next": {"title": nxt["title"], "date": nxt["date"]} if nxt else None, "reviewed": sum(1 for i in owned if is_told(rv, i["ref"]))})
    out.sort(key=lambda c: c["name"].lower())
    return out


def movie_collection_page(cid, who):
    from . import arr
    from .library import img_url, reviewed_map
    c = collection(cid)
    if not c:
        return None
    rv = reviewed_map(who)
    have = {str(i["tmdb"]): i for i in _movies(who)}
    in_radarr = arr.radarr_tmdb_ids() if arr.configured("radarr") else set()
    tmdb.prefetch([p["tmdb"] for p in c["parts"] if str(p["tmdb"]) not in have] + ([] if c.get("backdrop") else [p["tmdb"] for p in c["parts"][:3]]))
    parts = []
    for p in c["parts"]:
        i = have.get(str(p["tmdb"]))
        row = {"title": p["title"], "date": p["date"], "year": p["date"][:4], "tmdb": p["tmdb"], "kind": "Movie"}
        if i:
            row.update(_state_of(i, rv), poster=img_url(i), link="#/title/" + i["key"], imdb=i.get("imdb") or "", minutes=i.get("minutes") or None)
            if i.get("manual"):   # the user's, but no server has the file: it can still go to Radarr
                row.update(by_hand=True, in_radarr=p["tmdb"] in in_radarr)
        else:
            inr = p["tmdb"] in in_radarr
            mi = tmdb.movie_info(p["tmdb"])
            # in Radarr: its Reviewarr page (TMDB data); otherwise no page to open, only the IMDb button
            row.update(poster=("/api/tmdb-img?p=" + p["poster"]) if p["poster"] else "", in_radarr=inr,
                       link="#/title/tmdb:movie:%s" % p["tmdb"] if inr else "", imdb=mi.get("imdb") or "", minutes=mi.get("minutes"),
                       aud=mi.get("vote"), aud_src="tmdb" if mi.get("vote") else "")
        parts.append(row)
    owned = [x for x in parts if x.get("key")]
    info = {"years": "%s–%s" % (parts[0]["year"], parts[-1]["year"] or "") if parts else "", "genres": [], "studios": [],
            "minutes": None, "picture": ("/api/tmdb-img?p=" + c["poster"]) if c.get("poster") else ""}
    return {"id": "m%s" % cid, "name": c["name"], "overview": c["overview"] or describe(cid, c), "source": "TMDB",
            "backdrop": ("/api/tmdb-img?p=%s&s=w1280" % _backdrop(c)) if _backdrop(c) else "",
            "link": "https://www.themoviedb.org/collection/%s" % cid, "parts": parts, "info": info, "owned_n": len(owned)}


def _backdrop(c):
    """The collection's own wide picture; without one, the backdrop of its first movie that has one (TMDB always has these)."""
    if c.get("backdrop"):
        return c["backdrop"]
    for p in c.get("parts") or []:
        b = (tmdb.movie_info(p["tmdb"]) or {}).get("backdrop")
        if b:
            return b
    return ""


def anime_franchises(who):
    from . import mal
    from .library import img_url, is_told, lib, reviewed_map
    rv = reviewed_map(who)
    by_mal = {}
    for k, m in mal.matches().items():
        i = lib["items"].get(k)
        if m["mal"] and i:
            by_mal.setdefault(m["mal"], []).append(i)
    out = []
    today = date.today().isoformat()
    for fid, g in mal.franchises()["groups"].items():
        entries = [mal.cached(x) for x in mal.group_ids(fid)]
        entries = [e for e in entries if e]
        if len(entries) < 2:
            continue
        owned = [x for x in mal.group_ids(fid) if x in by_mal]
        if not owned:
            continue
        entries.sort(key=lambda e: e["start"] or "9999")
        items = [i for x in owned for i in by_mal[x]]
        tops = [i for i in items if i["level"] in ("show", "movie")] or items
        nxt = next((e for e in entries if (e["start"] or "9999") >= today or e["status"] == "not_yet_aired"), None)
        # different covers: one MAL picture per entry (each season / movie has its own art), the ones you have first;
        # Plex posters only as a last resort (seasons and the show often share the same picture)
        mine = [e for e in entries if e["id"] in by_mal]
        posters = _distinct([mal_img(e.get("picture")) for e in mine] + [mal_img(e.get("picture")) for e in entries if e not in mine])
        if len(posters) < 3:
            shows = [i for i in tops if i["level"] in ("show", "movie")]
            posters = _distinct(posters + [img_url(i) for i in shows[:1]])
        out.append({"id": "a%s" % fid, "name": _franchise_name(entries), "total": len(entries), "owned": len(owned),
                    "watched": sum(1 for x in owned if all(plex_watched(i) for i in by_mal[x])),
                    "posters": posters[:3], "reviewed": sum(1 for i in items if is_told(rv, i["ref"])),
                    "upcoming": bool(nxt), "complete": len(owned) >= len(entries), "year": (entries[0].get("start") or "")[:4],
                    "next": {"title": nxt["title"], "date": nxt["start"]} if nxt else None})
    out.sort(key=lambda c: c["name"].lower())
    return out


def _franchise_name(entries):
    first = next((e for e in entries if e["type"] == "TV"), entries[0])
    return first.get("title_en") or first.get("title") or "Franchise"


def anime_franchise_page(fid, who):
    from . import mal
    from .library import img_url, lib, reviewed_map
    g = mal.franchises()["groups"].get(str(fid))
    if not g:
        return None
    rv = reviewed_map(who)
    by_mal = {}
    for k, m in mal.matches().items():
        i = lib["items"].get(k)
        if m["mal"] and i:
            by_mal.setdefault(m["mal"], []).append(i)
    entries = sorted((e for e in (mal.cached(x) for x in mal.group_ids(fid)) if e), key=lambda e: e["start"] or "9999")
    from . import arr
    table = mal.load_ids(download=False)
    ids, m2s = table.get("mal2tvdb", {}), table.get("mal2season", {})
    in_sonarr = arr.sonarr_tvdb_ids() if arr.configured("sonarr") else set()
    imdb_of_mal = {m: im for im, m in table.get("imdb", {}).items()}   # MAL → IMDb (ID table), to find a movie in Radarr
    seasons = {}   # (show tvdb, season number) → library season, and the shows of this franchise
    for i in lib["items"].values():
        if i["level"] == "season":
            show = lib["items"].get(i.get("show_key") or "") or {}
            if show.get("tvdb"):
                seasons[(str(show["tvdb"]), int(i.get("season") or 0))] = i
    owner_shows = {lib["items"].get(x.get("show_key") or "", x)["key"] for e in entries for x in by_mal.get(e["id"]) or []
                   if x["level"] in ("show", "season")}
    tv_order = [e for e in entries if e["type"] in ("TV", "ONA")]
    # the series of the franchise in Sonarr (TVDB): the show you have, else the first TV entry the ID table knows
    main_tvdb = next((lib["items"][k].get("tvdb") for k in owner_shows if lib["items"].get(k, {}).get("tvdb")), None) \
        or next((ids[e["id"]] for e in tv_order if e["id"] in ids), None)
    parts = []
    for e in entries:
        row = {"title": e.get("title_en") or e["title"], "date": e["start"], "year": (e["start"] or "")[:4], "kind": e["type"],
               "episodes": e["episodes"], "minutes": e["minutes"], "mal": e["id"], "score": e["score"], "status_mal": e["status"],
               "mal_url": "https://myanimelist.net/anime/%s" % e["id"]}
        items = by_mal.get(e["id"]) or []
        i = next((x for x in items if x["level"] in ("season", "movie")), None) or (items[0] if items else None)
        if not i and e["id"] in m2s:   # the ID table knows the TVDB season: is that season in the library?
            i = seasons.get(m2s[e["id"]])
        if not i and e in tv_order and len(owner_shows) == 1:   # the Nth TV entry is season N of the show you have
            n = tv_order.index(e) + 1
            show = lib["items"].get(next(iter(owner_shows)))
            i = next((x for x in lib["items"].values() if x["level"] == "season" and x.get("show_key") == (show or {}).get("key")
                      and int(x.get("season") or 0) == n), None)
        if i:
            # each entry its own cover: MyAnimeList has one per season, movie, OVA (Plex often shares one between seasons)
            row.update(_state_of(i, rv), poster=mal_img(e.get("picture")) or img_url(i), link="#/title/" + i["key"])
            if i["level"] in ("show", "season") and i.get("eps_total"):
                row["seen"] = "%s of %s watched" % (plex_eps_seen(i), i["eps_total"])
                row["eps_seen"], row["eps_total"] = plex_eps_seen(i), i["eps_total"]
            row["aud"], row["aud_src"] = e.get("score"), "mal"
        else:
            row.update(poster=mal_img(e.get("picture")), link="https://myanimelist.net/anime/%s" % e["id"])
            # to add it: Sonarr for TV entries (TVDB id from the ID table), Radarr for movies (searched by title)
            tvdb = ids.get(e["id"])
            term = "%s %s" % (e.get("title_en") or e["title"], e.get("year") or "")
            if e["type"] in ("TV", "ONA") and tvdb:
                row["arr"] = {"app": "sonarr", "id": tvdb, "have": tvdb in in_sonarr}
            elif e["type"] in ("TV", "ONA"):
                row["arr"] = {"app": "sonarr", "term": term}
            elif e["type"] == "Movie":
                found = arr.radarr_find([e.get("title_en") or "", e["title"]], e.get("year"), imdb_of_mal.get(e["id"], "")) if arr.configured("radarr") else None
                if found:   # already in Radarr (even only announced and monitored): say so, never offer to add it again
                    row["arr"] = {"app": "radarr", "have": True, "monitored": found[1]}
                    row["in_radarr"] = True
                    row["tmdb_r"] = found[0]
                else:
                    row["arr"] = {"app": "radarr", "term": term}
            else:
                # OVAs and specials are episodes of the series in Sonarr (season 0): open that series' page for a manual search,
                # or add the series when it is not there yet (Sonarr's add search finds new series, not single specials)
                series = tvdb or main_tvdb
                if series and arr.configured("sonarr"):
                    try:
                        series = int(series)
                    except (TypeError, ValueError):
                        series = None
                if series and arr.configured("sonarr"):
                    if series in in_sonarr:
                        link = arr.web_link("sonarr", tvdb=series)
                        row["arr"] = ({"app": "sonarr", "open": {"url": link["url"], "label": "Open series in Sonarr"}, "special": True}
                                      if link else {"app": "sonarr", "have": True, "special": True})
                    else:
                        row["arr"] = {"app": "sonarr", "id": series, "have": False, "special": True, "label": "Add series to Sonarr"}
        if e["type"] in ("TV", "ONA") and not e.get("episodes") and e.get("status") == "currently_airing":
            row["aired"] = mal.aired(e["id"])   # an ongoing series: the episodes out so far (AniList)
        parts.append(row)
    _series_bands(parts, by_mal)
    first = next((e for e in entries if e["type"] in ("TV", "ONA")), entries[0] if entries else None)
    if first and not first.get("synopsis") and "synopsis" not in first:   # cached before 0.5: read it once more
        first = mal.get(first["id"], refresh=True) or first
    info = {"synopsis": (first or {}).get("synopsis") or "", "genres": (first or {}).get("genres") or [], "studios": (first or {}).get("studios") or [],
            "picture": mal_img((first or {}).get("picture")), "score": round(sum(e["score"] for e in entries if e.get("score")) / max(1, sum(1 for e in entries if e.get("score"))), 2) if any(e.get("score") for e in entries) else None,
            "episodes": sum(e["episodes"] or 0 for e in entries if e["type"] in ("TV", "ONA")) or None,
            "years": "%s–%s" % ((entries[0]["start"] or "")[:4], (entries[-1]["start"] or "")[:4]) if entries else ""}
    return {"id": "a%s" % fid, "name": _franchise_name(entries) if entries else "Franchise", "overview": info["synopsis"], "source": "MyAnimeList",
            "backdrop": anilist_banner(fid, entries, table.get("mal2al", {})), "link": "https://myanimelist.net/anime/%s" % fid, "parts": parts, "info": info,
            "admin_fix": True}


LONG_DAYS = 540   # a series on air for a year and a half or more gets its own bar beside the timeline


def _days(a, b):
    try:
        return (date.fromisoformat(b[:10]) - date.fromisoformat(a[:10])).days
    except (TypeError, ValueError):
        return 0


def _series_bands(parts, by_mal):
    """Long series (Bleach, One Piece): their seasons with dates, where you are in them, and for the movies and OVAs that
    came out meanwhile which season was on air. Episode dates come from the library (Plex), so this is release order."""
    from . import mal
    from .library import lib
    known = mal.matches()
    eps_of = {}
    for i in lib["items"].values():
        if i["level"] == "episode" and (i.get("season") or 0) > 0 and i.get("released"):
            eps_of.setdefault(i.get("show_key"), []).append(i)
    bands = []
    for row in parts:
        if row["kind"] not in ("TV", "ONA"):
            continue
        items = by_mal.get(row["mal"]) or []
        shows = {x["key"] if x["level"] == "show" else x.get("show_key") for x in items if x["level"] in ("show", "season")}
        seasons_n = {int(x.get("season") or 0) for x in items if x["level"] == "season"}
        eps = []
        if len(shows) == 1:
            sk = next(iter(shows))
            if not seasons_n:   # only the show is matched: its seasons that belong to other MAL entries are not this one
                others = {int(i.get("season") or 0) for k, m in known.items() if m["mal"] and m["mal"] != row["mal"]
                          for i in [lib["items"].get(k) or {}] if i.get("level") == "season" and i.get("show_key") == sk}
                seasons_n = {int(x["season"]) for x in eps_of.get(sk, []) if int(x["season"]) not in others}
                if len(seasons_n) > 1 and others:   # several seasons left but the others are split on MAL: only the first is this entry
                    seasons_n = {min(seasons_n)}
            eps = sorted((x for x in eps_of.get(sk, []) if int(x["season"]) in seasons_n),
                         key=lambda x: (int(x["season"]), int(x.get("episode") or 0)))
            show = lib["items"].get(sk) or {}
            if len(seasons_n) > 1 and show:   # one MAL entry over many library seasons: the card is the whole show
                row.update(link="#/title/" + show["key"], eps_total=sum(int(x.get("eps_total") or 0) for x in items if x["level"] == "season") or show.get("eps_total"),
                           eps_seen=sum(int(plex_eps_seen(x)) for x in items if x["level"] == "season"))
                if eps:   # the episodes themselves say what you watched
                    row["eps_seen"] = sum(1 for x in eps if plex_watched(x))
                    row["eps_total"] = max(int(row["eps_total"] or 0), len(eps))
                row["seen"] = "%s of %s watched" % (row["eps_seen"], row["eps_total"])
                row["seasons_n"] = len(seasons_n)
                # the state of the whole series, not of its first season (Naruto: 120 of 220 is in progress, not watched)
                row["status"] = "watched" if row["eps_total"] and row["eps_seen"] >= row["eps_total"] else "progress" if row["eps_seen"] else "unwatched"
        start = eps[0]["released"] if eps else row.get("date") or ""
        n_eps = row.get("episodes") or row.get("aired") or len(eps)
        end = max((x["released"] for x in eps), default="") if eps else ""
        if not end and start and n_eps:   # nothing in the library: weekly episodes from the first date
            try:
                end = (date.fromisoformat(start[:10]) + timedelta(days=7 * max(0, n_eps - 1))).isoformat()
            except ValueError:
                end = ""
        # a bar of its own only for a long series that holds several seasons (Bleach), or a very long one MAL keeps as one
        # (no seasons known): a show whose seasons are separate entries (Ascendance of a Bookworm) is already clear by its years
        many = len({int(x["season"]) for x in eps}) >= 2 if eps else (n_eps or 0) >= 100
        if not start or not end or _days(start, end) < LONG_DAYS or not many:
            continue
        seasons = []
        for x in eps:
            n = int(x["season"])
            if not seasons or seasons[-1]["n"] != n:
                seasons.append({"n": n, "start": x["released"][:10]})
        band = {"start": start[:10], "end": end[:10], "ongoing": row.get("status_mal") == "currently_airing", "seasons": seasons, "title": row["title"]}
        watched = [x for x in eps if plex_watched(x)]
        if watched:
            last = watched[-1]
            nxt = next((x for x in eps[eps.index(last) + 1:] if not plex_watched(x)), None)
            band["place"] = {"s": int(last["season"]), "e": int(last.get("episode") or 0), "date": last["released"][:10], "at": plex_watched_at(last)}
            if nxt:
                band["next"] = {"s": int(nxt["season"]), "e": int(nxt.get("episode") or 0), "date": nxt["released"][:10], "key": nxt["key"]}
        row["band"] = len(bands)
        band["eps"] = [x["released"][:10] for x in eps]
        bands.append(band)
    # the movies and OVAs that came out while a long series was on air
    for row in parts:
        if row["kind"] in ("TV", "ONA") or not row.get("date"):
            continue
        for k, b in enumerate(bands):
            if b["start"] <= row["date"] <= b["end"]:
                s = next((x["n"] for x in reversed(b["seasons"]) if x["start"] <= row["date"]), None)
                ep = sum(1 for d in b["eps"] if d <= row["date"])
                row["arc"] = {"band": k, "text": ("during season %s" % s if s else "while the series was on air") + (" · ep. ~%d" % ep if ep else "")}
                break
    for b in bands:
        b.pop("eps", None)
    for row in parts:
        if "band" in row:
            row["band_info"] = bands[row["band"]]


def faces(cid):
    """People who come back in a movie collection (director, writers, actors), with how many movies; photos from TMDB."""
    c = collection(cid, fetch=False)
    count = {}
    tmdb.prefetch([p["tmdb"] for p in c.get("parts") or []])
    for p in c.get("parts") or []:
        info = tmdb.movie_info(p["tmdb"]) or {}
        seen = set()
        for x in info.get("people") or []:
            k = (x["name"], x["role"])
            if k in seen:
                continue
            seen.add(k)
            d = count.setdefault(x["name"], {"name": x["name"], "roles": {}, "photo": x["photo"], "n": set()})
            d["roles"][x["role"]] = d["roles"].get(x["role"], 0) + 1
            d["n"].add(p["tmdb"])
            d["photo"] = d["photo"] or x["photo"]
    order = {"Director": 0, "Writer": 1, "Actor": 2}
    out = []
    for d in count.values():
        role = min(d["roles"], key=lambda r: order[r])
        out.append({"name": d["name"], "role": role, "n": len(d["n"]), "photo": "/api/tmdb-img?p=" + d["photo"] if d["photo"] else ""})
    # people in two or more movies first; three rows of three, filled with the leads of single movies (billing order kept)
    many = sorted([x for x in out if x["n"] >= 2], key=lambda x: (-x["n"], order[x["role"]], x["name"]))
    one = sorted([x for x in out if x["n"] < 2], key=lambda x: order[x["role"]])
    return (many + one)[:9]


def anilist_banner(fid, entries, mal2al):
    """A real wide banner for a franchise: AniList's banner of its first series (MAL has none). Cached 30 days."""
    import json
    import re
    import urllib.request
    from .util import urlopen
    hit = _meta_get("alban:%s" % fid, 30 * 86400)
    if hit:
        return hit.get("u") or ""
    url = ""
    cands = [mal2al[e["id"]] for e in entries if e["type"] in ("TV", "ONA") and e["id"] in mal2al] + \
            [mal2al[e["id"]] for e in entries if e["type"] not in ("TV", "ONA") and e["id"] in mal2al]
    if cands:
        q = "query ($ids: [Int]) { Page(perPage: 10) { media(id_in: $ids, type: ANIME) { id bannerImage } } }"
        try:
            req = urllib.request.Request("https://graphql.anilist.co", data=json.dumps({"query": q, "variables": {"ids": cands[:10]}}).encode(), method="POST",
                                         headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "Reviewarr"})
            with urlopen(req, timeout=15) as r:
                media = ((json.loads(r.read(1024 * 1024)).get("data") or {}).get("Page") or {}).get("media") or []
            by = {m["id"]: m.get("bannerImage") or "" for m in media}
            src = next((by.get(a) for a in cands if by.get(a)), "")
            url = al_img(src)
        except Exception:  # noqa: BLE001
            return ""   # not cached: try again next time
    _meta_put("alban:%s" % fid, {"u": url})
    return url


# AniList pictures the proxy accepts: banners, and (0.8.6 Discover) covers; 0.8.7: the photos of voice actors (Cast
# of an anime outside the library). Same host, fixed paths.
AL_IMG_RE = (r"https://s4\.anilist\.co/file/anilistcdn/(?:media/anime/(?:banner|cover/(?:extraLarge|large|medium))|staff/(?:large|medium))"
             r"/[\w.-]+\.(jpg|jpeg|png|webp)")


def al_img(url):
    """AniList banners go through Reviewarr too (same proxy as MAL pictures)."""
    import re
    import urllib.parse
    if url and re.fullmatch(AL_IMG_RE, url):
        return "/api/mal-img?u=" + urllib.parse.quote(url, safe="")
    return ""


def mal_img(url):
    """MyAnimeList pictures go through Reviewarr (the page only loads images from Reviewarr itself)."""
    import re
    if url and re.fullmatch(r"https://cdn\.myanimelist\.net/images/anime/\d+/\d+[lt]?\.(jpg|jpeg|webp|png)", url):
        import urllib.parse
        return "/api/mal-img?u=" + urllib.parse.quote(url, safe="")
    return ""


def show_timeline_page(key, who):
    """The timeline of a TV show: its seasons (yours from the library, the others from TMDB, announced ones too), where
    you are (last episode watched), the next episode, the cast. Same page as collections and franchises."""
    from . import arr
    from .library import img_url, lib, reviewed_map
    show = lib["items"].get(str(key))
    if not show or show["level"] != "show":
        return None
    rv = reviewed_map(who)
    t = tmdb.tv_info(show.get("tmdb")) if show.get("tmdb") else {}
    mine = {int(i.get("season") or 0): i for i in lib["items"].values() if i["level"] == "season" and i.get("show_key") == show["key"] and (i.get("season") or 0) > 0}
    tm = {s["n"]: s for s in t.get("seasons_list") or []}
    tvdb = int(show["tvdb"]) if str(show.get("tvdb") or "").isdigit() else None
    in_sonarr = tvdb in (arr.sonarr_tvdb_ids() if arr.configured("sonarr") else set()) if tvdb else False
    today = date.today().isoformat()
    first_ep = {}   # the first episode of each season in the library: its date when TMDB has none
    for x in lib["items"].values():
        if x["level"] == "episode" and x.get("show_key") == show["key"] and x.get("released"):
            k = int(x.get("season") or 0)
            if k not in first_ep or x["released"] < first_ep[k]:
                first_ep[k] = x["released"]
    parts = []
    for n in sorted(set(mine) | set(tm)):
        i, s = mine.get(n), tm.get(n) or {}
        d = s.get("date") or (i or {}).get("released") or first_ep.get(n) or ""
        row = {"title": s.get("name") if s.get("name") and not s["name"].startswith("Season ") else "Season %d" % n, "kind": "Season", "season": n,
               "date": d[:10], "year": d[:4], "episodes": s.get("episodes") or (i or {}).get("eps_total") or None, "minutes": t.get("runtime"),
               "aud": s.get("vote"), "aud_src": "tmdb" if s.get("vote") else ""}
        if i:
            row.update(_state_of(i, rv), poster=img_url(i), link="#/title/" + i["key"], eps_seen=plex_eps_seen(i), eps_total=i.get("eps_total") or 0)
            row["seen"] = "%s of %s watched" % (row["eps_seen"], row["eps_total"])
            row["aud"], row["aud_src"] = s.get("vote"), "tmdb" if s.get("vote") else ""
        else:
            row.update(poster=("/api/tmdb-img?p=" + s["poster"]) if s.get("poster") else "", link="")
            if not d or d > today:
                row["status_mal"] = "not_yet_aired"
            if in_sonarr:
                link = arr.web_link("sonarr", tvdb=tvdb)
                row["arr"] = {"app": "sonarr", "have": True, "open": {"url": link["url"], "label": "Open series in Sonarr"}} if link else {"app": "sonarr", "have": True}
            elif tvdb:
                row["arr"] = {"app": "sonarr", "id": tvdb, "have": False, "label": "Add series to Sonarr"}
        parts.append(row)
    # where you are: the last episode you watched, and the next one
    eps = sorted((i for i in lib["items"].values() if i["level"] == "episode" and i.get("show_key") == show["key"] and (i.get("season") or 0) > 0),
                 key=lambda x: (int(x["season"]), int(x.get("episode") or 0)))
    place = None
    seen = [x for x in eps if plex_watched(x)]
    if seen:
        last = seen[-1]
        nxt = next((x for x in eps[eps.index(last) + 1:] if not plex_watched(x)), None)
        place = {"s": int(last["season"]), "e": int(last.get("episode") or 0), "date": (last.get("released") or "")[:10], "at": plex_watched_at(last),
                 "next": {"s": int(nxt["season"]), "e": int(nxt.get("episode") or 0), "key": nxt["key"]} if nxt else None}
    nx = t.get("next")
    ys = [p["year"] for p in parts if p["year"]]
    info = {"years": "%s–%s" % (ys[0], "" if t.get("status") == "Returning Series" else (t.get("last") or "")[:4] or ys[-1]) if ys else "",
            "genres": t.get("genres") or show.get("genres") or [], "studios": t.get("networks") or [],
            "picture": ("/api/tmdb-img?p=" + t["poster"]) if t.get("poster") else img_url(show)}
    return {"id": "s%s" % show["key"], "kind": "series", "name": t.get("name") or show["title"], "overview": t.get("overview") or show.get("summary") or "",
            "source": "TMDB", "link": "https://www.themoviedb.org/tv/%s" % show["tmdb"] if show.get("tmdb") else "",
            "backdrop": ("/api/tmdb-img?p=%s&s=w1280" % t["backdrop"]) if t.get("backdrop") else "", "parts": parts, "info": info, "place": place,
            "next_ep": {"title": "S%s E%s%s" % (nx["s"], nx["e"], " · " + nx["name"] if nx.get("name") and not nx["name"].startswith("Episode ") else ""), "date": nx["date"]}
            if nx and nx.get("date") else None, "status": t.get("status") or ""}


def replay_data(page):
    """Your watching history for a timeline page, play by play, for "Replay your journey": [{t: when (ms), d: release
    date of what you watched (its place on the timeline), p: which entry, l: label, k: the title's key, s: how long
    the play lasted in seconds (0 when not known; 0.8.16: the numbers window)}] in time order. From Tautulli
    (every play) or, without it, from Plex (the last time each episode or movie was watched)."""
    from contextlib import closing
    from . import tautulli
    from .library import lib
    items = lib["items"]
    eps_by_season, eps_by_show = {}, {}
    for x in items.values():
        if x["level"] == "episode":
            eps_by_season.setdefault(x.get("season_key"), []).append(x)
            eps_by_show.setdefault(x.get("show_key"), []).append(x)
    what = {}   # library key → (release date, entry index, label)
    for idx, row in enumerate(page["parts"]):
        i = items.get(row.get("key") or "")
        if not i:
            continue
        if i["level"] == "movie":
            what[i["key"]] = (row.get("date") or "", idx, row["title"])
            continue
        if i["level"] == "season" and row.get("band_info"):   # a long series: every season of its bar
            ns = {s["n"] for s in row["band_info"].get("seasons") or []}
            eps = [e for e in eps_by_show.get(i.get("show_key"), []) if int(e.get("season") or 0) in ns]
        elif i["level"] == "season":
            eps = eps_by_season.get(i["key"], [])
        else:
            eps = eps_by_show.get(i["key"], [])
        for e in eps:
            what[e["key"]] = ((e.get("released") or row.get("date") or "")[:10], idx, "S%d E%d" % (int(e.get("season") or 0), int(e.get("episode") or 0)))
    plays, source = [], "plex"
    if what and tautulli.plays_count():
        source = "tautulli"
        keys, uid = list(what), tautulli.tautulli_user()
        with closing(tautulli.hdb()) as c:
            for k in range(0, len(keys), 500):
                chunk = keys[k:k + 500]
                where, ids = tautulli.user_filter(uid)
                sql = "SELECT rating_key, started, duration FROM plays WHERE watched = 1 AND dup = 0 AND rating_key IN (%s)%s" % (",".join("?" * len(chunk)), where)  # nosec B608 (placeholders only)
                args = chunk + ids
                plays += [(str(rk), int(st) * 1000, max(0, int(du or 0))) for rk, st, du in c.execute(sql, args).fetchall() if st]
    if not plays and personal():   # no Tautulli: the last time Plex saw each one watched (admins only: their account)
        source = "plex"
        for k in what:
            w = plex_watched_at(items.get(k) or {})
            if plex_watched(items.get(k) or {}) and w:
                try:
                    plays.append((k, int(datetime.fromisoformat(w.replace("Z", "+00:00")).timestamp() * 1000), 0))
                except ValueError:
                    continue
    plays.sort(key=lambda x: x[1])
    out = [{"t": t, "d": what[k][0], "p": what[k][1], "l": what[k][2], "k": k, "s": min(du, 6 * 3600)} for k, t, du in plays[-6000:] if what[k][0]]
    return {"source": source, "plays": out, "total": len(what)}


def of_item(i):
    """('Collection' | 'Franchise', id, count) for a title page, or None."""
    from . import mal
    if not i:
        return None
    if i["level"] == "movie" and not i.get("anime") and i.get("tmdb"):
        c = collection_of(i["tmdb"])
        if c:
            n = len(collection(c["id"], fetch=False).get("parts") or [])
            return ("Collection", "m%s" % c["id"], n) if n >= 2 else None
        return None
    if i.get("anime") or i["level"] in ("season",):
        m = mal.mal_of(i)
        fid = mal.franchise_of(m)
        if fid:
            n = len(mal.group_ids(fid))
            return ("Franchise", "a%s" % fid, n) if n >= 2 else None
    from .library import lib
    show = i if i["level"] == "show" else lib["items"].get(i.get("show_key") or "") if i["level"] in ("season", "episode") else None
    if show and show.get("level") == "show" and not show.get("anime"):   # a TV show: the timeline of its seasons
        n = sum(1 for x in lib["items"].values() if x["level"] == "season" and x.get("show_key") == show["key"] and (x.get("season") or 0) > 0)
        return ("Timeline", "s%s" % show["key"], n) if n >= 1 else None
    return None
