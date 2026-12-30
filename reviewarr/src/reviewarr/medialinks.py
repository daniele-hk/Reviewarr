"""0.7.3: each user's own account on the media servers of this Reviewarr (Plex, Jellyfin and, 0.8.11, Emby).

A link is a row of media_links (who, which server, the account's name and id, when it was last read) and a key in
secrets ("link:<server>:<user>", encrypted by secretbox like every other key; the password typed to link Jellyfin is
sent to Jellyfin / Emby only and never kept). Reading a link asks the server, with that user's own key, what that account
watched; the answer is kept in media_watched (server ids, mapped to library titles when a page asks) and replaces,
for that user only, the watched marks of the library (which belong to the server account the admin set up).

Rules: a user reads, links and unlinks only their own account (owner()); an admin may unlink anyone's (Settings ›
Users, password asked again); one server account belongs to one Reviewarr user at a time.

0.8.13 (hardening): a plex.tv sign-in (PIN) is finished only by the sign-in session that started it, and dies with
it; the Plex account that owns the server is linked only to an admin of Reviewarr (plex.tv does not say who allowed a
PIN: a sign-in page passed on to the server owner would give its key to whoever started it)."""
import hmac
import threading
import time

from . import emby, jellyfin, plex, silo, siloserver
from .netguard import origin
from .settings import integ, load_settings
from .db import db
from .logs import log
from .secretbox import get_secret, set_secret
from .util import describe, now, safe_error

SERVERS = ("plex", "jellyfin", "emby", "silo")
PIN_LIFE = 15 * 60               # a plex.tv sign-in waits this long at most
PIN_STARTS = (5, 600)            # at most 5 sign-ins started per user in 10 minutes
_pins, _starts = {}, {}
NAMES = {"plex": "Plex", "jellyfin": "Jellyfin", "emby": "Emby", "silo": "Silo"}
MB = {"jellyfin": jellyfin.SERVER, "emby": emby.SERVER, "silo": silo.SERVER}   # the servers linked with a name and password
NO_KEY = "silo"   # 0.8.13: a Silo link keeps at most a watch:read key, never a session (see _finish_silo)
READ_EVERY = 60                  # Read now: once a minute per link at most
_last = {}
_lock = threading.Lock()
_cache = {}


def _secret(owner, server):
    return "link:%s:%s" % (server, owner.lower())


def secret_names(owner):
    return [_secret(owner, s) for s in NAMES]


def links_of(owner):
    """The user's links, without keys: [{server, account, account_id, server_name, owned, linked, read_at, read_error, server_id}]."""
    if not owner:
        return []
    with db() as c:
        rows = c.execute("SELECT server, account, account_id, server_name, owned, linked, read_at, read_error, server_id FROM media_links "
                         "WHERE owner = ? ORDER BY server DESC", (owner,)).fetchall()
    cols = ("server", "account", "account_id", "server_name", "owned", "linked", "read_at", "read_error", "server_id")
    return [dict(zip(cols, r), owned=bool(r[4])) for r in rows if r[0] in NAMES]


_ids = {}          # Jellyfin / Emby: (address, the id the server there gave, when)
ID_AGAIN = 600


def server_id(server, fresh=False):
    """The id of the Jellyfin or Emby server at the saved address, asked with the admin's key."""
    at, hit = str(origin(integ(server + "_url"))), _ids.get(server)
    if fresh or not hit or hit[0] != at or time.monotonic() - hit[2] > ID_AGAIN:
        hit = _ids[server] = (at, MB[server].server_info(timeout=15).get("id") or "", time.monotonic())
    return hit[1]


def same_place(owner, lk, fresh=False):
    """Raises LinkError when another server answers at the address of a link: a user's key goes only to the server that
    gave it. A link made before 0.9.8 takes the id of the server it meets first."""
    if lk["server"] not in ("jellyfin", "emby"):
        return
    try:
        now_ = server_id(lk["server"], fresh)
    except Exception:  # noqa: BLE001  it does not answer: a link that knows its server waits
        if lk["server_id"]:
            raise
        return
    if lk["server_id"] and lk["server_id"] != now_:
        raise LinkError("Another %s server answers at that address now: unlink this one and link it again." % NAMES[lk["server"]])
    if now_ and not lk["server_id"]:
        with db() as c:
            c.execute("UPDATE media_links SET server_id = ? WHERE owner = ? AND server = ? AND linked = ? AND server_id = ''", (now_, owner, lk["server"], lk["linked"]))
            c.commit()


def thumb_servers(owner):
    """The servers of this user's links that take a Like or Dislike: Jellyfin, and Emby until it shows that it keeps none (0.9.7)."""
    return {lk["server"] for lk in links_of(owner) if lk["server"] in ("jellyfin", "emby") and MB[lk["server"]].thumbs is not False}


def summary():
    """Every user's links for Settings › Users (admins): {username lower: [{server, account}]}."""
    out = {}
    with db() as c:
        for owner, server, account in c.execute("SELECT owner, server, account FROM media_links ORDER BY server DESC"):
            out.setdefault(owner.lower(), []).append({"server": server, "account": account})
    return out


def linked_servers():
    """The media servers somebody linked their own account of."""
    with db() as c:
        return {r[0] for r in c.execute("SELECT DISTINCT server FROM media_links")}


def server_owners():
    """0.8.15: the users (lower case) whose linked account owns or runs a media server (Plex owner,
    Jellyfin / Emby / Silo admin), for the crown of Settings › Users (admins)."""
    with db() as c:
        return {r[0].lower() for r in c.execute("SELECT DISTINCT owner FROM media_links WHERE owned = 1")}


def main_of(owner, links=None):
    """The user's link shown first: the library's primary server when they linked it, else the next one in the order
    of Settings › Library ('' = none). 0.8.13: one choice, the admin's, in Settings › Library; each user's
    own Main library is gone, and Plex no longer comes first by itself."""
    have = [lk["server"] for lk in (links if links is not None else links_of(owner))]
    if not have:
        return ""
    from .library import server_order
    return next((s for s in server_order() if s in have), have[0])


MAX_ID = 300   # an account's id is kept whole: cut, two people could look like one


