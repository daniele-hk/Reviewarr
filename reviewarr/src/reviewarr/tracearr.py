"""0.8.10 Tracearr: the other source of the viewing history (Plex, Jellyfin, Emby), next to Tautulli and never with it.

Read-only: every call is a GET of Tracearr's public API v2 with the admin's key (Bearer, kept in secretbox), through
util.urlopen (netguard, the configured address only). The plays go to the same table as Tautulli's (tautulli.hdb), so
Stats, To review dates, "last watched" and Library care read them unchanged; switching the source empties that table
and reads the history again from the new one.

Also read: the identities (who is who on every server; names only, never the emails), the servers' health, who watched
a title (admins), and the account alerts (Tracearr's "violations": severity, rule, who, server, when; never the IP
address or the raw evidence)."""
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing
from datetime import datetime, timedelta, timezone

from .secretbox import get_secret
from .settings import integ, load_settings, update_section
from .util import now, safe_error
from .util import urlopen as _urlopen

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
SOURCES = ("tautulli", "tracearr", "none")   # 0.8.13 "none": only the plays Reviewarr records itself
PAGE = 100
MAX_PAGES = 3000          # 300 000 plays: a safety stop, never reached by a home server
GAP = 0.3                 # seconds between two calls: Tracearr gives every app on the key 240 a minute together
SEVERITIES = ("low", "warning", "high")
WINDOWS = ("all_time", "last_30", "last_7")
sync_lock = threading.Lock()
_call_lock = threading.Lock()
_last_call = [0.0]
_next = [0.0]


class TracearrError(Exception):
    pass


def tracearr_on():
    return bool(integ("tracearr_url") and get_secret("tracearr_key"))


def source():
    """Which source the viewing history comes from now: "tautulli", "tracearr" or "" (none). Only one at a time: the
    admin's choice (Integrations); with no choice made, Tautulli when it is set up (as before 0.8.10), else Tracearr."""
    from .tautulli import tautulli_on
    chosen = load_settings()["watch"].get("source") or ""
    if chosen == "none":
        return ""
    if chosen == "tracearr":
        return "tracearr" if tracearr_on() else ""
    if chosen == "tautulli":
        return "tautulli" if tautulli_on() else ""
    return "tautulli" if tautulli_on() else "tracearr" if tracearr_on() else ""


# ---------------------------------------------------------------- the client
def _str(v, n=200):
    return str(v)[:n] if isinstance(v, (str, int, float)) and not isinstance(v, bool) else ""


REV = 2   # of the whole reading: a lower one in the settings = everything is read again


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and abs(v) < 2 ** 53 else None


def tr_get(path, params=None, timeout=30, wait_ok=False):
    """GET /api/v2/public<path>; the answer as JSON. Errors are short sentences (TracearrError), never the key."""
    q = ("?" + urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v not in (None, "")})) if params else ""
    req = urllib.request.Request(integ("tracearr_url").rstrip("/") + "/api/v2/public" + path + q,
                                 headers={"Authorization": "Bearer " + get_secret("tracearr_key"), "Accept": "application/json"})
    for attempt in (1, 2):
        with _call_lock:   # one call at a time, a little apart
            pause = _last_call[0] + GAP - time.time()
            if pause > 0:
                time.sleep(pause)
            _last_call[0] = time.time()
        try:
            with _urlopen(req, timeout=timeout, max_bytes=16 * 1024 * 1024) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429 and wait_ok and attempt == 1:   # the key's shared budget: wait as asked (at most 30 s), once
                try:
                    after = min(30, max(1, int(e.headers.get("Retry-After") or 10)))
                except (TypeError, ValueError):
                    after = 10
                time.sleep(after)
                continue
            if e.code in (401, 403):
                raise TracearrError("Tracearr refused the API key") from None
            if e.code == 429:
                raise TracearrError("Tracearr is busy (too many requests on this key): try again in a minute") from None
            raise TracearrError("Tracearr answered HTTP %s" % e.code) from None
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as e:
            raise TracearrError(safe_error(e, "Could not reach Tracearr: ")) from None
    raise TracearrError("Tracearr is busy: try again in a minute")


