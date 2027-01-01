"""In-memory snapshot of the media library, scanning, NEW markers and the shapes sent to the UI."""
import contextvars
import os
import re
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta

from . import emby, jellyfin, plex, silo
from .db import db, review_rows
from .util import LIB_PATH, SCAN_HISTORY_PATH, change_json, give_back, lock, now, read_json, safe_error, write_json

NEW_DAYS = 30
lib = {"scanned_at": None, "machine": "", "jf_server": "", "em_server": "", "items": {}, "keys": 0}
scan_state = {"status": "idle", "msg": "", "done": 0, "total": 0}
_by_ref = {"stamp": None, "map": {}}


def load_lib():
    data = read_json(LIB_PATH, {})
    lib.update(scanned_at=data.get("scanned_at"), machine=data.get("machine", ""), jf_server=data.get("jf_server", ""),
               em_server=data.get("em_server", ""), items=data.get("items", {}), keys=data.get("keys", 0), split=data.get("split", 0))
    from . import keys
    try:   # 0.8.13: once, the keys of an older library move to server-neutral keys (backup first)
        keys.migrate(lib)
    except Exception as e:  # noqa: BLE001  the old keys keep working until it succeeds (it runs again at the next start)
        _log("Could not move the library to the new keys: %s" % safe_error(e), "error")
    try:   # a reviews.db or history restored from a backup made before the move
        keys.catch_up_db()
        keys.catch_up_plays()
    except Exception as e:  # noqa: BLE001
        _log("Could not move old keys of the database: %s" % safe_error(e), "warn")
    apply_kind(lib["items"])
    recount(lib["items"])
    share_texts(lib["items"])


def _season_part(name, show_title):
    """'Demon Slayer: Kimetsu no Yaiba Entertainment District Arc' → 'Entertainment District Arc' (the show's title is
    taken off the front); '' when nothing is left that is more than a plain 'Season 2' or '2nd Season'."""
    n = (name or "").strip()
    for t in sorted({show_title or ""}, key=len, reverse=True):
        if t and n.lower().startswith(t.lower()):
            n = n[len(t):]
    n = re.sub(r"^[\s:\-–—.,]+", "", n).strip()
    if not n or re.fullmatch(r"(?i)(season\s*\d+|\d+(st|nd|rd|th)\s*season|part\s*\d+|\d+|ii+|specials?)", n):
        return ""
    return n[:80]


def season_names(show):
    """{season number: its own name} for a show: from MyAnimeList for anime (each season is an entry with a title),
    from TMDB for other shows (only names that are not just "Season N")."""
    out = {}
    seasons = [i for i in lib["items"].values() if i["level"] == "season" and i.get("show_key") == show["key"] and (i.get("season") or 0) > 0]
    try:
        if show.get("anime"):
            from . import mal
            known = mal.matches()
            used = {}
            for s in seasons:
                m = (known.get(s["key"]) or {}).get("mal")
                d = mal.cached(m) if m else None
                if d:
                    used.setdefault(m, []).append(int(s["season"]))
                    out[int(s["season"])] = _season_part(d.get("title_en") or d.get("title"), show.get("title"))
            for m, ns in used.items():   # one MAL entry over several seasons (Bleach): no name of its own
                if len(ns) > 1:
                    for n in ns:
                        out.pop(n, None)
        elif show.get("tmdb"):
            from . import tmdb
            for s in tmdb.tv_info(show["tmdb"]).get("seasons_list") or []:
                if s.get("name") and not re.fullmatch(r"(?i)season\s*\d+", s["name"].strip()):
                    out[int(s["n"])] = s["name"].strip()[:80]
    except Exception:  # noqa: BLE001  a name is a bonus
        pass
    return {k: v for k, v in out.items() if v}


def siblings(i):
    """The previous and next season (on a season page) or episode (on an episode page, across seasons) of the same show:
    {'prev': {'key', 'label'} | None, 'next': ...}, or None for movies and shows."""
    if not i or i["level"] not in ("season", "episode"):
        return None
    pool = lib["items"].values()
    if i.get("external"):   # 0.8.6: the seasons of the show, or the episodes of the season (TMDB)
        p = parent_of(i, "show_key" if i["level"] == "season" else "season_key")
        pool = children(p) if p else []
    elif i.get("manual"):
        from . import manual
        pool = manual.items(_me()).values()
    same = [x for x in pool if x["level"] == i["level"] and x.get("show_key") == i.get("show_key")]
    if i["level"] == "season":
        same.sort(key=lambda x: (int(x.get("season") or 0) == 0, int(x.get("season") or 0)))   # specials last
        lab = lambda x: season_name(int(x.get("season") or 0))  # noqa: E731
    else:
        same.sort(key=lambda x: (int(x.get("season") or 0) == 0, int(x.get("season") or 0), int(x.get("episode") or 0)))
        lab = lambda x: "S%02dE%02d · %s" % (int(x.get("season") or 0), int(x.get("episode") or 0), x.get("title") or "")  # noqa: E731
    k = next((n for n, x in enumerate(same) if x["key"] == i["key"]), None)
    if k is None:
        return None
    pick = lambda x: {"key": x["key"], "label": lab(x)} if x else None  # noqa: E731
    return {"prev": pick(same[k - 1] if k > 0 else None), "next": pick(same[k + 1] if k + 1 < len(same) else None)}


def recount(items):
    """Episodes seen per season and show, counted from the episodes themselves: the season counter Plex gives with a
    scan is sometimes missing or stale, while each episode knows whether it was watched (Plex or Tautulli)."""
    per = {}
    for i in items.values():
        if i["level"] == "episode" and i.get("season_key"):
            d = per.setdefault(i["season_key"], [0, 0])
            d[0] += 1
            d[1] += 1 if i.get("watched") else 0
    shows = {}
    for i in items.values():
        if i["level"] == "season" and i["key"] in per:
            n, seen = per[i["key"]]
            whole = n >= int(i.get("eps_total") or 0)   # every episode of the season is known: they decide
            i["eps_total"] = max(int(i.get("eps_total") or 0), n)
            i["eps_seen"] = seen if whole else max(int(i.get("eps_seen") or 0), seen)
            i["watched"] = i["eps_total"] > 0 and i["eps_seen"] >= i["eps_total"]
            s = shows.setdefault(i.get("show_key"), [0, 0])
            s[0] += i["eps_total"]
            s[1] += i["eps_seen"]
    for k, (n, seen) in shows.items():
        i = items.get(k)
        if i and i["level"] == "show":
            i["eps_total"] = max(int(i.get("eps_total") or 0), n)
            i["eps_seen"] = seen if n >= int(i.get("eps_total") or 0) else max(int(i.get("eps_seen") or 0), seen)
            i["watched"] = i["eps_total"] > 0 and i["eps_seen"] >= i["eps_total"]


KIND_PATH = os.path.join(os.path.dirname(LIB_PATH), "kind_override.json")
KIND_AUTO_PATH = os.path.join(os.path.dirname(LIB_PATH), "kind_auto.json")   # decided by Reviewarr (MyAnimeList step)


def kind_overrides():
    return read_json(KIND_PATH, {})


def apply_kind(items):
    """Movies and shows moved between Movies / Shows and Anime: first Reviewarr's own corrections, then the ones by hand
    (which always win). Kept across scans."""
    for k, v in list(read_json(KIND_AUTO_PATH, {}).items()) + list(kind_overrides().items()):
        if k in items and items[k]["level"] in ("movie", "show"):
            items[k]["anime"] = bool(v)


