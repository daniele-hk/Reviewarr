"""Quick notes (0.8.2): short private notes on a title, written while watching. One row per note, always read and
written for the signed-in user (owner()); the routes live in routes.py."""
from .db import db
from .util import now

MAX_CHARS = 5000      # one note
MAX_PER_TITLE = 200   # a title with more refuses new ones (a script cannot fill the disk through one title)
AI_CHARS = 5000       # what the assistant receives at most, newest notes first

DDL = """CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL COLLATE NOCASE,
           ref TEXT NOT NULL, item_key TEXT NOT NULL DEFAULT '', label TEXT NOT NULL DEFAULT '', level TEXT NOT NULL DEFAULT '',
           body TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL)"""


def _row(r):
    return {"id": r[0], "body": r[1], "created": r[2], "updated": r[3]}


def for_ref(who, ref):
    """The user's notes on one title, newest first."""
    with db() as c:
        rows = c.execute("SELECT id, body, created, updated FROM notes WHERE owner = ? AND ref = ? ORDER BY created DESC, id DESC",
                         (who, ref)).fetchall()
    return [_row(r) for r in rows]


def counts(who):
    """{ref: number of notes} for the user (search results, To review)."""
    with db() as c:
        return {r[0]: r[1] for r in c.execute("SELECT ref, COUNT(*) FROM notes WHERE owner = ? GROUP BY ref", (who,))}


def newer(who, ref, note_id, body, seen):
    """0.9.9: the note as it is now, when it was changed since the page that saves over it read it (seen: the last change it
    knew) and says something else; else None. Nothing sent: not checked."""
    if note_id is None or not isinstance(seen, str):
        return None
    n = next((x for x in for_ref(who, ref) if x["id"] == note_id), None)
    return n if n and n["updated"] != seen and n["body"].strip() != body.strip() else None


def save(who, item, body, note_id=None):
    """Creates a note (note_id None) or rewrites one of the user's own. An empty text deletes the note.
    Returns (note or None, error or None)."""
    body = body[:MAX_CHARS]
    with db() as c:
        if note_id is not None:
            if not c.execute("SELECT 1 FROM notes WHERE id = ? AND owner = ? AND ref = ?", (note_id, who, item["ref"])).fetchone():
                return None, "Note not found"
            if not body.strip():
                c.execute("DELETE FROM notes WHERE id = ? AND owner = ?", (note_id, who))
                c.commit()
                return None, None
            at = now()
            c.execute("UPDATE notes SET body = ?, updated = ? WHERE id = ? AND owner = ?", (body, at, note_id, who))
            c.commit()
            r = c.execute("SELECT id, body, created, updated FROM notes WHERE id = ?", (note_id,)).fetchone()
            return _row(r), None
        if not body.strip():
            return None, None
        if c.execute("SELECT COUNT(*) FROM notes WHERE owner = ? AND ref = ?", (who, item["ref"])).fetchone()[0] >= MAX_PER_TITLE:
            return None, "Too many notes on this title"
        at = now()
        cur = c.execute("INSERT INTO notes (owner, ref, item_key, label, level, body, created, updated) VALUES (?,?,?,?,?,?,?,?)",
                        (who, item["ref"], item["key"], item["label"], item["level"], body, at, at))
        c.commit()
        return {"id": cur.lastrowid, "body": body, "created": at, "updated": at}, None


def delete(who, note_id):
    """Deletes one of the user's own notes; False when there is no such note for this user."""
    with db() as c:
        n = c.execute("DELETE FROM notes WHERE id = ? AND owner = ?", (note_id, who)).rowcount
        c.commit()
    return n > 0


def clear(who, ref):
    """0.8.3 Erase all notes: deletes every note of the user on one title; returns how many went."""
    with db() as c:
        n = c.execute("DELETE FROM notes WHERE owner = ? AND ref = ?", (who, ref)).rowcount
        c.commit()
    return n


def for_ai(who, ref, typed=""):
    """The notes as one block for the assistant's prompt (only when the user asks for it), newest first.
    typed: the impressions sent beside them; the note that keeps them (0.9.1) is not sent twice."""
    out, size = [], 0
    for n in for_ref(who, ref):
        t = n["body"].strip()
        if t == typed.strip():
            continue
        if size + len(t) > AI_CHARS:
            break
        out.append("- " + t.replace("\n", " "))
        size += len(t) + 3   # with its dash and its line
    return "\n".join(out)