def _pages(path, params, wait_ok=True, limit=MAX_PAGES):
    cursor = None
    for _ in range(limit):
        d = tr_get(path, dict(params, cursor=cursor), wait_ok=wait_ok) or {}
        rows = d.get("data") if isinstance(d, dict) else None
        if not isinstance(rows, list):
            raise TracearrError("Tracearr sent an answer Reviewarr does not understand")
        yield from (r for r in rows if isinstance(r, dict))
        cursor = (d.get("meta") or {}).get("nextCursor") if isinstance(d.get("meta"), dict) else None
        if not cursor or not rows:
            return


# ---------------------------------------------------------------- the history
def _ts(iso):
    try:
        return int(datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp())
    except (TypeError, ValueError):
        return 0


def row_id(chain_id):
    """The chain id (a uuid) as the integer key of the plays table (60 bits of it)."""
    return int(chain_id.replace("-", "")[:15], 16)


def _raw(v):
    return _str(v, 80) if v not in (None, "") else ""


def _height(v):
    """A video height as a resolution label ('2160p', '1080p'...), or ''."""
    n = _int(v)
    return "%dp" % n if n and 0 < n < 10000 else ""


def play_row(r):
    """One Tracearr play as a row of the plays table, or None (not a movie / episode, or no id)."""
    cid = str(r.get("id") or "").lower()
    if r.get("media_type") not in ("movie", "episode") or not UUID.fullmatch(cid):
        return None
    user = r.get("user") if isinstance(r.get("user"), dict) else {}
    uid = str(user.get("id") or "").lower()
    pct = r.get("percent_complete")
    return {
        "row_id": row_id(cid), "user_id": uid if UUID.fullmatch(uid) else "", "user": _str(user.get("username"), 80),
        "media_type": r["media_type"], "title": _str(r.get("media_title")), "show_title": _str(r.get("show_title")),
        "year": _str(r.get("year"), 4), "started": _ts(r.get("started_at")),
        "duration": max(0, int((_int(r.get("duration_ms")) or 0) / 1000)),
        "percent": int(pct) if isinstance(pct, (int, float)) and not isinstance(pct, bool) else 0,
        "watched": 1 if r.get("watched") is True else 0,
        "device": _str(r.get("device") or r.get("product"), 80), "platform": _str(r.get("platform"), 60),
        # 0.8.13: the player app (Plex for Windows...), direct play / transcode, and the quality of the file and of the stream
        "player": _str(r.get("product") or r.get("player"), 80),
        "decision": {"directplay": "direct play", "copy": "direct stream", "transcode": "transcode"}.get(
            _str(r.get("video_decision"), 20).lower(), "transcode" if r.get("is_transcode") is True else ""),
        "src_res": _height(r.get("source_video_height")), "vcodec": _str(r.get("source_video_codec_display") or r.get("source_video_codec"), 20),
        "scodec": _str(r.get("stream_video_codec_display") or r.get("stream_video_codec"), 20),
        "server": _str(r.get("server_name"), 80), "server_type": _str(r.get("server_type"), 12),
        "segments": max(1, _int(r.get("segment_count")) or 1),
        "resolution": _height((r.get("stream_video_details") or {}).get("height") if isinstance(r.get("stream_video_details"), dict) else None)
        or _str(r.get("resolution"), 10),
        "raw_key": _raw(r.get("rating_key")), "raw_parent": _raw(r.get("parent_rating_key")), "raw_grand": _raw(r.get("grandparent_rating_key")),
    }


def _key_maps():
    """{jellyfin id: library key} of the titles on Jellyfin; 0.8.11: {'em:' + emby id: library key} for Emby's;
    0.8.13: 'si:' for Silo's and 'px:' for Plex's (a title's key no longer is its Plex id)."""
    from .library import lib
    from .keys import copies
    out = {}
    for i in (lib.get("items") or {}).values():
        for f, p in (("jf", ""), ("px", "px:"), ("em", "em:"), ("si", "si:")):
            if i.get(f):
                for x in copies(i, f):   # 0.9.8: every copy of the title on that server
                    out[p + x] = i["key"]
    return out


