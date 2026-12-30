"""0.8.7 Requests: users who are not admins ask, admins (or users allowed to manage requests) approve or
decline; only admins add straight to Radarr / Sonarr. Seerr's user permissions as a model, no quotas.

- A request is one per title for everybody (kind, ext_id): the others press Me too (a vote: it sorts Pending and
  brings a notice when the title arrives). Titles, years and ids come from the title page's own item, never from the
  browser. A show is asked whole (every season, the future ones too) or for some seasons only (only those monitored).
- Permissions: defaults for new users (settings "requests") and, per user, their own (table user_discover). Admins
  always have everything. Quality = a Radarr / Sonarr profile and root folder per user (0 / "" = the defaults).
- After approval Reviewarr adds the title (arr.py) and follows it: downloading (Radarr / Sonarr queue), arrived (the
  file is there or the library has it). The queue is read every 5 minutes, only while some request waits for files.
"""
import json
import threading
import time
from datetime import date, datetime, timedelta

from .db import db
from .util import now

DDL = """CREATE TABLE IF NOT EXISTS requests (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, ext_id INTEGER NOT NULL,
         title TEXT NOT NULL, year TEXT NOT NULL DEFAULT '', poster TEXT NOT NULL DEFAULT '', item_key TEXT NOT NULL DEFAULT '',
         app TEXT NOT NULL, arr_id INTEGER, seasons TEXT NOT NULL DEFAULT '', owner TEXT NOT NULL COLLATE NOCASE, at TEXT NOT NULL,
         state TEXT NOT NULL DEFAULT 'pending', decided_by TEXT NOT NULL DEFAULT '', decided_at TEXT NOT NULL DEFAULT '',
         reason TEXT NOT NULL DEFAULT '', profile INTEGER NOT NULL DEFAULT 0, root TEXT NOT NULL DEFAULT '',
         size INTEGER NOT NULL DEFAULT 0, arrived_at TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '', auto INTEGER NOT NULL DEFAULT 0,
         source TEXT NOT NULL DEFAULT '', in_lib_at TEXT NOT NULL DEFAULT '', perm TEXT NOT NULL DEFAULT '', adding TEXT NOT NULL DEFAULT '')"""
DDL_VOTES = """CREATE TABLE IF NOT EXISTS request_votes (req_id INTEGER NOT NULL, owner TEXT NOT NULL COLLATE NOCASE, at TEXT NOT NULL,
               PRIMARY KEY (req_id, owner))"""
DDL_USER = """CREATE TABLE IF NOT EXISTS user_discover (owner TEXT PRIMARY KEY COLLATE NOCASE, data TEXT NOT NULL)"""

KINDS = ("movie", "show", "anime")
ACTIVE = ("pending", "approved")          # a title asked and not finished: nobody asks it again
STATES = ("pending", "approved", "available", "declined", "failed", "removed")   # 0.8.9: removed by Library care
PERMS = ("request", "movie", "show", "anime", "released_only", "auto_movie", "auto_show", "manage", "see_others", "issues", "lists")
DEFAULT_PERMS = {"request": True, "movie": True, "show": True, "anime": True, "released_only": False, "auto_movie": False,
                 "auto_show": False, "manage": False, "see_others": True, "issues": True,
                 "lists": False}
QUALITY_KINDS = ("movie", "show", "anime")
MAX_REASON = 300
MAX_OPEN_PER_USER = 500                   # no quota, only a ceiling against a script
POLL_EVERY = 300

_progress = {}                            # request id -> {"pct": int, "left": "about 20 min"} from the queue
_poll = {"at": 0.0}
_poll_lock = threading.Lock()


# ---------------------------------------------------------------- permissions
def _settings():
    from .settings import load_settings
    return load_settings()


def defaults():
    d = dict(DEFAULT_PERMS)
    d.update({k: bool(v) for k, v in (_settings()["requests"].get("defaults") or {}).items() if k in PERMS})
    return d


def _user_row(who):
    with db() as c:
        r = c.execute("SELECT data FROM user_discover WHERE owner = ?", (who,)).fetchone()
    try:
        return json.loads(r[0]) if r else {}
    except ValueError:
        return {}


def _save_user_row(who, data):
    with db() as c:
        c.execute("INSERT INTO user_discover (owner, data) VALUES (?, ?) ON CONFLICT(owner) DO UPDATE SET data = excluded.data",
                  (who, json.dumps(data)))
        c.commit()


def _role(who):
    with db() as c:
        r = c.execute("SELECT role FROM users WHERE username = ?", (who,)).fetchone()
    return r[0] if r else ""


def paused(row):
    """True while an admin has paused this user's requests."""
    p = str(row.get("paused") or "")
    if not p:
        return False
    if p == "forever":
        return True
    try:
        return datetime.fromisoformat(p) > datetime.now()
    except ValueError:
        return False


def perms(who, admin=None):
    """What this user may do. admin: True / False when the caller knows it (the signed-in user), None to look it up."""
    admin = (_role(who) == "admin") if admin is None else admin
    if admin:
        return dict({k: True for k in PERMS}, released_only=False, admin=True, paused=False, own=False)
    row = _user_row(who)
    own = row.get("perms")
    p = defaults()
    if isinstance(own, dict):
        p.update({k: bool(v) for k, v in own.items() if k in PERMS})
    return dict(p, admin=False, paused=paused(row), paused_until=str(row.get("paused") or ""), own=isinstance(own, dict))


