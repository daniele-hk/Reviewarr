"""0.9.9: what a finished title changes, without a scan of the whole library. Tracearr and Tautulli say every five minutes
what was finished: that title is asked to Plex again (an episode with its season and its show), and the watched marks of who
watched it are read again from their own linked accounts. Every other title stays as it was.
A whole scan starts only for a title the library does not have yet (an episode that arrived after the last scan), once for
each of them: a title deleted since, or kept in a library Reviewarr does not read, never starts a second one.
Works in its own thread, one at a time: nobody waits for it. The ids asked come from the library, never from the play."""
import threading
import urllib.error
from contextlib import closing

from . import library, plex
from .util import lock, now

MOST = 100           # finished plays looked at in one go: more (a history read whole) is the work of a scan
_busy = threading.Lock()
_wait = []           # row ids of the plays still to look at
_missing = {}        # library keys that already had a scan of their own
_changed = {}        # user (lower case; '' = the server account) -> when their marks last changed
BACKGROUND = True    # the tests work at once


def after(ids, trigger):
    """The plays just finished (row ids of the history)."""
    with lock:
        _wait.extend(i for i in ids if i not in _wait)
    resume(trigger)


def resume(trigger):
    """Also called at every look at the history: what a running scan or a server away kept waiting."""
    if not _wait:
        return
    if BACKGROUND:
        threading.Thread(target=_work, args=(trigger,), daemon=True, name="played").start()
    else:
        _work(trigger)


def changed(who, admin):
    """When the marks this person sees changed for a title they finished: the open page is drawn again (app.js, poll)."""
    return max(_changed.get(str(who or "").lower(), ""), _changed.get("", "") if admin else "")


def _work(trigger):
    if not _busy.acquire(blocking=False):
        return
    try:
        if library.scan_state["status"] == "running":
            return   # it may have read this title before its end: looked at after the scan
        with lock:
            ids = list(_wait)
            _wait.clear()
        if not ids:
            return
        if len(ids) > MOST or _look(ids):
            _scan(trigger)
    except Exception as e:  # noqa: BLE001  the next scan reads the marks anyway
        from .scheduler import failed
        failed("a finished title", e)
    finally:
        _busy.release()


def _scan(trigger):
    from .settings import load_settings
    library.start_scan(load_settings()["schedule"]["include_episodes"], trigger)


def _look(ids):
    """Reads what these plays changed. True when one is of a title the library does not have yet."""
    from .tautulli import hdb
    with closing(hdb()) as c:
        plays = c.execute("SELECT media_type, rating_key, parent_key, grand_key, user_id, server_type, source FROM plays WHERE row_id IN (%s)"
                          % ",".join("?" * len(ids)), ids).fetchall()  # nosec B608 (only question marks)
    items, tops, new = library.lib["items"], [], False
    for kind, key, season, show, _uid, _server, _src in plays:
        known = key in items
        if not known and kind == "episode" and show in items and not any(i["level"] == "episode" for i in items.values()):
            known = True   # a library scanned without its episodes: the season and the show have the count
        if known:
            tops.append([k for k in (key, season, show) if k in items])
        elif key and key not in _missing:
            _missing[key] = True
            while len(_missing) > 5000:
                _missing.pop(next(iter(_missing)))
            new = True
    if new:
        return True   # the scan reads everything, the marks of the users too
    try:
        _ask_plex({k for t in tops for k in t})
    except Exception as e:  # noqa: BLE001  Plex away: the links are read all the same
        from .scheduler import failed
        failed("a finished title, Plex", e)
    for who, server in _readers(plays):
        from .medialinks import read
        ok, _msg = read(who, server, force=True)
        if ok:
            _changed[who.lower()] = now()
    return False


def _ask_plex(keys):
    """The marks of the server account on these titles, as the scan would read them."""
    if not keys or "plex" not in library.scan_servers() or not plex.configured():
        return   # no Plex, or left out of the scans: its titles stay as its last scan found them
    from .keys import copies
    items, found = library.lib["items"], {}
    ids = {k: copies(items[k], "px") for k in keys if items[k].get("px") and items[k]["level"] in ("movie", "show", "season", "episode")}
    if not ids:
        return
    if plex.server_info(timeout=20).get("machineIdentifier", "") != library.lib.get("machine"):
        return   # another server at the address: its ids are of other titles
    for k, mine in ids.items():
        got = []
        for px in mine:
            try:
                it = plex.item(px, timeout=20)
            except LookupError:
                continue
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
                continue   # no longer there: the next scan takes it out
            if it.get("type") == items[k]["level"]:   # not for a title turned into another kind by Fix match
                got.append(plex.record(it, items[k]["level"], ""))
        if got:
            found[k] = {"watched": any(r["watched"] for r in got), "watched_at": max(r["watched_at"] for r in got),
                        "rating": next((r["rating"] for r in got if r["rating"] is not None), None)}
            if "eps_seen" in got[0]:
                found[k]["eps_seen"] = max(r["eps_seen"] for r in got)
    _keep(found)


def _keep(found):
    with lock:
        items = library.lib["items"]
        new, stamp, any_ = dict(items), now(), False
        shows = set()
        for k, f in found.items():
            was = items.get(k)
            if not was or all(was.get(n) == v for n, v in f.items()):
                continue
            new[k], any_ = dict(was, **f), True
            shows.add(k if was["level"] == "show" else was.get("show_key") or k)
        if not any_:
            return
        family = {k: dict(i) for k, i in new.items() if i["key"] in shows or i.get("show_key") in shows}
        library.recount(family)   # the episodes decide, as after a scan
        new.update(family)
        for k in set(found) | set(family):
            if k in items and new[k].get("watched") and not items[k].get("watched"):
                new[k]["new_seen"] = stamp
        library.lib["items"] = new   # another dictionary: what was worked out from the old one is worked out again
        library.save_lib()
        _changed[""] = stamp


def _readers(plays):
    """[(user, server)]: the links to read again. Who watched, when the history knows them: all their links (a mark is
    often passed from one server to the other). Else every link to the server it was watched on."""
    from .db import db
    with db() as c:
        links = c.execute("SELECT owner, server, account_id FROM media_links").fetchall()
        people = c.execute("SELECT username, COALESCE(tautulli_user, ''), COALESCE(tracearr_user, '') FROM users").fetchall()
    out = []
    for _kind, _key, _season, _show, uid, server, source in plays:
        uid = str(uid or "")
        names = {n.lower() for n, tt, tr in people if uid and uid == (tr if source == "tracearr" else tt)}
        names |= {o.lower() for o, s, a in links if uid and source != "tracearr" and s == "plex" and str(a) == uid}   # Tautulli's people are Plex accounts
        out += [(o, s) for o, s, _a in links if (o.lower() in names if names else s == server)]
    return list(dict.fromkeys(out))