def _store_link(owner, server, token, account, account_id, server_name, owned, server_id=""):
    with CLAIM:   # looked again and written together: two users who link the same account at once
        from .auth import get_user
        if not get_user(owner):   # deleted while the other server was answering
            raise LinkError("Sign in again.")
        if taken_by(server, account_id, owner):
            raise LinkError("This %s account belongs to another user of Reviewarr already." % NAMES[server])
        old = next((x for x in links_of(owner) if x["server"] == server), None)
        key = get_secret(_secret(owner, server)) if old else ""
        if old and old["account_id"] != account_id[:MAX_ID]:   # 0.9.8: another account over the first: what came with that one goes, as with Unlink
            _clean(owner, old)
        _write_link(owner, server, token, account, account_id, server_name, owned, server_id)
    if key and key != token and not (old["server_id"] and server_id and old["server_id"] != server_id):   # the key of before is of no use any more (one of another server is not told to this one)
        if old["account_id"] != account_id[:MAX_ID] or server not in MB or server == NO_KEY:
            revoke(owner, server, key, old["server_id"])
        else:   # the same account again: the server has often closed the first key by itself
            try:
                MB[server].logout(key, jellyfin.device_of(owner))
            except Exception:  # noqa: BLE001
                pass
    if not _is_admin(owner):   # a sign-in page can be passed on: an admin sees whose account came in
        from .care import _admins
        from .notify import event
        for a in _admins():
            event(a, "care", "%s linked a %s account" % (owner, NAMES[server]), "The account is %s. Not theirs? Remove it in Settings > Users." % (account or "?")[:100],
                  "#/settings/users", "link:%s:%s:%s" % (server, owner.lower(), account_id))


def _write_link(owner, server, token, account, account_id, server_name, owned, server_id=""):
    set_secret(_secret(owner, server), token)
    with db() as c:
        c.execute("INSERT INTO media_links (owner, server, account, account_id, server_name, owned, linked, server_id) VALUES (?,?,?,?,?,?,?,?) "
                  "ON CONFLICT(owner, server) DO UPDATE SET account = excluded.account, account_id = excluded.account_id, "
                  "server_name = excluded.server_name, owned = excluded.owned, linked = excluded.linked, read_at = '', read_error = '', "
                  "server_id = excluded.server_id",
                  (owner, server, account[:100], account_id[:MAX_ID], server_name[:200], 1 if owned else 0, now(), server_id))
        c.execute("DELETE FROM media_watched WHERE owner = ? AND server = ?", (owner, server))
        c.execute("DELETE FROM media_ratings WHERE owner = ? AND server = ?", (owner, server))
        c.commit()
    _cache.clear()


CLAIM = threading.RLock()   # who gets a server account: a link, or an admin who gives it (srvpeople, history)


def _holder(server, account_id):
    """The Reviewarr user an admin gave this server account to (or whose history it is), or ''."""
    from .history import owners
    from .playlog import account_of
    a = account_of(server, account_id)
    return (owners().get(server + ":" + a) or "") if a else ""


def by_code_ok(owner, server, account_id, name, admin, profile=""):
    """A sign-in by code or by page can be passed on: whoever approves it gives their account to the one who started it.
    So a user never gets the account of the server's administrator this way, nor one with the name of another user of
    Reviewarr, unless an admin gave them that account in Settings > Users. Raises LinkError."""
    if _is_admin(owner):
        return
    if admin:
        log("security", "%s link refused: an administrator's account of the server (%s) was allowed for %s, who is not an admin "
            "(a sign-in code passed on?)" % (NAMES[server], name or "?", owner), "warn")
        raise LinkError("This %s account (%s) administers the server: only an admin of Reviewarr can link it with a code. Nothing was saved." % (NAMES[server], name or "?"))
    if _holder(server, account_id).lower() == owner.lower():
        return
    with db() as c:   # profile: the one chosen, in an account that several people share
        other = next((n for n in (profile, name) if n and c.execute(
            "SELECT 1 FROM users WHERE username = ? COLLATE NOCASE AND username != ? COLLATE NOCASE", (str(n).strip(), owner)).fetchone()), "")
    if other:
        name = other
        log("security", "%s link refused: the account %s, allowed for %s, has the name of another user (a sign-in code passed on?)" % (NAMES[server], name, owner), "warn")
        raise LinkError("This %s account (%s) looks like another person's. If it is yours, ask an admin to give it to you in Settings > Users, then "
                        "link it again. Nothing was saved." % (NAMES[server], name))


def taken_by(server, account_id, owner):
    """The other Reviewarr user this server account is already linked to, or was given to by an admin, or ''."""
    held = _holder(server, account_id)
    if held and held.lower() != owner.lower():
        return held
    with db() as c:
        r = c.execute("SELECT owner FROM media_links WHERE server = ? AND account_id = ? AND owner != ? COLLATE NOCASE",
                      (server, account_id, owner)).fetchone()
    return r[0] if r else ""


# ---------------------------------------------------------------- Jellyfin

class LinkError(Exception):
    """A plain reason for the page."""


def link_jellyfin(owner, username, password, server="jellyfin"):
    """Signs in on the admin's Jellyfin (or Emby, 0.8.11) with the user's own name and password, keeps the key it
    gets back, reads it. Raises LinkError (wrong_password=True for a refused sign-in, counted by the caller as a
    failed attempt)."""
    srv = MB[server]
    if not srv.configured():
        raise LinkError("%s is not set up on this Reviewarr." % srv.name)
    device = jellyfin.device_of(owner)
    try:
        a = srv.authenticate(username, password, device)
    except Exception as e:  # noqa: BLE001
        code = getattr(e, "code", None)
        if code in (400, 401, 403):
            # Emby Connect: an account signed in with emby.media only has no local password on the server
            err = LinkError("Wrong username or password." + (" With Emby Connect, set a local password for your user on"
                                                               " the Emby server first." if server == "emby" else ""))
            err.wrong_password = True
            raise err from None
        log("app", "%s link of %s: %s" % (srv.name, owner, describe(e)), "warn")
        raise LinkError("%s: %s" % (srv.name, safe_error(e))) from None
    return _finish_mb(owner, server, a, device, username, typed=True)


def _finish_mb(owner, server, a, device, username="", typed=False):
    """The end of a Jellyfin / Emby link (password: typed, or Quick Connect): one server account per Reviewarr user."""
    srv = MB[server]
    try:
        if taken_by(server, a["user_id"], owner):
            raise LinkError("This %s account is already linked to another user of Reviewarr." % srv.name)
        if not typed:
            by_code_ok(owner, server, a["user_id"], a["name"], a["admin"])
        try:
            info = srv.server_info(timeout=15)
        except Exception:  # noqa: BLE001
            info = {}
        _store_link(owner, server, a["token"], a["name"] or username, a["user_id"], info.get("name") or srv.name, a["admin"], info.get("id") or "")
    except LinkError:
        try:
            srv.logout(a["token"], device)
        except Exception:  # noqa: BLE001
            pass
        raise
    log("security", "%s account %s linked to %s" % (srv.name, a["name"] or username, owner))
    read_soon(owner, server)
    return a["name"] or username


