"""Tautulli: full play history (every viewing, rewatches, users, time watched)."""
import json
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .util import urlopen as _urlopen
from contextlib import closing
from datetime import datetime, timedelta, timezone

from flask import has_request_context, request

from .secretbox import get_secret
from .library import personal, plex_eps_seen, plex_watched, plex_watched_at  # viewing data of the Plex account: admins only
from .settings import integ, load_settings, update_section
from .util import HISTORY_DB, finite, now, safe_error

tautulli_lock = threading.Lock()
_tt_next = [0.0]
PAGE = 1000
PLAY_COLS = ("row_id", "user_id", "user", "media_type", "rating_key", "parent_key", "grand_key", "title", "show_title",
             "year", "started", "duration", "percent", "device", "platform", "server", "part")
# 0.8.10: Tracearr's plays go to the same table (only one source at a time); its extra columns stay empty for Tautulli
EXTRA_COLS = (("device", "TEXT DEFAULT ''"), ("platform", "TEXT DEFAULT ''"), ("server", "TEXT DEFAULT ''"),
              ("server_type", "TEXT DEFAULT ''"), ("raw_key", "TEXT DEFAULT ''"), ("raw_parent", "TEXT DEFAULT ''"),
              ("raw_grand", "TEXT DEFAULT ''"), ("segments", "INTEGER"), ("resolution", "TEXT DEFAULT ''"),
              # 0.8.13: Reviewarr's own plays too (playlog.py): where a play comes from ('builtin', 'tracearr',
              # 'tautulli'; '' = written before), the player app, direct play / transcode, when it ended, and dup = a play
              # of Tracearr / Tautulli that Reviewarr recorded too (every read skips it)
              ("source", "TEXT DEFAULT ''"), ("player", "TEXT DEFAULT ''"), ("decision", "TEXT DEFAULT ''"),
              ("stopped", "INTEGER DEFAULT 0"), ("dup", "INTEGER NOT NULL DEFAULT 0"),
              ("imported", "TEXT DEFAULT ''"),   # 0.8.13: a play copied from Tracearr / Tautulli ('tracearr', 'tautulli')
              # 0.8.13: the quality of a play: source resolution (resolution = what was streamed), the video codec of
              # the file and of the stream; est = a play from Plex's own history, whose start is only an estimate
              ("src_res", "TEXT DEFAULT ''"), ("vcodec", "TEXT DEFAULT ''"), ("scodec", "TEXT DEFAULT ''"),
              ("est", "INTEGER NOT NULL DEFAULT 0"),
              ("part", "INTEGER NOT NULL DEFAULT 0"),   # 0.9.0: a finished play that only went on with a view already counted (playlog.mark_parts)
              ("real", "INTEGER"),   # 0.9.2: the seconds of a play that count as time spent watching (playlog.mark_parts); NULL = not worked out yet
              ("q_read", "INTEGER NOT NULL DEFAULT 0"))   # 0.8.16: a Tautulli play whose quality was asked (get_stream_data)
REAL = "COALESCE(real, duration)"   # 0.9.2: what every total of hours adds up (the length as the source gave it stays in the History)
QUALITY_BATCH = 150   # 0.8.16: plays whose quality is asked at each tick (one Tautulli call each), the newest first
QUALITY_SECONDS = 40  # ... and at most this long per tick
RES_OK = re.compile(r"[0-9a-z]{1,10}")
CODEC_OK = re.compile(r"[0-9a-z ._-]{1,20}")


class TautulliError(Exception):
    pass


def tautulli_on():
    return bool(integ("tautulli_url") and get_secret("tautulli_key"))


def tautulli_get(cmd, **params):
    q = urllib.parse.urlencode(dict(params, apikey=get_secret("tautulli_key"), cmd=cmd))
    try:
        with _urlopen(urllib.request.Request("%s/api/v2?%s" % (integ("tautulli_url"), q)), timeout=60) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:   # the URL holds the key: report the code only
        raise TautulliError("Tautulli answered HTTP %s" % e.code) from None
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as e:
        raise TautulliError(safe_error(e, "Could not reach Tautulli: ")) from None
    resp = data.get("response") or {}
    if resp.get("result") != "success":
        raise TautulliError(safe_error(resp.get("message") or "Tautulli returned an error"))
    return resp.get("data")


REV = 3   # of the whole reading: a lower one in the settings = everything is read again


