"""0.8.16 Media hub › Now playing: what the media servers play right now.

Only an admin who owns or runs a media server (their link to it is the owner's: media_links.owned) sees it, and only
the streams of the servers they own: an admin who owns Plex sees Plex, one who runs Jellyfin sees Jellyfin, one who
owns both sees both. Nothing is asked to the servers here: the streams are the ones the viewing history already looks
at every 45 seconds (playlog.poll_live, table live_plays). With the viewing history switched off there is nothing to
show, and the page says why."""
import json
import time
from contextlib import closing

FRESH = 3 * 60   # a stream not seen at the looks of the last 3 minutes has ended (or its server stopped answering)
MAX = 50


def owned_servers(username):
    """The media servers (plex, jellyfin, emby, silo) this user's own links own or run, among the ones set up."""
    from . import emby, jellyfin, plex, silo
    from .medialinks import links_of
    up = {n for n, m in (("plex", plex), ("jellyfin", jellyfin), ("emby", emby), ("silo", silo)) if m.configured()}
    return sorted({lk["server"] for lk in links_of(username) if lk.get("owned")} & up)


def streams(username):
    """{servers, streams, off, seen} for the owner's servers only; None when they own none."""
    from . import playlog
    from .library import lib
    own = owned_servers(username)
    if not own:
        return None
    names = {"plex": "Plex", "jellyfin": "Jellyfin", "emby": "Emby", "silo": "Silo"}
    out = {"servers": [{"server": s, "name": names[s]} for s in own], "streams": [], "off": not playlog.enabled(),
           "seen": int(playlog.state.get("last_live") or 0)}
    if out["off"]:
        return out
    now = time.time()
    with closing(playlog.hdb()) as c:
        rows = [json.loads(v) for (v,) in c.execute("SELECT data FROM live_plays")]
    items, kmap = lib.get("items") or {}, None
    from .tracearr import keys_for
    for d in rows:
        p = d.get("play") if isinstance(d.get("play"), dict) else {}
        srv = p.get("server")
        if srv not in own or now - float(d.get("last") or 0) > FRESH:
            continue
        kmap = kmap if kmap is not None else playlog._keys()
        key = keys_for(srv, str(p.get("raw_key") or ""), kmap)
        it = items.get(key) or {}
        show_key = it.get("show_key") or keys_for(srv, str(p.get("raw_grand") or ""), kmap)
        ep = "S%d E%d" % (int(it.get("season") or 0), int(it.get("episode") or 0)) if it.get("level") == "episode" and it.get("episode") else ""
        out["streams"].append({
            "server": srv, "server_name": names.get(srv, srv), "user": str(p.get("user") or "")[:80],
            "kind": "episode" if p.get("media_type") == "episode" else "movie",
            "title": str(p.get("title") or "")[:200], "show": str(p.get("show_title") or "")[:200], "ep": ep,
            "key": key if key in items else "", "show_key": show_key if show_key in items else "",
            "device": str(p.get("device") or "")[:80], "player": str(p.get("player") or "")[:80],
            "pos": int(float(d.get("pos", d.get("pos_max")) or 0)), "runtime": int(float(d.get("runtime") or 0)),
            "paused": bool(d.get("paused")), "decision": str(p.get("decision") or "")[:20],
            "src_res": str(p.get("src_res") or "")[:10], "vcodec": str(p.get("vcodec") or "")[:20],
            "resolution": str(p.get("resolution") or "")[:10], "scodec": str(p.get("scodec") or "")[:20],
            "since": int(float(d.get("first") or 0))})
    out["streams"] = sorted(out["streams"], key=lambda s: s["since"])[:MAX]
    return out
