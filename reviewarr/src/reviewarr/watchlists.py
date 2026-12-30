"""0.8.14 One watchlist button: "Add to watchlist" / "On your watchlist" on a title
page puts the title on the watchlists of the servers the user linked that have one, always with the user's own
access: Silo with their own personal key, Plex on their own plex.tv account (the key of Media hub › My lists, "Allow
on plex.tv"). Jellyfin and Emby keep no watchlist (favourites are not one). A click removes the
title only from the lists it is on. Every request goes through the servers' clients (netguard)."""
import threading
import time

from .logs import log
from .util import safe_error

NAMES = {"silo": "Silo", "plex": "Plex"}
PLEX_ALLOW = "allow the watchlist on plex.tv first (Settings › My servers, under Plex)"
_lock = threading.Lock()
_plex = {}   # owner (lower) -> (at, complete, {plex.tv id}, {(kind, tmdb)})
KEEP = 600   # 0.8.15: 10 minutes (each read of plex.tv takes about 0.7 s); a change made here forgets it at once


def _kind(item):
    return item.get("level") if item.get("level") in ("movie", "show") else ""


def _tmdb(item):
    t = str(item.get("tmdb") or "")
    return int(t) if t.isdigit() and 0 < int(t) < 10 ** 9 else 0


def targets(owner, item):
    """[{server, name, ok, why}] of the user's linked servers that keep a watchlist and can name this title. No
    request leaves Reviewarr. [] when none (the button is not shown)."""
    from . import medialinks, plexwl, silo
    if not item or not _kind(item) or item.get("manual"):
        return []
    linked = {lk["server"] for lk in medialinks.links_of(owner)}
    out = []
    if "silo" in linked and silo.SERVER.configured() and (item.get("si") or (item.get("external") and _tmdb(item))):
        rater = medialinks.silo_rater(owner)
        out.append({"server": "silo", "name": "Silo", "ok": bool(rater),
                    "why": "" if rater else "your Silo link has no key of its own (link Silo again in Settings › My servers)"})
    if "plex" in linked and (item.get("pg") or _tmdb(item)):
        key = plexwl.key_of(owner)
        out.append({"server": "plex", "name": "Plex", "ok": bool(key), "why": "" if key else PLEX_ALLOW})
    return out


def _plex_list(owner, token, fresh=False):
    from . import plex
    k = owner.lower()
    with _lock:
        hit = _plex.get(k)
    if hit and not fresh and time.time() - hit[0] < KEEP:
        return hit
    complete, rows = plex.watchlist(token)
    v = (time.time(), complete, {rk for rk, _kind, _t in rows}, {(kd, t) for _rk, kd, t in rows if t})
    with _lock:
        if len(_plex) > 200:
            _plex.clear()
        _plex[k] = v
    return v


def _plex_on(owner, token, item):
    _at, _complete, keys, ids = _plex_list(owner, token)
    return bool((item.get("pg") and item["pg"] in keys) or (_tmdb(item) and (_kind(item), _tmdb(item)) in ids))


def state(owner, item):
    """{on, where: [server names it is on], targets}. A server that cannot be read counts as not known."""
    from . import plexwl, silowl
    tg = targets(owner, item)
    where = []
    for t in tg:
        if not t["ok"]:
            continue
        try:
            on = silowl.member(owner, item) if t["server"] == "silo" else _plex_on(owner, plexwl.key_of(owner), item)
        except Exception as e:  # noqa: BLE001  the page still shows the button
            log("app", "Reading the %s watchlist of %s: %s" % (t["name"], owner, safe_error(e)), "warn")
            on = None
        t["on"] = on
        if on:
            where.append(t["name"])
    return {"on": bool(where), "where": where, "targets": tg}


def _plex_key_of(owner, token, item):
    from . import plex
    if item.get("pg"):
        return item["pg"]
    return plex.plextv_key(token, _kind(item), _tmdb(item), item.get("title") or "", item.get("year"))


def _why(server, e, owner="", item=None):
    code = getattr(e, "code", None)
    if server == "silo" and code == 403 and (item or {}).get("external"):   # not in the library: a permission of its own
        from .medialinks import silo_can_wish
        return ("Silo does not let your profile ask for titles outside the library" if silo_can_wish(owner) else
                "for titles outside the library your Silo link needs one more permission (link Silo again in Settings › My servers)")
    if code in (401, 403):
        return ("your Silo link may not change the watchlist (link Silo again)" if server == "silo"
                else "plex.tv refused the key: " + PLEX_ALLOW)
    if server == "silo" and code == 409:
        from .silo import REQUESTS_OFF
        return REQUESTS_OFF
    return safe_error(e, NAMES[server] + ": ")


def set_on(owner, item, on):
    """Adds the title to every watchlist the user can write (on), or removes it from the ones it is on (off).
    [{server, name, ok, msg}]."""
    from . import plexwl, silowl
    st = state(owner, item)
    out = []
    for t in st["targets"]:
        s = t["server"]
        if not t["ok"]:
            out.append({"server": s, "name": t["name"], "ok": False, "msg": t["why"]})
            continue
        if not on and t.get("on") is False:
            continue   # not on this list: nothing to remove there
        try:
            if s == "silo":
                silowl.set_member(owner, item, on)
            else:
                token = plexwl.key_of(owner)
                rk = _plex_key_of(owner, token, item)
                if not rk:
                    out.append({"server": s, "name": "Plex", "ok": False, "msg": "plex.tv does not know this title"})
                    continue
                from . import plex
                plex.set_watchlist(token, rk, on)
                with _lock:
                    _plex.pop(owner.lower(), None)
        except Exception as e:  # noqa: BLE001
            msg = _why(s, e, owner, item)
            log("app", "%s watchlist of %s (%s): %s" % (NAMES[s], owner, "add" if on else "remove", msg), "warn")
            out.append({"server": s, "name": NAMES[s], "ok": False, "msg": msg})
            continue
        out.append({"server": s, "name": NAMES[s], "ok": True, "msg": ""})
    return out


def forget(owner):
    with _lock:
        _plex.pop(owner.lower(), None)
