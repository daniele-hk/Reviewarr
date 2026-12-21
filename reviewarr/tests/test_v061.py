"""0.6.1: the residual points of the audit of 0.6.0."""
import hashlib
import json
import socket

import pytest

from conftest import OWNER, OWNER_PW, login, new_client, post
from reviewarr import auth, netguard, notify, secretbox
from reviewarr.db import db


def _att(c, user, pw, ip):
    return c.post("/api/auth/login", json={"username": user, "password": pw}, headers={"X-CSRF-Token": c.csrf},
                  environ_base={"REMOTE_ADDR": ip})


# ---------------------------------------------------------------- 1a: data already there
def test_with_data_the_first_admin_needs_the_code(anon):
    secretbox.set_secret("tmdb_key", "left-from-before")
    s = anon.get("/api/auth/status").json
    assert s["setup"] and not s["setup_open"] and s["code_only"]
    r = post(anon, "/api/users", {"username": "intruder", "password": "Passw0rd!x"})
    assert r.status_code == 403 and r.json["setup_closed"]
    r = post(anon, "/api/users", {"username": "morgan", "password": "Passw0rd!x", "setup_code": auth.setup_code()})
    assert r.json["ok"]


# ---------------------------------------------------------------- 1c: 2FA step on the server
def test_waiting_for_2fa_is_not_in_the_cookie(client):
    o = new_client(client)
    with o.session_transaction() as s:   # what a forged cookie could carry before 0.6.1
        s["mfa_user"], s["mfa_at"] = OWNER, __import__("time").time()
        s["mfa_tok"] = "made-up-ticket"
    r = post(o, "/api/auth/mfa", {"code": "123456"})
    assert r.status_code == 401 and r.json["restart"]


def test_2fa_ticket_works_once(client):
    with db() as c:
        c.execute("UPDATE users SET mfa_enabled = 1, mfa_secret = ? WHERE username = ?", (secretbox.encrypt("JBSWY3DPEHPK3PXP"), OWNER))
        c.commit()
    o = new_client(client)
    r = login(o, OWNER, OWNER_PW).json
    assert r["mfa"] and len(auth._pending) == 1
    code = auth.totp_at("JBSWY3DPEHPK3PXP", int(__import__("time").time() // 30))
    assert post(o, "/api/auth/mfa", {"code": code}).json["ok"]
    assert not auth._pending


# ---------------------------------------------------------------- 1e / 1g: known devices
def test_known_device_is_not_blocked_by_its_address(client):
    assert client.get_cookie(auth.DEVICE_COOKIE)              # signed in once: this browser is known
    bad = new_client(client)
    for n in range(40):                                        # someone on the same address (NAT) tries many accounts
        _att(bad, "user%02d" % n, "nope", "127.0.0.1")
    assert _att(bad, OWNER, OWNER_PW, "127.0.0.1").status_code == 429   # unknown browser on that address: waits
    post(client, "/api/auth/logout")
    client.csrf = client.get("/api/auth/status").json["csrf"]
    assert _att(client, OWNER, OWNER_PW, "127.0.0.1").json["ok"]        # the owner's known browser gets in


def test_many_addresses_share_one_limit_per_account(client):
    bad = new_client(client)
    for n in range(10):                                        # one try each from ten addresses
        _att(bad, OWNER, "nope", "203.0.113.%d" % n)
    assert _att(bad, OWNER, OWNER_PW, "203.0.113.99").status_code == 429   # an eleventh address waits too
    post(client, "/api/auth/logout")
    client.csrf = client.get("/api/auth/status").json["csrf"]
    assert _att(client, OWNER, OWNER_PW, "198.51.100.7").json["ok"]        # the owner's known browser does not


def test_device_is_stored_hashed(client):
    tok = client.get_cookie(auth.DEVICE_COOKIE).value
    with db() as c:
        rows = [r[0] for r in c.execute("SELECT hash FROM devices")]
    assert tok not in rows and hashlib.sha256(("reviewarr-device:" + tok).encode()).hexdigest() in rows


# ---------------------------------------------------------------- 1f
def test_cookie_secure_behind_an_undeclared_https_proxy(client):
    o = client.application.test_client()
    r = o.get("/api/auth/status", headers={"X-Forwarded-Proto": "https"})
    assert "Secure" in r.headers.get("Set-Cookie", "") and "Strict-Transport-Security" not in r.headers


# ---------------------------------------------------------------- passwords
def test_temporary_password_expires(client):
    post(client, "/api/users", {"username": "guest", "password": "Passw0rd!x", "role": "user"})
    temp = post(client, "/api/users/set-password", {"username": "guest", "password": OWNER_PW}).json["password"]
    with db() as c:
        assert c.execute("SELECT temp_until FROM users WHERE username = 'guest'").fetchone()[0] > "2026"
        c.execute("UPDATE users SET temp_until = '2020-01-01T00:00:00+00:00' WHERE username = 'guest'")
        c.commit()
    r = login(new_client(client), "guest", temp)
    assert r.status_code == 401 and "expired" in r.json["msg"]


def test_old_recovery_codes_are_counted(client):
    old = hashlib.sha256(b"reviewarr-recovery:abcdef123456").hexdigest()
    with db() as c:
        c.execute("UPDATE users SET recovery = ? WHERE username = ?", (json.dumps([old, auth._hash_code("x")]), OWNER))
        c.commit()
    assert client.get("/api/users").json["recovery_old"] == 1


def test_short_master_key_is_flagged(client):
    checks = {c["id"]: c["ok"] for c in client.get("/api/security").json["checks"]}
    assert "keylen" in checks


# ---------------------------------------------------------------- 3a / 3e: notifications
def test_ntfy_is_sent_through_the_checked_connection(monkeypatch):
    seen = {}

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n): return b"{}"

    def fake(url, headers, timeout, allow_local, data=None, method=None, **k):
        seen.update(url=url, headers=headers, allow=allow_local, body=json.loads(data), method=method)
        return R()
    monkeypatch.setattr(netguard, "open_url", fake)
    ok, _ = notify.send("ntfys://ntfy.example.org/movies?token=tk_abcdefgh123&image=no", "Title", "Body", local_ok=False)
    assert ok and seen["url"] == "https://ntfy.example.org/" and seen["method"] == "POST" and seen["allow"] is None   # no local address allowed
    assert seen["body"] == {"topic": "movies", "title": "Title", "message": "Body"} and seen["headers"]["Authorization"] == "Bearer tk_abcdefgh123"


def test_ntfy_rebinding_is_refused(monkeypatch):
    answers = iter(["93.184.216.34", "127.0.0.1"])
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (next(answers, "127.0.0.1"), 0))])
    ok, msg = notify.send("ntfy://rebind.example/t", "x", "y", local_ok=False)
    assert not ok and msg == notify.NOT_LOCAL


def test_apprise_channel_of_a_demoted_admin_is_paused():
    ok, msg = notify.send("pover://user@token", "x", "y", local_ok=False)
    assert not ok and "Paused" in msg


# ---------------------------------------------------------------- 3d: local feeds
def test_local_feed_allows_only_its_own_host():
    allow = {("192.168.1.2", 80)}   # 0.6.2: the exact origin, host AND port
    assert netguard.check_url("http://192.168.1.2/rss", allow)
    with pytest.raises(netguard.NetError):
        netguard.check_url("http://192.168.1.3/admin", allow)
    with pytest.raises(netguard.NetError):
        netguard.check_url("http://127.0.0.1/", allow)
    with pytest.raises(netguard.NetError):
        netguard.check_url("http://192.168.1.2:9000/other-service", allow)   # same host, another port