def set_auto_kind(key, anime):
    change_json(KIND_AUTO_PATH, lambda ov: ov.update({str(key): bool(anime)}))
    i = lib["items"].get(str(key))
    if i and str(key) not in kind_overrides():
        i["anime"] = bool(anime)


def set_kind(key, anime):
    """anime True / False moves the title; None goes back to what the library says."""
    ov = change_json(KIND_PATH, lambda d: d.pop(str(key), None) if anime is None else d.update({str(key): bool(anime)}))
    i = lib["items"].get(str(key))
    if i and anime is not None:
        i["anime"] = bool(anime)
    return ov


def set_kinds(keys, anime):
    """0.9.5: set_kind for many titles, written once."""
    change_json(KIND_PATH, lambda ov: ov.update({str(k): bool(anime) for k in keys}))
    for k in keys:
        if str(k) in lib["items"]:
            lib["items"][str(k)]["anime"] = bool(anime)


def save_lib():
    write_json(LIB_PATH, lib)


def by_ref():
    if _by_ref["stamp"] is not lib["items"]:
        _by_ref.update(stamp=lib["items"], map={i["ref"]: i for i in lib["items"].values() if i.get("ref")})
    return _by_ref["map"]


_by_imdb = {"stamp": None, "map": {}}


def by_imdb_index():
    """{imdb id: movie or show}"""
    if _by_imdb["stamp"] is not lib["items"]:
        _by_imdb.update(stamp=lib["items"], map={i["imdb"]: i for i in lib["items"].values() if i.get("imdb") and i["level"] in ("movie", "show")})
    return _by_imdb["map"]


def scan_age():
    """0.9.6, the dot beside "Library synced": "ok", "old" (later than the schedule explains) or "off" (scans seem to have stopped)."""
    try:
        hours = (datetime.fromisoformat(now()) - datetime.fromisoformat(lib["scanned_at"])).total_seconds() / 3600
    except (TypeError, ValueError):
        return ""
    if hours <= 72:
        return "ok"
    every = 24
    try:   # a weekly schedule is not late after three days
        from .routes_admin import compute_next
        from .settings import load_settings
        sch = load_settings()["schedule"]
        if sch["enabled"]:
            first = compute_next(sch, datetime.now())
            every = (compute_next(sch, first) - first).total_seconds() / 3600
    except Exception:  # noqa: BLE001  a schedule that cannot be read counts as daily
        every = 24
    return "ok" if hours <= every * 1.5 else "old" if hours <= max(336, every * 3) else "off"


def stale():
    top = next((i for i in lib["items"].values() if i["level"] in ("movie", "show")), None)
    # 0.4.4 needs the TVDB id of shows (anime matching): one full scan after the update
    # 0.5.4 needs the countries (anime only when Japan is the main country): one full scan after the update
    return bool(top and ("thumb" not in top or "genres" not in top or "watched_at" not in top or "tvdb" not in top or "countries" not in top))


# --------------------------------------------------------------------------
# Labels, refs and status
# --------------------------------------------------------------------------
def season_name(n):
    return "Specials" if n == 0 else "Season %s" % n


def key_ref(key):
    """The ref of a title without an IMDb id: its key (0.8.13). Libraries written before kept 'plex:<ratingKey>', or
    'jellyfin:<id>' / 'emby:<id>' / 'silo:<id>' for a title only on that server."""
    if str(key or "").startswith(("mv-", "tv-")):
        return str(key)
    jid = jellyfin.id_of(key)
    if jid:
        return "jellyfin:" + jid
    eid = emby.id_of(key)
    if eid:
        return "emby:" + eid
    sid = silo.id_of(key)   # 0.8.13
    return "silo:" + sid if sid else "plex:" + str(key)


def is_plex(i):
    """The item is on Plex (it has a Plex ratingKey, 'px'): Plex links, ratings, cast and artwork apply. 0.8.13: a
    property of the title, never of its key."""
    return bool(plex.KEY.fullmatch(str(i.get("px") or "")))


def media_configured():
    return plex.configured() or jellyfin.configured() or emby.configured() or silo.configured()


def _match_key(i):
    lv = i["level"]
    if lv == "movie":
        return [("imdb", i["imdb"]), ("tmdb", i["tmdb"])]
    if lv == "show":
        return [("imdb", i["imdb"]), ("tvdb", i["tvdb"]), ("tmdb", i["tmdb"])]
    return []


JF_FIELDS = jellyfin.SERVER.fields


PLEX_FIELDS = ("px", "thumb", "art", "rating", "pg")   # what a Plex title brings to the same title of another server
# never taken from another server's copy of a title: what places it in the library, and the other servers' own fields
KEEP = {"key", "level", "source", "show_key", "season_key", "season", "episode", "section", "anime", "watched", "watched_at",
        "eps_seen", "new_at", "new_seen", "jf", "jf_p", "jf_b", "em", "em_p", "em_b", "si", "si_p", "si_b", "px", "thumb", "art", "rating"}


def merge_jellyfin(items, jf_items, fields=JF_FIELDS):
    """The titles of one more media server added to the ones read so far (every server read with the admin's
    credentials). 0.8.13: the same for every server, in the order the admin chose (the primary server first): a movie
    or show already there, matched by IMDb, then TVDB (shows), then TMDB, gains the server's own fields (its id,
    pictures; Plex's ratingKey, artwork paths and rating) and any id it lacked, and is watched when either says so;
    seasons and episodes follow their show by number. Titles new to the library are added as they are (under the
    server's own key until keys.assign gives every title its stable key), with their seasons and episodes."""
    index = {}
    for i in items.values():
        for name, v in _match_key(i):
            if v:
                index.setdefault((i["level"], name, str(v)), i["key"])
    by_num = {}
    for i in items.values():
        if i["level"] == "season":
            by_num[(i["show_key"], i["season"])] = i["key"]
        elif i["level"] == "episode":
            by_num[(i["show_key"], i["season"], i["episode"])] = i["key"]
    same = {}   # jellyfin key -> key of the title it became
    stats = {"read": 0, "matched": 0, "added": 0}

    def attach(target, j):
        t = items[target]
        for f in fields:
            t[f] = j.get(f)
        if j["level"] in ("movie", "show") and not t.get("countries") and j.get("countries") and "anime" in j:
            t["anime"] = j["anime"]   # Anime or not: the server that knows the country decides (Silo gives none)
        for n, v in j.items():   # 0.8.13: whatever the first server lacked (ids, audience ratings, genres, plot...)
            if n in KEEP or v in (None, "", [], {}, 0):
                continue
            if t.get(n) in (None, "", [], {}, 0):
                t[n] = v
        if isinstance(j.get("aud"), dict):   # every audience rating: IMDb's from Plex, TMDB's from Silo...
            t["aud"] = dict(j["aud"], **(t.get("aud") or {}))
        if j.get("watched"):   # the admin's own marks (Plex gives them with the scan): watched on any server
            t["watched"] = True
        if (j.get("watched_at") or "") > (t.get("watched_at") or ""):
            t["watched_at"] = j["watched_at"]
        if isinstance(j.get("eps_seen"), int) and j["eps_seen"] > int(t.get("eps_seen") or 0):
            t["eps_seen"] = j["eps_seen"]
        same[j["key"]] = target
        if j["level"] in ("movie", "show"):
            stats["matched"] += 1

    order = {"movie": 0, "show": 0, "season": 1, "episode": 2}
    for j in sorted(jf_items.values(), key=lambda x: order.get(x["level"], 3)):
        lv = j["level"]
        if lv in ("movie", "show"):
            stats["read"] += 1
            hit = next((index[(lv, n, str(v))] for n, v in _match_key(j) if v and (lv, n, str(v)) in index), None)
            if hit and fields[0] not in items[hit]:
                attach(hit, j)
                continue
            items[j["key"]] = j
            same[j["key"]] = j["key"]
            stats["added"] += 1
            continue
        show = same.get(j["show_key"], j["show_key"])
        if not show or show not in items:
            continue   # its show was not read (another library type): skip it
        j["show_key"] = show
        if lv == "season":
            hit = by_num.get((show, j["season"]))
        else:
            j["season_key"] = same.get(j["season_key"], j["season_key"])
            hit = by_num.get((show, j["season"], j["episode"]))
        if hit and fields[0] not in items[hit]:
            attach(hit, j)
        else:
            items[j["key"]] = j
            same[j["key"]] = j["key"]
            if lv == "season":
                by_num[(show, j["season"])] = j["key"]
    return stats


