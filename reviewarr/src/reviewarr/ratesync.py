"""0.8.14 Tools › Ratings sync for every user. Each user uploads their own ratings export (IMDb, Letterboxd
or Trakt): one file per user (its name comes from a hash of the user name, never from the uploaded file), seen only by
that user. Ratings go only to the accounts that user linked, always with their own link: Plex and Silo get the number,
Jellyfin and Emby Like / Dislike from the user's thresholds (Settings › Reviews). An admin without a Plex link of their
own writes on the Plex server account, as before 0.8.14. Every request goes through the servers' clients (netguard).
"""
import csv
import hashlib
import io
import os
import re
import threading

from .db import db
from .logs import log
from .util import CSV_META_PATH, CSV_PATH, DATA, SKIP_PATH, now, plain_title, read_json, safe_error, write_file

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 50000
MAX_COLS = 100     # the known exports have fewer than 20
SOURCES = {"imdb": "IMDb", "letterboxd": "Letterboxd", "trakt": "Trakt"}
TRAKT_RATING = ("rating", "my_rating", "user_rating", "your_rating")
WANTED = {"const", "title", "title type", "year", "your rating", "name", "rating", "type", "imdb_id", "imdb", *TRAKT_RATING}   # the columns read
DIR = os.path.join(DATA, "ratingsync")
SERVERS = ("plex", "silo", "jellyfin", "emby")
FIELD = {"plex": "px", "silo": "si", "jellyfin": "jf", "emby": "em"}
THUMBS = ("jellyfin", "emby")
NAMES = {"plex": "Plex", "silo": "Silo", "jellyfin": "Jellyfin", "emby": "Emby"}
# 0.8.14: what each server takes a rating of. Silo rates whole movies and shows only (an episode answers 404, a season
# is Reviewarr's own); a row it cannot take is never something to do there.
LEVELS_OF = {"silo": ("movie", "show")}


def takes(server, item):
    lv = LEVELS_OF.get(server)
    return bool(item.get(FIELD[server])) and (lv is None or item.get("level") in lv)

DDL = ("""CREATE TABLE IF NOT EXISTS sync_files (owner TEXT NOT NULL COLLATE NOCASE PRIMARY KEY, name TEXT NOT NULL DEFAULT '',
           at TEXT NOT NULL DEFAULT '')""",
       """CREATE TABLE IF NOT EXISTS sync_skips (owner TEXT NOT NULL COLLATE NOCASE, id TEXT NOT NULL, rating INTEGER NOT NULL,
           PRIMARY KEY (owner, id))""",
       # the user's own rating on each linked server, read with their link (Plex: the number, Jellyfin / Emby: 1 Like, 0 Dislike)
       """CREATE TABLE IF NOT EXISTS media_ratings (owner TEXT NOT NULL COLLATE NOCASE, server TEXT NOT NULL, ext TEXT NOT NULL,
           value REAL NOT NULL, PRIMARY KEY (owner, server, ext))""")

_lock = threading.Lock()
_cache = {}   # owner (lower) -> (mtime, rows, format)


# ---------------------------------------------------------------- the export file
def csv_format(header):
    """Which export a CSV is, from its header row: 'imdb', 'letterboxd', 'trakt' or '' (unknown)."""
    cols = {c.strip().lower() for c in next(csv.reader([header or ""]), [])}
    if {"const", "your rating"} <= cols:
        return "imdb"
    if {"letterboxd uri", "name", "rating"} <= cols:
        return "letterboxd"
    if ("imdb_id" in cols or "imdb" in cols) and any(c in cols for c in TRAKT_RATING):
        return "trakt"
    return ""


norm_title = plain_title


def _own_id(title, year):
    """The name a row without an IMDb id is remembered by (the skips): the one of before for titles in our letters."""
    old = re.sub(r"[^0-9a-z]+", " ", (title or "").lower()).strip()
    return "lb:%s:%s" % ((old if old and all(ord(ch) < 0x250 or not ch.isalnum() for ch in title) else norm_title(title) or title.strip())[:120], year)


