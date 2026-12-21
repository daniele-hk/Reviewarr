"""0.8.13 Settings › Viewing history: the History list (each user their own, admins anyone or
everybody) and the import of Tracearr's / Tautulli's plays into Reviewarr's own history (admins: who is who, confirm,
idempotent, undo)."""
from contextlib import closing

from conftest import new_client, post
from reviewarr import history, playlog
from test_v0813_history import _clean, _guest, _rows

COLS = "row_id, user_id, user, media_type, rating_key, title, started, watched, source, dup, imported"


def _plays(rows):
    with closing(playlog.hdb()) as c:
        c.executemany("INSERT INTO plays (%s) VALUES (?,?,?,?,?,?,?,?,?,0,'')" % COLS, rows)
        c.commit()


def _tracearr(monkeypatch):
    monkeypatch.setattr(history, "_source", lambda: "tracearr")


P1, P2 = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"


# ------------------------------------------------------------------ who may call
def test_history_routes_refuse_anonymous(anon):
    assert anon.get("/api/history").status_code == 401
    assert anon.get("/api/history/import").status_code == 401
    assert post(anon, "/api/history/import", {"map": {}, "confirm": True}).status_code in (401, 403)
    assert post(anon, "/api/history/import/undo", {"confirm": True}).status_code in (401, 403)


def test_import_needs_an_admin(client):
    g = _guest(client)
    assert g.get("/api/history").status_code == 200
    assert g.get("/api/history/import").status_code == 403
    assert post(g, "/api/history/import", {"map": {P1: "guest"}, "confirm": True}).status_code == 403
    assert post(g, "/api/history/import/undo", {"confirm": True}).status_code == 403


def test_each_user_sees_only_their_own_history(client, monkeypatch):
    _clean()
    g = _guest(client)
    _plays([(1, "rv:guest", "guest", "movie", "mv-tt1", "Heat", 1765000000, 1, "builtin"),
            (2, "rv:owner", "owner", "movie", "mv-tt2", "Alien", 1765000100, 1, "builtin")])
    j = g.get("/api/history?user=all").get_json()   # "all" from a user is ignored: their own only
    assert [r["title"] for r in j["rows"]] == ["Heat"] and j["people"] == []
    j = client.get("/api/history?user=all").get_json()
    assert {r["title"] for r in j["rows"]} == {"Heat", "Alien"} and j["total"] == 2
    j = client.get("/api/history?user=rv:guest").get_json()
    assert [r["user"] for r in j["rows"]] == ["guest"]
    assert client.get("/api/history?user=all&state=abandoned").get_json()["total"] == 0
    j = client.get("/api/history?user=all&sort=date&dir=asc").get_json()
    assert [r["title"] for r in j["rows"]] == ["Heat", "Alien"]


def test_the_history_finds_a_title_and_only_in_what_one_may_see(client):
    _clean()
    g = _guest(client)
    _plays([(1, "rv:guest", "guest", "movie", "mv-tt1", "Heat", 1765000000, 1, "builtin"),
            (2, "rv:owner", "owner", "movie", "mv-tt2", "100% Wolf", 1765000100, 1, "builtin"),
            (3, "rv:owner", "owner", "episode", "ep-1", "Pilot", 1765000200, 1, "builtin")])
    with closing(playlog.hdb()) as c:
        c.execute("UPDATE plays SET show_title = 'Heat Wave', est = 1, duration = 3600, real = 1200 WHERE row_id = 3")
        c.commit()

    def found(who, q):
        j = who.get("/api/history", query_string={"user": "all", "find": q}).get_json()
        assert j["total"] == len(j["rows"])
        return sorted(r["title"] for r in j["rows"])
    assert new_client(client).get("/api/history?find=heat").status_code == 401
    assert found(client, "heat") == ["Heat", "Heat Wave"] and found(client, "pilot") == ["Heat Wave"]
    assert found(g, "heat") == ["Heat"] and found(g, "wolf") == []            # never the plays of another user
    assert found(client, "%") == ["100% Wolf"] and found(client, "_") == []   # a sign of LIKE is only a character
    assert found(client, "' OR 1=1 --") == [] and len(found(client, "  ")) == 3
    row = client.get("/api/history?user=all&find=wave").get_json()["rows"][0]
    assert row["mark"] is True and row["counts"] == 1200 and row["duration"] == 3600


