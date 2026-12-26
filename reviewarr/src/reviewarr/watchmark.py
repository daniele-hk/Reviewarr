"""0.8.13 Mark watched / Mark unwatched on the title page, on every server the user linked that allows it,
always with the user's own link (never the admin's key): Plex with their Link Plex key (/:/scrobble, /:/unscrobble),
Jellyfin and Emby with their link's token (/Users/{id}/PlayedItems/{item}), Silo with their personal key when it may
write (POST / DELETE /watched/{id}, scope watch:write). The line under the button says where it goes and why a server
is skipped. Every request goes through the servers' clients (netguard)."""
from datetime import datetime, timezone

from .db import db
from .logs import log
from .util import now, safe_error

SERVERS = ("plex", "jellyfin", "emby", "silo")
# 0.8.14: with "Mark watched / unwatched also changes it on the servers" off, the mark stays in Reviewarr (this table)
DDL = """CREATE TABLE IF NOT EXISTS local_marks (owner TEXT NOT NULL COLLATE NOCASE, key TEXT NOT NULL, watched INTEGER NOT NULL,
         at TEXT NOT NULL DEFAULT '', PRIMARY KEY (owner, key))"""
FIELD = {"plex": "px", "jellyfin": "jf", "emby": "em", "silo": "si"}
LEVELS = ("movie", "show", "season", "episode")
READ_ONLY = "your Silo link can only read (link Silo again in Settings › My servers to allow it)"


def _configured(server):
    from . import medialinks, plex
    return plex.configured() if server == "plex" else medialinks.MB[server].configured()


def targets(owner, item):
    """[{server, name, ok, why}] for the title page: which of the user's servers take the mark, and why the others
    do not. No request leaves Reviewarr. [] without any link (the button is not shown)."""
    from . import medialinks
    if not item or item.get("level") not in LEVELS or item.get("manual") or item.get("external"):
        return []
    links = {lk["server"]: lk for lk in medialinks.links_of(owner)}
    if not links:
        return []
    out = []
    for s in SERVERS:
        name, has = medialinks.NAMES[s], bool(item.get(FIELD[s]))
        if s not in links or not has:   # 0.8.13: only the servers you linked that have the title: nothing said about the others
            continue
        why = ""
        if not _configured(s):
            why = "%s is no longer set up on this Reviewarr" % name
        elif s == "silo" and (not medialinks.silo_rater(owner) or medialinks.silo_can_write(owner) is False):
            why = READ_ONLY
        out.append({"server": s, "name": name, "ok": not why, "why": why})
    return out


def _send(owner, server, item, watched):
    from . import medialinks, plex
    iid = str(item.get(FIELD[server]) or "")
    if server == "plex":
        plex.scrobble(iid, watched, token=medialinks.plex_key_of(owner))
    elif server == "silo":
        key, profile = medialinks.silo_rater(owner)
        medialinks.MB["silo"].set_watched(key, profile, iid, watched)
    else:
        token, uid = medialinks.link_token(owner, server)
        from .jellyfin import device_of
        # 0.9.7: one movie or episode is watched now; of a whole show the episodes seen before keep their own dates
        at = datetime.now(timezone.utc) if watched and item["level"] in ("movie", "episode") else None
        medialinks.MB[server].set_played(uid, token, device_of(owner), iid, watched, at)


def _remember(owner, server, item, watched):
    """The user's own copy of the mark at once (the next read of the link brings the episodes)."""
    unplayed = 0 if watched and item["level"] in ("show", "season") else -1
    with db() as c:
        c.execute("INSERT OR REPLACE INTO media_watched (owner, server, ext, watched, watched_at, unplayed) VALUES (?,?,?,?,?,?)",
                  (owner, server, str(item[FIELD[server]]), 1 if watched else 0, now() if watched else "", unplayed))
        c.commit()


def on_servers(owner):
    """Whether this user's Mark watched also changes the servers (Settings › Reviews, on by default)."""
    from . import ai
    return ai.ai_prefs(owner).get("push_watched", True) is not False


def local_marks(owner):
    """{library key: (watched, at)} of the marks kept in Reviewarr only."""
    with db() as c:
        return {k: (bool(w), at) for k, w, at in c.execute("SELECT key, watched, at FROM local_marks WHERE owner = ?", (owner,))}


def _local(owner, key, watched):
    """watched None: the Reviewarr-only mark goes (the servers decide again)."""
    with db() as c:
        if watched is None:
            c.execute("DELETE FROM local_marks WHERE owner = ? AND key = ?", (owner, key))
        else:
            c.execute("INSERT OR REPLACE INTO local_marks (owner, key, watched, at) VALUES (?,?,?,?)",
                      (owner, key, 1 if watched else 0, now()))   # 0.8.15: Unwatched has its time too (a later play wins)
        c.commit()


def mark(owner, item, watched):
    """[{server, name, ok, msg}] for each server the user linked: done, skipped (why) or refused (why). 0.8.14: with
    the servers switch off, one row for Reviewarr itself (the mark is kept here only)."""
    from . import medialinks
    if not on_servers(owner):
        _local(owner, item["key"], watched)
        medialinks._cache.clear()
        return [{"server": "reviewarr", "name": "Reviewarr", "ok": True, "msg": ""}]
    out = []
    for t in targets(owner, item):
        if not t["ok"]:
            out.append({"server": t["server"], "name": t["name"], "ok": False, "msg": t["why"]})
            continue
        s = t["server"]
        try:
            _send(owner, s, item, watched)
        except Exception as e:  # noqa: BLE001
            code = getattr(e, "code", None)
            if s == "silo" and code in (401, 403):
                medialinks.set_silo_scopes(owner, ["watch:read"])   # the key may only read: said at once next time
                msg = READ_ONLY
            elif code in (401, 403):
                msg = "%s no longer accepts your link: link it again in Settings › My servers" % t["name"]
            else:
                log("app", "Mark %s on %s for %s: %s" % ("watched" if watched else "unwatched", t["name"], owner, safe_error(e)), "warn")
                msg = safe_error(e, t["name"] + ": ")
            out.append({"server": s, "name": t["name"], "ok": False, "msg": msg})
            continue
        _remember(owner, s, item, watched)
        out.append({"server": s, "name": t["name"], "ok": True, "msg": ""})
    if any(r["ok"] for r in out):
        # 0.8.15: Unwatched is kept here too, so the viewing history and a server not changed do not undo it
        _local(owner, item["key"], None if watched else False)
        medialinks._cache.clear()
        for r in out:   # a show or a season: the episodes' marks come with the next read of the link (in the background)
            if r["ok"] and item["level"] in ("show", "season"):
                try:
                    medialinks.read_soon(owner, r["server"])
                except Exception:  # noqa: BLE001
                    pass
    return out
