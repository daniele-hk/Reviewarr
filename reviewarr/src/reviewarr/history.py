"""0.8.13: Settings › Viewing history.

- The History list: every play counted in Stats, newest first, a page at a time. Each user sees only their own plays
  (tautulli.tautulli_user decides whose: the same rule as Stats); admins may pick a person or everybody.
- Import (admins): the plays of Tracearr or Tautulli that Reviewarr already keeps (its last sync) are copied into
  Reviewarr's own history for the Reviewarr users the admin picks, under 'rv:<username>', so that the other app can be
  switched off without losing anything. No request goes to Tracearr or Tautulli. Copies are marked (column
  'imported') so the import can be run again (only new plays) or undone. A play Reviewarr recorded itself is not
  copied (it already counts)."""
import hashlib
import re
from contextlib import closing

from .tautulli import hdb, reset_counts, user_filter
from .util import now

PAGE = 25
NOISE = 120   # seconds: a play not finished and shorter than this (started, then stopped at once) is left out
SERVERS = {"plex": "Plex", "jellyfin": "Jellyfin", "emby": "Emby", "silo": "Silo"}
KINDS = {"movie": "movie", "episode": "episode"}
SORTS = {"date": "started", "duration": "duration"}
BIT = 1 << 62   # imported copies: their own range of row ids (Reviewarr's own plays: playlog.BIT = 1 << 61)


def _names():
    """{history user id: display name} from the people Tracearr and Tautulli gave, and the Reviewarr users."""
    from .settings import load_settings
    s = load_settings()
    out = {}
    for src in ("tautulli", "tracearr"):
        for u in s[src].get("users") or []:
            if isinstance(u, dict) and u.get("id"):
                out[str(u["id"])] = str(u.get("name") or u["id"])[:80]
    from .playlog import account_names
    out.update(account_names())
    return out


