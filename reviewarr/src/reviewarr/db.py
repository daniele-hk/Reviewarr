import json
import os
import sqlite3
from contextlib import closing

from .util import DATA, DB_PATH

REVIEW_COLS = ["ref", "level", "label", "imdb", "plex_key", "title", "body", "rating", "created", "updated", "genres", "posted"]

SHARE_COLS = ["shared", "spoilers", "sid"]   # 0.9.7 shared.py: read with a review, never exported

REVIEWS_DDL = """CREATE TABLE IF NOT EXISTS reviews (
                   owner TEXT NOT NULL DEFAULT '' COLLATE NOCASE, ref TEXT NOT NULL, level TEXT, label TEXT, imdb TEXT,
                   plex_key TEXT, title TEXT, body TEXT, rating REAL, created TEXT, updated TEXT, genres TEXT DEFAULT '',
                   posted TEXT NOT NULL DEFAULT '',
                   PRIMARY KEY (owner, ref))"""

USER_EXTRA = [("role", "TEXT NOT NULL DEFAULT 'user'"), ("epoch", "INTEGER NOT NULL DEFAULT 0"),
              ("mfa_secret", "TEXT DEFAULT ''"), ("mfa_enabled", "INTEGER NOT NULL DEFAULT 0"),
              ("mfa_last", "INTEGER NOT NULL DEFAULT 0"), ("recovery", "TEXT DEFAULT '[]'"),
              ("must_change", "INTEGER NOT NULL DEFAULT 0"),   # 0.6.0: a temporary password set by an admin must be changed
              ("tautulli_user", "TEXT DEFAULT ''"),             # 0.6.0: whose Tautulli history is this user's
              ("tracearr_user", "TEXT DEFAULT ''"),             # 0.8.10: whose Tracearr history (identity id) is this user's
              ("temp_until", "TEXT DEFAULT ''"),               # 0.6.1: a temporary password works until then
              ("last_seen", "TEXT DEFAULT ''")]                # 0.7.4: the day this user last opened Reviewarr (Settings › Users)


NOTIFY_DDL = (
    """CREATE TABLE IF NOT EXISTS channels (
         id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL COLLATE NOCASE, kind TEXT NOT NULL,
         name TEXT NOT NULL, secret TEXT NOT NULL, hint TEXT DEFAULT '', enabled INTEGER NOT NULL DEFAULT 1,
         created TEXT, last_ok TEXT DEFAULT '', last_error TEXT DEFAULT '')""",
    """CREATE TABLE IF NOT EXISTS follows (
         owner TEXT NOT NULL COLLATE NOCASE, fkey TEXT NOT NULL, kind TEXT NOT NULL, tmdb TEXT DEFAULT '',
         imdb TEXT DEFAULT '', title TEXT NOT NULL, year INTEGER, poster TEXT DEFAULT '', item_key TEXT DEFAULT '',
         created TEXT, PRIMARY KEY (owner, fkey))""",
    """CREATE TABLE IF NOT EXISTS notices (
         id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL COLLATE NOCASE, at TEXT NOT NULL,
         kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT DEFAULT '', link TEXT DEFAULT '', dkey TEXT NOT NULL,
         read INTEGER NOT NULL DEFAULT 0, pending TEXT DEFAULT '[]', sent_at TEXT DEFAULT '',
         UNIQUE (owner, dkey))""",
)


def db():
    c = sqlite3.connect(DB_PATH, timeout=15)
    return closing(c)