# ------------------------------------------------------------------ import
def test_import_copies_only_the_people_picked_once_and_can_be_undone(client, monkeypatch):
    _clean()
    _tracearr(monkeypatch)
    _guest(client)
    _plays([(10, P1, "Haki", "movie", "mv-tt1", "Heat", 1765000000, 1, "tracearr"),
            (11, P1, "Haki", "movie", "mv-tt2", "Alien", 1765100000, 1, "tracearr"),
            (12, P2, "marco", "movie", "mv-tt3", "Up", 1765200000, 1, "tracearr"),
            (13, "plex:1", "Haki", "movie", "mv-tt2", "Alien", 1765100300, 1, "builtin")])   # Reviewarr has this one
    pv = client.get("/api/history/import").get_json()
    assert pv["source"] == "tracearr" and {p["id"]: p["plays"] for p in pv["people"]} == {P1: 2, P2: 1}
    assert post(client, "/api/history/import", {"map": {P1: "owner"}}).status_code == 400            # no confirm
    assert post(client, "/api/history/import", {"map": {P1: "nobody"}, "confirm": True}).status_code == 400
    r = post(client, "/api/history/import", {"map": {P1: "owner"}, "confirm": True}).get_json()
    assert r["ok"] and (r["imported"], r["skipped"]) == (1, 1)
    mine = [p for p in _rows() if p["user_id"] == "rv:owner"]
    assert [(p["title"], p["source"], p["imported"]) for p in mine] == [("Heat", "builtin", "tracearr")]
    assert not any(p["user_id"] == "rv:guest" or p["title"] == "Up" and p["imported"] for p in _rows())
    assert post(client, "/api/history/import", {"map": {P1: "owner"}, "confirm": True}).get_json()["imported"] == 0
    from reviewarr.auth import get_user
    assert get_user("owner")["tracearr_user"] == P1   # linked for the plays that come later
    assert client.get("/api/history/import").get_json()["imported"] == 1
    assert post(client, "/api/history/import/undo", {}).status_code == 400
    assert post(client, "/api/history/import/undo", {"confirm": True}).get_json()["removed"] == 1
    assert not any(p["imported"] for p in _rows())


def test_imported_plays_count_once_while_tracearr_is_read_and_stay_after(client, monkeypatch):
    _clean()
    _tracearr(monkeypatch)
    _plays([(20, P1, "Haki", "movie", "mv-tt1", "Heat", 1765000000, 1, "tracearr")])
    post(client, "/api/history/import", {"map": {P1: "owner"}, "confirm": True})
    with closing(playlog.hdb()) as c:
        live = c.execute("SELECT COUNT(*) FROM plays WHERE dup = 0 AND watched = 1").fetchone()[0]
        c.execute("DELETE FROM plays WHERE source = 'tracearr'")   # Tracearr switched off (tautulli.clear_plays)
        playlog.mark_dups(c)
        c.commit()
        after = c.execute("SELECT user_id FROM plays WHERE dup = 0").fetchall()
    assert live == 1 and after == [("rv:owner",)]
    assert "rv:owner" in playlog.viewer_ids("owner", True)


def test_the_only_user_gets_every_person(client, monkeypatch):
    _clean()
    _tracearr(monkeypatch)
    _plays([(30, P2, "someone", "movie", "mv-tt1", "Heat", 1765000000, 1, "tracearr")])
    (p,) = client.get("/api/history/import").get_json()["people"]
    assert p["user"] == "owner"


# ------------------------------------------------------------------ quality, players, noise, Plex history copies
def test_a_tracearr_play_keeps_its_player_and_quality():
    from reviewarr import tracearr
    r = tracearr.play_row({"id": "33333333-3333-3333-3333-333333333333", "media_type": "movie", "started_at": "2026-12-06T13:19:00Z",
                           "device": "Windows", "product": "Plex for Windows", "platform": "Windows", "video_decision": "transcode",
                           "source_video_height": 2160, "source_video_codec": "hevc", "stream_video_codec": "h264",
                           "stream_video_details": {"height": 1080}, "resolution": "4K"})
    assert (r["player"], r["decision"], r["src_res"], r["resolution"], r["vcodec"], r["scodec"]) == (
        "Plex for Windows", "transcode", "2160p", "1080p", "hevc", "h264")
    assert tracearr.play_row({"id": "44444444-4444-4444-4444-444444444444", "media_type": "movie", "video_decision": "directplay"})["decision"] == "direct play"


def test_a_start_stopped_at_once_is_not_in_the_history(client):
    _clean()
    _plays([(40, "rv:owner", "owner", "movie", "mv-tt1", "Heat", 1765000000, 0, "builtin"),
            (41, "rv:owner", "owner", "movie", "mv-tt2", "Alien", 1765000500, 1, "builtin")])
    with closing(playlog.hdb()) as c:
        c.execute("UPDATE plays SET duration = 3 WHERE row_id = 40")
        c.execute("UPDATE plays SET duration = 6000 WHERE row_id = 41")
        c.commit()
    assert [r["title"] for r in client.get("/api/history?user=all").get_json()["rows"]] == ["Alien"]


