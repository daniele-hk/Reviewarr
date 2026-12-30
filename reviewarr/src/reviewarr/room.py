"""0.9.8 ceilings for each user, far above what a person writes: against a script that fills the disk or the day's requests.

- Words: everything a user writes (reviews, earlier ones, drafts, notes, Diary pages) up to MAX_WORDS characters in all.
- The ratings of OMDb and MDBList have so many requests a day: pages from outside the library take at most half of them, and
  one user at most a quarter. The rest is for the library.
"""
import threading
import time
from datetime import datetime, timezone

from .db import db

MAX_WORDS = 100 * 1000 * 1000
FULL = "Your account holds too much text: delete something first"
A_ROW = 200    # characters each text counts at least: a million empty ones fill the disk as well
COUNTED = 30   # seconds a count is used again: a save must not read everything each time
_TEXTS = (("reviews", "title", "body"), ("review_older", "title", "body"), ("drafts", "title", "body", "notes"), ("draft_more", "title", "body", "notes"), ("notes", "body"),
          ("diary_pages", "data"))
_words, _lock = {}, threading.Lock()


def words(who):
    """Characters this user keeps, counted at most every COUNTED seconds."""
    k = who.lower()
    hit = _words.get(k)
    if hit and time.monotonic() - hit[0] < COUNTED:
        return hit[1]
    n = 0
    with db() as c:
        for table, *cols in _TEXTS:
            n += c.execute("SELECT COALESCE(SUM(%s), 0) + COUNT(*) * %d FROM %s WHERE owner = ?"  # nosec B608 (fixed names)
                           % (" + ".join("LENGTH(COALESCE(%s, ''))" % x for x in cols), A_ROW, table), (who,)).fetchone()[0]
    if len(_words) > 1000:
        _words.clear()
    _words[k] = (time.monotonic(), n)
    return n


def full(who):
    return words(who) >= MAX_WORDS


class Share:
    """The part of a service's requests of a day that pages outside the library may use."""

    def __init__(self, a_day):
        self.a_day, self.day, self.all, self.who = a_day, "", 0, {}

    def take(self):
        """True when one more may be asked now, for the signed-in user."""
        from flask import has_request_context
        from .auth import owner
        who, day = owner().lower() if has_request_context() else "", datetime.now(timezone.utc).date().isoformat()
        with _lock:
            if self.day != day:
                self.day, self.all, self.who = day, 0, {}
            if self.all >= self.a_day // 2 or self.who.get(who, 0) >= self.a_day // 4:
                return False
            self.all += 1
            self.who[who] = self.who.get(who, 0) + 1
            return True