def keys_for(server_type, raw, jfmap):
    """The library key of a server's own id, through the titles that carry it: Jellyfin ids, else 'jf<id>' (not in
    the library); Emby (0.8.11) the title that has that Emby id (map key 'em:<id>'), else 'em<id>'; 0.8.13 Plex the
    same way (map key 'px:<ratingKey>'), else 'px<ratingKey>'."""
    if not raw:
        return ""
    if server_type == "jellyfin":
        from .jellyfin import clean_id, key_of
        jid = clean_id(raw)
        return jfmap.get(jid) or (key_of(jid) if jid else "")
    if server_type == "emby":
        from . import emby
        eid = emby.clean_id(raw)
        return jfmap.get("em:" + eid) or (emby.key_of(eid) if eid else "")
    if server_type == "silo":   # 0.8.13: Silo content ids; a season as Tracearr writes it, '<series>/season/<n>'
        from . import silo
        sid = silo.season_of(raw) or silo.clean_id(raw)
        return jfmap.get("si:" + sid) or (silo.key_of(sid) if sid else "")
    if server_type == "plex":
        from .plex import KEY
        return jfmap.get("px:" + raw) or ("px" + raw if KEY.fullmatch(raw) else "")
    return ""


def remap(c):
    """Give every play the keys of the library as it is now (a later scan may give a title another key or join it
    to another server). 0.8.13: Plex plays too (Tautulli's and Tracearr's)."""
    jfmap = _key_maps()
    rows = c.execute("SELECT row_id, server_type, raw_key, raw_parent, raw_grand, rating_key, parent_key, grand_key FROM plays "
                     "WHERE server_type IN ('plex', 'jellyfin', 'emby', 'silo') AND raw_key != ''").fetchall()
    changed = []
    for rid, st, rk, rp, rg, k, p, g in rows:
        new = (keys_for(st, rk, jfmap), keys_for(st, rp, jfmap), keys_for(st, rg, jfmap))
        if new != (k, p, g):
            changed.append(new + (rid,))
    if changed:
        c.executemany("UPDATE plays SET rating_key = ?, parent_key = ?, grand_key = ? WHERE row_id = ?", changed)
    return len(changed)


def store(c, rows, ended=None):
    """Insert or replace plays (rows of play_row). Returns how many were new and newly watched; the ids of these go in `ended`."""
    jfmap = _key_maps()
    new = new_watched = 0
    for r in rows:
        before = c.execute("SELECT watched FROM plays WHERE row_id = ?", (r["row_id"],)).fetchone()
        c.execute("INSERT OR REPLACE INTO plays (row_id, user_id, user, media_type, rating_key, parent_key, grand_key, title, show_title, "
                  "year, started, duration, percent, watched, device, platform, server, server_type, raw_key, raw_parent, raw_grand, segments, resolution, "
                  "player, decision, src_res, vcodec, scodec, source) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'tracearr')", (
                      r["row_id"], r["user_id"], r["user"], r["media_type"], keys_for(r["server_type"], r["raw_key"], jfmap),
                      keys_for(r["server_type"], r["raw_parent"], jfmap), keys_for(r["server_type"], r["raw_grand"], jfmap),
                      r["title"], r["show_title"], r["year"], r["started"], r["duration"], r["percent"], r["watched"],
                      r["device"], r["platform"], r["server"], r["server_type"], r["raw_key"], r["raw_parent"], r["raw_grand"],
                      r["segments"], r["resolution"], r.get("player", ""), r.get("decision", ""), r.get("src_res", ""),
                      r.get("vcodec", ""), r.get("scodec", "")))
        new += before is None
        if r["watched"] and not (before and before[0]):
            new_watched += 1
            if ended is not None:
                ended.append(r["row_id"])
    return new, new_watched


def identity_row(u):
    """An identity as Reviewarr keeps it: id, name and the server accounts' names. The email is never kept."""
    uid = str(u.get("id") or "").lower()
    if not UUID.fullmatch(uid):
        return None
    accounts = [{"type": _str(a.get("server_type"), 12), "name": _str(a.get("username"), 80), "removed": bool(a.get("removed_at"))}
                for a in (u.get("accounts") or []) if isinstance(a, dict)][:20]
    from .srvpeople import plain_name   # of an email only what is before the @
    return {"id": uid, "name": plain_name(_str(u.get("identity_name") or u.get("username"), 80)) or uid[:8],
            "plex": _str(u.get("plex_account_id"), 20) if re.fullmatch(r"\d{1,20}", str(u.get("plex_account_id") or "")) else "",
            "accounts": accounts}


