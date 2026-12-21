"""0.8.8 Issue reports (Discovery part 3): a user tells the admins that something is wrong with a title of
the library (video, audio, subtitles, other: a broken file, a wrong language, missing episodes...). Admins and users
who manage requests get a notice, see the open reports in Discover › Requests › Issues and mark them fixed (with an
optional reply); the reporter gets a notice. Users need the "Report issues" permission (Settings › Users › Discover).
Only titles of the library (what the media server has), never a title from outside: the key is checked here.
"""
from .db import db
from .util import now

DDL = """CREATE TABLE IF NOT EXISTS issues (id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL COLLATE NOCASE,
         item_key TEXT NOT NULL, title TEXT NOT NULL, what TEXT NOT NULL, text TEXT NOT NULL DEFAULT '', at TEXT NOT NULL,
         state TEXT NOT NULL DEFAULT 'open', fixed_by TEXT NOT NULL DEFAULT '', fixed_at TEXT NOT NULL DEFAULT '',
         reply TEXT NOT NULL DEFAULT '')"""
COLS = ("id", "owner", "item_key", "title", "what", "text", "at", "state", "fixed_by", "fixed_at", "reply")
WHAT = {"video": "Video", "audio": "Audio", "subtitles": "Subtitles", "missing": "Missing episodes", "other": "Other"}
MAX_TEXT = 500
MAX_OPEN = 30          # open reports per user: a ceiling against a script, not a quota


class Refused(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


def _clean(v, n):
    return " ".join(str(v or "").split())[:n] if isinstance(v, str) else ""


def _row(r):
    d = dict(zip(COLS, r))
    d["what_label"] = WHAT.get(d["what"], d["what"])
    return d


def _label(item):
    return str(item.get("label") or item.get("title") or "")[:200]


def _managers():
    from .reqs import _admins_and_managers
    return _admins_and_managers()


def _notify(who, title, body, link, dkey):
    from .notify import event   # 0.8.10: through the user's What to tell you (bell and channels)
    event(who, "issue", title, body, link, dkey)


def report(who, p, key, what, text):
    """A new report on a library title; returns its row. p: the reporter's permissions (reqs.perms)."""
    from .library import lib
    if not (p["admin"] or p.get("issues")):
        raise Refused("Your account cannot report issues: ask an admin", 403)
    item = lib["items"].get(str(key or "")[:40])
    if not item or item.get("external"):
        raise Refused("Only titles of the library can be reported", 404)
    if what not in WHAT:
        raise Refused("Choose what is wrong")
    text = _clean(text, MAX_TEXT)
    with db() as c:
        if c.execute("SELECT COUNT(*) FROM issues WHERE owner = ? AND state = 'open'", (who,)).fetchone()[0] >= MAX_OPEN:
            raise Refused("Too many open reports: wait until some are fixed", 429)
        if c.execute("SELECT 1 FROM issues WHERE owner = ? AND item_key = ? AND what = ? AND state = 'open'", (who, item["key"], what)).fetchone():
            raise Refused("You already reported this: it is still open")
        cur = c.execute("INSERT INTO issues (owner, item_key, title, what, text, at) VALUES (?,?,?,?,?,?)",
                        (who, item["key"], _label(item), what, text, now()))
        iid = cur.lastrowid
        c.commit()
    r = get(iid)
    for m in _managers():
        if m.lower() != who.lower():
            _notify(m, "%s reports a problem: %s" % (who, r["title"]), "%s%s" % (r["what_label"], (" · " + text) if text else ""),
                    "#/discover/requests/issues", "issue-new:%d" % iid)
    return r


def get(iid):
    if not isinstance(iid, int) or isinstance(iid, bool):
        return None
    with db() as c:
        r = c.execute("SELECT %s FROM issues WHERE id = ?" % ",".join(COLS), (iid,)).fetchone()  # nosec B608 (fixed names)
    return _row(r) if r else None


def listing(who, manage, scope="mine"):
    """mine: the user's own reports; open / fixed: everybody's (only for who manages)."""
    if scope in ("open", "fixed") and not manage:
        raise Refused("Not allowed", 403)
    where, args = ("owner = ?", [who]) if scope not in ("open", "fixed") else ("state = ?", [scope])
    with db() as c:
        rows = c.execute("SELECT %s FROM issues WHERE %s ORDER BY id DESC LIMIT 300" % (",".join(COLS), where), args).fetchall()  # nosec B608 (fixed names)
    return [_row(r) for r in rows]


def open_count():
    with db() as c:
        return c.execute("SELECT COUNT(*) FROM issues WHERE state = 'open'").fetchone()[0]


def fix(by, iid, reply="", on=True):
    """Marks a report fixed (or open again); the reporter is told when it is fixed."""
    r = get(iid)
    if not r:
        raise Refused("Report not found", 404)
    reply = _clean(reply, MAX_TEXT)
    with db() as c:
        if on:
            c.execute("UPDATE issues SET state = 'fixed', fixed_by = ?, fixed_at = ?, reply = ? WHERE id = ?", (by, now(), reply, iid))
        else:
            c.execute("UPDATE issues SET state = 'open', fixed_by = '', fixed_at = '', reply = '' WHERE id = ?", (iid,))
        c.commit()
    r = get(iid)
    if on and r["owner"].lower() != by.lower():
        _notify(r["owner"], "Fixed: %s" % r["title"], "%s%s" % (r["what_label"], (" · " + by + ": " + reply) if reply else " · fixed by " + by),
                "#/title/" + r["item_key"], "issue-fix:%d:%s" % (iid, r["fixed_at"]))
    return r


def remove(who, manage, iid):
    """The reporter takes back an open report; who manages may remove any."""
    r = get(iid)
    if not r or (not manage and (r["owner"].lower() != who.lower() or r["state"] != "open")):
        raise Refused("Report not found", 404)
    with db() as c:
        c.execute("DELETE FROM issues WHERE id = ?", (iid,))
        c.commit()


def forget_user(who):
    with db() as c:
        c.execute("DELETE FROM issues WHERE owner = ?", (who,))
        c.commit()