def may_request(p, kind):
    return bool(p["admin"] or (p["request"] and p.get(kind) and not p["paused"]))


def may_manage(p):
    return bool(p["admin"] or p["manage"])


def quality(who, kind):
    """(profile id, root folder) for this user's requests of this kind: their own, else the defaults."""
    s = _settings()
    if kind == "movie":
        base = s["radarr_add"]
    elif kind == "anime" and (s["requests"].get("anime_profile") or s["requests"].get("anime_root")):
        base = {"profile": s["requests"].get("anime_profile") or 0, "root": s["requests"].get("anime_root") or ""}
    else:
        base = s["sonarr_add"]
    own = (_user_row(who).get("quality") or {}).get(kind) or {}
    return int(own.get("profile") or base.get("profile") or 0), str(own.get("root") or base.get("root") or "")


def set_user(who, data):
    """An admin sets a user's Discover part: perms (dict, or None = the defaults), paused ("", "forever", or days), quality."""
    row = _user_row(who)
    if "perms" in data:
        p = data["perms"]
        row["perms"] = {k: bool(p.get(k)) for k in PERMS} if isinstance(p, dict) else None
    if "paused" in data:
        v = data["paused"]
        if v in ("", None, False, 0):
            row["paused"] = ""
        elif v == "forever":
            row["paused"] = "forever"
        else:
            days = max(1, min(int(v), 3650))
            row["paused"] = (datetime.now() + timedelta(days=days)).isoformat(timespec="seconds")
    if "quality" in data and isinstance(data["quality"], dict):
        q = {}
        for k in QUALITY_KINDS:
            v = data["quality"].get(k) or {}
            prof, root = int(v.get("profile") or 0), str(v.get("root") or "")[:300]
            if prof or root:
                q[k] = {"profile": prof, "root": root}
        row["quality"] = q
    _save_user_row(who, row)
    return row


def user_rows():
    """{user: row} for Settings › Users."""
    with db() as c:
        rows = c.execute("SELECT owner, data FROM user_discover").fetchall()
    out = {}
    for o, d in rows:
        try:
            out[o.lower()] = json.loads(d)
        except ValueError:
            pass
    return out


# ---------------------------------------------------------------- what a title is
def ident(item):
    from .dschide import ident as dsc_ident
    return dsc_ident(item)


def _arr_id(item, kind):
    """(app, id) for Radarr (TMDB id) or Sonarr (TVDB id); id None when unknown (an anime known only to MAL)."""
    if kind == "movie":
        tid = str(item.get("tmdb") or "")
        return "radarr", int(tid) if tid.isdigit() else None
    tvdb = str(item.get("tvdb") or "")
    if not tvdb.isdigit() and str(item.get("tmdb") or "").isdigit():
        try:
            from . import tmdb
            tvdb = str(tmdb.tv_tvdb(str(item["tmdb"])) or "")
        except Exception:  # noqa: BLE001
            tvdb = ""
    if not tvdb.isdigit() and kind == "anime" and item.get("mal_id"):
        try:
            from . import mal
            tvdb = str((mal._ids.get("mal2tvdb") or {}).get(int(item["mal_id"])) or "")
        except Exception:  # noqa: BLE001
            tvdb = ""
    return "sonarr", int(tvdb) if tvdb.isdigit() else None


def same_title(item, kind, ext_id, app, arr_id):
    """0.9.8: every (kind, id) this title is known by. An anime has two pages, the TMDB one and one for each MyAnimeList
    season: what an admin blocked or Library care removed under one of them counts for the others."""
    out, tid = {(kind, ext_id)}, str(item.get("tmdb") or "")
    if tid.isdigit():
        out.add(("movie" if app == "radarr" else "show", int(tid)))
    try:
        from . import mal
        ids = mal.load_ids(download=False)
        if app == "sonarr" and arr_id:
            out |= {("anime", m) for m, t in (ids.get("mal2tvdb") or {}).items() if t == arr_id}
        elif app == "radarr" and item.get("imdb") and (ids.get("imdb") or {}).get(item["imdb"]):
            out.add(("anime", int(ids["imdb"][item["imdb"]])))
    except (OSError, ValueError, TypeError, AttributeError):   # no table yet: the ids of the page alone
        pass
    return out


def permission_of(item, same):
    """Which permission it needs, by what the title is and not by the page it was asked from."""
    if item.get("anime") or any(k == "anime" for k, _ in same):
        return "anime"
    return "movie" if item.get("level") == "movie" else "show"


def in_arr(app, arr_id):
    from . import arr
    if not arr_id:
        return False
    if app == "radarr":
        return arr_id in arr.radarr_tmdb_ids()
    return any(t == arr_id for t, _ in arr._series_ids())


def _seasons_of(item):
    return sorted({s["n"] for s in item.get("seasons_list") or [] if isinstance(s.get("n"), int) and s["n"] > 0})


def _released(item):
    rel = str(item.get("released") or "")[:10]
    if rel:
        return rel <= date.today().isoformat()
    y = item.get("year")
    return isinstance(y, int) and y < date.today().year


def _blocked(kind, ext_id):
    with db() as c:
        return bool(c.execute("SELECT 1 FROM discover_blocklist WHERE kind = ? AND ext_id = ?", (kind, ext_id)).fetchone())