def server_row(s):
    return {"id": _str(s.get("server_id"), 40), "name": _str(s.get("server_name"), 80), "type": _str(s.get("server_type"), 12),
            "status": s.get("status") if s.get("status") in ("up", "down", "unknown") else "unknown",
            "reason": "unauthorized" if s.get("reason") == "unauthorized" else "", "historical": bool(s.get("historical")),
            "version": _str(s.get("version"), 30), "playing": _int(s.get("active_streams")) or 0}


def _autolink(idents):
    """A user who linked their Plex account (or whose Tautulli user is their Plex account) gets the Tracearr identity
    of the same Plex account, when they have none yet: the same person, proven by the Plex sign-in."""
    from .db import db
    from .logs import log
    by_plex = {i["plex"]: i["id"] for i in idents if i.get("plex")}
    if not by_plex:
        return
    with db() as c:
        rows = c.execute("SELECT username, tautulli_user FROM users WHERE COALESCE(tracearr_user, '') = '' AND COALESCE(tautulli_user, '') != ''").fetchall()
        for name, plex_id in rows:
            if plex_id in by_plex:
                c.execute("UPDATE users SET tracearr_user = ? WHERE username = ?", (by_plex[plex_id], name))
                log("security", "Tracearr history of %s linked through their Plex account" % name, user="", ip="")
        c.commit()


def _new_people(idents):
    """Admins get a bell notice when people appear on the servers that are not Reviewarr users yet (once each)."""
    from .db import db
    from .notify import event
    cfg = load_settings()["tracearr"]
    ids = [i["id"] for i in idents if any(not a["removed"] for a in i["accounts"])]
    known = set(cfg.get("known") or [])
    update_section("tracearr", known=sorted(known | set(ids))[:5000])
    if not known or not cfg.get("new_notify"):
        return   # the first read only remembers who is there
    with db() as c:
        linked = {t for (t,) in c.execute("SELECT tracearr_user FROM users WHERE COALESCE(tracearr_user, '') != ''")}
        admins = [u for u, role in c.execute("SELECT username, role FROM users").fetchall() if role == "admin"]
    fresh = [i for i in idents if i["id"] in set(ids) - known and i["id"] not in linked]
    if not fresh:
        return
    names = ", ".join(i["name"] for i in fresh[:5]) + (" and %d more" % (len(fresh) - 5) if len(fresh) > 5 else "")
    for a in admins:
        event(a, "care", "%d new %s on your servers" % (len(fresh), "person" if len(fresh) == 1 else "people"),
              "%s: Settings › Users › Import from Tracearr" % names, "#/settings/users", "trnew:" + ",".join(sorted(i["id"] for i in fresh))[:200])


