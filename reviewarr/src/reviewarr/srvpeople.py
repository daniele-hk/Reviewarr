"""0.9.7 The import of people from the media servers (Settings › Users › Import from the servers, admins only).

read() asks every server that is set up who has an account on it: Jellyfin and Emby (GET /Users), Silo (its accounts and
their profiles), Plex (plex.tv's list of who the server is shared with; when plex.tv does not answer to the server's key,
the names the Plex server itself knows). Only read, with the keys of Settings › Integrations; the emails some of these
answers carry are never taken.

create() makes the users the admin confirmed: each with an invite, and with their server accounts given to them, so the
plays Reviewarr recorded are theirs at once. Nobody is ever joined or linked on its own: the page asks, the admin
decides, and only accounts of the list just read, that belong to nobody yet, are accepted."""
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
import urllib.error
from concurrent.futures import ThreadPoolExecutor

from . import emby, jellyfin, netguard, plex, silo
from .db import db
from .logs import log
from .settings import integ
from .util import describe, now, safe_error

NAMES = {"plex": "Plex", "jellyfin": "Jellyfin", "emby": "Emby", "silo": "Silo"}
MAX_PEOPLE = 300
MAX_IMPORT = 50
MAX_SILO = 200     # Silo accounts whose profiles are asked, one request each (about 13 seconds)
SILO_WAITS = 3      # how many times one read waits when Silo says to slow down (5 seconds at most each)
KEEP = 30 * 60     # how long the list just read can be imported from
BIDI = frozenset("\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")   # could make a name read as another one
OWN = "Admin on the server. If it is you, link it in Settings › My servers instead"
_kept = {}         # admin (lower) -> {at, rows: {account: row}}
_lock = threading.Lock()


def plain_name(name):
    """A name of the server on one line, without control and text-direction characters; of an email only what is before the @."""
    s = " ".join("".join(" " if unicodedata.category(ch) in ("Cc", "Zl", "Zp") else ch for ch in name if ch not in BIDI).split()) if isinstance(name, str) else ""
    return re.sub(r"@\S+\.\S+$", "", s) or s.strip("@")


def _row(server, raw, name, **kw):
    from .playlog import account_of
    a, name = account_of(server, raw), plain_name(name)
    return dict({"id": server + ":" + a, "server": server, "name": name[:80], "note": ""}, **kw) if a and name else None


def _media(mod, server):
    """Jellyfin and Emby: every account that can sign in."""
    d = mod.SERVER.request("/Users", timeout=20)
    out = []
    for u in d if isinstance(d, list) else []:
        pol = u.get("Policy") if isinstance(u, dict) and isinstance(u.get("Policy"), dict) else {}
        if isinstance(u, dict) and pol.get("IsDisabled") is not True and mod.SERVER.clean_id(u.get("Id")) and isinstance(u.get("Name"), str):
            out.append(_row(server, mod.SERVER.clean_id(u["Id"]), u["Name"], note=OWN if pol.get("IsAdministrator") is True else ""))
    return out, ""


def _silo():
    out, srv = [], silo.SERVER
    accs, waits, failed, empty, error = srv.accounts(), SILO_WAITS, 0, [], None
    for n, a in enumerate(accs[:MAX_SILO]):
        try:
            try:
                profs = srv.profiles(a["id"])
            except urllib.error.HTTPError as e:
                if e.code != 429 or not waits:
                    raise
                waits -= 1
                ra = (e.headers.get("Retry-After") if e.headers else "") or ""
                silo._sleep(max(1, min(int(ra) if ra.strip().isdigit() else 2, 5)))
                profs = srv.profiles(a["id"])
        except Exception as e:  # noqa: BLE001  (one account never hides the others)
            log("app", "Profiles of a Silo account: %s" % describe(e), "warn")
            failed, error = failed + 1, e
            if failed >= 5:   # Silo stopped answering: never a timeout for each of the others
                failed += len(accs[n + 1:MAX_SILO])
                break
            continue
        if not profs:
            empty.append(plain_name(a["name"]))
        for p in profs:
            other = p["name"] and p["name"].lower() != a["name"].lower()
            notes = ["Profile of %s" % plain_name(a["name"])] if other else []
            out.append(_row("silo", "%s/%s" % (a["id"], p["id"]), p["name"] or a["name"], note=". ".join(notes + ([OWN] if a["admin"] else []))))
    if error and not out:
        raise error
    said = ["Only the first %d accounts of Silo are listed" % MAX_SILO] if len(accs) > MAX_SILO else []
    if failed:
        said.append("Silo did not answer for %d of its accounts: they are not listed, try again in a minute" % failed)
    if empty:
        said.append("Silo accounts not listed, because they have no profile yet: " + ", ".join(empty[:10]))
    return out, ". ".join(said)


