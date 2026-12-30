"""News, part A: what happened, worked out from data Reviewarr already reads (no articles).

- Your shows: renewed, cancelled, ended, a new season with a date (TMDB status of the shows in the library,
  compared with what it was at the previous check; the first check only takes a picture, so nothing old floods in).
- Out this week in cinemas (your country), trending this week (TMDB), this anime season (MyAnimeList).
The lists are cached for six hours."""
import os
import re
import threading
import time
from datetime import date, datetime, timedelta

from .db import db
from .util import CACHE_DIR, now, read_json, safe_error, write_json

STATE_PATH = os.path.join(CACHE_DIR, "news_state.json")
RETRY = 300   # a source that failed is asked again after five minutes, not at every visit
_lists = {}   # name -> (read at, value, seconds it is good for)
_busy = set()
_lists_lock = threading.Lock()
_lock = threading.Lock()
_tick = {"at": 0.0}
_aw_lock = threading.Lock()
ENDED = {"Ended", "Canceled", "Cancelled"}


def add(kind, title, body, link, poster, dkey, ref=""):
    with db() as c:
        try:
            c.execute("INSERT INTO news (at, kind, title, body, link, poster, dkey, ref) VALUES (?,?,?,?,?,?,?,?)",
                      (now(), kind, title[:200], body[:600], link[:300], poster[:300], dkey[:200], ref[:40]))
            c.commit()
            return True
        except Exception:  # noqa: BLE001  already there
            return False


def watch_shows():
    """Compares the TMDB status of every show in the library with the last picture taken."""
    from .library import img_url, lib
    from .tmdb import ONGOING, tmdb_cache
    old = read_json(STATE_PATH, None)
    first = old is None
    old = old or {}
    snap, made = {}, 0
    for i in list(lib["items"].values()):
        if i["level"] != "show" or not i.get("imdb"):
            continue
        e = tmdb_cache["shows"].get(i["imdb"]) or {}
        st, nxt = e.get("status") or "", e.get("next") or ""
        if not st:
            continue
        snap[i["imdb"]] = {"status": st, "next": nxt}
        if first or i["imdb"] not in old:
            continue
        was = old[i["imdb"]]
        link, poster, t = "#/title/" + i["key"], img_url(i), i["title"]
        if st in ONGOING and was["status"] in ENDED:
            made += add("renewed", "%s is back" % t, "It was %s: now it is %s." % (was["status"].lower(), st.lower()), link, poster, "renewed:%s:%s" % (i["imdb"], st), i["key"])
        elif st in ("Canceled", "Cancelled") and was["status"] not in ENDED:
            made += add("cancelled", "%s was cancelled" % t, "No more seasons are planned.", link, poster, "cancelled:%s" % i["imdb"], i["key"])
        elif st == "Ended" and was["status"] in ONGOING:
            made += add("ended", "%s has ended" % t, "The last season is out: the story is complete.", link, poster, "ended:%s" % i["imdb"], i["key"])
        if nxt and not was.get("next"):
            ep = e.get("next_ep") or {}
            made += add("dated", "%s: new episodes on %s" % (t, datetime.strptime(nxt, "%Y-%m-%d").strftime("%d %B %Y")),
                        "Season %s, episode %s%s." % (ep.get("season") or "?", ep.get("episode") or "?", " · " + ep["name"] if ep.get("name") else ""),
                        link, poster, "dated:%s:%s" % (i["imdb"], nxt), i["key"])
    write_json(STATE_PATH, snap)
    return made


def tick(force=False):
    """Scheduler: every six hours (or at once when forced)."""
    if not force and time.time() - _tick["at"] < 6 * 3600:
        return 0
    if not _lock.acquire(blocking=False):
        return 0
    try:
        _tick["at"] = time.time()
        made = watch_shows()
        with db() as c:   # news older than 90 days go away
            c.execute("DELETE FROM news WHERE at < ?", ((datetime.utcnow() - timedelta(days=90)).isoformat(timespec="seconds"),))
            c.commit()
        return made
    finally:
        _lock.release()