def _blocked_any(kind, ext_id, same):
    """Whether an admin blocked the title under any of its numbers (same_title)."""
    return any(_blocked(k, i) for k, i in {(kind, ext_id)} | same)


# ---------------------------------------------------------------- rows
COLS = ("id", "kind", "ext_id", "title", "year", "poster", "item_key", "app", "arr_id", "seasons", "owner", "at", "state",
        "decided_by", "decided_at", "reason", "profile", "root", "size", "arrived_at", "error", "auto", "source", "perm", "adding")


def _row(r):
    d = dict(zip(COLS, r))
    try:
        d["seasons"] = json.loads(d["seasons"]) if d["seasons"] else []
    except ValueError:
        d["seasons"] = []
    return d


def get(rid):
    with db() as c:
        r = c.execute("SELECT %s FROM requests WHERE id = ?" % ",".join(COLS), (rid,)).fetchone()  # nosec B608 (fixed names)
    return _row(r) if r else None


def active_for(kind, ext_id):
    with db() as c:
        r = c.execute("SELECT %s FROM requests WHERE kind = ? AND ext_id = ? AND state IN ('pending','approved') ORDER BY id DESC LIMIT 1"  # nosec B608
                      % ",".join(COLS), (kind, ext_id)).fetchone()
    return _row(r) if r else None


def last_for(kind, ext_id):
    with db() as c:
        r = c.execute("SELECT %s FROM requests WHERE kind = ? AND ext_id = ? ORDER BY id DESC LIMIT 1" % ",".join(COLS),  # nosec B608
                      (kind, ext_id)).fetchone()
    return _row(r) if r else None


def votes(rid):
    with db() as c:
        return [r[0] for r in c.execute("SELECT owner FROM request_votes WHERE req_id = ? ORDER BY at", (rid,)).fetchall()]


def _admins_and_managers():
    with db() as c:
        users = c.execute("SELECT username, role FROM users").fetchall()
    return [u for u, role in users if role == "admin" or perms(u, admin=False)["manage"]]


def _notify(who, kind, title, body, link, dkey):
    from .notify import event   # 0.8.10: through the user's What to tell you (bell and channels)
    event(who, kind, title, body, link, dkey)


# ---------------------------------------------------------------- the title page
def state_for(who, item, p):
    """The Request part of a title page outside the library, or None."""
    k = ident(item)
    if not k:
        return None
    kind, ext_id = k
    app, arr_id = _arr_id(item, kind if kind != "anime" or item.get("level") != "movie" else "movie")
    r = active_for(kind, ext_id)
    target = "movie" if app == "radarr" else "show"
    out = {"kind": kind, "seasons": _seasons_of(item) if item.get("level") == "show" else [], "can": False, "state": "", "mine": False,
           "voted": False, "votes": 0, "id": None, "pct": None, "app": app, "auto": bool(p["auto_movie"] if target == "movie" else p["auto_show"]),
           "manage": may_manage(p)}
    if r:
        vs = votes(r["id"])
        st = "dl" if r["state"] == "approved" and r["id"] in _progress else r["state"]
        out.update(state=st, id=r["id"], mine=r["owner"].lower() == who.lower(), voted=who.lower() in {v.lower() for v in vs},
                   votes=len(vs), asked=r["seasons"], pct=(_progress.get(r["id"]) or {}).get("pct"))
        if p["admin"] or p["see_others"]:
            out["by"] = r["owner"]
        return out
    last = last_for(kind, ext_id)
    if last and last["state"] == "declined" and last["owner"].lower() == who.lower():
        out.update(declined=True, reason=last["reason"])
    if in_arr(app, arr_id):
        out["state"] = "in_arr"
        return out
    if p["admin"]:
        return out                      # admins add straight away (the Add button), no request
    same = same_title(item, kind, ext_id, app, arr_id)
    if _blocked_any(kind, ext_id, same):
        return out
    if may_request(p, permission_of(item, same)) and not (p["released_only"] and not _released(item)):
        out["can"] = True
    elif p["paused"]:
        out["paused"] = True
    elif p["released_only"] and not _released(item):
        out["not_out"] = True
    return out


# ---------------------------------------------------------------- actions
class Refused(Exception):
    """A plain reason for the user (HTTP 400/403/409)."""
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