_qc = {}   # owner (lower) -> a Jellyfin Quick Connect waiting: {secret, until, sid} (0.8.13)
QC_LIFE = 10 * 60


def start_qc(owner):
    """0.8.13 Link Jellyfin with a code: the user types it in Jellyfin (user menu › Quick Connect), signed in there as
    themselves; no password is typed into Reviewarr. Returns {code, url}. LinkError(quick_connect_off=True) when the
    admin turned Quick Connect off: the page then offers the username and password."""
    srv = MB["jellyfin"]
    if not srv.configured():
        raise LinkError("Jellyfin is not set up on this Reviewarr.")
    _count_start(owner)
    try:
        d = srv.qc_start(jellyfin.device_of(owner))
    except Exception as e:  # noqa: BLE001
        if getattr(e, "code", None) in (401, 403):
            err = LinkError("Quick Connect is turned off on this Jellyfin: link with your username and password.")
            err.quick_connect_off = True
            raise err from None
        log("app", "Jellyfin Quick Connect for %s: %s" % (owner, describe(e)), "warn")
        raise LinkError("Jellyfin: " + safe_error(e)) from None
    with _lock:
        _qc[owner.lower()] = {"secret": d["secret"], "until": time.time() + QC_LIFE, "sid": session_tag()}
    base = srv.web_url()   # Jellyfin's Quick Connect page with the code filled in (only when its address may be shown)
    return {"code": d["code"], "url": "%s/web/#/quickconnect?code=%s" % (base.rstrip("/"), d["code"]) if base else ""}


def check_qc(owner):
    """('waiting', seconds left) or ('linked', account name); raises LinkError."""
    k = owner.lower()
    with _lock:
        p = _qc.get(k)
    if not p:
        raise LinkError("Start again with Link Jellyfin.")
    if not same_session(p):
        raise LinkError("This Quick Connect was started in another session: start again with Link Jellyfin here.")
    if p["until"] <= time.time():
        with _lock:
            _qc.pop(k, None)
        raise LinkError("The code expired: start again with Link Jellyfin.")
    srv, device = MB["jellyfin"], jellyfin.device_of(owner)
    try:
        if not srv.qc_ready(p["secret"], device):
            return "waiting", int(p["until"] - time.time())
        with _lock:
            _qc.pop(k, None)   # one code gives one link
        a = srv.qc_authenticate(p["secret"], device)
    except Exception as e:  # noqa: BLE001
        if getattr(e, "code", None) in (400, 401, 403, 404):
            with _lock:
                _qc.pop(k, None)
            raise LinkError("Jellyfin no longer knows this code: start again with Link Jellyfin.") from None
        log("app", "Jellyfin Quick Connect check for %s: %s" % (owner, describe(e)), "warn")
        raise LinkError("Jellyfin: " + safe_error(e)) from None
    return "linked", _finish_mb(owner, "jellyfin", a, device)


def cancel_qc(owner):
    with _lock:
        _qc.pop(owner.lower(), None)


_silo = {}   # owner (lower) -> a Silo device sign-in waiting: {code, secret, until, sid, ...} (0.8.13)


def _count_start(owner):
    """One more sign-in started by this user (plex.tv PINs and Silo codes share PIN_STARTS)."""
    k, t = owner.lower(), time.time()
    with _lock:
        recent = [x for x in _starts.get(k, []) if t - x < PIN_STARTS[1]]
        if len(recent) >= PIN_STARTS[0]:
            raise LinkError("Too many sign-ins started: try again in a few minutes.")
        _starts[k] = recent + [t]


def start_silo(owner):
    """0.8.13 Link Silo: a code for this user to approve in Silo (Activate), signed in there as themselves. Nothing of
    the user is ever typed into Reviewarr. Returns {code, url} (url: Silo's approval page, only when its address may be
    shown to this user, as for the Silo buttons)."""
    srv = MB["silo"]
    if not srv.configured():
        raise LinkError("Silo is not set up on this Reviewarr.")
    if siloserver.held():
        raise LinkError(siloserver.HELD)
    _count_start(owner)
    at = siloserver.here()
    device = jellyfin.device_of(owner)
    try:
        d = srv.device_start(device)
    except Exception as e:  # noqa: BLE001
        log("app", "Silo code for %s: %s" % (owner, describe(e)), "warn")
        raise LinkError("Silo: " + safe_error(e)) from None
    with _lock:
        old = _silo.pop(owner.lower(), None)
    old = old if old and old["at"] == at else None   # of another server: nothing of it is sent to this one
    _silo_logout((old or {}).get("token"), device)   # 0.9.8: a sign-in left at the choice of the profile
    with _lock:
        _silo[owner.lower()] = {"code": d["code"], "secret": d["secret"], "until": time.time() + min(d["expires_in"], PIN_LIFE),
                                "sid": session_tag(), "interval": d["interval"], "at": at}
    if old and old.get("code"):
        try:
            srv.device_cancel(old["code"], device)
        except Exception:  # noqa: BLE001
            pass
    base = srv.web_url()
    digits = d["user_code"].replace("-", "")
    return {"code": d["user_code"], "url": "%s/activate?code=%s" % (base.rstrip("/"), digits) if base else "", "interval": d["interval"]}


def _silo_pending(owner):
    with _lock:
        p = _silo.get(owner.lower())
    if not p:
        raise LinkError("Start again with Link Silo.")
    if not same_session(p):
        raise LinkError("This Silo sign-in was started in another session: start again with Link Silo here.")
    if p["at"] != siloserver.here():   # another server since: what the first one gave is never told to it
        with _lock:
            _silo.pop(owner.lower(), None)
        raise LinkError(MOVED)
    if p["until"] <= time.time():
        with _lock:
            _silo.pop(owner.lower(), None)
        _silo_logout(p.get("token"), jellyfin.device_of(owner))
        raise LinkError("The code expired: start again with Link Silo.")
    return p


MOVED = "The address of Silo has changed meanwhile: start again with Link Silo."


