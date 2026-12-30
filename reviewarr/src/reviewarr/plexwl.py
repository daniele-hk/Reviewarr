"""0.8.8 Plex watchlist: each user links THEIR OWN Plex watchlist as a list in Discover › Requests ›
My lists. What they add to it in any Plex app becomes their request (an admin's: straight to Radarr / Sonarr).

Reading a watchlist needs the key of the plex.tv ACCOUNT, which Link Plex never keeps (only the key of the admin's
server, audit 0.7.0). So it is asked separately, with the same plex.tv sign-in (PIN), only by who links a watchlist,
and only for the plex.tv account already linked in Settings › My servers. Until the list is linked the key stays in
memory (a few minutes); then it is kept encrypted (secretbox, "plexwl:<user>"), used only for Plex's metadata
service (the watchlist), and deleted with the list, with the Plex link or with the user. Nobody ever sees it.
0.8.13 (hardening): the sign-in and the key allowed with it belong to the sign-in session that started it
(medialinks.same_session): another session of the same user neither sees it waiting nor finishes it.
"""
import threading
import time

from . import plex
from .logs import log
from .secretbox import get_secret, set_secret
from .util import describe, safe_error

PIN_LIFE = 15 * 60
HOLD = 10 * 60          # an allowed key waits this long for Link (or Allow again)
_lock = threading.Lock()
_pins, _held = {}, {}   # owner -> {id, code, until} / {token, account_id, account, count, until}


class WatchlistError(Exception):
    pass


def _secret(owner):
    return "plexwl:%s" % owner.lower()


def key_of(owner):
    return get_secret(_secret(owner))


KEEP = "plexwl_keep"   # 0.8.15: the permission was given in Settings › My servers, for itself


def kept(owner):
    """True when the user allowed the watchlist in Settings › My servers: the key outlives the list of My lists."""
    from .db import get_prefs
    return bool(get_prefs(owner).get(KEEP)) and bool(key_of(owner))


def _set_kept(owner, on):
    from .db import change_prefs

    def change(p):
        if bool(p.get(KEEP)) == bool(on):
            return False   # nothing to change (a deleted user's prefs are never written again)
        if on:
            p[KEEP] = True
        else:
            p.pop(KEEP, None)
        return True
    change_prefs(owner, change)


def has_watchlist(owner):
    from . import reqlists
    return any(r["provider"] == "plex" for r in reqlists.lists_of(owner))


def plex_link(owner):
    from .medialinks import links_of
    return next((lk for lk in links_of(owner) if lk["server"] == "plex"), None)


def start(owner, intent=None):
    """A plex.tv PIN for the watchlist: the page of app.plex.tv to open. intent: what to do once allowed
    ({"opts", "name"} to link a new watchlist, or {"reauth": list id}); the server does it itself, so the list is
    ready even if the page was closed or reloaded meanwhile."""
    from .medialinks import LinkError, new_pin, session_tag
    lk = plex_link(owner)
    if not lk:
        raise WatchlistError("Link Plex first in Settings › My servers.")
    try:
        pin = new_pin(owner)
    except LinkError as e:
        raise WatchlistError(str(e)) from None
    with _lock:
        _pins[owner.lower()] = dict(pin, until=time.time() + PIN_LIFE, intent=intent if isinstance(intent, dict) else {},
                                    sid=session_tag())
        _held.pop(owner.lower(), None)
    return {"url": plex.auth_url(pin["code"]), "account": lk["account"]}


def waiting(owner):
    """Seconds left of a plex.tv sign-in still waiting for this user, else 0 (the page asks again after a reload)."""
    from .medialinks import same_session
    with _lock:
        pin = _pins.get(owner.lower())
    return max(0, int(pin["until"] - time.time())) if pin and same_session(pin) else 0


