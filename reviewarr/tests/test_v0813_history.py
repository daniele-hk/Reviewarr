"""0.8.13 phase 2: the viewing history Reviewarr records itself, from every media
server, with every detail; Stats and the rest work with no other app; Tracearr / Tautulli add their plays once."""
import sqlite3
from contextlib import closing

from conftest import lkey, login, new_client, post
from reviewarr import jellyfin, library, playlog, plex, settings, silo, tautulli
from reviewarr.db import db
from reviewarr.util import HISTORY_DB
from test_scan import fake_plex
from test_v071_jellyfin import J_ONLY, fake_jellyfin
from test_v0813_silo import HEAT, fake_silo

T0 = 1765000000


def _guest(client, name="guest", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


def _clean():
    with closing(playlog.hdb()) as c:
        c.execute("DELETE FROM plays")
        c.execute("DELETE FROM live_plays")
        c.commit()
    tautulli.reset_counts()
    settings.update_section("history", record=True, plex_after=0, silo_after="")
    playlog.state["servers"].clear()


def _rows():
    with closing(sqlite3.connect(HISTORY_DB)) as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute("SELECT * FROM plays ORDER BY started")]


def _plex_session(pos_ms, state="playing", key="1", user="4242", tc=None):
    m = {"type": "movie", "ratingKey": key, "title": "Arrival", "year": 2016, "duration": 6960000, "viewOffset": pos_ms,
         "Session": {"id": "sess1"}, "User": {"id": user, "title": "marco"},
         "Player": {"title": "Living room TV", "platform": "Android", "product": "Plex for Android (TV)", "state": state},
         "Media": [{"videoResolution": "1080"}]}
    if tc:
        m["TranscodeSession"] = {"videoDecision": tc}
    return m


def _fake_plex_live(monkeypatch, now_playing, history=None):
    real = plex._request

    def req(path, params=None, method="GET", timeout=30, token=None):
        if path == "/status/sessions":
            return {"Metadata": list(now_playing)}
        if path == "/status/sessions/history/all":
            start = int((params or {}).get("X-Plex-Container-Start") or 0)
            return {"Metadata": (history or [])[start:start + 500]}
        return real(path, params, method, timeout, token)
    monkeypatch.setattr(plex, "_request", req)


def _scan_plex(monkeypatch):
    fake_plex(monkeypatch)
    library.lib["items"] = {}
    library.scan(include_episodes=True)
    assert library.scan_state["status"] == "done"


# ------------------------------------------------------------------ what is playing now
def test_a_plex_play_is_kept_when_it_ends_with_every_detail(client, monkeypatch):
    _scan_plex(monkeypatch)
    _clean()
    playing = [_plex_session(0)]
    _fake_plex_live(monkeypatch, playing)
    playlog.poll_live(T0)
    playing[:] = [_plex_session(30 * 60 * 1000, tc="transcode")]
    playlog.poll_live(T0 + 1800)
    playing[:] = [_plex_session(6200 * 1000, tc="transcode")]
    playlog.poll_live(T0 + 6200)
    assert not _rows()                              # still playing: nothing kept yet
    playing[:] = []
    assert playlog.poll_live(T0 + 6245) == 1
    (p,) = _rows()
    assert p["source"] == "builtin" and p["user_id"] == "plex:4242" and p["rating_key"] == lkey("px", "1") == "mv-tt2543164"
    assert p["watched"] == 1 and p["percent"] == 89 and p["duration"] == 6200 and p["started"] == T0 and p["stopped"] == T0 + 6200
    assert (p["device"], p["platform"], p["player"], p["resolution"], p["decision"]) == (
        "Living room TV", "Android", "Plex for Android (TV)", "1080p", "transcode")   # 0.8.13: one label for every server
    assert p["raw_key"] == "1" and p["server_type"] == "plex" and p["server"] == "Plex"


