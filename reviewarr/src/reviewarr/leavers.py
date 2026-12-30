"""0.9.8 what an account leaves behind when it goes: nothing.

Deleting a user is one transaction for the database (auth.users_delete calls drop_rows in it), then a list of steps for what
lives elsewhere: files, the plays, what is kept in memory. The name stays in `leavers` until every step is done: one that
fails, or a restart in the middle, is tried again at the start and once a day.
A restore can make accounts disappear too, and it must stay possible to undo it: there nothing is deleted at once, but
whoever gets the same name later starts clean (start_clean).
"""
import json

from .db import db
from .logs import log
from .util import describe, now

DDL = "CREATE TABLE IF NOT EXISTS leavers (username TEXT PRIMARY KEY COLLATE NOCASE, at TEXT NOT NULL)"


NOBODY = "a deleted user"
SIGNED = (("care_history", "by"), ("care_plan", "set_by"), ("requests", "decided_by"), ("issues", "fixed_by"), ("request_lists", "suspended_by"),
          ("ai_hosts", "decided_by"), ("discover_blocklist", "by_user"))


def _settings(who):
    """Who paused a job, or switched on the deletes from title pages."""
    from .settings import change_section
    mine = lambda v: isinstance(v, dict) and str(v.get("by") or "").lower() == who.lower()  # noqa: E731

    def paused(s):
        for k, v in s.items():
            if mine(v):
                s[k] = dict(v, by=NOBODY)

    def one(s):
        if mine(s):
            s["by"] = NOBODY
    change_section("paused", paused)
    change_section("filedelete", one)


def drop_rows(c, who):
    """Inside the deletion itself: the stored keys, requests, lists and reports, and the notices that name this user."""
    from .aikeys import secret_names as ai_names
    from .medialinks import NAMES, secret_names as link_names
    from .plexwl import _secret as list_secret
    c.executemany("DELETE FROM secrets WHERE name = ?", [(n,) for n in link_names(who) + ai_names(who) + [list_secret(who)]])
    for kind, table in (("req-new:", "requests"), ("issue-new:", "issues")):
        c.execute("DELETE FROM notices WHERE dkey IN (SELECT ? || id FROM %s WHERE owner = ?)" % table, (kind, who))  # nosec B608 (fixed names)
    lists = {str(r[0]) for r in c.execute("SELECT id FROM request_lists WHERE owner = ?", (who,))}
    if lists:   # "list-<what>:<id>:<when>"
        told = [r for r in c.execute("SELECT id, dkey FROM notices WHERE dkey LIKE 'list-%'").fetchall() if r[1].split(":")[1:2] and r[1].split(":")[1] in lists]
        c.executemany("DELETE FROM notices WHERE id = ?", [(r[0],) for r in told])
    for start in ["ai-host:%s:" % who.lower()] + ["link:%s:%s:" % (s, who.lower()) for s in NAMES]:
        c.execute("DELETE FROM notices WHERE substr(dkey, 1, ?) = ?", (len(start), start))
    c.execute("DELETE FROM request_votes WHERE owner = ? OR req_id IN (SELECT id FROM requests WHERE owner = ?)", (who, who))
    for table in ("requests", "issues", "request_lists"):
        c.execute("DELETE FROM %s WHERE owner = ?" % table, (who,))  # nosec B608 (fixed names)
    c.execute("DELETE FROM sessions WHERE username = ?", (who,))
    # the name also leaves what stays for the others: who decided, who deleted, who planned (what was done is kept)
    have = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for table, col in SIGNED:
        if table in have:
            c.execute("UPDATE %s SET %s = ? WHERE %s = ? COLLATE NOCASE" % (table, col, col), (NOBODY, who))  # nosec B608 (fixed names)
    if "care_history" in have:
        for hid, owners in c.execute("SELECT id, owners FROM care_history WHERE owners != ''").fetchall():
            try:
                was = json.loads(owners)
                new = [NOBODY if str(o).lower() == who.lower() else o for o in was]
            except (TypeError, ValueError):
                continue
            if new != was:
                c.execute("UPDATE care_history SET owners = ? WHERE id = ?", (json.dumps(new), hid))
    c.execute("DELETE FROM notices WHERE dkey LIKE 'care-post:%' AND substr(title, 1, ?) = ? COLLATE NOCASE", (len(who) + 11, who + " postponed "))
    c.execute("INSERT OR REPLACE INTO leavers (username, at) VALUES (?, ?)", (who, now()))