def sync(full=False):
    from .tautulli import SCANNED_MAX, hdb, reset_counts
    if source() != "tracearr" or not sync_lock.acquire(blocking=False):
        return None
    try:
        fetched = new = new_watched = 0
        ended = []
        with closing(hdb()) as c:
            last = c.execute("SELECT MAX(started) FROM plays WHERE source != 'builtin'").fetchone()[0]   # 0.8.13: its own plays only
            if c.execute("SELECT COUNT(*) FROM plays WHERE segments IS NULL").fetchone()[0]:
                full = True   # 0.8.10: plays read before the sittings were kept: read everything again once
            if (load_settings()["tracearr"].get("rev") or 0) < REV:
                full = True   # 0.8.13: player, direct play / transcode and quality were not kept before: read everything once
            since = (datetime.fromtimestamp(last, timezone.utc) - timedelta(days=2)).strftime("%Y-%m-%d") if last and not full else ""
            batch, partial = [], False   # 0.9.8: as in tautulli_sync: nothing stays locked while Tracearr answers
            for kind in ("movie", "episode"):
                for r in _pages("/history", {"pageSize": PAGE, "media_type": kind, "since": since}):
                    fetched += 1
                    row = play_row(r)
                    if row:
                        batch.append(row)
                    if len(batch) >= 500:
                        if not partial:
                            update_section("tracearr", rev=0)
                            partial = True
                        n, w = store(c, batch, ended)
                        c.commit()
                        new, new_watched, batch = new + n, new_watched + w, []
            if batch:
                n, w = store(c, batch, ended)
                new, new_watched = new + n, new_watched + w
            remap(c)
            from .playlog import mark_dups
            mark_dups(c)   # 0.8.13: a play Reviewarr recorded too counts once
            c.commit()
        reset_counts()
        idents = [x for x in (identity_row(u) for u in _pages("/users", {"pageSize": PAGE}, limit=50)) if x]
        sv = tr_get("/servers", wait_ok=True) or {}
        servers = [server_row(s) for s in (sv.get("data") or []) if isinstance(s, dict)][:20]
        update_section("tracearr", last_sync=now(), error="", rev=REV, users=idents[:2000], servers=servers, version=_str(sv.get("tracearr_version"), 20))
        _autolink(idents)
        _new_people(idents)
        if new or full:
            from .logs import log
            log("app", "Tracearr sync: %d plays read, %d new%s" % (fetched, new, " (full resync)" if full else ""), user="", ip="")
        return {"fetched": fetched, "new": new, "new_watched": new_watched, "ended": ended[-SCANNED_MAX:]}
    except TracearrError as e:
        from .logs import log
        if load_settings()["tracearr"].get("error") != str(e):
            log("app", "Tracearr sync failed: %s" % e, "error", user="", ip="")
        update_section("tracearr", error=str(e))
        raise
    finally:
        sync_lock.release()


def tick():
    """Every 5 minutes (scheduler): the new plays, the servers, the account alerts."""
    from .library import start_scan
    from .tautulli import scan_for
    if source() != "tracearr" or time.time() < _next[0]:
        return None
    _next[0] = time.time() + 300
    cfg = load_settings()
    first = not cfg["tracearr"]["last_sync"]
    try:
        res = sync()
    except TracearrError:
        return None
    try:
        check_alerts()
    except TracearrError:
        pass
    if scan_for(res) and not first and cfg["tracearr"]["scan_on_new"]:
        start_scan(cfg["schedule"]["include_episodes"], "tracearr")
    return res


def switch(new, by):
    """The admin picks the source: the plays read from the other one are cleared and the history read again."""
    from .logs import log
    from .tautulli import clear_plays, tautulli_on, tautulli_sync, TautulliError
    if new not in SOURCES:
        return False, "Unknown source"
    if (new == "tracearr" and not tracearr_on()) or (new == "tautulli" and not tautulli_on()):
        return False, "Set up %s first" % new.capitalize()
    if load_settings()["watch"].get("source") == new and (new == "none" or source() == new):
        return True, ""
    update_section("watch", source=new)
    clear_plays()
    if new == "none":
        log("security", "Viewing history: only Reviewarr's own plays, set by %s (Tautulli / Tracearr plays cleared)" % by, "warn")
        return True, ""
    update_section(new, last_sync=None, error="")
    log("security", "Viewing history source set to %s by %s (history read again)" % (new, by), "warn")

    def run():
        try:
            if new == "tracearr":
                _next[0] = time.time() + 300
                sync(full=True)
            else:
                tautulli_sync(full=True)
        except (TracearrError, TautulliError):
            pass
    threading.Thread(target=run, daemon=True).start()
    return True, ""


# ---------------------------------------------------------------- what the pages show
def info():
    t = load_settings()["tracearr"]
    from .secretbox import secret_source
    from .tautulli import plays_count
    used = source() == "tracearr"
    return dict(enabled=tracearr_on(), used=used, url=integ("tracearr_url"), key=secret_source("tracearr_key"),
                plays=plays_count() if used else 0, last_sync=t["last_sync"], error=t["error"], user_id=t["user_id"],
                scan_on_new=t["scan_on_new"], alerts_notify=t["alerts_notify"], servers=t["servers"], version=t["version"],
                users=[{"id": u["id"], "name": u["name"]} for u in t["users"]])


