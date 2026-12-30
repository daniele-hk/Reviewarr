"""Event log: security events (sign-in, users, keys) and app activity (scans, syncs, backups, errors).
Kept in data/logs.db for 90 days (at most 50,000 events). Messages are redacted before they are stored."""
import os
import re
import sqlite3
import sys
import threading
from contextlib import closing
from datetime import datetime, timedelta, timezone

from flask import g, has_request_context

from .util import DATA, now, redact

LOGS_DB = os.path.join(DATA, "logs.db")
CATS = ("security", "app")
LEVELS = ("info", "warn", "error")
_SAME = {"warning": "warn", "critical": "error"}   # 0.9.8: other names of the same thing, never kept as "info"
_lock = threading.Lock()
_count = [0]
KEEP = 50000   # events kept of each category


_LINES = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")
_TURNS = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]")


def one_line(s):
    """0.9.8: what other people typed cannot start a line of its own, nor turn the direction of the text."""
    return _TURNS.sub("", _LINES.sub(" ", str(s or "")))


def _conn():
    c = sqlite3.connect(LOGS_DB, timeout=10)
    c.execute("""CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, cat TEXT NOT NULL,
                 level TEXT NOT NULL, msg TEXT NOT NULL, user TEXT DEFAULT '', ip TEXT DEFAULT '')""")
    c.execute("CREATE INDEX IF NOT EXISTS events_at ON events(at)")
    return c


def log(cat, msg, level="info", user=None, ip=None):
    """Never raises: logging must not break what it describes."""
    level = _SAME.get(level, level)
    try:
        if has_request_context():
            from . import auth
            if user is None:
                if "rv_user" not in g and not g.get("rv_who"):   # forgotten on purpose (sessions just ended): asked again
                    g.rv_who = True
                    try:
                        auth.current_user()
                    finally:
                        g.rv_who = False
                u = getattr(g, "rv_user", None) if "rv_user" in g else None
                user = (u or {}).get("username") or ""
            if ip is None:
                ip = auth.client_ip()
        with _lock, closing(_conn()) as c:
            c.execute("INSERT INTO events (at, cat, level, msg, user, ip) VALUES (?,?,?,?,?,?)",
                      (now(), cat if cat in CATS else "app", level if level in LEVELS else "info",
                       one_line(redact(msg))[:600], one_line(user)[:40], one_line(ip)[:64]))
            _count[0] += 1
            if _count[0] % 500 == 1:
                limit = (datetime.now(timezone.utc) - timedelta(days=90)).isoformat(timespec="seconds")
                c.execute("DELETE FROM events WHERE at < ?", (limit,))
                # each category keeps its own KEEP: app events (errors anyone can cause) never push out the security ones
                # nor do the events of one account push out everybody else's: at most half of the places are theirs
                for k in CATS:
                    for (who,) in c.execute("SELECT user FROM events WHERE cat = ? GROUP BY user HAVING COUNT(*) > ?", (k, KEEP // 2)).fetchall():
                        c.execute("""DELETE FROM events WHERE cat = ? AND user = ? AND id < (SELECT id FROM events WHERE cat = ? AND user = ?
                                     ORDER BY id DESC LIMIT 1 OFFSET ?)""", (k, who, k, who, KEEP // 2 - 1))
                    c.execute("""DELETE FROM events WHERE cat = ? AND id < (SELECT id FROM events WHERE cat = ?
                                 ORDER BY id DESC LIMIT 1 OFFSET ?)""", (k, k, KEEP - 1))
            c.commit()
    except Exception as e:  # noqa: BLE001  the container's log, or nobody would know
        try:
            print("Reviewarr event not written (%s): %s %s: %s" % (type(e).__name__, cat, level, one_line(redact(msg))[:600]), file=sys.stderr, flush=True)
        except Exception:  # noqa: BLE001  nosec B110
            pass


def query(cat="", level="", q="", before=None, limit=200):
    sql, args = "SELECT id, at, cat, level, msg, user, ip FROM events WHERE 1=1", []
    if cat in CATS:
        sql += " AND cat = ?"; args.append(cat)
    if level in LEVELS:
        sql += " AND level = ?"; args.append(level)
    if q:
        like = q[:80].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")   # typed % and _ are plain characters
        sql += " AND (msg LIKE ? ESCAPE '\\' OR user LIKE ? ESCAPE '\\')"; args += ["%" + like + "%"] * 2
    if before:
        sql += " AND id < ?"; args.append(int(before))
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(min(max(int(limit), 1), 500))
    with closing(_conn()) as c:
        rows = c.execute(sql, args).fetchall()
    return [dict(zip(("id", "at", "cat", "level", "msg", "user", "ip"), r)) for r in rows]
