"""0.8.19 several reviews of one title.

The `reviews` table keeps, as before, ONE row per user and title: the newest review (by its own date). Everything that
reads a title's rating or review (stats, ratings sync, Discover, AI drafts, care...) keeps working on it unchanged. The
earlier reviews of the same title live in `review_older`, beside it. After every change settle() makes sure the newest
one is the row in `reviews`.

Rules: never two reviews of one title with the same text (spaces and capitals do not count); a second review is not a
rewatch (rewatches come only from the plays). Every query is bound to the owner.
"""
from .db import db

DDL = """CREATE TABLE IF NOT EXISTS review_older (
           id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL COLLATE NOCASE, ref TEXT NOT NULL,
           title TEXT NOT NULL DEFAULT '', body TEXT NOT NULL DEFAULT '', rating REAL, created TEXT NOT NULL DEFAULT '',
           updated TEXT NOT NULL DEFAULT '', posted TEXT NOT NULL DEFAULT '')"""
INDEX = "CREATE INDEX IF NOT EXISTS review_older_ref ON review_older(owner, ref)"
# 0.9.6: what is being written and not saved yet on a second review ("again") or on an earlier one (its id). The draft of
# the review in front stays in `drafts`, as always
DRAFTS_DDL = """CREATE TABLE IF NOT EXISTS draft_more (
           owner TEXT NOT NULL COLLATE NOCASE, ref TEXT NOT NULL, target TEXT NOT NULL, title TEXT NOT NULL DEFAULT '',
           body TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', rating REAL, written TEXT NOT NULL DEFAULT '',
           updated TEXT NOT NULL DEFAULT '', PRIMARY KEY (owner, ref, target))"""
COLS = ("id", "title", "body", "rating", "created", "updated", "shared", "spoilers", "sid", "posted")
# what moves when two reviews swap places: the words, who can read them (0.9.7, shared.py), where they were posted (0.9.9)
MOVES = "title, body, rating, created, updated, shared, spoilers, sid, posted"
SET = ", ".join("%s = ?" % x for x in MOVES.split(", "))


def add_columns(c):
    """0.9.9: the Posted on marks of each review; the ones kept so far are of the newest."""
    if "posted" not in [r[1] for r in c.execute("PRAGMA table_info(review_older)")]:
        c.execute("ALTER TABLE review_older ADD COLUMN posted TEXT NOT NULL DEFAULT ''")


def sites(s):
    return [x for x in (s or "").split("|") if x]


def _row(r):
    """A row of MOVES with no NULL but the rating."""
    return (r[0] or "", r[1] or "", r[2], r[3] or "", r[4] or "", int(r[5] or 0), r[6] or "", r[7] or "", r[8] or "")


def norm(s):
    """The text as compared: spaces and capitals do not make two reviews different."""
    return " ".join(str(s or "").split()).casefold()


def twice(title, body):
    """0.9.7: the title only says the review again (spaces, capitals and the last full stop do not count)."""
    a, b = norm(title).rstrip(" .!?…"), norm(body).rstrip(" .!?…")
    return bool(a) and a == b


def older(owner, ref, c=None):
    """The earlier reviews of a title, newest first: [{id, title, body, rating, created, updated, posted...}]."""
    def run(cx):
        return [dict(zip(COLS, r), posted=sites(r[-1])) for r in cx.execute(
            "SELECT id, " + MOVES + " FROM review_older WHERE owner = ? AND ref = ? ORDER BY created DESC, id DESC",  # nosec B608
            (owner, ref))]
    if c is not None:
        return run(c)
    with db() as cx:
        return run(cx)


def counts(owner):
    """{ref: how many reviews in all} for the titles with more than one (My reviews' badge)."""
    with db() as c:
        return {ref: n + 1 for ref, n in c.execute("SELECT ref, COUNT(*) FROM review_older WHERE owner = ? GROUP BY ref", (owner,))}


