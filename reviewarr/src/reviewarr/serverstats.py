"""0.8.14 Media hub › Servers (admins): each media server's activity over 7, 30 or
90 days. Silo gives its own numbers (/admin/stats/top-activity and /admin/stats/playback-activity, with the admin key,
up to 30 days); every server (Silo at 90 days too) is also counted from Reviewarr's own viewing history (the plays
table: Tracearr, Tautulli or the built-in history), which knows the server, the person and direct play / transcode.
A server whose plays no history records says so. Kept 10 minutes."""
import re
import threading
import time
from collections import Counter, defaultdict
from contextlib import closing

from .logs import log
from .util import safe_error

SERVERS = ("plex", "jellyfin", "emby", "silo")
NAMES = {"plex": "Plex", "jellyfin": "Jellyfin", "emby": "Emby", "silo": "Silo"}
DAYS = (7, 30, 90, 365, 0)   # 0.8.17: a year and all time too; 0 = all time
KEEP = 600
_lock = threading.Lock()
_cache = {}   # (server, days) -> (at, value)


def available():
    """[{server, name}] of the media servers set up, in the library's order."""
    from . import emby, jellyfin, plex, silo
    mods = {"plex": plex, "jellyfin": jellyfin, "emby": emby, "silo": silo}
    return [{"server": s, "name": NAMES[s]} for s in SERVERS if mods[s].configured()]


def _method(decision):
    d = (decision or "").lower()
    if "transcode" in d:
        return "transcode"
    if "stream" in d or "remux" in d or "copy" in d:
        return "direct stream"
    if "direct" in d:
        return "direct play"
    return "unknown"


def _label(r, items):
    """(library key or '', label, group: movies / shows / anime) of a play's movie or show."""
    if r["media_type"] == "movie":
        i = items.get(r["rating_key"]) or {}
        return r["rating_key"] if i else "", i.get("label") or r["title"] or "?", "anime" if i.get("anime") else "movies"
    k = r["grand_key"] or (items.get(r["rating_key"]) or {}).get("show_key") or ""
    i = items.get(k) or {}
    return (k if i else ""), i.get("label") or r["show_title"] or r["title"] or "?", "anime" if i.get("anime") else "shows"


GROUPS = ("movies", "shows", "anime")
TOP = 5


def _split(titles):
    """{movies: [...], shows: [...], anime: [...]}: the top five of each, so the shows' many episodes never hide the
    movies."""
    out = {g: [] for g in GROUPS}
    for t in sorted(titles, key=lambda x: -x["plays"]):
        g = out.get(t.get("group") or "movies")
        if g is not None and len(g) < TOP:
            g.append({k: t[k] for k in ("title", "key", "plays", "hours")})
    return out


REWATCH = 6 * 3600   # 0.8.15: the same title finished again by the same person within 6 hours is one view
CROSS = 24 * 3600    # 0.8.16: ... and within a day when it was on another server (a watched mark copied there)


def _finished(r):
    """0.8.15: a play counts in the most watched only when it reached the end (the server's watched mark, or
    the percentage the viewing history uses): a pause, a stop and a start again (Moonfin closes a paused player) are
    parts of one view, not views of their own."""
    from .playlog import WATCHED_PCT
    return bool(r.get("watched")) or int(r.get("percent") or 0) >= WATCHED_PCT


