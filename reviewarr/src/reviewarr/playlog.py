"""0.8.13: the viewing history Reviewarr records itself ("Tracearr lite").

Every play of every media server goes to the plays table of history.db (source 'builtin'), next to the plays of
Tracearr or Tautulli when one of them is also read:
- Plex, Jellyfin and Emby: what is playing now (/status/sessions, /Sessions) is looked at about every 45 seconds; a
  play is kept when it ends, with who, when, how long, how far, the device, platform and player, the resolution and
  direct play / transcode. Plex's own history (/status/sessions/history/all) adds the plays seen while Reviewarr was
  not looking (older ones too, without the details).
- Silo: its own playback history (/admin/playback-history), which already has every detail.

A play belongs to a server account ('plex:<plex.tv id>', 'jellyfin:<user id>', 'emby:<user id>',
'silo:<account>/<profile>'): the Reviewarr user whose link is that account sees it (viewer_ids). A play that Tracearr
or Tautulli also has is counted once: theirs is marked dup and every read skips it.

Everything here runs in its own background thread (scheduler._plays_loop), never inside a web request, and every
request goes through the servers' own clients (netguard)."""
from bisect import bisect
import hashlib
import json
import re
import threading
import time
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone

from . import emby, jellyfin, plex, silo
from .settings import load_settings, update_section
from .util import finite, now, safe_error

SOURCE = "builtin"
POLL = 45                 # seconds between two looks at what is playing
HISTORY_EVERY = 300       # seconds between two reads of Plex's and Silo's own history
SILO_REV = 1              # 0.8.13: Silo plays read while going on were never marked watched: read the history again
WATCHED_PCT = 85          # a play that reached this far counts as watched (Tautulli's default)
MIN_SECS = 60             # shorter plays that did not reach the end are zapping, not plays
GONE_AFTER = 15 * 60      # a play not seen for this long (server unreachable) is kept as it was last seen
MAX_HISTORY = 50000       # the most history entries read in one go from a server
BIT = 1 << 61             # row ids of Reviewarr's own plays: above Tautulli's and Tracearr's
ACCOUNT = re.compile(r"(plex|jellyfin|emby|silo|rv):[A-Za-z0-9._/-]{1,140}")   # rv:<user>: plays imported for a Reviewarr user
LIVE_DDL = "CREATE TABLE IF NOT EXISTS live_plays (k TEXT PRIMARY KEY, data TEXT NOT NULL)"
state = {"servers": {}, "last_live": 0.0, "last_history": 0.0}
_lock = threading.Lock()


def enabled():
    return load_settings()["history"].get("record", True) is not False


def _str(v, n=200):
    return str(v)[:n] if isinstance(v, (str, int, float)) and not isinstance(v, bool) else ""


def _num(v):
    return finite(v)


def _ts(iso):
    try:
        return int(datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp())
    except (TypeError, ValueError):
        return 0


def _res(v):
    """A resolution as servers give it ('1080', '4k', 'sd', 1080) as a label: '1080p', '4k', 'sd'."""
    v = str(v or "").strip().lower()[:10]
    return v + "p" if v.isdigit() else v


def row_id(server, sid):
    return BIT | int(hashlib.sha256(("%s:%s" % (server, sid)).encode()).hexdigest()[:15], 16)


def account_of(server, raw):
    """The account part of a play's user id: Jellyfin / Emby ids without dashes, lower case."""
    a = _str(raw, 140).strip()
    if server in ("jellyfin", "emby"):
        a = a.replace("-", "").lower()
    return a if a and ACCOUNT.fullmatch(server + ":" + a) else ""


def _note(name, ok, error="", last_play=None):
    s = state["servers"].setdefault(name, {})
    s.update(ok=ok, error=error, at=now())
    if last_play:
        s["last_play"] = last_play


# ---------------------------------------------------------------- the table
def hdb():
    from .tautulli import hdb as _hdb
    c = _hdb()
    c.execute(LIVE_DDL)
    return c


def _keys(c=None):
    from .tracearr import _key_maps
    return _key_maps()