def countries_from_tmdb(items):
    """0.8.13 (TMDB as the common fallback): an animated movie or show whose servers gave no country (Silo gives none)
    takes TMDB's, so Anime is decided the same way on every server (a choice by hand still wins: apply_kind)."""
    from . import tmdb
    from .plex import is_anime
    if not tmdb.key():
        return 0
    n = 0
    for i in items.values():
        if i.get("level") not in ("movie", "show") or i.get("countries") or not i.get("tmdb"):
            continue
        if "animation" not in {g.lower() for g in i.get("genres") or []}:
            continue
        got = tmdb.countries_of(i["level"], i["tmdb"])
        if got:
            i["countries"] = got
            i["anime"] = is_anime(i.get("genres") or [], got, i.get("section") or "", i.get("lang") or "")
            n += 1
    return n


def share_texts(items, seen=None):
    """0.9.6: a text many titles repeat (a show's title on its episodes, genres, countries, people, dates) is kept in
    memory once. Same values, about a quarter less memory with a large library. seen: the texts met so far, to share
    them among the servers of one scan too (they give the same plots and names)."""
    seen = {} if seen is None else seen
    one = seen.setdefault
    for i in items.values():
        for k, v in i.items():
            if type(v) is str:
                i[k] = one(v, v)
            elif type(v) is list:
                v[:] = [one(x, x) if type(x) is str else x for x in v]


def finalize(items):
    apply_kind(items)
    recount(items)
    show_imdb = {i["key"]: i["imdb"] for i in items.values() if i["level"] == "show"}
    latest = {}
    for i in items.values():
        if i["level"] in ("season", "episode") and i.get("added") and i["added"] > latest.get(i["show_key"], ""):
            latest[i["show_key"]] = i["added"]
    for i in items.values():
        if i["level"] == "show" and latest.get(i["key"], "") > i.get("added", ""):
            i["added"] = latest[i["key"]]
    for i in items.values():
        lv = i["level"]
        i["show_imdb"] = show_imdb.get(i["show_key"], "") if lv in ("season", "episode") else (i["imdb"] if lv == "show" else "")
        base = i["show_imdb"] or key_ref(i["show_key"])
        if lv in ("movie", "show"):
            i["label"] = i["title"] + (" (%s)" % i["year"] if i["year"] else "")
            i["short"] = i["label"]
            i["ref"] = i["imdb"] or key_ref(i["key"])
        elif lv == "season":
            i["label"] = "%s · %s" % (i["show_title"], season_name(i["season"]))
            i["short"] = season_name(i["season"])
            i["ref"] = "%s:s%s" % (base, i["season"])
        else:
            i["label"] = "%s · S%02dE%02d · %s" % (i["show_title"], i["season"] or 0, i["episode"] or 0, i["title"])
            i["short"] = "E%02d · %s" % (i["episode"] or 0, i["title"])
            i["ref"] = i["imdb"] or "%s:s%se%s" % (base, i["season"], i["episode"])


def genres_of(i):
    if i["level"] in ("movie", "show") or i.get("manual") or i.get("external"):
        return i.get("genres", [])
    show = lib["items"].get(i["show_key"])
    return show.get("genres", []) if show else []


_NOTHING = {}                                    # a user with no link: nothing watched
_viewer = contextvars.ContextVar("rv_viewer", default=None)
_NONE = (False, "", 0)


@contextmanager
def viewing_as(username):
    """Outside a request (notifications of the scheduler): the watched marks seen are those of this user."""
    tok = _viewer.set(username or None)   # no name (no accounts yet): the library as it is
    try:
        yield
    finally:
        _viewer.reset(tok)


def _view():
    """Whose watched marks this request sees:
    - None: the library's own (the server account an admin set up): admins without a link of their own, and
      scans or the scheduler outside viewing_as();
    - a dict {key: (watched, watched_at, episodes seen)}: the user's own account (0.7.3, Settings › My servers);
    - _NOTHING: a user without a link (0.6.2: nobody sees someone else's history)."""
    from flask import g, has_request_context
    who = _viewer.get()
    if who is None:
        if not has_request_context():
            return None
        if "rv_view" in g:
            return g.rv_view
        from .auth import current_user
        me = current_user()
        v = _view_of(me["username"], me["role"] == "admin") if me else _NOTHING
        g.rv_view = v
        return v
    from .auth import get_user
    u = get_user(who)
    return _view_of(who, bool(u and u["role"] == "admin")) if u else _NOTHING


def _view_of(who, admin):
    from .medialinks import overlay
    try:
        ov = overlay(who, lib["items"])
    except Exception:  # noqa: BLE001  a broken link never breaks a page: no marks rather than someone else's
        ov = _NOTHING if not admin else None
    if ov is not None:
        return ov
    return None if admin else _NOTHING


def viewer_link():
    """The server of the link whose marks this request sees ('plex', 'jellyfin', '' = none)."""
    from flask import has_request_context
    who = _viewer.get()
    if who is None and has_request_context():
        from .auth import owner
        who = owner()
    if not who:
        return ""
    from .medialinks import main_of
    return main_of(who)


def personal():
    """True when this request may see watched marks: the server account's (admins) or the user's own link."""
    return _view() is not _NOTHING


def server_account():
    """True when the marks seen are those of the server account (its ratings and Tautulli fallbacks belong to it)."""
    return _view() is None


def plex_watched(i):
    if i.get("manual"):   # 0.8.3: a title added by hand carries its owner's own marks
        return bool(i.get("watched"))
    v = _view()
    return bool(i.get("watched")) if v is None else v.get(i["key"], _NONE)[0]


def plex_watched_at(i):
    if i.get("manual"):
        return i.get("watched_at") or ""
    v = _view()
    return (i.get("watched_at") or "") if v is None else v.get(i["key"], _NONE)[1]


def plex_eps_seen(i):
    if i.get("manual"):
        return i.get("eps_seen") or 0
    v = _view()
    return (i.get("eps_seen") or 0) if v is None else v.get(i["key"], _NONE)[2]


def status_of(i):
    v = None if i.get("manual") else _view()
    if v is _NOTHING:
        return "unwatched"
    watched, _at, n = (bool(i.get("watched")), "", i.get("eps_seen") or 0) if v is None else v.get(i["key"], _NONE)
    if i["level"] in ("show", "season"):
        t = i.get("eps_total")
        if t is None:
            return "watched" if watched else "unwatched"
        if t > 0 and n >= t:
            return "watched"
        return "progress" if n else "unwatched"
    return "watched" if watched else "unwatched"


def section_of(i):
    return "anime" if i.get("anime") else i["level"]


def _maybe_watched(i):
    """In a library saved before 0.9.8: was this title new because it had just been watched? (It arrived well before.)"""
    try:
        return bool(i.get("watched")) and datetime.fromisoformat(i["new_at"]) - datetime.fromisoformat(i["added"]) > timedelta(days=3)
    except (KeyError, TypeError, ValueError):
        return bool(i.get("watched"))


