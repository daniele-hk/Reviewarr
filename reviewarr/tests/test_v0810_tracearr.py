"""0.8.10 Tracearr: a second source of the viewing history, never together with Tautulli; read only,
through util.urlopen with the key from secretbox; plays in the same table; identities without emails; account alerts
without the IP address; admins only for every route."""
import io
import time
import json
import urllib.error
from contextlib import closing

import pytest

from conftest import post  # noqa: I001
from reviewarr import care, library, secretbox, tautulli, tracearr
from reviewarr.db import db
from reviewarr.settings import load_settings, update_section
from test_v086_external import _guest
from test_v089_care import _request, world  # noqa: F401 (fixture)

ID1 = "9b2d4f6e-8a0c-4e1f-b3d5-7a9c1e3f5b70"
ID2 = "7d3b9f1e-4a6c-4d2e-8b5f-1c9a7e3d5b60"
ADMIN_ROUTES = [("post", "/api/watch/source"), ("post", "/api/tracearr/config"), ("post", "/api/tracearr/test"),
                ("post", "/api/tracearr/sync"), ("get", "/api/tracearr/media?key=101"), ("get", "/api/tracearr/alerts"),
                ("post", "/api/users/tracearr")]


def _play(cid, kind="movie", rk="101", user=ID1, watched=True, server="plex", started="2026-11-30T20:00:00.000Z", **kw):
    d = {"id": cid, "server_id": "s1", "server_name": "Casa", "server_type": server, "state": "stopped", "media_type": kind,
         "media_title": "Dune: Part Two", "show_title": None, "year": 2024, "duration_ms": 5400000, "percent_complete": 97.5,
         "started_at": started, "watched": watched, "device": "Apple TV", "platform": "tvOS", "product": "Plex for Apple TV",
         "rating_key": rk, "parent_rating_key": None, "grandparent_rating_key": None,
         "user": {"id": user, "server_user_id": ID2, "username": "alice"}}
    d.update(kw)
    return d


VIOLATION = {"id": "c7e1f9a3-5d2b-4c8e-a1f6-3b9d7e2c5a84", "severity": "high", "created_at": "2026-12-01T10:00:05.000Z",
             "acknowledged_at": None, "session_id": None, "rule": {"id": "x", "name": "Too many streams"},
             "server": {"id": "s1", "name": "Casa", "type": "plex"},
             "user": {"id": ID1, "server_user_id": ID2, "username": "alice", "thumb_url": None, "avatar_url": None},
             "data": {"evidence": [{"conditions": [{"field": "concurrent_streams", "operator": "gt", "threshold": 2, "actual": 3, "matched": True},
                                                   {"field": "ip_addresses", "operator": "gt", "threshold": 1, "actual": ["203.0.113.9", "198.51.100.1"], "matched": True}]}],
                      "ipAddress": "203.0.113.9", "mediaTitle": "Inception"}}


@pytest.fixture
def tr(monkeypatch):
    """Tracearr set up and chosen; its answers come from st["api"] (path -> JSON), every request recorded."""
    st = {"calls": [], "api": {}}
    update_section("integrations", tracearr_url="http://192.168.1.11:3003")
    secretbox.set_secret("tracearr_key", "trr_pub_test")
    update_section("watch", source="tracearr")
    monkeypatch.setattr(tracearr, "GAP", 0)

    def fake_urlopen(req, timeout, **kw):
        st["calls"].append((req.full_url, req.get_header("Authorization")))
        path = req.full_url.split("/api/v2/public", 1)[1].split("?", 1)[0]
        ans = st["api"].get(path)
        if isinstance(ans, Exception):
            raise ans
        if ans is None:
            raise urllib.error.HTTPError(req.full_url, 404, "nope", {}, None)
        return io.BytesIO(json.dumps(ans(req.full_url) if callable(ans) else ans).encode())
    monkeypatch.setattr(tracearr, "_urlopen", fake_urlopen)
    tautulli.clear_plays()
    yield st
    tautulli.clear_plays()
    secretbox.set_secret("tracearr_key", "")
    update_section("watch", source="")
    update_section("integrations", tracearr_url="")