def create(who, item, seasons, p, source=""):
    k = ident(item)
    if not k:
        raise Refused("Only titles outside your library can be requested", 404)
    kind, ext_id = k
    if p["admin"]:
        raise Refused("Admins add titles straight to Radarr / Sonarr", 400)
    target = "movie" if (kind == "movie" or (kind == "anime" and item.get("level") == "movie")) else "show"
    app, arr_id = _arr_id(item, kind if target == "show" else "movie")
    same = same_title(item, kind, ext_id, app, arr_id)
    if not may_request(p, permission_of(item, same)):
        raise Refused("Requests are paused for your account" if p["paused"] else "Your account cannot request this", 403)
    if p["released_only"] and not _released(item):
        raise Refused("You can request this once it is out", 403)
    if _blocked_any(kind, ext_id, same):
        raise Refused("This title cannot be requested", 403)
    if app == "radarr" and not arr_id:
        raise Refused("This movie cannot be requested (no TMDB id)", 400)
    from . import arr
    if not arr.configured(app):
        raise Refused("%s is not set up: ask an admin" % ("Radarr" if app == "radarr" else "Sonarr"), 400)
    if in_arr(app, arr_id):
        raise Refused("Already in %s" % ("Radarr" if app == "radarr" else "Sonarr"), 409)
    if active_for(kind, ext_id):
        raise Refused("Already requested: press Me too instead", 409)
    chosen = []
    if target == "show" and seasons:
        known = set(_seasons_of(item))
        try:
            chosen = sorted({int(s) for s in seasons if not isinstance(s, bool)})
        except (TypeError, ValueError):
            raise Refused("Choose the seasons again", 400) from None
        if not chosen or (known and not set(chosen) <= known) or any(s < 1 or s > 200 for s in chosen):
            raise Refused("Choose the seasons again", 400)
        if known and set(chosen) == known:
            chosen = []                 # every season = the whole show
    with db() as c:
        if c.execute("SELECT COUNT(*) FROM requests WHERE owner = ? AND state = 'pending'", (who,)).fetchone()[0] >= MAX_OPEN_PER_USER:
            raise Refused("Too many requests are waiting", 429)
        prof, root = quality(who, kind)
        poster = item.get("poster_path") or ""
        cur = c.execute("INSERT INTO requests (kind, ext_id, title, year, poster, item_key, app, arr_id, seasons, owner, at, profile, root, source, perm) "
                        "SELECT ?,?,?,?,?,?,?,?,?,?,?,?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM requests WHERE state IN ('pending','approved') AND "
                        "((kind = ? AND ext_id = ?) OR (app = ? AND arr_id = ? AND arr_id > 0))) "   # two at once, or the same series under another id
                        "AND EXISTS (SELECT 1 FROM users WHERE username = ?)",   # a list still being read when its owner was deleted
                        (kind, ext_id, str(item.get("title") or "")[:300], str(item.get("year") or "")[:4],
                         poster[:300] if poster.startswith("/") else "", str(item.get("key") or "")[:40], app, arr_id,
                         json.dumps(chosen) if chosen else "", who, now(), prof, root, str(source or "")[:60], permission_of(item, same), kind, ext_id, app, arr_id, who))
        rid = cur.lastrowid if cur.rowcount == 1 else 0
        c.commit()
    from .auth import get_user
    if not rid and not get_user(who):
        raise Refused("This account is gone", 403)
    if not rid:
        raise Refused("Already requested: press Me too instead", 409)
    auto = p["auto_movie"] if target == "movie" else p["auto_show"]
    from .care import removed_before
    gone = removed_before(kind, ext_id) or next((x for x in (removed_before(k, i) for k, i in sorted(same)) if x), None)   # 0.8.9: asked again after Library care removed it: an admin decides
    if auto and not gone:
        try:
            approve("auto", rid, auto=True)
        except Refused:
            pass                        # stays pending: an admin sees the error
    r = get(rid)
    if r["state"] == "pending":
        for a in _admins_and_managers():
            if a.lower() != who.lower():
                _notify(a, "request", "%s asks for %s" % (who, r["title"]), _what(r) + ((" · removed by Library care on %s (%s)" % (gone["at"][:10], gone["why"] or "Delete now")) if gone else ""),
                        "#/discover/requests/pending", "req-new:%d" % rid)
    return r


def add_direct(by, item, opts, source=""):
    """An admin's list: the title goes straight to Radarr / Sonarr with the list's profile, folder and Search on add
    (a request already waiting for it is approved the same way). True when it was added."""
    from . import arr
    k = ident(item)
    if not k:
        return False
    kind, ext_id = k
    target = "movie" if (kind == "movie" or (kind == "anime" and item.get("level") == "movie")) else "show"
    app, arr_id = _arr_id(item, kind if target == "show" else "movie")
    if not arr.configured(app):
        raise Refused("%s is not set up" % ("Radarr" if app == "radarr" else "Sonarr"), 400)
    if (app == "radarr" and not arr_id) or in_arr(app, arr_id):
        return False
    same = same_title(item, kind, ext_id, app, arr_id)
    if _blocked_any(kind, ext_id, same):
        return False
    q = (opts or {}).get("movie" if target == "movie" else kind) or {}
    dprof, droot = quality(by, "movie" if target == "movie" else kind)
    prof, root = int(q.get("profile") or 0) or dprof, str(q.get("root") or "") or droot
    search = (opts or {}).get("search") is not False
    r = active_for(kind, ext_id)
    if r:
        if r["state"] != "pending":
            return False
        from .care import removed_before
        if removed_before(kind, ext_id) or any(removed_before(k, i) for k, i in same):   # 0.8.13 (hardening): as create(): removed by Library care before, an admin decides
            return False
        approve(by, r["id"], prof, root)
        return True
    from .care import removed_before, removed_direct

    def deleted_here():   # 0.9.8: deleted by Library care or from its page: a list never brings it back, an admin does
        if not (removed_before(kind, ext_id) or any(removed_before(k, i) for k, i in same) or removed_direct(app, arr_id)):
            return False
        from .logs import log
        log("app", "List of %s: %s not added again, it was deleted from here" % (by, str(item.get("title") or "")[:100]), user="")
        return True
    if deleted_here():
        return False
    try:
        if app == "sonarr" and not arr_id:
            title = str(item.get("title") or "")
            found = [x for x in arr.lookup("sonarr", title) if not item.get("year") or str(x.get("year") or "") == str(item.get("year"))]
            if len(found) > 1:   # 0.8.13 (hardening): never the first of several: only the one with that very title
                found = [x for x in found if str(x.get("title") or "").casefold() == title.casefold()]
            if len(found) != 1:
                from .logs import log
                log("app", "List of %s: %s not added to Sonarr, the search by title gives %d series" % (by, title[:100], len(found)), user="")
                return False
            arr_id = int(found[0]["id"])
            if deleted_here():
                return False
        if app == "radarr":
            arr.radarr_add(arr_id, prof, root, search)
        else:
            arr.sonarr_add(arr_id, prof, root, search, anime=kind == "anime")
        from .care import note_added   # 0.8.9: Library care looks after what an admin's list added
        note_added(by, item, kind, app, arr_id, source)
    except ValueError as e:
        if "already" in str(e).lower():
            return False
        raise Refused(str(e), 400) from None
    except Exception as e:  # noqa: BLE001
        from .util import safe_error
        raise Refused(safe_error(e, ("Radarr" if app == "radarr" else "Sonarr") + ": "), 502) from None
    return True