def identities_for_users():
    """For Settings › Users (admins): the identities with their accounts' names, for the link picker."""
    if not tracearr_on():
        return []
    return [{"id": u["id"], "name": u["name"], "accounts": u.get("accounts") or []} for u in load_settings()["tracearr"]["users"]]


def servers_ok():
    """(True, "") when every server Tracearr still watches is up (Library care deletes nothing on a partial picture)."""
    bad = [s["name"] or s["type"] for s in load_settings()["tracearr"]["servers"] if not s.get("historical") and s.get("status") != "up"]
    return (False, "Tracearr cannot see %s right now" % ", ".join(bad[:3])) if bad else (True, "")


def test():
    try:
        sv = tr_get("/servers") or {}
    except TracearrError as e:
        return {"ok": False, "msg": str(e)}
    servers = [server_row(s) for s in (sv.get("data") or []) if isinstance(s, dict)][:20]
    return {"ok": True, "version": _str(sv.get("tracearr_version"), 20), "servers": servers}


def _users_by_identity():
    from .db import db
    with db() as c:
        rows = c.execute("SELECT username, tracearr_user FROM users WHERE COALESCE(tracearr_user, '') != ''").fetchall()
    out = {}
    for name, tid in rows:
        out.setdefault(tid, []).append(name)
    return out


def media_ref(item):
    """Tracearr's provider ref of a library title: movie:tmdb:584, show:tvdb:81189…, or ""."""
    lv = "movie" if item.get("level") == "movie" else "show" if item.get("level") == "show" else ""
    if not lv:
        return ""
    for name in (("tmdb", "imdb") if lv == "movie" else ("tvdb", "tmdb", "imdb")):
        v = str(item.get(name) or "")
        if (name == "imdb" and re.fullmatch(r"tt\d{1,10}", v)) or (name != "imdb" and re.fullmatch(r"\d{1,10}", v)):
            return "%s:%s:%s" % (lv, name, v)
    return ""


def on_server(item, window):
    """For a title page (admins): where it is (server, resolution, size, added) and who watched it, from Tracearr."""
    ref = media_ref(item)
    if not ref:
        return {"ok": False, "msg": "This title has no id Tracearr knows"}
    window = window if window in WINDOWS else "all_time"
    path = "/media/" + urllib.parse.quote(ref, safe=":")
    try:
        m = tr_get(path) or {}
        w = tr_get(path + "/watchers", {"window": window}) or {}
    except TracearrError as e:
        if "HTTP 404" in str(e):
            return {"ok": True, "copies": [], "watchers": [], "window": window}
        return {"ok": False, "msg": str(e)}
    names = {s["id"]: s["name"] for s in load_settings()["tracearr"]["servers"]}
    copies = [{"server": names.get(_str(a.get("server_id"), 40)) or _str(a.get("server_type"), 12), "type": _str(a.get("server_type"), 12),
               "resolution": _str(a.get("video_resolution"), 10), "size": _int(a.get("file_size")) or 0, "added": _str(a.get("added_at"), 10)}
              for a in (m.get("availability") or []) if isinstance(a, dict) and not a.get("removed_at")][:10]
    ours = _users_by_identity()
    watchers = []
    for x in (w.get("watchers") or [])[:100]:
        if not isinstance(x, dict):
            continue
        u = x.get("user") if isinstance(x.get("user"), dict) else {}
        pct = x.get("completion_pct")
        watchers.append({"name": _str(u.get("identity_name") or u.get("username"), 80), "user": ", ".join(ours.get(str(u.get("user_id") or "").lower(), [])),
                         "plays": _int(x.get("plays")) or 0, "pct": round(pct) if isinstance(pct, (int, float)) and not isinstance(pct, bool) else None,
                         "last": _str(x.get("last_watched_day"), 10), "episodes": _int(x.get("distinct_episodes_watched"))})
    return {"ok": True, "copies": copies, "watchers": watchers, "window": window}