_marks = {"hit": (None, None)}   # (library, lists) in ONE value: two requests never mix them


def marks():
    """0.9.9: what new_keys and arrivals need, read once for each library (these dates change only when a scan puts another
    library in its place): the titles with a mark, and [(when, key)] of the arrivals, the last first."""
    items = lib["items"]
    was, val = _marks["hit"]
    if was is items:
        return val
    marked, when = [], {}   # when: key of a movie / show -> when it (or a part of it) arrived last
    for k, i in list(items.items()):
        if i.get("new_at") or i.get("new_seen"):
            marked.append((k, i))
        at = str(i.get("added") or "")
        if not at or i.get("external") or i.get("discover"):
            continue
        top = i["key"] if i["level"] in ("movie", "show") else i.get("show_key") or ""
        if at > when.get(top, "") and top in items and items[top]["level"] in ("movie", "show"):
            when[top] = at
    val = (marked, [(when[k], k) for k in sorted(when, key=lambda k: when[k], reverse=True)])
    _marks["hit"] = (items, val)
    return val


def new_keys(who):
    with db() as c:
        seen = dict(c.execute("SELECT key, at FROM seen WHERE owner = ?", (who,)))
    with viewing_as(who):   # what the server account has just watched is new only to who sees that account's marks
        mine = server_account()
    old = not mine and not lib.get("split")   # a library saved before 0.9.8: new_at was also "just watched"
    own = {k for k, i in marks()[0] if not (old and _maybe_watched(i)) and seen.get(k, "") < max(i.get("new_at") or "", (i.get("new_seen") or "") if mine else "")}
    rolled = set(own)
    for k in own:
        i = lib["items"].get(k) or {}
        rolled.update(x for x in (i.get("show_key"), i.get("season_key")) if x)
    return own, rolled


def img_url(i, kind="poster"):
    if not i:
        return ""
    if i.get("external") or i.get("manual"):
        if kind != "backdrop" and i.get("poster_url"):   # 0.8.6: a MyAnimeList picture (already /api/mal-img)
            return i["poster_url"]
        p = i.get("backdrop_path" if kind == "backdrop" else "poster_path") or ""
        return "/api/tmdb-img?p=%s&s=%s" % (p, "w780" if kind == "backdrop" else "w342") if p else ""
    from .images import epoch
    return "/api/img/%s/%s?v=%d" % (i["key"], kind, epoch())


_mm = {"at": 0.0, "map": {}}


def _mal_matches():
    if time.time() - _mm["at"] > 10:
        try:
            from .mal import matches
            _mm["map"], _mm["at"] = matches(), time.time()
        except Exception:  # noqa: BLE001
            _mm["map"] = {}
    return _mm["map"]


def audience(i):
    """(source, value out of 10, text) of the audience rating shown and sorted on: MAL for anime;
    IMDb, then TMDB, then TVDB, then Rotten Tomatoes audience for the rest. (None, None, '') when nothing is known."""
    show = lib["items"].get(i.get("show_key") or "") if i["level"] in ("season", "episode") else None
    if (i.get("anime") or (show or {}).get("anime")) and i["level"] != "episode":
        m = _mal_matches().get(i["key"])
        if m and m["mal"]:
            from .mal import cached
            d = cached(m["mal"]) or {}
            if d.get("score"):
                return "mal", float(d["score"]), "%.2f" % d["score"]
    a = i.get("aud") or {}
    for src in ("imdb", "tmdb", "tvdb"):
        if a.get(src):
            return src, float(a[src]), "%.1f" % a[src]
    if a.get("rt"):
        return "rt", a["rt"] / 10, "%d%%" % a["rt"]
    return None, None, ""


def own_backdrop(i):
    """The wide picture of a title that is not on a server, for the banner views: the page finds the others by their key."""
    return {"backdrop": img_url(i, "backdrop")} if i and (i.get("manual") or i.get("external")) else {}


def brief(i, rolled=frozenset(), tags=None, reviewed=None):
    from .tmdb import tmdb_air
    air = tmdb_air(i)
    d = {"key": i["key"], "level": i["level"], "label": i["label"], "short": i["short"], "ref": i["ref"], "title": i["title"],
         "year": i["year"], "watched": plex_watched(i), "status": status_of(i), "added": i.get("added", ""),
         "genres": genres_of(i), "anime": bool(i.get("anime")), "eps_total": i.get("eps_total"),
         "eps_seen": plex_eps_seen(i) if personal() else None,
         "new": i["key"] in rolled, "tags": (tags or {}).get(i["ref"], []), "air": air["state"], "next_air": air["next"],
         "poster": img_url(i), "season": i.get("season"), "episode": i.get("episode"), "show_title": i.get("show_title", ""),
         "released": i.get("released") or (str(i["year"]) if i.get("year") else ""),
         "watched_at": plex_watched_at(i), "minutes": i.get("minutes")}
    d["aud_src"], d["aud"], d["aud_txt"] = audience(i)
    d.update(own_backdrop(i))
    if reviewed is not None:
        r = reviewed.get(i["ref"])
        d["reviewed"] = bool(r and r["told"])   # 0.9.6: a rating alone is not a review
        d["my_rating"] = r["rating"] if r else None
    return d


def reviewed_map(who):
    """{ref: row} of everything the user rated or reviewed; "told" says which ones are reviews (is_told)."""
    return {r["ref"]: r for r in review_rows(who)}


def is_told(reviewed, ref):
    """The title has a review with words (0.9.6: a rating alone leaves it in To review)."""
    r = reviewed.get(ref)
    return bool(r and r["told"])


def children(parent):
    if parent.get("external"):   # 0.8.6 a show or anime from Discover: its seasons and episodes from TMDB (read-only)
        from . import external
        return external.children(parent)
    if parent.get("manual"):   # 0.8.3 a show added by hand: its seasons and episodes from TMDB
        from . import manual
        return manual.children(_me(), parent)
    if parent["level"] == "show":
        kids = [i for i in lib["items"].values() if i["level"] == "season" and i["show_key"] == parent["key"]]
        kids.sort(key=lambda i: (int(i["season"] or 0) == 0, int(i["season"] or 0)))   # specials after the seasons, like the arrows
    elif parent["level"] == "season":
        kids = [i for i in lib["items"].values() if i["level"] == "episode" and i["season_key"] == parent["key"]]
        kids.sort(key=lambda i: i["episode"] or 0)
    else:
        kids = []
    return kids


def parent_of(i, which="show_key"):
    """The show (or season, which='season_key') of a season or episode: library, manual, or external (0.8.6)."""
    k = i.get(which) or ""
    if not k:
        return None
    p = any_item(k)
    if p is None and i.get("external"):
        from . import external
        p = external.item(k)
    return p


def crumbs_of(i):
    parents = []
    if i["level"] in ("season", "episode"):
        show = parent_of(i)
        if show:
            parents.append({"key": show["key"], "label": show["label"]})
    if i["level"] == "episode":
        season = parent_of(i, "season_key")
        if season:
            parents.append({"key": season["key"], "label": season["short"]})
    label = i["short"] if parents else i["label"]
    return parents + [{"key": i["key"], "label": label}]