def hdb():
    c = sqlite3.connect(HISTORY_DB, timeout=15)
    # 0.9.9: a large write stays in memory until its commit. Written out before, it closed the history to everybody, also to
    # the reads of the very job that was writing (playlog.mark_parts asks who is who): 15 seconds lost for each user
    c.execute("PRAGMA cache_spill = OFF")
    c.execute("""CREATE TABLE IF NOT EXISTS plays (
                   row_id INTEGER PRIMARY KEY, user_id TEXT, user TEXT, media_type TEXT, rating_key TEXT, parent_key TEXT,
                   grand_key TEXT, title TEXT, show_title TEXT, year TEXT, started INTEGER, duration INTEGER, percent INTEGER,
                   watched INTEGER)""")
    c.execute("CREATE INDEX IF NOT EXISTS plays_started ON plays(started)")
    have = {r[1] for r in c.execute("PRAGMA table_info(plays)")}
    for name, ddl in EXTRA_COLS:
        if name not in have:
            c.execute("ALTER TABLE plays ADD COLUMN %s %s" % (name, ddl))  # nosec B608 (fixed names)
    c.execute("CREATE INDEX IF NOT EXISTS plays_key_started ON plays(rating_key, started)")
    c.execute("CREATE INDEX IF NOT EXISTS plays_user ON plays(user_id)")
    c.execute("CREATE INDEX IF NOT EXISTS plays_title ON plays(title, show_title)")   # 0.9.9: playlog.mark_dups
    return c


def user_filter(uid, col="user_id"):
    """(' AND user_id IN (?, ...)', ids) for whose plays a page shows: uid '' = everybody, else one history user or
    several joined by '|' (0.8.13: a Reviewarr user's Tracearr / Tautulli person and their own server accounts)."""
    ids = [x for x in str(uid or "").split("|") if x][:20]
    if not ids:
        return "", []
    return " AND %s IN (%s)" % (col, ",".join("?" * len(ids))), ids


def reset_counts():
    _count_cache["at"] = 0


def clear_plays():
    """0.8.10: the viewing history source changed: the plays of the old one go (the new one is read again).
    0.8.13: Reviewarr's own plays stay."""
    with closing(hdb()) as c:
        c.execute("DELETE FROM plays WHERE source != 'builtin'")
        c.execute("UPDATE plays SET dup = 0")
        c.commit()
    reset_counts()


_count_cache = {"at": 0, "n": 0}


def plays_count():
    if time.time() - _count_cache["at"] < 30:
        return _count_cache["n"]
    try:
        with closing(hdb()) as c:
            n = c.execute("SELECT COUNT(*) FROM plays WHERE watched = 1 AND dup = 0").fetchone()[0]
    except sqlite3.Error:
        n = 0
    _count_cache.update(at=time.time(), n=n)
    return n


def check_plays():
    """Raises when the viewing history cannot be read: plays_count() says 0 then, which is not "nobody watched"."""
    with closing(hdb()) as c:
        c.execute("SELECT MAX(started) FROM plays WHERE watched = 1 AND dup = 0").fetchone()


def history_source():
    from .tracearr import source
    return source()