# ---------------------------------------------------------------- who may call what
def test_every_tracearr_route_refuses_strangers_and_users(client):
    stranger = client.application.test_client()
    stranger.csrf = stranger.get("/api/auth/status").json["csrf"]
    for m, path in ADMIN_ROUTES:
        r = stranger.get(path) if m == "get" else post(stranger, path, {})
        assert r.status_code == 401, path
    g = _guest(client)
    for m, path in ADMIN_ROUTES:
        r = g.get(path) if m == "get" else post(g, path, {"source": "tracearr", "username": "guest", "tracearr_user": ID1, "full": True})
        assert r.status_code == 403, path


def test_a_user_cannot_link_themselves_nor_another_user(client):
    g = _guest(client)
    assert post(g, "/api/users/tracearr", {"username": "owner", "tracearr_user": ID1}).status_code == 403
    assert post(g, "/api/users/tracearr", {"username": "guest", "tracearr_user": ID1}).status_code == 403
    with db() as c:
        assert {r[0] for r in c.execute("SELECT COALESCE(tracearr_user, '') FROM users")} == {""}


def test_admin_links_an_identity_and_bad_ids_are_refused(client):
    _guest(client)
    assert post(client, "/api/users/tracearr", {"username": "guest", "tracearr_user": "1; DROP"}).status_code == 400
    assert post(client, "/api/users/tracearr", {"username": "nobody", "tracearr_user": ID1}).status_code == 400
    assert post(client, "/api/users/tracearr", {"username": "guest", "tracearr_user": ID1.upper()}).json["ok"]
    with db() as c:
        assert c.execute("SELECT tracearr_user FROM users WHERE username = 'guest'").fetchone()[0] == ID1


# ---------------------------------------------------------------- one source at a time
def test_only_one_source_at_a_time(client, tr, monkeypatch):
    assert tracearr.source() == "tracearr"
    monkeypatch.setattr(tautulli, "tautulli_on", lambda: True)
    assert tracearr.source() == "tracearr"          # chosen: Tautulli set up too changes nothing
    update_section("watch", source="")
    assert tracearr.source() == "tautulli"          # no choice: Tautulli as before 0.8.10
    update_section("watch", source="tautulli")
    assert tautulli.history_source() == "tautulli"
    assert tracearr.sync() is None and tracearr.tick() is None   # Tracearr reads nothing while Tautulli is used
    assert not tr["calls"]


def test_switching_clears_the_plays_and_reads_again(client, tr, monkeypatch):
    monkeypatch.setattr(tautulli, "tautulli_on", lambda: True)
    update_section("watch", source="tautulli")
    with closing(tautulli.hdb()) as c:
        c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, started, watched) VALUES (1, '5', 'movie', '101', 1, 1)")
        c.commit()
    started = []
    monkeypatch.setattr(tracearr.threading, "Thread", lambda target, daemon: type("T", (), {"start": lambda self: started.append(target)})())
    r = post(client, "/api/watch/source", {"source": "tracearr"})
    assert r.json["ok"] and r.json["source"] == "tracearr" and started
    with closing(tautulli.hdb()) as c:
        assert c.execute("SELECT COUNT(*) FROM plays").fetchone()[0] == 0
    assert post(client, "/api/watch/source", {"source": "plex"}).status_code == 400
    secretbox.set_secret("tracearr_key", "")
    update_section("watch", source="tautulli")
    assert post(client, "/api/watch/source", {"source": "tracearr"}).json["msg"] == "Set up Tracearr first"


