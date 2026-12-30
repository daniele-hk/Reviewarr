import io
import os
import time

from conftest import TMP, login, post
from reviewarr import arr, auth, library, plex, secretbox
from reviewarr.logs import query

PW = "supersecret1!"


def admin(c, name="morgan"):
    assert post(c, "/api/users", {"username": name, "password": PW}).json["ok"]
    c.csrf = c.get("/api/auth/status").json["csrf"]


def test_password_policy(anon):
    client = anon
    for bad, why in (("short1!", "8 characters"), ("longenough!", "number"), ("longenough1", "special")):
        r = post(client, "/api/users", {"username": "morgan", "password": bad})
        assert r.status_code == 400 and why in r.json["msg"]
    admin(client)
    assert post(client, "/api/users/password", {"current": PW, "new": "nonumber!!"}).status_code == 400


def test_account_lockout_across_addresses(anon):
    """0.6.0: failures slow down the pair (address, account): someone else cannot lock the owner out."""
    client = anon
    admin(client)
    o = client.application.test_client()
    o.csrf = o.get("/api/auth/status").json["csrf"]
    auth._att.clear()
    att = lambda pw, ip: o.post("/api/auth/login", json={"username": "morgan", "password": pw}, headers={"X-CSRF-Token": o.csrf},
                                environ_base={"REMOTE_ADDR": ip})
    for n in range(10):
        att("nope", "10.0.0.66")
    assert att(PW, "10.0.0.66").status_code == 429          # the guessing address waits
    assert att(PW, "10.0.1.1").json["ok"]                    # the owner, from elsewhere, still gets in
    assert any("slowed down" in e["msg"] for e in query("security"))
    auth._att.clear()

def test_security_log_and_access(anon):
    client = anon
    admin(client)
    o = client.application.test_client()
    o.csrf = o.get("/api/auth/status").json["csrf"]
    login(o, "morgan", "wrong")
    post(client, "/api/settings/integrations", {"secrets": {"tmdb_key": "tmdb-SECRET-value-1"}})
    ev = client.get("/api/logs?cat=security").json["events"]
    msgs = " | ".join(e["msg"] for e in ev)
    assert "Failed sign-in for morgan" in msgs and "Keys saved: tmdb_key" in msgs and "First admin" in msgs
    assert "tmdb-SECRET-value-1" not in client.get("/api/logs").get_data(as_text=True)
    post(client, "/api/users", {"username": "guest", "password": "Guest-word-1!", "role": "user"})
    g = client.application.test_client()
    g.csrf = g.get("/api/auth/status").json["csrf"]
    login(g, "guest", "Guest-word-1!")
    assert g.get("/api/logs").status_code == 403 and g.get("/api/security").status_code == 403


def test_master_key_shown_once(anon):
    client = anon
    admin(client)
    st = client.get("/api/auth/status").json
    assert st["onboard"] is True
    assert post(client, "/api/security/reveal", {"password": "wrong"}).status_code == 400
    r = post(client, "/api/security/reveal", {"password": PW}).json
    assert r["ok"] and len(r["key"]) >= 16
    again = post(client, "/api/security/reveal", {"password": PW})
    assert again.status_code == 409 and "key" not in again.json
    post(client, "/api/security/ack")
    assert client.get("/api/auth/status").json["onboard"] is False


def test_master_key_file(anon, tmp_path):
    client = anon
    key = tmp_path / "master.key"
    key.write_text("a-very-long-master-key-in-a-file-123")
    os.environ["REVIEWARR_MASTER_KEY_FILE"] = str(key)
    try:
        secretbox.clear_cache()
        assert secretbox.master_source() == "file" and secretbox.master_ok()
        secretbox.set_secret("tmdb_key", "value-under-file-key")
        assert secretbox.get_secret("tmdb_key") == "value-under-file-key"
        key.unlink()                                   # file disappears: no silent new key, keys read as not set
        secretbox.clear_cache()
        assert not secretbox.master_ok() and secretbox.get_secret("tmdb_key") == ""
        assert not os.path.exists(os.path.join(TMP, "master.key.new"))
        assert auth.setup_left() == 0                    # a stored key is data: the first admin needs the setup code
        assert post(client, "/api/users", {"username": "morgan", "password": PW, "setup_code": auth.setup_code()}).json["ok"]
        client.csrf = client.get("/api/auth/status").json["csrf"]
        r = post(client, "/api/settings/integrations", {"secrets": {"plex_token": "abcdefghijk"}})
        assert r.status_code == 500 and "master key" in r.json["msg"].lower()
        checks = {c["id"]: c["ok"] for c in client.get("/api/security").json["checks"]}
        assert checks["keyfile"] is True and checks["keyok"] is False
    finally:
        os.environ.pop("REVIEWARR_MASTER_KEY_FILE", None)
        secretbox.clear_cache()


def test_idle_timeout(anon):
    client = anon
    admin(client)
    assert post(client, "/api/security/settings", {"idle_days": 7}).json["ok"]
    assert post(client, "/api/security/settings", {"idle_days": 5}).status_code == 400
    from reviewarr.db import db
    with db() as c:   # 0.6.2: "last seen" lives on the server, not in the cookie
        c.execute("UPDATE sessions SET seen = '2020-01-01T00:00:00+00:00'")
        c.commit()
    r = client.get("/api/library")
    assert r.status_code == 401 and "inactivity" in r.json["msg"]
    post(client, "/api/security/settings", {"idle_days": 0})