def store(c, p, kmap, refresh=False):
    """Keep one finished play (p: the fields below). Returns True when it was new. refresh (a server's history read
    again): a play kept earlier takes the later news (a play read while it was going on and finished since)."""
    from .library import lib
    from .tracearr import keys_for
    rid = row_id(p["server"], p["sid"])
    if c.execute("SELECT 1 FROM plays WHERE row_id = ?", (rid,)).fetchone():
        if not refresh:
            return False
        vals = (1 if p.get("watched") else 0, max(0, min(100, int(p.get("percent") or 0))), max(0, int(p.get("duration") or 0)),
                int(p.get("stopped") or 0))
        cur = c.execute("UPDATE plays SET watched = MAX(watched, ?), percent = MAX(percent, ?), duration = MAX(duration, ?), "
                        "stopped = MAX(stopped, ?) WHERE row_id = ? AND (watched < ? OR percent < ? OR duration < ? OR stopped < ?)",
                        vals + (rid,) + vals)
        return cur.rowcount > 0
    st = p["server"]
    rk = keys_for(st, p.get("raw_key") or "", kmap)
    pk = keys_for(st, p.get("raw_parent") or "", kmap) if p.get("raw_parent") else ""
    gk = keys_for(st, p.get("raw_grand") or "", kmap) if p.get("raw_grand") else ""
    item = (lib.get("items") or {}).get(rk) or {}
    if p["media_type"] == "episode":   # season and show from the library when the server did not say
        pk = pk if pk in (lib.get("items") or {}) else item.get("season_key") or pk
        gk = gk if gk in (lib.get("items") or {}) else item.get("show_key") or gk
    c.execute("INSERT INTO plays (row_id, user_id, user, media_type, rating_key, parent_key, grand_key, title, show_title, year, "
              "started, duration, percent, watched, device, platform, server, server_type, raw_key, raw_parent, raw_grand, "
              "segments, resolution, source, player, decision, stopped, src_res, vcodec, scodec, est, dup) "
              "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)", (
                  rid, p["user_id"], _str(p.get("user"), 80), p["media_type"], rk, pk, gk, _str(p.get("title")), _str(p.get("show_title")),
                  _str(p.get("year"), 4), int(p["started"]), max(0, int(p.get("duration") or 0)), max(0, min(100, int(p.get("percent") or 0))),
                  1 if p.get("watched") else 0, _str(p.get("device"), 80), _str(p.get("platform"), 60), _str(p.get("server_name"), 80),
                  st, _str(p.get("raw_key"), 80), _str(p.get("raw_parent"), 80), _str(p.get("raw_grand"), 80), 1,
                  _str(p.get("resolution"), 10), SOURCE, _str(p.get("player"), 80), _str(p.get("decision"), 20), int(p.get("stopped") or 0),
                  _str(p.get("src_res"), 10), _str(p.get("vcodec"), 20), _str(p.get("scodec"), 20), 1 if p.get("est") else 0))
    return True


def mark_dups(c):
    """The same play seen by Reviewarr and by Tracearr or Tautulli (the same title started within 15 minutes) counts
    once. 0.8.13 fix: the other app's copy wins (it is the history the user chose, with its own people), unless only
    Reviewarr's copy was watched to the end. Before, Reviewarr's copy always won: under an account not linked to
    anybody, or not finished, the play vanished from Stats. 0.9.8: never the plays of two different people."""
    from .history import tell_apart
    tell_apart(c)
    c.execute("UPDATE plays SET dup = 0 WHERE dup != 0")
    # plays read from Plex's own history before 0.8.13 knew est: no player, device nor decision
    c.execute("UPDATE plays SET est = 1 WHERE est = 0 AND source = ? AND server_type = 'plex' AND player = '' AND device = '' "
              "AND decision = ''", (SOURCE,))
    c.execute("UPDATE plays SET dup = 1 WHERE source = ? AND rating_key != '' AND EXISTS (SELECT 1 FROM plays b WHERE "
              "NOT rv_two(b.user_id, plays.user_id) AND b.source != ? AND b.watched >= plays.watched AND b.rating_key = plays.rating_key "
              "AND b.started BETWEEN plays.started - 900 AND plays.started + 900)", (SOURCE, SOURCE))
    c.execute("UPDATE plays SET dup = 1 WHERE source != ? AND rating_key != '' AND EXISTS (SELECT 1 FROM plays b WHERE "
              "NOT rv_two(b.user_id, plays.user_id) AND b.source = ? AND b.dup = 0 AND b.watched > plays.watched AND b.rating_key = plays.rating_key "
              "AND b.started BETWEEN plays.started - 900 AND plays.started + 900)", (SOURCE, SOURCE))
    # a play from Plex's own history only knows when it was finished (its start is guessed from the length): it is the
    # same play as any other copy of that title finished within three hours, so it never doubles one (a rewatch is
    # still a play of its own: another day, or more than three hours apart)
    c.execute("UPDATE plays SET dup = 1 WHERE est = 1 AND dup = 0 AND rating_key != '' AND EXISTS (SELECT 1 FROM plays b WHERE "
              "NOT rv_two(b.user_id, plays.user_id) AND b.est = 0 AND b.row_id != plays.row_id AND b.rating_key = plays.rating_key "
              "AND ABS(b.started + b.duration - plays.stopped) < 10800)")
    # 0.8.16: a title watched to the end on another server (Silo, Jellyfin...) gets its watched mark pushed to Plex, and
    # Plex writes the mark in its history as a play of its own: no player, no live session behind it. It is the same
    # view as that play, finished up to a day before (the push may wait), also when the two servers' copies were not
    # joined into one title (then the same title, kind and show tell it).
    # 0.9.9: two questions, each with its own index: as one, every play was compared with every other (minutes with years of history)
    c.execute("UPDATE plays SET dup = 1 WHERE est = 1 AND dup = 0 AND server_type = 'plex' AND ("
              "EXISTS (SELECT 1 FROM plays b WHERE plays.rating_key != '' AND b.rating_key = plays.rating_key "
              "AND b.est = 0 AND b.dup = 0 AND b.row_id != plays.row_id AND b.server_type NOT IN ('plex', '') AND b.watched = 1 "
              "AND b.started + b.duration BETWEEN plays.stopped - 86400 AND plays.stopped + 3600 AND NOT rv_two(b.user_id, plays.user_id)) "
              "OR EXISTS (SELECT 1 FROM plays b WHERE b.title = plays.title AND b.title != '' AND b.show_title = plays.show_title AND b.media_type = plays.media_type "
              "AND b.est = 0 AND b.dup = 0 AND b.row_id != plays.row_id AND b.server_type NOT IN ('plex', '') AND b.watched = 1 "
              "AND b.started + b.duration BETWEEN plays.stopped - 86400 AND plays.stopped + 3600 AND NOT rv_two(b.user_id, plays.user_id)))")
    mark_parts(c)