# ---------------------------------------------------------------- the history
def test_sync_reads_plays_users_and_servers_with_the_key(client, tr):
    jid = "a" * 32
    library.lib["items"]["101"]["jf"] = jid
    plays = {"movie": [_play("0f4d2a6e-8b1c-4e3f-9a7d-6c5b4a3f2e1d"),
                       _play("1f4d2a6e-8b1c-4e3f-9a7d-6c5b4a3f2e1d", server="jellyfin", rk="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", user=ID2, watched=False),
                       _play("2f4d2a6e-8b1c-4e3f-9a7d-6c5b4a3f2e1d", kind="track")],
             "episode": [_play("3f4d2a6e-8b1c-4e3f-9a7d-6c5b4a3f2e1d", kind="episode", rk="211", parent_rating_key="201",
                               grandparent_rating_key="200", show_title="The Bear", media_title="Episode 1")]}
    tr["api"]["/history"] = lambda url: {"data": plays["movie" if "media_type=movie" in url else "episode"], "meta": {"nextCursor": None, "pageSize": 100}}
    tr["api"]["/users"] = {"data": [{"id": ID1, "username": "alice", "identity_name": "Alice", "email": "alice@example.com", "plex_account_id": "123",
                                     "accounts": [{"server_type": "plex", "username": "alice_p", "removed_at": None}]}], "meta": {"nextCursor": None}}
    tr["api"]["/servers"] = {"data": [{"server_id": "s1", "server_name": "Casa", "status": "up", "reason": None, "server_type": "plex",
                                       "historical": False, "active_streams": 1, "version": "1.41"}], "tracearr_version": "3.3.0"}
    try:
        res = tracearr.sync()
    finally:
        library.lib["items"]["101"].pop("jf", None)
    assert res["new"] == 3 and res["new_watched"] == 2
    assert all(h == "Bearer trr_pub_test" and u.startswith("http://192.168.1.11:3003/api/v2/public/") for u, h in tr["calls"])
    with closing(tautulli.hdb()) as c:
        rows = c.execute("SELECT user_id, rating_key, parent_key, grand_key, watched, device, server, server_type FROM plays ORDER BY row_id").fetchall()
    assert (ID1, "101", "", "", 1, "Apple TV", "Casa", "plex") in rows
    assert (ID2, "101", "", "", 0, "Apple TV", "Casa", "jellyfin") in rows    # a Jellyfin id = the library's title on both servers
    assert (ID1, "211", "201", "200", 1, "Apple TV", "Casa", "plex") in rows
    t = load_settings()["tracearr"]
    assert t["version"] == "3.3.0" and t["servers"][0]["status"] == "up" and not t["error"]
    assert t["users"] == [{"id": ID1, "name": "Alice", "plex": "123", "accounts": [{"type": "plex", "name": "alice_p", "removed": False}]}]
    assert "example.com" not in json.dumps(load_settings())         # the emails are never kept
    assert tautulli.last_plays("")["101"] and tautulli.plays_count() == 2


def test_a_plex_link_brings_the_identity_of_the_same_plex_account(client, tr):
    g = _guest(client)  # noqa: F841
    with db() as c:
        c.execute("UPDATE users SET tautulli_user = '123' WHERE username = 'guest'")
        c.commit()
    tracearr._autolink([{"id": ID1, "plex": "123"}, {"id": ID2, "plex": "999"}])
    with db() as c:
        assert c.execute("SELECT tracearr_user FROM users WHERE username = 'guest'").fetchone()[0] == ID1
        assert c.execute("SELECT tracearr_user FROM users WHERE username = 'owner'").fetchone()[0] in ("", None)


def test_errors_never_carry_the_key(client, tr):
    tr["api"]["/servers"] = urllib.error.HTTPError("http://x", 401, "no", {}, None)
    r = post(client, "/api/tracearr/test")
    assert r.json == {"ok": False, "msg": "Tracearr refused the API key"}
    tr["api"]["/servers"] = OSError("connection refused trr_pub_test")
    with pytest.raises(tracearr.TracearrError) as e:
        tracearr.tr_get("/servers")
    assert "trr_pub_test" not in str(e.value)


def test_each_user_sees_only_their_own_history(client, tr):
    g = _guest(client)
    with closing(tautulli.hdb()) as c:
        for n, uid in ((1, ID1), (2, ID2)):
            c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, started, watched, duration) VALUES (?, ?, 'movie', '10%d', 1764000000, 1, 60)" % n, (n, uid))
        c.commit()
    tautulli.reset_counts()
    post(client, "/api/users/tracearr", {"username": "guest", "tracearr_user": ID2})
    s = g.get("/api/stats?user=all").json
    assert s["user"] == ID2
    s = g.get("/api/stats?user=" + ID1).json
    assert s["user"] == ID2


