"""0.6.2: the security rules applied to the whole code base (review of 2026-11-16)."""
import io
import json
import os
import re
import subprocess
import sys
import time
import zipfile

import pytest

from conftest import OWNER, OWNER_PW, ROOT, TMP, login, new_client, post
from reviewarr import auth, feeds, library, netguard, notify, secretbox, util
from reviewarr.db import db


def _guest(client, name="guest", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


# ---------------------------------------------------------------- rule 1: cookie, sessions, devices, limits
def test_cookie_carries_only_random_ids(client):
    with client.session_transaction() as s:
        assert set(s.keys()) <= {"sid", "csrf", "_permanent"}
    assert post(client, "/api/mfa/setup", {"password": OWNER_PW}).json["ok"]
    with client.session_transaction() as s:
        assert "mfa_setup" not in s and "seen" not in s


def test_setup_code_is_80_bits_and_never_on_disk(anon):
    code = auth.setup_code()
    assert re.fullmatch(r"[A-Z2-7]{4}(-[A-Z2-7]{4}){3}", code)
    assert not any("setup" in f for f in os.listdir(TMP))
    auth.STARTED = time.time() - 16 * 60   # 15-minute window
    assert post(anon, "/api/users", {"username": "late_one", "password": "Passw0rd!x"}).status_code == 403


@pytest.mark.parametrize("seed", ["env", "channel", "url"])
def test_more_kinds_of_data_need_the_setup_code(anon, monkeypatch, seed):
    if seed == "env":
        monkeypatch.setenv("TMDB_API_KEY", "x" * 32)
    elif seed == "channel":
        with db() as c:
            c.execute("INSERT INTO channels (owner, kind, name, secret) VALUES ('', 'ntfy', 'x', 'v2:x')")
            c.commit()
    else:
        from reviewarr.settings import update_section
        update_section("integrations", plex_url="http://192.168.1.10:32400")
    assert auth.has_data() and not anon.get("/api/auth/status").json["setup_open"]
    assert post(anon, "/api/users", {"username": "intruder", "password": "Passw0rd!x"}).status_code == 403
    from reviewarr.settings import update_section
    update_section("integrations", plex_url="")


def test_wrong_setup_codes_from_one_address_do_not_stop_the_owner(anon):
    auth.STARTED = time.time() - 16 * 60
    for _ in range(12):
        anon.post("/api/users", json={"username": "x_user", "password": "Passw0rd!x", "setup_code": "AAAA-AAAA-AAAA-AAAA"},
                  headers={"X-CSRF-Token": anon.csrf}, environ_base={"REMOTE_ADDR": "203.0.113.5"})
    r = anon.post("/api/users", json={"username": "morgan", "password": "Passw0rd!x", "setup_code": auth.setup_code()},
                  headers={"X-CSRF-Token": anon.csrf}, environ_base={"REMOTE_ADDR": "198.51.100.9"})
    assert r.json["ok"]


def test_attempt_counters_stay_bounded(client):
    for k in range(auth.ATT_MAX + 5000):
        auth._att[("p", "10.%d.%d.1" % (k // 250, k % 250), "made-up-%d" % k)] = [time.time()]
    auth._att[("u", OWNER.lower())] = [time.time()] * 12          # a wait in force on a real account
    with client.application.test_request_context("/", environ_base={"REMOTE_ADDR": "203.0.113.7"}):
        auth.failed("someone-new")
    assert len(auth._att) <= auth.ATT_MAX + 10 and ("u", OWNER.lower()) in auth._att


def test_password_change_revokes_the_other_known_devices(client):
    other = new_client(client)
    login(other, OWNER, OWNER_PW)
    assert other.get_cookie(auth.DEVICE_COOKIE)
    assert post(client, "/api/users/password", {"current": OWNER_PW, "new": "Another1!pw"}).json["ok"]
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM devices WHERE username = ?", (OWNER,)).fetchone()[0] == 1   # only this browser
    for n in range(10):   # the old browser is unknown now: the account limit counts it
        other.post("/api/auth/login", json={"username": OWNER, "password": "nope"}, headers={"X-CSRF-Token": other.csrf},
                   environ_base={"REMOTE_ADDR": "203.0.113.%d" % n})
    r = other.post("/api/auth/login", json={"username": OWNER, "password": "Another1!pw"}, headers={"X-CSRF-Token": other.csrf},
                   environ_base={"REMOTE_ADDR": "203.0.113.50"})
    assert r.status_code == 429


def test_sign_out_everywhere_else_forgets_devices(client):
    other = new_client(client)
    login(other, OWNER, OWNER_PW)
    assert post(client, "/api/me/sessions/end", {"others": True}).json["ok"]
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM devices WHERE username = ?", (OWNER,)).fetchone()[0] == 1


def test_a_valid_session_without_device_cookie_gets_one(client):
    client.delete_cookie(auth.DEVICE_COOKIE)
    client.get("/api/library")
    assert client.get_cookie(auth.DEVICE_COOKIE)


def test_expired_temporary_password_ends_an_open_session(client):
    g = _guest(client)
    temp = post(client, "/api/users/set-password", {"username": "guest", "password": OWNER_PW}).json["password"]
    login(g, "guest", temp)
    with db() as c:
        c.execute("UPDATE users SET temp_until = '2020-01-01T00:00:00+00:00' WHERE username = 'guest'")
        c.commit()
    assert post(g, "/api/users/password", {"current": temp, "new": "Mine1!pass"}).status_code == 401
    assert g.get("/api/users").status_code == 401


def test_temporary_password_cannot_create_users(client):
    g = _guest(client)
    post(client, "/api/users/role", {"username": "guest", "role": "admin", "password": OWNER_PW})
    temp = post(client, "/api/users/set-password", {"username": "guest", "password": OWNER_PW}).json["password"]
    login(g, "guest", temp)
    assert post(g, "/api/users", {"username": "sneaky", "password": "Passw0rd!x"}).status_code == 403


def test_csrf_refusals_are_logged(client):
    from reviewarr.logs import query
    client.post("/api/me/prefs", json={"accent": "violet"}, headers={"X-CSRF-Token": "wrong"})
    assert any("CSRF" in e["msg"] for e in query("security"))


def test_big_bodies_only_where_files_are_expected(client):
    o = new_client(client)
    r = o.post("/api/auth/login", data=b"x" * (600 * 1024), headers={"X-CSRF-Token": o.csrf, "Content-Type": "application/json"})
    assert r.status_code == 413


# ---------------------------------------------------------------- rule 2: re-confirmation, deletion, avatars
def test_turning_on_2fa_asks_the_password(client):
    assert post(client, "/api/mfa/setup").status_code == 403
    r = post(client, "/api/mfa/setup", {"password": OWNER_PW}).json
    assert r["ok"] and r["qr_img"].startswith("data:image/svg+xml") and "qr" not in r


def test_admin_actions_ask_the_password(client):
    _guest(client)
    assert post(client, "/api/users/role", {"username": "guest", "role": "admin"}).status_code == 403
    assert post(client, "/api/users", {"username": "boss2", "password": "Passw0rd!x", "role": "admin"}).status_code == 403
    assert post(client, "/api/users", {"username": "boss2", "password": "Passw0rd!x", "role": "admin", "admin_password": OWNER_PW}).json["ok"]
    assert post(client, "/api/users/delete", {"username": "boss2"}).status_code == 403


def test_deleting_a_user_deletes_their_data(client):
    g = _guest(client)
    ref = library.lib["items"]["102"]["ref"]
    post(g, "/api/reviews", {"ref": ref, "key": "102", "title": "Mine", "body": "B", "rating": 8})
    post(g, "/api/me/prefs", {"accent": "violet"})
    assert post(client, "/api/users/delete", {"username": "guest", "password": OWNER_PW}).json["ok"]
    with db() as c:
        for t in auth.USER_TABLES:
            assert c.execute("SELECT COUNT(*) FROM %s WHERE owner = 'guest'" % t).fetchone()[0] == 0, t  # nosec B608
    g2 = _guest(client, "GUEST")   # same name, other case: starts empty
    assert g2.get("/api/reviews").json["reviews"] == []


def test_avatars_of_others_are_not_visible(client):
    g = _guest(client)
    assert g.get("/api/avatar/" + OWNER).status_code == 404
    assert g.get("/api/avatar/nobody-here").status_code == 404


# ---------------------------------------------------------------- rule 2: viewing data of the Plex account
def test_plex_viewing_data_only_for_admins(client):
    watched = [k for k, i in library.lib["items"].items() if i.get("watched")]
    assert watched
    g = _guest(client)
    items = g.get("/api/library?cat=movie").json["items"]
    assert items and not any(i["watched"] or i["watched_at"] or i["status"] != "unwatched" for i in items)
    assert g.get("/api/queue").json["items"] == []
    assert any(i["watched"] for i in client.get("/api/library?cat=movie").json["items"])


def test_reminders_only_for_the_plex_account(client):
    _guest(client)
    assert notify._plex_account_of(OWNER) and not notify._plex_account_of("guest")


# ---------------------------------------------------------------- AI keys
def test_ai_keys_shared_only_on_purpose(client):
    secretbox.set_secret("anthropic_key", "sk-test-not-real-0001")
    g = _guest(client)
    assert client.get("/api/me/assistant").json["api"] == ["anthropic"]
    assert g.get("/api/me/assistant").json["api"] == []
    assert post(g, "/api/settings/ai-share", {"share": True}).status_code == 403
    assert post(client, "/api/settings/ai-share", {"share": True}).json["share"]
    assert g.get("/api/me/assistant").json["api"] == ["anthropic"]
    post(client, "/api/settings/ai-share", {"share": False})


# ---------------------------------------------------------------- rule 3: outgoing requests
def test_headline_is_read_from_its_own_feed(client):
    with db() as c:
        c.execute("INSERT INTO feed_items (feed, guid, title, link, at, summary, seen, image) VALUES (?,?,?,?,?,?,?,?)",
                  ("aaaaaaaaaaaaaaaa", "b" * 24, "Admin local", "http://192.168.1.2/secret", "2099-01-01T00:00:00+00:00", "", "", ""))
        c.commit()
    assert feeds.item("b" * 24, "cccccccccccccccc") is None             # another feed with the same guid: nothing
    assert feeds.item("b" * 24, "aaaaaaaaaaaaaaaa")["title"] == "Admin local"


def test_public_services_never_get_the_local_exception(monkeypatch):
    seen = {}
    monkeypatch.setattr(util, "integration_origins", lambda: frozenset({("192.168.1.10", 32400)}))
    monkeypatch.setattr(netguard, "open_url", lambda req, **k: seen.update(k) or "r")
    util.urlopen("https://api.themoviedb.org/3/x", timeout=5)
    assert seen["allow_local"] is None and seen["max_bytes"]
    util.urlopen("http://192.168.1.10:32400/library", timeout=5)
    assert seen["allow_local"] == {("192.168.1.10", 32400)}


def test_answers_have_a_size_limit():
    class R:
        def read(self, n=-1): return b"x" * (n if n and n > 0 else 100)
        def close(self): pass
    with pytest.raises(netguard.NetError):
        netguard.Limited(R(), 10).read()


def test_pictures_are_checked_by_their_bytes():
    assert feeds.picture_type(b"\x89PNG\r\n\x1a\n....") == "image/png"
    assert feeds.picture_type(b"<svg onload=alert(1)>") is None


def test_plex_is_never_asked_to_fetch_other_addresses():
    from reviewarr import plex
    for bad in ("http://192.168.1.1/admin", "file:///etc/passwd", "https://evil.example/x.jpg"):
        with pytest.raises(ValueError):
            plex.fetch_image(bad, 100, 100)


def test_stored_key_is_not_sent_to_a_new_address_without_the_password(client, monkeypatch):
    from reviewarr import integrations
    monkeypatch.setattr(integrations, "run", lambda *a, **k: {"ok": True, "msg": "fake"})
    secretbox.set_secret("tautulli_key", "stored-tautulli-key-1")
    r = post(client, "/api/integrations/test", {"service": "tautulli", "values": {"tautulli_url": "http://attacker.example:8181"}})
    assert r.status_code == 403 and r.json["reauth"]
    assert post(client, "/api/integrations/test", {"service": "tautulli", "values": {"tautulli_url": "http://attacker.example:8181"},
                                                    "password": OWNER_PW}).json["ok"]
    r = post(client, "/api/settings/integrations", {"values": {"tautulli_url": "http://attacker.example:8181"}})
    assert r.status_code == 403
    assert post(client, "/api/integrations/test", {"service": "tautulli", "values": {"tautulli_url": "http://other.example"},
                                                    "secrets": {"tautulli_key": "a\r\nb"}}).status_code == 400


def test_notification_tests_are_limited(client, monkeypatch):
    monkeypatch.setattr(notify, "send", lambda *a, **k: (True, "Sent"))
    codes = [post(client, "/api/notify/test", {"kind": "telegram", "fields": {"token": "x", "chat": "1"}}).status_code for _ in range(12)]
    assert 429 in codes


# ---------------------------------------------------------------- rule 7 / 8
def test_backup_with_unexpected_or_huge_members_is_refused():
    from reviewarr import backups
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("reviews.db", b"\0" * (5 * 1024 * 1024))   # compresses far beyond 200:1
    with pytest.raises(ValueError):
        backups._check_members(zipfile.ZipFile(io.BytesIO(buf.getvalue())))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("../evil.sh", b"x")
    with pytest.raises(ValueError):
        backups._check_members(zipfile.ZipFile(io.BytesIO(buf.getvalue())))


def test_errors_never_carry_exception_text():
    import urllib.error
    e = urllib.error.URLError("[Errno 111] Connection refused to 192.168.1.20:9999 /etc/secret")
    msg = util.safe_error(e)
    assert "192.168" not in msg and "9999" not in msg and "/etc" not in msg
    assert "HTTP 500" in util.safe_error(urllib.error.HTTPError("http://x", 500, "boom /srv/path", None, None))
    assert "/srv" not in util.safe_error(RuntimeError("boom /srv/path"))


# ---------------------------------------------------------------- every route is protected
def _routes(app):
    for r in app.url_map.iter_rules():
        if not r.rule.startswith("/api/"):
            continue
        path = re.sub(r"<any\(([^,)]+)[^>]*>", r"\1", r.rule)   # <any(radarr,sonarr):app> -> radarr
        path = re.sub(r"<(?:\w+:)?(\w+)>", lambda m: "1" if "id" in m.group(1) or "cid" in m.group(1) else "x", path)
        for m in sorted(r.methods - {"HEAD", "OPTIONS"}):
            fn = app.view_functions[r.endpoint]
            yield r.rule, path, m, bool(getattr(fn, "admin_only", False))


def test_every_api_route_needs_sign_in(client):
    o = client.application.test_client()
    o.csrf = o.get("/api/auth/status").json["csrf"]
    for rule, path, method, _admin in _routes(client.application):
        if rule in auth.OPEN_API:
            continue
        r = o.open(path, method=method, json={}, headers={"X-CSRF-Token": o.csrf})
        assert r.status_code == 401, "%s %s answered %s without sign-in" % (method, rule, r.status_code)


def test_every_admin_route_refuses_users(client):
    g = _guest(client)
    admin_routes = [(rule, path, m) for rule, path, m, admin in _routes(client.application) if admin]
    assert len(admin_routes) > 30
    for rule, path, method in admin_routes:
        r = g.open(path, method=method, json={}, headers={"X-CSRF-Token": g.csrf})
        assert r.status_code == 403, "%s %s answered %s to a user" % (method, rule, r.status_code)


def test_open_api_is_exactly_the_approved_list():
    # 0.8.10: the invite link (invites.py, throttled like a sign-in)
    assert auth.OPEN_API == {"/api/auth/status", "/api/auth/login", "/api/auth/logout", "/api/auth/mfa", "/api/version",
                             "/api/auth/invite", "/api/auth/invite/check"}


def test_bandit_finds_nothing():
    try:
        import bandit  # noqa: F401
    except ImportError:
        pytest.skip("bandit is not installed here")
    r = subprocess.run([sys.executable, "-m", "bandit", "-q", "-ll", "-r", os.path.join(ROOT, "src")], capture_output=True, text=True)  # nosec B603
    assert r.returncode == 0, r.stdout[-2000:]