SITTINGS = 3 * 86400     # finishes of one title this close may be sittings of one view


def _credit(view, run):
    """[(row, seconds that count)] of the plays of one view. Copies of the same evening are not added up: the recorder
    that followed it the longest tells the time, and the view never lasts more than the title. After a pause of days
    the count starts again (begun in spring, seen from the start in autumn: both evenings were real)."""
    out, sums, used, prev = [], Counter(), 0, None
    for rid, started, secs, src in view:
        if prev is not None and started - prev > SITTINGS:
            sums, used = Counter(), 0
        sums[src] += secs
        total = min(run or sums[src], max(sums.values()))
        out.append((rid, max(0, total - used)))
        used, prev = max(used, total), started
    return out


def _followed(live, at):
    """Plays were being recorded around that moment: one within a week of it. live: their starts, in order."""
    n = bisect(live, at)
    return any(abs(x - at) < 7 * 86400 for x in live[max(0, n - 1):n + 1])


def mark_parts(c):
    """0.9.0: a title counts once for each time it was really watched again, not once for each sitting. A
    film paused for hours, stopped in the credits and opened again, or resumed the next day can reach its end twice.
    A finished play is a view of its own only when, since the last one of that person (all their accounts) and title, at
    least half of it was played again; within SITTINGS the rule is strict, since a false "seen twice" is worse than a
    real one missed: nearly the whole title was played again, after the first view had ended, and the two make up most of
    two lengths.
    The minutes are counted apart for each recorder and server. Tracearr keeps a paused film as one play and Reviewarr
    as two: the same evening written by both is never added up. A play never lasted more than the time it was open for.
    A play from Plex's own history has no real length (it may be a mark, or a long pause told when it ended), so within
    SITTINGS it never adds a view. The others get part = 1: their time counts, a view more does not.
    0.9.2: real = the seconds of each play that count as time spent watching. The length a source gives may hold the
    pauses, and one evening may be written by more than one recorder or by a mark copied to another server: one view
    of a title never adds up to more than its length (see _credit).
    0.9.3: Plex writes "Mark as watched" (a click, or the mark sent by another app) in its history like a play. After a
    play of that title seen live to its end, and while plays of that server were being recorded, it is only a mark, however
    many days later: dup = 1, like any other copy. When nothing was recorded around it, it may be a real rewatch."""
    from .library import lib
    items = lib.get("items") or {}
    try:
        from .history import owners
        own = owners()
    except Exception:  # noqa: BLE001  without the links each account is a person of its own
        own = {}
    by = {}
    for r in c.execute("SELECT row_id, user_id, media_type, rating_key, title, show_title, started, duration, stopped, watched, est, "
                       "COALESCE(NULLIF(imported, ''), source), server_type, real FROM plays WHERE dup = 0 AND started > 0 ORDER BY started, row_id"):
        uid = r[1] or ""
        by.setdefault((own.get(uid) or uid, r[2], r[3] or "%s|%s" % (r[4], r[5])), []).append(r)
    live = sorted(p[6] for plays in by.values() for p in plays if not p[10] and p[12] in ("plex", ""))
    marks = []
    part, was = set(), {r for (r,) in c.execute("SELECT row_id FROM plays WHERE part != 0")}
    real = []
    for (_who, _kind, key), plays in by.items():
        run = 60 * int((items.get(key) or {}).get("minutes") or 0) or max(p[7] or 0 for p in plays)
        last, really = None, False         # the last finish: (when it ended, est); one of them was seen live
        chain, since = Counter(), Counter()   # {(recorder, server): seconds} of the view counted last, and after it
        views, seg = [], []                # the plays of each view: [(row, started, seconds, recorder and server)]
        for rid, _u, _m, _k, _t, _s, started, secs, stopped, watched, est, rec, server, _real in plays:
            if est and watched and really and server == "plex" and started - last[0] >= SITTINGS and _followed(live, started):
                marks.append((rid,))
                continue
            really = really or bool(watched and not est)
            src, secs = (rec, server), min(secs or 0, run)
            if stopped and stopped > started:
                secs = min(secs, stopped - started)
            end = max(started + secs, stopped or 0)
            since[src] += secs
            seg.append((rid, started, secs, src))
            if not watched:
                continue
            near = last is not None and started - last[0] < SITTINGS
            if last is None:
                again = True
            elif near:
                again = bool(run) and not est and not last[1] and started >= last[0] - 300 and since[src] >= .8 * run and chain[src] + since[src] >= 1.7 * run
            else:
                again = not secs or since[src] >= run / 2   # lengths not known: days apart are two views
            chain = since if again else chain + since
            since, last = Counter(), (max(end, last[0]) if last else end, est)
            if not again:
                part.add(rid)
                views[-1] += seg
            else:
                views.append(seg)
            seg = []
        old = {p[0]: (p[7] or 0, p[13]) for p in plays}
        for v in views + [seg]:
            for rid, n in _credit(v, run):
                n = n or min(1, old[rid][0])   # 1 and not 0: a total takes 0 for "length not known"
                if old[rid][1] != n:
                    real.append((n, rid))
    c.executemany("UPDATE plays SET dup = 1 WHERE row_id = ?", marks)
    c.executemany("UPDATE plays SET real = ? WHERE row_id = ?", real)
    c.executemany("UPDATE plays SET part = 0 WHERE row_id = ?", [(r,) for r in was - part])
    c.executemany("UPDATE plays SET part = 1 WHERE row_id = ?", [(r,) for r in part - was])