def check(owner):
    """('waiting', seconds left) or ('allowed', {account, count, list}); raises WatchlistError. Once allowed, the
    watchlist is linked (or allowed again) here at once."""
    from .medialinks import same_session, session_tag
    k = owner.lower()
    with _lock:
        pin = _pins.get(k)
    if not pin:
        raise WatchlistError("Start again with Allow on plex.tv.")
    if not same_session(pin):
        raise WatchlistError("This plex.tv sign-in was started in another session: start again here.")
    left = int(pin["until"] - time.time())
    if left <= 0:
        with _lock:
            _pins.pop(k, None)
        raise WatchlistError("The plex.tv sign-in expired: start again.")
    try:
        token = plex.pin_token(pin["id"], pin["code"])
    except Exception as e:  # noqa: BLE001
        log("app", "plex.tv PIN check (watchlist) for %s: %s" % (owner, describe(e)), "warn")
        raise WatchlistError("plex.tv: " + safe_error(e)) from None
    if not token:
        return "waiting", left
    with _lock:
        _pins.pop(k, None)   # one PIN, one key
    lk = plex_link(owner)
    try:
        acc = plex.tv_account(token)
        if not lk or str(acc["id"]) != str(lk.get("account_id") or ""):
            raise WatchlistError("This is another Plex account (%s): allow with %s." % (acc["name"] or "?", (lk or {}).get("account") or "the one you linked"))
    except WatchlistError:
        raise
    except Exception as e:  # noqa: BLE001
        log("app", "plex.tv account (watchlist) of %s: %s" % (owner, describe(e)), "warn")
        raise WatchlistError("plex.tv: " + safe_error(e)) from None
    try:
        count = plex.watchlist_size(token)
    except Exception as e:  # noqa: BLE001  only a number for the page: the list is linked anyway
        log("app", "Plex watchlist size of %s: %s" % (owner, describe(e)), "warn")
        count = None
    with _lock:
        _held[k] = {"token": token, "account_id": str(acc["id"]), "account": acc["name"], "count": count, "until": time.time() + HOLD,
                    "sid": session_tag()}
    from . import reqlists
    intent = pin.get("intent") or {}
    if intent.get("key_only"):   # 0.8.15: Settings › My servers, the permission alone, no list
        take(owner)
        _set_kept(owner, True)
        return "allowed", {"account": acc["name"], "count": count, "list": None}
    try:
        if isinstance(intent.get("reauth"), int):
            rid = reqlists.reauth(owner, intent["reauth"])["id"]
        else:
            rid = reqlists.add(owner, "plex", "", intent.get("opts"), intent.get("name") or "")
    except (LookupError, ValueError) as e:
        cancel(owner)
        raise WatchlistError(str(e)) from None
    return "allowed", {"account": acc["name"], "count": count, "list": rid}


def cancel(owner):
    with _lock:
        _pins.pop(owner.lower(), None)
        _held.pop(owner.lower(), None)


def take(owner):
    """The key allowed a moment ago, kept for good now: (account_id, account) or raises WatchlistError."""
    from .medialinks import same_session
    k = owner.lower()
    with _lock:
        h = _held.get(k)
        if h and not same_session(h):
            h = None   # allowed in another session: left to it
        else:
            _held.pop(k, None)
    if not h or h["until"] < time.time():
        raise WatchlistError("Allow on plex.tv first.")
    lk = plex_link(owner)
    if not lk or str(lk.get("account_id") or "") != h["account_id"]:
        raise WatchlistError("Link Plex first in Settings › My servers.")
    set_secret(_secret(owner), h["token"])
    log("security", "plex.tv key for the Plex watchlist of %s kept (account %s)" % (owner, h["account"]))
    return h["account_id"], h["account"]


def drop_key(owner):
    had = key_of(owner)
    set_secret(_secret(owner), "")   # also one that cannot be read any more
    if had:
        log("security", "plex.tv key for the Plex watchlist of %s deleted" % owner)
    try:
        _set_kept(owner, False)
    except Exception:  # noqa: BLE001
        pass


def list_removed(owner):
    """The Plex watchlist left My lists: its key goes too, unless the user allowed it in My servers for itself."""
    if not kept(owner):
        drop_key(owner)


def drop(owner):
    """Plex unlinked: the watchlist list goes (a suspended one stays hidden, as every list) and its key."""
    from . import reqlists
    for row in reqlists.lists_of(owner):
        if row["provider"] == "plex":
            reqlists.remove(owner, row["id"])
    forget(owner)


def forget(owner):
    cancel(owner)
    drop_key(owner)
