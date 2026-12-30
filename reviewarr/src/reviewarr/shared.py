"""0.9.7 reviews shared with the people of this Reviewarr.

Every review is private until its author shares it. Sharing is a mark on the review itself, the one in front (`reviews`)
or an earlier one (`review_older`), and it travels with its text when the two swap places (reviewstack.py):
  shared    1 = the signed-in users of this Reviewarr can read it
  spoilers  "yes" / "no", as the author answered; "" = not answered yet: the others see it covered
  sid       a random id, given the first time it is shared: the address of its page, which tells nothing about its author
Never a draft, a note or a tag. The ratings have one switch for all of them (prefs "share_ratings", off at first): on, the
others see the rating of every title, also where the review is private, never its text. A shared review always carries its
own rating, whatever the switch says. The admin can switch the whole thing off
(settings "people"): the marks stay, nobody reads anybody.
"""
import json
import re
import secrets

from .db import db
from .settings import load_settings

SID = re.compile(r"[0-9a-f]{16}")
ANSWERS = ("yes", "no")
MAX_ON_PAGE = 60
START = 260   # how much of a review its card shows
TABLES = ("reviews", "review_older")
_WORDS = "(COALESCE(r.title, '') != '' OR COALESCE(r.body, '') != '')"


def add_columns(c):
    """Every review of an older version starts private and unanswered."""
    for table in TABLES:
        have = [r[1] for r in c.execute("PRAGMA table_info(%s)" % table)]
        for name, ddl in (("shared", "INTEGER NOT NULL DEFAULT 0"), ("spoilers", "TEXT NOT NULL DEFAULT ''"), ("sid", "TEXT NOT NULL DEFAULT ''")):
            if name not in have:
                c.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, name, ddl))
        c.execute("CREATE INDEX IF NOT EXISTS %s_shared ON %s (ref) WHERE shared = 1" % (table, table))
    for table in ("drafts", "draft_more"):   # what was chosen while writing is kept with the draft (NULL = nothing chosen)
        have = [r[1] for r in c.execute("PRAGMA table_info(%s)" % table)]
        for name, ddl in (("shared", "INTEGER"), ("spoilers", "TEXT NOT NULL DEFAULT ''")):
            if name not in have:
                c.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, name, ddl))


def on():
    """The admin's switch (Settings › Users)."""
    return load_settings()["people"].get("reviews") is not False


def choice(b):
    """(shared, spoilers) as sent by the editor, None when nothing was sent. Raises ValueError on anything unknown."""
    if "shared" not in b:
        return None
    sh, sp = b.get("shared"), b.get("spoilers") or ""
    if not isinstance(sh, bool) or sp not in ("",) + ANSWERS:
        raise ValueError("shared")
    return sh, sp


def draft_choice(b):
    """The same for a draft, where nothing is refused: (None, "") when it makes no sense."""
    try:
        ch = choice(b)
    except (ValueError, TypeError):
        ch = None
    return (None, "") if ch is None else (int(ch[0]), ch[1])


def mark(c, owner, ref, rid, sh, sp):
    """The author's choice on one review: the one in front (rid 0) or an earlier one."""
    vals = (int(sh), sp, int(sh), secrets.token_hex(8), owner, ref)
    if rid:
        c.execute("UPDATE review_older SET shared = ?, spoilers = ?, sid = CASE WHEN ? = 1 AND sid = '' THEN ? ELSE sid END "
                  "WHERE owner = ? AND ref = ? AND id = ?", vals + (int(rid),))
    else:
        c.execute("UPDATE reviews SET shared = ?, spoilers = ?, sid = CASE WHEN ? = 1 AND sid = '' THEN ? ELSE sid END "
                  "WHERE owner = ? AND ref = ?", vals)


def fresh(c, owner, ref, rid=0):
    """This row (0 = the one in front) is about to hold another review: it starts private, with no answer and no address."""
    if rid:
        c.execute("UPDATE review_older SET shared = 0, spoilers = '', sid = '' WHERE owner = ? AND ref = ? AND id = ?", (owner, ref, int(rid)))
    else:
        c.execute("UPDATE reviews SET shared = 0, spoilers = '', sid = '' WHERE owner = ? AND ref = ?", (owner, ref))