def links_of(i):
    """One-click links to the same title elsewhere, right level (movie, show, season or episode)."""
    out = []
    lv = i["level"]
    if lv in ("movie", "show", "episode") and i.get("imdb"):
        out.append({"id": "imdb", "label": "IMDb", "url": "https://www.imdb.com/title/%s/" % i["imdb"]})
    elif lv in ("season", "episode") and i.get("show_imdb"):
        out.append({"id": "imdb", "label": "IMDb", "url": "https://www.imdb.com/title/%s/episodes/?season=%s" % (i["show_imdb"], i["season"])})
    # review buttons (IMDb, MAL, Letterboxd...) are separate: see reviewlinks.py
    if lv != "episode":
        m = _mal_matches().get(i["key"])
        if m and m["mal"]:
            out.append({"id": "mal", "label": "MAL", "url": "https://myanimelist.net/anime/%d" % m["mal"], "hint": "Open on MyAnimeList"})
    t = i.get("trailer") if lv in ("movie", "show") else None   # 0.6.7: every movie and show with one (the page plays it in the app)
    if isinstance(t, dict):
        add_trailer(out, t.get("key"), t.get("alt"), t.get("name"))
    if i.get("external"):
        if i.get("mal_id") and lv != "episode":
            out.append({"id": "mal", "label": "MAL", "url": "https://myanimelist.net/anime/%d" % int(i["mal_id"]), "hint": "Open on MyAnimeList"})
        if str(i.get("tmdb") or "").isdigit():
            path = "movie/%s" % i["tmdb"] if lv == "movie" else "tv/%s" % i["tmdb"] + (
                "/season/%s" % i["season"] if lv == "season" else "/season/%s/episode/%s" % (i["season"], i["episode"]) if lv == "episode" else "")
            out.append({"id": "tmdb", "label": "TMDB", "url": "https://www.themoviedb.org/" + path})
        return out
    base = plex.web_url()
    if lib["machine"] and base and is_plex(i):
        page = "/desktop/#!" if base == "https://app.plex.tv" else "/web/index.html#!"   # Plex's public web app, or the server's
        out.append({"id": "plex", "label": "Plex", "url": "%s%s/server/%s/details?key=%%2Flibrary%%2Fmetadata%%2F%s" % (
            base, page, lib["machine"], i["px"])})
    jf_base, jid = jellyfin.web_url(), i.get("jf") or ""
    if jf_base and jellyfin.configured() and jellyfin.ID.fullmatch(jid) and lib.get("jf_server"):   # 0.8.11: only while set up
        out.append({"id": "jellyfin", "label": "Jellyfin", "url": jellyfin.item_link(jf_base, jid, lib["jf_server"])})
    em_base, eid = emby.web_url(), i.get("em") or ""   # 0.8.11
    if em_base and emby.configured() and emby.ID.fullmatch(eid) and lib.get("em_server"):
        out.append({"id": "emby", "label": "Emby", "url": emby.item_link(em_base, eid, lib["em_server"])})
    si_base, sid = silo.web_url(), i.get("si") or ""   # 0.8.13
    if si_base and silo.configured() and silo.ID.fullmatch(sid):
        out.append({"id": "silo", "label": "Silo", "url": silo.item_link(si_base, sid)})
    return out


def rating_links(i, show=None):
    """0.8.7: where each rating icon of Audience & critics leads ({source: url}); movies, shows and seasons (the show).
    Only addresses built from known ids, or the site's own search for Rotten Tomatoes and Metacritic."""
    import urllib.parse
    lv = i["level"]
    if lv == "episode":   # 0.8.15: the episode on IMDb; an anime episode: its season (or show) on MyAnimeList
        out = {}
        if re.fullmatch(r"tt\d{5,10}", str(i.get("imdb") or "")):
            out["imdb"] = "https://www.imdb.com/title/%s/" % i["imdb"]
        show = show or lib["items"].get(i.get("show_key") or "") or {}
        if i.get("anime") or show.get("anime"):
            mm = _mal_matches()
            mid = ((mm.get(i.get("season_key") or "") or {}).get("mal") or (mm.get(show.get("key") or "") or {}).get("mal")
                   or i.get("mal_id"))
            if mid:
                out["myanimelist"] = "https://myanimelist.net/anime/%d" % int(mid)
        return out
    if lv not in ("movie", "show", "season"):
        return {}
    top = i if lv != "season" else (show or {})
    imdb = top.get("imdb") or (i.get("show_imdb") if lv == "season" else "")
    tmdb = str(top.get("tmdb") or (i.get("tmdb") if i.get("external") else "") or "")
    movie = lv == "movie"
    out = {}
    if imdb and re.fullmatch(r"tt\d{5,10}", imdb):
        out["imdb"] = "https://www.imdb.com/title/%s/" % imdb
    if tmdb.isdigit():
        out["tmdb"] = "https://www.themoviedb.org/%s/%s" % ("movie" if movie else "tv", tmdb)
        out["trakt"] = "https://trakt.tv/search/tmdb/%s?id_type=%s" % (tmdb, "movie" if movie else "show")
        if movie:
            out["letterboxd"] = "https://letterboxd.com/tmdb/%s/" % tmdb
    m = _mal_matches().get(i["key"]) if not i.get("external") else None
    mid = (m or {}).get("mal") or i.get("mal_id")
    if mid:
        out["myanimelist"] = "https://myanimelist.net/anime/%d" % int(mid)
    name = str(top.get("title") or i.get("show_title") or i.get("title") or "")[:120]
    if name:
        q = urllib.parse.quote(name)
        out["tomatoes"] = out["popcorn"] = "https://www.rottentomatoes.com/search?search=" + q
        out["metacritic"] = "https://www.metacritic.com/search/%s/" % q
    return out


def add_trailer(links, key, alt=None, name=""):
    """0.6.8: the Trailer button, always right after Plex (else at the end). Only 11 character YouTube ids."""
    yt = lambda v: isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_-]{11}", v)  # noqa: E731
    if not yt(key) or any(lk["id"] == "trailer" for lk in links):
        return links
    link = {"id": "trailer", "label": "Trailer", "url": "https://www.youtube.com/watch?v=%s" % key, "hint": str(name or "Trailer")[:120],
            "alt": [a for a in alt or [] if yt(a) and a != key][:3]}
    at = next((n + 1 for n, lk in enumerate(links) if lk["id"] == "plex"), len(links))
    links.insert(at, link)
    return links


EXT_RE = re.compile(r"tmdb:movie:(\d{1,10})")


def external_item(key):
    """A title from outside the library (_external_item). 0.9.8: whatever route asks for it, a web request is answered from
    what is kept when it can; a new title is one of the 60 a minute of its user, and waits only in a place of its own.
    A request that saves something never needs the title read again: the page it comes from has just read it."""
    from flask import has_request_context, request
    from . import netguard
    if not has_request_context():
        return _external_item(key)
    item = None
    with netguard.kept_only() as k:
        try:
            item = _external_item(key)
            if not k.stale or (item and request.method not in ("GET", "HEAD")):
                return item
        except netguard.Busy:
            pass
    from .auth import outbound_slot, too_often
    if too_often("item-ext", 60, 60):
        if item:
            return item
        raise netguard.Busy("Too many pages at once: wait a minute")
    if request.method in ("GET", "HEAD"):
        return _external_item(key) or item
    with outbound_slot():   # refused at once when there is no place: nothing was saved yet
        return _external_item(key) or item


def kept_item(key):
    """An outside title for a list of many: only what is kept. The others are read in the background, for the next time."""
    from . import netguard
    from .diary import _ask
    try:
        with netguard.kept_only():
            return _external_item(key)
    except netguard.Busy:
        _ask(str(key))
        return None