def _what(r):
    if r["kind"] == "movie" or r["app"] == "radarr":
        return "Movie"
    return ("Anime" if r["kind"] == "anime" else "Show") + (" · seasons " + ", ".join(map(str, r["seasons"])) if r["seasons"] else " · whole series")


def cancel(who, rid):
    with _answer_lock:   # an approval that starts now finds it gone, one under way is not left without its request
        _busy(rid)
        r = get(rid)
        if not r or r["owner"].lower() != who.lower():
            raise Refused("Request not found", 404)
        if r["state"] != "pending":
            raise Refused("Only a request still waiting can be cancelled", 409)
        with db() as c:
            c.execute("DELETE FROM requests WHERE id = ?", (rid,))
            c.execute("DELETE FROM request_votes WHERE req_id = ?", (rid,))
            c.commit()


PAGE = {"movie": "tmdb:movie:%d", "show": "tmdb:tv:%d", "anime": "mal:%d"}   # the title page of a request


def may_vote(who, rid, p, page):
    """page: the title page it is pressed on. Who may not see the others' requests reaches one only from its title:
    the same 404 for a request that is not there."""
    if may_manage(p) or p["see_others"]:
        return
    r = get(rid)
    if not r or (r["owner"].lower() != who.lower() and page != PAGE[r["kind"]] % r["ext_id"]):
        raise Refused("Request not found", 404)


def vote(who, rid, on):
    r = get(rid)
    if not r or r["state"] not in ACTIVE:
        raise Refused("Request not found", 404)
    if r["owner"].lower() == who.lower():
        raise Refused("It is your own request", 400)
    with db() as c:
        if on:
            c.execute("INSERT OR IGNORE INTO request_votes (req_id, owner, at) VALUES (?,?,?)", (rid, who, now()))
        else:
            c.execute("DELETE FROM request_votes WHERE req_id = ? AND owner = ?", (rid, who))
        c.commit()
    return len(votes(rid))


def _has(app, arr_id):
    from . import arr
    try:
        return arr.has(app, arr_id)
    except Exception:  # noqa: BLE001
        return False


def _there(r, by, auto):
    """Radarr / Sonarr had the title before this request: it is answered, and the title stays the admin's own. Without
    its id there (arr_id) Library care never looks after it, so a request cannot lead to its files being deleted."""
    with db() as c:
        c.execute("UPDATE requests SET state = 'available', decided_by = ?, decided_at = ?, arr_id = 0, arrived_at = ?, error = '', reason = '', auto = ? WHERE id = ?",
                  ("" if auto else by, now(), now(), 1 if auto else 0, r["id"]))
        c.commit()
    _notify(r["owner"], "request", "Already there: %s" % r["title"], "%s had it before you asked." % ("Radarr" if r["app"] == "radarr" else "Sonarr"), _link(r), "req-ok:%d" % r["id"])
    return get(r["id"])


def _adding(rid, at):
    with db() as c:
        c.execute("UPDATE requests SET adding = ? WHERE id = ?", (at, rid))
        c.commit()


def _ours(r, arr_id):
    """Radarr / Sonarr has the title, and this request had been asking to add it: the answer got lost, and what is there is
    what it added. Only when it arrived there in those minutes: one an admin added at another time stays the admin's own."""
    from . import arr
    try:
        asked = datetime.fromisoformat(r["adding"])
        came = arr.added_at(r["app"], arr_id)
    except Exception:  # noqa: BLE001  never asked, or it does not say when
        return False
    return came is not None and -120 <= (came - asked).total_seconds() <= 300


_answer_lock = threading.Lock()
_answering = set()   # requests being added to Radarr / Sonarr right now: nobody else answers or cancels them


def _busy(rid):
    if rid in _answering:
        raise Refused("This request is being answered right now", 409)


def approve(by, rid, profile=None, root=None, auto=False):
    with _answer_lock:
        _busy(rid)
        _answering.add(rid)
    try:
        return _approve(by, rid, profile, root, auto)
    finally:
        _answering.discard(rid)