def _records(f):
    """{column: value} of each row, only the columns used here. Not csv.DictReader: it fills every missing column of
    every row, so a small file with a very wide first row took minutes."""
    rows = csv.reader(f)
    head = next(rows, [])
    if len(head) > MAX_COLS:
        return
    cols = {h.strip().lower(): n for n, h in enumerate(head) if h.strip().lower() in WANTED}
    for row in rows:
        if row:
            yield {h: row[n].strip() for h, n in cols.items() if n < len(row)}


def parse(f, fmt):
    out = []
    for n, r in enumerate(_records(f)):
        if n >= MAX_ROWS:
            break
        try:
            if fmt == "imdb":
                rating = int(float(r["your rating"]))
                imdb, title, kind, year = r.get("const", ""), r.get("title", ""), r.get("title type", ""), r.get("year", "")
            elif fmt == "letterboxd":   # half stars from 0.5 to 5: twice that on the 1-10 scale
                rating = int(float(r["rating"]) * 2 + 0.5)
                imdb, title, kind, year = "", r.get("name", ""), "movie", r.get("year", "")
            else:
                kind = r.get("type", "").lower()
                if kind and kind not in ("movie", "show"):
                    continue    # seasons and episodes: only whole titles get a server rating here
                rating = int(float(next(r[c] for c in TRAKT_RATING if r.get(c))))
                imdb, title, year = r.get("imdb_id") or r.get("imdb", ""), r.get("title", ""), r.get("year", "")
        except (KeyError, ValueError, TypeError, OverflowError, StopIteration):
            continue
        if not 1 <= rating <= 10:
            continue
        imdb = imdb if re.fullmatch(r"tt\d{5,12}", imdb or "") else ""
        year = year[:4] if re.fullmatch(r"\d{4}", year[:4]) else ""
        if not imdb and not title:
            continue
        out.append({"id": imdb or _own_id(title, year), "imdb": imdb, "imdb_rating": rating,
                    "imdb_title": title[:300], "type": kind[:40], "year": year})
    return out


def near_year(item, year):
    """Fallback when the years differ: the only movie of the library with that title, one year apart at most
    (a film out at the turn of the year often carries a different year on Letterboxd and on the server), or no year."""
    a = str(item.get("year") or "")
    if not year or not a.isdigit():
        return True
    return abs(int(a) - int(year)) <= 1


def path_of(owner):
    """The user's own file: named from a hash of the user name (no name, no path from the browser)."""
    return os.path.join(DIR, hashlib.sha256(owner.lower().encode("utf-8")).hexdigest()[:40] + ".csv")


def check(raw):
    """(text, error) of an uploaded file: size, UTF-8, a known header, whole records, at most MAX_ROWS rows."""
    if len(raw) > MAX_BYTES:
        return None, "The file is too large (at most 10 MB)"
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None, "Not a valid CSV file (save it as UTF-8)"
    if not csv_format(io.StringIO(text, newline="").readline()):
        return None, "This does not look like a ratings export from IMDb, Letterboxd or Trakt (unknown columns in the first row)"
    try:   # the whole file is read before it is kept: real records (a review over several lines is one row), no broken cells
        for n, row in enumerate(csv.reader(io.StringIO(text, newline="")), 1):
            if n == 1 and len(row) > MAX_COLS:
                return None, "Too many columns (at most %d)" % MAX_COLS
            if n > MAX_ROWS + 1:
                return None, "Too many rows (at most %s)" % format(MAX_ROWS, ",")
    except csv.Error:
        return None, "Not a valid CSV file (a cell is too long or a quote is not closed)"
    return text, ""


def store(owner, raw, name):
    os.makedirs(DIR, exist_ok=True)
    with _lock:
        write_file(path_of(owner), raw)
        _cache.pop(owner.lower(), None)
    with db() as c:
        c.execute("INSERT OR REPLACE INTO sync_files (owner, name, at) VALUES (?,?,?)", (owner, name, now()))
        c.commit()