_dups_checked = []


def dups_once():
    """Once after a start: the duplicates marked again with today's rule (an update may change it). 0.9.9: by the background
    thread (scheduler.py), never by a page: the first one opened after an update waited for all of it."""
    if _dups_checked:
        return
    _dups_checked.append(True)
    from .tautulli import reset_counts
    with _lock, closing(hdb()) as c:
        mark_dups(c)
        c.commit()
    reset_counts()


def _done(c, new):
    if new:
        mark_dups(c)
    c.commit()
    if new:
        from .tautulli import reset_counts
        reset_counts()


# ---------------------------------------------------------------- what is playing now (Plex, Jellyfin, Emby)
def _plex_owner():
    """The plex.tv id of the account that owns the Plex server (its link), or '': Plex calls it account 1."""
    from .db import db
    with db() as c:
        r = c.execute("SELECT account_id FROM media_links WHERE server = 'plex' AND owned = 1 LIMIT 1").fetchone()
    return account_of("plex", r[0]) if r else ""


def _plex_user(uid, owner):
    a = account_of("plex", uid)
    return "plex:" + (owner if a == "1" and owner else a) if a else ""


def plex_sessions():
    """[play so far] of what Plex is playing now."""
    owner, out = _plex_owner(), []
    for m in plex._list(plex._request("/status/sessions", timeout=20), "Metadata"):
        kind = _str(m.get("type"), 20)
        if kind not in ("movie", "episode"):
            continue
        sess = m.get("Session") if isinstance(m.get("Session"), dict) else {}
        user = m.get("User") if isinstance(m.get("User"), dict) else {}
        player = m.get("Player") if isinstance(m.get("Player"), dict) else {}
        media = (m.get("Media") or [{}])[0] if isinstance(m.get("Media"), list) and m.get("Media") and isinstance(m["Media"][0], dict) else {}
        tc = m.get("TranscodeSession") if isinstance(m.get("TranscodeSession"), dict) else None
        sid = _str(sess.get("id") or m.get("sessionKey"), 80)
        uid = _plex_user(user.get("id"), owner)
        if not sid or not uid:
            continue
        decision = "direct play" if not tc else ("transcode" if _str(tc.get("videoDecision"), 20) == "transcode" else "direct stream")
        out.append({"server": "plex", "sid": sid, "user_id": uid, "user": _str(user.get("title"), 80), "media_type": kind,
                    "raw_key": _str(m.get("ratingKey"), 20), "raw_parent": _str(m.get("parentRatingKey"), 20) if kind == "episode" else "",
                    "raw_grand": _str(m.get("grandparentRatingKey"), 20) if kind == "episode" else "",
                    "title": _str(m.get("title")), "show_title": _str(m.get("grandparentTitle")), "year": _str(m.get("year"), 4),
                    "pos": (_num(m.get("viewOffset")) or 0) / 1000, "runtime": (_num(m.get("duration")) or 0) / 1000,
                    "paused": _str(player.get("state"), 20) == "paused", "device": _str(player.get("title"), 80),
                    "platform": _str(player.get("platform"), 60), "player": _str(player.get("product"), 80),
                    "src_res": _res(media.get("videoResolution")), "vcodec": _str(media.get("videoCodec"), 20),
                    "resolution": (_res(tc.get("height")) if tc and _num(tc.get("height")) else "") or _res(media.get("videoResolution")),
                    "scodec": _str(tc.get("videoCodec"), 20) if tc else _str(media.get("videoCodec"), 20),
                    "decision": decision, "server_name": "Plex"})
    return out