# ---------------------------------------------------------------- account alerts (Tracearr's violations)
def _detail(data):
    """A short line from what the rule recorded: the conditions that matched, numbers only (never an address)."""
    out = []
    for g in (data.get("evidence") or [])[:4] if isinstance(data, dict) and isinstance(data.get("evidence"), list) else []:
        for cond in (g.get("conditions") or [])[:4] if isinstance(g, dict) and isinstance(g.get("conditions"), list) else []:
            if not isinstance(cond, dict) or cond.get("matched") is False:
                continue
            field = re.sub(r"[^a-z0-9 ]", "", str(cond.get("field") or "").replace("_", " ").lower())[:40]
            num = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) else None  # noqa: E731
            act, thr = num(cond.get("actual")), num(cond.get("threshold"))
            op = {"gt": ">", "gte": "≥", "lt": "<", "lte": "≤", "eq": "=", "neq": "≠"}.get(str(cond.get("operator")), "")
            if field:
                out.append(field + (" %s (limit %s %s)" % (act, op, thr) if act is not None and thr is not None and op else
                                    " %s" % act if act is not None else ""))
    return "; ".join(out)[:160]


def alert_row(v, ours):
    if not isinstance(v, dict):
        return None
    user = v.get("user") if isinstance(v.get("user"), dict) else {}
    rule = v.get("rule") if isinstance(v.get("rule"), dict) else {}
    server = v.get("server") if isinstance(v.get("server"), dict) else {}
    uid = str(user.get("id") or "").lower()
    return {"id": _str(v.get("id"), 40), "severity": v.get("severity") if v.get("severity") in SEVERITIES else "low",
            "at": _str(v.get("created_at"), 25), "open": not v.get("acknowledged_at"), "rule": _str(rule.get("name"), 80),
            "who": _str(user.get("username"), 80), "user": ", ".join(ours.get(uid, [])), "identity": uid if UUID.fullmatch(uid) else "",
            "server": _str(server.get("name"), 80), "type": _str(server.get("type"), 12), "detail": _detail(v.get("data"))}


def alerts(state="open"):
    """The newest 50 account alerts for Library care › Account alerts (admins)."""
    if source() != "tracearr":
        return {"ok": False, "msg": "Account alerts come from Tracearr: choose it for the viewing history in Integrations", "items": []}
    params = {"pageSize": 50, "acknowledged": {"open": "false", "done": "true"}.get(state)}
    try:
        d = tr_get("/violations", params) or {}
    except TracearrError as e:
        return {"ok": False, "msg": str(e), "items": []}
    ours = _users_by_identity()
    items = [x for x in (alert_row(v, ours) for v in (d.get("data") or [])) if x]
    return {"ok": True, "items": items, "web": integ("tracearr_url").rstrip("/")}


