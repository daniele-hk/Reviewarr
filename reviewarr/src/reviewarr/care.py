"""0.8.9 Library care: admins keep the titles that came through
Reviewarr tidy. It deletes in Radarr / Sonarr WITH the files, so everything here is careful by default.

What it looks after: the requests of the users (approved, arrived) and what an admin's lists added straight to
Radarr / Sonarr (care_added), while Radarr / Sonarr still has them. Nothing else in Radarr / Sonarr is ever touched.
Every title is kept until a rule switched on, a plan on the title (Delete after N days, Delete once watched) or a
Delete now says otherwise.

- Rules: two built in (Never started within N days, Nobody watched it in N days) and custom ones made of pieces
  (kind, who asked, days since arrival, not started, nobody watched, watched by who asked, size, rating, from a
  list), with and / or and one level of groups. A rule is off, in Preview (it only says what it would hit) or on.
  "Preview only" (on by default) keeps every rule in preview.
- Watch data: Plex / Jellyfin / Emby links of the users (medialinks.overlay) and Tautulli (every user of the Plex server).
  A title asked by a user without a link has no data: rules skip it (only Delete now). Without fresh watch data the
  daily run deletes nothing and tells the admins.
- Protected (never deleted by rules or plans, Delete now shows why): rated or reviewed by anyone, a note, a review
  being written (a draft), a show someone started and has not finished, postponed by who asked, Don't delete.
- Notice 7 days before to who asked (and who said Me too); "I'm still watching" postpones 30 days, once. On its day
  the protections are checked again; with "Ask me first" (on by default) the title waits in Leaving soon for an
  admin. More than guard_pct % of the looked-after titles (at least 5) at once: nothing goes, admins are told, the
  password is needed to go on (the same for Delete now on many titles).
- Settings and rules are locked: Edit asks for the password (reauth_problem) once and opens them for 15 minutes for
  that sign-in only; Save then asks nothing. The very first save asks for the password itself.
- Every delete: Radarr / Sonarr (arr.py, through netguard), care_history, the Event log, a notice to who asked; the
  request becomes "removed" and asking again is never approved on its own.
"""
import json
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone

from .db import db
from .logs import log
from .util import now

DDL_ADDED = """CREATE TABLE IF NOT EXISTS care_added (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, ext_id INTEGER NOT NULL,
               tmdb TEXT NOT NULL DEFAULT '', app TEXT NOT NULL, arr_id INTEGER NOT NULL, title TEXT NOT NULL, year TEXT NOT NULL DEFAULT '',
               poster TEXT NOT NULL DEFAULT '', owner TEXT NOT NULL COLLATE NOCASE, source TEXT NOT NULL DEFAULT '', at TEXT NOT NULL,
               UNIQUE (app, arr_id))"""
DDL_PLAN = """CREATE TABLE IF NOT EXISTS care_plan (ref TEXT PRIMARY KEY, mode TEXT NOT NULL DEFAULT 'keep', days INTEGER NOT NULL DEFAULT 0,
              due TEXT NOT NULL DEFAULT '', notified TEXT NOT NULL DEFAULT '', why TEXT NOT NULL DEFAULT '', held TEXT NOT NULL DEFAULT '',
              postponed_by TEXT NOT NULL DEFAULT '', set_by TEXT NOT NULL DEFAULT '', set_at TEXT NOT NULL DEFAULT '')"""
DDL_HISTORY = """CREATE TABLE IF NOT EXISTS care_history (id INTEGER PRIMARY KEY AUTOINCREMENT, ref TEXT NOT NULL, kind TEXT NOT NULL,
                 ext_id INTEGER NOT NULL, app TEXT NOT NULL, title TEXT NOT NULL, year TEXT NOT NULL DEFAULT '', poster TEXT NOT NULL DEFAULT '',
                 owners TEXT NOT NULL DEFAULT '', seasons TEXT NOT NULL DEFAULT '', size INTEGER NOT NULL DEFAULT 0, at TEXT NOT NULL,
                 why TEXT NOT NULL DEFAULT '', by TEXT NOT NULL DEFAULT '')"""

MODES = ("keep", "spare", "after", "watched")
RULE_STATES = ("off", "preview", "on")
# 0.8.9: the rating of a rule, from any source Reviewarr knows, compared on that source's own scale (IMDb 7.5 / 10,
# Rotten Tomatoes 85 %, Letterboxd 3.75 / 5...): {name, of (the top of the scale), step (its precision)}
RATING_SOURCES = {"imdb": {"name": "IMDb", "of": 10, "step": 0.1}, "tmdb": {"name": "TMDB", "of": 100, "step": 1},
                  "trakt": {"name": "Trakt", "of": 100, "step": 1}, "letterboxd": {"name": "Letterboxd", "of": 5, "step": 0.01},
                  "tomatoes": {"name": "Rotten Tomatoes", "of": 100, "step": 1}, "popcorn": {"name": "RT Audience", "of": 100, "step": 1},
                  "metacritic": {"name": "Metacritic", "of": 100, "step": 1}, "myanimelist": {"name": "MyAnimeList", "of": 10, "step": 0.01},
                  "anilist": {"name": "AniList", "of": 100, "step": 1}}
RATING_OPS = ("lt", "le", "eq", "ge", "gt")
PIECES = ("kind", "asked_by", "arrived_over", "not_started", "nobody", "watched", "size_over", "rating", "rating_under", "from_list",
          "alerted")   # 0.8.10: who asked has open account alerts in Tracearr
NOTICE_DAYS = 7
POSTPONE_DAYS = 30
GRANT_SECONDS = 15 * 60
MAX_RULES = 30
MAX_PIECES = 12
MAX_DAYS = 3650
MIN_GUARD = 5
DEFAULT_RULES = [
    {"id": 1, "name": "Never started", "builtin": "never_started", "days": 90, "state": "preview", "after": NOTICE_DAYS, "spec": None},
    {"id": 2, "name": "Nobody watched it", "builtin": "nobody", "days": 365, "state": "preview", "after": NOTICE_DAYS, "spec": None},
]

_grants = {}                 # (username, session hash) -> time the unlock ends
_run_lock = threading.Lock()
_status_cache = {"at": 0.0, "val": None}


# ---------------------------------------------------------------- settings, the lock
def settings():
    from .settings import load_settings
    s = dict(load_settings()["care"])
    if not s.get("rules"):
        s["rules"] = [dict(r) for r in DEFAULT_RULES]
    return s


def _save(**kw):
    from .settings import update_section
    update_section("care", **kw)


def _grant_key():
    from flask import session
    from .auth import _sid_hash, current_user
    me, sid = current_user(), session.get("sid")
    return (me["username"].lower(), _sid_hash(sid)) if me and isinstance(sid, str) else None


def unlock():
    k = _grant_key()
    if k:
        _grants[k] = time.time() + GRANT_SECONDS
        for old in [g for g, t in _grants.items() if t < time.time()]:
            _grants.pop(old, None)
    return GRANT_SECONDS


def unlocked():
    """Seconds left of this sign-in's Edit (0 = locked)."""
    k = _grant_key()
    left = (_grants.get(k) or 0) - time.time() if k else 0
    return int(left) if left > 0 else 0


def lock_again():
    k = _grant_key()
    if k:
        _grants.pop(k, None)


def forget_grants(username):
    for g in [g for g in _grants if g[0] == str(username or "").lower()]:
        _grants.pop(g, None)


# ---------------------------------------------------------------- validation of what the browser sends
def _int(v, lo, hi, default=None):
    if isinstance(v, bool):
        return default
    try:
        n = int(v)
    except (TypeError, ValueError, OverflowError):
        return default
    return n if lo <= n <= hi else default


def clean_settings(b):
    """The daily run's settings from the browser, or a message."""
    hour = _int(b.get("hour"), 0, 23)
    pct = _int(b.get("guard_pct"), 1, 100)
    if hour is None or pct is None:
        return None, "Check the hour and the guard"
    return {"hour": hour, "guard_pct": pct, "preview_only": b.get("preview_only") is not False,
            "ask_first": b.get("ask_first") is not False, "guard": b.get("guard") is not False}, None


