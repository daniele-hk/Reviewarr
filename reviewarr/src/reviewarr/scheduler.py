"""Background loop (every 20 s): automatic scans, daily backup, TMDB, Tautulli, cleanup."""
import threading
import time
from datetime import datetime, timedelta

from . import backups, images
from .db import db
from .library import lib, media_configured, stale, start_scan
from .routes_admin import compute_next
from .settings import load_settings, save_settings
from .tautulli import tautulli_tick
from .tracearr import tick as tracearr_tick
from .tmdb import tmdb_refresh
from .util import give_back, local_now, lock

_daily = {"at": 0.0}
_told = {}   # (job, kind of error) -> when it was last written


def failed(name, e):
    """0.9.8: a job of the background that breaks leaves a line in the event log, once every six hours for the same error."""
    try:
        t, key = time.time(), (str(name)[:60], type(e).__name__)
        if t - _told.get(key, -1e9) < 6 * 3600:
            return
        if len(_told) > 200:
            _told.clear()
        _told[key] = t
        from .logs import log
        from .util import describe
        log("app", "Background job not finished (%s): %s" % (key[0], describe(e)), "error", user="", ip="")
    except Exception:  # noqa: BLE001  nosec B110  (telling it never stops the loop)
        pass


def _name(job):
    """Which job it is: the lambda below that only looks at a pause is named by hand."""
    return getattr(job, "told", "") or "%s.%s" % (str(getattr(job, "__module__", "")).rsplit(".", 1)[-1], getattr(job, "__name__", "job"))


def _unless(what, job, *args):
    """The job, unless an admin paused that work."""
    from .activity import paused

    def run():
        return paused(what) or job(*args)
    run.told = _name(job)
    return run


def scheduler_tick(at=None):
    at = at or local_now()
    with lock:
        s = load_settings()
        sch = s["schedule"]
        if not sch["enabled"] or not sch.get("next_run"):
            return False
        try:
            due = datetime.fromisoformat(sch["next_run"])
        except ValueError:
            due = at
        if at < due:
            return False
        if not start_scan(bool(sch["include_episodes"]), "auto"):
            sch["next_run"] = (at + timedelta(minutes=5)).isoformat(timespec="seconds")
            save_settings(s)
            return False
        sch["last_run"] = at.isoformat(timespec="seconds")
        try:
            sch["next_run"] = compute_next(sch, at).isoformat(timespec="seconds")
        except Exception:  # noqa: BLE001
            sch["enabled"], sch["next_run"] = False, None
        save_settings(s)
    return True


def daily_cleanup():
    if time.time() - _daily["at"] < 86400:
        return
    _daily["at"] = time.time()
    limit = (datetime.utcnow() - timedelta(days=90)).isoformat(timespec="seconds")
    with db() as c:
        c.execute("DELETE FROM drafts WHERE updated < ?", (limit,))
        c.execute("DELETE FROM draft_more WHERE updated < ?", (limit,))
        c.commit()
    images.clean_cache(load_settings()["images"]["keep_days"])
    from . import leavers, notify
    notify.cleanup()
    leavers.tick()
    try:
        from .care import tell_links
        tell_links()
    except Exception as e:  # noqa: BLE001  the cleanup goes on
        failed("the check of the links", e)


def _ratings():
    from .activity import paused
    from . import mdblist
    if not paused("mdblist"):
        mdblist.refresh()
    if not paused("omdb"):
        from . import omdb
        omdb.tick()


_tidied = {"at": time.time()}


def tidy_memory():
    """0.9.6: every five minutes the memory pages and pictures needed for a moment goes back to the system (util.give_back)."""
    if time.time() - _tidied["at"] < 300:
        return
    _tidied["at"] = time.time()
    from . import importer
    importer.sweep()
    give_back()


