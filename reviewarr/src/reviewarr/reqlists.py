"""0.8.7 Requests from lists: every user with the "lists" permission (admins always) links their
OWN lists in Discover › Requests › My lists. Once a day each list is read; every title added since the last look
becomes a request of that user (auto-approved only if the user has it). An admin's list adds the title straight to
Radarr / Sonarr instead, like Radarr's own lists, with a profile, a folder and "Search on add" chosen per list.
The first look only takes a picture: a list of 500 never floods the queue.

An admin may suspend another user's list (with an optional reason): it makes nothing until an admin resumes it. The
user may still edit it, reply to the admin, or remove it; a removed suspended list is kept hidden, so removing and
linking it again does not lift the suspension. A real edit of a suspended list tells the admin who suspended it.

Lists: MDBList (the admin's MDBList key; MDBList also mirrors IMDb and Trakt lists), TMDB lists (the TMDB key),
AniList "Planning", MyAnimeList "Plan to Watch" (MAL needs the MAL Client ID) and, since 0.8.7 step 3, a public Trakt
list or watchlist (the Trakt Client ID of a free Trakt app, set once by the admin; no sign-in of the user). Only ids and user names are kept:
every address is built here for its own fixed host (never a URL given by the browser), and goes through netguard.
0.8.8: the user's own Plex watchlist (plexwl.py has its plex.tv key), looked at every 15 minutes; a title taken off it
cancels the request it made while that still waits (not when someone else said Me too).
0.8.13: the user's Silo watchlist, read with the personal key of their Silo link (nothing to sign in):
Silo's /watchlist/titles lists exactly the titles the library does not have, with their TMDB ids.
"""
import json
import re
import threading
import time
import urllib.parse
import urllib.request

from .db import db
from .util import now, safe_error, urlopen

DDL = """CREATE TABLE IF NOT EXISTS request_lists (id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL COLLATE NOCASE,
         provider TEXT NOT NULL, ref TEXT NOT NULL, added TEXT NOT NULL, last_run TEXT NOT NULL DEFAULT '',
         last_error TEXT NOT NULL DEFAULT '', seen TEXT NOT NULL DEFAULT '', last_new INTEGER NOT NULL DEFAULT 0,
         UNIQUE (owner, provider, ref))"""
# 0.8.7 step 3 (db.py adds them to a table made by step 2)
EXTRA = (("opts", "TEXT NOT NULL DEFAULT ''"), ("suspended", "TEXT NOT NULL DEFAULT ''"), ("suspended_by", "TEXT NOT NULL DEFAULT ''"),
         ("suspend_reason", "TEXT NOT NULL DEFAULT ''"), ("reply", "TEXT NOT NULL DEFAULT ''"), ("reply_at", "TEXT NOT NULL DEFAULT ''"),
         ("deleted", "INTEGER NOT NULL DEFAULT 0"), ("name", "TEXT NOT NULL DEFAULT ''"), ("recent", "TEXT NOT NULL DEFAULT ''"),
         # 0.8.8 Plex watchlist: the plex.tv account name, ratingKey -> [kind, tmdb id] already looked up, request ids it made
         ("account", "TEXT NOT NULL DEFAULT ''"), ("idmap", "TEXT NOT NULL DEFAULT ''"), ("made", "TEXT NOT NULL DEFAULT ''"))
MAX_RECENT = 12                # the last titles a list requested or added, shown on its card
MAX_TEXT = 300
PROVIDERS = {"mdblist": "MDBList", "trakt": "Trakt", "tmdb": "TMDB list", "anilist": "AniList · Planning", "mal": "MyAnimeList · Plan to Watch",
             "plex": "Plex watchlist", "silo": "Silo watchlist"}
WATCHLISTS = ("plex", "silo")   # 0.8.13: no link to type; looked at every 15 minutes; a title taken off cancels its waiting request
SILO_GONE = "Your Silo link no longer allows it: link Silo again in Settings › My servers"
TRAKT_API = "https://api.trakt.tv"
MAX_LISTS = 10                 # per user
MAX_NEW = 20                   # requests a list can make in one look
MAX_SEEN = 5000
MAX_ITEMS = 2000               # read from one list
EVERY = 24 * 3600
EVERY_PLEX = 15 * 60           # 0.8.8: a Plex watchlist is looked at more often (one small request when nothing changed)
PLEX_GONE = "plex.tv no longer accepts the key: allow again"
_lock = threading.Lock()