def _clean_piece(p):
    if not isinstance(p, dict) or p.get("p") not in PIECES:
        return None
    k = p["p"]
    if k == "kind":
        return {"p": k, "v": p.get("v")} if p.get("v") in ("movie", "show", "anime") else None
    if k == "asked_by":
        v = str(p.get("v") or "").strip()[:64]
        known = {u.lower(): u for u in _usernames()}   # 0.8.9: one of the users, chosen from a list
        return {"p": k, "v": known[v.lower()]} if v.lower() in known else None
    if k in ("watched", "from_list", "alerted"):
        return {"p": k}
    if k in ("rating", "rating_under"):
        src = p.get("src") or "imdb"
        if src not in RATING_SOURCES or isinstance(p.get("n"), bool):
            return None
        try:
            n = float(p.get("n"))
        except (TypeError, ValueError):
            return None
        sc = RATING_SOURCES[src]
        if k == "rating_under":            # the first builder: under N on a 0-10 scale
            n, op = n * sc["of"] / 10, "lt"
        else:
            op = p.get("op")
        if op not in RATING_OPS or not 0 <= n <= sc["of"]:
            return None
        return {"p": "rating", "src": src, "op": op, "n": round(n, 2)}
    n = _int(p.get("n"), 1, 100000 if k == "size_over" else MAX_DAYS)
    return {"p": k, "n": n} if n else None


def _joins(items, op):
    """0.8.9: an AND / OR between every two pieces. A spec saved with one "op" for all (the first builder) reads the same."""
    return [dict(it, join=it.get("join") or op) if n else {k: v for k, v in it.items() if k != "join"} for n, it in enumerate(items)]


def clean_spec(spec):
    """{"items": [piece | {"items": [piece…]}]}, every item after the first with "join": and | or (AND binds first, as
    usual: a AND b OR c = (a AND b) OR c; a group is one item). At most MAX_PIECES pieces; None when anything is wrong."""
    if not isinstance(spec, dict) or not isinstance(spec.get("items"), list) or not spec["items"] or len(spec["items"]) > MAX_PIECES:
        return None
    if spec.get("op") is not None and spec.get("op") not in ("and", "or"):
        return None
    top = _joins([it for it in spec["items"] if isinstance(it, dict)], spec.get("op") or "and")
    if len(top) != len(spec["items"]):
        return None
    items, count = [], 0
    for n, it in enumerate(top):
        join = it.get("join") if n else None
        if n and join not in ("and", "or"):
            return None
        if "items" in it:
            raw = it["items"]
            if not isinstance(raw, list) or not raw or len(raw) > MAX_PIECES or (it.get("op") is not None and it.get("op") not in ("and", "or")):
                return None
            sub = []
            for m, p in enumerate(_joins([x for x in raw if isinstance(x, dict)], it.get("op") or "and")):
                cp = _clean_piece(p)
                if not cp or (m and p.get("join") not in ("and", "or")):
                    return None
                if m:
                    cp["join"] = p["join"]
                sub.append(cp)
            if len(sub) != len(raw):
                return None
            count += len(sub)
            item = {"items": sub}
        else:
            item = _clean_piece(it)
            if not item:
                return None
            count += 1
        if n:
            item["join"] = join
        items.append(item)
    if count > MAX_PIECES:
        return None
    return {"items": items}


def clean_rule(b, rules):
    """A rule from the browser (new when no id), checked; returns (rule, None) or (None, message)."""
    rid = _int(b.get("id"), 1, 10 ** 6)
    old = next((r for r in rules if r["id"] == rid), None) if rid else None
    if rid and not old:
        return None, "Rule not found"
    state = b.get("state") if b.get("state") in RULE_STATES else "preview"
    after = _int(b.get("after"), NOTICE_DAYS, MAX_DAYS, NOTICE_DAYS)
    if old and old.get("builtin"):
        days = _int(b.get("days"), 1, MAX_DAYS)
        if not days:
            return None, "How many days?"
        return dict(old, days=days, state=state, after=after), None
    name = str(b.get("name") or "").strip()[:60]
    spec = clean_spec(b.get("spec"))
    if not name:
        return None, "Give the rule a name"
    if not spec:
        given = b.get("spec").get("items") if isinstance(b.get("spec"), dict) else None
        return None, "One of the conditions is not valid: check its user or its number" if given else "Add at least one piece"
    if not old and len(rules) >= MAX_RULES:
        return None, "Too many rules"
    new_id = rid or (max([r["id"] for r in rules] + [2]) + 1)
    return {"id": new_id, "name": name, "builtin": "", "days": 0, "state": state, "after": after, "spec": spec}, None


# ---------------------------------------------------------------- what is looked after
def note_added(by, item, kind, app, arr_id, source=""):
    """An admin's list added this title straight to Radarr / Sonarr (reqs.add_direct): Library care looks after it."""
    try:
        with db() as c:
            c.execute("INSERT OR IGNORE INTO care_added (kind, ext_id, tmdb, app, arr_id, title, year, poster, owner, source, at) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (kind, int(item["tmdb"]) if str(item.get("tmdb") or "").isdigit() else int(arr_id), str(item.get("tmdb") or "")[:12], app, int(arr_id), str(item.get("title") or "")[:300],
                       str(item.get("year") or "")[:4], str(item.get("poster_path") or "")[:300], by, str(source or "")[:60], now()))
            c.commit()
    except Exception:  # noqa: BLE001 (never in the way of the add itself)
        pass


def _arr_info():
    """care_status of Radarr and Sonarr (cached 2 minutes); an app that cannot be reached is missing (None)."""
    from . import arr
    hit = _status_cache["val"]
    if hit is not None and time.time() - _status_cache["at"] < 120:
        return hit
    out = {}
    for app in ("radarr", "sonarr"):
        if not arr.configured(app):
            continue
        try:
            out[app] = arr.care_status(app)
        except Exception:  # noqa: BLE001
            out[app] = None
    _status_cache.update(at=time.time(), val=out)
    return out


def same_title(item, app, arr_id, tmdb=None):
    """Whether a library title can be this one of Radarr (TMDB id) / Sonarr (TVDB id): no when an id both know differs.
    A MyAnimeList number is not enough: the sequel of an anime can be another series."""
    if not item:
        return False
    if app == "radarr":
        return item.get("level") == "movie" and (not item.get("tmdb") or str(item["tmdb"]) == str(arr_id))
    if item.get("level") == "movie":
        return False
    if item.get("tvdb"):
        return str(item["tvdb"]) == str(arr_id)
    return not (item.get("tmdb") and tmdb) or str(item["tmdb"]) == str(tmdb)


def _lib_maps():
    """How a title of Radarr / Sonarr is found in the library: by TMDB, TVDB and IMDb id, by MyAnimeList number."""
    from . import mal
    from .library import lib
    by_tmdb, by_mal = {}, {}
    for i in list(lib["items"].values()):
        if i["level"] in ("movie", "show"):
            kind = "movie" if i["level"] == "movie" else "show"
            for name, v in ((kind, i.get("tmdb")), (kind + ":tvdb", i.get("tvdb")), (kind + ":imdb", i.get("imdb"))):
                if v:
                    by_tmdb.setdefault((name, str(v)), i["key"])
    try:
        for k, m in mal.matches().items():
            if m.get("mal") and k in lib["items"]:
                by_mal.setdefault(int(m["mal"]), lib["items"][k].get("show_key") or k)
    except Exception:  # noqa: BLE001
        pass
    return by_tmdb, by_mal


def _find_key(app, arr_id, st, first, by_ids):
    """The library title of one in Radarr / Sonarr ("" = not found). first: keys to try before the ids."""
    from .library import lib
    kind = "movie" if app == "radarr" else "show"
    ids = [by_ids.get((kind, str(st.get("tmdb") or (arr_id if app == "radarr" else "")))), by_ids.get((kind + ":imdb", str(st.get("imdb") or "")))]
    if app == "sonarr":
        ids.insert(0, by_ids.get((kind + ":tvdb", str(arr_id))))
    return next((k for k in list(first) + ids if k and same_title(lib["items"].get(k), app, arr_id, st.get("tmdb"))), "")


def _arrived_at(st, *known):
    """When a title arrived: what Reviewarr knows, but never before it was (last) added to Radarr / Sonarr: one removed
    and added again starts over."""
    return max(next((x for x in known if x), "")[:19], (st.get("since") or "")[:19])


def _together(ents):
    """The same title asked or listed more than once is one title for every decision: "with" are the other lines (the
    ones that share a season), "everyone" who asked in any of them."""
    by = {}
    for e in ents:
        by.setdefault((e["app"], e["arr_id"]), []).append(e)
    for e in ents:
        e["with"] = [o["ref"] for o in by[(e["app"], e["arr_id"])] if o is not e and (not e["seasons"] or not o["seasons"] or set(e["seasons"]) & set(o["seasons"]))]
        names = {}
        for o in by[(e["app"], e["arr_id"])]:
            if o is e or o["ref"] in e["with"]:
                for who in o["owners"]:
                    names.setdefault(who.lower(), who)
        e["everyone"] = list(names.values())
    return ents