def remove(owner):
    """The user's file goes, with what they skipped. OSError when the file is still there: who asked must know."""
    with _lock:
        try:
            os.remove(path_of(owner))
        except FileNotFoundError:
            pass
        _cache.pop(owner.lower(), None)
    with db() as c:
        c.execute("DELETE FROM sync_files WHERE owner = ?", (owner,))
        c.execute("DELETE FROM sync_skips WHERE owner = ?", (owner,))
        c.commit()


def forget(owner):
    """A user deleted: their file and their ratings read from the servers (the rows go with USER_TABLES too)."""
    remove(owner)
    with db() as c:
        c.execute("DELETE FROM media_ratings WHERE owner = ?", (owner,))
        c.commit()


def _adopt_old(owner):
    """Before 0.8.14 there was one file for the whole Reviewarr, used by admins: the first admin who opens the tool
    takes it over (with what was skipped), once."""
    if not os.path.exists(CSV_PATH):
        return
    os.makedirs(DIR, exist_ok=True)
    with _lock:
        if not os.path.exists(CSV_PATH) or os.path.exists(path_of(owner)):
            return
        os.replace(CSV_PATH, path_of(owner))
        _cache.pop(owner.lower(), None)
    meta = read_json(CSV_META_PATH, {})
    skips = read_json(SKIP_PATH, {})
    with db() as c:
        c.execute("INSERT OR REPLACE INTO sync_files (owner, name, at) VALUES (?,?,?)",
                  (owner, str(meta.get("name") or "ratings.csv")[:100], str(meta.get("at") or now())[:40]))
        c.executemany("INSERT OR REPLACE INTO sync_skips (owner, id, rating) VALUES (?,?,?)",
                      [(owner, str(k)[:200], int(v)) for k, v in skips.items() if isinstance(v, (int, float))][:MAX_ROWS])
        c.commit()
    for p in (CSV_META_PATH, SKIP_PATH):
        try:
            os.remove(p)
        except OSError:
            pass
    log("app", "Ratings sync: the shared ratings file now belongs to %s" % owner)


def meta(owner, admin=False):
    """{name, at} of the user's file, or {} without one."""
    if admin:
        _adopt_old(owner)
    if not os.path.exists(path_of(owner)):
        return {}
    with db() as c:
        r = c.execute("SELECT name, at FROM sync_files WHERE owner = ?", (owner,)).fetchone()
    return {"name": (r[0] if r else "") or "ratings.csv", "at": r[1] if r else ""}


def _load(owner):
    """Parses the user's file once per change (no library matching here). A broken file reads as empty, never a 500."""
    p = path_of(owner)
    try:
        mtime = os.path.getmtime(p)
    except OSError:
        return [], ""
    k = owner.lower()
    hit = _cache.get(k)
    if hit and hit[0] == mtime:
        return hit[1], hit[2]
    try:
        with open(p, encoding="utf-8-sig", newline="") as f:
            fmt = csv_format(f.readline())
            f.seek(0)
            rows = parse(f, fmt) if fmt else []
    except (OSError, UnicodeDecodeError, csv.Error):
        fmt, rows = "", []
    with _lock:
        if len(_cache) > 50:
            _cache.clear()
        _cache[k] = (mtime, rows, fmt)
    return rows, fmt


def source(owner):
    return SOURCES.get(_load(owner)[1], "")


def read_rows(owner):
    """The rows of the user's export. Letterboxd has no IMDb ids: its movies are matched by title and year."""
    from .library import lib
    rows, fmt = _load(owner)
    if fmt != "letterboxd":
        return rows
    by_t = {}
    for i in lib["items"].values():
        if i["level"] == "movie" and i.get("imdb"):
            by_t.setdefault(norm_title(i["title"]) or None, []).append(i)
    by_t.pop(None, None)
    out = []
    for r in rows:
        cands = by_t.get(norm_title(r["imdb_title"]), [])
        hit = [i for i in cands if str(i.get("year") or "") == r["year"]] or (cands if len(cands) == 1 and near_year(cands[0], r["year"]) else [])
        out.append(dict(r, imdb=hit[0]["imdb"]) if len(hit) == 1 else r)
    return out


