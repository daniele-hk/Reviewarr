"""0.9.8: is the server at a new Silo address the one of before?

Silo gives no identity of its own, and its accounts are numbered from 1 on every installation: after a change of server,
account 1 is somebody else. So an admin who saves another address says whether Silo only moved. When it is another server,
the links go and the recorded plays are set aside under names no account can have: nobody gets another person's history.
"""
from contextlib import closing
from datetime import datetime, timezone

from .db import db
from .logs import log
from .netguard import origin
from .settings import integ, load_settings, update_section
from .util import now

OLD = "silo:before-"


def _before():
    return load_settings()["siloserver"]["at"] or str(origin(integ("silo_url")) or "")


def here():
    """The place the Silo address leads to now, the container's variable included."""
    return str(origin(integ("silo_url")) or "")


def held():
    """The address changed outside Reviewarr (the container's variable): nothing of the users' goes there, and nothing it
    says is anybody's, until an admin says in Settings > Integrations whether it is the same server."""
    old, new = load_settings()["siloserver"]["at"], here()
    return bool(old and new and old != new) and _used()


HELD = "The Silo address has changed: an admin must open Settings › Integrations › Silo, save it, and say whether it is the same server."


def at_start():
    """The address the links belong to is written down; one that changed while Reviewarr was off is said."""
    old, new = load_settings()["siloserver"]["at"], here()
    if held():
        log("security", "The Silo address in the container's settings has changed: the links and the history of Silo wait until an admin saves "
            "it in Settings > Integrations and says whether it is the same server", "warn", user="", ip="")
    elif new and new != old:
        update_section("siloserver", at=new)


def _used():
    from .history import accounts_table
    from .tautulli import hdb
    with db() as c:
        accounts_table(c)
        if c.execute("SELECT 1 FROM media_links WHERE server = 'silo'").fetchone() or \
                c.execute("SELECT 1 FROM history_accounts WHERE account LIKE 'silo:%'").fetchone():
            return True
    with closing(hdb()) as c:
        return c.execute("SELECT 1 FROM plays WHERE user_id LIKE 'silo:%' AND user_id NOT LIKE ? LIMIT 1", (OLD + "%",)).fetchone() is not None


def must_ask(url):
    old = _before()
    return bool(old) and str(origin(url)) != old and _used()


def moved(url, same):
    """The address is being saved. same: what the admin said (None: nothing to ask, must_ask)."""
    old, new = _before(), str(origin(url) or "")
    if new and old and new != old and same is False:
        set_aside()
    update_section("siloserver", at=new or old)   # an address taken away and written again is still a change


def restored(before):
    """A full backup brought its own Silo address: the plays recorded here are not of its accounts. Returns what was put
    aside, for give_back()."""
    new = str(origin(integ("silo_url")) or "")
    update_section("siloserver", at=new or before)
    return _plays_aside() if before and new and new != before else []


def give_back(moved):
    """The restore failed, or was undone: the plays put aside by restored() are again of today's accounts."""
    from .playlog import _lock, mark_dups
    from .tautulli import hdb, reset_counts
    if not moved:
        return
    with _lock, closing(hdb()) as c:
        c.executemany("UPDATE OR IGNORE plays SET row_id = ?, user_id = 'silo:' || substr(user_id, instr(user_id, '.') + 1) WHERE row_id = ? AND user_id LIKE ?",
                      [(int(old), int(new), OLD + "%") for old, new in moved])
        mark_dups(c)
        c.commit()
    reset_counts()


def after_restore():
    """A database of before the change of server: its links are of the old one."""
    since = load_settings()["siloserver"]["since"]
    if since:
        _drop_links(since)


def set_aside():
    from . import medialinks, srvpeople
    medialinks.forget_silo()   # a sign-in half way, and the list of people: of the old one
    srvpeople.forget()
    links = _drop_links()
    update_section("siloserver", since=now())
    log("security", "Another Silo server: %d links removed, %d plays set aside" % (links, len(_plays_aside())), "warn")


def _drop_links(before=""):
    """The Silo links and the accounts given by hand (made before that moment, when there is one; an account without a
    date is of a version that kept none: older). Returns how many links."""
    from .history import accounts_table
    from .medialinks import _clean, links_of
    with db() as c:
        owners = [r[0] for r in c.execute("SELECT owner FROM media_links WHERE server = 'silo' AND (? = '' OR linked < ?)", (before, before))]
        accounts_table(c)
        given = c.execute("DELETE FROM history_accounts WHERE account LIKE 'silo:%' AND (? = '' OR given < ?)", (before, before)).rowcount
        c.commit()
    if before and (owners or given):
        log("security", "The restored data is of before the change of Silo server: %d links and %d accounts given by hand of the old one were taken out"
            % (len(owners), given), "warn")
    for who in owners:   # the keys stay on the old server: they must not be sent to the new one, not even to close them
        for lk in links_of(who):
            if lk["server"] == "silo":
                _clean(who, lk)
    return len(owners)


def _plays_aside():
    """[(row id before, row id now)] of the plays that changed name."""
    from .playlog import LIVE_DDL, _lock, mark_dups, row_id
    from .tautulli import hdb, reset_counts
    tag = "before-%s" % datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    with _lock, closing(hdb()) as c:
        rows = c.execute("SELECT row_id, user_id FROM plays WHERE user_id LIKE 'silo:%' AND user_id NOT LIKE ?", (OLD + "%",)).fetchall()
        moved = [(rid, row_id("silo", "%s:%s" % (tag, rid))) for rid, _uid in rows]
        c.executemany("UPDATE plays SET row_id = ?, user_id = ? WHERE row_id = ?",   # its own number too: the new server counts from 1 again
                      [(new, "silo:%s.%s" % (tag, uid[5:]), rid) for (rid, new), (_rid, uid) in zip(moved, rows)])
        c.execute(LIVE_DDL)   # nothing was ever recorded: not there yet
        c.execute("DELETE FROM live_plays WHERE k LIKE 'silo|%'")
        mark_dups(c)
        c.commit()
    reset_counts()
    return moved