def taken_back(b, share, was):
    """0.9.8: a page opened while the review was shared (was_shared) still says "People here", but its author has made the
    review private since, from another page: that old choice does not count. was: the saved row's `shared`, None = no row."""
    return bool(share and share[0] and b.get("was_shared") is True and was is not None and not was)


def uncovers(b, share, was):
    """The same for the answer about spoilers: a draft or a page of before still says "no", and since then its author has
    said yes. was_spoilers: the answer the page knew; nothing sent (a page opened before this version): not checked."""
    return bool(share and share[1] == "no" and isinstance(b.get("was_spoilers"), str) and b["was_spoilers"] != "yes" and was == "yes")


def answer_now(owner, ref, target=""):
    """The saved answer of the review a page is about; None when there is none yet."""
    if target == "again":
        return None
    with db() as c:
        r = c.execute("SELECT spoilers FROM review_older WHERE owner = ? AND ref = ? AND id = ?", (owner, ref, int(target))).fetchone() if target else \
            c.execute("SELECT spoilers FROM reviews WHERE owner = ? AND ref = ?", (owner, ref)).fetchone()
    return (r[0] or "") if r else None


def shared_now(owner, ref, target=""):
    """The saved mark of the review a page is about (reviewstack.target_of); None when there is none yet."""
    with db() as c:
        if target == "again":
            return None
        r = c.execute("SELECT shared FROM review_older WHERE owner = ? AND ref = ? AND id = ?", (owner, ref, int(target))).fetchone() if target else \
            c.execute("SELECT shared FROM reviews WHERE owner = ? AND ref = ?", (owner, ref)).fetchone()
    return int(r[0] or 0) if r else None


def bulk(owner, rows, sh, sp):
    """My reviews › Select. Share: the review in front of each title, when it has words. Only me: every review of the
    title. sp: "yes" / "no", or "later" (the answers already given stay). Returns (changed, skipped)."""
    n = skipped = 0
    with db() as c:
        for r in rows:
            if not sh:
                for t in TABLES:
                    c.execute("UPDATE %s SET shared = 0 WHERE owner = ? AND ref = ?" % t, (owner, r["ref"]))  # nosec B608
                for t in ("drafts", "draft_more"):   # 0.9.8: nor does a draft bring the old choice back
                    c.execute("UPDATE %s SET shared = 0 WHERE owner = ? AND ref = ? AND shared = 1" % t, (owner, r["ref"]))  # nosec B608
            elif not ((r["title"] or "") + (r["body"] or "")).strip():
                skipped += 1
                continue
            else:
                mark(c, owner, r["ref"], 0, True, r["spoilers"] if sp == "later" else sp)
            n += 1
        c.commit()
    return n, skipped


def answer(owner, refs, sp):
    """The spoiler answer for every review of these titles, shared or not. "No" never uncovers an earlier review of
    the title that its author had marked as a spoiler."""
    with db() as c:
        c.executemany("UPDATE reviews SET spoilers = ? WHERE owner = ? AND ref = ?", [(sp, owner, r) for r in refs])
        c.executemany("UPDATE review_older SET spoilers = ? WHERE owner = ? AND ref = ? AND (? = 'yes' OR spoilers != 'yes')", [(sp, owner, r, sp) for r in refs])
        if sp == "yes":   # 0.9.8: a draft does not bring the old answer back
            for t in ("drafts", "draft_more"):
                c.executemany("UPDATE %s SET spoilers = 'yes' WHERE owner = ? AND ref = ? AND shared IS NOT NULL" % t, [(owner, r) for r in refs])  # nosec B608
        c.commit()


def unanswered(owner):
    """The user's titles with a shared review the others see covered, for want of an answer."""
    with db() as c:
        return {r[0] for t in TABLES for r in c.execute(
            "SELECT r.ref FROM %s r WHERE r.owner = ? AND r.shared = 1 AND r.spoilers = '' AND %s" % (t, _WORDS), (owner,))}  # nosec B608