def init_db(path=None):
    """Create or upgrade the database. Safe to run on databases written by any older version."""
    os.makedirs(DATA, exist_ok=True)
    with closing(sqlite3.connect(path or DB_PATH, timeout=15)) as c:
        c.execute("""CREATE TABLE IF NOT EXISTS users (
                       username TEXT PRIMARY KEY COLLATE NOCASE, pw TEXT NOT NULL, created TEXT NOT NULL)""")
        ucols = [r[1] for r in c.execute("PRAGMA table_info(users)")]
        for name, ddl in USER_EXTRA:
            if name not in ucols:
                c.execute("ALTER TABLE users ADD COLUMN %s %s" % (name, ddl))
        if not c.execute("SELECT 1 FROM users WHERE role = 'admin'").fetchone():
            c.execute("UPDATE users SET role = 'admin' WHERE rowid = (SELECT MIN(rowid) FROM users)")

        cols = [r[1] for r in c.execute("PRAGMA table_info(reviews)")]
        if cols and "genres" not in cols:
            c.execute("ALTER TABLE reviews ADD COLUMN genres TEXT DEFAULT ''")
        if cols and "posted" not in cols:   # 0.6.9: the sites where the review was posted ("imdb|letterboxd")
            c.execute("ALTER TABLE reviews ADD COLUMN posted TEXT NOT NULL DEFAULT ''")
        if cols and "owner" not in cols:   # very old versions: reviews had no owner
            c.execute("ALTER TABLE reviews RENAME TO reviews_old")
            c.execute(REVIEWS_DDL)
            c.execute("INSERT INTO reviews (owner,%s) SELECT '',%s FROM reviews_old" % (",".join(REVIEW_COLS), ",".join(REVIEW_COLS)))  # nosec B608
            c.execute("DROP TABLE reviews_old")
        else:
            c.execute(REVIEWS_DDL)
        from .reviewstack import DDL as OLDER_DDL, DRAFTS_DDL, INDEX as OLDER_INDEX, add_columns as older_columns   # 0.8.19: the earlier reviews of a title
        c.execute(OLDER_DDL)
        older_columns(c)
        c.execute(OLDER_INDEX)
        c.execute(DRAFTS_DDL)   # 0.9.6
        c.execute("""CREATE TABLE IF NOT EXISTS seen (
                       owner TEXT COLLATE NOCASE, key TEXT, at TEXT, PRIMARY KEY (owner, key))""")
        c.execute("""CREATE TABLE IF NOT EXISTS tags (
                       owner TEXT COLLATE NOCASE, ref TEXT, tag TEXT COLLATE NOCASE, PRIMARY KEY (owner, ref, tag))""")
        c.execute("""CREATE TABLE IF NOT EXISTS drafts (
                       owner TEXT NOT NULL COLLATE NOCASE, ref TEXT NOT NULL, item_key TEXT, label TEXT, level TEXT,
                       title TEXT, body TEXT, notes TEXT, rating REAL, updated TEXT, PRIMARY KEY (owner, ref))""")
        from .shared import add_columns   # 0.9.7: reviews shared with the other users
        add_columns(c)
        c.execute("""CREATE TABLE IF NOT EXISTS prefs (owner TEXT PRIMARY KEY COLLATE NOCASE, data TEXT NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS secrets (name TEXT PRIMARY KEY, value TEXT NOT NULL, updated TEXT)""")
        # 0.6.0: sessions live on the server (the cookie only carries a random id; signing out really ends it)
        c.execute("""CREATE TABLE IF NOT EXISTS sessions (sid TEXT PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE, created TEXT NOT NULL,
                       seen TEXT NOT NULL, agent TEXT DEFAULT '', ip TEXT DEFAULT '')""")
        c.execute("CREATE INDEX IF NOT EXISTS sessions_user ON sessions (username)")
        # 0.6.1: browsers that signed in successfully ("known devices": never slowed down by failures from elsewhere)
        c.execute("CREATE TABLE IF NOT EXISTS devices (hash TEXT PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE, created TEXT NOT NULL)")
        for ddl in NOTIFY_DDL:
            c.execute(ddl)
        c.execute("""CREATE TABLE IF NOT EXISTS news (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, kind TEXT NOT NULL,
                       title TEXT NOT NULL, body TEXT DEFAULT '', link TEXT DEFAULT '', poster TEXT DEFAULT '', dkey TEXT NOT NULL UNIQUE,
                       ref TEXT DEFAULT '')""")
        c.execute("""CREATE TABLE IF NOT EXISTS feed_items (feed TEXT NOT NULL, guid TEXT NOT NULL, title TEXT NOT NULL, link TEXT NOT NULL,
                       at TEXT NOT NULL, summary TEXT DEFAULT '', seen TEXT, PRIMARY KEY (feed, guid))""")
        c.execute("CREATE INDEX IF NOT EXISTS feed_items_at ON feed_items (at)")
        if "image" not in [r[1] for r in c.execute("PRAGMA table_info(feed_items)")]:   # 0.5.3: the picture of a headline
            c.execute("ALTER TABLE feed_items ADD COLUMN image TEXT NOT NULL DEFAULT ''")
            try:   # once: the 0.5.2 "In the news" notices matched common words ("from"); the good ones come back with stricter rules
                c.execute("DELETE FROM notices WHERE kind = 'headlines'")
            except sqlite3.Error:
                pass
        c.execute("""CREATE TABLE IF NOT EXISTS mal_match (item_key TEXT PRIMARY KEY, mal_id INTEGER NOT NULL DEFAULT 0,
                       source TEXT NOT NULL DEFAULT '', at TEXT)""")
        if "device" not in [r[1] for r in c.execute("PRAGMA table_info(sessions)")]:   # 0.8.0: the known device a session made
            c.execute("ALTER TABLE sessions ADD COLUMN device TEXT DEFAULT ''")
        if "born" not in [r[1] for r in c.execute("PRAGMA table_info(sessions)")]:   # 0.9.8: when the account it belongs to was made
            c.execute("ALTER TABLE sessions ADD COLUMN born TEXT NOT NULL DEFAULT ''")
        if "sent" not in [r[1] for r in c.execute("PRAGMA table_info(channels)")]:   # 0.4.5: how many notifications went out
            c.execute("ALTER TABLE channels ADD COLUMN sent INTEGER NOT NULL DEFAULT 0")
        fcols = [r[1] for r in c.execute("PRAGMA table_info(follows)")]
        if "muted" not in fcols:   # 0.4.3: mute a followed title
            c.execute("ALTER TABLE follows ADD COLUMN muted TEXT NOT NULL DEFAULT ''")
        if "steps" not in fcols:   # 0.5.0: which releases of a movie to be told about ('' = all)
            c.execute("ALTER TABLE follows ADD COLUMN steps TEXT NOT NULL DEFAULT ''")
        if "app" not in [r[1] for r in c.execute("PRAGMA table_info(notices)")]:   # 0.4.1: in-app can be switched off per rule
            c.execute("ALTER TABLE notices ADD COLUMN app INTEGER NOT NULL DEFAULT 1")
        # 0.7.3: each user's own Plex / Jellyfin account (the key itself is in secrets, encrypted) and what it watched
        c.execute("""CREATE TABLE IF NOT EXISTS media_links (owner TEXT NOT NULL COLLATE NOCASE, server TEXT NOT NULL,
                       account TEXT NOT NULL DEFAULT '', account_id TEXT NOT NULL DEFAULT '', server_name TEXT NOT NULL DEFAULT '',
                       owned INTEGER NOT NULL DEFAULT 0, linked TEXT NOT NULL DEFAULT '', read_at TEXT NOT NULL DEFAULT '',
                       read_error TEXT NOT NULL DEFAULT '', PRIMARY KEY (owner, server))""")
        if "scopes" not in [r[1] for r in c.execute("PRAGMA table_info(media_links)")]:   # 0.8.13: a Silo key's scopes ('' = unknown)
            c.execute("ALTER TABLE media_links ADD COLUMN scopes TEXT NOT NULL DEFAULT ''")
        if "server_id" not in [r[1] for r in c.execute("PRAGMA table_info(media_links)")]:   # 0.9.8: the server that gave the key
            c.execute("ALTER TABLE media_links ADD COLUMN server_id TEXT NOT NULL DEFAULT ''")
        c.execute("""CREATE TABLE IF NOT EXISTS media_watched (owner TEXT NOT NULL COLLATE NOCASE, server TEXT NOT NULL,
                       ext TEXT NOT NULL, watched INTEGER NOT NULL DEFAULT 0, watched_at TEXT NOT NULL DEFAULT '',
                       unplayed INTEGER NOT NULL DEFAULT -1, PRIMARY KEY (owner, server, ext))""")
        from .ratesync import DDL as SYNC_DDL   # 0.8.14: each user's Ratings sync file, skips and ratings on their servers
        for ddl in SYNC_DDL:
            c.execute(ddl)
        from .watchmark import DDL as MARKS_DDL   # 0.8.14: marks kept in Reviewarr only
        c.execute(MARKS_DDL)
        # 0.7.4: a user's own AI server on the home network, used only once an admin allowed that host and port
        c.execute("""CREATE TABLE IF NOT EXISTS ai_hosts (owner TEXT NOT NULL COLLATE NOCASE, host TEXT NOT NULL, port INTEGER NOT NULL,
                       state TEXT NOT NULL DEFAULT 'waiting', asked TEXT NOT NULL DEFAULT '', decided TEXT NOT NULL DEFAULT '',
                       decided_by TEXT NOT NULL DEFAULT '', PRIMARY KEY (owner, host, port))""")
        c.execute("""CREATE TABLE IF NOT EXISTS ai_usage (owner TEXT NOT NULL COLLATE NOCASE, month TEXT NOT NULL, choice TEXT NOT NULL,
                       n INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (owner, month, choice))""")
        from .notes import DDL as NOTES_DDL   # 0.8.2: quick notes
        c.execute(NOTES_DDL)
        c.execute("CREATE INDEX IF NOT EXISTS notes_owner_ref ON notes (owner, ref)")
        from .diary import DDL_PAGES, DDL_STICKERS   # 0.9.0: the Diary
        c.execute(DDL_PAGES)
        c.execute(DDL_STICKERS)
        from .manual import DDL_KEPT, DDL_MOVED, DDL_TITLES, DDL_WATCH   # 0.8.3: titles added by hand
        c.execute(DDL_TITLES)
        c.execute(DDL_WATCH)
        c.execute(DDL_KEPT)
        c.execute(DDL_MOVED)
        from .dschide import DDL_BLOCK, DDL_HIDDEN   # 0.8.6: Discover, Not interested and the blocklist
        c.execute(DDL_HIDDEN)
        c.execute(DDL_BLOCK)
        from .reqs import DDL as REQ_DDL, DDL_USER as REQ_USER, DDL_VOTES as REQ_VOTES   # 0.8.7: requests
        c.execute(REQ_DDL)
        c.execute(REQ_VOTES)
        c.execute(REQ_USER)
        c.execute("CREATE INDEX IF NOT EXISTS requests_title ON requests (kind, ext_id)")
        for col in ("source", "in_lib_at", "perm", "adding"):   # 0.9.8: the permission it needed; when it was being added   # 0.8.7 delivery 2: where a request came from; 0.8.8: when it reached the library
            try:
                c.execute("ALTER TABLE requests ADD COLUMN %s TEXT NOT NULL DEFAULT ''" % col)  # nosec B608 (fixed names)
            except Exception:  # noqa: BLE001  already there
                pass
        from .leavers import DDL as LEAVERS_DDL   # 0.9.8: deleted accounts still being cleaned
        c.execute(LEAVERS_DDL)
        from .issues import DDL as ISSUES_DDL   # 0.8.8: issue reports
        c.execute(ISSUES_DDL)
        from .comments import add_table as comments_table   # 0.9.7: comments under shared reviews
        comments_table(c)
        from .care import DDL_ADDED, DDL_HISTORY, DDL_PLAN   # 0.8.9: Library care
        c.execute(DDL_ADDED)
        c.execute(DDL_PLAN)
        c.execute(DDL_HISTORY)
        from .reqlists import DDL as LISTS_DDL, EXTRA as LISTS_EXTRA
        c.execute(LISTS_DDL)
        have = {r[1] for r in c.execute("PRAGMA table_info(request_lists)").fetchall()}
        for col, decl in LISTS_EXTRA:   # 0.8.7 step 3: own lists, admin lists, suspensions
            if col not in have:
                c.execute("ALTER TABLE request_lists ADD COLUMN %s %s" % (col, decl))  # nosec B608 (fixed names)
        first = c.execute("SELECT username FROM users ORDER BY rowid LIMIT 1").fetchone()
        if first:
            adopt_orphans(c, first[0])
        c.commit()


