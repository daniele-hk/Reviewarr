"""0.8.3 Titles added by hand: a movie or a show from TMDB that is not on the media
server, personal to the user who added it, until the same title reaches the library (then absorb() moves the user's
reviews, drafts, notes and tags to it and the manual title goes).
Manual titles never enter lib["items"] (other users read it): they live in their own tables and appear only where the
owner looks (library, To review, search, title pages), through items(), get() and children(). A show's seasons and
episodes come from TMDB in a background worker (never inside a request). Watched = a date."""
import json
import queue
import re
import threading

from .db import db
from .logs import log
from .util import mapping, listing, now, text

DDL_TITLES = """CREATE TABLE IF NOT EXISTS manual_titles (id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL COLLATE NOCASE,
                kind TEXT NOT NULL, tmdb INTEGER NOT NULL, anime INTEGER NOT NULL DEFAULT 0, added TEXT NOT NULL,
                watched_at TEXT NOT NULL DEFAULT '', data TEXT NOT NULL DEFAULT '{}', UNIQUE (owner, kind, tmdb))"""
DDL_WATCH = """CREATE TABLE IF NOT EXISTS manual_watch (owner TEXT NOT NULL COLLATE NOCASE, title_id INTEGER NOT NULL,
               season INTEGER NOT NULL, episode INTEGER NOT NULL, watched_at TEXT NOT NULL,
               PRIMARY KEY (owner, title_id, season, episode))"""
# 0.9.1: the watched dates of a title added by hand outlive it: when the file reaches the server they stay, on the
# library item (a movie seen at the cinema in December is still in December's Diary after the file arrives in February)
DDL_KEPT = """CREATE TABLE IF NOT EXISTS manual_kept (owner TEXT NOT NULL COLLATE NOCASE, item_key TEXT NOT NULL,
              watched_at TEXT NOT NULL, PRIMARY KEY (owner, item_key))"""
# 0.9.1: where a title added by hand went: its old address (an open page, a bookmark) leads to the library's page
DDL_MOVED = """CREATE TABLE IF NOT EXISTS manual_moved (owner TEXT NOT NULL COLLATE NOCASE, old_key TEXT NOT NULL,
               item_key TEXT NOT NULL, PRIMARY KEY (owner, old_key))"""
KEY_RE = re.compile(r"m(\d{1,9})(?:s(\d{1,3})(?:e(\d{1,4}))?)?")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
KINDS = ("movie", "show")
_cache = {}            # owner -> {key: record}: rebuilt after every change of that owner
_lock = threading.Lock()


MAX_TITLES = 20000   # added by hand, per user: also by an import
FULL = "You already added %d titles: remove some first" % MAX_TITLES


def _forget(who):
    with _lock:
        _cache.pop((who or "").lower(), None)


def forget_all():
    with _lock:
        _cache.clear()


# ---------------------------------------------------------------- the records (the shape of a library item)
def _base(row):
    tid, kind, tmdb_id, anime, added, watched_at, data = row
    d = mapping(json.loads(data or "{}"))
    title, year = text(d.get("title"), 300), d.get("year") if isinstance(d.get("year"), int) else ""
    imdb = text(d.get("imdb"), 20)
    label = "%s (%s)" % (title, year) if year else title
    key = "m%d" % tid
    return d, {"key": key, "level": kind, "manual": True, "title": title, "label": label, "short": label, "year": year,
               "imdb": imdb, "tmdb": str(tmdb_id), "ref": imdb or "manual:" + key, "genres": listing(d.get("genres"))[:6],
               "summary": text(d.get("summary"), 2000), "minutes": d.get("minutes") if isinstance(d.get("minutes"), int) else None,
               "released": text(d.get("released"), 10), "added": added, "anime": bool(anime), "aud": {},
               "show_key": "", "season_key": "", "season": None, "episode": None, "show_title": "", "show_imdb": "",
               "poster_path": text(d.get("poster"), 80), "backdrop_path": text(d.get("backdrop"), 80),
               "directors": listing(d.get("directors"))[:3], "actors": listing(d.get("actors"))[:4],
               "watched": bool(watched_at) if kind == "movie" else False, "watched_at": watched_at if kind == "movie" else "",
               "eps_total": None, "eps_seen": 0, "seasons_ready": bool(d.get("seasons")) or kind == "movie"}