# ---------------------------------------------------------------- what the admin types
def parse_ref(provider, text):
    """The id or user name of a list from a link or what was typed; None when it is not one."""
    t = str(text or "").strip()[:300]
    if provider == "mdblist":
        m = re.fullmatch(r"(?:https?://(?:www\.)?mdblist\.com/lists/)?([A-Za-z0-9_.-]{1,60})/([A-Za-z0-9_.-]{1,100})/?", t)
        return "%s/%s" % m.groups() if m and not any(set(x) <= {"."} for x in m.groups()) else None   # ".." would be another address
    if provider == "tmdb":
        m = re.fullmatch(r"(?:https?://(?:www\.)?themoviedb\.org/list/)?(\d{1,10})(?:-[A-Za-z0-9-]*)?/?(?:\?.*)?", t)
        return str(int(m.group(1))) if m else None
    if provider == "anilist":
        m = re.fullmatch(r"(?:https?://anilist\.co/user/)?([A-Za-z0-9_]{2,20})(?:/.*)?", t)
        return m.group(1) if m else None
    if provider == "trakt":   # a list (user/slug) or a watchlist (user/watchlist)
        m = re.fullmatch(r"(?:https?://(?:www\.|app\.)?trakt\.tv/users/)?([A-Za-z0-9_.-]{1,60})/(?:lists/([A-Za-z0-9_-]{1,120})|(watchlist))(?:[/?].*)?", t)
        if not m:
            m2 = re.fullmatch(r"([A-Za-z0-9_.-]{1,60})/([A-Za-z0-9_-]{1,120})", t)
            return "%s/%s" % (m2.group(1), m2.group(2)) if m2 and not set(m2.group(1)) <= {"."} else None
        if set(m.group(1)) <= {"."}:
            return None
        return "%s/%s" % (m.group(1), m.group(2) or "watchlist")
    if provider == "mal":
        m = re.fullmatch(r"(?:https?://myanimelist\.net/(?:animelist|profile)/)?([A-Za-z0-9_-]{2,16})(?:[/?].*)?", t)
        return m.group(1) if m else None
    return None


def available():
    """Which providers can be read here (their key is set)."""
    from . import mal, mdblist, tmdb
    return {"mdblist": bool(mdblist.key()), "trakt": bool(trakt_key()), "tmdb": bool(tmdb.key()), "anilist": True, "mal": bool(mal.client_id()),
            "plex": plex_ready(), "silo": silo_ready()}


def silo_ready():
    from . import silo
    return silo.SERVER.configured()


def _silo_link(who):
    """(key, profile) of the user's own Silo link when it has a personal key, else None."""
    from .medialinks import silo_rater
    return silo_rater(who)


def plex_ready():
    from . import plex
    return plex.configured()


def trakt_key():
    from .secretbox import get_secret
    return get_secret("trakt_client_id")


def trakt_headers(key=None):
    return {"Content-Type": "application/json", "Accept": "application/json", "trakt-api-version": "2",
            "trakt-api-key": key or trakt_key() or "", "User-Agent": "Reviewarr"}


# ---------------------------------------------------------------- the lists of a user
COLS = ("id", "owner", "provider", "ref", "added", "last_run", "last_error", "seen", "last_new") + tuple(k for k, _t in EXTRA)
Q_KINDS = ("movie", "show", "anime")


def _row(r):
    d = dict(zip(COLS, r))
    try:
        d["seen"] = json.loads(d["seen"]) if d["seen"] else None
    except ValueError:
        d["seen"] = None
    try:
        d["opts"] = json.loads(d["opts"]) if d["opts"] else {}
    except ValueError:
        d["opts"] = {}
    if not isinstance(d["opts"], dict):
        d["opts"] = {}
    try:
        d["recent"] = json.loads(d["recent"]) if d["recent"] else []
    except ValueError:
        d["recent"] = []
    if not isinstance(d["recent"], list):
        d["recent"] = []
    for k in ("idmap", "made"):
        try:
            d[k] = json.loads(d[k]) if d[k] else {}
        except ValueError:
            d[k] = {}
        if not isinstance(d[k], dict):
            d[k] = {}
    return d


def lists_of(who=None, deleted=False):
    """The lists of one user (or of everybody); removed suspended lists only with deleted=True."""
    where = [] if deleted else ["deleted = 0"]
    args = []
    if who is not None:
        where.append("owner = ?")
        args.append(who)
    sql = "SELECT %s FROM request_lists%s ORDER BY id" % (",".join(COLS), (" WHERE " + " AND ".join(where)) if where else "")  # nosec B608 (fixed names; values are parameters)
    with db() as c:
        rows = c.execute(sql, args).fetchall()
    return [_row(r) for r in rows]


def get(rid, who=None):
    """One list that is not removed; with who, only when it is theirs (otherwise None, as if it did not exist)."""
    row = next((r for r in lists_of(who) if r["id"] == rid), None) if isinstance(rid, int) else None
    return row