def test_zapping_is_not_a_play_and_a_pause_does_not_count(client, monkeypatch):
    _scan_plex(monkeypatch)
    _clean()
    playing = [_plex_session(0)]
    _fake_plex_live(monkeypatch, playing)
    playlog.poll_live(T0)
    playing[:] = []
    playlog.poll_live(T0 + 40)
    assert not _rows()                              # 40 seconds, not finished: zapping
    playing[:] = [_plex_session(0)]
    playlog.poll_live(T0 + 100)
    playing[:] = [_plex_session(600 * 1000, state="paused")]
    playlog.poll_live(T0 + 700)
    playing[:] = [_plex_session(600 * 1000, state="paused")]
    playlog.poll_live(T0 + 1700)                    # 1000 s paused
    playing[:] = []
    playlog.poll_live(T0 + 1745)
    (p,) = _rows()
    assert p["watched"] == 0 and p["duration"] == 600 and p["percent"] == 9


def test_a_server_that_stops_answering_keeps_the_play_under_way(client, monkeypatch):
    _scan_plex(monkeypatch)
    _clean()
    _fake_plex_live(monkeypatch, [_plex_session(0)])
    playlog.poll_live(T0)
    _fake_plex_live(monkeypatch, [_plex_session(3000 * 1000)])
    playlog.poll_live(T0 + 3000)

    def down(*a, **k):
        raise OSError("connection refused http://192.168.1.5:32400/?X-Plex-Token=SECRETTOKEN123")
    monkeypatch.setattr(plex, "_request", down)
    playlog.poll_live(T0 + 3045)
    assert not _rows()                              # maybe a restart: the play waits
    assert "SECRETTOKEN123" not in playlog.status()["servers"]["plex"]["error"]
    playlog.poll_live(T0 + 3000 + playlog.GONE_AFTER + 60)
    (p,) = _rows()
    assert p["duration"] == 3000 and p["percent"] == 43


def test_jellyfin_sessions_are_recorded_per_account(client, monkeypatch):
    fake_jellyfin(monkeypatch)
    library.lib["items"] = {}
    library.scan(include_episodes=True)
    _clean()
    uid = "ab" * 16
    sess = [{"Id": "s-1", "UserId": "abababab-abab-abab-abab-abababababab", "UserName": "anna", "Client": "Jellyfin Web",
             "DeviceName": "Firefox", "NowPlayingItem": {"Id": J_ONLY, "Type": "Movie", "Name": "Dune", "RunTimeTicks": 93600000000, "Height": 2160},
             "PlayState": {"PositionTicks": 0, "IsPaused": False, "PlayMethod": "DirectPlay"}}]
    real = jellyfin.SERVER.request
    monkeypatch.setattr(jellyfin.SERVER, "request", lambda path, params=None, **k: sess if path == "/Sessions" else real(path, params, **k))
    playlog.poll_live(T0)
    sess[0]["PlayState"]["PositionTicks"] = 9000 * 10 ** 7
    playlog.poll_live(T0 + 9000)
    sess.clear()
    playlog.poll_live(T0 + 9045)
    (p,) = _rows()
    assert p["user_id"] == "jellyfin:" + uid and p["rating_key"] == lkey("jf", J_ONLY) and p["watched"] == 1
    assert (p["resolution"], p["decision"], p["player"]) == ("2160p", "direct play", "Jellyfin Web")


# ------------------------------------------------------------------ the servers' own history
def test_silo_history_is_read_once_with_its_details(client, monkeypatch):
    fake_silo(monkeypatch)
    library.lib["items"] = {}
    library.scan(include_episodes=True)
    _clean()
    entries = [{"session_id": "ps_1", "user_id": "11", "profile_id": "21", "profile_name": "Anna", "media_item_id": HEAT,
                "media_type": "movie", "media_title": "Heat", "started_at": "2026-12-01T20:00:00Z", "ended_at": "2026-12-01T22:50:00Z",
                "end_position_seconds": 10200, "duration_seconds": 10200, "played_seconds": 10000, "completed": True,
                "client_name": "Silo for Apple TV", "device_platform": "tvOS", "video_decision": "direct", "target_resolution": "2160p"},
               {"session_id": "ps_2", "user_id": "../x", "profile_id": "21", "media_item_id": HEAT, "media_type": "movie",
                "started_at": "2026-12-02T20:00:00Z", "ended_at": "2026-12-02T20:01:00Z"}]
    asked = []
    monkeypatch.setattr(silo.SERVER, "_pages", lambda path, q, **k: asked.append((path, q)) or iter([entries]))
    assert playlog.read_history() == 1
    (p,) = _rows()
    assert p["user_id"] == "silo:11/21" and p["rating_key"] == lkey("si", HEAT) and p["watched"] == 1 and p["percent"] == 100
    assert (p["device"], p["platform"], p["decision"], p["resolution"]) == ("Silo for Apple TV", "tvOS", "direct play", "2160p")
    assert settings.load_settings()["history"]["silo_after"] == "2026-12-01T22:50:00Z"
    assert playlog.read_history() == 0 and ("ended_after", "2026-12-01T22:50:00Z") in asked[-1][1]


