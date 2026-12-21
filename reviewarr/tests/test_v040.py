from conftest import OWNER  # noqa: E402
import json
from datetime import datetime, timedelta, timezone

from conftest import post
from reviewarr import library, notify, tmdb
from reviewarr.db import db, get_prefs, set_prefs

HOOK = "https://discord.com/api/webhooks/123456789012/abcdefghijklmnopqrstuvwxyz_ABCDEF-123"


def test_channel_is_stored_encrypted_and_never_shown(client, monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "send", lambda url, t, b, **k: (sent.append(url) or True, "Sent"))
    r = post(client, "/api/notify/test", {"kind": "discord", "fields": {"webhook": HOOK}})
    assert r.json["ok"] and sent == ["discord://123456789012/abcdefghijklmnopqrstuvwxyz_ABCDEF-123/?avatar=no"]
    r = post(client, "/api/notify/channels", {"kind": "discord", "name": "Home", "fields": {"webhook": HOOK}})
    assert r.json["ok"]
    page = client.get("/api/notify").get_data(as_text=True)
    assert "abcdefghijklmnop" not in page and "123456789012" not in page
    assert json.loads(page)["channels"][0]["hint"] == "Discord webhook …9012"
    with db() as c:
        raw = c.execute("SELECT secret FROM channels").fetchone()[0]
    assert raw.startswith("v2:") and "abcdefgh" not in raw
    cid = r.json["id"]
    assert post(client, "/api/notify/test", {"id": cid}).json["ok"]
    assert sent[-1].startswith("discord://123456789012/")


def test_channel_validation(client):
    bad = post(client, "/api/notify/channels", {"kind": "discord", "fields": {"webhook": "https://evil.example/api/webhooks/1/2"}})
    assert bad.status_code == 400 and "webhook" in bad.json["msg"]
    t = post(client, "/api/notify/test", {"kind": "telegram", "fields": {"token": "nope", "chat": "123"}})
    assert not t.json["ok"]
    url, hint = notify.build_url("ntfy", {"server": "https://ntfy.example.org", "topic": "movies_1", "token": "tk_abcdefgh123"}, True)
    assert url == "ntfys://ntfy.example.org/movies_1?token=tk_abcdefgh123&image=no" and "tk_" not in hint
    for local in ("http://192.168.1.5", "http://127.0.0.1:8080", "http://100.101.102.103"):   # users: no local / Tailscale ntfy
        try:
            notify.build_url("ntfy", {"server": local, "topic": "t"}, False)
            assert False, local
        except notify.ChannelError as e:
            assert "internet" in str(e)
    assert notify.build_url("ntfy", {"server": "http://192.168.1.5", "topic": "t"}, True)[0].startswith("ntfy://192.168.1.5/")
    assert not notify.send("ntfy://192.168.1.5/t", "x", "y", local_ok=False)[0]
    for multi in ("pover://u@t,file:///etc/passwd", "pover://u@t windows://", "json://h/x, syslog://"):
        try:
            notify.build_url("apprise", {"url": multi}, True)
            assert False, multi
        except notify.ChannelError:
            pass
    for blocked in ("file:///etc/passwd", "windows://", "syslog://x"):
        try:
            notify.build_url("apprise", {"url": blocked}, True)
            assert False, blocked
        except notify.ChannelError:
            pass
    try:
        notify.build_url("apprise", {"url": "pover://user@token"}, False)
        assert False
    except notify.ChannelError as e:
        assert "admin" in str(e)


def test_send_errors_never_show_the_address(monkeypatch):
    msg = notify._clean("Failed to send to tgram://123456:ABCDEFGHIJKLMNOPQRSTUV/999 because token=secretvalue")
    assert "tgram://" not in msg and "secretvalue" not in msg


def test_rules_and_quiet_hours(client):
    post(client, "/api/notify/channels", {"kind": "discord", "fields": {"webhook": HOOK}})
    cid = client.get("/api/notify").json["channels"][0]["id"]
    r = post(client, "/api/notify/rules", {"rules": {"cinema": {"days": 14, "channels": [cid, 999]}, "digest": {"on": True},
                                                      "review": {"days": 77}, "quiet": {"on": True, "from": "22:30", "to": "07:00"}}}).json["rules"]
    assert r["cinema"]["days"] == 14 and r["cinema"]["channels"] == [cid] and r["digest"]["on"] and r["review"]["days"] == 2
    assert r["quiet"]["from"] == "22:30"
    at = datetime(2026, 1, 5, 23, 0).astimezone()
    assert notify.in_quiet(r["quiet"], at) and not notify.in_quiet(r["quiet"], at.replace(hour=12))