def rows(limit=200):   # 0.8.7: the board shows 14, "All N ›" the rest
    with db() as c:
        got = c.execute("SELECT id, at, kind, title, body, link, poster, ref, dkey FROM news ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    r, dkeys = [g[:8] for g in got], [g[8] for g in got]
    from .library import any_item, img_url, lib
    shows = {}
    for it in (lib.get("items") or {}).values():
        if it.get("level") == "show" and it.get("imdb"):
            shows.setdefault(it["imdb"], it)
    out = []
    for x, dkey in zip(r, dkeys):
        d = dict(zip(("id", "at", "kind", "title", "body", "link", "poster", "ref"), x))
        i = any_item(d["ref"]) if d["ref"] else None
        m = re.match(r"(?:renewed|cancelled|ended|dated):(tt\d{1,12})", dkey or "")
        if (not i or i.get("level") != "show") and m:   # a key from an older library: the show by its IMDb id
            i = shows.get(m.group(1))
        if i:   # 0.8.13: the poster and link of the title as the library has it now (keys and pictures change)
            d.update(poster=img_url(i) or d["poster"], link="#/title/" + i["key"])
        out.append(d)
    return out


def _cached(name, fn, ttl=6 * 3600):
    """The list kept under name. An old one (or the last error) shows at once while it is read again behind it: only the very
    first read waits."""
    with _lists_lock:
        hit = _lists.get(name)
        if hit and time.time() - hit[0] < hit[2]:
            return hit[1]
        start = bool(hit) and name not in _busy
        if start:
            _busy.add(name)
    if not hit:
        return _read(name, fn, ttl, None)
    if start:
        threading.Thread(target=_again, args=(name, fn, ttl, hit[1]), daemon=True, name="spotlight").start()
    return hit[1]


def _again(name, fn, ttl, old):
    try:
        _read(name, fn, ttl, old)
    finally:
        with _lists_lock:
            _busy.discard(name)


def _read(name, fn, ttl, old):
    """Reads the list and keeps it. A failure keeps the last good list (or the error) for five minutes."""
    try:
        val, keep = fn(), ttl
    except Exception as e:  # noqa: BLE001
        val, keep = old if old and not old.get("error") else {"items": [], "error": safe_error(e)}, RETRY
    with _lists_lock:
        _lists[name] = (time.time(), val, keep)
    return val


def trending():
    from . import tmdb
    if not tmdb.key():
        return {"items": [], "error": ""}

    def load():
        d = tmdb.tmdb_get("/trending/all/week", language="en-US")
        out = []
        for r in (d.get("results") or [])[:18]:
            kind = r.get("media_type")
            if kind not in ("movie", "tv"):
                continue
            when = (r.get("release_date") or r.get("first_air_date") or "")[:10]
            # the rating is TMDB's until OMDb (IMDb ratings) is connected; the title always opens on IMDb (TMDB when IMDb does not know it)
            out.append({"kind": kind, "tmdb": r["id"], "title": r.get("title") or r.get("name") or "", "date": when, "year": when[:4],
                        "poster": ("/api/tmdb-img?p=" + r["poster_path"]) if r.get("poster_path") else "", "vote": r.get("vote_average") or None,
                        "link": "/go/imdb?kind=%s&tmdb=%s" % (kind, r["id"])})
        return {"items": out, "error": ""}
    return _cached("trending", load)


def this_week(region):
    from . import tmdb
    if not tmdb.key():
        return {"items": [], "error": ""}
    t = tmdb.theaters(region)   # the same list as Soon in theaters (built in the background)
    today, end = date.today().isoformat(), (date.today() + timedelta(days=7)).isoformat()
    return {"items": [dict(m, link="#/title/tmdb:movie:%s" % m["tmdb"], poster=("/api/tmdb-img?p=" + m["poster"]) if m.get("poster") else "")
                      for m in t["items"] if today <= m["date"] <= end][:12], "error": t.get("error", ""), "building": t.get("building")}


AWARDS = {
    "oscars": ("Academy Award for Best Picture", "Best Picture · Academy Awards", "movie"),
    "emmy_drama": ("Primetime Emmy Award for Outstanding Drama Series", "Outstanding Drama Series · Emmys", "tv"),
    "emmy_comedy": ("Primetime Emmy Award for Outstanding Comedy Series", "Outstanding Comedy Series · Emmys", "tv"),
}


def awards(which):
    """The last winners of an award (Wikidata), with their TMDB poster; cached a week."""
    from . import extras, tmdb
    if which not in AWARDS:
        return {"items": [], "error": ""}
    label, title, kind = AWARDS[which]

    def all_rows():   # the three awards in one query (Wikidata is asked once a week, not three times)
        q = """SELECT ?al ?w ?wLabel ?imdb ?time WHERE { VALUES ?al { %s } ?a rdfs:label ?al . ?w p:P166 ?st . ?st ps:P166 ?a ; pq:P585 ?time .
               FILTER(YEAR(?time) >= %d) OPTIONAL { ?w wdt:P345 ?imdb } SERVICE wikibase:label { bd:serviceParam wikibase:language "en". } }
               ORDER BY DESC(?time)""" % (" ".join('"%s"@en' % a[0] for a in AWARDS.values()), date.today().year - 20)
        rows = extras._sparql(q).get("results", {}).get("bindings", [])
        return {"rows": rows}

    def load():
        with _aw_lock:   # the three lists ask together: only the first one queries
            allr = _cached("awards:all", all_rows, ttl=7 * 86400)
        if allr.get("error"):
            raise RuntimeError(allr["error"])
        rows = [r for r in allr.get("rows") or [] if r.get("al", {}).get("value") == label]
        out, seen = [], set()
        for r in rows:
            imdb = r.get("imdb", {}).get("value", "")
            year = r.get("time", {}).get("value", "")[:4]
            name = r.get("wLabel", {}).get("value", "")
            if not re.fullmatch(r"tt[0-9]{5,12}", imdb) or imdb in seen:   # people (producers) get the award too: only titles
                continue
            seen.add(imdb)
            poster, tid = "", None
            if tmdb.key():
                try:
                    f = tmdb.tmdb_get("/find/" + imdb, external_source="imdb_id")
                    hit = (f.get("movie_results") or f.get("tv_results") or [None])[0]
                    if hit:
                        tid, poster = hit.get("id"), hit.get("poster_path") or ""
                        name = hit.get("title") or hit.get("name") or name
                except Exception:  # noqa: BLE001
                    pass
            if re.fullmatch(r"Q\d+", name or ""):
                continue
            out.append({"kind": kind, "title": name, "year": year, "award_year": year, "imdb": imdb, "tmdb": tid,
                        "poster": ("/api/tmdb-img?p=" + poster) if poster else "",
                        "link": "https://www.imdb.com/title/%s/" % imdb if imdb else ""})
            if len(out) >= 12:
                break
        return {"items": out, "error": "", "title": title}
    return _cached("awards:" + which, load, ttl=7 * 86400)


def anime_season():
    from . import discover, mal
    from .colls import mal_img
    season, year = discover.season_of()[0]   # 0.9.7: the same season as Discover

    def load():
        if mal.source() == "api":
            rows_ = mal._api("/anime/season/%d/%s" % (year, season.lower()), sort="anime_num_list_users", limit=24,
                             fields="id,title,alternative_titles,start_date,mean,num_scoring_users,media_type,status,num_episodes,main_picture").get("data") or []
            items = [mal._norm_api(dict(r["node"], related_anime=[])) for r in rows_]
        else:
            items = [mal._norm_jikan(dict(r, relations=[])) for r in (mal._jikan("/seasons/now", limit=24).get("data") or [])]
        return {"items": [{"mal": e["id"], "title": e.get("title_en") or e["title"], "kind": e["type"], "score": e["score"],
                           "episodes": e["episodes"], "poster": mal_img(e.get("picture")), "link": "https://myanimelist.net/anime/%s" % e["id"]}
                          for e in items], "error": "", "season": "%s %d" % (season.title(), year)}
    return _cached("anime:%s:%d" % (season, year), load)