def _external_item(key):
    """A movie that is not in the media server (for example only in Radarr), described by TMDB.
    It looks like a library item, so its page, review and draft work the same way. key: 'tmdb:movie:<id>'."""
    m = EXT_RE.fullmatch(str(key or ""))
    if not m:   # 0.8.6: a show (tmdb:tv:...) or an anime (mal:...) opened from Discover
        from . import external
        return external.item(key)
    for i in lib["items"].values():   # it arrived in the library meanwhile: use that
        if i["level"] == "movie" and str(i.get("tmdb") or "") == m.group(1):
            return i
    from .tmdb import movie_info
    d = movie_info(m.group(1))
    if not d.get("title"):
        return None
    label = "%s (%s)" % (d["title"], d["year"]) if d.get("year") else d["title"]
    return {"key": key, "level": "movie", "title": d["title"], "label": label, "short": label, "year": d.get("year") or "",
            "imdb": d.get("imdb") or "", "tmdb": m.group(1), "ref": d.get("imdb") or key, "watched": False, "external": True,
            "genres": d.get("genres") or [], "summary": d.get("overview") or "", "minutes": d.get("minutes"),
            "directors": d.get("directors") or [], "actors": d.get("actors") or [], "released": d.get("released") or "",
            "aud": tmdb_vote(d), "anime": False, "show_key": "", "season_key": "", "season": None, "episode": None, "show_title": "",
            "poster_path": d.get("poster") or "", "backdrop_path": d.get("backdrop") or "", "trailer": d.get("trailer")}


def tmdb_vote(d):
    """0.8.15: {"tmdb": TMDB's average out of 10} for a page from outside the library, shown when MDBList has nothing."""
    v = (d or {}).get("vote")
    return {"tmdb": round(float(v), 1)} if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v <= 10 else {}


def _me():
    """The signed-in user of this request (None outside a request): the owner of the manual titles that may be seen."""
    from flask import has_request_context
    if not has_request_context():
        return None
    try:
        from .auth import owner
        return owner()
    except Exception:  # noqa: BLE001
        return None


def any_item(key):
    """A library item, or one of the signed-in user's titles added by hand (0.8.3)."""
    item = lib["items"].get(str(key)) if key else None
    if item is None and key:   # 0.8.13: a key from before the move to server-neutral keys (an old link)
        from .keys import alias_key
        item = lib["items"].get(alias_key(key))
    if item is None and key:
        from . import manual
        if manual.KEY_RE.fullmatch(str(key)):
            who = _me()
            item = manual.get(who, str(key)) if who else None
            if item is None and who:   # 0.9.1: it reached the library meanwhile
                item = lib["items"].get(manual.moved_to(who, str(key)))
    return item


def find(key=None, ref=None, listed=False):
    """listed: one of many titles of a list (kept_item)."""
    external_item = kept_item if listed else globals()["external_item"]
    item = any_item(key) if key else None
    if item is None and key and str(key).startswith(("tmdb:", "mal:")):
        item = external_item(key)
    if item is None and ref:
        from .keys import alias_ref
        item = by_ref().get(ref) or by_ref().get(alias_ref(ref))
    if item is None and ref and ref != key and str(ref).startswith(("tmdb:", "mal:")):
        item = external_item(ref)
    if item is None and ref:
        from . import manual
        who = _me()
        item = manual.by_ref(who, ref) if who else None
    return item


# --------------------------------------------------------------------------
# Scanning
# --------------------------------------------------------------------------
def diff_libs(old, new):
    if not old:
        return None
    old_levels = {i["level"] for i in old.values()}
    new_levels = {i["level"] for i in new.values()}
    out = {"watched": [], "ratings": [], "added": [], "removed": []}
    for k, n in new.items():
        o = old.get(k)
        if o is None:
            if n["level"] in old_levels:
                out["added"].append(n["label"])
            continue
        if n["watched"] and not o.get("watched"):
            out["watched"].append(n["label"])
        if n.get("rating") != o.get("rating"):
            out["ratings"].append({"label": n["label"], "old": o.get("rating"), "new": n.get("rating")})
    for k, o in old.items():
        if k not in new and o["level"] in new_levels:
            out["removed"].append(o.get("label") or o.get("title", ""))
    return out


def mark_new(old, new, stamp, split=True):
    """new_at: the title arrived. new_seen: the server account has just watched it. split=False: the old library was
    saved before 0.9.8, when both were new_at: a watched title counts as just watched."""
    if not old:
        return
    old_levels = {i["level"] for i in old.values()}
    limit = (datetime.fromisoformat(stamp) - timedelta(days=NEW_DAYS)).isoformat(timespec="seconds")
    for k, n in new.items():
        o = old.get(k)
        if o is None:
            if n["level"] in old_levels:
                n["new_at"] = stamp
            continue
        for f in ("new_at", "new_seen"):
            if o.get(f) and o[f] >= limit:
                n["new_seen" if f == "new_at" and not split and _maybe_watched(o) else f] = o[f]
        if n["watched"] and not o.get("watched"):
            n["new_seen"] = stamp


def history_entry(trigger, started, ok, items=0, diff=None, error="", jf=None, em=None, si=None, px=None):
    e = {"at": now(), "trigger": trigger, "ok": ok, "seconds": round(time.time() - started, 1),
         "items": items, "error": error, "first": bool(ok and diff is None)}
    if jf is not None:   # 0.7.1: Jellyfin movies and shows read, matched to Plex, added
        e["jf"] = {k: int(jf.get(k) or 0) for k in ("read", "matched", "added")}
    if em is not None:   # 0.8.11: the same for Emby
        e["em"] = {k: int(em.get(k) or 0) for k in ("read", "matched", "added")}
    if si is not None:   # 0.8.13: and for Silo
        e["si"] = {k: int(si.get(k) or 0) for k in ("read", "matched", "added")}
    if px is not None:   # 0.8.13: Plex, when another server is the primary
        e["px"] = {k: int(px.get(k) or 0) for k in ("read", "matched", "added")}
    for k in ("watched", "ratings", "added", "removed"):
        lst = (diff or {}).get(k, [])
        e[k + "_n"] = len(lst)
        e[k] = lst[:40]
    return e


def add_history(entry):
    write_json(SCAN_HISTORY_PATH, ([entry] + read_json(SCAN_HISTORY_PATH, []))[:30])


def backfill_review_genres():
    changes = []
    refs = by_ref()
    for r in review_rows():
        i = refs.get(r["ref"])
        if i:
            g = "|".join(genres_of(i))
            if g != "|".join(r["genres"]):
                changes.append((g, r["ref"]))
    if changes:
        with db() as c:
            c.executemany("UPDATE reviews SET genres = ? WHERE ref = ?", changes)
            c.commit()


def _log(msg, level="info"):
    from .logs import log
    log("app", msg, level, user="", ip="")


SERVERS = (("plex", plex), ("jellyfin", jellyfin), ("emby", emby), ("silo", silo))
NAMES = {"plex": "Plex", "jellyfin": "Jellyfin", "emby": "Emby", "silo": "Silo"}
FIELD = {"plex": "px", "jellyfin": "jf", "emby": "em", "silo": "si"}   # each server's own id on a title
SEG = 1000   # the progress bar: one equal stretch per server read, so it moves forward once (0.8.13)
SERVER_CACHE = os.path.join(os.path.dirname(LIB_PATH), "scan-servers")


def fields_of(name):
    return PLEX_FIELDS if name == "plex" else dict(SERVERS)[name].SERVER.fields


class ScanError(Exception):
    """A media server failed during the scan: a plain message naming it (shown), and what went wrong (logged)."""

    def __init__(self, server, e):
        from .util import describe
        code = getattr(e, "code", None)
        name = NAMES.get(server, server)
        if code == 429:
            text = ("%s asked Reviewarr to slow down (HTTP 429, too many requests) and kept refusing after waiting. "
                    "Try again later%s." % (name, ", or raise the rate limit of Reviewarr's API key in Silo" if server == "silo" else ""))
        elif isinstance(e, jellyfin.NoLibraries):   # a fixed text, it names the server
            text = str(e)
        else:
            text = "%s: %s" % (name, safe_error(e))
        super().__init__(text)
        self.server, self.detail = server, describe(e) + (" (%s)" % getattr(e, "where", "") if getattr(e, "where", "") else "")