# ---------------------------------------------------------------- title page, alerts, Library care
def test_on_the_server_for_admins(client, tr):
    library.lib["items"]["101"]["tmdb"] = "693134"
    tr["api"]["/media/movie:tmdb:693134"] = {"id": "m1", "availability": [
        {"server_id": "s1", "server_type": "plex", "video_resolution": "4k", "file_size": 58000000000, "added_at": "2026-03-12T10:00:00Z", "removed_at": None},
        {"server_id": "s2", "server_type": "jellyfin", "video_resolution": "1080p", "file_size": 9, "added_at": None, "removed_at": "2026-04-01"}]}
    tr["api"]["/media/movie:tmdb:693134/watchers"] = {"watchers": [{"user": {"user_id": ID1, "username": "alice_p", "identity_name": "Alice"},
                                                                    "plays": 2, "watch_time_ms": 1, "completion_pct": 99.6, "last_watched_day": "2026-11-02"}]}
    update_section("tracearr", servers=[{"id": "s1", "name": "Casa", "type": "plex", "status": "up"}])
    try:
        r = client.get("/api/tracearr/media?key=101&window=last_30").json
    finally:
        library.lib["items"]["101"]["tmdb"] = ""
    assert r["ok"] and r["window"] == "last_30"
    assert r["copies"] == [{"server": "Casa", "type": "plex", "resolution": "4k", "size": 58000000000, "added": "2026-03-12"}]
    assert r["watchers"][0]["name"] == "Alice" and r["watchers"][0]["pct"] == 100
    assert any("window=last_30" in u for u, _ in tr["calls"])
    assert client.get("/api/tracearr/media?key=nope").status_code == 404


def test_alerts_never_show_the_address(client, tr):
    tr["api"]["/violations"] = {"data": [VIOLATION], "meta": {"nextCursor": None}}
    _guest(client)
    post(client, "/api/users/tracearr", {"username": "guest", "tracearr_user": ID1})
    r = client.get("/api/tracearr/alerts?state=open").json
    assert r["ok"] and len(r["items"]) == 1
    a = r["items"][0]
    assert a["rule"] == "Too many streams" and a["severity"] == "high" and a["user"] == "guest" and a["open"]
    assert "concurrent streams 3 (limit > 2)" in a["detail"]
    dump = json.dumps(r)
    assert "203.0.113" not in dump and "198.51.100" not in dump and "Inception" not in dump
    assert any("acknowledged=false" in u for u, _ in tr["calls"])


def test_new_high_alerts_reach_the_admins_once(client, tr):
    from reviewarr.notify import notices
    tr["api"]["/violations"] = {"data": [], "meta": {"nextCursor": None}}
    tracearr.check_alerts()                     # the first look only remembers where it is
    tr["api"]["/violations"] = {"data": [VIOLATION], "meta": {"nextCursor": None}}
    update_section("tracearr", alerts_seen="2026-11-01T00:00:00")
    tracearr.check_alerts()
    tracearr.check_alerts()
    got = [n for n in notices("owner")[0] if "Account alert" in (n.get("title") or "")]
    assert len(got) == 1 and "203.0.113" not in json.dumps(got)
    assert load_settings()["tracearr"]["alerted"] == {ID1: "high"}


def test_library_care_reads_the_history_and_the_alert_piece(client, tr, world):
    _guest(client)
    post(client, "/api/users/tracearr", {"username": "guest", "tracearr_user": ID1})
    with closing(tautulli.hdb()) as c:
        c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, started, watched) VALUES (7, ?, 'movie', '101', 1764000000, 1)", (ID1,))
        c.commit()
    update_section("tracearr", alerted={ID1: "warning"})
    ref = _request("guest", 11, "101")
    f = care.Facts()
    e = next(x for x in care.entities() if x["ref"] == ref)
    assert f.person("guest", e)[0] == "watched"
    assert care._piece({"p": "alerted"}, e, f) is True
    assert care.clean_spec({"items": [{"p": "alerted"}]}) == {"items": [{"p": "alerted"}]}
    update_section("tracearr", alerted={})
    assert care._piece({"p": "alerted"}, e, care.Facts()) is False


def test_library_care_waits_when_a_server_is_down(client, tr):
    with closing(tautulli.hdb()) as c:
        c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, started, watched) VALUES (8, ?, 'movie', '101', 1764000000, 1)", (ID1,))
        c.commit()
    tautulli.reset_counts()
    from reviewarr.util import now
    update_section("tracearr", last_sync=now(), rev=tracearr.REV, servers=[{"name": "Jelly", "type": "jellyfin", "status": "down", "historical": False}])
    ok, why = care.watch_ok()
    assert not ok and "Jelly" in why
    update_section("tracearr", servers=[{"name": "Jelly", "type": "jellyfin", "status": "up", "historical": False}])
    assert care.watch_ok() == (True, "")
    update_section("tracearr", last_sync="2020-01-01T00:00:00")
    assert not care.watch_ok()[0]