def skipped(owner):
    with db() as c:
        return dict(c.execute("SELECT id, rating FROM sync_skips WHERE owner = ?", (owner,)))


def set_skips(owner, rows, add):
    with db() as c:
        for r in rows:
            if add:
                c.execute("INSERT OR REPLACE INTO sync_skips (owner, id, rating) VALUES (?,?,?)", (owner, r["id"], int(r["imdb_rating"])))
            else:
                c.execute("DELETE FROM sync_skips WHERE owner = ? AND id = ?", (owner, r["id"]))
        c.commit()


# ---------------------------------------------------------------- the user's servers
def targets(owner, admin):
    """{server: how to write} of the servers this user's ratings may go to: Plex ('' = the server account, admins
    without a Plex link of their own only), Silo (key, profile), Jellyfin / Emby (True)."""
    from . import medialinks, plex, silo
    out = {}
    linked = {lk["server"] for lk in medialinks.links_of(owner)}
    if plex.configured():
        key = medialinks.plex_key_of(owner) if "plex" in linked else ""
        if key or (admin and "plex" not in linked):
            out["plex"] = key
    if "silo" in linked and silo.SERVER.configured():
        r = medialinks.silo_rater(owner)
        if r:
            out["silo"] = r
    for s in THUMBS:
        if s in medialinks.thumb_servers(owner) and medialinks.MB[s].configured():
            out[s] = True
    return out


def remember(owner, server, ext, value):
    """The user's own rating on a server, kept at once after Reviewarr set it (None: removed)."""
    with db() as c:
        if value is None:
            c.execute("DELETE FROM media_ratings WHERE owner = ? AND server = ? AND ext = ?", (owner, server, str(ext)))
        else:
            c.execute("INSERT OR REPLACE INTO media_ratings (owner, server, ext, value) VALUES (?,?,?,?)", (owner, server, str(ext), float(value)))
        c.commit()


def keep_read(owner, server, ratings, account=None):
    """After a read of the user's link: their ratings there ({ext: value}). account: the one that was read; when another one
    is linked now, or none, these ratings are nobody's."""
    with db() as c:
        if account is not None:
            c.execute("BEGIN IMMEDIATE")
            if c.execute("SELECT account_id, linked FROM media_links WHERE owner = ? AND server = ?", (owner, server)).fetchone() != tuple(account):
                return
        c.execute("DELETE FROM media_ratings WHERE owner = ? AND server = ?", (owner, server))
        c.executemany("INSERT OR REPLACE INTO media_ratings (owner, server, ext, value) VALUES (?,?,?,?)",
                      [(owner, server, str(k), float(v)) for k, v in ratings.items()])
        c.commit()


def thumb_of(owner, rating, th=None):
    """Like (1), Dislike (0) or None (no thumb) for a 1-10 rating, from the user's thresholds (th: already read)."""
    from . import ai
    th = th or ai.ai_prefs(owner)
    return 1.0 if rating >= th["like_from"] else (0.0 if rating <= th["dislike_upto"] else None)


class Now:
    """What this user has on each server now: read once per request."""

    def __init__(self, owner, tg):
        self.owner, self.tg, self.warn = owner, tg, ""
        with db() as c:
            rows = c.execute("SELECT server, ext, value FROM media_ratings WHERE owner = ?", (owner,)).fetchall()
        self.db = {(s, e): v for s, e, v in rows}
        self.th = None   # 0.8.19: the Like / Dislike thresholds, read once (each row read them from the database: ~1 s)
        self.silo = {}
        if "silo" in tg:
            from . import silowl
            try:
                self.silo = {k: float(v[0]) for k, v in (silowl.ratings(owner) or {}).items()}
            except Exception as e:  # noqa: BLE001  the other servers still compare
                self.warn = safe_error(e, "Silo did not answer: ")
                self.silo = None

    def of(self, server, item):
        ext = str(item.get(FIELD[server]) or "")
        if server == "plex" and self.tg.get("plex") == "":
            return item.get("rating")   # the server account's rating, kept in the library
        if server == "silo":
            return None if self.silo is None else self.silo.get(ext)
        return self.db.get((server, ext))