def _approve(by, rid, profile=None, root=None, auto=False):
    """Adds the title to Radarr / Sonarr with the user's quality (or the one the admin picked) and marks it approved."""
    from . import arr
    r = get(rid)
    if not r:
        raise Refused("Request not found", 404)
    if r["state"] != "pending" and not (r["state"] == "declined" and not auto):   # 0.8.7 step 3: Approve anyway
        raise Refused("This request was already answered", 409)
    prof = int(profile) if profile else r["profile"]
    rt = str(root) if root else r["root"]
    if not prof or not rt:
        dprof, droot = quality(r["owner"], r["kind"])
        prof, rt = prof or dprof, rt or droot
    arr_id = r["arr_id"]
    try:
        if r["app"] == "sonarr" and not arr_id:
            found = [x for x in arr.lookup("sonarr", r["title"]) if not r["year"] or str(x.get("year") or "") == r["year"]]
            if len(found) > 1:   # never the first of several: only the one with that very title
                found = [x for x in found if str(x.get("title") or "").casefold() == r["title"].casefold()]
            if len(found) != 1:
                raise ValueError("Sonarr could not find it by name: add it by hand, then decline the request")
            arr_id = int(found[0]["id"])
        there = arr.has(r["app"], arr_id)
        if there and not _ours(r, arr_id):
            return _there(r, by, auto)
        if not there:
            _adding(rid, now())   # before asking: the answer may get lost while the title is added all the same
        if there:   # it was: this is the answer that got lost
            pass
        elif r["app"] == "radarr":
            arr.radarr_add(arr_id, prof, rt, True)
        else:
            arr.sonarr_add(arr_id, prof, rt, True, anime=r["kind"] == "anime", seasons=r["seasons"] or None)
    except ValueError as e:
        msg = str(e)
        if "already" in msg.lower() and _has(r["app"], arr_id):
            return _there(r, by, auto)
        if type(e) is ValueError:   # a plain no: nothing was added
            _adding(rid, "")
        with db() as c:
            c.execute("UPDATE requests SET error = ? WHERE id = ?", (msg[:300], rid))
            c.commit()
        raise Refused(msg, 400) from None
    except Exception as e:  # noqa: BLE001
        from .util import safe_error
        msg = safe_error(e, ("Radarr" if r["app"] == "radarr" else "Sonarr") + ": ")
        with db() as c:
            c.execute("UPDATE requests SET error = ? WHERE id = ?", (msg[:300], rid))
            c.commit()
        raise Refused(msg, 502) from None
    with db() as c:
        c.execute("UPDATE requests SET state = 'approved', decided_by = ?, decided_at = ?, profile = ?, root = ?, arr_id = ?, error = '', reason = '', auto = ?, adding = '' "
                  "WHERE id = ?", ("" if auto else by, now(), prof, rt, arr_id, 1 if auto else 0, rid))
        c.commit()
    if not auto:
        _notify(r["owner"], "request", "Approved: %s" % r["title"], "It is on its way.", _link(r), "req-ok:%d" % rid)
    _poll["at"] = 0.0                   # look at the queue soon
    return get(rid)


def decline(by, rid, reason):
    reason = " ".join(str(reason or "").split())[:MAX_REASON]
    with _answer_lock:
        _busy(rid)
        r = get(rid)
        if not r:
            raise Refused("Request not found", 404)
        if r["state"] != "pending":
            raise Refused("This request was already answered", 409)
        with db() as c:
            c.execute("UPDATE requests SET state = 'declined', decided_by = ?, decided_at = ?, reason = ? WHERE id = ?", (by, now(), reason, rid))
            c.commit()
    _notify(r["owner"], "request", "Declined: %s" % r["title"], reason or "An admin declined it.", "#/discover/requests", "req-no:%d" % rid)
    return get(rid)


def hide_declined(who, rid):
    """The user's Hide on a declined request: gone from their list (and the title can be asked again)."""
    r = get(rid)
    if not r or r["owner"].lower() != who.lower() or r["state"] not in ("declined", "failed", "removed"):   # 0.8.9: removed too
        raise Refused("Request not found", 404)
    with db() as c:
        c.execute("DELETE FROM requests WHERE id = ?", (rid,))
        c.execute("DELETE FROM request_votes WHERE req_id = ?", (rid,))
        c.commit()


def _link(r):
    return "#/title/" + r["item_key"] if r["item_key"] else "#/discover/requests"


# ---------------------------------------------------------------- lists
SCOPES = ("mine", "pending", "all", "declined")