def rows(uid, server="", kind="", state="", page=1, sort="date", desc=True, find=""):
    """({rows, total, page, pages}) of the plays counted in Stats for the users in uid (tautulli.user_filter); find: part
    of the title of a movie, a show or an episode."""
    from .library import lib
    where, args = user_filter(uid)
    if server in SERVERS:
        where += " AND server_type = ?"
        args.append(server)
    if kind in KINDS:
        where += " AND media_type = ?"
        args.append(KINDS[kind])
    find = str(find or "").strip()[:80]
    if find:
        like = "%" + re.sub(r"([\\%_])", r"\\\1", find) + "%"
        where += " AND (title LIKE ? ESCAPE '\\' OR show_title LIKE ? ESCAPE '\\')"
        args += [like, like]
    if state == "watched":
        where += " AND watched = 1"
    elif state == "abandoned":
        where += " AND watched = 0"
    order = "%s %s" % (SORTS.get(sort, "started"), "DESC" if desc else "ASC")
    page = max(1, min(int(page or 1), 100000))
    base = "FROM plays WHERE dup = 0 AND (watched = 1 OR duration >= ?)" + where   # a start stopped at once is no play
    args = [NOISE] + args
    with closing(hdb()) as c:
        total = c.execute("SELECT COUNT(*) " + base, args).fetchone()[0]  # nosec B608 (fixed clauses, placeholders)
        got = c.execute("SELECT user_id, user, media_type, rating_key, title, show_title, year, started, duration, percent, "  # nosec B608
                        "watched, device, platform, player, server_type, server, decision, resolution, src_res, vcodec, scodec, est, COALESCE(real, duration) " + base +
                        " ORDER BY " + order + " LIMIT ? OFFSET ?", args + [PAGE, (page - 1) * PAGE]).fetchall()
    names, items, own = _names(), lib.get("items") or {}, owners()   # a Reviewarr user has one name, whatever the account
    out = []
    for (u, uname, mt, rk, title, show, year, started, dur, pct, w, device, platform, player, st, srv, decision, res, src, vc, sc, est, real) in got:
        it = items.get(rk or "") or {}
        who = own.get(u) or names.get(u) or uname or (u.split(":", 1)[1].split("/")[0] if u and ":" in u else u) or ""
        out.append({"user": who[:80], "kind": mt, "key": it.get("key") or "",
                    "title": (show or it.get("show_title") or title) if mt == "episode" else (title or it.get("title") or ""),
                    "episode": title if mt == "episode" else "", "season_n": it.get("season"), "episode_n": it.get("episode"),
                    "year": year or "", "started": started or 0, "duration": dur or 0, "percent": pct or 0, "watched": bool(w),
                    "player": player or device or "", "platform": platform or "", "server": SERVERS.get(st or "", srv or ""),
                    "decision": decision or "", "resolution": res or "", "src_res": src or "", "vcodec": vc or "", "scodec": sc or "",
                    "mark": bool(est), "counts": real or 0})   # mark: from the server's own history, which only says it was watched
    return {"rows": out, "total": total, "page": page, "pages": max(1, -(-total // PAGE))}


# ---------------------------------------------------------------- import from Tracearr / Tautulli
def _source():
    from .tautulli import history_source
    return history_source() or ""


def _users():
    from .auth import users_list
    return users_list()


def preview():
    """What an import would copy: the people of the source with their plays, each matched to a Reviewarr user (their
    link in Settings › Users, else the same name; everyone to the only user when there is one), the plays Reviewarr
    already has, the oldest play, and what was imported before."""
    src = _source()
    if not src:
        return {"source": "", "people": []}
    users = _users()
    names = _names()
    by_link = {(u.get("tracearr_user" if src == "tracearr" else "tautulli_user") or ""): u["username"] for u in users}
    by_name = {u["username"].lower(): u["username"] for u in users}
    with closing(hdb()) as c:
        people = c.execute("SELECT user_id, MAX(user), COUNT(*), MIN(started) FROM plays WHERE source = ? AND user_id != '' "
                           "GROUP BY user_id ORDER BY 3 DESC", (src,)).fetchall()
        done = c.execute("SELECT COUNT(*) FROM plays WHERE imported = ?", (src,)).fetchone()[0]
    out = []
    for uid, uname, n, first in people:
        name = names.get(uid) or uname or uid
        match = by_link.get(uid) or by_name.get(str(name).lower()) or (users[0]["username"] if len(users) == 1 else "")
        out.append({"id": uid, "name": str(name)[:80], "plays": n, "first": first or 0, "user": match})
    return {"source": src, "people": out, "users": [u["username"] for u in users], "imported": done,
            "new": _pending(src, {p["id"]: "rv:" + p["user"].lower() for p in out if p["user"]}) if done else 0}


def _rid(src, row_id):
    return BIT | int(hashlib.sha256(("import:%s:%s" % (src, row_id)).encode()).hexdigest()[:15], 16)


def persons():
    """0.9.8: fn(history id) -> the Reviewarr user it belongs to (lower case), '' when nobody knows."""
    try:
        own = {k: v.lower() for k, v in owners().items()}
    except Exception:  # noqa: BLE001  without the links nobody is known
        own = {}
    return lambda uid: own.get(uid or "") or (uid[3:] if (uid or "").startswith("rv:") else "")


def tell_apart(c):
    """For the queries that find the same play in two sources: rv_two(a, b) is 1 when the two ids are of two different
    people. Somebody nobody knows may be anybody: 0, as before."""
    who = persons()
    c.create_function("rv_two", 2, lambda a, b: int(bool(who(a) and who(b) and who(a) != who(b))))


SELF = ("SELECT 1 FROM plays b WHERE b.source = 'builtin' AND b.imported = '' AND b.rating_key = p.rating_key "
        "AND b.rating_key != '' AND b.started BETWEEN p.started - 900 AND p.started + 900 AND NOT rv_two(b.user_id, ?)")   # ?: whose copy it would be


def _pending(src, mapping):
    """How many plays of the people in mapping are not imported yet (and not recorded by Reviewarr itself)."""
    n = 0
    with closing(hdb()) as c:
        tell_apart(c)
        for pid in mapping:
            for (rid,) in c.execute("SELECT row_id FROM plays p WHERE source = ? AND user_id = ? AND NOT EXISTS (" + SELF + ")",  # nosec B608 (fixed)
                                    (src, pid, mapping[pid])):
                n += not c.execute("SELECT 1 FROM plays WHERE row_id = ?", (_rid(src, rid),)).fetchone()
    return n


COPY = ("user", "media_type", "rating_key", "parent_key", "grand_key", "title", "show_title", "year", "started", "duration",
        "percent", "watched", "device", "platform", "server", "server_type", "raw_key", "raw_parent", "raw_grand",
        "segments", "resolution", "player", "decision", "stopped", "src_res", "vcodec", "scodec")   # 0.8.16: the whole quality
QUALITY = ("resolution", "src_res", "vcodec", "scodec", "decision")


def run_import(mapping, by, shared=False):
    """Copy the plays of the people in mapping ({source person id: Reviewarr username}) into Reviewarr's own history.
    Returns {imported, skipped (Reviewarr had them), people}. Run again: only plays not copied yet."""
    from .playlog import SOURCE, _lock, mark_dups
    from .logs import log
    src = _source()
    if not src:
        raise ValueError("Neither Tracearr nor Tautulli is read")
    known = {u["username"].lower(): u["username"] for u in _users()}
    pairs = {str(k): known[str(v).lower()] for k, v in (mapping or {}).items()
             if isinstance(v, str) and str(v).lower() in known and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", str(k))}
    if not pairs:
        raise ValueError("Choose a Reviewarr user for at least one person")
    if not shared:
        for pid, user in pairs.items():
            not_shared(user, "tracearr_user" if src == "tracearr" else "tautulli_user", pid)
    imported = skipped = 0
    cols = ",".join(COPY)
    with _lock, closing(hdb()) as c:
        tell_apart(c)
        for pid, user in pairs.items():
            got = c.execute("SELECT row_id, EXISTS(" + SELF + "), " + cols + " FROM plays p WHERE source = ? AND user_id = ?",  # nosec B608 (fixed names)
                            ("rv:" + user.lower(), src, pid)).fetchall()
            for r in got:
                if r[1]:
                    skipped += 1
                    continue
                cur = c.execute("INSERT OR IGNORE INTO plays (row_id, user_id, source, imported, dup, " + cols + ") VALUES (?,?,?,?,0," +  # nosec B608
                                ",".join("?" * len(COPY)) + ")", (_rid(src, r[0]), "rv:" + user.lower(), SOURCE, src) + tuple(r[2:]))
                imported += cur.rowcount
                if not cur.rowcount:   # 0.8.16: a copy made before its quality was known (Tautulli asks it later) gets it now
                    q = dict(zip(COPY, r[2:]))
                    c.execute("UPDATE plays SET resolution = ?, src_res = ?, vcodec = ?, scodec = ?, decision = ? "
                              "WHERE row_id = ? AND resolution = '' AND src_res = '' AND vcodec = ''",
                              tuple(q[k] or "" for k in QUALITY) + (_rid(src, r[0]),))
        _link_people(src, pairs)
        mark_dups(c)
        c.commit()
    reset_counts()
    log("security", "Viewing history: %d plays imported from %s for %s by %s" % (
        imported, src.capitalize(), ", ".join(sorted(set(pairs.values()))), by))
    return {"imported": imported, "skipped": skipped, "people": len(pairs)}


def forget_user(username):
    """0.9.7: the plays an import copied for a user who is deleted go with them: a new user with the same name must not get them
    (the plays of the source and of the servers' accounts stay, they are nobody's)."""
    from .playlog import _lock, mark_dups
    with _lock, closing(hdb()) as c:
        n = c.execute("DELETE FROM plays WHERE user_id = ?", ("rv:" + str(username).lower(),)).rowcount
        if n:
            mark_dups(c)
        c.commit()
    if n:
        reset_counts()


def _link_people(src, pairs):
    """Each person picked is linked to their Reviewarr user in Settings › Users (for the plays that come later),
    unless that user is already linked to someone."""
    from .db import db
    col = "tracearr_user" if src == "tracearr" else "tautulli_user"
    with db() as d:
        for pid, user in pairs.items():
            d.execute("UPDATE users SET %s = ? WHERE username = ? AND (%s IS NULL OR %s = '')" % (col, col, col),  # nosec B608 (fixed names)
                      (pid, user))
        d.commit()
    from .medialinks import _cache
    _cache.clear()   # their watched marks count from now


def undo(by):
    """Take out every play an import copied (the source's own copy, if still read, stays)."""
    from .playlog import _lock, mark_dups
    from .logs import log
    with _lock, closing(hdb()) as c:
        n = c.execute("DELETE FROM plays WHERE imported != '' AND imported IS NOT NULL").rowcount
        mark_dups(c)
        c.commit()
    reset_counts()
    log("security", "Viewing history: import undone by %s (%d plays taken out)" % (by, n), "warn")
    return n


# ---------------------------------------------------------------- one person, all their accounts
def any_plays():
    """Whether any viewing was ever kept (auth.has_data: an installation without users that is not a new one)."""
    import os
    import sqlite3
    from contextlib import closing
    from .util import HISTORY_DB
    if not os.path.exists(HISTORY_DB):
        return False
    try:
        with closing(sqlite3.connect(HISTORY_DB, timeout=15)) as c:
            return bool(c.execute("SELECT EXISTS(SELECT 1 FROM plays)").fetchone()[0])
    except sqlite3.OperationalError:   # no such table yet
        return False


ACC_DDL = "CREATE TABLE IF NOT EXISTS history_accounts (account TEXT PRIMARY KEY, username TEXT NOT NULL)"


def accounts_table(c):
    c.execute(ACC_DDL)
    if "given" not in [r[1] for r in c.execute("PRAGMA table_info(history_accounts)")]:   # 0.9.8: when it was given ("" = before)
        c.execute("ALTER TABLE history_accounts ADD COLUMN given TEXT NOT NULL DEFAULT ''")


NAMES_DDL = "CREATE TABLE IF NOT EXISTS server_names (account TEXT PRIMARY KEY, name TEXT NOT NULL)"   # 0.9.7: of the imported accounts
ID_RE = re.compile(r"(?:(?:plex|jellyfin|emby|silo|rv):[A-Za-z0-9._/-]{1,140}|\d{1,20}|[0-9a-f-]{36})")


def _hdb_names():
    from .settings import load_settings
    s = load_settings()
    return {str(u.get("id")): u for u in s["tracearr"].get("users") or [] if isinstance(u, dict) and u.get("id")}


def manual_of(username=None):
    """{account: username} added by hand in Settings › Users (one user per account), or the accounts of one user."""
    from .db import db
    with db() as c:
        c.execute(ACC_DDL)
        rows = c.execute("SELECT CAST(account AS TEXT), CAST(username AS TEXT) FROM history_accounts").fetchall()
    if username is None:
        return dict(rows)
    return [a for a, u in rows if u.lower() == str(username).lower()]


def extra_ids(user):
    """The accounts of a Reviewarr user besides their links (playlog.viewer_ids): the Plex account of their Tautulli
    user (its id is the Plex account id) or of their Tracearr person, and the accounts added by hand."""
    out = []
    tid = str(user.get("tautulli_user") or "")
    if re.fullmatch(r"\d{1,20}", tid):
        out.append("plex:" + tid)
    person = _hdb_names().get(str(user.get("tracearr_user") or ""))
    if person and re.fullmatch(r"\d{1,20}", str(person.get("plex") or "")):
        out.append("plex:" + str(person["plex"]))
    out += [a for a in manual_of(user.get("username") or "") if ID_RE.fullmatch(a)]
    return list(dict.fromkeys(out))


def ids_of(user):
    """Every history id of a Reviewarr user (a user dict): their Tracearr / Tautulli person and all their accounts."""
    from .playlog import viewer_ids
    from .tautulli import history_source
    src = history_source() or "tautulli"
    linked = str(user.get("tracearr_user" if src == "tracearr" else "tautulli_user") or "")
    return [x for x in dict.fromkeys([linked] + viewer_ids(user["username"], user.get("role") == "admin")) if x]


def _labels():
    """{history id: (name, where)} for every person and account the history knows."""
    from .playlog import people
    from .tautulli import tautulli_users_raw
    out = {}
    for p in tautulli_users_raw():
        out[p["id"]] = (p["name"], "Tracearr" if re.fullmatch(r"[0-9a-f-]{36}", p["id"]) else "Tautulli")
    for p in people():
        nm, _, where = p["name"].rpartition(" (")
        out[p["id"]] = (nm or p["name"], where.rstrip(")").capitalize() if where else "")
    from .db import db
    from .playlog import account_of
    kinds = {"plex": "Plex", "jellyfin": "Jellyfin", "emby": "Emby", "silo": "Silo"}
    with db() as c:   # the accounts linked in My servers: their names (a Jellyfin id says nothing)
        c.execute(NAMES_DDL)
        for a, name in c.execute("SELECT account, name FROM server_names").fetchall():
            out.setdefault(a, (name, kinds.get(a.split(":", 1)[0], "")))
        links = c.execute("SELECT server, account, account_id FROM media_links").fetchall()
    for server, name, aid in links:
        a = account_of(server, aid or "")
        if a and name:
            out[server + ":" + a] = (str(name)[:80], kinds.get(server, server))
    return out


def owners():
    """{history id: username} of every id that belongs to a Reviewarr user."""
    from .auth import get_user
    out = {}
    for u in _users():
        full = get_user(u["username"]) or {}
        for i in ids_of(dict(full, username=u["username"])):
            out.setdefault(i, u["username"])
    return out


def picker():
    """Stats' and History's "Plays of" (admins): each Reviewarr user once (value 'u:<name>'), then the people and
    accounts of the servers that are no Reviewarr user's."""
    from .playlog import people
    from .tautulli import tautulli_users_raw
    labels, own = _labels(), owners()
    users = []
    for u in _users():
        where = sorted({labels.get(i, ("", ""))[1] for i, n in own.items() if n == u["username"] and labels.get(i)} - {""})
        users.append({"id": "u:" + u["username"], "name": u["username"] + (" · " + ", ".join(where) if where else ""), "group": "users"})
    others = [dict(p, group="others") for p in tautulli_users_raw() + people() if p["id"] not in own]
    return users + others


def accounts_view():
    """Settings › Users: {users: {username: [{id, name, where, how}]}, free: [{id, name, where, plays}]}."""
    from .auth import get_user
    labels, manual = _labels(), manual_of()
    view = {}
    for u in _users():
        full = dict(get_user(u["username"]) or {}, username=u["username"])
        rows = []
        for i in ids_of(full):
            name, where = labels.get(i, (i.split(":", 1)[-1], i.split(":", 1)[0].capitalize() if ":" in i else ""))
            if i == "plex:1":   # Plex's live sessions name the account that owns the server "1"
                name = "Server owner"
            how = "added" if manual.get(i) == u["username"] else ("linked" if i in (full.get("tracearr_user"), full.get("tautulli_user")) else "found")
            rows.append({"id": i, "name": name, "where": where, "how": how})
        view[u["username"]] = rows
    own = owners()
    from .playlog import people
    from .tautulli import tautulli_users_raw
    free = [{"id": p["id"], "name": labels.get(p["id"], (p["name"], ""))[0], "where": labels.get(p["id"], ("", ""))[1], "plays": p.get("plays") or 0}
            for p in tautulli_users_raw() + people() if p["id"] not in own]
    return {"users": view, "free": free}


class Shared(ValueError):
    """The person or account is another user's already: an admin may still say that they share it."""


def not_shared(username, column, person):
    """Raises Shared when a person of Tautulli or Tracearr (column: tautulli_user, tracearr_user) is another user's already:
    two people would see one history."""
    from .auth import get_user
    mine = {person} | set(extra_ids({column: person, "username": "-"}))
    for u in _users():
        full = get_user(u["username"])
        if full and u["username"].lower() != username.lower() and mine & (set(ids_of(full)) | {str(full.get(column) or "")}):
            raise Shared("This person's history is already %s's: both would see the same plays" % u["username"])


def set_person(username, column, person, shared=False):
    """Links a person of Tautulli or Tracearr to a user (Settings > Users); "" for nobody."""
    from .db import db
    from .medialinks import CLAIM, _cache
    if column not in ("tautulli_user", "tracearr_user"):
        raise ValueError("Invalid request")
    with CLAIM:
        if person and not shared:
            not_shared(username, column, person)
        with db() as c:
            c.execute("UPDATE users SET %s = ? WHERE username = ?" % column, (person, username))  # nosec B608 (fixed names)
            c.commit()
    _cache.clear()   # the watched marks that came with the person of before


def add_account(username, account, by):
    """Give an account to a user by hand. Refused when it is not a known history id or belongs to someone already."""
    from .auth import get_user
    from .db import db
    from .logs import log
    target = get_user(username)
    if not target or not ID_RE.fullmatch(account or ""):
        raise ValueError("Invalid request")
    from .medialinks import CLAIM
    with CLAIM:
        holder = owners().get(account)
        if holder:
            raise ValueError("This account already belongs to %s" % holder)
        if account not in _labels():
            raise ValueError("No plays for this account")
        with db() as c:
            accounts_table(c)
            c.execute("INSERT OR REPLACE INTO history_accounts (account, username, given) VALUES (?, ?, ?)", (account, target["username"], now()))
            c.commit()
        from .medialinks import _cache
        _cache.clear()
    log("security", "Viewing history: account %s given to %s by %s" % (account, target["username"], by))


def remove_account(username, account, by):
    from .db import db
    from .logs import log
    with db() as c:
        c.execute(ACC_DDL)
        n = c.execute("DELETE FROM history_accounts WHERE account = ? AND username = ? COLLATE NOCASE", (str(account), str(username))).rowcount
        if n and str(account).startswith("plex:"):   # 0.9.8: the import from the servers gave the same account there too
            pid = str(account)[5:]
            c.execute("UPDATE users SET tautulli_user = '' WHERE username = ? AND tautulli_user = ?", (str(username), pid))
            for t in [t for t, u in _hdb_names().items() if str(u.get("plex") or "") == pid]:
                c.execute("UPDATE users SET tracearr_user = '' WHERE username = ? AND tracearr_user = ?", (str(username), t))
        c.commit()
    from .medialinks import _cache
    _cache.clear()   # the watched marks that came with it
    if n:
        log("security", "Viewing history: account %s taken from %s by %s" % (account, username, by))
    return n