def _plex():
    machine = plex.server_info(timeout=20).get("machineIdentifier", "")   # a server that is down or refuses the key: said as it is
    try:
        rows = plex.tv_people(machine)
        note = ""
    except Exception as e:  # noqa: BLE001
        log("app", "People of the Plex server from plex.tv: %s" % describe(e), "warn")
        rows, note = plex.server_accounts(), "plex.tv did not give its list: these are the names the Plex server remembers, also of people who no longer have access"
    return [_row("plex", p["id"], p["name"], note="Plex Home profile, without an account of their own" if p["managed"] else
                 "Has not accepted the invite to the Plex server yet" if p.get("pending") else "") for p in rows], note


READERS = {"plex": _plex, "jellyfin": lambda: _media(jellyfin, "jellyfin"), "emby": lambda: _media(emby, "emby"), "silo": _silo}
CONFIGURED = {"plex": plex.configured, "jellyfin": lambda: jellyfin.SERVER.configured(), "emby": lambda: emby.SERVER.configured(),
              "silo": lambda: silo.SERVER.configured()}


def suggest(name):
    """A username made from the name on the server (letters without accents, dots for spaces)."""
    base = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9_.-]", "", re.sub(r"\s+", ".", base.split("@")[0].strip()))[:28].strip(".-_")
    return base if len(base) >= 3 else (base + "user")[:6]


def read(admin):
    """{people, servers, notes}: everybody on the servers set up, with the Reviewarr user an account belongs to already."""
    from .history import owners
    rows, notes = [], []
    servers = [s for s in READERS if CONFIGURED[s]()]
    places = _places()
    netguard.waits()
    with ThreadPoolExecutor(max_workers=len(READERS)) as pool:   # together: a server that is down makes nobody wait for the others
        asked = {s: pool.submit(READERS[s]) for s in servers}
    for s in servers:
        try:
            got, note = asked[s].result()
            rows += [r for r in got if r]
            if note:
                notes.append({"server": s, "msg": note})
        except Exception as e:  # noqa: BLE001
            log("app", "People of %s: %s" % (NAMES[s], describe(e)), "warn")
            notes.append({"server": s, "msg": "%s could not be read: %s" % (NAMES[s], safe_error(e)), "bad": True})
    if len(rows) > MAX_PEOPLE:
        notes.append({"server": "", "msg": "Only the first %d people are listed" % MAX_PEOPLE})
    own = owners()
    rows = sorted({r["id"]: dict(r, user=own.get(r["id"], ""), username=suggest(r["name"])) for r in rows[:MAX_PEOPLE]}.values(),
                  key=lambda r: (r["name"].lower(), r["server"]))
    with _lock:
        for k in [k for k, v in _kept.items() if time.time() - v["at"] > KEEP]:
            del _kept[k]
        _kept[admin.lower()] = {"at": time.time(), "rows": {r["id"]: r for r in rows}, "from": places}
    return {"people": rows, "servers": servers, "notes": notes}


def _places():
    return {s: str(netguard.origin(integ(s + "_url"))) for s in READERS}


def forget():
    with _lock:
        _kept.clear()


def _clean(groups):
    """[{accounts: [id], username, link_to}] of what the page sent, or None when it is not that."""
    out, seen = [], set()
    if not isinstance(groups, list) or not 0 < len(groups) <= MAX_IMPORT:
        return None
    for g in groups:
        ids = g.get("accounts") if isinstance(g, dict) else None
        if not isinstance(ids, list) or not 0 < len(ids) <= 20 or not all(isinstance(i, str) for i in ids) or seen & set(ids) or len(set(ids)) != len(ids):
            return None
        seen |= set(ids)
        out.append({"accounts": ids, "username": str(g.get("username") or "").strip()[:64], "link_to": str(g.get("link_to") or "").strip()[:64]})
    return out


def create(admin, groups):
    from .medialinks import CLAIM
    with CLAIM:   # nobody links one of these accounts while they are given
        return _create(admin, groups)


