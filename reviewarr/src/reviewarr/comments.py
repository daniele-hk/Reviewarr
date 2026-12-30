"""0.9.7 comments under the reviews people share (shared.py).

A comment hangs on the review's `sid`, which follows its text when two reviews of a title swap places. Whoever can read the
review reads its comments and can answer: a review that is private again, or the admin's switch turned off, hides them all
(they come back with it). A comment is plain text: no files, no pictures, no links. Who wrote it can change it, mark it as
a spoiler (the others see it covered) and delete it; an admin can delete any, never change it; the author of the review has
no say on the others' words. The author of the review and who commented before are told, unless they switched it off
(Settings › Notifications › What to tell you).

A comment can answer another one (`parent`, 0 = it answers the review): the page draws them as a tree. One that is deleted
while it has answers stays as an empty place without a name (owner ''), so the answers keep theirs, and goes with the last.
"""
import re

from . import shared
from .db import db
from .util import now

DDL = """CREATE TABLE IF NOT EXISTS review_comments (id INTEGER PRIMARY KEY AUTOINCREMENT, sid TEXT NOT NULL,
         owner TEXT NOT NULL COLLATE NOCASE, body TEXT NOT NULL, at TEXT NOT NULL, edited TEXT NOT NULL DEFAULT '',
         spoiler INTEGER NOT NULL DEFAULT 0, parent INTEGER NOT NULL DEFAULT 0)"""
MAX_TEXT = 1000
MAX_ON_REVIEW = 500    # a ceiling against a script, not a quota
MAX_BY_ONE = 100       # of them, by the same person: nobody can take all the places
EXCERPT = 200          # how much of a comment a notice shows
LINK = "#/review/"
COVERED = "Contains spoilers: open it to read."
# 0.9.8: a notice (n) about a comment is there only while the comment is and its review is shared
READABLE = ("EXISTS (SELECT 1 FROM review_comments k WHERE k.owner != '' AND k.id = CAST(substr(n.dkey, 9) AS INTEGER) AND "  # nosec B608 (fixed text)
            "k.sid IN (" + shared.READ + "))")