def test_a_play_from_plex_history_never_doubles_another_copy_but_a_rewatch_counts():
    _clean()
    with closing(playlog.hdb()) as c:
        cols = "row_id, user_id, media_type, rating_key, started, duration, stopped, watched, source, est, dup, player, device, decision, server_type"
        c.execute("INSERT INTO plays (%s) VALUES (50, 'u', 'episode', 'tv-1~s2e7', 1764935940, 1320, 0, 1, 'tracearr', 0, 0, '', '', '', 'plex')" % cols)
        # Plex's history: finished 13:22, "started" guessed 46 min earlier (more than 15 minutes from the real start)
        c.execute("INSERT INTO plays (%s) VALUES (51, 'plex:9', 'episode', 'tv-1~s2e7', 1764934800, 2760, 1764937560, 1, 'builtin', 0, 0, '', '', '', 'plex')" % cols)
        # the same episode again two days later, from Plex's history only: a rewatch
        c.execute("INSERT INTO plays (%s) VALUES (52, 'plex:9', 'episode', 'tv-1~s2e7', 1765107600, 2760, 1765110360, 1, 'builtin', 0, 0, '', '', '', 'plex')" % cols)
        playlog.mark_dups(c)
        dup = dict(c.execute("SELECT row_id, dup FROM plays"))
    assert dup == {50: 0, 51: 1, 52: 0}


def test_plex_accounts_get_their_names_from_tautulli_or_tracearr(client):
    from reviewarr import settings
    settings.update_section("tautulli", users=[{"id": "11014370", "name": "Hakihiko"}])
    settings.update_section("tracearr", users=[{"id": P1, "name": "Haki", "plex": "555", "accounts": []}])
    assert playlog.account_names() == {"plex:11014370": "Hakihiko", "plex:555": "Haki"}
    settings.update_section("tautulli", users=[])
    settings.update_section("tracearr", users=[])


# ------------------------------------------------------------------ one person, all their accounts
def test_history_accounts_routes_refuse_anonymous(anon):
    assert anon.get("/api/users/history-accounts").status_code == 401
    assert post(anon, "/api/users/history-accounts", {"username": "owner", "add": "plex:9"}).status_code in (401, 403)


def test_history_accounts_are_for_admins_and_one_user_each(client):
    from reviewarr import tautulli
    _clean()
    g = _guest(client)
    _plays([(60, "plex:9", "", "movie", "mv-tt1", "Heat", 1765000000, 1, "builtin"),
            (61, "jellyfin:" + "cd" * 16, "", "movie", "mv-tt2", "Alien", 1765000100, 1, "builtin")])
    tautulli.reset_counts()
    assert g.get("/api/users/history-accounts").status_code == 403
    assert post(g, "/api/users/history-accounts", {"username": "guest", "add": "plex:9"}).status_code == 403
    j = client.get("/api/users/history-accounts").get_json()
    assert {f["id"] for f in j["free"]} >= {"plex:9", "jellyfin:" + "cd" * 16}
    assert post(client, "/api/users/history-accounts", {"username": "guest", "add": "plex:404"}).status_code == 400   # no plays
    assert post(client, "/api/users/history-accounts", {"username": "nobody", "add": "plex:9"}).status_code == 400
    r = post(client, "/api/users/history-accounts", {"username": "guest", "add": "plex:9"}).get_json()
    assert r["ok"] and any(a["id"] == "plex:9" and a["how"] == "added" for a in r["users"]["guest"])
    assert "plex:9" not in {f["id"] for f in r["free"]}
    assert post(client, "/api/users/history-accounts", {"username": "owner", "add": "plex:9"}).status_code == 400   # guest's already
    # guest now sees the plays of that account, and the admin's picker shows guest once
    assert [x["title"] for x in g.get("/api/history").get_json()["rows"]] == ["Heat"]
    assert [x["title"] for x in client.get("/api/history?user=u:guest").get_json()["rows"]] == ["Heat"]
    picked = {p["id"]: p for p in client.get("/api/history?user=all").get_json()["people"]}
    assert picked["u:guest"]["group"] == "users" and "plex:9" not in picked and picked["jellyfin:" + "cd" * 16]["group"] == "others"
    assert post(client, "/api/users/history-accounts", {"username": "guest", "remove": "plex:9"}).get_json()["ok"]
    assert g.get("/api/history").get_json()["rows"] == []
    assert post(client, "/api/users/history-accounts", {"username": "guest", "remove": "plex:9"}).status_code == 400


def test_a_tautulli_user_brings_their_plex_account(client):
    from reviewarr.db import db
    _clean()
    g = _guest(client)
    with db() as c:
        c.execute("UPDATE users SET tautulli_user = '11014370' WHERE username = 'guest'")
        c.commit()
    _plays([(70, "plex:11014370", "", "movie", "mv-tt1", "Heat", 1765000000, 1, "builtin")])
    assert [x["title"] for x in g.get("/api/history").get_json()["rows"]] == ["Heat"]