def _records(who):
    """Every record of the user's manual titles: {key: record}, the shows with their seasons and episodes."""
    with db() as c:
        rows = c.execute("SELECT id, kind, tmdb, anime, added, watched_at, data FROM manual_titles WHERE owner = ?", (who,)).fetchall()
        seen = {}
        for tid, s, e, at in c.execute("SELECT title_id, season, episode, watched_at FROM manual_watch WHERE owner = ?", (who,)):
            seen[(tid, s, e)] = at
    out = {}
    for row in rows:
        d, r = _base(row)
        out[r["key"]] = r
        if r["level"] != "show":
            continue
        base = r["ref"]
        total = seen_n = 0
        last = ""
        for s in listing(d.get("seasons")):
            s = mapping(s)
            n = s.get("n")
            if not isinstance(n, int) or n < 0:
                continue
            sk = "%ss%d" % (r["key"], n)
            eps = [mapping(e) for e in listing(s.get("episodes")) if isinstance(mapping(e).get("n"), int)]
            s_seen = 0
            for e in eps:
                at = seen.get((row[0], n, e["n"]), "")
                ek = "%se%d" % (sk, e["n"])
                out[ek] = dict(r, key=ek, level="episode", title=text(e.get("title"), 300) or "Episode %d" % e["n"],
                               label="%s · S%02dE%02d" % (r["title"], n, e["n"]), short="S%02dE%02d" % (n, e["n"]),
                               ref="%s:s%de%d" % (base, n, e["n"]), imdb="", summary=text(e.get("summary"), 2000),
                               released=text(e.get("air"), 10), minutes=e.get("minutes") if isinstance(e.get("minutes"), int) else None,
                               show_key=r["key"], season_key=sk, season=n, episode=e["n"], show_title=r["title"], show_imdb=r["imdb"],
                               poster_path=text(e.get("still"), 80) or text(s.get("poster"), 80) or r["poster_path"],
                               watched=bool(at), watched_at=at, eps_total=None, eps_seen=0)
                if at:
                    s_seen += 1
                    last = max(last, at)
            name = "Specials" if n == 0 else "Season %d" % n
            out[sk] = dict(r, key=sk, level="season", title=text(s.get("name"), 200) or name, label="%s · %s" % (r["title"], name),
                           short=name, ref="%s:s%d" % (base, n), imdb="", show_key=r["key"], season_key="", season=n,
                           show_title=r["title"], show_imdb=r["imdb"], released=text(s.get("air"), 10),
                           poster_path=text(s.get("poster"), 80) or r["poster_path"], eps_total=len(eps), eps_seen=s_seen,
                           watched=bool(eps) and s_seen == len(eps), watched_at="")
            if n > 0:
                total += len(eps)
                seen_n += s_seen
        r.update(eps_total=total if r["seasons_ready"] else None, eps_seen=seen_n, watched=bool(total) and seen_n == total, watched_at=last)
    return out


def items(who):
    """{key: record} of the user's manual titles (cached until the next change)."""
    if not who:
        return {}
    k = who.lower()
    with _lock:
        hit = _cache.get(k)
    if hit is not None:
        return hit
    out = _records(who)
    with _lock:
        _cache[k] = out
    return out


def get(who, key):
    """One record of the user's own manual titles, or None (anyone else's key is simply not found)."""
    if not KEY_RE.fullmatch(str(key or "")):
        return None
    return items(who).get(key)


def by_ref(who, ref):
    return next((i for i in items(who).values() if i["ref"] == ref), None) if ref else None


def children(who, parent):
    """The seasons of a manual show (specials last) or the episodes of a season."""
    allr = items(who).values()
    if parent["level"] == "show":
        kids = [i for i in allr if i["level"] == "season" and i["show_key"] == parent["key"]]
        kids.sort(key=lambda i: (i["season"] == 0, i["season"]))
    elif parent["level"] == "season":
        kids = [i for i in allr if i["level"] == "episode" and i["season_key"] == parent["key"]]
        kids.sort(key=lambda i: i["episode"])
    else:
        kids = []
    return kids


def tops(who, cat=None):
    """The user's manual movies and shows, of one section of the library when cat is given."""
    out = [i for i in items(who).values() if i["level"] in KINDS]
    if cat == "anime":
        return [i for i in out if i["anime"]]
    if cat in KINDS:
        return [i for i in out if i["level"] == cat and not i["anime"]]
    return out


def everyone():
    """0.9.1: the movies and shows every user added by hand, once each and without whose they are: only what the background
    readers of ratings need (mdblist.py, omdb.py)."""
    out = {}
    try:
        with db() as c:
            rows = c.execute("""SELECT kind, tmdb, anime, json_extract(data, '$.imdb'), json_extract(data, '$.released'),
                                json_extract(data, '$.year') FROM manual_titles""").fetchall()
    except Exception:  # noqa: BLE001  (a broken row never stops the library's ratings)
        return []
    for kind, tid, anime, imdb, released, year in rows:
        out[(kind, tid)] = {"key": "", "level": kind, "manual": True, "tmdb": str(tid), "imdb": text(imdb, 20), "anime": bool(anime),
                            "released": text(released, 10), "year": year if isinstance(year, int) else None}
    return list(out.values())