class Refused(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


def add_table(c):
    c.execute(DDL)
    have = {r[1] for r in c.execute("PRAGMA table_info(review_comments)")}
    if "edited" not in have:   # the first comments, on the develop image of 2026-12-26
        c.execute("ALTER TABLE review_comments ADD COLUMN edited TEXT NOT NULL DEFAULT ''")
    if "spoiler" not in have:
        c.execute("ALTER TABLE review_comments ADD COLUMN spoiler INTEGER NOT NULL DEFAULT 0")
    if "parent" not in have:
        c.execute("ALTER TABLE review_comments ADD COLUMN parent INTEGER NOT NULL DEFAULT 0")
    c.execute("CREATE INDEX IF NOT EXISTS review_comments_sid ON review_comments (sid)")


def sweep(c):
    """After reviews were deleted: the comments of the ones that are gone go too, and the notices about them."""
    c.execute("DELETE FROM review_comments WHERE sid NOT IN (SELECT sid FROM reviews UNION SELECT sid FROM review_older)")
    _prune(c)
    c.execute("DELETE FROM notices WHERE kind = 'comment' AND CAST(substr(dkey, 9) AS INTEGER) NOT IN (SELECT id FROM review_comments WHERE owner != '')")


def told():
    """The condition the notices (n) shown or counted must meet: see READABLE."""
    return "(n.kind != 'comment' OR %s)" % READABLE if shared.on() else "n.kind != 'comment'"


def readable(dkey):
    """Whether the comment of this notice can still be read by the others."""
    if not shared.on():
        return False
    with db() as c:
        return c.execute("SELECT 1 FROM (SELECT ? AS dkey) n WHERE " + READABLE, (dkey or "",)).fetchone() is not None  # nosec B608 (fixed text)


def _prune(c):
    """The empty places nobody answers any more."""
    while c.execute("DELETE FROM review_comments WHERE owner = '' AND id NOT IN (SELECT parent FROM review_comments)").rowcount:
        pass


def leave(c, who):
    """Before a user is deleted: their comments with answers become empty places; the others go with USER_TABLES."""
    c.execute("UPDATE review_comments SET owner = '', body = '', edited = '', spoiler = 0 WHERE owner = ? AND id IN (SELECT parent FROM review_comments)", (who,))


def clean(v):
    """Plain text: no control characters, no more than one empty line in a row."""
    # line by line, no expression: one that looked for spaces before a line end took quadratic time on a long run of them
    s = "\n".join(line.rstrip() for line in str(v).replace("\r\n", "\n").replace("\r", "\n").split("\n"))
    s = re.sub(r"[\x00-\x09\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]", " ", s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def counts(sids):
    """{sid: how many comments}, only the ones that have some."""
    sids = [s for s in dict.fromkeys(sids) if s]
    out = {}
    with db() as c:
        for i in range(0, len(sids), 500):
            part = sids[i:i + 500]
            out.update(c.execute("SELECT sid, COUNT(*) FROM review_comments WHERE owner != '' AND sid IN (%s) GROUP BY sid" % ",".join("?" * len(part)), part).fetchall())  # nosec B608 (placeholders)
    return out


def wrote(name):
    """Whether this user has a comment the others can read: then their photo is shown beside it (shared.seen)."""
    with db() as c:
        return c.execute("SELECT 1 FROM review_comments WHERE owner = ? AND sid IN (" + shared.READ + ")", (name,)).fetchone() is not None  # nosec B608 (fixed text)


def _review(sid):
    r = shared.one(sid)
    if not r:
        raise Refused("This review is not shared any more", 404)
    return r


def listing(sid, me, admin, opened=True):
    """The comments of a shared review, the first written first; the page puts each under the one it answers ("parent").
    0.9.8: the words of a spoiler are sent only to who wrote it; the others ask for them when they uncover it (words())."""
    from .routes_me import has_photo
    r = _review(sid)
    if not opened and r["spoilers"] != "no" and r["name"].lower() != me.lower():   # they may tell the story too: they come with its words
        raise Refused("Open the review first: it may contain spoilers", 403)
    with db() as c:
        rows = c.execute("SELECT k.id, COALESCE(u.username, ''), k.body, k.at, k.edited, k.spoiler, k.parent FROM review_comments k LEFT JOIN users u ON u.username = k.owner WHERE k.sid = ? ORDER BY k.id", (sid,)).fetchall()
    author, me, photo = r["name"].lower(), me.lower(), {}
    for n in {r[1] for r in rows if r[1]}:
        photo[n] = has_photo(n)
    return [{"id": i, "parent": up, "gone": True} if not n else {"id": i, "parent": up, "name": n, "photo": photo[n], "body": b if not sp or n.lower() == me else None, "at": at, "edited": ed, "spoiler": bool(sp), "author": n.lower() == author,
             "mine": n.lower() == me, "can_delete": bool(admin or n.lower() == me)} for i, n, b, at, ed, sp, up in rows]


def words(sid, cid):
    """The words of one comment, for who uncovers it."""
    _review(sid)
    with db() as c:
        k = c.execute("SELECT body FROM review_comments WHERE id = ? AND sid = ? AND owner != ''", (cid, sid)).fetchone()
    if not k:
        raise Refused("Comment not found", 404)
    return k[0]


def _checked(text, spoiler):
    if not isinstance(spoiler, bool):
        raise Refused("Say whether it contains spoilers")
    if not isinstance(text, str):
        raise Refused("Write something first")
    if len(text) > MAX_TEXT * 4:   # before any work on it (the clean-up below may still make a longer text fit)
        raise Refused("A comment can be up to %d characters long" % MAX_TEXT)
    text = clean(text)
    if not text:
        raise Refused("Write something first")
    if len(text) > MAX_TEXT:
        raise Refused("A comment can be up to %d characters long" % MAX_TEXT)
    return text


def add(sid, me, text, spoiler=False, parent=0):
    r = _review(sid)
    text, to = _checked(text, spoiler), ""
    if isinstance(parent, bool) or not isinstance(parent, int) or not 0 <= parent < 2 ** 53:
        raise Refused("Invalid comment")
    with db() as c:
        if c.execute("SELECT COUNT(*) FROM review_comments WHERE sid = ?", (sid,)).fetchone()[0] >= MAX_ON_REVIEW:
            raise Refused("This review has too many comments")
        if c.execute("SELECT COUNT(*) FROM review_comments WHERE sid = ? AND owner = ?", (sid, me)).fetchone()[0] >= MAX_BY_ONE:
            raise Refused("You already wrote %d comments under this review" % MAX_BY_ONE)
        if parent:
            up = c.execute("SELECT u.username FROM review_comments k JOIN users u ON u.username = k.owner WHERE k.id = ? AND k.sid = ?", (parent, sid)).fetchone()
            if not up:
                raise Refused("The comment you are answering is not there any more", 404)
            to = up[0]
        before = [x[0] for x in c.execute("SELECT DISTINCT u.username FROM review_comments k JOIN users u ON u.username = k.owner WHERE k.sid = ?", (sid,))]
        done = c.execute("INSERT INTO review_comments (sid, owner, body, at, spoiler, parent) SELECT ?,?,?,?,?,? WHERE EXISTS (SELECT 1 FROM users WHERE username = ?)",
                         (sid, me, text, now(), int(spoiler), parent, me))
        if not done.rowcount:   # deleted while the comment was on its way: it would pass to whoever gets the name
            raise Refused("Sign in again", 401)
        cid = done.lastrowid
        c.commit()
    _tell(r, me, cid, _excerpt(text, spoiler), before, to)
    return cid


def edit(sid, cid, me, text, spoiler):
    """Only who wrote it, admins included. Nobody is told again; the notices already there follow the new words."""
    _review(sid)
    text = _checked(text, spoiler)
    with db() as c:
        k = c.execute("SELECT owner, body FROM review_comments WHERE id = ? AND sid = ? AND owner != ''", (cid, sid)).fetchone()
        if not k:
            raise Refused("Comment not found", 404)
        if k[0].lower() != me.lower():
            raise Refused("Only its author can change a comment", 403)
        c.execute("UPDATE review_comments SET spoiler = ? WHERE id = ? AND sid = ?", (int(spoiler), cid, sid))
        if text != k[1]:
            c.execute("UPDATE review_comments SET body = ?, edited = ? WHERE id = ? AND sid = ?", (text, now(), cid, sid))
        c.commit()


def _excerpt(text, spoiler):
    """What a notice says of a comment."""
    if spoiler:
        return COVERED
    short = " ".join(text.split())
    return "“%s”" % (short[:EXCERPT] + ("…" if len(short) > EXCERPT else ""))


def _tell(r, me, cid, short, before, to=""):
    """One notice each: who is answered (to), the author of the review, who commented before."""
    from .notify import event
    author, link = r["name"], "%s%s/%d" % (LINK, r["sid"], cid)   # the page opens on the comment
    if author.lower() != me.lower():
        event(author, "comment", ("%s replied to you under your review of %s" if to.lower() == author.lower() else "%s commented on your review of %s") % (me, r["label"]), short, link, "comment:%d" % cid)
    whose = "their review" if author.lower() == me.lower() else "%s's review" % author
    for n in before:
        if n.lower() not in (me.lower(), author.lower()):   # who has not opened a covered review never reads about it here
            event(n, "comment", "%s %s %s of %s" % (me, "replied to you under" if n.lower() == to.lower() else "also commented on", whose, r["label"]), short if r["spoilers"] == "no" else "", link, "comment:%d" % cid)


def notice_text(who, link, dkey):
    """The words a notice may show now, as the comment is today: none when the comment is gone, the review private again or, for who did not write
    it, covered."""
    m = re.fullmatch(r"comment:(\d+)", dkey or "")
    r = shared.one((link or "")[len(LINK):].split("/")[0]) if m else None
    if not r or (r["spoilers"] != "no" and r["name"].lower() != who.lower()):
        return ""
    with db() as c:
        k = c.execute("SELECT body, spoiler FROM review_comments WHERE id = ? AND sid = ? AND owner != ''", (int(m.group(1)), r["sid"])).fetchone()
    return _excerpt(*k) if k else ""


def remove(sid, cid, me, admin):
    """Who wrote it, or an admin. Its notices go with it. Returns who had written it. Who wrote it can take it back
    also while the review cannot be read (made private, sharing switched off)."""
    with db() as c:
        k = c.execute("SELECT owner FROM review_comments WHERE id = ? AND sid = ? AND owner != ''", (cid, sid)).fetchone()
    if not k or me.lower() != k[0].lower():
        _review(sid)
    with db() as c:
        if not k:
            raise Refused("Comment not found", 404)
        if not admin and me.lower() != k[0].lower():
            raise Refused("Only its author or an admin can delete a comment", 403)
        c.execute("UPDATE review_comments SET owner = '', body = '', edited = '', spoiler = 0 WHERE id = ? AND sid = ?", (cid, sid))
        _prune(c)   # nobody answers it: gone at once
        c.execute("DELETE FROM notices WHERE kind = 'comment' AND dkey = ?", ("comment:%d" % cid,))
        c.commit()
    return k[0]
