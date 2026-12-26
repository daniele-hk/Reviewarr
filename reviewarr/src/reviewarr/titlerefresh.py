"""0.9.7 ⋯ › Refresh ratings and info on the page of a title: the services that rate it and TMDB are asked now, for this
title only, instead of at its next turn (every 6 hours for a new one, then less often: mdblist.interval). Every user can, so each title waits
ten minutes between two refreshes, whoever asks, and the daily limits of the services hold as always. What the media
servers know (posters, plots, their own ratings) comes from the library scan, not from here."""
import threading
import time

WAIT = 600
_last = {}   # title key -> when it was last refreshed
_lock = threading.Lock()


def _reserve(key):
    """0 = go on; else the minutes left before this title can be asked again."""
    t = time.time()
    with _lock:
        for k in [k for k, at in _last.items() if t - at >= WAIT]:
            _last.pop(k, None)
        if key in _last:
            return max(1, round((WAIT - (t - _last[key])) / 60))
        _last[key] = t
    return 0


def _release(key):
    with _lock:
        _last.pop(key, None)


def run(item):
    """{"ok", "msg"} of refreshing this title (for a season or an episode: its show too)."""
    from . import mal, mdblist, omdb, tmdb
    from .library import parent_of
    show = parent_of(item) if item["level"] in ("season", "episode") else None
    top = show or item
    wait = _reserve(top["key"] if item["level"] == "episode" else item["key"])
    if wait:
        return {"ok": True, "fresh": True, "msg": "Refreshed a moment ago: you can ask again in %d minute%s" % (wait, "" if wait == 1 else "s")}
    done, failed = [], []
    for name, ask in (("MDBList", lambda: mdblist.renew(item, show)), ("OMDb", lambda: omdb.renew(top)),
                      ("MyAnimeList", lambda: mal.renew(item)), ("TMDB", lambda: tmdb.renew(top, item.get("season")))):
        got = ask()   # True read, False did not answer, None nothing to ask
        if got is not None:
            (done if got else failed).append(name)
    if not done:
        _release(top["key"] if item["level"] == "episode" else item["key"])
        return {"ok": False, "msg": "No answer from %s right now (its daily limit may be reached): try again later" % " and ".join(failed) if failed
                else "Nothing to ask for this title: its ratings come from MDBList, OMDb or TMDB, which an admin sets up in Settings › Integrations"}
    return {"ok": True, "msg": "Read again from " + ", ".join(done) + (". No answer from " + ", ".join(failed) if failed else "")}