def listing(who, scope, p, limit=200):
    """Requests for the Requests tab. mine: the user's own; pending / all / declined: managers (all of them) or users
    who may see the others' (all and declined only, without who decided)."""
    conds, args = [], []
    if scope == "mine":
        conds.append("owner = ?"); args.append(who)
    elif scope == "pending":
        conds.append("state = 'pending'")
    elif scope == "declined":
        conds.append("state = 'declined'")
    with db() as c:
        rows = [_row(r) for r in c.execute("SELECT %s FROM requests %s ORDER BY id DESC LIMIT ?"  # nosec B608 (fixed conditions)
                                           % (",".join(COLS), ("WHERE " + " AND ".join(conds)) if conds else ""), args + [limit]).fetchall()]
        vote_rows = c.execute("SELECT req_id, owner FROM request_votes").fetchall()
    vmap = {}
    for rid, o in vote_rows:
        vmap.setdefault(rid, []).append(o)
    out = []
    manage = may_manage(p)
    for r in rows:
        vs = vmap.get(r["id"], [])
        d = {k: r[k] for k in ("id", "kind", "ext_id", "title", "year", "item_key", "app", "seasons", "at", "state", "size", "arrived_at")}
        d["poster"] = "/api/tmdb-img?p=" + r["poster"] if r["poster"] else ""
        d["what"] = _what(r)
        d["votes"] = len(vs)
        d["voted"] = who.lower() in {v.lower() for v in vs}
        d["mine"] = r["owner"].lower() == who.lower()
        d["auto"] = bool(r["auto"])
        if r["state"] == "approved" and r["id"] in _progress:
            d["state"] = "dl"
            d.update(_progress[r["id"]])
        if manage or d["mine"] or p["see_others"]:
            d["owner"] = r["owner"]
        if manage or d["mine"]:
            d.update(decided_by=r["decided_by"], reason=r["reason"], source=r["source"])   # why it was declined, whose list asked
        if manage:
            d.update(profile=r["profile"], root=r["root"], error=r["error"])
        out.append(d)
    if scope == "pending":   # most wanted first (request + Me too), then the oldest
        out.sort(key=lambda d: (-d["votes"], d["id"]))
    return out


def counts(who, p):
    """mine: waiting; active: still on the way (waiting or approved); pending: every request waiting (managers);
    badge: the number of the Requests button (managers: pending, the others: their own on the way)."""
    with db() as c:
        mine = c.execute("SELECT COUNT(*) FROM requests WHERE owner = ? AND state = 'pending'", (who,)).fetchone()[0]
        active = c.execute("SELECT COUNT(*) FROM requests WHERE owner = ? AND state IN ('pending', 'approved')", (who,)).fetchone()[0]
        pending = c.execute("SELECT COUNT(*) FROM requests WHERE state = 'pending'").fetchone()[0] if may_manage(p) else 0
    return {"mine": mine, "active": active, "pending": pending, "badge": pending if may_manage(p) else active}


def marks():
    """{(kind, ext_id): state} for the Discover posters: req (waiting), dl (downloading). Approved = Radarr / Sonarr's
    own "wait" mark, already given by discover.decorate."""
    with db() as c:
        rows = c.execute("SELECT id, kind, ext_id, state FROM requests WHERE state IN ('pending','approved')").fetchall()
    out = {}
    for rid, kind, ext_id, st in rows:
        out[(kind, ext_id)] = "req" if st == "pending" else "dl" if rid in _progress else "wait"
    return out


def declined_for(who):
    with db() as c:
        return {(k, e) for k, e in c.execute("SELECT kind, ext_id FROM requests WHERE owner = ? AND state = 'declined'", (who,)).fetchall()}


