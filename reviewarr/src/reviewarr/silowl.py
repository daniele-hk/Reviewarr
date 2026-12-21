"""0.8.13 Silo watchlist badge: "★ On your Silo watchlist" next to a title's status, read with the
personal key of the user's own Silo link: a library title by its Silo id (/watchlist/{id}/membership), a title from
Discover by its TMDB id among the watchlist titles the library does not have (/watchlist/titles). Answers are kept
two minutes per user, so opening pages does not ask Silo every time."""
import threading
import time

TTL = 120
_cache = {}    # (owner, what) -> (at, value)
_lock = threading.Lock()


def _get(k):
    with _lock:
        hit = _cache.get(k)
    return hit[1] if hit and time.time() - hit[0] < TTL else None


def _put(k, v):
    with _lock:
        if len(_cache) > 2000:
            _cache.clear()
        _cache[k] = (time.time(), v)


def forget(owner):
    with _lock:
        for k in [k for k in _cache if k[0] == owner.lower()]:
            _cache.pop(k, None)


def can_check(owner, item):
    """Whether the page may ask (no request leaves Reviewarr here)."""
    from . import medialinks, silo
    if not item or item.get("level") not in ("movie", "show") or not silo.SERVER.configured():
        return False
    if not (item.get("si") or (item.get("external") and str(item.get("tmdb") or "").isdigit())):
        return False
    return medialinks.silo_rater(owner) is not None


def member(owner, item):
    """True / False, or None when it cannot be known (no link, Silo refused or did not answer)."""
    from . import medialinks, silo
    if not can_check(owner, item):
        return None
    key, profile = medialinks.silo_rater(owner)
    who = owner.lower()
    if item.get("si"):
        k = (who, "si:" + str(item["si"]))
        v = _get(k)
        if v is None:
            try:
                v = silo.SERVER.on_watchlist(key, profile, str(item["si"]))
            except Exception:  # noqa: BLE001  a key that may not read it, or Silo away: no badge
                return None
            _put(k, v)
        return v
    k = (who, "titles")
    titles = _get(k)
    if titles is None:
        try:
            titles = set(silo.SERVER.watchlist_titles(key, profile, limit=1000)[1])
        except Exception:  # noqa: BLE001
            return None
        _put(k, titles)
    return (item["level"], int(item["tmdb"])) in titles


def set_member(owner, item, on):
    """0.8.14: add or remove a title on the user's own Silo watchlist. Raises when Silo refuses."""
    from . import medialinks, silo
    key, profile = medialinks.silo_rater(owner)
    if item.get("si") and not item.get("external"):
        silo.SERVER.set_watchlist(key, profile, on, cid=str(item["si"]))
    else:
        silo.SERVER.set_watchlist(key, profile, on, kind=item["level"], tmdb_id=int(item["tmdb"]))
    forget(owner)


# ---------------------------------------------------------------- 0.8.13: your Silo ratings in Reviewarr
def ratings(owner, fresh=False):
    """{Silo id: (rating 1-10, rated ISO)} of the user's own Silo profile (its personal key), kept two minutes;
    None without a Silo link with a key of its own. Raises when Silo refuses or does not answer."""
    from . import medialinks, silo
    link = medialinks.silo_rater(owner) if silo.SERVER.configured() else None
    if not link:
        return None
    k = (owner.lower(), "ratings")
    v = None if fresh else _get(k)
    if v is None:
        v = {cid: (r, at) for cid, r, at in silo.SERVER.ratings(*link)}
        _put(k, v)
    return v


def rating_of(owner, item):
    """The user's Silo rating of a library title, or None (no link, not rated, or Silo away)."""
    if not item or not item.get("si"):
        return None
    try:
        got = ratings(owner) or {}
    except Exception:  # noqa: BLE001
        return None
    hit = got.get(str(item["si"]))
    return hit[0] if hit else None