def tautulli_sync(full=False):
    if history_source() != "tautulli" or not tautulli_lock.acquire(blocking=False):
        return None
    try:
        with closing(hdb()) as c:
            last = c.execute("SELECT MAX(started) FROM plays WHERE source != 'builtin'").fetchone()[0]   # 0.8.13: its own plays only
            before = dict(c.execute("SELECT row_id, watched FROM plays"))
            params = {"length": PAGE, "order_column": "date", "order_dir": "desc", "include_activity": 0}
            if (load_settings()["tautulli"].get("rev") or 0) < REV:
                full = True   # 0.8.13: player and direct play / transcode; 0.8.16: device, sittings, server: read everything once
            if last and not full:
                params["after"] = (datetime.fromtimestamp(last) - timedelta(days=2)).strftime("%Y-%m-%d")
            start = fetched = new = new_watched = 0
            ended = []
            partial = False
            from .tracearr import _key_maps, keys_for
            kmap = _key_maps()   # 0.8.13: Plex ids are no longer the library's keys
            server = server_name()
            while True:
                d = tautulli_get("get_history", start=start, **params) or {}
                rows = d.get("data") or []
                for r in rows:
                    if not isinstance(r, dict) or r.get("media_type") not in ("movie", "episode"):
                        continue
                    rid = r.get("row_id") or r.get("id")
                    if rid is None:
                        continue
                    uid = str(r.get("user_id") or "")
                    if not re.fullmatch(r"[0-9]{1,15}", str(rid)) or not int(rid) or not re.fullmatch(r"[0-9]{0,20}", uid):
                        continue   # its own ids are plain numbers, far below the ones Reviewarr gives
                    rid, w = int(rid), 1 if _float(r.get("watched_status")) >= 1 else 0
                    raw = [str(r.get(n) or "")[:20] for n in ("rating_key", "parent_rating_key", "grandparent_rating_key")]
                    dec = {"direct play": "direct play", "copy": "direct stream", "transcode": "transcode"}.get(str(r.get("transcode_decision") or "").lower(), "")
                    # 0.8.16: a play read again keeps its quality (asked apart, quality_tick): no INSERT OR REPLACE.
                    # Tautulli's player is the device's name (Living room TV), product the app (Plex for Android);
                    # group_count = the sittings Tautulli joined into this play, as Tracearr's segments
                    c.execute("INSERT INTO plays (row_id, user_id, user, media_type, rating_key, parent_key, grand_key, "
                              "title, show_title, year, started, duration, percent, watched, server_type, raw_key, raw_parent, raw_grand, "
                              "player, platform, decision, device, server, segments, source) "
                              "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'tautulli') ON CONFLICT(row_id) DO UPDATE SET "
                              "user_id=excluded.user_id, user=excluded.user, media_type=excluded.media_type, rating_key=excluded.rating_key, "
                              "parent_key=excluded.parent_key, grand_key=excluded.grand_key, title=excluded.title, show_title=excluded.show_title, "
                              "year=excluded.year, started=excluded.started, duration=excluded.duration, percent=excluded.percent, "
                              "watched=excluded.watched, server_type=excluded.server_type, raw_key=excluded.raw_key, raw_parent=excluded.raw_parent, "
                              "raw_grand=excluded.raw_grand, player=excluded.player, platform=excluded.platform, decision=excluded.decision, "
                              "device=excluded.device, server=excluded.server, segments=excluded.segments, source='tautulli', dup=0 "
                              "WHERE COALESCE(plays.source, '') IN ('', 'tautulli')", (
                        rid, uid, r.get("friendly_name") or r.get("user") or "", r["media_type"],
                        keys_for("plex", raw[0], kmap), keys_for("plex", raw[1], kmap), keys_for("plex", raw[2], kmap),
                        r.get("title") or "", r.get("grandparent_title") or "", str(r.get("year") or ""),
                        _int(r.get("started") or r.get("date")), _int(r.get("duration") or r.get("play_duration")),
                        min(100, _int(r.get("percent_complete"))), w, "plex", raw[0], raw[1], raw[2],
                        str(r.get("product") or r.get("player") or "")[:80], str(r.get("platform") or "")[:60], dec,
                        str(r.get("player") or r.get("product") or "")[:80], server, max(1, _int(r.get("group_count")))))
                    new += rid not in before
                    if w and not before.get(rid):
                        new_watched += 1
                        ended.append(rid)
                fetched += len(rows)
                start += len(rows)
                if len(rows) < PAGE or start >= _int(d.get("recordsFiltered")):
                    break
                # 0.9.8: each page is kept before the next is asked: the history stayed locked for everybody while Tautulli
                # answered. Until the last one the reading counts as half done: cut here, the next one starts over
                if not partial:
                    update_section("tautulli", rev=0)
                    partial = True
                c.commit()
            from .playlog import mark_dups
            mark_dups(c)   # 0.8.13: a play Reviewarr recorded too counts once
            c.commit()
        _count_cache["at"] = 0
        users = []
        try:
            users = [{"id": str(u["user_id"]), "name": u.get("friendly_name") or u.get("username") or str(u["user_id"])}
                     for u in tautulli_get("get_users") or [] if u.get("user_id") is not None]
        except (TautulliError, KeyError, TypeError):
            pass
        update_section("tautulli", last_sync=now(), error="", rev=REV, **({"users": users} if users else {}))
        if new or full:
            from .logs import log
            log("app", "Tautulli sync: %d plays read, %d new%s" % (fetched, new, " (full resync)" if full else ""), user="", ip="")
        return {"fetched": fetched, "new": new, "new_watched": new_watched, "ended": ended[-SCANNED_MAX:]}
    except TautulliError as e:
        from .logs import log
        if load_settings()["tautulli"].get("error") != str(e):
            log("app", "Tautulli sync failed: %s" % e, "error", user="", ip="")
        update_section("tautulli", error=str(e))
        raise
    finally:
        tautulli_lock.release()