def mb_sessions(srv):
    """[play so far] of what a Jellyfin or Emby server is playing now (its API key sees every user's sessions)."""
    out = []
    data = srv.request("/Sessions", {"ActiveWithinSeconds": 180}, timeout=20)
    for s in data if isinstance(data, list) else []:
        if not isinstance(s, dict):
            continue
        it = s.get("NowPlayingItem") if isinstance(s.get("NowPlayingItem"), dict) else None
        ps = s.get("PlayState") if isinstance(s.get("PlayState"), dict) else {}
        if not it:
            continue
        kind = {"Movie": "movie", "Episode": "episode"}.get(_str(it.get("Type"), 20))
        iid, uid = srv.clean_id(it.get("Id")), account_of(srv.source, s.get("UserId"))
        sid = re.sub(r"[^A-Za-z0-9._-]", "", _str(s.get("Id"), 80))
        if not kind or not iid or not uid or not sid:
            continue
        tc = s.get("TranscodingInfo") if isinstance(s.get("TranscodingInfo"), dict) else {}
        method = _str(ps.get("PlayMethod"), 20)
        height = _num(tc.get("Height")) or _num(it.get("Height"))
        vs = next((x for x in (it.get("MediaStreams") or []) if isinstance(x, dict) and x.get("Type") == "Video"), {})
        out.append({"server": srv.source, "sid": sid, "user_id": srv.source + ":" + uid, "user": _str(s.get("UserName"), 80),
                    "media_type": kind, "raw_key": iid, "raw_parent": srv.clean_id(it.get("SeasonId")) if kind == "episode" else "",
                    "raw_grand": srv.clean_id(it.get("SeriesId")) if kind == "episode" else "",
                    "title": _str(it.get("Name")), "show_title": _str(it.get("SeriesName")), "year": _str(it.get("ProductionYear"), 4),
                    "pos": (_num(ps.get("PositionTicks")) or 0) / 1e7, "runtime": (_num(it.get("RunTimeTicks")) or 0) / 1e7,
                    "paused": ps.get("IsPaused") is True, "device": _str(s.get("DeviceName"), 80), "platform": _str(s.get("Client"), 60),
                    "player": _str(s.get("Client"), 80), "resolution": ("%dp" % height) if height else "",
                    "src_res": _res(vs.get("Height") or it.get("Height")), "vcodec": _str(vs.get("Codec"), 20),
                    "scodec": _str(tc.get("VideoCodec"), 20) if tc else _str(vs.get("Codec"), 20),
                    "decision": {"DirectPlay": "direct play", "DirectStream": "direct stream", "Transcode": "transcode"}.get(method, method.lower()),
                    "server_name": srv.name})
    return out


def silo_sessions():
    """0.8.13: [play so far] of what Silo is playing now (GET /admin/sessions, the same admin:monitor:read key as its
    history). A play keeps Silo's session id, so the history entry of that session later completes the same row."""
    out = []
    for batch in silo.SERVER._pages("/admin/sessions", [], timeout=20, limit=500, patient=False):
        for h in batch:
            if not isinstance(h, dict):
                continue
            kind = _str(h.get("media_type"), 20)
            cid = silo.SERVER.clean_id(h.get("media_item_id"))
            acc, prof = _str(h.get("user_id"), 64), _str(h.get("profile_id"), 64)
            sid = re.sub(r"[^A-Za-z0-9._-]", "", _str(h.get("session_id"), 120))
            if kind not in ("movie", "episode") or not cid or not sid or not silo.ACCOUNT.fullmatch(acc) or not silo.ACCOUNT.fullmatch(prof):
                continue
            method = _str(h.get("effective_play_method") or h.get("play_method"), 20).lower()
            out.append({"server": "silo", "sid": sid, "user_id": "silo:%s/%s" % (acc, prof),
                        "user": _str(h.get("profile_name") or h.get("username"), 80), "media_type": kind, "raw_key": cid,
                        "raw_parent": "", "raw_grand": "", "title": _str(h.get("media_title")), "show_title": _str(h.get("series_title")),
                        "year": "", "pos": _num(h.get("position_seconds")) or 0, "runtime": _num(h.get("file_duration")) or 0,
                        "paused": h.get("is_paused") is True, "device": _str(h.get("client_label") or h.get("client_name"), 80),
                        "platform": _str(h.get("device_platform"), 60), "player": _str(h.get("client_name"), 80),
                        "src_res": _res(h.get("source_video_resolution") or h.get("source_video_height")),
                        "vcodec": _str(h.get("source_video_codec"), 20),
                        "resolution": _res(h.get("target_resolution") or h.get("source_video_resolution")),
                        "scodec": _str(h.get("target_video_codec") or h.get("source_video_codec"), 20),
                        "decision": {"direct": "direct play", "remux": "direct stream", "direct_stream": "direct stream",
                                     "transcode": "transcode"}.get(method, method.replace("_", " ")),
                        "server_name": "Silo", "keep_sid": True})
    return out


LIVE = (("plex", plex, plex_sessions), ("jellyfin", jellyfin, lambda: mb_sessions(jellyfin.SERVER)),
        ("emby", emby, lambda: mb_sessions(emby.SERVER)), ("silo", silo, silo_sessions))