def primary():
    """0.8.13: the media server whose details a title shows first (Settings › Library): the admin's choice while it is
    set up or still has its titles kept, else the first server set up. Nothing else depends on it: every server's
    titles, ids, links and pictures are in the library whichever it is."""
    from .settings import load_settings
    pick = load_settings()["schedule"].get("primary") or ""
    if pick in NAMES and (dict(SERVERS)[pick].configured() or _kept_copy(pick) is not None):   # 0.8.19: not the whole copy
        return pick
    return next((n for n, m in SERVERS if m.configured()), next((n for n, _ in SERVERS if _kept_copy(n) is not None), "plex"))


def server_order():
    """The servers in the order their titles join: the primary first, then the others."""
    first = primary()
    return [first] + [n for n, _ in SERVERS if n != first]


def server_order_fields():
    return [FIELD[n] for n in server_order()]


def forgotten():
    from .settings import load_settings
    return [n for n in load_settings()["schedule"].get("forgotten") or [] if n in NAMES]


def scan_servers():
    """The media servers the scan reads (automatic and manual): the ones set up that the admin left ticked in
    Settings › Library (all of them when nothing was chosen). The others keep what their last scan found (0.8.13)."""
    from .settings import load_settings
    chosen = load_settings()["schedule"].get("servers") or []
    ready = [n for n, m in SERVERS if m.configured()]
    pick = [n for n in ready if n in chosen]
    return pick or ready


def kept_servers():
    """0.8.13: {server: {'at', 'count', 'configured', 'read'}} of every server whose titles are in the library from a
    kept copy or a scan: what Settings › Library lists, with Forget for the ones not read any more."""
    read = set(scan_servers())
    out = {}
    for name, mod in SERVERS:
        kept = _kept_copy(name)
        if kept is None:
            continue
        out[name] = dict(kept, configured=mod.configured(), read=mod.configured() and name in read)
    return out


_kept = {}


def _kept_copy(name):
    """{'at', 'titles'} of a server's kept copy, or None. 0.8.18: read again only when the file changes (its time and
    size): every visit of Settings read each copy whole (about 16 MB a server), half a second in the 0.8.17 report."""
    path = os.path.join(SERVER_CACHE, name + ".json")
    try:
        st = os.stat(path)
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        return None
    hit = _kept.get(name)
    if hit and hit[0] == stamp:
        return hit[1]
    # 0.8.19: the first visit after a restart still read every copy whole (534 ms in the 0.8.18 report): a small file
    # next to it keeps its date and count, used while the copy is the one it was written for
    meta = read_json(_meta_path(name), None)
    if isinstance(meta, dict) and meta.get("stamp") == list(stamp) and isinstance(meta.get("titles"), int):
        v = {"at": str(meta.get("at") or ""), "titles": meta["titles"]}
        _kept[name] = (stamp, v)
        return v
    d = read_json(path, None)
    v = None
    if isinstance(d, dict) and isinstance(d.get("items"), dict):
        v = {"at": str(d.get("at") or ""),
             "titles": sum(1 for i in d["items"].values() if isinstance(i, dict) and i.get("level") in ("movie", "show"))}
        _write_meta(name, path, dict(v, count=d.get("count") if isinstance(d.get("count"), int) else 0))   # a copy kept before 0.8.19: read whole once more, then never again
    _kept[name] = (stamp, v)
    return v


def _meta_path(name):
    return os.path.join(SERVER_CACHE, name + ".meta.json")


def _write_meta(name, path, v):
    try:
        st = os.stat(path)
        write_json(_meta_path(name), {"at": v["at"], "titles": v["titles"], "count": int(v.get("count") or 0), "stamp": [st.st_mtime_ns, st.st_size]})
    except (OSError, TypeError, ValueError):
        pass   # only a shortcut: without it the copy is read whole


def _segment(progress, step, name):
    """progress() of one server mapped onto its stretch of the bar. A server that gives no total (Silo) moves on an
    estimate: the number of entries its last scan read."""
    state = {"done": 0, "total": 0, "shown": 0}
    est = (read_json(_meta_path(name), None) or {}).get("count")   # 0.9.6: from the small file, not the whole copy
    est = est if isinstance(est, int) else 0

    def sub(msg, inc, total):
        if total:
            state["total"] = total
        state["done"] += inc
        t = state["total"] or est
        frac = min(1.0, state["done"] / t) if t else state["done"] / (state["done"] + 3000.0)
        now_ = int(SEG * step + SEG * min(frac, 0.99))
        with lock:
            if msg:
                scan_state["msg"] = msg
            scan_state["done"] = max(scan_state["done"], now_)
    sub.count = lambda: state["done"]
    return sub


def _save_server_cache(name, got, count):
    """What one server gave, kept so a scan that leaves it out still has its titles (and ids)."""
    try:
        os.makedirs(SERVER_CACHE, exist_ok=True)
        path, at = os.path.join(SERVER_CACHE, name + ".json"), now()
        write_json(path, {"items": got[0], "server": got[1], "count": count, "at": at})
        _write_meta(name, path, {"at": at, "count": count, "titles": sum(1 for i in got[0].values() if isinstance(i, dict) and i.get("level") in ("movie", "show"))})
    except (OSError, TypeError, ValueError) as e:
        _log("Could not keep the %s scan for later: %s" % (NAMES[name], e), "warn")


def _server_cache(name):
    d = read_json(os.path.join(SERVER_CACHE, name + ".json"), None)
    if not isinstance(d, dict) or not isinstance(d.get("items"), dict):
        return None
    items = {k: v for k, v in d["items"].items() if isinstance(v, dict) and v.get("key") == k and v.get("level") in
             ("movie", "show", "season", "episode")}
    if name == "plex":   # a copy written before 0.8.13: the Plex id was the key
        for i in items.values():
            i.setdefault("px", i["key"])
    return items, str(d.get("server") or "")


def drop_server_cache(name):
    """Forget one server's kept titles (0.8.13, Settings › Library › Forget): the next scan builds the library
    without them."""
    for path in (os.path.join(SERVER_CACHE, name + ".json"), _meta_path(name)):
        try:
            os.remove(path)
        except FileNotFoundError:
            pass


def start_scan(include_episodes, trigger, fresh=False):
    with lock:
        if scan_state["status"] == "running":
            return False
        scan_state.update(status="running", msg="Starting...", done=0, total=0)
    threading.Thread(target=scan, args=(include_episodes, trigger, fresh), daemon=True).start()
    return True


def _plan(fresh):
    """[(server, 'read' | 'kept')] in the order their titles join (primary first). fresh ("Start the library again"):
    every server set up is read, the kept copies of the others go."""
    lost = forgotten()
    read = [n for n, m in SERVERS if m.configured()] if fresh else scan_servers()
    # a server left out but never read before (no copy kept) is read now: leaving it out must never drop its titles
    read += [n for n, m in SERVERS if m.configured() and n not in read and n not in lost and _server_cache(n) is None]
    out = []
    for name in server_order():
        if name in read:
            out.append((name, "read"))
        elif not fresh and name not in lost and _server_cache(name) is not None:
            out.append((name, "kept"))   # 0.8.13: left out, or no longer set up: its titles stay until Forget
    return out


