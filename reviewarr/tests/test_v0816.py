"""0.8.16: Tautulli as complete as Tracearr: device, sittings, server and the quality of every play (get_stream_data),
How you finish / curiosities and "On your servers" from Tautulli's plays."""
from contextlib import closing

import pytest


from test_v0813_history import _guest


def _row(rid, key="101", kind="movie", watched=1, started=1_760_000_000, group=1, **kw):
    r = {"row_id": rid, "media_type": kind, "rating_key": key, "parent_rating_key": "", "grandparent_rating_key": "",
         "user_id": 7, "friendly_name": "Alice", "title": "Dune: Part Two", "grandparent_title": "", "year": 2024,
         "started": started, "duration": 7200, "percent_complete": 100 if watched else 40, "watched_status": watched,
         "player": "Living room TV", "product": "Plex for Android (TV)", "platform": "Android",
         "transcode_decision": "direct play", "group_count": group}
    r.update(kw)
    return r


@pytest.fixture
def tt(monkeypatch):
    """Tautulli as the viewing history, answered by a fake: history rows, the server name, stream data per row."""
    from reviewarr import tautulli
    state = {"history": [], "streams": {}, "down": False, "asked": []}

    def fake(cmd, **params):
        if state["down"]:
            raise tautulli.TautulliError("Could not reach Tautulli: refused")
        if cmd == "get_history":
            rows = state["history"] if not params.get("start") else []
            return {"data": rows, "recordsFiltered": len(rows)}
        if cmd == "get_server_friendly_name":
            return "Home Plex"
        if cmd == "get_users":
            return [{"user_id": 7, "username": "alice", "friendly_name": "Alice"}]
        if cmd == "get_stream_data":
            state["asked"].append(params["row_id"])
            d = state["streams"].get(params["row_id"])
            if d is None:
                raise tautulli.TautulliError("No data")
            return d
        raise AssertionError(cmd)
    monkeypatch.setattr(tautulli, "tautulli_get", fake)
    monkeypatch.setattr(tautulli, "tautulli_on", lambda: True)
    with closing(tautulli.hdb()) as c:
        c.execute("DELETE FROM plays")
        c.commit()
    return state


def _plays():
    from reviewarr import tautulli
    with closing(tautulli.hdb()) as c:
        c.row_factory = __import__("sqlite3").Row
        return {r["row_id"]: dict(r) for r in c.execute("SELECT * FROM plays")}


def test_sync_keeps_device_sittings_and_server(client, tt):
    from reviewarr import tautulli
    tt["history"] = [_row(1, group=3)]
    assert tautulli.tautulli_sync(full=True)["new"] == 1
    p = _plays()[1]
    assert p["device"] == "Living room TV" and p["player"] == "Plex for Android (TV)"
    assert p["segments"] == 3 and p["server"] == "Home Plex" and p["source"] == "tautulli" and p["q_read"] == 0


def test_quality_is_asked_once_and_survives_a_new_read(client, tt):
    from reviewarr import tautulli
    tt["history"] = [_row(1), _row(2, started=1_760_100_000)]
    tt["streams"] = {1: {"video_full_resolution": "4k", "stream_video_full_resolution": "1080p", "video_codec": "hevc",
                         "stream_video_codec": "h264", "video_decision": "transcode"}}
    tautulli.tautulli_sync(full=True)
    assert tautulli.quality_tick() == 2
    assert tt["asked"] == [2, 1]   # the newest first
    p = _plays()
    assert (p[1]["src_res"], p[1]["resolution"], p[1]["vcodec"], p[1]["scodec"], p[1]["decision"]) == ("4k", "1080p", "hevc", "h264", "transcode")
    assert p[2]["q_read"] == 1 and p[2]["resolution"] == ""   # Tautulli had nothing: not asked again
    tautulli.tautulli_sync(full=True)   # read again: the quality stays
    assert _plays()[1]["resolution"] == "1080p"
    assert tautulli.quality_tick() == 0 and tt["asked"] == [2, 1]


def test_quality_values_are_checked(client, tt):
    from reviewarr import tautulli
    tt["history"] = [_row(1)]
    tt["streams"] = {1: {"video_resolution": "<b>x</b>", "stream_video_resolution": "720", "video_codec": "h264\"><img>"}}
    tautulli.tautulli_sync(full=True)
    tautulli.quality_tick()
    p = _plays()[1]
    assert p["src_res"] == "" and p["resolution"] == "720p" and p["vcodec"] == ""


def test_quality_stops_when_tautulli_is_down(client, tt):
    from reviewarr import tautulli
    tt["history"] = [_row(1)]
    tautulli.tautulli_sync(full=True)
    tt["down"] = True
    with pytest.raises(tautulli.TautulliError):
        tautulli.quality_tick()
    assert _plays()[1]["q_read"] == 0   # asked again when it is back


def test_how_you_finish_from_tautulli(client, tt):
    from reviewarr import tautulli, tracearr
    tt["history"] = [_row(1, group=1), _row(2, key="102", group=3, started=1_760_100_000), _row(3, key="103", watched=0)]
    tautulli.tautulli_sync(full=True)
    f = tracearr.finish_split("")
    assert (f["one"], f["many"], f["left"]) == (1, 1, 1)