def test_frontend_pieces_exist():
    import os
    st = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "static")
    read = lambda n: open(os.path.join(st, n), encoding="utf-8").read()  # noqa: E731
    idx = read("index.html")
    assert "serverwatch.js?v=" in idx and "statsplus.js?v=" in idx
    assert '"care-alerts"' in read("care.js") and "alerted:" in read("care.js")
    assert "/api/watch/source" in read("integrations.js") and "data-tr=" in read("users.js")
    assert '"tracearr"' in read("integrations.js").split("const SVC_ICONS")[1].split(";")[0]          # the official logo
    assert os.path.getsize(os.path.join(st, "icons", "tracearr.svg")) > 0 and "<script" not in read("icons/tracearr.svg")
    assert "Where you watch" not in read("statsplus.js") and "statsWhereHTML" not in read("app.js")    # not in Stats
    assert 'goFrom("discover/requests/lists", "Settings › Users")' in read("requests.js") and "jumpBackHTML()" in read("reqcenter.js")


# ---------------------------------------------------------------- invites and the import (invites.py)
from reviewarr import invites, notify  # noqa: E402
from conftest import OWNER_PW, login, new_client  # noqa: E402

PEOPLE = {"data": [
    {"id": ID1, "username": "marco_p", "identity_name": "Marco", "email": "marco@example.com", "plex_account_id": None,
     "accounts": [{"server_type": "plex", "username": "marco_p", "removed_at": None}]},
    {"id": ID2, "username": "guest", "identity_name": "guest", "email": None, "plex_account_id": None,
     "accounts": [{"server_type": "jellyfin", "username": "guest", "removed_at": None}]},
    {"id": "11111111-2222-4333-8444-555555555555", "username": "gone", "identity_name": None, "email": None,
     "accounts": [{"server_type": "plex", "username": "gone", "removed_at": "2026-01-01"}]}], "meta": {"nextCursor": None}}


def test_invite_and_import_routes_refuse_strangers_and_users(client):
    stranger = new_client(client)
    for m, path in (("get", "/api/users/tracearr-people"), ("post", "/api/users/tracearr-import"), ("post", "/api/users/invite")):
        r = stranger.get(path) if m == "get" else post(stranger, path, {})
        assert r.status_code == 401, path
    g = _guest(client)
    for m, path in (("get", "/api/users/tracearr-people"), ("post", "/api/users/tracearr-import"), ("post", "/api/users/invite")):
        r = g.get(path) if m == "get" else post(g, path, {"username": "owner", "people": [{"id": ID1, "username": "x1x"}], "password": "Guest-word-123!"})
        assert r.status_code == 403, path


def test_people_never_link_by_name_alone_and_hide_removed(client, tr):
    _guest(client)
    tr["api"]["/users"] = PEOPLE
    r = client.get("/api/users/tracearr-people").json
    assert r["ok"] and [p["name"] for p in r["people"]] == ["Marco", "guest"]
    marco, guest = r["people"]
    assert marco["username"] == "marco" and marco["email"] == "m…@example.com" and not marco["same"]
    assert guest["same"] == "guest" and not guest["linked"]
    with db() as c:
        assert c.execute("SELECT COALESCE(tracearr_user, '') FROM users WHERE username = 'guest'").fetchone()[0] == ""
    assert "marco@example.com" not in json.dumps(load_settings())


def test_import_makes_users_with_invites(client, tr, monkeypatch):
    _guest(client)
    tr["api"]["/users/" + ID1] = PEOPLE["data"][0]
    sent = []
    monkeypatch.setattr(invites, "mailer", lambda admin: {"kind": "email", "enabled": True,
                                                         "url": 'rvmail://{"host":"smtp.example.com","port":587,"sec":"starttls","user":"me","password":"pw","from":"me@example.com","to":"me@example.com"}'})
    monkeypatch.setattr(notify, "_send_email", lambda url, title, body, local_ok: sent.append((url, title, body)) or (True, "Sent"))
    body = {"people": [{"id": ID1, "username": "marco"}, {"id": ID2, "link_to": "guest"}], "email": True}
    r = post(client, "/api/users/tracearr-import", body).json   # 0.9.7: no password, the maintainer's choice
    assert r["ok"]
    new, linked = r["results"]
    assert new["ok"] and new["username"] == "marco" and new["link"].startswith("http://localhost/#/invite/") and new["mailed"]
    assert linked["ok"] and linked["linked"] and "link" not in linked
    with db() as c:
        role, tid, mc = c.execute("SELECT role, tracearr_user, must_change FROM users WHERE username = 'marco'").fetchone()
        assert (role, tid) == ("user", ID1)
        assert c.execute("SELECT tracearr_user FROM users WHERE username = 'guest'").fetchone()[0] == ID2
    url, title, text = sent[0]
    assert '"to":"marco@example.com"' in url and new["link"] in text and "password" not in text.split("\n")[3].lower()
    token = new["link"].rsplit("/", 1)[1]
    with db() as c:
        assert token not in json.dumps(c.execute("SELECT * FROM invites").fetchall())   # only the hash is kept
    # imported again: already linked, nothing new
    r = post(client, "/api/users/tracearr-import", dict(people=[{"id": ID1, "username": "marco2"}], password=OWNER_PW)).json
    assert not r["results"][0]["ok"]
    # never an admin, at most 50 at a time
    assert post(client, "/api/users/tracearr-import", dict(people=[{"id": ID1}] * 51, password=OWNER_PW)).status_code == 400