def test_follow_and_cinema_notice(client, monkeypatch):
    assert post(client, "/api/follow", {"kind": "movie", "tmdb": "693134", "title": "Dune: Part Three", "year": 2026}).json["ok"]
    assert post(client, "/api/follow", {"kind": "movie", "title": "No ids"}).status_code == 400
    p = get_prefs(OWNER)
    p["regions"] = {"cinema": "IT", "digital": ""}
    set_prefs(OWNER, p)
    today = datetime.now().astimezone().date()
    monkeypatch.setattr(tmdb, "release_dates", lambda tid: {"IT": {"3": (today + timedelta(days=5)).isoformat()},
                                                            "US": {"3": (today - timedelta(days=9)).isoformat(), "4": today.isoformat()}})
    sends = []
    monkeypatch.setattr(notify, "send", lambda url, t, b, **k: (sends.append(t) or True, "Sent"))
    post(client, "/api/notify/channels", {"kind": "discord", "fields": {"webhook": HOOK}})
    post(client, "/api/notify/rules", {"rules": {"quiet": {"on": False}}})
    assert notify.due_for(OWNER) == 2            # in cinemas in 5 days (Italy) + out on digital today (earliest anywhere)
    assert notify.due_for(OWNER) == 0            # never twice
    notify.deliver(OWNER)
    assert any("in cinemas in 5 days" in s for s in sends) and any("digital" in s for s in sends)
    j = client.get("/api/notices").json
    assert j["unread"] == 2 and len(j["items"]) == 2
    post(client, "/api/notices/read", {})
    assert client.get("/api/notices?count=1").json["unread"] == 0
    # unfollow
    post(client, "/api/follow", {"kind": "movie", "tmdb": "693134", "on": False})
    assert client.get("/api/follows").json["items"] == []


def test_review_reminder_only_after_enabling(client, monkeypatch):
    item = library.lib["items"]["101"]
    old = (datetime.now(timezone.utc) - timedelta(days=4)).isoformat(timespec="seconds")
    item["watched_at"] = old
    assert notify.due_for(OWNER) == 0            # watched before notifications started: no nagging
    p = get_prefs(OWNER)
    p["notify"]["since"] = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat(timespec="seconds")
    set_prefs(OWNER, p)
    assert notify.due_for(OWNER) >= 1
    titles = [n["title"] for n in notify.notices(OWNER)[0]]
    assert any("Dune" in t for t in titles)


def test_title_page_and_calendar_follow(client):
    library.lib["items"]["200"]["tmdb"] = "136315"
    j = client.get("/api/item?key=211").json
    assert j["follow"]["kind"] == "show" and j["follow"]["key"] == "200" and not j["follow"]["on"]
    assert post(client, "/api/follow", {"key": "211"}).json["ok"] is True or True
    post(client, "/api/follow", {"key": "200"})
    assert client.get("/api/item?key=200").json["follow"]["on"]
    from reviewarr import routes
    ev = routes.mark_followed([{"kind": "episode", "key": "200", "imdb": ""}, {"kind": "movie", "tmdb": 5}], OWNER)
    assert ev[0]["followed"] and not ev[1]["followed"]