def test_plex_history_adds_only_what_was_not_seen_playing(client, monkeypatch):
    _scan_plex(monkeypatch)
    _clean()
    playing = [_plex_session(0, user="1")]
    _fake_plex_live(monkeypatch, playing)
    playlog.poll_live(T0)
    playing[:] = [_plex_session(6900 * 1000, user="1")]
    playlog.poll_live(T0 + 6900)
    playing[:] = []
    playlog.poll_live(T0 + 6945)
    hist = [{"historyKey": "/status/sessions/history/7", "ratingKey": "1", "type": "movie", "title": "Arrival", "viewedAt": T0 + 6900, "accountID": 1},
            {"historyKey": "/status/sessions/history/3", "ratingKey": "1", "type": "movie", "title": "Arrival", "viewedAt": T0 - 86400 * 30, "accountID": 1},
            {"historyKey": "/status/sessions/history/2", "ratingKey": "../x", "type": "movie", "viewedAt": T0, "accountID": 1}]
    _fake_plex_live(monkeypatch, [], hist)
    assert playlog.read_history() == 1               # the play seen live is not counted twice
    rows = _rows()
    assert len(rows) == 2 and {r["user_id"] for r in rows} == {"plex:1"} and rows[0]["percent"] == 100
    assert settings.load_settings()["history"]["plex_after"] == T0 + 6900


# ------------------------------------------------------------------ one play, counted once; each person their own
def _tracearr_row(rid, key, started, uid="0f0f0f0f-0f0f-0f0f-0f0f-0f0f0f0f0f0f"):
    with closing(tautulli.hdb()) as c:
        c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, started, duration, watched, source) "
                  "VALUES (?, ?, 'movie', ?, ?, 7000, 1, 'tracearr')", (rid, uid, key, started))
        playlog.mark_dups(c)
        c.commit()
    tautulli.reset_counts()


def test_a_play_tracearr_also_has_counts_once(client, monkeypatch):
    _scan_plex(monkeypatch)
    _clean()
    playing = [_plex_session(0)]
    _fake_plex_live(monkeypatch, playing)
    playlog.poll_live(T0)
    playing[:] = [_plex_session(6900 * 1000)]
    playlog.poll_live(T0 + 6900)
    playing[:] = []
    playlog.poll_live(T0 + 6945)
    _tracearr_row(5, "mv-tt2543164", T0 + 120)             # the same play, seen by Tracearr
    _tracearr_row(6, "mv-tt2543164", T0 - 86400 * 400)     # an older one Reviewarr never saw
    assert len(tautulli.plays_rows("")) == 2 and tautulli.plays_count() == 2
    assert tracearr_switch_none_keeps_own(client) == 1


def tracearr_switch_none_keeps_own(client):
    from reviewarr import tracearr
    ok, _ = tracearr.switch("none", "owner")
    assert ok and tracearr.source() == ""
    return len(_rows())