def from_history(server, days):
    """The server's plays of the period, from Reviewarr's viewing history (server 'all': every server)."""
    from .history import owners
    from .library import lib
    from .playlog import account_names
    from .tautulli import hdb
    since = int(time.time()) - days * 86400 if days else 0
    # Tautulli knows only Plex and writes no server type
    where = ("? = 'all'" if server == "all" else "server_type = ?" if server != "plex"
             else "(server_type = ? OR (server_type = '' AND source IN ('tautulli', '')))")
    sql = ("SELECT user_id, user, media_type, rating_key, grand_key, title, show_title, started, COALESCE(real, duration), decision, player, platform, server_type, source, "
           "watched, percent, part "
           "FROM plays WHERE dup = 0 AND started >= ? AND %s" % where)  # nosec B608 (fixed text, placeholders)
    with closing(hdb()) as c:
        cols = ("user_id", "user", "media_type", "rating_key", "grand_key", "title", "show_title", "started", "duration", "decision", "player", "platform",
                "server_type", "source", "watched", "percent", "part")
        rows = [dict(zip(cols, x)) for x in c.execute(sql, (since, server))]
    items = lib.get("items") or {}
    own, names = owners(), account_names()
    methods, titles, people, players, per = Counter(), defaultdict(lambda: [0, 0, "", "", set()]), defaultdict(lambda: [0, 0]), Counter(), Counter()
    day_ago = time.time() - 86400
    active = set()
    done = {}   # 0.8.15: (person, title) -> (when it was last finished, on which server)
    for r in sorted(rows, key=lambda x: x["started"] or 0):
        methods[_method(r["decision"])] += 1
        key, label, group = _label(r, items)
        who = own.get(r["user_id"]) or names.get(r["user_id"]) or r["user"] or "?"
        t = titles[(group, label)]
        t[1] += int(r["duration"] or 0)
        t[2] = t[2] or key
        t[3] = group
        if _finished(r) and not r["part"]:   # 0.9.0 part: a view resumed later; the most watched count whole views only: a movie or an episode watched to the end
            # 0.8.16: one person (all their accounts) and one title: finished again on the same server
            # within 6 hours, or on another server within a day (a watched mark copied there), is the same view
            plain = re.sub(r"\s*\(\d{4}\)$", "", str(label)).strip().lower()   # "Wildwood (2026)" on one server, "Wildwood" on the other
            k = (who, plain, str(r["title"] or "").strip().lower() if r["media_type"] == "episode" else "")
            at, srv = r["started"] or 0, r["server_type"] or r["source"]
            last = done.get(k)
            if not last or at - last[0] >= (REWATCH if last[1] == srv else CROSS):
                t[0] += 1
                t[4].add(who)   # 0.8.17: how many people, for Spotlight (counts only, never who)
            done[k] = (at, srv)
        per[NAMES.get(r["server_type"]) or ("Plex" if r["source"] in ("tautulli", "") else "Other")] += 1
        people[who][0] += 1
        people[who][1] += int(r["duration"] or 0)
        if (r["started"] or 0) >= day_ago:
            active.add(who)
        p = r["player"] or r["platform"]
        if p:
            players[p[:40]] += 1
    n = len(rows)
    known = sum(v for k, v in methods.items() if k != "unknown")
    return {"source": "history", "plays": n, "hours": round(sum(int(r["duration"] or 0) for r in rows) / 3600, 1),
            "active_24h": len(active), "people": len(people),
            "transcoded": round(100 * methods["transcode"] / known) if known else None,
            "methods": [{"name": k, "plays": v} for k, v in methods.most_common()],
            "top": _split([{"title": k[1], "key": v[2], "plays": v[0], "hours": round(v[1] / 3600, 1), "group": v[3]} for k, v in titles.items() if v[0]]),
            "servers": [{"name": k, "plays": v} for k, v in per.most_common()] if server == "all" else [],
            "top_people": [{"name": k, "plays": v[0], "hours": round(v[1] / 3600, 1)} for k, v in sorted(people.items(), key=lambda kv: -kv[1][0])[:10]],
            "players": [{"name": k, "plays": v} for k, v in players.most_common(6)],
            "popular": [{"title": k[1], "key": v[2], "views": v[0], "people": len(v[4])}
                        for k, v in sorted(titles.items(), key=lambda kv: (-len(kv[1][4]), -kv[1][0]))[:20] if v[0]]}