def entries(owner, tg, now_, items, rating):
    """[{server, name, ext, key, now, want, same}] for each of the user's servers that has one of these titles."""
    out, seen = [], set()
    for i in items:
        for s in SERVERS:
            ext = str(i.get(FIELD[s]) or "")
            if s not in tg or not takes(s, i) or (s, ext) in seen:
                continue
            seen.add((s, ext))
            cur = now_.of(s, i)
            if s in THUMBS and now_.th is None:
                from . import ai
                now_.th = ai.ai_prefs(owner)
            want = thumb_of(owner, rating, now_.th) if s in THUMBS else float(rating)
            same = (cur is None and want is None) if s in THUMBS and want is None else (cur is not None and want is not None and abs(float(cur) - want) < 0.01)
            out.append({"server": s, "name": NAMES[s], "ext": ext, "key": i["key"], "now": cur, "want": want, "same": same,
                        "unknown": s == "silo" and now_.silo is None})
    return out


def _items_by_imdb():
    from .library import lib
    by = {}
    for i in lib["items"].values():
        if i.get("imdb") and i["level"] in ("movie", "show", "episode") and not i.get("manual") and not i.get("external"):
            by.setdefault(i["imdb"], []).append(i)
    return by


def build(owner, admin, servers=None):
    """(rows, targets, warning). servers: the ones the user keeps for this run (None: every one)."""
    from .library import status_of
    tg = targets(owner, admin)
    if servers is not None:
        tg = {k: v for k, v in tg.items() if k in servers}
    now_ = Now(owner, tg)
    by = _items_by_imdb()
    skips = skipped(owner)
    rows = []
    for r in read_rows(owner):
        row = dict(r)
        items = by.get(r["imdb"], []) if r["imdb"] else []
        row["key"] = items[0]["key"] if items else ""
        row["title"] = items[0]["label"] if items else r["imdb_title"]
        row["watched"] = any(status_of(i) == "watched" for i in items)
        row["servers"] = [{k: e[k] for k in ("server", "name", "key", "now", "want", "same", "unknown")} for e in entries(owner, tg, now_, items, r["imdb_rating"])]
        if not items:
            row["status"] = "missing"
        elif not row["servers"]:
            row["status"] = "nowhere"
        elif all(e["same"] for e in row["servers"]):
            row["status"] = "same"
        elif skips.get(r["id"]) == r["imdb_rating"]:
            row["status"] = "skipped"
        elif all(e["now"] is None for e in row["servers"]):
            row["status"] = "new"
        else:
            row["status"] = "diff"
        rows.append(row)
    return rows, tg, now_.warn


def write(owner, tg, server, item, rating):
    """One rating to one server, with the user's own link. Returns what was set ('' = nothing to change)."""
    from . import medialinks, plex, silo, silowl
    ext = str(item.get(FIELD[server]) or "")
    if server == "plex":
        key = tg["plex"]
        plex.rate(ext, rating, token=key or None)
        if key:
            remember(owner, "plex", ext, rating)
        else:
            item["rating"] = float(rating)
        return "rating"
    if server == "silo":
        silo.SERVER.set_rating(tg["silo"][0], tg["silo"][1], ext, int(round(rating)))
        silowl.forget(owner)
        return "rating"
    likes = thumb_of(owner, rating)
    from .jellyfin import device_of
    token, uid = medialinks.link_token(owner, server)
    medialinks.MB[server].set_like(uid, token, device_of(owner), ext, None if likes is None else likes == 1.0)
    remember(owner, server, ext, likes)
    return "like" if likes == 1.0 else "dislike" if likes == 0.0 else "none"


def why(server, e):
    code = getattr(e, "code", None)
    from .jellyfin import NoThumbs
    if isinstance(e, NoThumbs):
        return str(e)
    if code in (401, 403):
        return "%s refused your link (link it again in Settings › My servers)" % NAMES[server]
    return safe_error(e, NAMES[server] + ": ")