def check_alerts():
    """Every tick: who has open alerts (for the rule piece) and a bell notice to admins for each new High one."""
    from .notify import event as add_notice
    cfg = load_settings()["tracearr"]
    d = tr_get("/violations", {"pageSize": 100, "acknowledged": "false"}, wait_ok=True) or {}
    rows = [x for x in (alert_row(v, {}) for v in (d.get("data") or [])) if x]
    worst = {}
    for r in rows:
        if r["identity"] and SEVERITIES.index(r["severity"]) >= SEVERITIES.index(worst.get(r["identity"], "low")):
            worst[r["identity"]] = r["severity"]
    seen = cfg.get("alerts_seen") or ""
    newest = max([r["at"] for r in rows] + [seen])
    if seen and cfg.get("alerts_notify"):
        from .db import db
        with db() as c:
            admins = [u for u, role in c.execute("SELECT username, role FROM users").fetchall() if role == "admin"]
        ours = _users_by_identity()
        for r in rows:
            if r["severity"] == "high" and r["at"] > seen:
                who = r["who"] + (" (%s)" % ", ".join(ours[r["identity"]]) if r["identity"] in ours else "")
                for a in admins:
                    add_notice(a, "care", "Account alert: %s" % r["rule"], "%s on %s" % (who, r["server"] or "a server"),
                               "#/discover/requests/care-alerts", "tralert:" + r["id"])
    update_section("tracearr", alerted=worst, alerts_seen=newest or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"))


def identity_of_plex(plex_id):
    return next((u["id"] for u in load_settings()["tracearr"]["users"] if plex_id and u.get("plex") == plex_id), "")


# ---------------------------------------------------------------- Stats
def _hist_rows(uid, since=0, until=None):
    from .tautulli import hdb
    sql = ("SELECT rating_key, media_type, title, show_title, started, watched, percent, segments, resolution, device, grand_key "
           "FROM plays WHERE started >= ?")
    args = [since]
    if until:
        sql += " AND started < ?"
        args.append(until)
    from .tautulli import user_filter
    where, ids = user_filter(uid)
    sql += " AND dup = 0" + where
    args += ids
    with closing(hdb()) as c:
        return c.execute(sql, args).fetchall()


def finish_split(uid, since=0, until=None):
    """How you finish (v55 B1): of the movies and episodes started in the period, finished in one sitting, in several,
    or left unfinished (started, at least 5%, never finished). None without Tracearr's sittings (0.8.16: or Tautulli's)."""
    if source() not in ("tracearr", "tautulli"):
        return None
    by = {}
    for rk, mt, title, show, st, w, pct, seg, *_ in _hist_rows(uid, since, until):
        if not rk:
            continue
        d = by.setdefault(rk, {"done": None, "pct": 0})
        if w:
            d["done"] = min(d["done"] or 99, seg or 1)
        d["pct"] = max(d["pct"], pct or 0)
    one = sum(1 for d in by.values() if d["done"] == 1)
    many = sum(1 for d in by.values() if d["done"] and d["done"] > 1)
    left = sum(1 for d in by.values() if not d["done"] and d["pct"] >= 5)
    total = one + many + left
    if not total:
        return None
    pct = lambda n: round(100 * n / total)  # noqa: E731
    return {"one": one, "many": many, "left": left, "one_pct": pct(one), "many_pct": pct(many), "left_pct": pct(left)}


def curiosities(uid):
    """About you sentences from Tracearr (v55 C): left half-way, the most sittings, 4K HDR share, the main device.
    [(title, text)], only what is worth saying. 0.8.16: from Tautulli's plays too."""
    if source() not in ("tracearr", "tautulli"):
        return []
    rows = _hist_rows(uid)
    if len(rows) < 10:
        return []
    out = []
    year = datetime.now().year
    y0 = int(datetime(year, 1, 1).timestamp())
    movies = {}
    for rk, mt, title, show, st, w, pct, seg, res, dev, gk in rows:
        if mt == "movie" and rk:
            m = movies.setdefault(rk, {"title": title, "done": False, "pct": 0, "last": 0, "seg": 0})
            m["done"] = m["done"] or bool(w)
            m["pct"], m["last"] = max(m["pct"], pct or 0), max(m["last"], st or 0)
            if w:
                m["seg"] = max(m["seg"], seg or 1)
    left = [m for m in movies.values() if not m["done"] and 5 <= m["pct"] < 85 and m["last"] >= y0]
    if left:
        ex = max(left, key=lambda m: m["last"])
        out.append(("%d left half-way" % len(left), "unfinished this year, like %s (%d%%)" % (ex["title"], ex["pct"])))
    long = max((m for m in movies.values() if m["seg"] >= 3), key=lambda m: m["seg"], default=None)
    if long:
        out.append(("%d sittings" % long["seg"], "to get through %s" % long["title"]))
    with_res = [r for r in rows if r[8]]
    if len(with_res) >= 10:
        k4 = sum(1 for r in with_res if str(r[8]).lower() in ("4k", "8k", "2160p", "4320p"))   # 0.8.16: heights too
        if k4 * 10 >= len(with_res):
            out.append(("%d%% in 4K" % round(100 * k4 / len(with_res)), "of what you play"))
    devs = {}
    for r in rows:
        if r[9]:
            devs[r[9]] = devs.get(r[9], 0) + 1
    if devs and sum(devs.values()) >= 10:
        top = max(devs, key=devs.get)
        share = round(100 * devs[top] / sum(devs.values()))
        if share >= 40:
            out.append(("Mostly on %s" % top, "%d%% of your plays" % share))
    return out


def alerted_identities():
    """{identity id: worst open severity}, as read at the last tick (0.8.10 rule piece "Who asked has open alerts")."""
    return dict(load_settings()["tracearr"].get("alerted") or {}) if source() == "tracearr" else {}