def adopt_orphans(c, username):
    """Whatever was written while sign-in was off belongs to the first user."""
    for table in ("reviews", "review_older", "seen", "tags", "drafts", "draft_more", "follows", "channels", "notices", "notes"):
        c.execute("UPDATE OR IGNORE %s SET owner = ? WHERE owner = ''" % table, (username,))  # nosec B608
    if not c.execute("SELECT 1 FROM prefs WHERE owner = ?", (username,)).fetchone():
        c.execute("UPDATE OR IGNORE prefs SET owner = ? WHERE owner = ''", (username,))


def has_words(r):
    """0.9.6: a review has words, a title or a text. A rating alone is only a rating."""
    return bool(((r.get("title") or "") + (r.get("body") or "")).strip())


def review_rows(owner=None, ref=None):
    """The user's rows, the last changed first. "told" (0.9.6): the title has a review with words, this one or an earlier
    one; False when there is only a rating, which counts in the averages but never as a review."""
    conds, args = [], []
    if owner is not None:
        conds.append("owner = ?"); args.append(owner)
    if ref is not None:
        conds.append("ref = ?"); args.append(ref)
    with db() as c:
        cur = c.execute("SELECT %s FROM reviews %s ORDER BY updated DESC" %  # nosec B608
                        (",".join(REVIEW_COLS + SHARE_COLS), ("WHERE " + " AND ".join(conds)) if conds else ""), args)
        rows = [dict(zip(REVIEW_COLS + SHARE_COLS, r)) for r in cur.fetchall()]
        behind = set()   # titles whose words are in an earlier review: asked only when some row has none
        if owner is not None and not all(has_words(d) for d in rows):
            behind = {r[0] for r in c.execute("SELECT ref FROM review_older WHERE owner = ? AND (title != '' OR body != '')", (owner,))}
    for d in rows:
        d["told"] = has_words(d) or d["ref"] in behind
        d["genres"] = [g for g in (d["genres"] or "").split("|") if g]
        d["posted"] = [g for g in (d["posted"] or "").split("|") if g]
    return rows