# ---------------------------------------------------------------- adding, watching, removing
def in_library(kind, tmdb_id, imdb=""):
    from .library import lib
    for i in lib["items"].values():
        if i["level"] == kind and (str(i.get("tmdb") or "") == str(tmdb_id) or (imdb and i.get("imdb") == imdb)):
            return i
    return None


def _anime(genres, countries):
    from .plex import is_anime
    return is_anime(genres, countries, "")


def add(who, kind, tmdb_id, watched_at):
    """Adds a movie or a show; returns (record key, None) or (None, message). TMDB is asked once (the show's seasons
    and episodes come later, from the worker)."""
    from . import tmdb
    if kind not in KINDS:
        return None, "Unknown kind"
    if watched_at and not DATE_RE.fullmatch(watched_at):
        return None, "Unknown date"
    if not tmdb.key():
        return None, "TMDB is not set up (Settings › Integrations)"
    with db() as c:
        if c.execute("SELECT COUNT(*) FROM manual_titles WHERE owner = ?", (who,)).fetchone()[0] >= MAX_TITLES:
            return None, FULL
    if kind == "movie":
        d = tmdb.movie_info(tmdb_id)
        if not d.get("title"):
            return None, "TMDB does not know this movie"
        data = {"title": d["title"], "year": d.get("year"), "imdb": d.get("imdb") or "", "genres": d.get("genres") or [],
                "summary": d.get("overview") or "", "minutes": d.get("minutes"), "released": d.get("released") or "",
                "poster": d.get("poster") or "", "backdrop": d.get("backdrop") or "", "directors": d.get("directors") or [],
                "actors": d.get("actors") or []}
        countries = [c.get("name") for c in d.get("countries") or [] if isinstance(c, dict)]
    else:
        d = tmdb.tv_info(tmdb_id)
        if not d.get("name"):
            return None, "TMDB does not know this show"
        first = d.get("first") or ""
        data = {"title": d["name"], "year": int(first[:4]) if first[:4].isdigit() else None, "imdb": tmdb.tv_imdb(tmdb_id) or "",
                "genres": d.get("genres") or [], "summary": d.get("overview") or "", "minutes": d.get("runtime"),
                "released": first, "poster": d.get("poster") or "", "backdrop": d.get("backdrop") or "",
                "plan": [{"n": s.get("n"), "name": s.get("name") or "", "air": s.get("date") or "", "poster": s.get("poster") or ""}
                         for s in d.get("seasons_list") or [] if isinstance(s.get("n"), int)][:80]}
        countries = [c.get("name") for c in d.get("countries") or [] if isinstance(c, dict)]
    if in_library(kind, tmdb_id, data["imdb"]):
        return None, "Already in your library"
    try:
        with db() as c:
            cur = c.execute("INSERT INTO manual_titles (owner, kind, tmdb, anime, added, watched_at, data) SELECT ?,?,?,?,?,?,? "
                            "WHERE EXISTS (SELECT 1 FROM users WHERE username = ? COLLATE NOCASE)",   # deleted while TMDB was answering
                            (who, kind, int(tmdb_id), int(_anime(data["genres"], countries)), now(), watched_at or "", json.dumps(data), who))
            c.commit()
            tid = cur.lastrowid
        if cur.rowcount != 1:
            return None, "This account does not exist any more"
    except Exception:  # noqa: BLE001 (UNIQUE: added twice)
        return None, "You already added it"
    _forget(who)
    if kind == "show":
        _jobs.put((who, tid))
        _start()
    return "m%d" % tid, None


def key_for(who, kind, tmdb_id):
    """0.8.9: the key of this user's own record of a TMDB title ("m12"), or "" (a page from Discover leads to it)."""
    if kind not in KINDS or not str(tmdb_id or "").isdigit():
        return ""
    with db() as c:
        r = c.execute("SELECT id FROM manual_titles WHERE owner = ? AND kind = ? AND tmdb = ?", (who, kind, int(tmdb_id))).fetchone()
    return "m%d" % r[0] if r else ""