def _finish(c, live, k, kmap):
    """A play that ended (or was not seen for a long time) goes to the table. One that cannot be read is left out: it
    stopped the others, at every look."""
    try:
        return _ended(c, live, k, kmap)
    except (ArithmeticError, KeyError, TypeError, ValueError) as e:
        from .logs import log
        log("app", "A play of %s could not be recorded (%s)" % (k.split("|")[0], type(e).__name__), "warn", user="", ip="")
        return False


def _ended(c, live, k, kmap):
    d = live.pop(k)
    c.execute("DELETE FROM live_plays WHERE k = ?", (k,))
    runtime = finite(d.get("runtime")) or 0
    secs = max(0, int(d["last"] - d["first"] - d.get("paused_s", 0)))
    if runtime:
        secs = min(secs, int(runtime))
    pct = int(round(100 * min(1.0, d.get("pos_max", 0) / runtime))) if runtime else 0
    watched = pct >= WATCHED_PCT
    if secs < MIN_SECS and not watched:
        return False
    # one session may play several titles in a row (the next episode): each play its own row
    p = dict(d["play"], started=int(d["first"]), stopped=int(d["last"]), duration=secs, percent=pct, watched=watched,
             sid=d["play"]["sid"] if d["play"].get("keep_sid") else "%s|%s|%d" % (d["play"]["sid"], d["play"]["raw_key"], int(d["first"])))
    return store(c, p, kmap)


def _waits(name):
    """Silo at an address nobody confirmed yet: its account numbers may be other people's."""
    if name != "silo":
        return False
    from . import siloserver
    if siloserver.held():
        _note(name, False, siloserver.HELD)
        return True
    return False


def poll_live(at=None):
    """One look at what every server is playing; the plays that ended since the last look are kept."""
    at = at or time.time()
    new, looks = 0, []
    for name, mod, fetch in LIVE:   # 0.9.8: every server asked first, then the database: it was held while they answered
        if not mod.configured() or _waits(name):
            continue
        try:
            looks.append((name, fetch()))
        except Exception as e:  # noqa: BLE001  the plays under way wait: maybe the server is only restarting
            _note(name, False, safe_error(e))
            continue
        _note(name, True)
    with _lock, closing(hdb()) as c:
        live = {k: json.loads(v) for k, v in c.execute("SELECT k, data FROM live_plays")}
        kmap = None
        for name, now_playing in looks:
            seen = set()
            for s in now_playing:
                k = "%s|%s|%s" % (name, s["sid"], s["raw_key"])
                seen.add(k)
                d = live.get(k)
                if not d:
                    d = live[k] = {"first": at, "last": at, "pos0": s["pos"], "pos_max": s["pos"], "paused_s": 0, "runtime": s["runtime"]}
                elif s["paused"] and d.get("paused"):   # paused at both looks: the time between did not play
                    d["paused_s"] = d.get("paused_s", 0) + max(0, at - d["last"])
                d.update(last=at, paused=s["paused"], pos=s["pos"], pos_max=max(d.get("pos_max", 0), s["pos"]),   # 0.8.16 pos: Now playing
                         runtime=s["runtime"] or d.get("runtime", 0),
                         play={x: s[x] for x in s if x not in ("pos", "runtime", "paused")})
                c.execute("INSERT INTO live_plays (k, data) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET data = excluded.data", (k, json.dumps(d)))
            for k in [k for k in live if k.startswith(name + "|") and k not in seen]:
                kmap = kmap or _keys()
                if _finish(c, live, k, kmap):
                    new += 1
                    _note(name, True, last_play=now())
        for k in [k for k, d in live.items() if at - d["last"] > GONE_AFTER]:   # a server unreachable for long, or removed
            kmap = kmap or _keys()
            new += _finish(c, live, k, kmap)
        _done(c, new)
    state["last_live"] = at
    return new