def forget_silo():
    """Another Silo server: every sign-in half way is dropped (its session must not be sent to the new one)."""
    with _lock:
        _silo.clear()


def expire_silo():
    """0.9.8 (scheduler): a sign-in whose profile was never picked is closed on Silo too, not only forgotten here."""
    with _lock:
        late = [(k, p) for k, p in _silo.items() if p["until"] <= time.time()]
        for k, _p in late:
            _silo.pop(k, None)
    for k, p in late:
        if p["at"] == siloserver.here():
            _silo_logout(p.get("token"), jellyfin.device_of(k))


PIN_MSG = "This Silo profile has a PIN: open that profile in Silo, approve the code from there, then link it again."


def check_silo(owner):
    """Has the code been approved in Silo yet? ('waiting', seconds left), ('choose', [{id, name}]) when the account has
    several profiles, or ('linked', label). Raises LinkError (denied, expired, already linked...)."""
    srv, k = MB["silo"], owner.lower()
    p = _silo_pending(owner)
    if p.get("account"):
        return "choose", [{"id": x["id"], "name": x["name"]} for x in p["profiles"]]
    device = jellyfin.device_of(owner)
    try:
        status, a = srv.device_poll(p["code"], p["secret"], device)
    except Exception as e:  # noqa: BLE001
        log("app", "Silo code check for %s: %s" % (owner, describe(e)), "warn")
        raise LinkError("Silo: " + safe_error(e)) from None
    if status == "pending":
        return "waiting", int(p["until"] - time.time())
    if status != "approved":
        with _lock:
            _silo.pop(k, None)
        raise LinkError("The code was refused in Silo: start again with Link Silo." if status == "denied"
                        else "The code expired or was already used: start again with Link Silo.")
    try:
        profs = srv.profiles(a["user_id"])
    except Exception as e:  # noqa: BLE001
        with _lock:
            _silo.pop(k, None)
        _silo_logout(a["token"], device)
        log("app", "Silo link of %s, profiles: %s" % (owner, describe(e)), "warn")
        raise LinkError("Silo did not list the profiles of this account: %s" % safe_error(e)) from None
    pick = next((x for x in profs if a["profile_id"] and x["id"] == a["profile_id"]), None)
    if not pick:   # 0.9.8: a profile with a PIN only for who approved the code from inside it
        locked, profs = bool(profs), [x for x in profs if not x.get("pin")]
        if locked and not profs:
            with _lock:
                _silo.pop(k, None)
            _silo_logout(a["token"], device)
            raise LinkError(PIN_MSG)
        pick = profs[0] if len(profs) == 1 else None
    if not pick and profs:
        with _lock:   # the session waits (in memory, a few minutes at most) for the user to pick their profile
            p.update(account=a["user_id"], name=a["name"], admin=a["admin"], profiles=profs, code="", secret="", token=a["token"],
                     ptoken=a.get("profile_token") or "", pbound=a.get("profile_id") or "",
                     until=min(p["until"], time.time() + 300))
        return "choose", [{"id": x["id"], "name": x["name"]} for x in profs]
    with _lock:
        _silo.pop(k, None)
    if not pick:
        _silo_logout(a["token"], device)
        raise LinkError("This Silo account has no profile.")
    return "linked", _finish_silo(owner, a["user_id"], a["name"], a["admin"], pick, profs, a["token"],
                                  a.get("profile_token") or "", a.get("profile_id") or "", p["at"])


def choose_silo(owner, profile_id):
    """The profile picked by the user after approving the code (accounts with several profiles)."""
    p = _silo_pending(owner)
    if not p.get("account"):
        raise LinkError("Approve the code in Silo first.")
    pick = next((x for x in p["profiles"] if x["id"] == profile_id), None)
    if not pick:
        raise LinkError("Choose one of the profiles of your Silo account.")
    with _lock:
        _silo.pop(owner.lower(), None)
    return _finish_silo(owner, p["account"], p["name"], p["admin"], pick, p["profiles"], p.get("token") or "",
                        p.get("ptoken") or "", p.get("pbound") or "", p["at"])


def _silo_logout(token, device):
    if token:
        try:
            MB["silo"].logout(token, device)
        except Exception:  # noqa: BLE001  the session expires by itself; nothing of it is kept here
            pass


def cancel_silo(owner):
    with _lock:
        p = _silo.pop(owner.lower(), None)
    if p and p["at"] != siloserver.here():
        return
    if p and p.get("token"):
        _silo_logout(p["token"], jellyfin.device_of(owner))
    if p and p.get("code") and MB["silo"].configured():
        try:
            MB["silo"].device_cancel(p["code"], jellyfin.device_of(owner))
        except Exception:  # noqa: BLE001
            pass


def _finish_silo(owner, account, name, admin, pick, profs, token="", ptoken="", bound="", at=""):
    """The link: the Silo account and one of its profiles ('<account>/<profile>'). With the session of the sign-in,
    a key of the user's own is made in Silo, bound to that profile and able only to read what it watched (watch:read):
    it is kept encrypted like a Jellyfin link's key, and gives every watched mark (by hand, imported from Plex...).
    When Silo refuses it (an account that is not an admin, while personal keys are off in Silo), the marks come from the
    plays the profile finished, read with the admin's key. The session itself ends here. One Silo profile belongs to
    one Reviewarr user at a time."""
    device = jellyfin.device_of(owner)
    account_id = "%s/%s" % (account, pick["id"])
    if taken_by("silo", account_id, owner):
        _silo_logout(token, device)
        raise LinkError("This Silo profile is already linked to another user of Reviewarr.")
    try:
        by_code_ok(owner, "silo", account_id, name, admin, pick["name"] if len(profs) > 1 else "")
    except LinkError:
        _silo_logout(token, device)
        raise
    secret, scopes = "profile:" + pick["id"], []
    if token:
        primary = next((x["id"] for x in profs if x.get("primary")), pick["id"])
        # 0.8.13: a sign-in bound to one profile (a PIN-protected one) acts as that profile, with its token
        acting = bound if bound and ptoken else primary
        try:   # 0.8.13: able to set the profile's ratings too, when this Silo offers that scope
            rate = MB["silo"].rating_scope(token, acting, device, ptoken)
            secret = MB["silo"].personal_key(token, acting, pick["id"], "Reviewarr (%s)" % owner, device, rate=rate, scopes_out=scopes,
                                             wish=bool(rate) and silo.REQUEST_SCOPE in (getattr(MB["silo"], "offered", None) or []),
                                             profile_token=ptoken, account_ok=bool(admin) and pick["id"] == primary and acting == primary)
        except Exception as e:  # noqa: BLE001
            why = getattr(e, "reason_text", "") or (silo.problem_of(e) if hasattr(e, "read") else "")
            log("app", "Silo link of %s: no personal key (%s%s), watched marks from finished plays only" % (
                owner, describe(e), " - Silo says: " + why if why else ""), "warn")
        finally:
            _silo_logout(token, device)
    if pick.get("pin") and not secret.startswith("sa_"):   # never read with the admin's key instead
        raise LinkError("Silo gave no key for this profile, and a profile with a PIN is read only with its own. Turn on personal keys in Silo, then link it again.")
    if at and at != siloserver.here():
        raise LinkError(MOVED)
    label = (name or "Silo") + (" · " + pick["name"] if len(profs) > 1 and pick["name"] else "")
    _store_link(owner, "silo", secret, label, account_id, "Silo", admin)
    set_silo_scopes(owner, scopes)
    log("security", "Silo account %s linked to %s" % (label, owner))
    if load_settings()["logs"].get("verbose"):   # detailed log only: which scope does what, for when something fails
        log("app", "Detail: Silo link of %s: the key may %s; Silo offers personal keys: %s" % (
            owner, " ".join(scopes) or "nothing (no personal key)", " ".join(getattr(MB["silo"], "offered", []) or []) or "unknown"))
    read_soon(owner, "silo")
    return label