def add_quietly(who, kind, tmdb_id):
    """0.8.9: a request makes the title the user's own at once (not watched), in the background; a title
    already in the library or already added is left as it is."""
    if kind not in KINDS or not str(tmdb_id or "").isdigit() or key_for(who, kind, tmdb_id):
        return

    def run():
        try:
            add(who, kind, int(tmdb_id), "")
        except Exception:  # noqa: BLE001 (TMDB unreachable: the request is there all the same)
            pass
    threading.Thread(target=run, daemon=True).start()


def _title_id(key):
    m = KEY_RE.fullmatch(str(key or ""))
    return (int(m.group(1)), int(m.group(2)) if m.group(2) else None, int(m.group(3)) if m.group(3) else None) if m else (None, None, None)


def set_watched(who, key, watched_at):
    """Watched on a date ("" = not watched) for a movie, an episode, a whole season or a whole show. False when the key is not the user's."""
    if watched_at and not DATE_RE.fullmatch(watched_at):
        raise ValueError("date")
    rec = get(who, key)
    if not rec:
        return _set_kept(who, key, watched_at)
    tid, sn, ep = _title_id(key)
    with db() as c:
        if rec["level"] == "movie":
            c.execute("UPDATE manual_titles SET watched_at = ? WHERE id = ? AND owner = ?", (watched_at, tid, who))
        else:
            eps = [(i["season"], i["episode"]) for i in items(who).values()
                   if i["level"] == "episode" and i["show_key"] == "m%d" % tid and (sn is None or i["season"] == sn) and (ep is None or i["episode"] == ep)]
            for s, e in eps:
                if watched_at:
                    c.execute("INSERT OR REPLACE INTO manual_watch (owner, title_id, season, episode, watched_at) VALUES (?,?,?,?,?)", (who, tid, s, e, watched_at))
                else:
                    c.execute("DELETE FROM manual_watch WHERE owner = ? AND title_id = ? AND season = ? AND episode = ?", (who, tid, s, e))
        c.commit()
    _forget(who)
    return True


def _set_kept(who, key, watched_at):
    """0.9.1: the day of a view made before the file arrived, changed ("" = taken away) on the library's page. Only a day
    the user already has: a library title is marked watched on its servers."""
    with db() as c:
        if watched_at:
            n = c.execute("UPDATE manual_kept SET watched_at = ? WHERE owner = ? AND item_key = ?", (watched_at, who, key)).rowcount
        else:
            n = c.execute("DELETE FROM manual_kept WHERE owner = ? AND item_key = ?", (who, key)).rowcount
        c.commit()
    return n > 0


def remove(who, key):
    """Removes one of the user's manual titles (a movie or a whole show); the reviews stay in My reviews."""
    rec = get(who, key)
    if not rec or rec["level"] not in KINDS:
        return False
    tid = _title_id(key)[0]
    with db() as c:
        c.execute("DELETE FROM manual_watch WHERE owner = ? AND title_id = ?", (who, tid))
        c.execute("DELETE FROM manual_titles WHERE owner = ? AND id = ?", (who, tid))
        c.commit()
    _forget(who)
    return True


# ---------------------------------------------------------------- a show's seasons and episodes (background)
_jobs = queue.Queue()
_worker = {"t": None}


def _start():
    with _lock:
        t = _worker["t"]
        if t and t.is_alive():
            return
        _worker["t"] = threading.Thread(target=_work, name="manual-seasons", daemon=True)
        _worker["t"].start()


def _work():
    while True:
        try:
            who, tid = _jobs.get(timeout=60)
        except queue.Empty:
            return
        try:
            fetch_seasons(who, tid)
        except Exception as e:  # noqa: BLE001 (one show that fails never stops the others)
            log("library", "Titles added by hand: seasons of %s not read (%s)" % (tid, type(e).__name__), "warning")


def fetch_seasons(who, tid):
    """Reads every season of a manual show from TMDB, then marks them all watched when the show was added as watched."""
    from . import tmdb
    with db() as c:
        row = c.execute("SELECT tmdb, watched_at, data FROM manual_titles WHERE id = ? AND owner = ? AND kind = 'show'", (tid, who)).fetchone()
    if not row:
        return
    tmdb_id, watched_at, data = row
    d = mapping(json.loads(data or "{}"))
    seasons = []
    for s in listing(d.get("plan"))[:80]:
        n = s.get("n")
        try:
            r = tmdb.tmdb_get("/tv/%d/season/%d" % (int(tmdb_id), int(n)), language="en-US")
        except Exception:  # noqa: BLE001
            continue
        eps = [{"n": e.get("episode_number"), "title": text(e.get("name"), 300), "air": text(e.get("air_date"), 10),
                "summary": text(e.get("overview"), 2000), "still": text(e.get("still_path"), 80),
                "minutes": e.get("runtime") if isinstance(e.get("runtime"), int) else None}
               for e in listing(r.get("episodes"))[:500] if isinstance(e.get("episode_number"), int)]
        seasons.append(dict(s, episodes=eps))
    d["seasons"] = seasons
    with db() as c:
        c.execute("UPDATE manual_titles SET data = ? WHERE id = ? AND owner = ?", (json.dumps(d), tid, who))
        if watched_at:
            for s in seasons:
                for e in s["episodes"]:
                    c.execute("INSERT OR IGNORE INTO manual_watch (owner, title_id, season, episode, watched_at) VALUES (?,?,?,?,?)",
                              (who, tid, s["n"], e["n"], watched_at))
        c.commit()
    _forget(who)