# ---------------------------------------------------------------- the servers' own history (Plex, Silo)
def plex_history(c, kmap):
    """Plex's history (every play Plex counted): the ones Reviewarr did not see, without their details."""
    from .library import lib
    since = int(load_settings()["history"].get("plex_after") or 0)
    owner, start, new, newest = _plex_owner(), 0, 0, since
    by_px = {str(i["px"]): i for i in (lib.get("items") or {}).values() if i.get("px")}
    while start < MAX_HISTORY:
        params = {"sort": "viewedAt:desc", "X-Plex-Container-Start": start, "X-Plex-Container-Size": 500}
        if since:
            params["viewedAt>"] = since - 3600
        rows = plex._list(plex._request("/status/sessions/history/all", params, timeout=60), "Metadata")
        for h in rows:
            kind, at = _str(h.get("type"), 20), int(_num(h.get("viewedAt")) or 0)
            hid = re.sub(r"\D", "", _str(h.get("historyKey"), 80))
            uid = _plex_user(h.get("accountID"), owner)
            rk = _str(h.get("ratingKey"), 20)
            if kind not in ("movie", "episode") or not 0 < at < time.time() + 86400 or not hid or not uid or not plex.KEY.fullmatch(rk or "x"):
                continue
            newest = max(newest, at)
            mins = int((by_px.get(rk) or {}).get("minutes") or 0)
            if c.execute("SELECT 1 FROM plays WHERE source = ? AND user_id = ? AND raw_key = ? AND server_type = 'plex' "
                         "AND ? BETWEEN started - 1800 AND MAX(stopped, started) + 1800", (SOURCE, uid, rk, at)).fetchone():
                continue   # recorded while it played, with every detail
            new += store(c, {"server": "plex", "sid": "h" + hid, "user_id": uid, "user": "", "media_type": kind, "raw_key": rk,
                             "raw_parent": _str(h.get("parentRatingKey"), 20) if kind == "episode" else "",
                             "raw_grand": _str(h.get("grandparentRatingKey"), 20) if kind == "episode" else "",
                             "title": _str(h.get("title")), "show_title": _str(h.get("grandparentTitle")),
                             "started": at - mins * 60, "stopped": at, "duration": mins * 60, "percent": 100, "watched": True, "est": True,
                             "server_name": "Plex"}, kmap)
        c.commit()   # not held while the next page arrives
        start += len(rows)
        if len(rows) < 500:
            break
    if newest > since:
        update_section("history", plex_after=newest)
    return new


def silo_history(c, kmap):
    """Silo's own playback history: every play with its details (admin:monitor:read)."""
    h = load_settings()["history"]
    since = (h.get("silo_after") or "") if h.get("silo_rev") == SILO_REV else ""   # 0.8.13: read once more from the start
    q = [("completed", "all")] + ([("ended_after", since)] if since else [])
    new, newest = 0, since
    for batch in silo.SERVER._pages("/admin/playback-history", q, limit=MAX_HISTORY):
        for h in batch:
            kind = _str(h.get("media_type"), 20)
            cid = silo.SERVER.clean_id(h.get("media_item_id"))
            acc, prof = _str(h.get("user_id"), 64), _str(h.get("profile_id"), 64)
            sid = re.sub(r"[^A-Za-z0-9._-]", "", _str(h.get("session_id"), 120))
            start, end = _ts(h.get("started_at")), _ts(h.get("ended_at"))
            if kind not in ("movie", "episode") or not cid or not sid or not start or not silo.ACCOUNT.fullmatch(acc) or not silo.ACCOUNT.fullmatch(prof):
                continue
            ended = _str(h.get("ended_at"), 40)
            newest = max(newest, ended)
            total, played = _num(h.get("duration_seconds")) or 0, _num(h.get("played_seconds")) or 0
            pos = _num(h.get("end_position_seconds")) or 0
            pct = int(round(100 * min(1.0, pos / total))) if total else (100 if h.get("completed") is True else 0)
            season = _num(h.get("season_number"))
            series = silo.SERVER.clean_id(h.get("series_id")) if h.get("series_id") else ""
            new += store(c, {"server": "silo", "sid": sid, "user_id": "silo:%s/%s" % (acc, prof),
                             "user": _str(h.get("profile_name") or h.get("username"), 80), "media_type": kind, "raw_key": cid,
                             "raw_parent": silo.season_id(series, int(season)) if series and season is not None else "",
                             "raw_grand": series, "title": _str(h.get("media_title")), "show_title": _str(h.get("series_title")),
                             "started": start, "stopped": end or start, "duration": int(played),
                             "percent": pct, "watched": h.get("completed") is True or pct >= WATCHED_PCT,   # like the plays seen live
                             "device": _str(h.get("client_name"), 80),
                             "platform": _str(h.get("device_platform"), 60), "player": _str(h.get("client_name"), 80),
                             "resolution": _str(h.get("target_resolution") or h.get("source_resolution"), 10),
                             "src_res": _str(h.get("source_resolution"), 10),
                             "decision": {"direct": "direct play", "remux": "direct stream", "transcode": "transcode"}.get(
                                 _str(h.get("video_decision"), 20), _str(h.get("play_method"), 20).replace("_", " ")),
                             "server_name": "Silo"}, kmap, refresh=True)
        c.commit()
    if (newest and newest != since) or h.get("silo_rev") != SILO_REV:
        update_section("history", silo_after=max(newest, h.get("silo_after") or ""), silo_rev=SILO_REV)
    return new


HISTORY = (("plex", plex, plex_history), ("silo", silo, silo_history))


def read_history():
    """The servers' own history since the last read (Plex, Silo)."""
    new = 0
    with _lock, closing(hdb()) as c:
        kmap = _keys()
        for name, mod, fn in HISTORY:
            if not mod.configured() or _waits(name):
                continue
            try:
                n = fn(c, kmap)
                c.commit()
                new += n
                _note(name, True, last_play=now() if n else None)
            except Exception as e:  # noqa: BLE001
                _note(name, False, safe_error(e))
        _done(c, new)
    state["last_history"] = time.time()
    return new


def tick():
    """The background loop's step: what is playing every POLL seconds, the servers' history every HISTORY_EVERY."""
    if not enabled():
        return 0
    n = poll_live()
    if time.time() - state["last_history"] >= HISTORY_EVERY:
        n += read_history()
    return n