# ---------------------------------------------------------------- Plex (sign-in with plex.tv)

def session_tag():
    """The sign-in session asking (the hash kept for it in sessions), '' outside a request. Shared with plexwl."""
    from flask import has_request_context, session
    from .auth import _sid_hash
    sid = session.get("sid") if has_request_context() else None
    return _sid_hash(sid) if isinstance(sid, str) and sid else ""


def same_session(pin):
    """Is this the session that started the PIN? (A new sign-in of the same user, or another device, is not.)"""
    return hmac.compare_digest(str(pin.get("sid") or ""), session_tag())


def _is_admin(owner):
    from .auth import get_user
    u = get_user(owner)
    return bool(u and u.get("role") == "admin")


def new_pin(owner):
    """A plex.tv PIN for this user, counted against PIN_STARTS (shared by Link Plex and the 0.8.8 watchlist)."""
    _count_start(owner)
    try:
        return plex.pin_create()
    except Exception as e:  # noqa: BLE001
        log("app", "plex.tv PIN for %s: %s" % (owner, describe(e)), "warn")
        raise LinkError("plex.tv: " + safe_error(e)) from None


def start_plex(owner):
    """A new plex.tv PIN for this user: the address of app.plex.tv to open in their browser."""
    if not plex.configured():
        raise LinkError("Plex is not set up on this Reviewarr.")
    k, t = owner.lower(), time.time()
    pin = new_pin(owner)
    with _lock:
        _pins[k] = dict(pin, until=t + PIN_LIFE, sid=session_tag())
    return plex.auth_url(pin["code"])


def check_plex(owner):
    """Has the user allowed the PIN yet? Returns (state, detail): ('waiting', seconds left), ('linked', account name).
    Raises LinkError when it cannot be linked (expired, no access to the admin's server, already linked...)."""
    k = owner.lower()
    with _lock:
        pin = _pins.get(k)
    if not pin:
        raise LinkError("Start again with Link Plex.")
    if not same_session(pin):
        raise LinkError("This plex.tv sign-in was started in another session: start again with Link Plex here.")
    left = int(pin["until"] - time.time())
    if left <= 0:
        _pins.pop(k, None)
        raise LinkError("The plex.tv sign-in expired: start again with Link Plex.")
    try:
        account_token = plex.pin_token(pin["id"], pin["code"])
    except Exception as e:  # noqa: BLE001
        log("app", "plex.tv PIN check for %s: %s" % (owner, describe(e)), "warn")
        raise LinkError("plex.tv: " + safe_error(e)) from None
    if not account_token:
        return "waiting", left
    with _lock:
        _pins.pop(k, None)   # one PIN gives one link: a second check cannot reuse it
    try:
        acc = plex.tv_account(account_token)
        machine = plex.server_info(timeout=20).get("machineIdentifier", "")
        plex.must_be_same(machine)
        access = plex.server_access(account_token, machine)
    except Exception as e:  # noqa: BLE001
        log("app", "Plex link of %s: %s" % (owner, describe(e)), "warn")
        raise LinkError("Plex: " + safe_error(e)) from None
    finally:
        account_token = None   # never kept: only the key of the admin's server is
    if not access:
        raise LinkError("This Plex account (%s) cannot open the Plex server of this Reviewarr. Ask its owner to share "
                        "the library with it on plex.tv, then try again. Nothing was saved." % (acc["name"] or "?"))
    if access["owned"] and not _is_admin(owner):
        log("security", "Plex link refused: the Plex account that owns the server (%s) was allowed for %s, who is not an "
            "admin (a plex.tv sign-in page passed on?)" % (acc["name"] or "?", owner), "warn")
        raise LinkError("This Plex account (%s) owns the Plex server of this Reviewarr: only an admin of Reviewarr can link "
                        "it. Nothing was saved." % (acc["name"] or "?"))
    if taken_by("plex", acc["id"], owner):
        raise LinkError("This Plex account is already linked to another user of Reviewarr.")
    by_code_ok(owner, "plex", acc["id"], acc["name"], False)
    _store_link(owner, "plex", access["token"], acc["name"], acc["id"], access["name"] or "Plex", access["owned"])
    with db() as c:   # the Tautulli history of this account (Tautulli knows Plex users by the same id): always this one
        c.execute("UPDATE users SET tautulli_user = ? WHERE username = ?", (acc["id"], owner))
        c.commit()
    log("security", "Plex account %s linked to %s (Tautulli user %s)" % (acc["name"], owner, acc["id"]))
    read_soon(owner, "plex")
    return "linked", acc["name"]


def cancel_plex(owner):
    with _lock:
        _pins.pop(owner.lower(), None)


def silo_rater(owner):
    """0.8.13: (personal key, profile id) of the user's Silo link when it has a key of its own, else None. Whether the
    key may set ratings is Silo's answer (403 when it may not)."""
    if not any(lk["server"] == "silo" for lk in links_of(owner)) or siloserver.held():
        return None
    key = get_secret(_secret(owner, "silo"))
    with db() as c:
        r = c.execute("SELECT account_id FROM media_links WHERE owner = ? AND server = 'silo'", (owner,)).fetchone()
    prof = (r[0] or "").split("/")[-1] if r else ""
    return (key, prof) if key.startswith("sa_") and prof else None