def _slug_name(slug):
    words = slug.replace("-", " ").replace("_", " ").split()
    return " ".join(w[:1].upper() + w[1:] for w in words)[:80]


def label(row):
    """The name its owner gave it, else one made from the link: the list's slug (MDBList, Trakt), or its kind."""
    if row.get("name"):
        return row["name"]
    if row["provider"] in ("mdblist", "trakt") and "/" in row["ref"]:
        slug = row["ref"].split("/", 1)[1]
        if row["provider"] == "trakt" and slug == "watchlist":
            return "Trakt watchlist"
        return _slug_name(slug) or PROVIDERS[row["provider"]]
    if row["provider"] == "tmdb":
        return "TMDB list " + row["ref"]
    if row["provider"] in WATCHLISTS:
        return PROVIDERS[row["provider"]]
    return PROVIDERS.get(row["provider"], row["provider"])


def clean_name(v):
    return " ".join(str(v or "").split())[:60] if isinstance(v, str) else ""


def _is_admin(who):
    from . import reqs
    return reqs._role(who) == "admin"


def public(row):
    out = {"id": row["id"], "provider": row["provider"], "name": PROVIDERS.get(row["provider"], row["provider"]), "label": label(row),
           "ref": row["ref"], "added": row["added"], "last_run": row["last_run"], "error": row["last_error"], "last_new": row["last_new"],
           "ready": row["seen"] is not None, "count": len(row["seen"] or []), "suspended": row["suspended"],
           "suspended_by": row["suspended_by"], "reason": row["suspend_reason"], "reply": row["reply"], "reply_at": row["reply_at"],
           "custom": row["name"], "account": row["account"] if row["provider"] == "plex" else "",
           "every": EVERY_PLEX if row["provider"] in WATCHLISTS else EVERY,
           "reauth": row["provider"] == "plex" and (row["last_error"] == PLEX_GONE or not _plex_key(row["owner"])),
           "recent": [{"key": x.get("key", ""), "title": x.get("title", ""), "year": x.get("year", ""), "at": x.get("at", ""),
                       "poster": "/api/tmdb-img?p=" + x["poster"] if str(x.get("poster") or "").startswith("/") else ""}
                      for x in reversed(row["recent"][-MAX_RECENT:]) if isinstance(x, dict)]}
    if _is_admin(row["owner"]):
        out["direct"] = True
        out["opts"] = row["opts"]
    return out


def clean_opts(raw):
    """An admin list's profile and folder per kind, and Search on add. Checked against Radarr / Sonarr when adding."""
    raw = raw if isinstance(raw, dict) else {}
    out = {"search": raw.get("search") is not False}
    for k in Q_KINDS:
        v = raw.get(k) if isinstance(raw.get(k), dict) else {}
        try:
            prof = int(v.get("profile") or 0) if not isinstance(v.get("profile"), bool) else 0
        except (TypeError, ValueError, OverflowError):
            prof = 0
        out[k] = {"profile": prof if 0 < prof < 2 ** 31 else 0, "root": str(v.get("root") or "")[:300]}
    return out


def _plex_key(who):
    from .plexwl import key_of
    return key_of(who)


def _one_ref(provider, ref):
    """One list, however its name is written: these sites do not tell big letters from small ones."""
    return str(int(ref)) if provider == "tmdb" and str(ref).isascii() and str(ref).isdigit() else str(ref).lower()


def add(who, provider, text, opts=None, name=""):
    if provider not in PROVIDERS:
        raise ValueError("Choose a kind of list")
    if provider == "plex":
        return _add_plex(who, opts, name)
    if provider == "silo":
        return _add_silo(who, opts, name)
    ref = parse_ref(provider, text)
    if not ref:
        raise ValueError("That does not look like a %s link or name" % PROVIDERS[provider])
    if not available().get(provider):
        raise ValueError("%s needs its key in Settings › Integrations first" % PROVIDERS[provider])
    o = json.dumps(clean_opts(opts)) if _is_admin(who) else ""
    with db() as c:
        same = [r for r in c.execute("SELECT id, ref, deleted FROM request_lists WHERE owner = ? AND provider = ?", (who, provider)).fetchall() if _one_ref(provider, r[1]) == _one_ref(provider, ref)]
        if any(not r[2] for r in same):
            raise ValueError("This list is already linked")
        gone = max((r for r in same), default=None)
        if c.execute("SELECT COUNT(*) FROM request_lists WHERE owner = ? AND deleted = 0", (who,)).fetchone()[0] >= MAX_LISTS:
            raise ValueError("At most %d lists per user" % MAX_LISTS)
        if gone:   # a suspended list removed and linked again: it comes back suspended, as it was
            c.execute("UPDATE request_lists SET deleted = 0 WHERE id = ?", (gone[0],))
            c.commit()
            return gone[0]
        try:
            cur = c.execute("INSERT INTO request_lists (owner, provider, ref, added, opts, name) VALUES (?,?,?,?,?,?)", (who, provider, ref, now(), o, clean_name(name)))
        except Exception:  # noqa: BLE001  already linked
            raise ValueError("This list is already linked") from None
        c.commit()
        return cur.lastrowid