def get_review(ref, owner):
    if not ref:
        return None
    rows = review_rows(owner, ref)
    return rows[0] if rows else None


def get_prefs(owner):
    with db() as c:
        r = c.execute("SELECT data FROM prefs WHERE owner = ?", (owner,)).fetchone()
    return _prefs(r)


def _prefs(r):
    """Always an object: a damaged row is an empty one, for its user only."""
    try:
        p = json.loads(r[0]) if r else {}
    except (ValueError, TypeError, RecursionError):
        return {}
    return p if isinstance(p, dict) else {}


def change_prefs(owner, change):
    """0.9.8: the only way to change some preferences: read, changed and written in one transaction, so two saves at the
    same moment both count (the slower one used to put back what the other had just changed). `change` gets them and edits
    them in place; it answers False to leave them as they are. Nothing slow in it (no network, no other write).
    Returns the preferences."""
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute("SELECT data FROM prefs WHERE owner = ?", (owner,)).fetchone()
        p = _prefs(r)
        if change(p) is not False:
            c.execute("INSERT INTO prefs (owner, data) VALUES (?, ?) ON CONFLICT(owner) DO UPDATE SET data = excluded.data",
                      (owner, json.dumps(p)))
            c.commit()
    return p


def set_prefs(owner, data):
    """All of them at once (tests, a new account): what is there is replaced. See change_prefs."""
    with db() as c:
        c.execute("INSERT INTO prefs (owner, data) VALUES (?, ?) ON CONFLICT(owner) DO UPDATE SET data = excluded.data",
                  (owner, json.dumps(data)))
        c.commit()


def tag_map(who):
    with db() as c:
        rows = c.execute("SELECT ref, tag FROM tags WHERE owner = ? ORDER BY tag", (who,)).fetchall()
    out = {}
    for ref, tag in rows:
        out.setdefault(ref, []).append(tag)
    return out