def _close_gone():
    """A title that is no longer in Radarr / Sonarr (removed there by hand) is not looked after any more: its request is
    closed and its plan dropped, or they would act on it the day it comes back. Not in its first day (Radarr / Sonarr may
    still be adding it), and not when most titles are missing at once (another server, an empty list)."""
    info = _arr_info()
    if not info or any(v is None for v in info.values()):
        return
    old = (datetime.now().astimezone() - timedelta(days=1)).astimezone(timezone.utc).isoformat(timespec="seconds")
    with db() as c:
        rows = [("r%d" % i, app, arr_id, at) for i, app, arr_id, at in c.execute("SELECT id, app, arr_id, COALESCE(NULLIF(decided_at, ''), at) FROM requests "
                                                                                 "WHERE state IN ('approved','available') AND arr_id > 0").fetchall()]
        rows += [("a%d" % i, app, arr_id, at) for i, app, arr_id, at in c.execute("SELECT id, app, arr_id, at FROM care_added").fetchall()]
        for app in info:
            mine = [r for r in rows if r[1] == app]
            gone = [r for r in mine if r[2] not in info[app] and str(r[3]) < old]
            if not gone or not info[app] or len(gone) > max(MIN_GUARD, len(mine) // 2):
                continue
            for ref, _app, _id, _at in gone:
                if ref[0] == "r":
                    c.execute("UPDATE requests SET state = 'removed', reason = ? WHERE id = ?", ("No longer in %s" % ("Radarr" if app == "radarr" else "Sonarr"), int(ref[1:])))
                else:
                    c.execute("DELETE FROM care_added WHERE id = ?", (int(ref[1:]),))
                c.execute("DELETE FROM care_plan WHERE ref = ?", (ref,))
            log("app", "Library care: %d title%s no longer in %s, not looked after any more" % (len(gone), "" if len(gone) == 1 else "s", "Radarr" if app == "radarr" else "Sonarr"), user="")
        c.commit()


def entities():
    """Every title Library care looks after now: [{ref, kind, app, arr_id, arr_key, seasons, title, year, poster,
    owners, source, size, arrived, key}] (key = the library title, "" when the library does not have it yet).
    None when Radarr / Sonarr cannot be read (nothing is decided then)."""
    from . import reqs
    from .library import lib
    info = _arr_info()
    if not info:
        return []                       # neither Radarr nor Sonarr is set up: nothing to look after
    if any(v is None for v in info.values()):
        return None
    _adopt_list_adds(info)
    by_tmdb, by_mal = _lib_maps()
    out = []
    with db() as c:
        rows = [reqs._row(r) for r in c.execute("SELECT %s FROM requests WHERE state IN ('approved','available')" % ",".join(reqs.COLS)).fetchall()]  # nosec B608 (fixed names)
        added = c.execute("SELECT id, kind, ext_id, tmdb, app, arr_id, title, year, poster, owner, source, at FROM care_added").fetchall()
        in_lib = {r[0]: r[1] for r in c.execute("SELECT id, in_lib_at FROM requests WHERE state IN ('approved','available')").fetchall()}
    for r in rows:
        st = (info.get(r["app"]) or {}).get(r["arr_id"])
        if not st:
            continue
        first = [r["item_key"]] if in_lib.get(r["id"]) and r["item_key"] in lib["items"] else []
        first.append(by_mal.get(r["ext_id"]) if r["kind"] == "anime" else by_tmdb.get((r["kind"], str(r["ext_id"]))))
        key = _find_key(r["app"], r["arr_id"], st, first, by_tmdb)
        out.append({"ref": "r%d" % r["id"], "kind": r["kind"], "app": r["app"], "arr_id": r["arr_id"], "arr_key": st["id"],
                    "seasons": r["seasons"], "title": r["title"], "year": r["year"], "poster": r["poster"] or st.get("poster") or "",
                    "owners": [r["owner"]] + reqs.votes(r["id"]), "source": r["source"] or "", "list": False,
                    "size": _size(st, r["seasons"]), "has_file": st["has_file"],
                    "arrived": _arrived_at(st, r["arrived_at"], st["added"], r["at"]), "since": st.get("since") or "", "key": key})
    for aid, kind, ext_id, tmdb_id, app, arr_id, title, year, poster, who, source, at in added:
        st = (info.get(app) or {}).get(arr_id)
        if not st:
            continue
        kk = "movie" if app == "radarr" else "show"
        out.append({"ref": "a%d" % aid, "kind": kind, "app": app, "arr_id": arr_id, "arr_key": st["id"], "seasons": [],
                    "title": title, "year": year, "poster": poster or st.get("poster") or "", "owners": [who] if who else [], "source": source, "list": True,
                    "size": st["size"], "has_file": st["has_file"], "arrived": _arrived_at(st, st["added"], at), "since": st.get("since") or "",
                    "key": _find_key(app, arr_id, st, [by_tmdb.get((kk, str(tmdb_id or "")))], by_tmdb)})
    return _together(out)


def _adopt_list_adds(info):
    """0.8.9: what an admin's list added before Library care existed is looked after too. The lists keep
    their last titles (request_lists.recent); one still in Radarr / Sonarr and never deleted by Library care joins
    care_added (nothing else in Radarr / Sonarr is taken). 0.9.8: looked at once: since Library care exists every add of a
    list is written down when it happens, and a title taken off and put back by hand is the admin's own."""
    s = settings()
    if s.get("adopted"):
        return
    with db() as c:
        known = c.execute("SELECT EXISTS (SELECT 1 FROM care_added) OR EXISTS (SELECT 1 FROM care_history)").fetchone()[0]
    _save(adopted=True)
    if known or s.get("setup"):   # it was in use before this version: done already
        return
    with db() as c:
        asked = c.execute("SELECT kind, ext_id, app, arr_id, item_key FROM requests").fetchall()
        rows = c.execute("SELECT l.owner, l.provider, l.name, l.recent FROM request_lists l JOIN users u ON u.username = l.owner "
                         "WHERE u.role = 'admin' AND l.deleted = 0 AND l.recent != ''").fetchall()
        gone = {(r[0], r[1]) for r in c.execute("SELECT app, ext_id FROM care_history").fetchall()}
        have = {(r[0], r[1]) for r in c.execute("SELECT app, arr_id FROM care_added").fetchall()}
    if not rows:
        return
    # only asked for, or there before it was asked: the list did not add it
    have |= {(app, arr_id) for _k, _x, app, arr_id, _key in asked} | {("radarr", x) for k, x, _a, _i, _key in asked if k == "movie"}
    asked_keys = {key for _k, _x, _a, _i, key in asked}
    from .reqlists import PROVIDERS
    sonarr_by_tmdb = {v.get("tmdb"): k for k, v in (info.get("sonarr") or {}).items() if v.get("tmdb")}
    for who, provider, name, recent in rows:
        try:
            items = json.loads(recent or "[]")
        except ValueError:
            continue
        for x in items if isinstance(items, list) else []:
            m = re.fullmatch(r"tmdb:(movie|tv):(\d{1,9})", str((x or {}).get("key") or "")) if isinstance(x, dict) else None
            if not m or x["key"] in asked_keys:
                continue
            tid = int(m.group(2))
            app, arr_id = ("radarr", tid) if m.group(1) == "movie" else ("sonarr", sonarr_by_tmdb.get(tid))
            if not arr_id or arr_id not in (info.get(app) or {}) or (app, arr_id) in have or (app, arr_id) in gone or (app, tid) in gone:
                continue
            item = {"tmdb": str(tid), "title": x.get("title") or "", "year": x.get("year") or "", "poster_path": x.get("poster") or ""}
            note_added(who, item, "movie" if app == "radarr" else "show", app, arr_id, name or PROVIDERS.get(provider, provider))
            have.add((app, arr_id))


def _size(st, seasons):
    if not seasons or not st.get("seasons"):
        return int(st.get("size") or 0)
    return sum(int((st["seasons"].get(n) or (0, 0))[0]) for n in seasons)


# ---------------------------------------------------------------- watch data and protections
def watch_ok():
    """(True, "") when Reviewarr has fresh watch data: Tautulli or Tracearr (0.8.10: every server it watches up and a
    sync in the last day), or a user's link read in the last two days."""
    from .tautulli import check_plays, plays_count
    from . import tracearr
    try:   # 0.9.8: a history that cannot be read is not a history without plays
        check_plays()
    except Exception:  # noqa: BLE001
        return False, "The viewing history could not be read"
    src = tracearr.source()
    if src:
        if src == "tracearr":
            ok, why = tracearr.servers_ok()
            if not ok:
                return False, why
        if not _source_fresh(src):   # 0.9.8: Tautulli too
            return False, "%s has not been read in the last day (Integrations › %s)" % ((_source_name(),) * 2)
        if plays_count():
            return True, ""
    limit = (datetime.now() - timedelta(days=2)).isoformat(timespec="seconds")
    with db() as c:
        fresh = c.execute("SELECT COUNT(*) FROM media_links WHERE read_at >= ? AND read_error = ''", (limit,)).fetchone()[0]
    if fresh:
        return True, ""
    return False, "No fresh watch data (Plex / Jellyfin / Emby links, Tautulli or Tracearr)"


def _source_fresh(src):
    """Tautulli / Tracearr read in the last day, without an error (no source = nothing to wait for)."""
    from . import tracearr
    from .settings import load_settings
    if not src:
        return True
    s = load_settings()[src]
    try:
        last = datetime.fromisoformat(str(s.get("last_sync") or ""))
    except ValueError:
        return False
    last = last if last.tzinfo else last.replace(tzinfo=timezone.utc)
    from . import tautulli
    whole = (s.get("rev") or 0) >= {"tautulli": tautulli.REV, "tracearr": tracearr.REV}.get(src, 0)   # else a reading of everything was cut short
    return whole and not s.get("error") and datetime.now(timezone.utc) - last < timedelta(days=1) and (src != "tracearr" or tracearr.servers_ok()[0])


class Facts:
    """Watch data and protections of the looked-after titles, read once per run / page."""

    def __init__(self):
        from . import medialinks
        from .library import FIELD, lib
        self.items = lib["items"]
        with db() as c:
            self.linked = sorted({r[0] for r in c.execute("SELECT owner FROM media_links").fetchall()}, key=str.lower)
            links = c.execute("SELECT owner, read_at, read_error, server FROM media_links").fetchall()
            self.sees = {}   # 0.9.8: user -> the servers their watch data is about (each server's own id on a title)
            for o, server in c.execute("SELECT owner, server FROM media_links").fetchall():
                self.sees.setdefault(o.lower(), set()).add(FIELD.get(server))
        # 0.9.8: whose data can say "never watched": every link of theirs read in the last two days, without an error
        limit = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(timespec="seconds")
        self.stale = {o.lower() for o, at, err, _s in links if err or str(at or "") < limit}
        self.blind = {FIELD.get(s) for _o, at, err, s in links if err or str(at or "") < limit}   # servers with such a link
        self.overlays = {}
        for u in self.linked:
            try:
                ov = medialinks.overlay(u, self.items)
            except Exception:  # noqa: BLE001
                ov = None
            if ov is not None:
                self.overlays[u.lower()] = ov
            else:
                self.stale.add(u.lower())
        self.plays_ok = True   # False: a history that could not be read never means "nobody"
        try:
            from .tautulli import check_plays, iso_ts, last_plays
            check_plays()
            self.plays = {k: iso_ts(v) for k, v in (last_plays("") or {}).items()}
        except Exception:  # noqa: BLE001
            self.plays, self.plays_ok = {}, False
        with db() as c:
            self.rated = {r[0] for r in c.execute("SELECT ref FROM reviews WHERE (body IS NOT NULL AND body != '') OR rating IS NOT NULL")}
            self.drafts = {r[0] for r in c.execute("SELECT ref FROM drafts UNION SELECT ref FROM draft_more")}
            self.noted = {r[0] for r in c.execute("SELECT ref FROM notes")}
        self.kids = {}
        for i in self.items.values():
            if i.get("show_key"):
                self.kids.setdefault(i["show_key"], []).append(i)
        # 0.8.10: the history of who asked (Tautulli or Tracearr, linked in Settings › Users) counts as much as their link
        from . import tracearr
        self.src = tracearr.source()
        col = "tracearr_user" if self.src == "tracearr" else "tautulli_user"
        from .playlog import viewer_ids   # 0.8.13: and the plays Reviewarr recorded itself, through each user's links
        with db() as c:
            rows = c.execute("SELECT username, COALESCE(%s, ''), role FROM users" % col).fetchall()  # nosec B608 (fixed column)
        self.hist_ids = {}
        self.hist_ok = _source_fresh(self.src)
        whole = {"tautulli": {"px"}, "tracearr": {"px", "jf", "em", "si"}}.get(self.src, set())
        for u, t, role in rows:
            if t and self.src and not self.hist_ok:
                self.stale.add(u.lower())
            ids = "|".join(x for x in [t if self.src else ""] + viewer_ids(u, role == "admin") if x)
            if ids:
                self.hist_ids[u.lower()] = ids
            seen = self.sees.setdefault(u.lower(), set())
            seen |= {FIELD.get(x.split(":")[0]) for x in ids.split("|") if ":" in x} | (whole if t and self.src else set())
        self.alerted = tracearr.alerted_identities()
        self._hist, self._shows = {}, None

    def _viewers(self):
        """0.9.8: {show key: {who: {season key: [episodes played, episodes finished]}}} from the whole viewing history,
        also of who has no link and no account here. who: a Reviewarr user (all their accounts together) or an account."""
        if self._shows is None:
            from contextlib import closing
            from .tautulli import hdb
            users = {}
            for u, ids in self.hist_ids.items():
                for x in ids.split("|"):
                    users.setdefault(x, []).append(u)
            out = {}
            with closing(hdb()) as c:
                for uid, rk, pk, gk, w in c.execute("SELECT user_id, rating_key, parent_key, grand_key, MAX(watched) FROM plays WHERE dup = 0 "
                                                    "AND media_type = 'episode' GROUP BY user_id, rating_key, parent_key, grand_key"):
                    it = self.items.get(rk) or {}
                    show, season = it.get("show_key") or gk, it.get("season_key") or pk
                    for who in users.get(uid) or ["account:%s" % uid]:
                        d = out.setdefault(show, {}).setdefault(who, {}).setdefault(season, [set(), set()])
                        d[0].add(rk)
                        if w:
                            d[1].add(rk)
            self._shows = out
        return self._shows

    def _halfway(self, keys):
        """Somebody played an episode of these (a show, or some of its seasons) and has not finished them. Who marked it
        all as watched on their server has finished."""
        show = (self.items.get(keys[0]) or {}).get("show_key") or keys[0]
        for who, seasons in (self._viewers().get(show) or {}).items():
            ov = self.overlays.get(who)
            if ov and all((ov.get(k) or (0,))[0] for k in keys):
                continue
            parts = [seasons] if keys == [show] else [{k: seasons[k]} for k in keys if k in seasons]
            if not any(p for p in parts):
                continue
            if keys != [show] and len(parts) < len(keys):
                return True
            for k, part in zip([show] if keys == [show] else keys, parts):
                eps = [e for e in self.kids.get(show, []) if e["level"] == "episode" and (k == show or e.get("season_key") == k)]
                total = max(len(eps), int((self.items.get(k) or {}).get("eps_total") or 0))
                if not total or len(set().union(*(d[1] for d in part.values()))) < total:
                    return True
        return False

    def _history(self, uid):
        """{"watched": keys of movies / episodes finished, "seen": every key touched} of one history user (cached)."""
        if uid not in self._hist:
            out = {"watched": set(), "seen": set(), "ok": True}
            try:
                from .tautulli import hdb, user_filter
                from contextlib import closing
                where, ids = user_filter(uid)
                with closing(hdb()) as c:
                    for rk, pk, gk, w in c.execute("SELECT rating_key, parent_key, grand_key, watched FROM plays WHERE dup = 0%s" % where, ids):  # nosec B608 (placeholders only)
                        out["seen"].update(k for k in (rk, pk, gk) if k)
                        if w and rk:
                            out["watched"].add(rk)
            except Exception:  # noqa: BLE001
                out["ok"] = False
            self._hist[uid] = out
        return self._hist[uid]

    def _hist_state(self, who, keys):
        """(state, at) from the viewing history, or None without a history link."""
        uid = self.hist_ids.get(str(who).lower())
        if not uid:
            return None
        h = self._history(uid)
        done_all = True
        for k in keys:
            it = self.items.get(k) or {}
            if it.get("level") in ("movie", "episode"):
                done_all = done_all and k in h["watched"]
                continue
            sk = it.get("show_key") or k
            eps = [e["key"] for e in self.kids.get(sk, []) if e["level"] == "episode" and (it.get("level") != "season" or e.get("season") == it.get("season"))]
            done_all = done_all and bool(eps) and all(e in h["watched"] for e in eps)
        if keys and done_all:
            return "watched", ""
        return ("started" if any(k in h["seen"] for k in keys) else "never" if h["ok"] else "no_data"), ""

    def alerts_of(self, who):
        uid = (self.hist_ids.get(str(who).lower()) or "").split("|")[0] if self.src == "tracearr" else ""   # the Tracearr person
        return self.alerted.get(uid, "") if uid else ""

    def keys_of(self, e):
        """The library keys that count for this title: the movie, the show, or only the seasons asked."""
        top = self.items.get(e["key"])
        if not top:
            return []
        if top["level"] == "show" and e["seasons"]:
            return [i["key"] for i in self.kids.get(top["key"], []) if i["level"] == "season" and i.get("season") in e["seasons"]]
        return [top["key"]]

    def person(self, who, e):
        """(state, at) of one user for this title: watched / started / never; "no_data" without a link. Old or failed
        reads can still tell that somebody watched it, never that they did not."""
        ov = self.overlays.get(str(who).lower())
        keys = self.keys_of(e)
        hist = self._hist_state(who, keys) if keys else None
        if (ov is None and hist is None) or not keys:
            return "no_data", ""
        best, at = "never", ""
        if ov is not None:
            states = [ov.get(k) for k in keys]
            at = max([s[1] or "" for s in states if s] + [""])
            if all(s and s[0] for s in states):
                best = "watched"
            elif any(s and (s[0] or s[2]) for s in states):
                best = "started"
        rank = {"no_data": 0, "never": 0, "started": 1, "watched": 2}
        if hist and rank[hist[0]] > rank[best]:
            best = hist[0]
        there = {n for k in keys for n in ("px", "jf", "em", "si") if self.items[k].get(n)}
        if best == "never" and not there & self.sees.get(str(who).lower(), set()):
            return "no_data", at   # 0.9.8: it is only on a server their watch data says nothing about
        if best == "never" and (str(who).lower() in self.stale or (hist and hist[0] == "no_data")):
            return "no_data", at
        if best == "watched" and e["seasons"] and len({self.items[k].get("season") for k in keys}) < len(set(e["seasons"])):
            best = "started"   # a season asked for is not in the library yet
        return best, at

    def last_any(self, e):
        """The last time anybody watched it ("" = never, as far as anyone knows)."""
        best = ""
        for k in self.keys_of(e):
            for ov in self.overlays.values():
                s = ov.get(k)
                if s and s[1]:
                    best = max(best, s[1])
        top = self.items.get(e["key"])
        if top and top["key"] in self.plays:
            best = max(best, self.plays[top["key"]])
        return best[:19]

    def protected(self, e, plan):
        """The reasons that keep this title from any automatic delete ([] = none)."""
        out = []
        if plan.get("mode") == "spare":
            out.append("Don't delete")
        if plan.get("postponed_by") and plan.get("due", "") > now()[:10]:
            out.append("postponed by %s" % plan["postponed_by"])
        top = self.items.get(e["key"])
        if not top:   # a review or a note on it could not be seen
            out.append("not found in the library" if e.get("has_file", True) else "not downloaded yet")   # 0.9.9
        refs = set()
        if top:
            refs.add(top.get("ref"))
            if top.get("imdb"):
                refs.add(top["imdb"])
            for k in self.kids.get(top["key"], []):
                refs.add(k.get("ref"))
        refs.discard(None)
        refs.discard("")
        if refs & (self.rated | self.drafts | self.noted):   # 0.9.8: one wording: a note and a draft are nobody else's business
            out.append("rated, reviewed or noted")
        if top and top["level"] == "show":
            for ov in self.overlays.values():
                s = [ov.get(k) for k in self.keys_of(e)]
                if any(x and x[2] for x in s) and not all(x and x[0] for x in s):
                    out.append("someone is watching it")
                    break
            else:
                try:
                    if self._halfway(self.keys_of(e) or [top["key"]]):
                        out.append("someone is watching it")
                except Exception:  # noqa: BLE001
                    out.append("the viewing history could not be read")
        return out


def _source_name():
    from .tracearr import source
    return {"tracearr": "Tracearr", "tautulli": "Tautulli"}.get(source(), "")


def _days_since(iso):
    try:
        return (date.today() - date.fromisoformat(str(iso)[:10])).days
    except ValueError:
        return 0


def _piece(p, e, f):
    k = p["p"]
    if k == "kind":
        return e["kind"] == p["v"] if p["v"] == "anime" else (e["kind"] == p["v"] if e["kind"] != "anime" else False)
    if k == "asked_by":
        return p["v"].lower() in {o.lower() for o in e["owners"]}
    if k == "from_list":
        return e["list"] or bool(e["source"])
    if k == "alerted":   # 0.8.10: any of who asked has an open account alert (read from Tracearr at the last sync)
        return any(f.alerts_of(o) for o in e["owners"])
    if k == "arrived_over":
        return _days_since(e["arrived"]) > p["n"]
    if k == "size_over":
        return e["size"] > p["n"] * 1024 ** 3
    if k in ("rating", "rating_under"):
        src = p.get("src") or "imdb"
        v = _rating(e, f, src)
        if v is None:
            return False                    # a title without that rating never matches
        n = p["n"] if k == "rating" else p["n"] * RATING_SOURCES.get(src, {"of": 10})["of"] / 10
        op = p.get("op") or "lt"
        if op == "eq":                      # equal at the precision of that source (7.5 = 7.46…7.54 on IMDb)
            return abs(v - n) < RATING_SOURCES.get(src, {"step": 0.1})["step"] / 2 + 1e-9
        return {"lt": v < n, "le": v <= n, "ge": v >= n, "gt": v > n}[op]
    people = [f.person(o, e) for o in e.get("everyone") or e["owners"]]
    if any(s == "no_data" for s, _ in people):
        return False                    # never on a guess
    if not people and k in ("watched", "not_started"):
        return False                    # nobody left who asked for it
    if k == "watched":
        return all(s == "watched" for s, _ in people)
    if k == "not_started":
        return _days_since(e["arrived"]) > p["n"] and all(s == "never" for s, _ in people)
    if k == "nobody":
        if not f.plays_ok or not f.hist_ok:
            return False                # 0.9.8: a history not read never says that nobody watched
        if any((f.items.get(x) or {}).get(n) for x in f.keys_of(e) for n in f.blind):
            return False                # nor does a link not read: whose it is may have (the admins are told: tell_links)
        last = f.last_any(e) or e["arrived"]
        return _days_since(last) > p["n"]
    return False


def _rating(e, f, src):
    """The title's rating from that source, on the source's own scale (IMDb 0-10, Rotten Tomatoes 0-100...), or None."""
    from . import mal, mdblist
    top = f.items.get(e["key"])
    if not top:
        return None
    try:
        r = mdblist.for_item(top) or {}
    except Exception:  # noqa: BLE001
        r = {}
    x = r.get("al") if src == "anilist" else (r.get("src") or {}).get(src)
    if not x and src == "myanimelist":
        try:
            d = mal.cached(mal.mal_of(top)) or {}
            x = {"v": d.get("score"), "of": 10}
        except Exception:  # noqa: BLE001
            x = None
    x = x or {}
    v, top_of = x.get("v"), RATING_SOURCES.get(src, {"of": 10})["of"]
    of = x.get("of") or mdblist.SCALE.get(src) or top_of
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v and of:   # 0 = no rating yet
        return round(float(v) * top_of / float(of), 2)
    return None


def matches(rule, e, f):
    if rule.get("builtin") == "never_started":
        return _piece({"p": "not_started", "n": rule["days"]}, e, f)
    if rule.get("builtin") == "nobody":
        return _piece({"p": "nobody", "n": rule["days"]}, e, f)
    spec = rule.get("spec") or {}

    def chain(items, op):
        """OR of AND-chains: a new chain starts at every OR."""
        chains = [[]]
        for n, it in enumerate(_joins(items, op)):
            if n and it.get("join") == "or":
                chains.append([])
            chains[-1].append(it)
        return any(ch and all(one(x) for x in ch) for ch in chains)

    def one(it):
        return chain(it["items"], it.get("op") or "and") if "items" in it else _piece(it, e, f)
    return bool(spec.get("items")) and chain(spec["items"], spec.get("op") or "and")


# ---------------------------------------------------------------- plans
def plans():
    with db() as c:
        cols = ("ref", "mode", "days", "due", "notified", "why", "held", "postponed_by", "set_by", "set_at")
        return {r[0]: dict(zip(cols, r)) for r in c.execute("SELECT %s FROM care_plan" % ",".join(cols)).fetchall()}  # nosec B608 (fixed names)


def _put_plan(ref, **kw):
    with db() as c:
        c.execute("INSERT OR IGNORE INTO care_plan (ref) VALUES (?)", (ref,))
        for k, v in kw.items():
            if k in ("mode", "days", "due", "notified", "why", "held", "postponed_by", "set_by", "set_at"):
                c.execute("UPDATE care_plan SET %s = ? WHERE ref = ?" % k, (v, ref))  # nosec B608 (fixed names)
        c.commit()


def _drop_plan(ref):
    with db() as c:
        c.execute("DELETE FROM care_plan WHERE ref = ?", (ref,))
        c.commit()


def _trigger(e, plan, f, rules):
    """(why, days of notice) when this title should now be planned for deletion, or None."""
    mode = plan.get("mode") or "keep"
    if mode == "spare":
        return None
    if mode == "after" and plan.get("days"):
        if _days_since(e["arrived"]) >= int(plan["days"]):
            return "%d days after it arrived" % int(plan["days"]), NOTICE_DAYS
        return None
    if mode == "watched":
        people = [f.person(o, e) for o in e.get("everyone") or e["owners"]]
        if people and all(s == "watched" for s, _ in people):
            return "watched by who asked", NOTICE_DAYS
        return None
    for r in rules:
        if r.get("state") == "on" and matches(r, e, f):
            return "rule: %s" % r["name"], max(NOTICE_DAYS, int(r.get("after") or NOTICE_DAYS))
    return None


def _owners_text(e):
    return ", ".join(e["owners"])


def _notify(who, title, body, link, dkey):
    from .notify import event   # 0.8.10: through the user's What to tell you (bell and channels)
    event(who, "care", title, body, link, dkey)


def tell_links():
    """Once a day: the links to the media servers not read for two days. The admins are told once for each time a link
    stops; when none of a server's links is read, the server is named instead of its users."""
    from .medialinks import NAMES
    from .notify import event
    limit = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(timespec="seconds")
    with db() as c:
        links = c.execute("SELECT owner, server, read_at, read_error, linked FROM media_links").fetchall()
    by = {}
    for o, s, at, err, linked in links:
        by.setdefault(s, []).append((o, at or "", err or "", str(at or linked or "") < limit))
    admins = _admins()
    for s, rows in by.items():
        old, name = [r for r in rows if r[3]], NAMES.get(s, s)
        if not old:
            continue
        wait = 'Until then Library care never says "nobody watched it" of a title on %s.' % name
        if len(old) == len(rows) > 1:
            told = [("links:%s:%s" % (s, max(r[1] for r in old)), "%s: no link has been read for two days" % name,
                     "Check that %s answers (Settings \u203a Integrations). %s" % (name, wait))]
        else:
            told = [("link:%s:%s:stopped:%s" % (s, o.lower(), at), "%s's link to %s has stopped working" % (o, name),
                     "It has not been read for two days%s. Ask them to link again, or remove the link in Settings \u203a Users if they no longer use it. %s"
                     % (" (%s)" % err.rstrip(".")[:150] if err else "", wait)) for o, at, err, _old in old]
        for dkey, title, body in told:
            for a in admins:
                event(a, "care", title, body, "#/settings/users", dkey, rule="admin_care")


def _admins():
    with db() as c:
        return [u for u, role in c.execute("SELECT username, role FROM users").fetchall() if role == "admin"]


def _label(e):
    if e["app"] == "sonarr" and e["seasons"]:
        return "%s · season%s %s" % (e["title"], "s" if len(e["seasons"]) > 1 else "", ", ".join(map(str, e["seasons"])))
    return e["title"]


def _fmt_day(iso):
    try:
        d = date.fromisoformat(iso[:10])
    except ValueError:
        return iso
    return "%d %s" % (d.day, d.strftime("%b"))


# ---------------------------------------------------------------- the daily run
def _local_day(iso):
    """The day of a stored time (UTC) where the server is."""
    try:
        return datetime.fromisoformat(str(iso or "")).astimezone().date().isoformat()
    except ValueError:
        return ""


def _protected(e, f, ps):
    """What keeps this title, on this line or on any other of the same title."""
    out = f.protected(e, ps.get(e["ref"]) or {})
    for ref in e.get("with") or ():
        out += [x for x in f.protected(e, ps.get(ref) or {}) if x not in out]
    return out


def tick():
    """From the scheduler loop: once a day at the admin's hour."""
    s = settings()
    t = datetime.now()
    if not s.get("setup") or t.hour != int(s.get("hour", 4)) or _local_day(s.get("last_run")) == t.date().isoformat():
        return
    _save(last_run=now())   # once a day, whatever happens below
    run()


def run(preview=False):
    """The daily run. preview=True (or Preview only): what would happen, nothing written. Returns a summary."""
    if not _run_lock.acquire(blocking=False):
        return {"busy": True}
    try:
        return _run(preview)
    finally:
        _run_lock.release()


def _run(preview):
    s = settings()
    preview = preview or bool(s.get("preview_only", True))
    today = date.today().isoformat()
    ok, why = watch_ok()
    if not preview:
        _close_gone()
    ents = entities()
    if ents is None or not ok:
        msg = why or "Radarr / Sonarr could not be read"
        if not preview:
            _save(last_result={"at": now(), "stopped": msg})
            for a in _admins():
                _notify(a, "Library care stopped: %s" % ("no watch data" if not ok else "Radarr / Sonarr"),
                        "Nothing was deleted; next try tomorrow. %s." % msg, "#/discover/requests/care", "care-stop:" + today)
        return {"stopped": msg}
    f, ps, rules = Facts(), plans(), s["rules"]
    planned, due, would, dropped, waiting = [], [], [], [], 0
    for e in ents:
        plan = ps.get(e["ref"]) or {}
        prot = _protected(e, f, ps)
        if plan.get("due"):
            if plan.get("postponed_by") and plan["due"] > today:
                continue   # "I'm still watching": its new date stands
            if prot or (plan.get("notified") and str(plan["notified"])[:19] < e["since"]):   # added again after the notice: it starts over
                if not preview:
                    _put_plan(e["ref"], due="", notified="", why="", held="")
                continue
            if plan.get("held") == "guard":
                waiting += 1   # stopped by the big batch guard: only an admin lets it go, also when fewer are left
                continue
            if plan["due"] <= today:
                # 0.8.13 (hardening): on the day, deleted only if its plan or an active rule still asks for it (the rule
                # that planned it may have been turned off or changed since); otherwise the plan is dropped, the title stays
                if _trigger(e, plan, f, rules):
                    due.append(e)
                else:
                    dropped.append(e)
            continue
        if prot:
            continue
        hit = _trigger(e, plan, f, rules)
        if hit:
            day = (date.today() + timedelta(days=hit[1])).isoformat()
            planned.append((e, hit[0], day))
        for r in rules:
            if r.get("state") == "preview" or (preview and r.get("state") == "on"):
                if matches(r, e, f):
                    would.append((r["id"], e["ref"], e["size"]))
    result = {"at": now(), "looked_after": len(ents), "planned": len(planned), "due": len(due), "deleted": 0, "held": waiting,
              "size_deleted": 0, "preview": preview, "dropped": len(dropped)}
    if preview:
        result["would"] = would
        return result
    for e in dropped:
        _put_plan(e["ref"], due="", notified="", why="", held="")
        log("app", "Library care: %s stays, no rule asks for it any more (planned for %s)" % (_label(e), (ps.get(e["ref"]) or {}).get("why") or "?"),
            user="")
    if dropped:
        for a in _admins():
            _notify(a, "Library care kept %d planned title%s" % (len(dropped), "" if len(dropped) == 1 else "s"),
                    "%s: due today, but the rule that planned %s no longer asks for it (turned off or changed). Nothing was "
                    "deleted." % (", ".join(_label(e) for e in dropped[:10]) + (" and more" if len(dropped) > 10 else ""),
                                  "it" if len(dropped) == 1 else "them"), "#/discover/requests/care", "care-kept:" + today)
    for e, reason, day in planned:
        _put_plan(e["ref"], due=day, notified=now(), why=reason, held="")
        for who in e["owners"]:
            _notify(who, "%s leaves on %s" % (_label(e), _fmt_day(day)), "Reason: %s. Still on it? In Spotlight › Leaving soon press "
                    "I'm still watching (30 more days, once)." % reason, "#/news", "care-soon:%s:%s" % (e["ref"], day))
    threshold = max(MIN_GUARD, len(ents) * int(s.get("guard_pct") or 20) // 100)
    if due and s.get("guard", True) and len(due) > threshold:
        for e in due:
            _put_plan(e["ref"], held="guard")
        result["held"] += len(due)
        for a in _admins():
            _notify(a, "Library care stopped a big batch", "%d titles (%d%% of %d) were due at once. Nothing was deleted: look at them in "
                    "Library care › Leaving soon." % (len(due), 100 * len(due) // max(1, len(ents)), len(ents)),
                    "#/discover/requests/care-soon", "care-guard:" + today)
        log("security", "Library care held %d titles due at once (guard %d%%)" % (len(due), int(s.get("guard_pct") or 20)), "warn", user="")
    elif due and s.get("ask_first", True):
        for e in due:
            _put_plan(e["ref"], held="ask")
        result["held"] += len(due)
    else:
        for e in due:
            fresh = plans()   # "Don't delete" or "I'm still watching" pressed while the run was going
            if not (fresh.get(e["ref"]) or {}).get("due") or _protected(e, f, fresh):
                continue
            s = settings()   # 0.9.8: and the settings: Preview or a rule switched off stops what is not deleted yet
            if s.get("preview_only", True):
                log("app", "Library care: back in Preview during the daily run, it stopped after %d of %d" % (result["deleted"], len(due)), user="")
                break
            if s.get("ask_first", True):
                _put_plan(e["ref"], held="ask")
                result["held"] += 1
                continue
            if not _trigger(e, fresh[e["ref"]], f, s["rules"]):
                continue
            try:
                delete(e, "daily run", (ps.get(e["ref"]) or {}).get("why") or "")
                result["deleted"] += 1
                result["size_deleted"] += e["size"]
            except Exception as ex:  # noqa: BLE001
                from .util import safe_error
                log("app", "Library care could not delete %s: %s" % (e["title"], safe_error(ex)), "warn", user="")
    _save(last_result=result)
    if result["deleted"] or result["planned"] or result["held"]:
        for a in _admins():
            _notify(a, "Library care · today", "%d deleted (%s), %d planned for the next days, %d waiting for you." % (
                result["deleted"], gb(result["size_deleted"]), result["planned"], result["held"]), "#/discover/requests/care", "care-day:" + today)
    return result


def gb(n):
    n = float(n or 0)
    return "%.0f GB" % (n / 1024 ** 3) if n < 1024 ** 4 else "%.1f TB" % (n / 1024 ** 4)


# ---------------------------------------------------------------- deleting
def delete(e, by, why, exclude=False, tell=True):
    """Deletes in Radarr / Sonarr with the files, then writes it down everywhere. Raises when Radarr / Sonarr refuses.
    exclude: also on Radarr / Sonarr's list exclusions (only a Delete now with the box ticked; a whole series only)."""
    from . import arr
    exclude = bool(exclude) and not (e["app"] == "sonarr" and e["seasons"])
    log("app", "Library care is about to delete %s in %s, by %s" % (_label(e), "Radarr" if e["app"] == "radarr" else "Sonarr", by), user=by if by != "daily run" else "")   # written first: whatever happens next, there is a trace
    if e["app"] == "radarr":
        arr.radarr_delete(e["arr_key"], exclude)
    else:
        # the whole series only when the request covered every season (or came from a list)
        arr.sonarr_delete(e["arr_key"], e["seasons"] or None, exclude)
    if exclude:
        why = (why or "Delete now") + " · excluded from %s's lists" % ("Radarr" if e["app"] == "radarr" else "Sonarr")
    _status_cache["val"] = None
    with db() as c:
        c.execute("INSERT INTO care_history (ref, kind, ext_id, app, title, year, poster, owners, seasons, size, at, why, by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (e["ref"], e["kind"], int(e["arr_id"] if e["list"] else _ext_of(e)), e["app"], e["title"][:300], str(e["year"])[:4],
                   e["poster"][:300], json.dumps(e["owners"]), json.dumps(e["seasons"]), int(e["size"]), now(), str(why)[:120], str(by)[:64]))
        if e["ref"].startswith("r"):
            c.execute("UPDATE requests SET state = 'removed', reason = ? WHERE id = ?", (("Removed by Library care: %s" % why)[:300], int(e["ref"][1:])))
        else:
            c.execute("DELETE FROM care_added WHERE id = ?", (int(e["ref"][1:]),))
        c.execute("DELETE FROM care_plan WHERE ref = ?", (e["ref"],))
        for ref in e.get("with") or () if not e["seasons"] else ():   # the whole title is gone: its other lines too
            if ref[0] == "r":
                c.execute("UPDATE requests SET state = 'removed', reason = ? WHERE id = ?", (("Removed by Library care: %s" % why)[:300], int(ref[1:])))
            else:
                c.execute("DELETE FROM care_added WHERE id = ?", (int(ref[1:]),))
            c.execute("DELETE FROM care_plan WHERE ref = ?", (ref,))
        c.commit()
    log("security", "Library care deleted %s (%s, %s) in %s: %s, by %s" % (_label(e), gb(e["size"]), _owners_text(e),
        "Radarr" if e["app"] == "radarr" else "Sonarr", why or "Delete now", by), "warn", user=by if by != "daily run" else "")
    for who in (e["owners"] if tell else []):   # 0.8.10: a delete by hand may leave who asked untold
        _notify(who, "%s was removed" % _label(e), "To free space%s. You can request it again." % ((" (%s)" % why) if why else ""),
                "#/discover/requests", "care-gone:%s" % e["ref"])


def _ext_of(e):
    with db() as c:
        r = c.execute("SELECT ext_id FROM requests WHERE id = ?", (int(e["ref"][1:]),)).fetchone()
    return r[0] if r else 0


def removed_before(kind, ext_id):
    """The last delete of this title by Library care ("" = never): a new request for it is never approved on its own."""
    with db() as c:
        r = c.execute("SELECT at, why FROM care_history WHERE kind = ? AND ext_id = ? AND ref LIKE 'r%' ORDER BY id DESC LIMIT 1",
                      (kind, int(ext_id))).fetchone()
    return {"at": r[0], "why": r[1]} if r else None


def removed_direct(app, arr_id):
    """The same for a title no request asked for: added by a list or by hand, then deleted here."""
    with db() as c:
        return bool(arr_id) and c.execute("SELECT 1 FROM care_history WHERE app = ? AND ext_id = ? AND ref NOT LIKE 'r%' LIMIT 1", (app, int(arr_id))).fetchone() is not None


_asked_at = {}   # user -> when the password was last given for a large delete by hand
_hand_lock = threading.Lock()
_under_way = {}  # 0.9.8: user -> titles they are deleting right now, counted before Radarr / Sonarr answer


def by_hand(who):
    """Titles this user deleted by hand in the last day, since the password was last asked: a large delete made of small
    ones is a large delete."""
    day = max((datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds"), _asked_at.get(who.lower(), ""))
    with db() as c:
        n = c.execute("SELECT COUNT(*) FROM care_history WHERE by = ? COLLATE NOCASE AND at > ?", (who[:64], day)).fetchone()[0]
    return n + _under_way.get(who.lower(), 0)


def start_by_hand(who, n, total, sure=False):
    """0.9.8: n titles are about to be deleted by hand. False when that makes a large delete and the password was not
    given (sure): two requests at once count together. After True, end_by_hand() when they are done."""
    with _hand_lock:
        before = by_hand(who)
        if not sure and guard_needed(n + before, total + before):
            return False
        _under_way[who.lower()] = _under_way.get(who.lower(), 0) + n
        return True


def end_by_hand(who, n):
    with _hand_lock:
        left = _under_way.get(who.lower(), 0) - n
        if left > 0:
            _under_way[who.lower()] = left
        else:
            _under_way.pop(who.lower(), None)


def confirmed(who):
    _asked_at[who.lower()] = now()


def guard_needed(n_titles, total):
    s = settings()
    return bool(s.get("guard", True)) and n_titles > max(MIN_GUARD, total * int(s.get("guard_pct") or 20) // 100)


# ---------------------------------------------------------------- what the pages show
def _pic(p):
    """The address of a kept poster: a TMDB path, or (0.9.9: a title added by hand has none) the picture Radarr / Sonarr have."""
    return p if p.startswith("/api/arr-img?u=") else "/api/tmdb-img?p=" + p if p.startswith("/") else ""


def _poster(e, f):
    top = f.items.get(e["key"])
    if top:
        from .routes import img_url
        try:
            return img_url(top) or ""
        except Exception:  # noqa: BLE001
            pass
    return _pic(e["poster"])


def overview():
    """Library care for admins: settings, KPIs, every title with its facts, the bins, the watch data."""
    s = settings()
    ents = entities()
    ok, why = watch_ok()
    base = {"settings": {k: s.get(k) for k in ("hour", "preview_only", "ask_first", "guard", "guard_pct")},
            "setup": bool(s.get("setup")), "unlocked": unlocked(), "last_run": s.get("last_run") or "",
            "last_result": s.get("last_result") or {}, "watch": {"ok": ok, "why": why, "source": _source_name()}, "arr": bool(_arr_info()),
            "users": _usernames(), "rating_sources": RATING_SOURCES}
    if ents is None:
        return dict(base, error="Radarr / Sonarr could not be read", titles=[], rules=_rules_out(s["rules"], {}), kpis={})
    f, ps = Facts(), plans()
    titles, total = [], 0
    for e in ents:
        plan = ps.get(e["ref"]) or {}
        people = [{"user": o, "state": f.person(o, e)[0], "at": f.person(o, e)[1][:10]} for o in e["owners"]]
        titles.append({"ref": e["ref"], "title": e["title"], "label": _label(e), "year": e["year"], "kind": e["kind"], "app": e["app"],
                       "seasons": e["seasons"], "owners": e["owners"], "list": e["list"], "source": e["source"], "size": e["size"],
                       "arrived": e["arrived"][:10], "has_file": bool(e["has_file"]), "key": e["key"], "poster": _poster(e, f), "people": people,
                       "last_any": f.last_any(e)[:10], "protected": _protected(e, f, ps),
                       "no_data": any(p["state"] == "no_data" for p in people),
                       "plan": {k: plan.get(k, "") for k in ("mode", "days", "due", "why", "held", "postponed_by")} if plan else {"mode": "keep"}})
        total += e["size"]
    soon = (date.today() + timedelta(days=NOTICE_DAYS)).isoformat()
    leaving = [t for t in titles if t["plan"].get("due") and t["plan"]["due"] <= soon]
    since = (datetime.now() - timedelta(days=30)).isoformat(timespec="seconds")
    with db() as c:
        freed = c.execute("SELECT COUNT(*), COALESCE(SUM(size), 0) FROM care_history WHERE at >= ?", (since,)).fetchone()
    preview = run(preview=True) if titles else {}
    counts = {}
    for rid, ref, size in preview.get("would") or []:
        n = counts.setdefault(rid, [0, 0, []])
        n[0] += 1
        n[1] += size
        n[2].append(ref)
    return dict(base, titles=titles, rules=_rules_out(s["rules"], counts), bins=_bins(),
                kpis={"count": len(titles), "size": total, "leaving": len(leaving), "leaving_size": sum(t["size"] for t in leaving),
                      "freed": int(freed[1]), "freed_n": int(freed[0]), "no_data": sum(1 for t in titles if t["no_data"])},
                guard_threshold=max(MIN_GUARD, len(titles) * int(s.get("guard_pct") or 20) // 100))


def _usernames():
    with db() as c:
        return sorted((r[0] for r in c.execute("SELECT username FROM users").fetchall()), key=str.lower)


def _rules_out(rules, counts):
    return [dict(r, hits=(counts.get(r["id"]) or [0, 0, []])[0], hits_size=(counts.get(r["id"]) or [0, 0, []])[1],
                 hit_refs=(counts.get(r["id"]) or [0, 0, []])[2]) for r in rules]


def _bins():
    from . import arr
    out = {}
    for app in ("radarr", "sonarr"):
        if not arr.configured(app):
            continue
        try:
            out[app] = arr.recycle_bin(app)
        except Exception:  # noqa: BLE001
            out[app] = {"error": True}
    return out


def history(limit=200):
    with db() as c:
        rows = c.execute("SELECT id, ref, kind, app, title, year, poster, owners, seasons, size, at, why, by FROM care_history ORDER BY id DESC LIMIT ?",
                         (limit,)).fetchall()
    out = []
    for hid, ref, kind, app, title, year, poster, owners, seasons, size, at, why, by in rows:
        try:
            owners, seasons = json.loads(owners or "[]"), json.loads(seasons or "[]")
        except ValueError:
            owners, seasons = [], []
        out.append({"id": hid, "title": title, "year": year, "kind": kind, "app": app, "owners": owners, "seasons": seasons,
                    "size": size, "at": at, "why": why, "by": by, "poster": _pic(poster)})
    return out


def leaving_for(who, admin):
    """Spotlight › Leaving soon, for every user: the titles that leave within 7 days. Who asked only for admins;
    mine = this user asked (I'm still watching, once)."""
    ps = {r: p for r, p in plans().items() if p.get("due") and p.get("mode") != "spare"}
    if not ps:
        return []
    ents = entities() or []
    f = Facts()
    soon = (date.today() + timedelta(days=NOTICE_DAYS)).isoformat()
    out = []
    for e in ents:
        p = ps.get(e["ref"])
        if not p or p["due"] > soon:
            continue
        mine = who.lower() in {o.lower() for o in e["owners"]}
        d = {"ref": e["ref"], "title": _label(e), "year": e["year"], "due": p["due"], "days": max(0, (date.fromisoformat(p["due"]) - date.today()).days),
             "key": e["key"], "poster": _poster(e, f), "mine": mine, "can_postpone": mine and not p.get("postponed_by"),
             "held": p.get("held") or ""}
        if admin:
            d["owners"] = e["owners"]
            d["size"] = e["size"]
        out.append(d)
    out.sort(key=lambda d: (d["due"], d["title"].lower()))
    return out


def find(ref):
    for e in entities() or []:
        if e["ref"] == ref:
            return e
    return None


# ---------------------------------------------------------------- actions from the pages
def set_plan(by, ref, mode, days):
    e = find(ref)
    if not e:
        return "Title not found"
    if mode not in MODES:
        return "Unknown plan"
    if mode == "after":
        days = _int(days, 1, MAX_DAYS)
        if not days:
            return "How many days?"
    if mode == "watched":
        f = Facts()
        if any(f.person(o, e)[0] == "no_data" for o in e["owners"]):
            return "Reviewarr cannot see when it is watched: who asked has no Plex / Jellyfin / Emby link, or it could not be read lately"
    _drop_plan(ref)
    _put_plan(ref, mode=mode, days=days if mode == "after" else 0, set_by=by, set_at=now())
    log("app", "Library care plan for %s: %s%s by %s" % (_label(e), mode, (" %d days" % days) if mode == "after" else "", by))
    return None


def spare(by, ref):
    if not find(ref):
        return "Title not found"
    _drop_plan(ref)
    _put_plan(ref, mode="spare", set_by=by, set_at=now())
    log("app", "Library care: %s will not be deleted (by %s)" % (ref, by))
    return None


def spare_keys(by, keys):
    """0.9.5 Library › Select: the titles of these library keys that Library care looks after will not be deleted.
    How many titles; None when Radarr / Sonarr cannot be read."""
    ents = entities()
    if ents is None:
        return None
    mine = [e for e in ents if e["key"] in keys]
    for e in mine:
        _drop_plan(e["ref"])
        _put_plan(e["ref"], mode="spare", set_by=by, set_at=now())
    done = len({e["key"] for e in mine})
    if done:
        log("app", "Library care: %d titles will not be deleted (by %s)" % (done, by))
    return done


def move_date(by, ref, day):
    try:
        d = date.fromisoformat(str(day or "")[:10])
    except ValueError:
        return "Choose a date"
    if d <= date.today() or d > date.today() + timedelta(days=MAX_DAYS):
        return "Choose a date after today"
    ps, e = plans(), find(ref)
    was = ps.get(ref, {}).get("due")
    if not was or not e:
        return "Title not found"
    _put_plan(ref, due=d.isoformat(), held="", set_by=by, set_at=now())
    log("app", "Library care: %s leaves on %s instead of %s (by %s)" % (_label(e), d.isoformat(), was, by))
    return None


def postpone(who, ref):
    """I'm still watching: who asked moves the date 30 days on, once; the admins are told."""
    e = find(ref)
    p = plans().get(ref) or {}
    if not e or not p.get("due") or who.lower() not in {o.lower() for o in e["owners"]}:
        return None, "Title not found"
    if p.get("postponed_by"):
        return None, "Already postponed once"
    day = (max(date.fromisoformat(p["due"]), date.today()) + timedelta(days=POSTPONE_DAYS)).isoformat()
    _put_plan(ref, due=day, held="", postponed_by=who)
    for a in _admins():
        _notify(a, "%s postponed %s" % (who, _label(e)), "Still watching it: it now leaves on %s." % _fmt_day(day), "#/discover/requests/care-soon",
                "care-post:%s" % ref)
    return day, None


def delete_now(by, refs, why="Delete now", exclude=False):
    """Deletes these titles (an admin pressed Delete now, or Delete in Leaving soon). Returns (done, errors)."""
    ents = {e["ref"]: e for e in entities() or []}
    done, errors = [], []
    for ref in refs:
        e = ents.get(ref)
        if not e:
            errors.append(ref)
            continue
        try:
            delete(e, by, why, exclude)
            done.append(ref)
        except Exception:  # noqa: BLE001
            errors.append(ref)
    return done, errors


def forget_user(who):
    """A deleted user: their names leave the plans (postponed_by); the history keeps what was deleted."""
    with db() as c:
        c.execute("UPDATE care_plan SET postponed_by = '' WHERE postponed_by = ? COLLATE NOCASE", (who,))
        c.execute("UPDATE care_added SET owner = '' WHERE owner = ? COLLATE NOCASE", (who,))
        c.commit()
    named = []

    def turn_off(s):   # a rule about their requests would act on those of whoever gets the same name
        for r in s.get("rules") or []:
            pieces = [p for it in (r.get("spec") or {}).get("items") or [] for p in (it.get("items") or [it])]
            if r.get("state") != "off" and any(p.get("p") == "asked_by" and str(p.get("v")).lower() == who.lower() for p in pieces):
                r["state"] = "off"
                named.append(r["name"])
    from .settings import change_section
    change_section("care", turn_off)
    if named:
        for a in _admins():
            _notify(a, "Library care: a rule was turned off", "%s named %s, whose account was deleted." % (", ".join(named)[:200], who),
                    "#/discover/requests/care", "care-rule:%s:%s" % (who.lower(), now()))