def test_on_your_servers_from_tautulli(client, tt):
    from reviewarr import tautulli
    tt["history"] = [_row(1), _row(2, started=1_760_100_000)]
    tautulli.tautulli_sync(full=True)
    assert client.get("/api/state").json["srvhist"] == "Tautulli"
    r = client.get("/api/tracearr/media?key=101&window=all_time").json
    assert r["ok"] and r["copies"] is None
    assert r["watchers"][0]["name"] == "Alice" and r["watchers"][0]["plays"] == 2 and r["watchers"][0]["pct"] == 100


def test_on_your_servers_is_for_admins(client, tt):
    g = _guest(client)
    st = g.get("/api/state").json
    assert st.get("admin") is False and st.get("srvhist") == "" and not st.get("srvinfo")
    assert g.get("/api/tracearr/media?key=101").status_code == 403


def test_on_your_servers_refuses_anonymous(anon):
    assert anon.get("/api/tracearr/media?key=101").status_code == 401


def test_import_copies_the_quality_and_completes_it_later(client, tt, monkeypatch):
    """Moving from Tautulli to Reviewarr's own history: the copies carry the whole quality, and a copy made before
    Tautulli's quality was read gets it at the next import."""
    from reviewarr import history, tautulli
    monkeypatch.setattr(history, "_source", lambda: "tautulli")
    tt["history"] = [_row(1)]
    tautulli.tautulli_sync(full=True)
    assert history.run_import({"7": "owner"}, "owner")["imported"] == 1
    tt["streams"] = {1: {"video_full_resolution": "4k", "stream_video_full_resolution": "4k", "video_codec": "hevc"}}
    tautulli.quality_tick()
    history.run_import({"7": "owner"}, "owner")
    copy = [p for p in _plays().values() if p["imported"] == "tautulli"][0]
    assert (copy["src_res"], copy["resolution"], copy["vcodec"], copy["user_id"]) == ("4k", "4k", "hevc", "rv:owner")


# ------------------------------------------------------------------ Now playing
def _np_setup(monkeypatch, owned):
    """Plex and Jellyfin set up; one stream on each in live_plays; 'owner' links the servers in owned as their owner."""
    import json
    import time
    from reviewarr import jellyfin, plex, playlog
    from reviewarr.db import db
    monkeypatch.setattr(plex, "configured", lambda: True)
    monkeypatch.setattr(jellyfin, "configured", lambda: True)
    with db() as c:
        for s in owned:
            c.execute("INSERT INTO media_links (owner, server, account, account_id, owned) VALUES ('owner', ?, 'me', '4242', 1)", (s,))
        c.commit()
    now = time.time()
    with closing(playlog.hdb()) as c:
        c.execute("DELETE FROM live_plays")
        for srv, title in (("plex", "Dune: Part Two"), ("jellyfin", "<b>Frieren</b>")):
            c.execute("INSERT INTO live_plays (k, data) VALUES (?, ?)", ("%s|s1|1" % srv, json.dumps({
                "first": now - 600, "last": now - 20, "pos": 300, "pos_max": 300, "runtime": 1200, "paused": False,
                "play": {"server": srv, "user": "Alice", "media_type": "movie", "raw_key": "1", "title": title,
                         "device": "TV", "player": "App", "decision": "transcode", "src_res": "4k", "resolution": "1080p"}})))
        c.execute("INSERT INTO live_plays (k, data) VALUES (?, ?)", ("plex|old|2", json.dumps({
            "first": now - 9000, "last": now - 3600, "play": {"server": "plex", "title": "Gone", "media_type": "movie"}})))
        c.commit()


def test_now_playing_shows_only_the_servers_you_own(client, monkeypatch):
    _np_setup(monkeypatch, ["plex"])
    assert client.get("/api/state").json["nowplaying"] is True
    r = client.get("/api/hub/nowplaying").json
    assert r["ok"] and [s["server"] for s in r["servers"]] == ["plex"]
    assert [s["title"] for s in r["streams"]] == ["Dune: Part Two"]   # not Jellyfin's, not the one that ended
    s = r["streams"][0]
    assert (s["pos"], s["runtime"], s["decision"], s["src_res"], s["resolution"]) == (300, 1200, "transcode", "4k", "1080p")


def test_now_playing_with_both_servers_owned(client, monkeypatch):
    _np_setup(monkeypatch, ["plex", "jellyfin"])
    titles = sorted(s["title"] for s in client.get("/api/hub/nowplaying").json["streams"])
    assert titles == ["<b>Frieren</b>", "Dune: Part Two"]   # escaped by the page (esc), kept as the server sent it


def test_now_playing_refuses_an_admin_who_owns_no_server(client, monkeypatch):
    _np_setup(monkeypatch, [])
    assert client.get("/api/state").json["nowplaying"] is False
    assert client.get("/api/hub/nowplaying").status_code == 403