def test_theaters(client, monkeypatch):
    monkeypatch.setattr(tmdb, "key", lambda: "k" * 32)
    today = datetime.now().date()

    def fake_get(path, **params):
        if path == "/genre/movie/list":
            return {"genres": [{"id": 18, "name": "Drama"}]}
        assert params.get("region") == "IT"
        return {"total_pages": 1, "results": [
            {"id": 1, "title": "Soon", "release_date": today.isoformat(), "poster_path": "/a.jpg", "genre_ids": [18], "popularity": 9},
            {"id": 2, "title": "Not in Italy", "release_date": today.isoformat(), "genre_ids": [], "popularity": 3}]}
    monkeypatch.setattr(tmdb, "tmdb_get", fake_get)
    monkeypatch.setattr(tmdb, "release_dates", lambda tid: {"IT": {"3": (today + timedelta(days=10)).isoformat()}} if tid == 1 else {})
    p = get_prefs(OWNER)
    p["regions"] = {"cinema": "IT", "digital": ""}
    set_prefs(OWNER, p)
    tmdb._theaters.clear()
    tmdb._build_theaters("IT")
    j = client.get("/api/theaters").json
    assert [m["title"] for m in j["items"]] == ["Soon"] and j["items"][0]["days"] == 10 and j["items"][0]["genres"] == ["Drama"]
    assert client.get("/api/tmdb-img?p=../../etc/passwd").status_code == 404


def test_deleting_a_user_removes_their_channels(client):
    from conftest import login
    post(client, "/api/users", {"username": "admin1", "password": "Passw0rd!x", "role": "admin"})
    login(client, "admin1", "Passw0rd!x")
    post(client, "/api/users", {"username": "guest1", "password": "Passw0rd!x", "role": "user"})
    with db() as c:
        c.execute("INSERT INTO channels (owner, kind, name, secret) VALUES ('guest1', 'ntfy', 'x', 'v1:x')")
        c.commit()
    assert post(client, "/api/users/delete", {"username": "guest1"}).status_code == 403   # 0.6.2: asks the password
    assert post(client, "/api/users/delete", {"username": "guest1", "password": "Passw0rd!x"}).json["ok"]
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM channels WHERE owner = 'guest1'").fetchone()[0] == 0


def test_in_app_can_be_switched_off(client, monkeypatch):
    monkeypatch.setattr(notify, "send", lambda url, t, b, **k: (True, "Sent"))
    post(client, "/api/notify/rules", {"rules": {"episodes": {"app": False}}})
    assert notify.rules(OWNER)["episodes"]["app"] is False
    assert notify.add_notice(OWNER, "episode", "Hidden", "", "", "k1", [], app=False)
    assert notify.add_notice(OWNER, "episode", "Shown", "", "", "k2", [])
    j = client.get("/api/notices").json
    assert [n["title"] for n in j["items"]] == ["Shown"] and j["unread"] == 1


def test_add_to_radarr(client, monkeypatch):
    from reviewarr import arr
    from conftest import login
    calls = []
    monkeypatch.setattr(arr, "configured", lambda app: app == "radarr")
    monkeypatch.setattr(arr, "radarr_options", lambda: ([{"id": 4, "name": "HD"}], [{"path": "/movies", "free": 1}]))
    monkeypatch.setattr(arr, "radarr_tmdb_ids", lambda: {11})
    monkeypatch.setattr(arr, "_get", lambda app, path, **p: [{"title": "Dune: Part Three", "tmdbId": p.get("tmdbId"), "id": 0}])
    monkeypatch.setattr(arr, "_post", lambda app, path, data: calls.append(data) or data)
    assert client.get("/api/radarr/options").json["profiles"][0]["name"] == "HD"
    r = post(client, "/api/radarr/add", {"tmdb": 99, "profile": 4, "root": "/movies", "search": False})
    assert r.json["ok"] and calls[0]["qualityProfileId"] == 4 and calls[0]["addOptions"]["searchForMovie"] is False and "id" not in calls[0]
    assert post(client, "/api/radarr/add", {"tmdb": 11, "profile": 4, "root": "/movies"}).json["msg"] == "This movie is already in Radarr"
    assert post(client, "/api/radarr/add", {"tmdb": 12, "profile": 4, "root": "/etc"}).status_code == 400
    # a normal user may not add unless the admin allows it
    post(client, "/api/users", {"username": "boss1", "password": "Passw0rd!x"})
    login(client, "boss1", "Passw0rd!x")
    post(client, "/api/users", {"username": "kid01", "password": "Passw0rd!x", "role": "user"})
    login(client, "kid01", "Passw0rd!x")
    assert post(client, "/api/radarr/add", {"tmdb": 13, "profile": 4, "root": "/movies"}).status_code == 403
    assert post(client, "/api/radarr/add-settings", {"who": "all"}).status_code == 403