def _add_plex(who, opts, name):
    """0.8.8: the user's own Plex watchlist, with the plex.tv key allowed a moment ago (plexwl.check). One per user."""
    from .plexwl import WatchlistError, plex_link, take
    if not plex_ready():
        raise ValueError("Plex is not set up on this Reviewarr")
    if not plex_link(who):
        raise ValueError("Link Plex first in Settings › My servers")
    if any(r["provider"] == "plex" for r in lists_of(who)):
        raise ValueError("You already have a Plex watchlist")
    with db() as c:
        if c.execute("SELECT COUNT(*) FROM request_lists WHERE owner = ? AND deleted = 0", (who,)).fetchone()[0] >= MAX_LISTS:
            raise ValueError("At most %d lists per user" % MAX_LISTS)
    from .plexwl import key_of
    try:
        acc_id, acc = take(who)
    except WatchlistError as e:
        lk = plex_link(who)
        if not (key_of(who) and lk):   # 0.8.15: already allowed in Settings › My servers: no second plex.tv sign-in
            raise ValueError(str(e)) from None
        acc_id, acc = str(lk.get("account_id") or ""), lk.get("account") or ""
    o = json.dumps(clean_opts(opts)) if _is_admin(who) else ""
    with db() as c:
        gone = c.execute("SELECT id FROM request_lists WHERE owner = ? AND provider = 'plex' AND deleted = 1", (who,)).fetchone()
        if gone:   # a suspended watchlist removed and linked again: it comes back suspended, and looks again from scratch
            c.execute("UPDATE request_lists SET deleted = 0, ref = ?, account = ?, seen = '', idmap = '', made = '', last_error = '', last_run = '' "
                      "WHERE id = ?", (acc_id, acc[:100], gone[0]))
            c.commit()
            return gone[0]
        cur = c.execute("INSERT INTO request_lists (owner, provider, ref, added, opts, name, account) VALUES (?,?,?,?,?,?,?)",
                        (who, "plex", acc_id, now(), o, clean_name(name), acc[:100]))
        c.commit()
        return cur.lastrowid


def _add_silo(who, opts, name):
    """0.8.13: the user's own Silo watchlist, through their Silo link (its personal key). One per user."""
    if not silo_ready():
        raise ValueError("Silo is not set up on this Reviewarr")
    link = _silo_link(who)
    if not link:
        raise ValueError("Link Silo first in Settings › My servers (with a key of your own: link it again if it was linked before 0.8.13)")
    if any(r["provider"] == "silo" for r in lists_of(who)):
        raise ValueError("You already have a Silo watchlist")
    o = json.dumps(clean_opts(opts)) if _is_admin(who) else ""
    with db() as c:
        if c.execute("SELECT COUNT(*) FROM request_lists WHERE owner = ? AND deleted = 0", (who,)).fetchone()[0] >= MAX_LISTS:
            raise ValueError("At most %d lists per user" % MAX_LISTS)
        gone = c.execute("SELECT id FROM request_lists WHERE owner = ? AND provider = 'silo' AND deleted = 1", (who,)).fetchone()
        if gone:   # a suspended watchlist removed and linked again: it comes back suspended
            c.execute("UPDATE request_lists SET deleted = 0, ref = ?, seen = '', made = '', last_error = '', last_run = '' WHERE id = ?",
                      (link[1], gone[0]))
            c.commit()
            return gone[0]
        cur = c.execute("INSERT INTO request_lists (owner, provider, ref, added, opts, name) VALUES (?,?,?,?,?,?)",
                        (who, "silo", link[1], now(), o, clean_name(name)))
        c.commit()
        return cur.lastrowid


def reauth(who, rid):
    """Allow again: the new plex.tv key of the same account replaces the refused one."""
    from .plexwl import WatchlistError, take
    row = get(rid, who)
    if not row or row["provider"] != "plex":
        raise LookupError("List not found")
    try:
        acc_id, acc = take(who)
    except WatchlistError as e:
        raise ValueError(str(e)) from None
    with db() as c:
        c.execute("UPDATE request_lists SET ref = ?, account = ?, last_error = '', last_run = '' WHERE id = ?", (acc_id, acc[:100], rid))
        c.commit()
    return get(rid, who)