def _photo(who):
    from .routes_me import _remove_avatar
    if not _remove_avatar(who):
        raise OSError("the photo could not be removed")


def _steps():
    from . import aikeys, care, dsclist, feeds, history, importer, manual, medialinks, notify, ratesync, recap, reqs, silowl, watchlists
    return (("the settings", _settings), ("the year in review", recap.forget), ("an import", importer.forget_user), ("Library care", care.forget_user), ("Discover", dsclist.forget),
            ("feeds", lambda who: feeds._match_cache.clear()), ("the photo", _photo), ("the media server keys", medialinks.forget_keys),
            ("the ratings file", ratesync.forget), ("the AI keys", aikeys.forget), ("the requests", reqs.forget_user),
            ("the plays", history.forget_user), ("titles added by hand", manual._forget), ("the Silo watchlist", silowl.forget),
            ("the watchlists", watchlists.forget), ("the pictures of the channels", lambda who: notify.sweep_icons()))


def _clear(who):
    """Every step, also after one that fails. Returns the names of the ones that did."""
    bad = []
    for what, fn in _steps():
        try:
            fn(who)
        except Exception as e:  # noqa: BLE001  the others go on; this one is tried again (tick)
            bad.append(what)
            log("app", "Deleted user %s: %s not cleaned yet, tried again later (%s)" % (who, what, describe(e)), "warn")
    return bad


def finish(who):
    """The steps after the deletion. True when nothing is left."""
    if _clear(who):
        return False
    with db() as c:
        c.execute("DELETE FROM leavers WHERE username = ?", (who,))
        c.commit()
    return True


def start_clean(who):
    """A new account has just been made: nothing kept under its name (a photo, plays, keys, what a job wrote late for who
    had it before) belongs to it."""
    from .auth import USER_TABLES
    from .comments import leave, sweep
    with db() as c:
        leave(c, who)
        for table in USER_TABLES:
            c.execute("DELETE FROM %s WHERE owner = ?" % table, (who,))  # nosec B608 (fixed names)
        sweep(c)
        drop_rows(c, who)
        c.commit()
    _clear(who)
    from .invites import forget
    forget(who)
    with db() as c:
        c.execute("DELETE FROM leavers WHERE username = ?", (who,))
        c.commit()


def tick():
    """At the start and once a day: the deletions that did not end. A name in use again was cleaned by start_clean."""
    with db() as c:
        c.execute("DELETE FROM leavers WHERE username IN (SELECT username FROM users)")
        c.commit()
        names = [r[0] for r in c.execute("SELECT username FROM leavers").fetchall()]
    for who in names:
        finish(who)
    from .withdrawn import sweep
    try:
        sweep()
    except Exception as e:  # noqa: BLE001
        log("app", "What restores had put aside could not be cleaned: %s" % describe(e), "warn")


def after_restore():
    """The database is another one: what was read from the old one is forgotten, and an import still running stops. Nothing is
    deleted here: the restore may still fail (backups._settled does that, at the end)."""
    from . import dsclist, feeds, importer, manual, medialinks, recap, siloserver, silowl, watchlists
    from . import auth, mal
    for fn in (siloserver.after_restore, mal.forget_matches, auth._pending.clear, importer.stop_all, manual.forget_all, medialinks._cache.clear, recap._teaser.clear, feeds._match_cache.clear, dsclist.forget_all, silowl._cache.clear, watchlists._plex.clear):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            log("app", "After the restore: %s" % describe(e), "warn")