def test_the_invite_link_works_once_and_sets_the_password(client, tr):
    token = invites.create("owner", "owner")
    anon = new_client(client)
    assert post(anon, "/api/auth/invite/check", {"token": token}).json == {"ok": True, "username": "owner"}
    assert post(anon, "/api/auth/invite", {"token": token, "password": "short"}).status_code == 400
    assert post(anon, "/api/auth/invite", {"token": token, "password": "New-secret-77!"}).json["ok"]
    assert post(anon, "/api/auth/invite", {"token": token, "password": "Other-passw0rd!"}).status_code == 400
    assert post(anon, "/api/auth/invite/check", {"token": token}).status_code == 404
    assert login(new_client(client), "owner", "New-secret-77!").json["ok"]
    assert post(anon, "/api/auth/invite/check", {"token": "x" * 43}).status_code == 404
    # expired
    t2 = invites.create("owner", "owner")
    with db() as c:
        c.execute("UPDATE invites SET expires = 1")
        c.commit()
    assert post(anon, "/api/auth/invite", {"token": t2, "password": "Another-passw0rd!"}).status_code == 400


def test_wrong_invite_tokens_are_throttled(client):
    anon = new_client(client)
    codes = [post(anon, "/api/auth/invite/check", {"token": "y" * 43}).status_code for _ in range(12)]
    assert 429 in codes


def test_admin_makes_a_new_invite_link_with_the_password(client):
    _guest(client)
    assert post(client, "/api/users/invite", {"username": "guest", "password": "wrong"}).status_code == 403
    r = post(client, "/api/users/invite", {"username": "guest", "password": OWNER_PW}).json
    assert r["ok"] and "/#/invite/" in r["link"]
    assert client.get("/api/users").json["users"][1]["invite"] > 0


def test_new_people_on_the_servers_reach_the_admins(client, tr):
    from reviewarr.notify import notices
    tracearr._new_people([{"id": ID1, "name": "Marco", "accounts": [{"removed": False}]}])   # the first read only remembers
    assert not [n for n in notices("owner")[0] if "new" in n["title"]]
    tracearr._new_people([{"id": ID1, "name": "Marco", "accounts": [{"removed": False}]}, {"id": ID2, "name": "Sara", "accounts": [{"removed": False}]}])
    got = [n for n in notices("owner")[0] if "new" in n["title"]]
    assert len(got) == 1 and "Sara" in got[0]["body"] and "Marco" not in got[0]["body"]


# ---------------------------------------------------------------- Stats
def _plays(rows):
    with closing(tautulli.hdb()) as c:
        for n, (rk, w, pct, seg, title) in enumerate(rows, 1):
            c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, title, started, watched, percent, segments, resolution, device) "
                      "VALUES (?, ?, 'movie', ?, ?, ?, ?, ?, ?, '4K', 'Apple TV')", (100 + n, ID1, rk, title, int(time.time()) - n * 60, w, pct, seg))
        c.commit()
    tautulli.reset_counts()


def test_how_you_finish_and_the_curiosities(client, tr):
    _plays([("101", 1, 98, 1, "Dune"), ("102", 1, 97, 4, "Past Lives"), ("103", 0, 41, 1, "Civil War"), ("104", 0, 2, 1, "Oops")]
           + [("1%02d" % n, 1, 99, 1, "M%d" % n) for n in range(10, 18)])
    f = tracearr.finish_split(ID1)
    assert (f["one"], f["many"], f["left"]) == (9, 1, 1)
    cur = dict(tracearr.curiosities(ID1))
    assert cur["1 left half-way"].endswith("like Civil War (41%)")
    assert "Past Lives" in cur["4 sittings"] and "100% in 4K" in cur and "Mostly on Apple TV" in cur
    update_section("watch", source="tautulli")
    assert tracearr.finish_split(ID1) is None and tracearr.curiosities(ID1) == []


