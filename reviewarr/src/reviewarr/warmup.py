"""0.8.19 The pages that wait for other sites, read ahead: a little after the start and then every three hours, so that the
first visit after a restart does not pay for it (Home 4 s, Calendar 6 s, Discover 6 s, Following 5 s in the report).
Nothing new is asked: the same answers the pages would ask for, kept in the same caches."""
from datetime import date, timedelta

from .util import safe_error


def _users():
    from .db import db
    with db() as c:
        return [r[0] for r in c.execute("SELECT username FROM users").fetchall()]


def run():
    """One round for every user's countries. Returns the steps done (the others are left to the pages)."""
    from . import arr, discover, notify, tmdb
    from .activity import paused
    from .logs import log
    from .routes import user_regions
    from .routes_notify import follows_ahead
    users = _users()
    regions = {who: user_regions(who) for who in users}
    today = date.today()
    jobs = [("calendar", lambda r=r: arr.events(today, today + timedelta(days=13), r, True))
            for r in {tuple(sorted(x.items())): x for x in regions.values()}.values()]
    if not paused("tmdb"):
        if tmdb.key():
            jobs += [("discover", lambda c=c: discover.page("all", c)) for c in {x.get("cinema", "") for x in regions.values()}]
        jobs += [("following", lambda w=w: follows_ahead(notify.follows(w))) for w in users]
    done = []
    for name, job in jobs:
        try:
            job()
            done.append(name)
        except Exception as e:  # noqa: BLE001  the page will ask by itself
            log("app", "Reading ahead (%s): %s" % (name, safe_error(e)), "warn", user="", ip="")
    return done