# ---------------------------------------------------------------- who sees which plays
def viewer_ids(owner, admin=False):
    """The server accounts whose plays are this Reviewarr user's: their links; an admin without a Plex link also
    gets the plays of the account that owns the Plex server (like the watched marks of the scan)."""
    from .medialinks import PIN_MSG, links_of
    out, owned = [], False
    for lk in links_of(owner):
        if lk["server"] == "silo" and lk["read_error"] == PIN_MSG:   # a PIN set on the profile since: the link waits, its history too
            continue
        a = account_of(lk["server"], lk["account_id"])
        if a:
            out.append(lk["server"] + ":" + a)
        owned = owned or (lk["server"] == "plex" and lk["owned"])
    if owned or (admin and plex.configured() and not any(x.startswith("plex:") for x in out)):
        out.append("plex:1")
    if owner and _has_imported("rv:" + str(owner).lower()):   # 0.8.13: plays imported for this user (history.py)
        out.append("rv:" + str(owner).lower())
    if owner:   # 0.8.13: the Plex account of their Tautulli / Tracearr person, and accounts given by hand
        from .auth import get_user
        from .history import extra_ids
        u = get_user(owner)
        if u:
            out += [x for x in extra_ids(u) if x not in out]
    return out


def _has_imported(uid):
    from .tautulli import hdb as _hdb
    try:
        with closing(_hdb()) as c:
            return c.execute("SELECT 1 FROM plays WHERE user_id = ? LIMIT 1", (uid,)).fetchone() is not None
    except Exception:  # noqa: BLE001
        return False


def people():
    """[{id, name, plays}] of the server accounts with plays recorded by Reviewarr (Stats' picker, admins)."""
    from .tautulli import hdb as _hdb
    names = {"plex": "Plex", "jellyfin": "Jellyfin", "emby": "Emby", "silo": "Silo", "rv": "imported"}
    with closing(_hdb()) as c:
        rows = c.execute("SELECT user_id, MAX(user), COUNT(*) FROM plays WHERE watched = 1 AND dup = 0 AND source = ? "
                         "GROUP BY user_id ORDER BY 3 DESC", (SOURCE,)).fetchall()
    known = account_names()
    return [{"id": uid, "name": "%s (%s)" % (known.get(uid) or nm or uid.split(":", 1)[1], names.get(uid.split(":", 1)[0], "")), "plays": n}
            for uid, nm, n in rows if ACCOUNT.fullmatch(uid or "")]


def account_names():
    """0.8.13: {'plex:<id>': name} of the Plex accounts Tautulli or Tracearr know (Plex's own history gives only the id)."""
    s = load_settings()
    out = {}
    for u in s["tautulli"].get("users") or []:
        if isinstance(u, dict) and re.fullmatch(r"\d{1,20}", str(u.get("id") or "")):
            out["plex:" + str(u["id"])] = str(u.get("name") or "")[:80]
    for u in s["tracearr"].get("users") or []:
        if isinstance(u, dict) and u.get("plex"):
            out.setdefault("plex:" + str(u["plex"]), str(u.get("name") or "")[:80])
    return {k: v for k, v in out.items() if v}


def status():
    """Settings › Viewing history: on or off, each server's state, the plays recorded."""
    from .tautulli import hdb as _hdb
    with closing(_hdb()) as c:
        n, first = c.execute("SELECT COUNT(*), MIN(started) FROM plays WHERE source = ?", (SOURCE,)).fetchone()
    servers = {}
    for name, mod in (("plex", plex), ("jellyfin", jellyfin), ("emby", emby), ("silo", silo)):
        if mod.configured():
            s = state["servers"].get(name) or {}
            servers[name] = {"ok": s.get("ok"), "error": s.get("error") or "", "last_play": s.get("last_play") or "",
                             "how": "both" if name in ("plex", "silo") else "live"}
    since = datetime.fromtimestamp(first, timezone.utc).isoformat(timespec="seconds") if first else ""
    with closing(_hdb()) as c:   # 0.8.13: what Stats can count, by where the plays come from (Settings › Library)
        rows = c.execute("SELECT source, COUNT(*), SUM(watched = 1 AND dup = 0), SUM(dup = 1), MAX(started), "
                         "SUM(watched = 1 AND dup = 0 AND (CASE WHEN media_type = 'movie' THEN rating_key ELSE grand_key END) = '') "
                         "FROM plays GROUP BY source").fetchall()
    names = {SOURCE: "Reviewarr", "tracearr": "Tracearr", "tautulli": "Tautulli"}
    check = [{"source": names.get(src, src or "?"), "plays": total or 0, "counted": counted or 0, "dups": dups or 0, "nokey": nokey or 0,
              "last": datetime.fromtimestamp(last, timezone.utc).isoformat(timespec="seconds") if last else ""}
             for src, total, counted, dups, last, nokey in rows]
    return {"record": enabled(), "plays": n or 0, "since": since, "servers": servers, "check": check}