_scanned = {}        # plays that already had their scan
SCANNED_MAX = 5000


def scan_for(res):
    """Whether what was just read asks for a scan of the library (a title finished). 0.9.9: once for each play: one that the
    other app gives back in two ways (finished, then not) looked finished again at every reading, a scan every five minutes."""
    fresh = [i for i in (res or {}).get("ended") or [] if i not in _scanned]
    _scanned.update(dict.fromkeys(fresh))
    while len(_scanned) > SCANNED_MAX:
        _scanned.pop(next(iter(_scanned)))
    return bool(fresh)


def tautulli_tick():
    from .library import start_scan
    if history_source() != "tautulli" or time.time() < _tt_next[0]:
        return None
    _tt_next[0] = time.time() + 300
    cfg = load_settings()
    first = not cfg["tautulli"]["last_sync"]
    try:
        res = tautulli_sync()
    except TautulliError:
        return None
    if scan_for(res) and not first and cfg["tautulli"]["scan_on_new"]:
        start_scan(cfg["schedule"]["include_episodes"], "tautulli")
    try:
        quality_tick()
    except TautulliError:
        pass
    return res


def _float(v):
    try:
        return finite(float(v or 0)) or 0
    except (TypeError, ValueError, OverflowError):
        return 0


def _int(v):
    return max(0, int(_float(v)))


def server_name():
    """0.8.16: the Plex server's name as Tautulli knows it (get_server_friendly_name), for the plays' server; '' if not."""
    try:
        n = tautulli_get("get_server_friendly_name")
    except TautulliError:
        return ""
    return str(n or "").strip()[:80] if isinstance(n, str) else ""


def _quality(d):
    """{resolution, src_res, vcodec, scodec, decision} of one play from get_stream_data, every value checked."""
    from .playlog import _res
    d = d if isinstance(d, dict) else {}

    def res(*names):
        for n in names:
            v = _res(d.get(n))
            if v and RES_OK.fullmatch(v):
                return v
        return ""

    def codec(n):
        v = str(d.get(n) or "").strip().lower()
        return v if CODEC_OK.fullmatch(v) else ""
    dec = str(d.get("video_decision") or d.get("stream_video_decision") or d.get("transcode_decision") or "").lower()
    src = res("video_full_resolution", "video_resolution")
    return {"src_res": src, "resolution": res("stream_video_full_resolution", "stream_video_resolution") or src,
            "vcodec": codec("video_codec"), "scodec": codec("stream_video_codec") or codec("video_codec"),
            "decision": {"direct play": "direct play", "copy": "direct stream", "transcode": "transcode"}.get(dec, "")}


def quality_tick(limit=QUALITY_BATCH, seconds=QUALITY_SECONDS):
    """0.8.16: Tautulli's history has no quality: each play's is asked once (get_stream_data, by its row id), the newest
    first, a batch per tick, as Tracearr gives it. Returns how many were read. Stops at the first error of the
    connection (Tautulli down); a play Tautulli has no data for is not asked again."""
    if history_source() != "tautulli" or not tautulli_lock.acquire(blocking=False):
        return 0
    until, got = time.time() + seconds, []
    try:
        with closing(hdb()) as c:
            ids = [r for (r,) in c.execute("SELECT row_id FROM plays WHERE source = 'tautulli' AND q_read = 0 "
                                           "ORDER BY started DESC LIMIT ?", (int(limit),))]
        try:   # 0.9.9: all asked first, then written at once: the history stayed locked while Tautulli answered
            for rid in ids:
                if time.time() > until:
                    break
                try:
                    got.append((rid, _quality(tautulli_get("get_stream_data", row_id=rid))))
                except TautulliError as e:
                    if str(e).startswith(("Could not reach", "Tautulli answered HTTP")):
                        raise
                    got.append((rid, None))   # nothing for that play (Tautulli said so): not asked again
        finally:
            _keep_quality(got)
    finally:
        tautulli_lock.release()
    return len(got)