def scan(include_episodes=True, trigger="manual", fresh=False):
    """0.9.6: the scan, then the memory it needed goes back to the system (for a while it holds the library more than once)."""
    try:
        _scan(include_episodes, trigger, fresh)
    finally:
        by_ref()          # these would keep the library of before until the next page asks
        by_imdb_index()
        marks()
        give_back()


def _half(what, e):
    """A last step of the scan that broke: the titles are saved, the log says what is missing."""
    from .scheduler import failed
    failed("scan, " + what, e)


def _scan(include_episodes, trigger, fresh):
    started = time.time()

    def progress(msg, inc, total):
        with lock:
            if msg:
                scan_state["msg"] = msg
            if total is not None:
                scan_state["total"] = total
            scan_state["done"] += inc
    try:
        with lock:
            scan_state.update(status="running", msg="Connecting to the media server...", done=0, total=0)
        from . import keys
        if lib["items"] and lib.get("keys") != keys.VERSION:   # never new keys over data still kept under the old ones
            try:
                keys.migrate(lib)
            except Exception as e:  # noqa: BLE001
                raise RuntimeError("The library could not move to its new keys (%s): nothing was changed. See the event log." % safe_error(e)) from e
        items, ids = {}, {"plex": "", "jellyfin": "", "emby": "", "silo": ""}
        stats = {}   # server -> (read, matched, added) of the servers after the first
        notes = []   # servers not read now (their last scan is used)
        seen = {}    # share_texts
        plan = _plan(fresh)
        with lock:
            scan_state["total"] = SEG * max(1, sum(1 for _, how in plan if how == "read"))
        step = 0
        for name, how in plan:
            mod = dict(SERVERS)[name]
            if how == "read":
                sub = _segment(progress, step, name)
                step += 1
                try:
                    got = mod.scan_items(include_episodes, sub)
                except Exception as e:  # noqa: BLE001
                    raise ScanError(name, e) from e
                if name == "plex":
                    for i in got[0].values():
                        i.setdefault("px", i["key"])
                _save_server_cache(name, got, sub.count())
            else:
                got = _server_cache(name)
                notes.append(("%s not read (its last scan kept)" if mod.configured() else
                              "%s no longer set up (its titles kept until you forget it)") % NAMES[name])
            its, ids[name] = got
            share_texts(its, seen)
            try:   # 0.8.14 Fix match on the server's own copy, before the servers are joined
                from . import fixmatch
                fixmatch.apply_raw(FIELD[name], its)
            except Exception as e:  # noqa: BLE001
                _log("Could not apply the matches fixed by hand to %s: %s" % (NAMES[name], safe_error(e)), "warn")
            stats[name] = merge_jellyfin(items, its, fields_of(name))
            got = its = None   # its titles are in items now: not kept while the next server is read
        seen = None
        if fresh:   # the kept copies of servers no longer set up go with the old library
            for name, _ in SERVERS:
                if not dict(SERVERS)[name].configured():
                    drop_server_cache(name)
        before = {"plex": lib.get("machine"), "jellyfin": lib.get("jf_server"), "emby": lib.get("em_server"), "silo": ids["silo"]}
        same = [FIELD[n] for n in ids if ids[n] and ids[n] == before[n]]   # a server id only joins the same server's titles
        items, _moved = keys.assign(items, lib["items"], server_order_fields(), same)
        try:   # 0.8.13 Fix match: titles matched by hand keep their match across scans
            from . import fixmatch
            fixmatch.apply(items)
        except Exception as e:  # noqa: BLE001
            _log("Could not apply the matches fixed by hand: %s" % safe_error(e), "warn")
        machine, jf_server, em_server = ids["plex"], ids["jellyfin"], ids["emby"]
        first = plan[0][0] if plan else ""
        stats.pop(first, None)
        jf_stats, em_stats, si_stats, px_stats = stats.get("jellyfin"), stats.get("emby"), stats.get("silo"), stats.get("plex")
        countries_from_tmdb(items)
        finalize(items)
        try:   # 0.8.13 fix: a title given another key by this scan takes its data along
            n = keys.follow(lib["items"], items)
            if n:
                _log("%d titles changed key in this scan: their reviews, notes, plays and pictures followed" % n)
        except Exception as e:  # noqa: BLE001
            _log("Could not move the data of titles that changed key: %s" % safe_error(e), "warn")
        diff = diff_libs(lib["items"], items)
        mark_new(lib["items"], items, now(), split=bool(lib.get("split")))
        lib["split"] = 1
        msg = "Scan complete: %d items" % len(items)
        if diff:
            parts = ["%d %s" % (len(diff[k]), label) for k, label in
                     (("watched", "newly watched"), ("ratings", "rating changes"), ("added", "new titles")) if diff[k]]
            if parts:
                msg += " · " + ", ".join(parts)
        for name, st in (("plex", px_stats), ("jellyfin", jf_stats), ("emby", em_stats), ("silo", si_stats)):
            if st is not None:   # 0.7.1: what each server after the first added, so a wrong setup is visible
                msg += " · %s: %d movies and shows, %d also on another server, %d only on %s" % (
                    NAMES[name], st["read"], st["matched"], st["added"], NAMES[name])
        if notes:
            msg += " · " + ", ".join(notes)
        with lock:
            lib.update(scanned_at=now(), machine=machine, jf_server=jf_server, em_server=em_server, items=items, keys=keys.VERSION)
            share_texts(items)
            save_lib()
            try:   # 0.8.3: titles added by hand that reached the library move there
                from . import manual
                manual.absorb(items)
            except Exception as e:  # noqa: BLE001
                _half("titles added by hand", e)
            try:
                backfill_review_genres()
            except Exception as e:  # noqa: BLE001
                _half("genres of the reviews", e)
            try:
                add_history(history_entry(trigger, started, True, len(items), diff, jf=jf_stats, em=em_stats, si=si_stats, px=px_stats))
            except Exception as e:  # noqa: BLE001
                _half("history of the scans", e)
            scan_state.update(status="done", msg=msg)
            scan_state["total"] = max(scan_state["total"], scan_state["done"])
        _log("%s (%s, %.0f s)" % (msg, trigger, time.time() - started))
        try:   # 0.8.4: the local artwork folder against the new library (outside the lock: it reads the disk)
            from . import localart
            localart.rescan()
        except Exception:  # noqa: BLE001
            pass
        try:   # 0.8.13: the plays of the viewing history follow the keys of the new library
            from contextlib import closing as _closing
            from .tautulli import hdb, reset_counts
            from .tracearr import remap
            with _closing(hdb()) as c:
                if remap(c):
                    from .playlog import mark_dups
                    mark_dups(c)   # new keys can join or split copies of one play
                    c.commit()
                    reset_counts()
        except Exception as e:  # noqa: BLE001
            _log("Could not update the plays to the new library: %s" % safe_error(e), "warn")
        try:   # 0.7.3: then each user's own account, against the new library
            from .medialinks import read_all
            read_all()
        except Exception:  # noqa: BLE001
            pass
        try:   # 0.8.8: requested titles that reached the library: "Ready to watch"
            from .reqs import in_library
            in_library()
        except Exception:  # noqa: BLE001
            pass
    except Exception as e:  # noqa: BLE001
        err = str(e) if isinstance(e, ScanError) else safe_error(e)
        if isinstance(e, ScanError) and e.detail:
            _log("Scan failed (%s), %s: %s" % (trigger, NAMES.get(e.server, e.server), e.detail), "warn")
        _log("Scan failed (%s): %s" % (trigger, err), "error")
        with lock:
            try:
                add_history(history_entry(trigger, started, False, error=err))
            except Exception:  # noqa: BLE001
                pass
            scan_state.update(status="error", msg=err)
