"""0.9.7 comments under the reviews people share (shared.py).

A comment hangs on the review's `sid`, which follows its text when two reviews of a title swap places. Whoever can read the
review reads its comments and can answer: a review that is private again, or the admin's switch turned off, hides them all
(they come back with it). The author of a comment, the author of the review and the admins can delete one. The author of
the review and who commented before are told, unless they switched it off (Settings › Notifications › What to tell you).
"""
import re

from . import shared
from .db import db
from .util import now

DDL = """CREATE TABLE IF NOT EXISTS review_comments (id INTEGER PRIMARY KEY AUTOINCREMENT, sid TEXT NOT NULL,
         owner TEXT NOT NULL COLLATE NOCASE, body TEXT NOT NULL, at TEXT NOT NULL)"""
MAX_TEXT = 1000
MAX_ON_REVIEW = 500    # a ceiling against a script, not a quota
EXCERPT = 200          # how much of a comment a notice shows
LINK = "#/review/"


class Refused(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


def add_table(c):
    c.execute(DDL)
    c.execute("CREATE INDEX IF NOT EXISTS review_comments_sid ON review_comments (sid)")


def sweep(c):
    """After reviews were deleted: the comments of the ones that are gone go too."""
    c.execute("DELETE FROM review_comments WHERE sid NOT IN (SELECT sid FROM reviews UNION SELECT sid FROM review_older)")


def clean(v):
    """Plain text: no control characters, no more than one empty line in a row."""
    s = re.sub(r"[^\S\n]*\n", "\n", str(v).replace("\r\n", "\n").replace("\r", "\n"))
    s = re.sub(r"[\x00-\x09\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]", " ", s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def counts(sids):
    """{sid: how many comments}, only the ones that have some."""
    sids = [s for s in dict.fromkeys(sids) if s]
    out = {}
    with db() as c:
        for i in range(0, len(sids), 500):
            part = sids[i:i + 500]
            out.update(c.execute("SELECT sid, COUNT(*) FROM review_comments WHERE sid IN (%s) GROUP BY sid" % ",".join("?" * len(part)), part).fetchall())  # nosec B608 (placeholders)
    return out


def wrote(name):
    """Whether this user has a comment the others can read: then their photo is shown beside it (shared.seen)."""
    with db() as c:
        return c.execute("SELECT 1 FROM review_comments WHERE owner = ? AND sid IN (SELECT sid FROM reviews WHERE shared = 1 "
                         "UNION SELECT sid FROM review_older WHERE shared = 1)", (name,)).fetchone() is not None


def _review(sid):
    r = shared.one(sid)
    if not r:
        raise Refused("This review is not shared any more", 404)
    return r


def listing(sid, me, admin):
    """The comments of a shared review, the first written first."""
    from .routes_me import has_photo
    r = _review(sid)
    with db() as c:
        rows = c.execute("SELECT k.id, u.username, k.body, k.at FROM review_comments k JOIN users u ON u.username = k.owner WHERE k.sid = ? ORDER BY k.id", (sid,)).fetchall()
    author, me, photo = r["name"].lower(), me.lower(), {}
    for _, n, _, _ in rows:
        if n not in photo:
            photo[n] = has_photo(n)
    return [{"id": i, "name": n, "photo": photo[n], "body": b, "at": at, "author": n.lower() == author,
             "can_delete": bool(admin or me in (n.lower(), author))} for i, n, b, at in rows]


def add(sid, me, text):
    r = _review(sid)
    if not isinstance(text, str):
        raise Refused("Write something first")
    text = clean(text)
    if not text:
        raise Refused("Write something first")
    if len(text) > MAX_TEXT:
        raise Refused("A comment can be up to %d characters long" % MAX_TEXT)
    with db() as c:
        if c.execute("SELECT COUNT(*) FROM review_comments WHERE sid = ?", (sid,)).fetchone()[0] >= MAX_ON_REVIEW:
            raise Refused("This review has too many comments")
        before = [x[0] for x in c.execute("SELECT DISTINCT u.username FROM review_comments k JOIN users u ON u.username = k.owner WHERE k.sid = ?", (sid,))]
        cid = c.execute("INSERT INTO review_comments (sid, owner, body, at) VALUES (?,?,?,?)", (sid, me, text, now())).lastrowid
        c.commit()
    _tell(r, me, cid, text, before)
    return cid


def _tell(r, me, cid, text, before):
    from .notify import event
    short = " ".join(text.split())
    short = "“%s”" % (short[:EXCERPT] + ("…" if len(short) > EXCERPT else ""))
    author = r["name"]
    if author.lower() != me.lower():
        event(author, "comment", "%s commented on your review of %s" % (me, r["label"]), short, LINK + r["sid"], "comment:%d" % cid)
    whose = "their review" if author.lower() == me.lower() else "%s's review" % author
    for n in before:
        if n.lower() not in (me.lower(), author.lower()):   # who has not opened a covered review never reads about it here
            event(n, "comment", "%s also commented on %s of %s" % (me, whose, r["label"]), short if r["spoilers"] == "no" else "", LINK + r["sid"], "comment:%d" % cid)


def notice_text(who, link, dkey, body):
    """The words a notice may still show: none when the comment is gone, the review private again or, for who did not write
    it, covered."""
    m = re.fullmatch(r"comment:(\d+)", dkey or "")
    r = shared.one((link or "")[len(LINK):]) if m else None
    if not r or (r["spoilers"] != "no" and r["name"].lower() != who.lower()):
        return ""
    with db() as c:
        return body if c.execute("SELECT 1 FROM review_comments WHERE id = ? AND sid = ?", (int(m.group(1)), r["sid"])).fetchone() else ""


def remove(sid, cid, me, admin):
    """Its author, the author of the review or an admin. Its notices go with it. Returns who had written it."""
    r = _review(sid)
    with db() as c:
        k = c.execute("SELECT owner FROM review_comments WHERE id = ? AND sid = ?", (cid, sid)).fetchone()
        if not k:
            raise Refused("Comment not found", 404)
        if not admin and me.lower() not in (k[0].lower(), r["name"].lower()):
            raise Refused("Only its author, the author of the review or an admin can delete a comment", 403)
        c.execute("DELETE FROM review_comments WHERE id = ? AND sid = ?", (cid, sid))
        c.execute("DELETE FROM notices WHERE kind = 'comment' AND dkey = ?", ("comment:%d" % cid,))
        c.commit()
    return k[0]
