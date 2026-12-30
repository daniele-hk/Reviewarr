"""0.9.9 Is it really over? The one question behind every "time to review" reminder: a show or an anime watched while it
is on air is up to date, not finished, so nobody is asked to review it before the last episode of the season.
Whoever knows of an episode to come wins: TMDB (next episode, episodes of the season), Sonarr, MyAnimeList. When nobody
knows anything, the season has to stay without new episodes for a while first."""
from datetime import date, timedelta

QUIET_DAYS = 14    # nobody knows the season: days without a new episode before it counts as over
FINALE_DAYS = 10   # TMDB lists nothing after the last episode, but does not call it the finale: a week more to be sure


def _day(v):
    try:
        return date.fromisoformat(str(v or "")[:10])
    except ValueError:
        return None


def _tmdb(show):
    """What TMDB says of a show: the background copy, else the facts of its page; None when it says nothing."""
    from . import tmdb
    e = tmdb.tmdb_cache["shows"].get(show.get("imdb") or "")
    if e and e.get("status"):
        return e
    tid = str(show.get("tmdb") or "")
    i = tmdb.tv_info(tid) if tid.isdigit() else {}
    if not i.get("status"):
        return None
    nxt = i.get("next") or {}
    return {"status": i["status"], "next_ep": {"season": nxt.get("s"), "episode": nxt.get("e")}, "last_air": i.get("last") or "",
            "seasons": {str(s["n"]): s["episodes"] for s in i.get("seasons_list") or []}, "ends": {}}


def _tmdb_to_come(e, n, have, today):
    from .tmdb import ONGOING
    nxt = e.get("next_ep") or {}
    ns, ne = nxt.get("season"), nxt.get("episode")
    total = (e.get("seasons") or {}).get(str(n))
    if isinstance(ns, int):
        if ns == n:
            return True
        # the server numbers the seasons in another way (usual with anime): an episode in the middle of a season is
        # still the one being watched
        return bool(isinstance(ne, int) and ne > 1 and ((total is None) or (ns > n and have > total)))
    if e.get("status") not in ONGOING:
        return False
    if isinstance(total, int) and total > have:
        return True
    if any(k.isdigit() and int(k) > n and c for k, c in (e.get("seasons") or {}).items()):
        return False   # a later season is out already
    end = (e.get("ends") or {}).get(str(n)) or {}
    last = _day(end.get("date") or e.get("last_air"))
    return bool(not end.get("finale") and last and today - last < timedelta(days=FINALE_DAYS))


def _newest(show, n):
    """The day of the newest episode the library has of a season."""
    from .library import lib
    days = [_day(i.get("released")) or _day(i.get("added")) for i in list(lib["items"].values())
            if i.get("show_key") == show["key"] and i.get("season") == n and i["level"] in ("season", "episode")]
    return max((d for d in days if d), default=None)


def season_to_come(show, season, today):
    """True when a season (an item of the library, or of a show added by hand) still has episodes to come."""
    from . import arr, mal
    n, have = season.get("season"), season.get("eps_total") or 0
    if not isinstance(n, int):
        return False
    s = arr.series_facts(show)
    mine = s["seasons"].get(n) if s else None
    if mine and (mine["next"] or (not s["ended"] and mine["total"] > have)):
        return True
    e = _tmdb(show)
    if e:
        return _tmdb_to_come(e, n, have, today)
    if s and s["ended"]:
        return False
    m = mal.matches().get(season.get("key")) or (mal.matches().get(show.get("key")) if show.get("anime") else None)
    status = ((mal.cached(m["mal"]) if m and m.get("mal") else None) or {}).get("status")
    if status in ("currently_airing", "finished_airing"):
        return status == "currently_airing"
    if show.get("manual"):   # marked by hand, and nobody knows more: the user's word
        return False
    new = _newest(show, n)
    return bool(new and today - new < timedelta(days=QUIET_DAYS))


def to_come(item, today, items=None):
    """True when a show (its latest season) or a season still has episodes to come. items: where its seasons are, the
    library when not given."""
    from .library import lib
    items = lib["items"] if items is None else items
    if item["level"] == "season":
        return season_to_come(items.get(item.get("show_key") or "") or {"key": item.get("show_key") or ""}, item, today)
    if item["level"] != "show":
        return False
    seasons = [i for i in list(items.values()) if i["level"] == "season" and i.get("show_key") == item["key"]
               and isinstance(i.get("season"), int) and i["season"] > 0]
    return bool(seasons) and season_to_come(item, max(seasons, key=lambda i: i["season"]), today)


def drop_early(who, today):
    """Takes back the reminders of shows that are not over, so that the right one can come after the last episode."""
    from .db import db
    from .library import lib
    with db() as c:
        refs = {r[0][4:] for r in c.execute("SELECT dkey FROM notices WHERE owner = ? AND kind = 'review' AND dkey LIKE 'rev:%'", (who,))}
    early = [i["ref"] for i in list(lib["items"].values()) if refs and i["level"] == "show" and i["ref"] in refs and to_come(i, today)]
    if early:
        with db() as c:
            c.executemany("DELETE FROM notices WHERE owner = ? AND kind = 'review' AND dkey = ?", [(who, "rev:" + r) for r in early])
            c.commit()