# the addresses of the reviews the others can read: shared, and with words
READ = " UNION ".join("SELECT sid FROM %s WHERE shared = 1 AND sid != '' AND (COALESCE(title, '') != '' OR COALESCE(body, '') != '')" % t for t in TABLES)  # nosec B608
# the author must still be a user (their name as they write it); a rating alone is not a review
_SELECT = """
    SELECT u.username, r.ref, r.created, r.label, r.level, r.plex_key, r.title, r.body, r.rating, r.updated, r.spoilers, r.sid
      FROM reviews r JOIN users u ON u.username = r.owner
     WHERE r.shared = 1 AND (COALESCE(r.title, '') != '' OR COALESCE(r.body, '') != '') AND {cond}
    UNION ALL
    SELECT u.username, r.ref, r.created, f.label, f.level, f.plex_key, r.title, r.body, r.rating, r.updated, r.spoilers, r.sid
      FROM review_older r JOIN users u ON u.username = r.owner JOIN reviews f ON f.owner = r.owner AND f.ref = r.ref
     WHERE r.shared = 1 AND (r.title != '' OR r.body != '') AND {cond}"""
_COLS = ("name", "ref", "created", "label", "level", "plex_key", "title", "body", "rating", "updated", "spoilers", "sid")


def _rows(cond, args, limit):
    q = "SELECT * FROM (%s) ORDER BY 3 DESC LIMIT %d" % (_SELECT.format(cond=cond), limit)  # nosec B608 (fixed text, values as parameters)
    with db() as c:
        return [dict(zip(_COLS, r)) for r in c.execute(q, args * 2)]


def _rates(prefs):
    try:
        return json.loads(prefs or "{}").get("share_ratings") is True
    except (ValueError, AttributeError):
        return False


def _ratings(ref, me, but):
    """The ratings of who shares them, newest first; not of who has a shared review of the title already (but)."""
    with db() as c:
        rows = c.execute("SELECT u.username, r.rating, r.created, p.data FROM reviews r JOIN users u ON u.username = r.owner "
                         "JOIN prefs p ON p.owner = r.owner WHERE r.ref = ? AND r.owner != ? AND r.rating IS NOT NULL ORDER BY r.created DESC", (ref, me)).fetchall()
    return [(n, v, at) for n, v, at, p in rows if n.lower() not in but and _rates(p)][:MAX_ON_PAGE]


def others(me):
    """Whether anybody else has an account here: alone, nobody is asked who can read a review."""
    with db() as c:
        return c.execute("SELECT 1 FROM users WHERE username != ?", (me,)).fetchone() is not None


def seen(name):
    """Whether this user shows anything to the others: only then their photo can be asked for."""
    if not on():
        return False
    from . import comments
    if _rows("r.owner = ?", (name,), 1) or comments.wrote(name):
        return True
    with db() as c:
        r = c.execute("SELECT p.data FROM users u JOIN prefs p ON p.owner = u.username WHERE u.username = ? AND EXISTS "
                      "(SELECT 1 FROM reviews r WHERE r.owner = u.username AND r.rating IS NOT NULL)", (name,)).fetchone()
    return bool(r) and _rates(r[0])


def of_title(ref, me):
    """What the others shared on a title: the cards of its page, the reviews first, then who only gave a rating. A review that has spoilers, or has no
    answer yet, never sends its words here, title included."""
    if not ref or not on():
        return []
    from . import comments
    from .routes_me import has_photo
    out, rows = [], _rows("r.ref = ? AND r.owner != ?", (ref, me), MAX_ON_PAGE)
    talk = comments.counts(r["sid"] for r in rows)
    for r in rows:
        text = " ".join((r["body"] or "")[:START * 2].split())
        out.append({"sid": r["sid"], "name": r["name"], "photo": has_photo(r["name"]), "rating": r["rating"], "created": r["created"],
                    "title": (r["title"] or "") if r["spoilers"] == "no" else "", "spoilers": r["spoilers"], "comments": talk.get(r["sid"], 0),
                    "start": (text[:START] + ("…" if len(text) > START or len(r["body"]) > START * 2 else "")) if r["spoilers"] == "no" else ""})
    for name, rating, at in _ratings(ref, me, {x["name"].lower() for x in out}):
        out.append({"sid": "", "name": name, "photo": has_photo(name), "rating": rating, "created": at, "title": "", "spoilers": "", "start": ""})
    return out


def one(sid):
    """A shared review by its address, whoever wrote it; None when it is not shared (any more)."""
    if not isinstance(sid, str) or not SID.fullmatch(sid) or not on():
        return None
    return next(iter(_rows("r.sid = ?", (sid,), 1)), None)