def test_each_person_sees_only_the_plays_of_their_own_accounts(client, monkeypatch):
    _scan_plex(monkeypatch)
    _clean()
    with closing(tautulli.hdb()) as c:
        for rid, uid in ((1, "jellyfin:" + "ab" * 16), (2, "plex:777")):
            c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, started, duration, watched, source) "
                      "VALUES (?, ?, 'movie', 'mv-tt2543164', ?, 7000, 1, 'builtin')", (playlog.BIT | rid, uid, T0 + rid))
        c.commit()
    tautulli.reset_counts()
    g, h = _guest(client), _guest(client, "other")
    with db() as c:
        c.execute("INSERT INTO media_links (owner, server, account, account_id) VALUES ('guest', 'jellyfin', 'anna', ?)", ("AB" * 16,))
        c.commit()
    assert g.get("/api/stats").status_code == 200 and h.get("/api/stats?user=plex:777").status_code == 200
    with client.application.test_request_context("/api/stats?user=plex:777"):
        from flask import g as fg
        from reviewarr import auth
        fg.rv_user = auth.get_user("guest")
        assert tautulli.tautulli_user() == "jellyfin:" + "ab" * 16          # ?user= is ignored for users
        assert [r["row_id"] for r in tautulli.plays_rows(tautulli.tautulli_user())] == [playlog.BIT | 1]
        fg.rv_user = auth.get_user("other")
        assert tautulli.tautulli_user() == tautulli.NOBODY                   # no link, no plays
        assert tautulli.tautulli_users() == []                               # the people picker is for admins
        fg.rv_user = auth.get_user("owner")
        assert tautulli.tautulli_user() == "plex:777"                        # an admin may look at anyone
        picked = {u["id"]: u for u in tautulli.tautulli_users()}
        assert picked["plex:777"]["group"] == "others"                      # nobody's account: on its own
        assert "jellyfin:" + "ab" * 16 not in picked and picked["u:guest"]["group"] == "users"   # 0.8.13: guest's, under guest
        assert tautulli.tautulli_user("u:guest") == "jellyfin:" + "ab" * 16 and tautulli.tautulli_user("u:other") == tautulli.NOBODY


def test_stats_work_with_no_other_app(client, monkeypatch):
    _scan_plex(monkeypatch)
    _clean()
    with db() as c:
        c.execute("INSERT INTO media_links (owner, server, account, account_id, owned) VALUES ('owner', 'plex', 'me', '4242', 1)")
        c.commit()
    playing = [_plex_session(0)]
    _fake_plex_live(monkeypatch, playing)
    playlog.poll_live(T0)
    playing[:] = [_plex_session(6900 * 1000)]
    playlog.poll_live(T0 + 6900)
    playing[:] = []
    playlog.poll_live(T0 + 6945)
    from reviewarr import stats, tracearr
    assert tracearr.source() == ""
    with client.application.test_request_context("/api/stats"):
        from flask import g as fg
        from reviewarr import auth
        fg.rv_user = auth.get_user("owner")
        uid = tautulli.tautulli_user()
        assert uid == ""                       # "All people" by default: an admin sees every play, as before
        plays, src = stats.collect_plays(uid)
    assert src == "tautulli" and len(plays) == 1 and plays[0]["top"] == "mv-tt2543164" and plays[0]["secs"] == 6900
    with client.application.test_request_context("/"):
        from flask import g as fg
        from reviewarr import auth
        fg.rv_user = auth.get_user("owner")
        assert tautulli.item_plays(library.lib["items"]["mv-tt2543164"])["count"] == 1


# ------------------------------------------------------------------ the switch, and who may use it
def test_record_plays_is_for_admins_and_off_stops_recording(client, monkeypatch):
    _scan_plex(monkeypatch)
    _clean()
    g = _guest(client)
    anon = new_client(client)
    assert post(anon, "/api/settings/history", {"record": False}).status_code == 401
    assert post(g, "/api/settings/history", {"record": False}).status_code == 403
    assert post(client, "/api/settings/history", {"record": "no"}).status_code == 400
    assert client.get("/api/settings").json["history"]["record"] is True
    r = post(client, "/api/settings/history", {"record": False})
    assert r.json["ok"] and r.json["history"]["record"] is False
    _fake_plex_live(monkeypatch, [_plex_session(0)])
    assert playlog.tick() == 0
    with closing(tautulli.hdb()) as c:
        assert not c.execute("SELECT COUNT(*) FROM live_plays").fetchone()[0]
    assert post(g, "/api/watch/source", {"source": "none"}).status_code == 403
