"""0.8.6 Discover, delivery 4: titles taken out of Discover.
- Not interested: per user (owner()), hidden from that user's Discover rows; the list puts them back (Show again).
- Blocklist: admin only, hidden from everyone's Discover rows until 0.8.7 (Requests) shows them again as "not requestable".
A title is (kind, id): a TMDB movie, a TMDB show, or a MyAnimeList entry (anime). Titles and years are copied from the
title page's own item (never from the browser), so the lists show without asking anyone outside."""
from .db import db
from .util import now

DDL_HIDDEN = """CREATE TABLE IF NOT EXISTS discover_hidden (owner TEXT NOT NULL COLLATE NOCASE, kind TEXT NOT NULL,
                ext_id INTEGER NOT NULL, title TEXT NOT NULL, year TEXT NOT NULL DEFAULT '', added TEXT NOT NULL,
                PRIMARY KEY (owner, kind, ext_id))"""
DDL_BLOCK = """CREATE TABLE IF NOT EXISTS discover_blocklist (kind TEXT NOT NULL, ext_id INTEGER NOT NULL, title TEXT NOT NULL,
               year TEXT NOT NULL DEFAULT '', added TEXT NOT NULL, by_user TEXT NOT NULL DEFAULT '', PRIMARY KEY (kind, ext_id))"""
KINDS = ("movie", "show", "anime")
SORTS = {"new": "added DESC", "old": "added ASC", "title": "title COLLATE NOCASE ASC"}
PER_PAGE = 20
MAX_HIDDEN, MAX_BLOCK = 5000, 20000


def ident(item):
    """(kind, id) of a title page's item outside the library, or None (library titles, seasons, episodes)."""
    if not item or not item.get("external"):
        return None
    key = str(item.get("key") or "")
    if key.startswith("mal:") and item.get("mal_id"):
        return ("anime", int(item["mal_id"]))
    if item["level"] == "movie" and key.startswith("tmdb:movie:") and str(item.get("tmdb") or "").isdigit():
        return ("movie", int(item["tmdb"]))
    if item["level"] == "show" and key.startswith("tmdb:tv:") and str(item.get("tmdb") or "").isdigit():
        return ("show", int(item["tmdb"]))
    return None


def valid(kind, ext_id):
    return kind in KINDS and isinstance(ext_id, int) and not isinstance(ext_id, bool) and 0 < ext_id < 10 ** 10


def _year(item):
    y = item.get("year")
    return str(y) if isinstance(y, int) else ""


def set_hidden(who, kind, ext_id, item=None):
    """Not interested (item given) or Show again (item None). False when the user's list is full."""
    with db() as c:
        if item is None:
            c.execute("DELETE FROM discover_hidden WHERE owner = ? AND kind = ? AND ext_id = ?", (who, kind, ext_id))
        else:
            if c.execute("SELECT COUNT(*) FROM discover_hidden WHERE owner = ?", (who,)).fetchone()[0] >= MAX_HIDDEN:
                return False
            c.execute("INSERT OR REPLACE INTO discover_hidden (owner, kind, ext_id, title, year, added) VALUES (?,?,?,?,?,?)",
                      (who, kind, ext_id, str(item.get("title") or "")[:300], _year(item), now()))
        c.commit()
    return True


def set_blocked(by, kind, ext_id, item=None):
    with db() as c:
        if item is None:
            c.execute("DELETE FROM discover_blocklist WHERE kind = ? AND ext_id = ?", (kind, ext_id))
        else:
            if c.execute("SELECT COUNT(*) FROM discover_blocklist").fetchone()[0] >= MAX_BLOCK:
                return False
            c.execute("INSERT OR REPLACE INTO discover_blocklist (kind, ext_id, title, year, added, by_user) VALUES (?,?,?,?,?,?)",
                      (kind, ext_id, str(item.get("title") or "")[:300], _year(item), now(), str(by or "")[:64]))
        c.commit()
    return True


def hidden_ids(who):
    with db() as c:
        return set(c.execute("SELECT kind, ext_id FROM discover_hidden WHERE owner = ?", (who,)).fetchall())


def blocked_ids():
    with db() as c:
        return set(c.execute("SELECT kind, ext_id FROM discover_blocklist").fetchall())


def state(who, item):
    """For a title page: whether the user hid it and whether it is on the blocklist; None for library titles."""
    k = ident(item)
    if not k:
        return None
    with db() as c:
        hid = c.execute("SELECT 1 FROM discover_hidden WHERE owner = ? AND kind = ? AND ext_id = ?", (who, k[0], k[1])).fetchone()
        blk = c.execute("SELECT 1 FROM discover_blocklist WHERE kind = ? AND ext_id = ?", k).fetchone()
    return {"kind": k[0], "id": k[1], "hidden": bool(hid), "blocked": bool(blk)}


def listing(who, q="", kind="", sort="new", page=1):
    """One page (20) of the user's Not interested list (who) or of the blocklist (who None): search, kind, sort."""
    table, where, args = ("discover_hidden", ["owner = ?"], [who]) if who is not None else ("discover_blocklist", [], [])
    if kind in KINDS:
        where.append("kind = ?")
        args.append(kind)
    q = str(q or "").strip()[:100]
    if q:
        where.append("title LIKE ? ESCAPE '\\'")
        args.append("%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
    cond = (" WHERE " + " AND ".join(where)) if where else ""
    order = SORTS.get(sort, SORTS["new"])
    with db() as c:
        total = c.execute("SELECT COUNT(*) FROM %s%s" % (table, cond), args).fetchone()[0]  # nosec B608 (fixed names)
        pages = max(1, -(-total // PER_PAGE))
        page = min(max(1, page), pages)
        rows = c.execute("SELECT kind, ext_id, title, year, added FROM %s%s ORDER BY %s, ext_id LIMIT ? OFFSET ?" % (table, cond, order),  # nosec B608
                         args + [PER_PAGE, (page - 1) * PER_PAGE]).fetchall()
    return {"items": [{"kind": k, "id": i, "title": t, "year": y, "added": a, "key": key_of(k, i)} for k, i, t, y, a in rows],
            "total": total, "page": page, "pages": pages}


def key_of(kind, ext_id):
    return {"movie": "tmdb:movie:%d", "show": "tmdb:tv:%d", "anime": "mal:%d"}[kind] % ext_id


def filter_rows(rows, out):
    """Takes the hidden titles out of Discover's rows (posters only). out: set of (kind, id)."""
    if not out:
        return rows
    res = []
    for r in rows:
        if r.get("type") == "posters":
            r = dict(r, items=[i for i in r.get("items") or [] if (i.get("kind"), i.get("mal") if i.get("kind") == "anime" else i.get("tmdb")) not in out])
        res.append(r)
    return res