def test_prefs_per_device_and_account(anon):
    client = anon
    admin(client)
    assert post(client, "/api/me/prefs", {"device": "desktop", "ui": {"queueMode": "banner", "lib": {"movie": {"mode": "list"}}}}).json["ok"]
    assert post(client, "/api/me/prefs", {"device": "mobile", "ui": {"queueMode": "grid"}}).json["ok"]
    assert post(client, "/api/me/prefs", {"accent": "violet"}).json["ok"]
    assert post(client, "/api/me/prefs", {"accent": "<b>"}).status_code == 400
    d = client.get("/api/me/prefs?device=desktop").json
    m = client.get("/api/me/prefs?device=mobile").json
    assert d["ui"]["queueMode"] == "banner" and d["ui"]["lib"]["movie"]["mode"] == "list" and m["ui"]["queueMode"] == "grid"
    assert d["accent"] == "violet"
    post(client, "/api/users", {"username": "guest", "password": "Guest-word-1!", "role": "user"})
    g = client.application.test_client()
    g.csrf = g.get("/api/auth/status").json["csrf"]
    login(g, "guest", "Guest-word-1!")
    assert g.get("/api/me/prefs?device=desktop").json["ui"] == {}   # each account has its own


def test_avatar(anon):
    client = anon
    admin(client)
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
    up = lambda data, name: client.post("/api/me/avatar", data={"file": (io.BytesIO(data), name)}, headers={"X-CSRF-Token": client.csrf})
    assert up(b"<svg onload=alert(1)>", "x.svg").status_code == 400
    assert up(b"GIF89a....", "x.gif").status_code == 400
    assert up(b"\xff\xd8\xff" + b"x" * (2 * 1024 * 1024), "big.jpg").status_code == 400
    assert up(png, "me.png").json["ok"]
    r = client.get("/api/avatar/morgan")
    assert r.status_code == 200 and r.mimetype == "image/png" and r.headers["X-Content-Type-Options"] == "nosniff"
    r.close()   # Windows keeps the file locked while the response is open
    assert client.get("/api/me/prefs").json["avatar"] is True
    assert client.get("/api/avatar/..%2F..%2Fsecret.key").status_code == 404
    post(client, "/api/me/avatar/delete")
    assert client.get("/api/avatar/morgan").status_code == 404


def test_calendar_with_radarr_and_sonarr(client, monkeypatch):
    post(client, "/api/settings/integrations", {"values": {"radarr_url": "http://radarr:7878", "sonarr_url": "http://sonarr:8989"},
                                                "secrets": {"radarr_key": "radarrkey123", "sonarr_key": "sonarrkey123"}})
    arr._cache.clear()

    def fake(app, path, **params):
        if app == "radarr":
            return [{"title": "Dune: Part Two", "year": 2024, "imdbId": "tt15239678", "inCinemas": "2026-03-01T00:00:00Z",
                     "digitalRelease": "2026-04-10T00:00:00Z", "hasFile": False}]
        return [{"airDateUtc": "2026-03-05T02:00:00Z", "seasonNumber": 3, "episodeNumber": 1, "title": "Next",
                 "hasFile": False, "series": {"title": "The Bear", "imdbId": "tt14452776"}}]
    monkeypatch.setattr(arr, "_get", fake)
    ev = client.get("/api/calendar?start=2026-03-01&days=42").json["events"]
    kinds = [(e["title"], e["sub"].split(" · ")[0], e["source"]) for e in ev]
    assert ("Dune: Part Two", "In cinemas", "radarr") in kinds and ("Dune: Part Two", "Digital release", "radarr") in kinds
    bear = next(e for e in ev if e["source"] == "sonarr")
    assert bear["key"] == "200" and "Season premiere" in bear["sub"] and bear["poster"].startswith("/api/img/200/poster?v=")
    assert client.get("/api/calendar?start=nope").status_code == 400
    assert client.get("/api/settings").json["arr"]["radarr"]["key"] == "app"


def test_cast(client, monkeypatch):
    monkeypatch.setattr(plex, "configured", lambda: True)
    monkeypatch.setattr(plex, "cast_of", lambda key: {"cast": [{"name": "Jeremy Allen White", "role": "Carmy", "thumb": "https://metadata-static.plex.tv/x.jpg"},
                                                                {"name": "Ayo Edebiri", "role": "Sydney", "thumb": ""}],
                                                       "directors": ["Christopher Storer"], "writers": [], "studio": "FX"})
    c = client.get("/api/cast?key=200").json
    assert c["cast"][0]["img"] == "/api/cast-img/200/0" and c["cast"][1]["img"].startswith("/api/person-img?name=") and c["directors"] == ["Christopher Storer"]
    assert client.get("/api/cast-img/200/9").status_code == 404
    assert client.get("/api/cast?key=211").json["cast"] == []      # episodes have no cast block


def test_help_and_version(client):
    assert b"Getting started" in client.get("/static/help.html").data
    assert client.get("/api/version").json["version"].startswith("0.")