def stack(owner, ref, current=None):
    """Every review of a title, newest first; the current one has id 0."""
    from .db import get_review
    cur = current if current is not None else get_review(ref, owner)
    out = [] if not cur else [{"id": 0, "title": cur["title"] or "", "body": cur["body"] or "", "rating": cur["rating"],
                               "created": cur["created"] or "", "updated": cur["updated"] or "", "shared": cur["shared"], "spoilers": cur["spoilers"], "sid": cur["sid"],
                               "posted": cur["posted"]}]
    return out + older(owner, ref)


def same_text(owner, ref, body, skip=None):
    """The review of this title that already has this text ({id, created}), or None. skip: the id being edited
    (0 = the current one). An empty text is never "the same" (a rating alone)."""
    want = norm(body)
    if not want:
        return None
    for r in stack(owner, ref):
        if r["id"] != skip and norm(r["body"]) == want:
            return {"id": r["id"], "created": r["created"]}
    return None


# ---------------------------------------------------------------- drafts of a second or an earlier review
def target_of(b):
    """Which review of the title a request is about: "" the one in front, "again" a new one, "12" an earlier one; None = not valid."""
    if b.get("again") is True:
        return "again"
    rid = b.get("older")
    if rid is None:
        return ""
    return None if isinstance(rid, bool) or not isinstance(rid, int) or not 0 < rid < 2 ** 53 else str(rid)


def drafts(owner, ref):
    """{target: draft} of a title, only for reviews that are there."""
    with db() as c:
        rows = c.execute("SELECT target, title, body, notes, rating, written, updated, shared, spoilers FROM draft_more WHERE owner = ? AND ref = ?", (owner, ref)).fetchall()
        return {r[0]: dict(zip(("title", "body", "notes", "rating", "written", "updated", "shared", "spoilers"), r[1:])) for r in rows if _there(c, owner, ref, r[0])}


def _there(c, owner, ref, target):
    if target == "again":
        return bool(c.execute("SELECT 1 FROM reviews WHERE owner = ? AND ref = ?", (owner, ref)).fetchone())
    return created_of(c, owner, ref, target) is not None


