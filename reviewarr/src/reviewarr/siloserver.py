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


def _used():
    from .tautulli import hdb
    with db() as c:
        if c.execute("SELECT 1 FROM media_links WHERE server = 'silo'").fetchone():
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
    """A full backup brought its own Silo address: the plays recorded here are not of its accounts."""
    new = str(origin(integ("silo_url")) or "")
    update_section("siloserver", at=new or before)
    if before and new and new != before:
        _plays_aside()


def after_restore():
    """A database of before the change of server: its links are of the old one."""
    since = load_settings()["siloserver"]["since"]
    if since:
        _drop_links(since)


def set_aside():
    links = _drop_links()
    update_section("siloserver", since=now())
    log("security", "Another Silo server: %d links removed, %d plays set aside" % (links, _plays_aside()), "warn")


def _drop_links(before=""):
    """The Silo links (made before that moment), and the accounts given by hand. Returns how many links."""
    from .history import ACC_DDL
    from .medialinks import _clean, links_of
    with db() as c:
        owners = [r[0] for r in c.execute("SELECT owner FROM media_links WHERE server = 'silo' AND (? = '' OR linked < ?)", (before, before))]
        c.execute(ACC_DDL)
        c.execute("DELETE FROM history_accounts WHERE account LIKE 'silo:%'")
        c.commit()
    for who in owners:   # the keys stay on the old server: they must not be sent to the new one, not even to close them
        for lk in links_of(who):
            if lk["server"] == "silo":
                _clean(who, lk)
    return len(owners)


def _plays_aside():
    from .playlog import _lock, mark_dups, row_id
    from .tautulli import hdb, reset_counts
    tag = "before-%s" % datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    with _lock, closing(hdb()) as c:
        rows = c.execute("SELECT row_id, user_id FROM plays WHERE user_id LIKE 'silo:%' AND user_id NOT LIKE ?", (OLD + "%",)).fetchall()
        c.executemany("UPDATE plays SET row_id = ?, user_id = ? WHERE row_id = ?",   # its own number too: the new server counts from 1 again
                      [(row_id("silo", "%s:%s" % (tag, rid)), "silo:%s.%s" % (tag, uid[5:]), rid) for rid, uid in rows])
        c.execute("DELETE FROM live_plays WHERE k LIKE 'silo|%'")
        mark_dups(c)
        c.commit()
    reset_counts()
    return len(rows)