def edit(who, rid, text=None, opts=None, name=None):
    """The owner changes the link (the first look starts again) and, for an admin's list, where it adds. Returns
    (row, changed): saving the same thing again changes nothing and tells nobody."""
    row = get(rid, who)
    if not row:
        raise LookupError("List not found")
    ref = row["ref"]
    if text is not None and row["provider"] not in WATCHLISTS:   # a watchlist has no link: only its name and where it adds
        ref = parse_ref(row["provider"], text)
        if not ref:
            raise ValueError("That does not look like a %s link or name" % PROVIDERS[row["provider"]])
    new_opts = clean_opts(opts) if opts is not None and _is_admin(who) else row["opts"]
    changed_ref, changed_opts = ref != row["ref"], new_opts != row["opts"]
    new_name = clean_name(name) if name is not None else row["name"]
    changed_name = new_name != row["name"]
    if not changed_ref and not changed_opts and not changed_name:
        return row, False
    with db() as c:
        if changed_ref and c.execute("SELECT 1 FROM request_lists WHERE owner = ? AND provider = ? AND ref = ? AND id != ?",
                                     (who, row["provider"], ref, rid)).fetchone():
            raise ValueError("This list is already linked")
        if changed_ref:
            c.execute("UPDATE request_lists SET ref = ?, seen = '', last_error = '', last_new = 0, last_run = '' WHERE id = ?", (ref, rid))
        if changed_opts:
            c.execute("UPDATE request_lists SET opts = ? WHERE id = ?", (json.dumps(new_opts) if new_opts else "", rid))
        if changed_name:   # only a label: nobody is told
            c.execute("UPDATE request_lists SET name = ? WHERE id = ?", (new_name, rid))
        c.commit()
    row = get(rid, who)
    if row["suspended"] and changed_ref:
        _tell_admin(row, "%s changed a list you suspended" % row["owner"], "%s · now %s" % (label(row), row["ref"]), "edit")
    return row, True


def remove(who, rid):
    """The owner removes a list. A suspended one stays hidden (linking it again brings the suspension back)."""
    row = get(rid, who)
    if not row:
        return False
    with db() as c:
        if row["suspended"]:
            c.execute("UPDATE request_lists SET deleted = 1 WHERE id = ?", (rid,))
        else:
            c.execute("DELETE FROM request_lists WHERE id = ?", (rid,))
        c.commit()
    if row["provider"] == "plex":   # 0.8.8: the plex.tv key goes with the watchlist (0.8.15: unless kept in My servers)
        from .plexwl import list_removed
        list_removed(who)
    return True


def suspend(by, rid, on, reason=""):
    """An admin suspends (or resumes) another user's list. Returns the row, or None when not found / an admin's own."""
    from . import reqs
    row = get(rid)
    if not row or _is_admin(row["owner"]):
        return None
    reason = " ".join(str(reason or "").split())[:MAX_TEXT]
    with db() as c:
        if on:
            c.execute("UPDATE request_lists SET suspended = ?, suspended_by = ?, suspend_reason = ?, reply = '', reply_at = '' WHERE id = ?",
                      (now(), by, reason, rid))
        else:
            c.execute("UPDATE request_lists SET suspended = '', suspended_by = '', suspend_reason = '', reply = '', reply_at = '' WHERE id = ?", (rid,))
        c.commit()
    row = get(rid)
    if on:
        reqs._notify(row["owner"], "request", "%s suspended your list %s" % (by, label(row)),
                     reason or "It makes no requests until an admin resumes it.", "#/discover/requests/lists", "list-sus:%d:%s" % (rid, row["suspended"]))
    else:
        reqs._notify(row["owner"], "request", "Your list %s is back" % label(row), "%s resumed it." % by, "#/discover/requests/lists",
                     "list-on:%d:%s" % (rid, now()))
    return row


def reply(who, rid, text):
    """The owner answers the admin who suspended a list."""
    row = get(rid, who)
    if not row:
        raise LookupError("List not found")
    if not row["suspended"]:
        raise ValueError("This list is not suspended")
    text = " ".join(str(text or "").split())[:MAX_TEXT]
    if not text:
        raise ValueError("Write something first")
    with db() as c:
        c.execute("UPDATE request_lists SET reply = ?, reply_at = ? WHERE id = ?", (text, now(), rid))
        c.commit()
    row = get(rid, who)
    _tell_admin(row, "%s replied about a suspended list" % row["owner"], "%s: %s" % (label(row), text), "reply")
    return row