def save_draft(owner, ref, target, title, body, notes, rating, written, at, share=(None, "")):
    """Keeps the draft (nothing in it: gone). False when that review is not the user's."""
    with db() as c:
        if not _there(c, owner, ref, target):
            return False
        if not (title.strip() or body.strip() or notes.strip()) and rating is None:
            drop_draft(c, owner, ref, target)
        else:
            c.execute("INSERT OR REPLACE INTO draft_more (owner, ref, target, title, body, notes, rating, written, updated, shared, spoilers) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (owner, ref, target, title, body, notes, rating, written, at) + tuple(share))
        c.commit()
    return True


def drop_draft(c, owner, ref, target):
    c.execute("DELETE FROM draft_more WHERE owner = ? AND ref = ? AND target = ?", (owner, ref, str(target)))


def _draft_to_front(c, owner, ref, target):
    """The review this draft belongs to is the one in front now (or there is none left): so is its draft."""
    r = c.execute("SELECT title, body, notes, rating, updated, shared, spoilers FROM draft_more WHERE owner = ? AND ref = ? AND target = ?", (owner, ref, str(target))).fetchone()
    if not r:
        return
    was = c.execute("SELECT plex_key, label, level FROM reviews WHERE owner = ? AND ref = ?", (owner, ref)).fetchone() or ("", "", "")
    c.execute("INSERT OR REPLACE INTO drafts (owner, ref, item_key, label, level, title, body, notes, rating, updated, shared, spoilers) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
              (owner, ref, *was, *r))
    drop_draft(c, owner, ref, target)


def _draft_down(c, owner, ref, rid):
    """The review in front is the earlier one `rid` now: the draft of its changes goes with it."""
    if c.execute("INSERT OR IGNORE INTO draft_more (owner, ref, target, title, body, notes, rating, updated, shared, spoilers) SELECT owner, ref, ?, COALESCE(title, ''), "
                 "COALESCE(body, ''), COALESCE(notes, ''), rating, COALESCE(updated, ''), shared, spoilers FROM drafts WHERE owner = ? AND ref = ? AND "
                 "(TRIM(COALESCE(title, '') || COALESCE(body, '') || COALESCE(notes, '')) != '' OR rating IS NOT NULL)",   # as save_draft: notes or a rating alone too
                 (str(rid), owner, ref)).rowcount:
        c.execute("DELETE FROM drafts WHERE owner = ? AND ref = ?", (owner, ref))


def push_down(c, owner, ref):
    """The current review becomes an earlier one (before a new one is written in its place), with the draft of its changes."""
    row = c.execute("SELECT " + MOVES + " FROM reviews WHERE owner = ? AND ref = ?", (owner, ref)).fetchone()  # nosec B608 (fixed names, here and below)
    if row:
        rid = c.execute("INSERT INTO review_older (owner, ref, " + MOVES + ") VALUES (?,?,?,?,?,?,?,?,?,?,?)", (owner, ref) + _row(row)).lastrowid  # nosec B608
        _draft_down(c, owner, ref, rid)
    return bool(row)


def settle(c, owner, ref):
    """The newest review (by date) is the one in `reviews`: swap the contents when an earlier one is newer."""
    cur = c.execute("SELECT " + MOVES + " FROM reviews WHERE owner = ? AND ref = ?", (owner, ref)).fetchone()  # nosec B608
    if not cur:
        return
    top = c.execute("SELECT id, " + MOVES + " FROM review_older WHERE owner = ? AND ref = ? "  # nosec B608
                    "ORDER BY created DESC, id DESC LIMIT 1", (owner, ref)).fetchone()
    if not top or (top[4] or "") <= (cur[3] or ""):
        return
    c.execute("UPDATE reviews SET " + SET + " WHERE owner = ? AND ref = ?", _row(top[1:]) + (owner, ref))  # nosec B608
    c.execute("UPDATE review_older SET " + SET + " WHERE id = ? AND owner = ?", _row(cur) + (top[0], owner))  # nosec B608
    # the drafts change place too: the one of the review that goes in front with it, the one that was in front the other way
    up = c.execute("SELECT title, body, notes, rating, updated, shared, spoilers FROM draft_more WHERE owner = ? AND ref = ? AND target = ?", (owner, ref, str(top[0]))).fetchone()
    drop_draft(c, owner, ref, top[0])
    _draft_down(c, owner, ref, top[0])
    if up:
        c.execute("DELETE FROM drafts WHERE owner = ? AND ref = ?", (owner, ref))
        c.execute("INSERT INTO drafts (owner, ref, item_key, label, level, title, body, notes, rating, updated, shared, spoilers) "
                  "SELECT owner, ref, plex_key, label, level, ?,?,?,?,?,?,? FROM reviews WHERE owner = ? AND ref = ?", tuple(up) + (owner, ref))


def edit_older(c, owner, ref, rid, title, body, rating, created, updated):
    """Changes one earlier review of the user's own; False when it is not theirs or not of this title."""
    n = c.execute("UPDATE review_older SET title = ?, body = ?, rating = ?, created = ?, updated = ? WHERE id = ? AND owner = ? AND ref = ?",
                  (title, body, rating, created, updated, int(rid), owner, ref)).rowcount
    return n == 1


def set_posted(c, owner, ref, rid, posted):
    """Where one review was posted (rid 0: the one in front); False when it is not the user's."""
    if rid:
        return c.execute("UPDATE review_older SET posted = ? WHERE id = ? AND owner = ? AND ref = ?", ("|".join(posted), int(rid), owner, ref)).rowcount == 1
    return c.execute("UPDATE reviews SET posted = ? WHERE owner = ? AND ref = ?", ("|".join(posted), owner, ref)).rowcount == 1


def has_words(c, owner, ref, rid):
    r = c.execute("SELECT title, body FROM review_older WHERE id = ? AND owner = ? AND ref = ?", (int(rid), owner, ref)).fetchone()
    return bool(r and ((r[0] or "") + (r[1] or "")).strip())


def seen_as(owner, ref, rid, seen):
    """0.9.8: whether the review a page showed (seen: its last change) is still the one it names. Two reviews of a title may
    have swapped places, or a new one may be in front, since the page was opened. Nothing sent: not checked."""
    if not isinstance(seen, str):
        return True
    with db() as c:
        r = c.execute("SELECT updated FROM review_older WHERE owner = ? AND ref = ? AND id = ?", (owner, ref, int(rid))).fetchone() if rid else \
            c.execute("SELECT updated FROM reviews WHERE owner = ? AND ref = ?", (owner, ref)).fetchone()
    return not r or (r[0] or "") == seen


def newer(row, seen, *words):
    """0.9.9: whether what is stored was changed since the page that saves over it was opened (seen: the last change it knew).
    The same words are never another version (a save whose answer was lost). Nothing sent: not checked."""
    if not isinstance(seen, str) or not row or (row["updated"] or "") == seen:
        return False
    return [str(row.get(k) or "").strip() for k in ("title", "body", "notes")[:len(words)]] != [w.strip() for w in words]


def created_of(c, owner, ref, rid):
    r = c.execute("SELECT created FROM review_older WHERE id = ? AND owner = ? AND ref = ?", (int(rid), owner, ref)).fetchone()
    return r[0] if r else None


def delete(owner, ref, rid=0):
    """Deletes one review: an earlier one (rid), or the current one (rid 0), whose place the newest earlier one takes.
    Returns how many reviews of the title are left, or None when that review is not the user's."""
    from . import comments
    with db() as c:
        if rid:
            if not c.execute("DELETE FROM review_older WHERE id = ? AND owner = ? AND ref = ?", (int(rid), owner, ref)).rowcount:
                return None
            drop_draft(c, owner, ref, rid)
        else:
            if not c.execute("SELECT 1 FROM reviews WHERE owner = ? AND ref = ?", (owner, ref)).fetchone():
                return None
            top = c.execute("SELECT id, " + MOVES + " FROM review_older WHERE owner = ? AND ref = ? "  # nosec B608
                            "ORDER BY created DESC, id DESC LIMIT 1", (owner, ref)).fetchone()
            if top:
                c.execute("DELETE FROM drafts WHERE owner = ? AND ref = ?", (owner, ref))   # 0.9.8: of the review that goes, never of the one that takes its place
                c.execute("UPDATE reviews SET " + SET + " WHERE owner = ? AND ref = ?", _row(top[1:]) + (owner, ref))  # nosec B608
                c.execute("DELETE FROM review_older WHERE id = ?", (top[0],))
                _draft_to_front(c, owner, ref, top[0])
            else:
                _draft_to_front(c, owner, ref, "again")   # no review left: what was a second one is the first
                c.execute("DELETE FROM reviews WHERE owner = ? AND ref = ?", (owner, ref))
        comments.sweep(c)
        left = c.execute("SELECT (SELECT COUNT(*) FROM reviews WHERE owner = ? AND ref = ?) + "
                         "(SELECT COUNT(*) FROM review_older WHERE owner = ? AND ref = ?)", (owner, ref, owner, ref)).fetchone()[0]
        c.commit()
    return left


def drop_titles(c, owner, refs):
    """Every earlier review of these titles (My reviews › Select › Delete removes the whole title)."""
    c.executemany("DELETE FROM review_older WHERE owner = ? AND ref = ?", [(owner, r) for r in refs])
    c.executemany("DELETE FROM draft_more WHERE owner = ? AND ref = ?", [(owner, r) for r in refs])
    from . import comments
    comments.sweep(c)


def add_older(c, owner, ref, title, body, rating, created, updated):
    """An earlier review from an import (Keep both); settle() puts it in its place by date."""
    c.execute("INSERT INTO review_older (owner, ref, title, body, rating, created, updated) VALUES (?,?,?,?,?,?,?)",
              (owner, ref, title or "", body or "", rating, created, updated))
    settle(c, owner, ref)


def set_date(c, owner, ref, rid, created):
    """One review keeps another date (an import's same review with the file's date); then the newest goes in front."""
    if rid:
        c.execute("UPDATE review_older SET created = ? WHERE id = ? AND owner = ? AND ref = ?", (created, int(rid), owner, ref))
    else:
        c.execute("UPDATE reviews SET created = ? WHERE owner = ? AND ref = ?", (created, owner, ref))
    settle(c, owner, ref)