def test_old_plays_without_sittings_are_read_again(client, tr):
    with closing(tautulli.hdb()) as c:
        c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, started, watched) VALUES (5, ?, 'movie', '101', 1764000000, 1)", (ID1,))
        c.commit()
    seen = []
    tr["api"]["/history"] = lambda url: seen.append(url) or {"data": [], "meta": {"nextCursor": None}}
    tr["api"]["/users"] = {"data": [], "meta": {"nextCursor": None}}
    tr["api"]["/servers"] = {"data": [], "tracearr_version": "3.3.0"}
    tracearr.sync()
    assert seen and all("since=" not in u for u in seen)   # a full read, not only the last days


def test_on_your_servers_is_a_button_for_admins():
    import os
    st = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "static")
    sw = open(os.path.join(st, "serverwatch.js"), encoding="utf-8").read()
    app = open(os.path.join(st, "app.js"), encoding="utf-8").read()
    assert "isAdmin() && STATE.srvinfo" in sw and "srvbox" not in app and "onServerBtn(j)" in app
    assert "function habitBars" not in app and "function habitBars" in open(os.path.join(st, "statsplus.js"), encoding="utf-8").read()


# ---------------------------------------------------------------- v57: Delete from title pages, notices, streak, Watch time
from reviewarr import arr, filedelete  # noqa: E402

FILE_ROUTES = [("get", "/api/title/files?key=101"), ("post", "/api/title/delete"), ("post", "/api/settings/filedelete"), ("get", "/api/settings/filedelete")]


def test_file_routes_refuse_strangers_and_users(client):
    stranger = new_client(client)
    for m, path in FILE_ROUTES:
        r = stranger.get(path) if m == "get" else post(stranger, path, {})
        assert r.status_code == 401, path
    g = _guest(client)
    for m, path in FILE_ROUTES:
        r = g.get(path) if m == "get" else post(g, path, {"key": "101", "on": True, "password": "Guest-word-123!"})
        assert r.status_code == 403, path


@pytest.fixture
def radarr(monkeypatch):
    st = {"deleted": []}
    library.lib["items"]["101"]["tmdb"] = "693134"
    movie = {"id": 7, "tmdbId": 693134, "monitored": True, "qualityProfileId": 4, "path": "/data/movies/Dune Part Two (2024)", "sizeOnDisk": 58 * 1024 ** 3,
             "movieFile": {"path": "/data/movies/Dune Part Two (2024)/Dune.mkv", "size": 58 * 1024 ** 3, "quality": {"quality": {"name": "Bluray-2160p"}},
                           "mediaInfo": {"resolution": "3840x2160", "videoCodec": "x265", "videoDynamicRangeType": "HDR10", "audioCodec": "TrueHD",
                                         "audioChannels": 7.1, "audioLanguages": "English / Italian", "subtitles": "English / Italian"}}}
    monkeypatch.setattr(arr, "configured", lambda app: app == "radarr")
    monkeypatch.setattr(arr, "_get", lambda app, path, **kw: [movie] if path == "movie" else [])
    monkeypatch.setattr(arr, "options", lambda app: ([{"id": 4, "name": "Ultra-HD"}], []))
    monkeypatch.setattr(arr, "radarr_delete", lambda mid, exclude=False: st["deleted"].append((mid, exclude)))
    yield st
    library.lib["items"]["101"]["tmdb"] = ""
    update_section("filedelete", on=False)


def test_file_details_for_admins(client, radarr):
    r = client.get("/api/title/files?key=101").json
    assert r["ok"] and r["app"] == "radarr" and r["profile"] == "Ultra-HD" and not r["delete"]
    f = r["files"][0]
    assert f["path"].endswith("Dune.mkv") and f["quality"] == "Bluray-2160p" and "HDR10" in f["video"] and "Italian" in f["audio"]