def from_silo(days):
    """Silo's own numbers (admin key), up to 30 days."""
    from . import silo
    from .library import lib
    d = max(1, min(30, days))
    top = silo.SERVER.request("/admin/stats/top-activity", [("days", d), ("limit", 25)], timeout=20)
    act = silo.SERVER.request("/admin/stats/playback-activity", [("hours", d * 24)], timeout=20)
    num = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0  # noqa: E731
    by_si = {str(i["si"]): i for i in (lib.get("items") or {}).values() if i.get("si") and i.get("level") in ("movie", "show", "episode")}
    titles = []
    for t in (top.get("titles") or [])[:25]:
        if not isinstance(t, dict):
            continue
        i = by_si.get(str(t.get("media_item_id") or ""))
        if i and i.get("level") == "episode":
            i = (lib.get("items") or {}).get(i.get("show_key") or "") or i
        movie = (i or {}).get("level") == "movie" if i else str(t.get("media_type") or "").lower() == "movie"
        titles.append({"title": str((i or {}).get("label") or t.get("title") or "?")[:200], "key": (i or {}).get("key", ""),
                       "plays": int(num(t.get("plays"))), "hours": round(num(t.get("total_seconds")) / 3600, 1),
                       "group": "anime" if (i or {}).get("anime") else "movies" if movie else "shows"})
    people = [{"name": str(p.get("profile_name") or p.get("username") or "?")[:80], "plays": int(num(p.get("plays"))),
               "hours": round(num(p.get("total_seconds")) / 3600, 1)} for p in (top.get("profiles") or [])[:10] if isinstance(p, dict)]
    m = Counter()
    for b in act.get("buckets") or []:
        if isinstance(b, dict):
            m["direct play"] += int(num(b.get("direct")))
            m["direct stream"] += int(num(b.get("remux")))
            m["transcode"] += int(num(b.get("transcode")))
    rel = act.get("reliability") if isinstance(act.get("reliability"), dict) else {}
    total = sum(m.values())
    rate = rel.get("completion_rate")
    return {"source": "silo", "days": d, "plays": int(num(rel.get("sessions_started"))) or total,
            "active_24h": int(num(act.get("profiles_active_24h"))), "people": int(num(rel.get("unique_profiles"))) or len(people),
            "completed": round(100 * rate if rate <= 1 else rate) if isinstance(rate, (int, float)) and not isinstance(rate, bool) else None,
            "transcoded": round(100 * m["transcode"] / total) if total else None,
            "methods": [{"name": k, "plays": v} for k, v in m.most_common() if v], "top": _split(titles), "top_people": people,
            "players": [], "servers": []}


def stats(server, days, fresh=False):
    """{server, name, days, ...numbers} or {error}. Silo up to 30 days from Silo itself, else the viewing history."""
    if server == "all":
        name = "All servers"
    else:
        name = NAMES[server]
    k = (server, days)
    with _lock:
        hit = _cache.get(k)
    if hit and not fresh and time.time() - hit[0] < KEEP:
        return hit[1]
    try:
        if server == "silo" and 0 < days <= 30:
            try:
                v = from_silo(days)
                # 0.9.0: Silo counts every start, so a film resumed twice was "3 plays": the most watched
                # come from the viewing history, which knows what was finished, when it has Silo's plays
                h = from_history(server, days)
                if h["plays"]:
                    v.update(top=h["top"], views=True)
            except Exception as e:  # noqa: BLE001  Silo away: its plays in the history still count
                log("app", "Silo statistics: %s" % safe_error(e), "warn")
                v = dict(from_history(server, days), note="Silo did not answer: counted from the viewing history")
        else:
            v = from_history(server, days)
            if not v["plays"]:
                v["note"] = ("No viewing history records plays for this period (Settings › Viewing history)." if server == "all" else
                             "No viewing history records the plays of %s for this period (Settings › Viewing history)." % name)
    except Exception as e:  # noqa: BLE001
        log("app", "Statistics of %s: %s" % (name, safe_error(e)), "warn")
        return {"server": server, "name": name, "days": days, "error": "Could not read them: " + safe_error(e)}
    v.update(server=server, name=name, days=days)
    with _lock:
        if len(_cache) > 40:
            _cache.clear()
        _cache[k] = (time.time(), v)
    return v


ROW_PEOPLE, ROW_EACH, ROW_TITLES = 3, 2, 3   # 0.9.8: who watched something, who finished each title, how many titles


def most_watched(days=7, n=12):
    """0.8.17 Spotlight › Most watched on the servers (for everyone): the titles most people finished in
    the last days, every server together, from Reviewarr's viewing history. Counts only: never who watched. 0.9.8: empty
    unless enough people watched enough of the same titles: with fewer, the row would say what one person watched."""
    k = ("spotlight", days)
    with _lock:
        hit = _cache.get(k)
    if hit and time.time() - hit[0] < KEEP:
        return hit[1]
    try:
        v = from_history("all", days)
        out = {"people": v.get("people", 0), "items": [x for x in v.get("popular") or [] if x["key"] and x["people"] >= ROW_EACH][:n]}
        if out["people"] < ROW_PEOPLE or len(out["items"]) < ROW_TITLES:
            out = {"people": 0, "items": []}
    except Exception:  # noqa: BLE001  a bonus row never breaks Spotlight
        out = {"people": 0, "items": []}
    with _lock:
        _cache[k] = (time.time(), out)
    return out