def _create(admin, groups):
    """One result per person: {username, ok, msg?, linked?, links?}. A person that cannot be made never stops the others.
    None: not a request of the page; {} : the list read before is gone."""
    from .auth import USERNAME_RE, get_user, invite_links
    from .history import owners
    from . import invites
    groups = _clean(groups)
    if groups is None:
        return None
    with _lock:
        kept = _kept.get(admin.lower())
        rows = kept["rows"] if kept and time.time() - kept["at"] <= KEEP and kept.get("from", _places()) == _places() else None   # not of a server replaced since
    if rows is None:
        return {}
    results = []
    for g in groups:
        res = {"username": g["link_to"] or g["username"], "ok": False}
        results.append(res)
        if not invites.still_admin(admin):
            res["msg"] = invites.NOT_ADMIN
            continue
        own = owners()   # read again for each: two people may not get the same account
        if any(i not in rows for i in g["accounts"]):
            res["msg"] = "Not in the list read from the servers"
            continue
        if any(i in own for i in g["accounts"]):
            res["msg"] = "One of these accounts belongs to %s already" % next(own[i] for i in g["accounts"] if i in own)
            continue
        if g["link_to"]:   # "is it them?" answered yes: the accounts go to the user who is there
            u = get_user(g["link_to"])
            if not u:
                res["msg"] = "User not found"
                continue
            _give(u["username"], [rows[i] for i in g["accounts"]], admin)
            res.update(ok=True, username=u["username"], linked=True)
            continue
        name = g["username"]
        if not USERNAME_RE.fullmatch(name):
            res["msg"] = "Username: 3 to 32 characters, letters, numbers, dot, dash or underscore"
            continue
        if get_user(name):
            res["msg"] = "That username already exists"
            continue
        try:
            _new_user(name)
        except sqlite3.IntegrityError:   # taken in the meantime
            res["msg"] = "That username already exists"
            continue
        log("security", "User %s created from the servers by %s (invite)" % (name, admin))
        _give(name, [rows[i] for i in g["accounts"]], admin)
        token = invites.create(name, admin)
        if not token:
            res["msg"] = invites.NOT_ADMIN
            continue
        res.update(ok=True, links=invite_links(token))
    return results


def _new_user(name):
    from werkzeug.security import generate_password_hash
    from . import leavers, onboard
    with db() as c:   # a password nobody knows: only the invite opens the account; always a normal user
        c.execute("INSERT INTO users (username, pw, created, role, temp_until) VALUES (?,?,?,'user','invite')", (name, generate_password_hash(secrets.token_urlsafe(32)), now()))
        c.commit()
    leavers.start_clean(name)
    onboard.mark_new(name)


def _give(username, accounts, admin):
    """The accounts' plays are this user's (the same table as Add an account). A Plex account that the history source knows
    (Tautulli by the same id, Tracearr by its Plex id) is also linked there, when the user has nobody yet: both can be
    changed in Settings > Users. Watched marks still need the user's own link."""
    from .history import NAMES_DDL, accounts_table
    from .settings import load_settings
    from .tautulli import history_source
    s, src = load_settings(), history_source()
    known = [u for u in s[src].get("users") or [] if isinstance(u, dict)] if src in ("tautulli", "tracearr") else []
    person = {"plex:" + str(u.get("id" if src == "tautulli" else "plex") or ""): str(u.get("id") or "") for u in known}
    with db() as c:
        accounts_table(c)
        c.execute(NAMES_DDL)
        for r in accounts:
            a = r["id"]
            c.execute("INSERT OR REPLACE INTO server_names (account, name) VALUES (?, ?)", (a, r["name"]))
            c.execute("INSERT OR REPLACE INTO history_accounts (account, username, given) VALUES (?, ?, ?)", (a, username, now()))
            if a.startswith("plex:") and person.get(a) and src == "tautulli":
                c.execute("UPDATE users SET tautulli_user = ? WHERE username = ? AND COALESCE(tautulli_user, '') = ''", (person[a], username))
            elif a.startswith("plex:") and person.get(a):
                c.execute("UPDATE users SET tracearr_user = ? WHERE username = ? AND COALESCE(tracearr_user, '') = ''", (person[a], username))
        c.commit()
    log("security", "Server accounts given to %s by %s (import): %s" % (username, admin, ", ".join(r["id"] for r in accounts)))