def test_delete_is_off_until_switched_on_with_the_password(client, radarr):
    assert post(client, "/api/title/delete", {"key": "101"}).status_code == 403
    assert post(client, "/api/settings/filedelete", {"on": True, "password": "wrong"}).status_code == 403
    assert not filedelete.enabled()
    assert post(client, "/api/settings/filedelete", {"on": True, "password": OWNER_PW}).json["on"]
    r = post(client, "/api/title/delete", {"key": "101", "exclude": True, "expect": {"app": "radarr", "id": 7}})
    assert r.json["ok"] and radarr["deleted"] == [(7, True)]
    with db() as c:
        assert c.execute("SELECT why FROM care_history WHERE ref = 'm'").fetchone()[0].startswith("By hand")
    assert post(client, "/api/settings/filedelete", {"on": False}).json["on"] is False   # off needs no password
    assert post(client, "/api/title/delete", {"key": "101"}).status_code == 403


def test_reviewarrs_own_notices_follow_the_users_rows(client):
    from reviewarr import notify
    notify.save_rules("owner", {"requests": {"on": False}}, set())
    assert notify.event("owner", "request", "Approved: X", "", "#/", "req-ok:1") is False
    assert notify.event("owner", "care", "Library care · today", "", "#/", "care-day:1") is True
    assert notify.event("owner", "x", "Other", "", "#/", "something:1") is True    # no row: the bell, as before
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM notices WHERE owner = 'owner' AND dkey = 'req-ok:1'").fetchone()[0] == 0
    assert {"requests", "leaving", "reports", "admin_requests", "admin_care", "admin_issues", "admin_tracearr", "admin_ai"} <= set(notify.RULES)


def test_streak_today():
    from datetime import date, timedelta
    from reviewarr.stats import _streak_now
    t = date(2026, 12, 3)
    days = {t - timedelta(days=n) for n in range(5)}
    assert _streak_now(days, t) == 5
    assert _streak_now(days - {t}, t) == 4            # no play today yet: the streak up to yesterday still counts
    assert _streak_now({t - timedelta(days=3)}, t) == 0


def test_streak_of_a_year_stays_inside_the_year(client, monkeypatch):
    """0.9.9: on 1 January the new year starts from zero, All time goes on, a past year has no streak of today."""
    from datetime import date, datetime, timedelta
    from reviewarr import stats
    real = date

    class NewYear(real):
        @classmethod
        def today(cls):
            return real(2027, 1, 1)
    monkeypatch.setattr(stats, "date", NewYear)
    days = [datetime(2026, 12, 31, 21) - timedelta(days=n) for n in range(6)]
    plays = [{"dt": d, "top": "t", "ep": "e%d" % n, "kind": "show", "secs": 1800, "label": "T", "ref": "e%d" % n} for n, d in enumerate(days)]
    monkeypatch.setattr(stats, "collect_plays", lambda uid="": (plays, "Reviewarr"))
    k = lambda p: client.get("/api/stats?period=" + p).json["kpis"]
    assert k("all")["streak_now"] == 6
    assert k("2027")["streak_now"] == 0 and k("2027")["streak"] == 0
    assert k("2026")["streak_now"] is None and k("2026")["streak"] == 6


def test_watch_time_series_has_three_kinds(client):
    s = client.get("/api/stats?period=all").json
    w = s["watch"]
    assert set(w) >= {"days", "months", "from", "to", "past"} and w["months"]
    assert all(set("msa") <= set(m) for m in w["months"])
    assert "streak_now" in s["kpis"]


def test_watch_time_all_has_weeks_and_totals(client):
    w = client.get("/api/stats?period=all").json["watch"]
    assert w["weeks"] and all(x["k"] <= w["to"] for x in w["weeks"])
    t = w["totals"]
    assert t["movies"] > 0 and set(t) >= {"movies", "ne", "na", "r"}
    assert all(isinstance(x["mk"], int) for x in w["weeks"] + w["months"])


def test_notifications_have_no_on_switch_and_email_has_its_icon():
    import os
    st = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "static")
    nr = open(os.path.join(st, "notifyrules.js"), encoding="utf-8").read()
    assert "data-ron" not in nr and "const on = app || cur.length > 0" in nr and 'c.kind === "email"' in nr
    sw = open(os.path.join(st, "serverwatch.js"), encoding="utf-8").read()
    assert '$("del-no").onclick = () => openOnServer(key, name, true)' in sw and 'srvLast.key === key' in sw
    assert 'MAIL_SVG' in open(os.path.join(st, "channels.js"), encoding="utf-8").read()