# ---------------------------------------------------------------- the same title reached the library
MOVED = (("reviews", "plex_key"), ("review_older", None), ("draft_more", None), ("drafts", "item_key"), ("notes", "item_key"), ("tags", None))


def kept(who):
    """[(library item key, watched date)] of the titles added by hand that reached the library (0.9.1)."""
    with db() as c:
        return c.execute("SELECT item_key, watched_at FROM manual_kept WHERE owner = ?", (who,)).fetchall()


def moved_to(who, key):
    """The library key a title of this user went to, or ""."""
    with db() as c:
        r = c.execute("SELECT item_key FROM manual_moved WHERE owner = ? AND old_key = ?", (who, key)).fetchone()
    return r[0] if r else ""


def seen_elsewhere(who, item):
    """The day this user watched a movie or an episode away from the servers (YYYY-MM-DD), or ""."""
    if not who or not item or item.get("level") not in ("movie", "episode") or item.get("external"):
        return ""
    if item.get("manual"):
        at = item.get("watched_at") or ""
    else:
        with db() as c:
            r = c.execute("SELECT watched_at FROM manual_kept WHERE owner = ? AND item_key = ?", (who, item["key"])).fetchone()
        at = r[0] if r else ""
    return at[:10] if DATE_RE.fullmatch(at[:10]) else ""


def absorb(lib_items):
    """After a scan: every manual title now in the library hands the user's data over to it, then goes. Returns how many."""
    with db() as c:
        rows = c.execute("SELECT id, owner, kind, tmdb, data FROM manual_titles").fetchall()
    gone = 0
    for tid, who, kind, tmdb_id, data in rows:
        imdb = text(mapping(json.loads(data or "{}")).get("imdb"), 20)
        target = next((i for i in lib_items.values() if i["level"] == kind and
                       (str(i.get("tmdb") or "") == str(tmdb_id) or (imdb and i.get("imdb") == imdb))), None)
        if not target:
            continue
        mine = {k: r for k, r in items(who).items() if k == "m%d" % tid or r.get("show_key") == "m%d" % tid}
        moves = []
        for r in mine.values():
            if r["level"] in KINDS:
                moves.append((r["ref"], target, r))
            else:
                lv = [i for i in lib_items.values() if i["level"] == r["level"] and i.get("show_key") == target["key"] and i.get("season") == r["season"]
                      and (r["level"] == "season" or i.get("episode") == r["episode"])]
                if lv:
                    moves.append((r["ref"], lv[0], r))
        with db() as c:
            for old, new, r in moves:
                at = r.get("watched_at") or ""
                c.execute("INSERT OR REPLACE INTO manual_moved (owner, old_key, item_key) VALUES (?,?,?)", (who, r["key"], new["key"]))
                if r["level"] in ("movie", "episode") and DATE_RE.fullmatch(at):
                    c.execute("INSERT OR REPLACE INTO manual_kept (owner, item_key, watched_at) VALUES (?,?,?)", (who, new["key"], at))
                if old == new["ref"]:
                    continue
                for table, keycol in MOVED:
                    if keycol:
                        c.execute("UPDATE OR IGNORE %s SET ref = ?, %s = ? WHERE owner = ? AND ref = ?" % (table, keycol),  # nosec B608 (fixed names)
                                  (new["ref"], new["key"], who, old))
                    else:
                        c.execute("UPDATE OR IGNORE %s SET ref = ? WHERE owner = ? AND ref = ?" % table, (new["ref"], who, old))  # nosec B608
            c.execute("DELETE FROM manual_watch WHERE owner = ? AND title_id = ?", (who, tid))
            c.execute("DELETE FROM manual_titles WHERE id = ?", (tid,))
            c.commit()
        _forget(who)
        gone += 1
    if gone:
        log("library", "Titles added by hand: %d reached the library and moved there" % gone)
    return gone