def set_silo_scopes(owner, scopes):
    """0.8.13: what the user's Silo key may do, as Silo answered when it was made (or learnt from a refusal)."""
    val = " ".join(s for s in scopes if isinstance(s, str) and len(s) <= 40)[:200]
    with db() as c:
        c.execute("UPDATE media_links SET scopes = ? WHERE owner = ? AND server = 'silo'", (val, owner))
        c.commit()


def silo_can_write(owner):
    """True when the user's Silo key may write (watch:write), False when it may only read, None when unknown (a link
    made before 0.8.13: Silo's answer decides)."""
    with db() as c:
        r = c.execute("SELECT scopes FROM media_links WHERE owner = ? AND server = 'silo'", (owner,)).fetchone()
    if not r or not r[0]:
        return None
    return "watch:write" in r[0].split()


def silo_can_wish(owner):
    """0.9.9: True when the user's Silo key may put titles outside the library on the watchlist, False when it was made
    without that permission, None when unknown."""
    with db() as c:
        r = c.execute("SELECT scopes FROM media_links WHERE owner = ? AND server = 'silo'", (owner,)).fetchone()
    return silo.REQUEST_SCOPE in r[0].split() if r and r[0] else None


def link_token(owner, server):
    """(token, account id) of the user's own Jellyfin / Emby link, or raises."""
    lk = next((x for x in links_of(owner) if x["server"] == server), None)
    token = get_secret(_secret(owner, server)) if lk else ""
    if not lk or not token:
        raise LinkError("Your %s link cannot be used: link it again." % NAMES.get(server, server))
    same_place(owner, lk)
    return token, lk["account_id"]


def plex_key_of(owner):
    """The user's own key for the admin's Plex server, or '' without a Plex link."""
    if not any(lk["server"] == "plex" for lk in links_of(owner)):
        return ""
    return get_secret(_secret(owner, "plex"))


def _read_jellyfin(owner, token, uid, srv=jellyfin.SERVER, ratings=None):
    device = jellyfin.device_of(owner)
    rows = [(j, 1 if p else 0, at, -1) for j, p, at, _u in srv.user_items(uid, token, device, ("movie", "episode"), True, ratings=ratings)]
    rows += [(j, 1 if p else 0, at, u) for j, p, at, u in srv.user_items(uid, token, device, ("show", "season"), False, ratings=ratings)
             if p or at or u >= 0]
    return rows


BACKGROUND_READ = True   # the tests read at once


def read_soon(owner, server):
    """0.8.13: a new link's first read goes to the background: reading every watched mark of a big library takes
    minutes, and the page that is waiting for the link (Quick Connect, plex.tv, Silo's code) must close at once."""
    if not BACKGROUND_READ:
        read(owner, server, force=True)
        return
    threading.Thread(target=read, args=(owner, server, True), daemon=True).start()


def read(owner, server, force=False):
    """Reads what this user's account watched. Returns (ok, message). force: skips the once-a-minute limit."""
    lk = next((x for x in links_of(owner) if x["server"] == server), None)
    if not lk:
        return False, "Not linked."
    k = (owner.lower(), server)
    with _lock:
        if not force and time.time() - _last.get(k, 0) < READ_EVERY:
            return False, "Read a moment ago: try again in a minute."
        _last[k] = time.time()
    token = get_secret(_secret(owner, server))
    ratings = None if server == NO_KEY else {}   # 0.8.14: the user's own ratings there, for Ratings sync (Silo: read live)
    try:
        if not token:
            raise LinkError("The key of this link cannot be read (master key changed?): link it again.")
        if server in MB:
            if not MB[server].configured():
                raise LinkError("%s is no longer set up on this Reviewarr." % NAMES[server])
            same_place(owner, lk, fresh=True)   # before the user's own key goes there
            if server == NO_KEY and siloserver.held():
                raise LinkError(siloserver.HELD)
            if server == NO_KEY:   # 0.8.13: Silo, with the user's own read key, else the admin's ('<account>/<profile>')
                account, _, profile = str(lk["account_id"]).partition("/")
                if not token.startswith("sa_") and any(p["id"] == profile and p.get("pin") for p in MB[server].profiles(account)):
                    raise LinkError(PIN_MSG)   # linked before 0.9.8, or a PIN set since
                got = MB[server].watched_with_key(token, profile=profile) if token.startswith("sa_") else MB[server].watched(account, profile)
                rows = [(j, 1 if p else 0, at, u) for j, p, at, u in got]
            else:
                rows = _read_jellyfin(owner, token, lk["account_id"], MB[server], ratings=ratings)
        else:
            if not plex.configured():
                raise LinkError("Plex is no longer set up on this Reviewarr.")
            plex.must_be_same(plex.server_info(timeout=20).get("machineIdentifier", ""))   # before the user's own key goes there
            rows = [(k, 1 if w else 0, at, u) for k, w, at, u in plex.user_items(token, ratings=ratings)]
    except Exception as e:  # noqa: BLE001
        if isinstance(e, LinkError):
            msg = str(e)
        elif getattr(e, "code", None) in (401, 403):
            msg = "%s no longer accepts this link: unlink it and link it again." % NAMES[server]
        else:
            log("app", "Reading the %s link of %s: %s" % (NAMES[server], owner, describe(e)), "warn")
            msg = "%s: %s" % (NAMES[server], safe_error(e))
        with db() as c:
            # a PIN found on the profile holds the link (playlog.viewer_ids) until it is read again, whatever fails meanwhile
            c.execute("UPDATE media_links SET read_error = ? WHERE owner = ? AND server = ? AND linked = ? AND read_error != ?", (msg[:300], owner, server, lk["linked"], PIN_MSG))
            if msg == PIN_MSG:
                c.execute("DELETE FROM media_watched WHERE owner = ? AND server = ?", (owner, server))
            c.commit()
        if msg == PIN_MSG:
            _cache.clear()
        return False, msg
    with db() as c:
        c.execute("BEGIN IMMEDIATE")   # unlinked, or another account linked, while the server was answering: these marks are nobody's
        if c.execute("SELECT account_id, linked FROM media_links WHERE owner = ? AND server = ?", (owner, server)).fetchone() != (lk["account_id"], lk["linked"]):
            return False, "Not linked."
        c.execute("DELETE FROM media_watched WHERE owner = ? AND server = ?", (owner, server))
        c.executemany("INSERT OR REPLACE INTO media_watched (owner, server, ext, watched, watched_at, unplayed) VALUES (?,?,?,?,?,?)",
                      [(owner, server, j, w, at, u) for j, w, at, u in rows])
        c.execute("UPDATE media_links SET read_at = ?, read_error = '' WHERE owner = ? AND server = ?", (now(), owner, server))
        c.commit()
    if ratings is not None:
        from .ratesync import keep_read
        keep_read(owner, server, ratings, (lk["account_id"], lk["linked"]))
    _cache.clear()
    return True, "Read: %d watched." % sum(1 for r in rows if r[1])