def _tell_admin(row, title, body, what):
    """A notice to the admin who suspended the list (every admin when that one is gone)."""
    from . import reqs
    from .db import db as _db
    with _db() as c:
        admins = [u for (u,) in c.execute("SELECT username FROM users WHERE role = 'admin'").fetchall()]
    to = [a for a in admins if a.lower() == (row["suspended_by"] or "").lower()] or admins
    for a in to:
        reqs._notify(a, "request", title, body, "#/settings/users", "list-%s:%d:%s" % (what, row["id"], now()))


def forget_user(who):
    with db() as c:
        c.execute("DELETE FROM request_lists WHERE owner = ?", (who,))
        c.commit()


# ---------------------------------------------------------------- reading a list
def _json(req, max_bytes=8 * 1024 * 1024):
    with urlopen(req, timeout=30, max_bytes=max_bytes) as r:
        return json.loads(r.read(max_bytes) or b"null")


def _digits(v):
    v = str(v if v is not None else "")
    return int(v) if v.isdigit() and 0 < len(v) <= 10 else None


class _Private(Exception):
    pass


PRIVATE = "This list is not public in MDBList: only public lists can be linked here"


def _mdblist_public(ref):
    """The key is the admin's: MDBList gives it the private lists of that account too, and those are not for the others."""
    from . import mdblist
    user, name = ref.split("/", 1)
    if user.lower() in ("user", "external", "watchlist"):   # not somebody's list: what the account of the key has there
        raise _Private()
    if user.lower() == "official":
        return
    d = _json(urllib.request.Request("%s/lists/%s/%s?%s" % (mdblist.API, urllib.parse.quote(user), urllib.parse.quote(name),
                                                          urllib.parse.urlencode({"apikey": mdblist.key()})),
                                     headers={"Accept": "application/json", "User-Agent": "Reviewarr"}))
    rows = [x for x in (d if isinstance(d, list) else [d]) if isinstance(x, dict)]
    if not rows or any(x.get("private") is not False for x in rows):
        raise _Private()