def apply(owner, admin, ids, servers, only_watched):
    """Copies the file's ratings of these rows to the user's servers. {done: {server: n}, likes, dislikes, blocked, errors}."""
    from .library import lib, save_lib
    rows, tg, _w = build(owner, admin, servers)
    done, likes, dislikes, blocked, errors = {}, 0, 0, 0, []
    for row in rows:
        if row["id"] not in ids or row["status"] in ("missing", "nowhere", "same"):
            continue
        if only_watched and not row["watched"]:
            blocked += 1
            continue
        for e in row["servers"]:
            if e["same"]:
                continue
            item = lib["items"].get(e["key"])
            if item is None:
                continue
            try:
                got = write(owner, tg, e["server"], item, row["imdb_rating"])
            except Exception as ex:  # noqa: BLE001
                if len(errors) < 20:
                    errors.append("%s · %s" % (row["title"], why(e["server"], ex)))
                continue
            done[e["name"]] = done.get(e["name"], 0) + 1
            likes += got == "like"
            dislikes += got == "dislike"
    if "plex" in tg and tg["plex"] == "":
        save_lib()
    n = sum(done.values())
    log("app", "Ratings sync for %s: %d ratings written (%s), %d left out, %d errors" % (
        owner, n, ", ".join("%s %d" % kv for kv in done.items()) or "none", blocked, len(errors)), "warn" if errors else "info")
    return {"done": done, "total": n, "likes": likes, "dislikes": dislikes, "blocked": blocked, "errors": errors}


def unrated(owner, admin, levels, servers=None):
    """Titles the user watched with no rating from them on any of their servers that has the title."""
    from .library import brief, lib, status_of
    tg = targets(owner, admin)
    if servers is not None:
        tg = {k: v for k, v in tg.items() if k in servers}
    now_ = Now(owner, tg)
    csv_r = {r["imdb"]: r["imdb_rating"] for r in read_rows(owner) if r["imdb"]}
    out = []
    for i in lib["items"].values():
        if i["level"] not in levels or i.get("manual") or i.get("external") or status_of(i) != "watched":
            continue
        es = [s for s in SERVERS if s in tg and takes(s, i)]
        if not es or any(now_.of(s, i) is not None for s in es):
            continue
        d = brief(i)
        d.update(section=i.get("section", ""), imdb_rating=csv_r.get(i.get("imdb")) if i.get("imdb") else None,
                 servers=[NAMES[s] for s in es])
        out.append(d)
    out.sort(key=lambda x: x["label"].lower())
    return out, now_.warn


def rate_one(owner, admin, item, rating, servers=None):
    """One title rated from the Watched, not rated tab: to each of the user's servers that has it. (done, errors)."""
    tg = targets(owner, admin)
    if servers is not None:
        tg = {k: v for k, v in tg.items() if k in servers}
    done, errors = [], []
    for s in SERVERS:
        if s not in tg or not takes(s, item):
            continue
        try:
            write(owner, tg, s, item, rating)
            done.append(NAMES[s])
        except Exception as e:  # noqa: BLE001
            errors.append(why(s, e))
    if tg.get("plex") == "" and "Plex" in done:
        from .library import save_lib
        save_lib()
    return done, errors


def use_on_review(owner, item, rating):
    """The file's rating on the user's review in Reviewarr, else on their draft. Returns 'review' or 'draft'."""
    with db() as c:
        has = c.execute("SELECT 1 FROM reviews WHERE owner = ? AND ref = ?", (owner, item["ref"])).fetchone()
        if has:
            c.execute("UPDATE reviews SET rating = ?, updated = ? WHERE owner = ? AND ref = ?", (float(rating), now(), owner, item["ref"]))
        else:
            c.execute("INSERT INTO drafts (owner, ref, item_key, label, level, title, body, notes, rating, updated) VALUES (?,?,?,?,?,'','','',?,?) "
                      "ON CONFLICT(owner, ref) DO UPDATE SET rating = excluded.rating, updated = excluded.updated",
                      (owner, item["ref"], item["key"], item["label"], item["level"], float(rating), now()))
        c.commit()
    return "review" if has else "draft"