def test_now_playing_refuses_users_even_with_an_owned_link(client, monkeypatch):
    from reviewarr.db import db
    _np_setup(monkeypatch, [])
    g = _guest(client)
    with db() as c:
        c.execute("INSERT INTO media_links (owner, server, account, account_id, owned) VALUES ('guest', 'plex', 'g', '1', 1)")
        c.commit()
    assert g.get("/api/hub/nowplaying").status_code == 403
    assert g.get("/api/state").json["nowplaying"] is False


def test_now_playing_refuses_anonymous(anon):
    assert anon.get("/api/hub/nowplaying").status_code == 401


def test_now_playing_says_when_the_history_is_off(client, monkeypatch):
    from reviewarr import settings
    _np_setup(monkeypatch, ["plex"])
    settings.update_section("history", record=False)
    r = client.get("/api/hub/nowplaying").json
    assert r["ok"] and r["off"] is True and r["streams"] == []


# ------------------------------------------------------------------ the bell: New and Read
def _notices(owner, unread, read):
    from reviewarr.db import db
    with db() as c:
        for k in range(read):
            c.execute("INSERT INTO notices (owner, at, kind, title, body, link, dkey, pending, app, read) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (owner, "2026-12-01T10:00:00", "review", "old %d" % k, "", "#/home", "o%d" % k, 0, 1, 1))
        for k in range(unread):
            c.execute("INSERT INTO notices (owner, at, kind, title, body, link, dkey, pending, app, read) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (owner, "2026-11-01T10:00:00", "review", "new %d" % k, "", "#/home", "n%d" % k, 0, 1, 0))
        c.commit()


def test_the_bell_gets_every_unread_notice_and_the_last_40_read(client):
    _notices("owner", 45, 50)   # unread ones older than every read one: none is lost behind them
    j = client.get("/api/notices").json
    assert j["unread"] == 45
    assert sum(1 for n in j["items"] if not n["read"]) == 45 and sum(1 for n in j["items"] if n["read"]) == 40
    assert client.get("/api/notices?count=1").json["items"] == []


def test_the_bell_shows_only_your_own_notices(client, monkeypatch):
    g = _guest(client)
    _notices("owner", 3, 0)
    assert g.get("/api/notices").json["unread"] == 0 and g.get("/api/notices").json["items"] == []


# ------------------------------------------------------------------ Server activity: a watched mark pushed to Plex is not a view
def test_a_mark_pushed_to_plex_is_not_a_second_view(client):
    import time
    from reviewarr import playlog, serverstats
    now = int(time.time()) - 3 * 86400
    with closing(playlog.hdb()) as c:
        c.execute("DELETE FROM plays")
        cols = "(row_id, user_id, user, media_type, rating_key, title, show_title, started, stopped, duration, percent, watched, server_type, source, est)"
        c.execute("INSERT INTO plays %s VALUES (1, 'silo:a/p', 'Haki', 'movie', 'k-silo', 'Wildwood', '', ?, ?, 6000, 100, 1, 'silo', 'builtin', 0)" % cols,
                  (now, now + 6000))
        # the mark Plex writes when Reviewarr pushes "watched" two hours later; the two copies were not joined (another key)
        c.execute("INSERT INTO plays %s VALUES (2, 'plex:1', '', 'movie', 'px55', 'Wildwood', '', ?, ?, 6000, 100, 1, 'plex', 'builtin', 1)" % cols,
                  (now + 7200, now + 13200))
        # a real rewatch on Plex three days later stays a view
        c.execute("INSERT INTO plays %s VALUES (3, 'plex:1', '', 'movie', 'px55', 'Wildwood', '', ?, ?, 6000, 100, 1, 'plex', 'builtin', 1)" % cols,
                  (now + 2 * 86400, now + 2 * 86400 + 6000))
        playlog.mark_dups(c)
        c.commit()
        dups = dict(c.execute("SELECT row_id, dup FROM plays"))
    assert dups == {1: 0, 2: 1, 3: 0}
    s = serverstats.from_history("all", 7)
    assert s["plays"] == 2 and [t["plays"] for t in s["top"]["movies"] if t["title"].startswith("Wildwood")] == [2]


def test_one_view_per_person_and_title_across_servers(client):
    import time
    from reviewarr import playlog, serverstats
    now = int(time.time()) - 2 * 86400
    with closing(playlog.hdb()) as c:
        c.execute("DELETE FROM plays")
        cols = "(row_id, user_id, user, media_type, rating_key, title, show_title, started, stopped, duration, percent, watched, server_type, source, est)"
        c.execute("INSERT INTO plays %s VALUES (1, 'silo:a/p', 'Haki', 'movie', 'k-silo', 'Klara and the Sun', '', ?, ?, 6000, 100, 1, 'silo', 'builtin', 0)" % cols, (now, now + 6000))
        c.execute("INSERT INTO plays %s VALUES (2, 'plex:1', 'Haki', 'movie', 'px9', 'Klara and the Sun', '', ?, ?, 6000, 100, 1, 'plex', 'builtin', 0)" % cols, (now + 3 * 3600, now + 3 * 3600 + 6000))
        c.commit()
    s = serverstats.from_history("all", 7)
    assert [t["plays"] for t in s["top"]["movies"] if t["title"].startswith("Klara")] == [1]