def _loop():
    # a library written by an older version lacks artwork and new fields: refresh it once at startup
    if media_configured() and (stale() or not lib["items"]):
        start_scan(load_settings()["schedule"]["include_episodes"], "upgrade")
    else:
        try:   # finish what an interrupted artwork refresh left behind
            from . import images, tmdb
            if images.sources()[0] == "tmdb" and tmdb.key():
                images.start_refresh()
        except Exception as e:  # noqa: BLE001
            failed("artwork", e)
    while True:
        from .tmdb import flush_meta
        from .notify import tick as notify_tick
        from .colls import tick as collections_tick
        from .likeness import tick as keywords_tick   # 0.8.5: TMDB keywords for More like this
        from .news import tick as news_tick
        from .trailers import warm_tick
        from .reqs import tick as requests_tick   # 0.8.7: approved requests followed in Radarr / Sonarr
        from .reqlists import tick as lists_tick   # 0.8.7: requests from lists, once a day each
        from .care import tick as care_tick   # 0.8.9: Library care, once a day at the admin's hour
        from .medialinks import expire_silo
        for job in (scheduler_tick, backups.backup_tick, _unless("tmdb", tmdb_refresh, 25), _ratings, tautulli_tick, tracearr_tick, daily_cleanup,
                    flush_meta, _unless("notify", notify_tick),
                    collections_tick, _unless("tmdb", keywords_tick), news_tick, warm_tick, requests_tick, lists_tick, care_tick, expire_silo, tidy_memory):
            try:
                job()
            except Exception as e:  # noqa: BLE001
                failed(_name(job), e)
        time.sleep(20)


def _mal_loop():
    """MyAnimeList work in its own thread: Jikan is slow and must not hold back scans and backups."""
    from . import mal
    time.sleep(30)
    while True:
        busy = False
        try:
            from .activity import paused
            if paused("mal"):   # 0.6.9: paused by an admin, until resumed (also after restarts)
                time.sleep(60)
                continue
            busy = mal.enabled() and mal.pending()
            # while there is work it goes on almost without pauses (the progress bar keeps moving); otherwise once a minute
            mal.tick(force=busy)
            if mal.state["error"] and "connect" in mal.state["error"].lower():
                busy = False   # MAL unreachable: wait before trying again
        except Exception as e:  # noqa: BLE001
            failed("MyAnimeList", e)
        time.sleep(5 if busy else 60)


def _feeds_loop():
    """RSS / Atom headlines every 30 minutes, in their own thread (slow sites must not hold back the rest)."""
    from . import feeds
    time.sleep(45)
    while True:
        try:
            feeds.tick()
        except Exception as e:  # noqa: BLE001
            failed("news feeds", e)
        try:   # once a day: old cached pictures go (Settings › System)
            from . import system
            system.tick()
        except Exception as e:  # noqa: BLE001
            failed("old pictures", e)
        try:   # 0.9.0: once a day, whether a newer version is out
            from . import updates
            updates.tick()
        except Exception as e:  # noqa: BLE001
            failed("updates", e)
        time.sleep(60)


def _plays_loop():
    """0.8.13: the viewing history Reviewarr records itself (playlog.py), in its own thread: a slow media server never
    holds back scans and backups, and the look at what is playing keeps its pace (about every 45 s)."""
    from . import playlog
    time.sleep(3)
    try:   # 0.9.9: here, and no longer inside the first page opened after a start
        playlog.dups_once()
    except Exception as e:  # noqa: BLE001
        failed("the copies in the viewing history", e)
    time.sleep(12)
    while True:
        started = time.time()
        try:
            playlog.tick()
            playlog.state["loop_error"] = ""
        except Exception as e:  # noqa: BLE001  said once in the log: the recording may have stopped
            from .util import safe_error
            said = safe_error(e)
            if playlog.state.get("loop_error") != said:
                playlog.state["loop_error"] = said
                from .logs import log
                log("app", "The viewing history was not recorded: %s" % said, "error", user="", ip="")
        time.sleep(max(5.0, playlog.POLL - (time.time() - started)))


def _warm_loop():
    """0.8.19: what Home, Calendar, Discover and Following ask other sites for, read ahead (warmup.py), in its own thread."""
    from . import warmup
    time.sleep(2)   # 0.9.9: soon after the start: the first page opened after an update finds it done, or nearly
    while True:
        try:
            warmup.run()
        except Exception as e:  # noqa: BLE001
            failed("reading ahead", e)
        time.sleep(3 * 3600 + 60)   # a minute after Discover's rows are due


def start():
    threading.Thread(target=_warm_loop, daemon=True).start()
    threading.Thread(target=_loop, daemon=True).start()
    threading.Thread(target=_plays_loop, daemon=True).start()
    threading.Thread(target=_mal_loop, daemon=True).start()
    threading.Thread(target=_feeds_loop, daemon=True).start()