def _keep_quality(got):
    if got:
        with closing(hdb()) as c:
            for rid, q in got:
                if q:
                    c.execute("UPDATE plays SET q_read = 1, src_res = ?, resolution = ?, vcodec = ?, scodec = ?, "
                              "decision = CASE WHEN ? != '' THEN ? ELSE decision END WHERE row_id = ?",
                              (q["src_res"], q["resolution"], q["vcodec"], q["scodec"], q["decision"], q["decision"], rid))
                else:
                    c.execute("UPDATE plays SET q_read = 1 WHERE row_id = ?", (rid,))
            c.commit()


NOBODY = "-"   # matches no Tautulli user: a Reviewarr user not linked to one sees no history


def tautulli_user(arg=None):
    """Whose plays this request may see (0.6.0: each user only their own), as a filter for user_filter():
    - A user: the Tautulli / Tracearr person an admin linked to them in Settings › Users, and (0.8.13) the server
      accounts of their own links, whose plays Reviewarr recorded itself; else nobody.
    - An admin: may pick anyone (?user=<id>, or "all" = everybody); by default their own, else the one in Settings.
    - Outside a request (scheduler): arg, else the one in Settings."""
    from .playlog import ACCOUNT, viewer_ids
    src = history_source() or "tautulli"
    default = load_settings()[src]["user_id"]
    ext = (lambda v: re.fullmatch(r"\d{1,20}", v)) if src == "tautulli" else (lambda v: re.fullmatch(r"[0-9a-f-]{36}", v))
    ok_id = lambda v: bool(ext(v) or ACCOUNT.fullmatch(v))  # noqa: E731
    if not has_request_context():
        return "" if arg == "all" else (arg if arg and ok_id(arg) else default)
    from .auth import current_user
    me = current_user()
    if not me:
        return NOBODY
    linked = (me.get("tracearr_user" if src == "tracearr" else "tautulli_user") or "").strip()
    own = viewer_ids(me["username"], me["role"] == "admin")
    if me["role"] != "admin":
        return "|".join(x for x in [linked] + own if x) or NOBODY
    if arg is None:
        arg = request.args.get("user")
    if arg == "all":
        return ""
    if arg and arg.startswith("u:"):   # 0.8.13: a Reviewarr user with all their accounts (history.ids_of)
        from .auth import get_user
        from .history import ids_of
        target = get_user(arg[2:])
        return ("|".join(ids_of(target)[:20]) or NOBODY) if target else NOBODY   # no account: nobody's plays, never everybody's
    if arg and ok_id(arg):
        return arg
    if not (linked or default):   # "All people" by default (Settings): everybody, as before 0.8.13
        return ""
    return "|".join(x for x in [linked or default] + own if x)


def tautulli_users():
    """Stats' and History's "Plays of": admins only (others see only their own history). 0.8.13: each
    Reviewarr user once with all their accounts, then the people of the servers without a Reviewarr account."""
    from .auth import is_admin
    if has_request_context() and not is_admin():
        return []
    from .history import picker
    return picker()


def tautulli_users_raw():
    """[{id, name, plays}] of the Tautulli / Tracearr people with plays."""
    names = {u["id"]: u["name"] for u in load_settings()[history_source() or "tautulli"]["users"]}
    with closing(hdb()) as c:
        rows = c.execute("SELECT user_id, MAX(user), COUNT(*) FROM plays WHERE watched = 1 AND dup = 0 AND source != 'builtin' "
                         "AND user_id != '' GROUP BY user_id ORDER BY 3 DESC").fetchall()
    return [{"id": uid, "name": names.get(uid) or nm or uid, "plays": n} for uid, nm, n in rows]


def plays_rows(uid="", since=0):
    where, args = user_filter(uid)
    if since:
        where, args = where + " AND started >= ?", args + [int(since)]
    sql = "SELECT %s FROM plays WHERE watched = 1 AND dup = 0%s" % (",".join(REAL if x == "duration" else x for x in PLAY_COLS), where)  # nosec B608 (fixed names, placeholders)
    with closing(hdb()) as c:
        return [dict(zip(PLAY_COLS, r)) for r in c.execute(sql, args)]


def iso_ts(ts):
    ts = min(max(float(ts or 0), 0), 4102444800)   # 1970-2100: one odd row must not break a page
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


_lp_cache = {"hit": (None, {})}   # (key, plays) in ONE value: two users' requests never mix key and plays (audit 0.8.0)