def read_all():
    """After each scan: every link, one after the other (errors are kept on the link, shown in Settings › My servers)."""
    with db() as c:
        pairs = c.execute("SELECT owner, server FROM media_links").fetchall()
    for owner, server in pairs:
        try:
            read(owner, server, force=True)
        except Exception as e:  # noqa: BLE001
            log("app", "Reading the links after the scan: %s" % describe(e), "warn")


def keys_of(owner):
    """{server: (key, id of its server)} of the user's links, read before they are deleted (revoke)."""
    at = {lk["server"]: lk["server_id"] for lk in links_of(owner)}
    return {s: (k, at.get(s, "")) for s, k in ((s, get_secret(_secret(owner, s))) for s in NAMES) if k}


def revoke(owner, server, token, at=""):
    """Closes a key of the user on its server. Returns '' or, when it may still work there, what to do by hand (0.9.8:
    also written in the event log; it used to be dropped here without a word). at: the id of the server that gave it."""
    if server == "silo":
        if not token.startswith("sa_"):   # no key of its own: nothing on Silo to close
            return ""
        note = "Silo keeps the key named Reviewarr (%s): delete it in Silo > API Keys." % owner
    elif server not in MB:
        return ""
    else:
        try:
            if not MB[server].configured():
                raise LinkError("not set up on this Reviewarr any more")
            if at and server_id(server, fresh=True) != at:
                raise LinkError("another server answers at that address now")
            MB[server].logout(token, jellyfin.device_of(owner))
            return ""
        except Exception as e:  # noqa: BLE001  the key is removed here anyway
            why = str(e) if isinstance(e, LinkError) else describe(e)
            log("app", "%s did not confirm the end of the link of %s: %s" % (NAMES[server], owner, why), "warn")
        note = "%s did not confirm that the key of %s is closed: remove the device named Reviewarr in its Dashboard > Devices." % (NAMES[server], owner)
    log("security", note, "warn")
    return note


def unlink(owner, server, notes=None):
    """Removes the link, its key and what it read. The server is also told to forget the key; when that cannot be done,
    notes (a list) gets what to say."""
    lk = next((x for x in links_of(owner) if x["server"] == server), None)
    if not lk:
        return False
    token = get_secret(_secret(owner, server))
    _clean(owner, lk)
    note = revoke(owner, server, token, lk["server_id"]) if token else ""
    if note and notes is not None:
        notes.append(note)
    return True


def _clean(owner, lk):
    """The link goes with everything that came with that account."""
    server = lk["server"]
    set_secret(_secret(owner, server), "")
    with db() as c:
        c.execute("DELETE FROM media_links WHERE owner = ? AND server = ?", (owner, server))
        c.execute("DELETE FROM media_watched WHERE owner = ? AND server = ?", (owner, server))
        c.execute("DELETE FROM media_ratings WHERE owner = ? AND server = ?", (owner, server))   # 0.8.14
        if server == "plex" and lk.get("account_id"):   # the Tautulli history came with the link: it goes with it (audit 0.8.0)
            c.execute("UPDATE users SET tautulli_user = '' WHERE username = ? AND tautulli_user = ?", (owner, str(lk["account_id"])))
            from .tracearr import identity_of_plex   # 0.8.10: and the Tracearr identity found through that Plex account
            tid = identity_of_plex(str(lk["account_id"]))
            if tid:
                c.execute("UPDATE users SET tracearr_user = '' WHERE username = ? AND tracearr_user = ?", (owner, tid))
        c.commit()
    _cache.clear()
    if server == "plex":   # 0.8.8: the watchlist belongs to this Plex account: it goes with it, key included
        from . import plexwl
        plexwl.drop(owner)
    if server == "silo":   # 0.9.8: the watchlist too: with what it had seen of this profile, another one's would all be new
        from . import reqlists
        for row in reqlists.lists_of(owner):
            if row["provider"] == "silo":
                reqlists.remove(owner, row["id"])
    from . import silowl, watchlists
    silowl.forget(owner)
    watchlists.forget(owner)


def forget_keys(owner):
    """A user deleted: their links are gone with their rows (USER_TABLES); their keys too (revoke closes them on the
    servers)."""
    for server in NAMES:
        set_secret(_secret(owner, server), "")
    cancel_silo(owner)   # 0.8.13: a Silo code or session still waiting
    with _lock:   # a plex.tv sign-in still waiting must not be finished by a new account with the same name (audit 0.8.0)
        _pins.pop(owner.lower(), None)
        _qc.pop(owner.lower(), None)
    from . import plexwl
    plexwl.forget(owner)   # 0.8.8: the plex.tv key of the watchlist and a sign-in still waiting
    _cache.clear()


# ---------------------------------------------------------------- the user's own marks on the library

def _plays_user(owner):
    """Whose plays are this user's (a filter for tautulli.user_filter): the Tracearr / Tautulli person an admin linked
    to them in Settings › Users, and (0.8.13) the accounts of their own links, whose plays Reviewarr records itself."""
    from .playlog import viewer_ids
    from .tautulli import history_source
    src, ext = history_source(), ""
    if src:
        col = "tracearr_user" if src == "tracearr" else "tautulli_user"
        with db() as c:
            r = c.execute("SELECT %s FROM users WHERE username = ? COLLATE NOCASE" % col, (owner,)).fetchone()  # nosec B608  fixed column name
        ext = (r[0] or "").strip() if r else ""
    return "|".join(x for x in [ext] + viewer_ids(owner) if x)