def stats(days=30):
    since = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    with db() as c:
        rows = [_row(r) for r in c.execute("SELECT %s FROM requests WHERE at >= ?" % ",".join(COLS), (since,)).fetchall()]  # nosec B608
        sized = c.execute("SELECT owner, COUNT(*), SUM(size) FROM requests WHERE state IN ('approved','available') GROUP BY owner").fetchall()
    per = {}
    for r in rows:
        u = per.setdefault(r["owner"], {"user": r["owner"], "requests": 0, "size": 0, "arrived": 0})
        u["requests"] += 1
        u["arrived"] += r["state"] == "available"
    for o, n, size in sized:
        per.setdefault(o, {"user": o, "requests": 0, "size": 0, "arrived": 0})["size"] = int(size or 0)
    waits = sorted((datetime.fromisoformat(r["decided_at"]) - datetime.fromisoformat(r["at"])).total_seconds()
                   for r in rows if r["decided_at"] and not r["auto"])
    return {"days": days, "total": len(rows), "pending": sum(r["state"] == "pending" for r in rows),
            "approved": sum(r["state"] in ("approved", "available") for r in rows), "auto": sum(bool(r["auto"]) for r in rows),
            "declined": sum(r["state"] == "declined" for r in rows), "failed": sum(r["state"] == "failed" for r in rows), "arrived": sum(r["state"] == "available" for r in rows),
            "downloading": sum(r["id"] in _progress for r in rows),
            "size": sum(u["size"] for u in per.values()), "median_wait": waits[len(waits) // 2] if waits else None,
            "kinds": {k: sum(r["kind"] == k for r in rows) for k in KINDS},
            "users": sorted(per.values(), key=lambda u: (-u["requests"], -u["size"]))}


def user_titles(user):
    """Details › a user: their requests with the size on disk."""
    with db() as c:
        rows = [_row(r) for r in c.execute("SELECT %s FROM requests WHERE owner = ? ORDER BY id DESC LIMIT 500" % ",".join(COLS),  # nosec B608
                                           (user,)).fetchall()]
    return [{"id": r["id"], "title": r["title"], "year": r["year"], "what": _what(r), "at": r["at"], "state": r["state"],
             "size": r["size"], "item_key": r["item_key"]} for r in rows]


# ---------------------------------------------------------------- following approved requests
def poll(force=False):
    """Every 5 minutes while some request is approved and not arrived: Radarr / Sonarr's queue (downloading, %), the
    files (arrived) and the size on disk. Arrived = a notice to the one who asked and to everyone who pressed Me too."""
    from . import arr
    if not _poll_lock.acquire(blocking=False):
        return
    try:
        if not force and time.time() - _poll["at"] < POLL_EVERY:
            return
        _poll["at"] = time.time()
        with db() as c:
            open_rows = [_row(r) for r in c.execute("SELECT %s FROM requests WHERE state = 'approved'" % ",".join(COLS)).fetchall()]  # nosec B608
            sized = [_row(r) for r in c.execute("SELECT %s FROM requests WHERE state = 'available' AND arrived_at >= ?" % ",".join(COLS),  # nosec B608
                                                ((datetime.now() - timedelta(days=30)).isoformat(timespec="seconds"),)).fetchall()]
        if not open_rows and not sized:
            _progress.clear()
            return
        info = {}
        for app in ("radarr", "sonarr"):
            if not arr.configured(app) or not any(r["app"] == app for r in open_rows + sized):
                continue
            try:
                info[app] = arr.request_status(app)
            except Exception:  # noqa: BLE001
                continue
        seen = set()
        for r in open_rows + sized:
            st = (info.get(r["app"]) or {}).get(r["arr_id"])
            if not st:
                continue
            seen.add(r["id"])
            arrived = st["has_file"] if r["app"] == "radarr" else _seasons_done(st, r["seasons"])
            with db() as c:
                c.execute("UPDATE requests SET size = ? WHERE id = ?", (int(st.get("size") or 0), r["id"]))
                c.commit()
            if r["state"] == "approved" and st.get("queue") and not arrived:
                _progress[r["id"]] = st["queue"]
            else:
                _progress.pop(r["id"], None)
            if r["state"] == "approved" and arrived:
                _arrived(r)
        for rid in list(_progress):
            if rid not in seen:
                _progress.pop(rid, None)
    finally:
        _poll_lock.release()


def _seasons_done(st, seasons):
    have = st.get("seasons") or {}
    wanted = seasons or [n for n in have if n > 0]
    return bool(wanted) and all(have.get(n, (0, 1))[0] >= have.get(n, (0, 1))[1] > 0 for n in wanted)


def _arrived(r):
    with db() as c:
        c.execute("UPDATE requests SET state = 'available', arrived_at = ? WHERE id = ? AND state = 'approved'", (now(), r["id"]))
        c.commit()
    for who in [r["owner"]] + votes(r["id"]):
        _notify(who, "request", "Downloaded: %s" % r["title"], "%s has it; it shows in the library at the next scan." % ("Radarr" if r["app"] == "radarr" else "Sonarr"),
                _link(r), "req-in:%d" % r["id"])


def in_library():
    """0.8.8: after a library scan, every request whose title is now in the library (Plex / Jellyfin):
    a notice "Ready to watch" to the one who asked and to everyone who said Me too, with the title's library page.
    Returns how many."""
    from . import mal
    from .care import same_title
    from .library import lib
    by_tmdb, by_mal = {}, {}
    for i in list(lib["items"].values()):
        if i["level"] in ("movie", "show") and i.get("tmdb"):
            by_tmdb.setdefault(("movie" if i["level"] == "movie" else "show", str(i["tmdb"])), i["key"])
    try:
        for k, m in mal.matches().items():
            if m.get("mal") and k in lib["items"]:
                by_mal.setdefault(int(m["mal"]), lib["items"][k].get("show_key") or k)
    except Exception:  # noqa: BLE001
        pass
    with db() as c:
        rows = [_row(r) for r in c.execute("SELECT %s FROM requests WHERE state IN ('approved', 'available') AND in_lib_at = ''" % ",".join(COLS)).fetchall()]  # nosec B608
    n = 0
    for r in rows:
        key = by_mal.get(r["ext_id"]) if r["kind"] == "anime" else by_tmdb.get((r["kind"], str(r["ext_id"])))
        if not key or (r["arr_id"] and not same_title(lib["items"].get(key), r["app"], r["arr_id"])):
            continue
        with db() as c:
            c.execute("UPDATE requests SET in_lib_at = ?, item_key = ?, state = 'available', "   # its cards now open the library page
                      "arrived_at = CASE WHEN arrived_at = '' THEN ? ELSE arrived_at END WHERE id = ?", (now(), key[:40], now(), r["id"]))
            c.commit()
        _progress.pop(r["id"], None)
        for who in [r["owner"]] + votes(r["id"]):
            _notify(who, "request", "Ready to watch: %s" % r["title"], "It is in the library now.", "#/title/" + key, "req-lib:%d" % r["id"])
        n += 1
    return n


def tick():
    try:
        poll()
    except Exception:  # noqa: BLE001
        pass


def forget_user(who):
    """A deleted user: their requests, votes and lists go (the titles already added stay in Radarr / Sonarr)."""
    from .issues import forget_user as forget_issues
    from .reqlists import forget_user as forget_lists
    forget_lists(who)
    forget_issues(who)   # 0.8.8
    from .care import forget_grants, forget_user as forget_care
    forget_care(who)     # 0.8.9: their name leaves Library care's plans; an unlock of theirs ends
    forget_grants(who)
    with db() as c:
        ids = [r[0] for r in c.execute("SELECT id FROM requests WHERE owner = ?", (who,)).fetchall()]
        for rid in ids:
            c.execute("DELETE FROM request_votes WHERE req_id = ?", (rid,))
        c.execute("DELETE FROM requests WHERE owner = ?", (who,))
        c.execute("DELETE FROM request_votes WHERE owner = ?", (who,))
        c.commit()