def last_plays(uid=""):
    """{key of a movie or show: last time it was played} (cached until the history changes)."""
    if not plays_count():
        return {}
    with closing(hdb()) as c:
        stamp = c.execute("SELECT COUNT(*), MAX(started) FROM plays").fetchone()
    k = (uid, stamp)
    key, val = _lp_cache["hit"]
    if key == k:
        return val
    where, args = user_filter(uid)
    sql = ("SELECT CASE WHEN media_type = 'movie' THEN rating_key ELSE grand_key END AS k, MAX(started) "
           "FROM plays WHERE watched = 1 AND dup = 0%s GROUP BY k" % where)  # nosec B608 (placeholders only)
    with closing(hdb()) as c:
        out = {r[0]: r[1] for r in c.execute(sql, args) if r[0]}
    _lp_cache["hit"] = (k, out)
    return out


def best_watched_at(i, lp):
    p = plex_watched_at(i)
    t = iso_ts(lp[i["key"]]) if i["key"] in lp else ""
    return max(p, t)


def item_plays(item):
    if not plays_count():
        return None
    col = {"movie": "rating_key", "episode": "rating_key", "season": "parent_key", "show": "grand_key"}[item["level"]]
    where, ids = user_filter(tautulli_user())
    sql = "SELECT COALESCE(SUM(part = 0), 0), MIN(started), MAX(started), COUNT(DISTINCT rating_key), SUM(%s) FROM plays WHERE watched = 1 AND dup = 0 AND %s = ?%s" % (REAL, col, where)  # nosec B608
    args = [item["key"]] + ids
    with closing(hdb()) as c:
        n, first, last, eps, secs = c.execute(sql, args).fetchone()
    return {"count": max(1, n), "first": iso_ts(first), "last": iso_ts(last), "episodes": eps, "hours": round((secs or 0) / 3600, 1)} if last else None


def info():
    t = load_settings()["tautulli"]
    from .secretbox import secret_source
    return dict(enabled=tautulli_on(), url=integ("tautulli_url"), key=secret_source("tautulli_key"), plays=plays_count(),
                last_sync=t["last_sync"], error=t["error"], user_id=t["user_id"], scan_on_new=t["scan_on_new"], users=t["users"])


def test():
    try:
        users = tautulli_get("get_users") or []
        try:
            version = (tautulli_get("get_tautulli_info") or {}).get("tautulli_version", "")
        except TautulliError:
            version = ""
    except TautulliError as e:
        return {"ok": False, "msg": str(e)}
    return {"ok": True, "version": version, "users": [
        {"id": str(u["user_id"]), "name": u.get("friendly_name") or u.get("username") or str(u["user_id"])} for u in users if u.get("user_id") is not None]}


def on_server(item, window):
    """0.8.16: a title page's "On your servers" (admins) with Tautulli as the viewing history: who watched it, from the
    plays already read (no call to Tautulli). Where it is stays with Radarr / Sonarr (copies None: not known here)."""
    window = window if window in ("all_time", "last_30", "last_7") else "all_time"
    since = 0 if window == "all_time" else int(time.time()) - (30 if window == "last_30" else 7) * 86400
    key, show = str(item.get("key") or ""), item.get("level") == "show"
    if not key:
        return {"ok": True, "copies": None, "watchers": [], "window": window}
    col = "grand_key" if show else "rating_key"
    with closing(hdb()) as c:
        rows = c.execute("SELECT user_id, MAX(user), COUNT(*), MAX(percent), MAX(started), "
                         "COUNT(DISTINCT CASE WHEN watched = 1 THEN rating_key END) FROM plays "
                         "WHERE %s = ? AND started >= ? AND dup = 0 AND source = 'tautulli' AND user_id != '' "  # nosec B608 (fixed names)
                         "GROUP BY user_id ORDER BY 5 DESC LIMIT 100" % col, (key, since)).fetchall()
    from .db import db
    with db() as c:
        ours = {}
        for name, tid in c.execute("SELECT username, tautulli_user FROM users WHERE COALESCE(tautulli_user, '') != ''"):
            ours.setdefault(tid, []).append(name)
    names = {u["id"]: u["name"] for u in load_settings()["tautulli"]["users"]}
    watchers = [{"name": str(names.get(uid) or nm or uid)[:80], "user": ", ".join(ours.get(uid, [])), "plays": n,
                 "pct": None if show else int(pct or 0), "last": datetime.fromtimestamp(last).date().isoformat() if last else "",
                 "episodes": eps if show else None}
                for uid, nm, n, pct, last, eps in rows]
    return {"ok": True, "copies": None, "watchers": watchers, "window": window}