def _key_rows(owner, items, links):
    """{library key: (watched, watched_at, episodes not watched or -1)} from every link of the user (0.8.13: all of
    them, not only the Main library) and from their viewing history (Tracearr / Tautulli): watched on any of them is
    watched; the latest date wins."""
    from .keys import copies
    out = {}

    def put(k, w, at, u):
        old = out.get(k)
        if not old:
            out[k] = (1 if w else 0, at or "", u)
            return
        unpl = [x for x in (old[2], u) if x is not None and x >= 0]
        out[k] = (1 if (old[0] or w) else 0, max(old[1] or "", at or ""), min(unpl) if unpl else -1)
    with db() as c:
        for lk in links:
            server = lk["server"]
            rows = {r[0]: r[1:] for r in c.execute("SELECT ext, watched, watched_at, unplayed FROM media_watched WHERE owner = ? AND server = ?",
                                                   (owner, server))}
            if not rows:
                continue
            fid = MB[server].fields[0] if server in MB else "px"   # 0.8.13: each server's own id on the title
            for k, i in items.items():
                for x in (copies(i, fid) if i.get("also") else [i.get(fid) or ""]):   # 0.9.8: seen on any copy is seen
                    r = rows.get(x)
                    if r:
                        put(k, r[0], r[1], r[2])
    uid = _plays_user(owner)
    if uid:
        from datetime import datetime, timezone
        from .tautulli import plays_rows
        for p in plays_rows(uid):
            k = p.get("rating_key")
            if k in items and items[k]["level"] in ("movie", "episode") and p.get("started"):
                put(k, 1, datetime.fromtimestamp(p["started"], timezone.utc).isoformat(timespec="seconds"), -1)
    return out


def _stamp(s):
    from datetime import datetime, timezone
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
    except ValueError:
        return 0.0


def _unmarked(rows, items, marks):
    """0.8.15: Mark unwatched wins over everything older (a server not changed, the viewing history): the title, and
    for a show or a season its episodes, count as unwatched unless watched again after the mark. A mark without a
    time (0.8.14, kept in Reviewarr only) wins over everything."""
    offs = {k: (_stamp(at) if at else float("inf")) for k, (w, at) in marks.items() if not w and k in items}
    if not offs:
        return
    def off(k, since):
        r = rows.get(k)
        if r and (not r[0] or _stamp(r[1]) <= since):
            rows[k] = (0, "", -1)
        elif not r and items[k]["level"] in ("show", "season"):
            rows[k] = (0, "", -1)
    for k, since in offs.items():
        off(k, since)
    for k, i in items.items():   # the episodes and seasons of a show or a season marked unwatched
        if i["level"] in ("season", "episode"):
            since = max(offs.get(i.get("show_key") or "", -1.0), offs.get(i.get("season_key") or "", -1.0))
            if since >= 0 and k in rows:
                off(k, since)


def overlay(owner, items):
    """{library key: (watched, watched_at, episodes seen)} of this user, or None without a link. 0.8.13: every linked
    server counts, and the user's own viewing history (Tracearr / Tautulli) too, so a title watched on Plex or on Silo
    is watched either way. Kept until the next read, scan or play read."""
    links = links_of(owner)
    if not links:
        return None
    from .tautulli import plays_count
    ck = (owner.lower(), tuple(sorted(lk["server"] for lk in links)), plays_count(), id(items), len(items))
    hit = _cache.get(ck)
    if hit is not None:
        return hit
    rows = _key_rows(owner, items, links)
    from .watchmark import local_marks
    marks = local_marks(owner)
    _unmarked(rows, items, marks)
    out, unpl = {}, {}
    per = {}
    for k, i in items.items():
        r = rows.get(k)
        if i["level"] == "episode" and i.get("season_key"):
            d = per.setdefault(i["season_key"], [0, 0, ""])
            d[0] += 1
            if r and r[0]:
                d[1] += 1
                d[2] = max(d[2], r[1] or "")
        if not r:
            continue
        if i["level"] in ("movie", "episode"):
            if r[0]:
                out[k] = (True, r[1] or "", 0)
        else:
            unpl[k] = r
    shows = {}
    for k, i in items.items():   # seasons: their episodes decide when the library has them all, else the server's count
        if i["level"] != "season":
            continue
        total = int(i.get("eps_total") or 0)
        n, seen, at = per.get(k, (0, 0, ""))
        r = unpl.get(k)
        if n and n >= total:
            got = seen
        elif r and r[2] >= 0:
            got = max(seen, total - r[2])
        else:
            got = seen
        at = max(at, (r[1] if r else "") or "")
        if got or (r and r[0]):
            out[k] = (bool(r and r[0]) or (total > 0 and got >= total), at, got)
        s = shows.setdefault(i.get("show_key"), [0, "", False])
        s[2] = s[2] or r is not None or n > 0
        s[0] += got
        s[1] = max(s[1], at)
    for k, i in items.items():
        if i["level"] != "show":
            continue
        total = int(i.get("eps_total") or 0)
        got, at, known = shows.get(k, (0, "", False))
        r = unpl.get(k)
        if not got and not known and r and r[2] >= 0:   # 0.9.7: its seasons know better (Emby leaves the specials out of a show's count)
            got = max(0, total - r[2])
        at = max(at, (r[1] if r else "") or "")
        if got or (r and r[0]):
            out[k] = (bool(r and r[0]) or (total > 0 and got >= total), at, min(got, total) if total else got)
    for k, (w, at) in marks.items():   # 0.8.14: a Watched mark kept in Reviewarr only wins over the servers'
        i = items.get(k)
        if i is not None and w:
            out[k] = (True, at, int(i.get("eps_total") or 0) if i["level"] in ("show", "season") else 0)
    if len(_cache) > 64:
        _cache.clear()
    _cache[ck] = out
    return out


def public(owner):
    """What Settings › My servers shows: the links (no key, no address), the servers a user can link, the Main library."""
    links = links_of(owner)
    from .plexwl import has_watchlist
    wl = has_watchlist(owner)   # 0.8.8: shown on the Plex row, and Unlink says it goes too
    return {"links": [dict({k: lk[k] for k in ("server", "account", "server_name", "owned", "read_at", "read_error")},
                           watchlist=wl and lk["server"] == "plex",
                           # 0.8.13: a Silo link with its own read key gives every mark; without, only the finished plays
                           full=lk["server"] != "silo" or get_secret(_secret(owner, "silo")).startswith("sa_")) for lk in links],
            "can_link": [s for s in SERVERS if (plex if s == "plex" else MB[s]).configured()],
            "main": main_of(owner, links)}