def _mdblist(ref):
    from . import mdblist
    user, name = ref.split("/", 1)
    url = "%s/lists/%s/%s/items?%s" % (mdblist.API, urllib.parse.quote(user), urllib.parse.quote(name),
                                       urllib.parse.urlencode({"apikey": mdblist.key(), "limit": MAX_ITEMS}))
    d = _json(urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Reviewarr"}))
    rows = []
    if isinstance(d, dict):   # {"movies": [...], "shows": [...]} (or one "items" list with a media type)
        for k, kind in (("movies", "movie"), ("shows", "show")):
            rows += [(kind, x) for x in d.get(k) or [] if isinstance(x, dict)]
        rows += [(None, x) for x in d.get("items") or [] if isinstance(x, dict)]
    elif isinstance(d, list):
        rows = [(None, x) for x in d if isinstance(x, dict)]
    out = []
    for kind, x in rows:
        mt = str(x.get("mediatype") or x.get("type") or "").lower()
        kind = kind or ("movie" if mt == "movie" else "show" if mt in ("show", "tv") else None)
        ids = x.get("ids") if isinstance(x.get("ids"), dict) else {}
        tid = _digits(x.get("tmdb_id") or ids.get("tmdb") or (x.get("id") if mt else None))
        if kind and tid:
            out.append((kind, tid))
    return out


def _tmdb(ref):
    from . import tmdb
    out = []
    for page in range(1, 11):
        d = tmdb.tmdb_get("/list/%s" % int(ref), page=page)
        items = d.get("items") if isinstance(d, dict) else None
        for x in items or []:
            if not isinstance(x, dict):
                continue
            mt, tid = x.get("media_type"), _digits(x.get("id"))
            if tid and mt in ("movie", "tv"):
                out.append(("movie" if mt == "movie" else "show", tid))
        if not items or page >= int((d or {}).get("total_pages") or 1) or len(out) >= MAX_ITEMS:
            break
    return out


def _anilist(ref):
    from . import mal
    gql = ("query ($u: String) { MediaListCollection(userName: $u, type: ANIME, status: PLANNING) "
           "{ lists { entries { media { idMal } } } } }")
    d = mal.anilist(gql, {"u": ref}, max_bytes=4 * 1024 * 1024)
    out = []
    for lst in ((d.get("MediaListCollection") or {}).get("lists") or []):
        for e in (lst or {}).get("entries") or []:
            mid = _digits(((e or {}).get("media") or {}).get("idMal"))
            if mid:
                out.append(("anime", mid))
    return out


def _mal(ref):
    from . import mal
    d = mal._api("/users/%s/animelist" % urllib.parse.quote(ref), status="plan_to_watch", limit=1000, fields="id")
    return [("anime", _digits((x.get("node") or {}).get("id"))) for x in (d or {}).get("data") or []
            if isinstance(x, dict) and _digits((x.get("node") or {}).get("id"))]


def _trakt(ref):
    user, slug = ref.split("/", 1)
    base = "%s/users/%s/%s" % (TRAKT_API, urllib.parse.quote(user), "watchlist" if slug == "watchlist" else "lists/%s/items" % urllib.parse.quote(slug))
    out = []
    for page in range(1, 9):   # 250 a page, at most MAX_ITEMS
        d = _json(urllib.request.Request("%s/movie,show?%s" % (base, urllib.parse.urlencode({"page": page, "limit": 250})), headers=trakt_headers()))
        rows = d if isinstance(d, list) else []
        for x in rows:
            if not isinstance(x, dict) or x.get("type") not in ("movie", "show"):
                continue
            ids = ((x.get(x["type"]) or {}).get("ids") or {}) if isinstance(x.get(x["type"]), dict) else {}
            tid = _digits(ids.get("tmdb") if isinstance(ids, dict) else None)
            if tid:
                out.append((x["type"], tid))
        if len(rows) < 250 or len(out) >= MAX_ITEMS:
            break
    return out


READERS = {"mdblist": _mdblist, "trakt": _trakt, "tmdb": _tmdb, "anilist": _anilist, "mal": _mal}


def read(provider, ref):
    """[(kind, id)]: movie / show = TMDB id, anime = MyAnimeList id."""
    out, seen = [], set()
    for k in READERS[provider](ref):
        if k not in seen:
            seen.add(k)
            out.append(k)
    return out[:MAX_ITEMS]


def _key(kind, ext):
    return "tmdb:movie:%d" % ext if kind == "movie" else "tmdb:tv:%d" % ext if kind == "show" else "mal:%d" % ext


# ---------------------------------------------------------------- once a day
def run(row, force=False):
    """Reads one list; new titles become requests (an admin's list: added straight to Radarr / Sonarr).
    Returns how many titles it requested or added."""
    from . import reqs
    from .routes import outside_item
    if row.get("deleted"):
        return 0
    p = reqs.perms(row["owner"])
    stop = ("Suspended by %s" % (row["suspended_by"] or "an admin")) if row["suspended"] else \
        "Requests paused" if p["paused"] else "" if p["admin"] or p.get("lists") else "Not allowed for this user"
    if stop:   # looked at again tomorrow; what is new waits (seen unchanged)
        _save(row["id"], row["seen"], error=stop, new=0)
        return 0
    complete, idmap = True, None
    try:
        if row["provider"] == "plex":
            complete, items, idmap = _plex_read(row)
        elif row["provider"] == "silo":
            complete, items = _silo_read(row)
        else:
            if row["provider"] == "mdblist" and not p["admin"]:
                _mdblist_public(row["ref"])
            items = read(row["provider"], row["ref"])
    except _PlexGone:
        _save(row["id"], row["seen"], error=PLEX_GONE, new=0)
        return 0
    except _Private:
        _save(row["id"], row["seen"], error=PRIVATE, new=0)
        return 0
    except _SiloGone:
        _save(row["id"], row["seen"], error=SILO_GONE, new=0)
        return 0
    except Exception as e:  # noqa: BLE001
        if row["provider"] == "silo" and getattr(e, "code", None) == 409:
            from .silo import REQUESTS_OFF
            _save(row["id"], row["seen"], error=REQUESTS_OFF, new=row["last_new"])
            return 0
        _save(row["id"], row["seen"], error=safe_error(e, PROVIDERS.get(row["provider"], "") + ": "), new=row["last_new"])
        return 0
    if idmap is not None:
        _save_json(row["id"], "idmap", idmap)
    keys = ["%s:%d" % k for k in items]
    if row["seen"] is None:   # the first look: only a picture
        _save(row["id"], keys[:MAX_SEEN], new=0)
        return 0
    seen = set(row["seen"])
    made_ids = dict(row["made"])
    if row["provider"] in WATCHLISTS and complete and not p["admin"]:   # taken off the watchlist: its request goes while it waits
        _withdraw(row, made_ids, seen - set(keys))
    fresh = [k for k in items if "%s:%d" % k not in seen]
    made, error, failed, recent = 0, "", set(), []
    for kind, ext in fresh[:MAX_NEW]:
        item = outside_item(_key(kind, ext))
        if not item:
            continue   # in the library already, or unknown
        try:
            if p["admin"]:
                ok = reqs.add_direct(row["owner"], item, row["opts"], source=label(row))
            else:
                r = reqs.create(row["owner"], item, None, p, source=label(row))
                ok = True
                if row["provider"] in WATCHLISTS and r and r.get("id"):
                    made_ids["%s:%d" % (kind, ext)] = r["id"]
            if ok:
                made += 1
                pp = str(item.get("poster_path") or "")
                recent.append({"key": str(item.get("key") or "")[:40], "title": str(item.get("title") or "")[:200],
                               "year": str(item.get("year") or "")[:4], "poster": pp[:300] if pp.startswith("/") else "", "at": now()})
        except reqs.Refused as e:
            if p["admin"] and e.code >= 500:
                error = str(e)   # Radarr / Sonarr did not answer: shown on the list, tried again next time
                failed.add("%s:%d" % (kind, ext))
            # otherwise: already asked, in Radarr / Sonarr, blocked, not allowed for this kind, not out yet
    # a watchlist answer cut short: what is missing is not taken as removed (it is looked at again next time)
    keep = [k for k in row["seen"] if k in set(keys) or not complete] + [k for k in keys if k not in seen and k not in failed]
    _save(row["id"], keep[-MAX_SEEN:], error=error, new=made)
    if row["provider"] in WATCHLISTS and made_ids != row["made"]:
        _save_json(row["id"], "made", {k: v for k, v in made_ids.items() if k in set(keys) or not complete})
    if recent:
        with db() as c:
            c.execute("UPDATE request_lists SET recent = ? WHERE id = ?", (json.dumps((row["recent"] + recent)[-MAX_RECENT:]), row["id"]))
            c.commit()
    return made


class _PlexGone(Exception):
    pass


def _plex_read(row):
    """(complete, [(kind, tmdb id)], idmap) of a Plex watchlist, read with its owner's plex.tv key."""
    import urllib.error
    from . import plex
    token = _plex_key(row["owner"])
    if not token:
        raise _PlexGone()
    try:
        complete, rows = plex.watchlist(token, row["idmap"])
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise _PlexGone() from None
        raise
    idmap = {rk: [kind, tid] for rk, kind, tid in rows}
    seen, out = set(), []
    for _rk, kind, tid in rows:
        if tid and (kind, tid) not in seen:
            seen.add((kind, tid))
            out.append((kind, tid))
    return complete, out, idmap


class _SiloGone(Exception):
    pass


def _silo_read(row):
    """(complete, [(kind, tmdb id)]) of a Silo watchlist, read with its owner's own Silo key."""
    import urllib.error
    from . import silo
    link = _silo_link(row["owner"])
    if not link:
        raise _SiloGone()
    try:
        return silo.SERVER.watchlist_titles(*link)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise _SiloGone() from None
        raise


def _withdraw(row, made_ids, gone):
    """Requests this watchlist made for titles taken off it: cancelled while still waiting, unless someone else said
    Me too (then it stays, theirs too). Approved or later: it stays."""
    from . import reqs
    for k in gone:
        rid = made_ids.pop(k, None)
        if not isinstance(rid, int):
            continue
        r = reqs.get(rid)
        if not r or r["owner"].lower() != row["owner"].lower() or r["state"] != "pending" or reqs.votes(rid):
            continue
        try:
            reqs.cancel(row["owner"], rid)
        except reqs.Refused:
            pass


def _save_json(rid, col, value):
    if col not in ("idmap", "made"):
        raise ValueError(col)
    with db() as c:
        c.execute("UPDATE request_lists SET %s = ? WHERE id = ?" % col, (json.dumps(value) if value else "", rid))  # nosec B608 (fixed names)
        c.commit()


def _save(rid, seen, error="", new=0):
    with db() as c:
        c.execute("UPDATE request_lists SET seen = ?, last_run = ?, last_error = ?, last_new = ? WHERE id = ?",
                  (json.dumps(seen) if seen is not None else "", now(), str(error or "")[:300], int(new or 0), rid))
        c.commit()


def tick():
    """From the scheduler (every 20 s): at most one list a time, each once a day (a Plex watchlist every 15 minutes)."""
    if not _lock.acquire(blocking=False):
        return
    try:
        t = time.time()
        for row in lists_of():
            due = t - (EVERY_PLEX if row["provider"] in WATCHLISTS else EVERY)
            last = row["last_run"]
            try:
                from datetime import datetime
                stale = not last or datetime.fromisoformat(last).timestamp() < due
            except ValueError:
                stale = True
            if stale:
                run(row)
                return
    except Exception:  # noqa: BLE001
        pass
    finally:
        _lock.release()
