import json
import time

from conftest import TMP, login, post
from reviewarr import auth, secretbox
from reviewarr.db import db


def make_admin(c, name="morgan", pw="supersecret1!"):
    r = post(c, "/api/users", {"username": name, "password": pw})
    assert r.json["ok"] and r.json["first"]
    c.csrf = c.get("/api/auth/status").json["csrf"]


def test_security_headers(client):
    r = client.get("/")
    csp = r.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert r.headers["X-Frame-Options"] == "DENY" and r.headers["X-Content-Type-Options"] == "nosniff"
    assert b"<script>" not in r.data   # no inline scripts


def test_csrf_required(client):
    r = client.post("/api/scan", json={})
    assert r.status_code == 403 and r.json["csrf"]
    r = client.post("/api/scan", json={}, headers={"X-CSRF-Token": "wrong"})
    assert r.status_code == 403


def test_first_user_is_admin_and_login_required(anon):
    client = anon
    make_admin(client)
    s = client.get("/api/auth/status").json
    assert s["user"] == "morgan" and s["role"] == "admin"
    other = client.application.test_client()
    other.csrf = other.get("/api/auth/status").json["csrf"]
    assert other.get("/api/library").status_code == 401
    assert login(other, "morgan", "wrong").status_code == 401
    assert login(other, "morgan", "supersecret1!").json["ok"]
    assert other.get("/api/library").status_code == 200


def test_roles(anon):
    client = anon
    make_admin(client)
    assert post(client, "/api/users", {"username": "guest", "password": "Guest-word-123!", "role": "user"}).json["ok"]
    u = client.application.test_client()
    u.csrf = u.get("/api/auth/status").json["csrf"]
    login(u, "guest", "Guest-word-123!")
    assert u.get("/api/settings").status_code == 403
    assert post(u, "/api/settings/integrations", {"secrets": {"plex_token": "x" * 20}}).status_code == 403
    assert post(u, "/api/backups/run").status_code == 403
    assert u.get("/api/tools/sync").json["need"] == "csv"   # 0.8.14: Ratings sync is for every user, on their own file
    assert post(u, "/api/users", {"username": "evil", "password": "Guest-word-123!"}).status_code == 403
    users = u.get("/api/users").json["users"]
    assert [x["username"] for x in users] == ["guest"]   # a user only sees themself
    assert u.get("/api/library?cat=movie").status_code == 200
    # the last admin cannot be demoted or deleted
    assert post(client, "/api/users/role", {"username": "morgan", "role": "user"}).status_code == 403   # 0.6.2: asks the password
    assert post(client, "/api/users/role", {"username": "morgan", "role": "user", "password": "supersecret1!"}).status_code == 400


def test_login_rate_limit(anon):
    client = anon
    make_admin(client)
    o = client.application.test_client()
    o.csrf = o.get("/api/auth/status").json["csrf"]
    for _ in range(5):
        login(o, "morgan", "nope")
    assert login(o, "morgan", "supersecret1!").status_code == 429


def test_password_change_signs_out_other_sessions(anon):
    client = anon
    make_admin(client)
    other = client.application.test_client()
    other.csrf = other.get("/api/auth/status").json["csrf"]
    login(other, "morgan", "supersecret1!")
    assert post(client, "/api/users/password", {"current": "supersecret1!", "new": "another-word9#"}).json["ok"]
    assert other.get("/api/library").status_code == 401
    assert client.get("/api/library").status_code == 200


def test_secrets_never_leave_the_server(anon):
    client = anon
    make_admin(client)
    token = "PLEXTOKEN-very-secret-123"
    r = post(client, "/api/settings/integrations", {"values": {"plex_url": "http://127.0.0.1:9"}, "secrets": {"plex_token": token, "tmdb_key": "tmdbkey-abcdef-9"}})
    assert r.json["ok"]
    for path in ("/api/settings", "/api/state", "/api/home", "/api/users", "/api/me/assistant", "/api/item?key=101"):
        body = client.get(path).get_data(as_text=True)
        assert token not in body and "tmdbkey-abcdef-9" not in body, path
    s = client.get("/api/settings").json
    assert s["plex"]["token"] == "app" and s["secrets"]["tmdb_key"] == "app"
    # stored encrypted
    with db() as c:
        raw = c.execute("SELECT value FROM secrets WHERE name = 'plex_token'").fetchone()[0]
    assert token not in raw and raw.startswith("v2:")
    # error messages are cleaned: connection fails, the token must not appear
    t = post(client, "/api/settings/test-plex").json
    assert not t["ok"] and token not in json.dumps(t)
    # removing
    post(client, "/api/settings/integrations", {"clear": ["tmdb_key"]})
    assert client.get("/api/settings").json["secrets"]["tmdb_key"] == ""


def test_redaction():
    from reviewarr.util import redact, register_secret, safe_error
    register_secret("abcdef123456")
    assert "abcdef123456" not in redact("failed with abcdef123456 inside")
    assert "zzz999" not in redact("http://x/api?apikey=zzz999&cmd=get")
    assert "secret-in-url" not in safe_error(Exception("GET http://host/path?X-Plex-Token=secret-in-url failed"))


def test_totp_and_mfa_login(anon):
    client = anon
    make_admin(client)
    assert post(client, "/api/mfa/setup").status_code == 403          # 0.6.2: the password first
    r = post(client, "/api/mfa/setup", {"password": "supersecret1!"}).json
    secret = r["secret"]
    assert r["qr_img"].startswith("data:image/svg+xml")
    code = auth.totp_at(secret, int(time.time() // 30))
    assert not post(client, "/api/mfa/enable", {"code": "000000"}).json["ok"]
    en = post(client, "/api/mfa/enable", {"code": code}).json
    assert en["ok"] and len(en["recovery"]) == 10
    client.csrf = client.get("/api/auth/status").json["csrf"]
    # a new browser needs password + code
    o = client.application.test_client()
    o.csrf = o.get("/api/auth/status").json["csrf"]
    r = login(o, "morgan", "supersecret1!").json
    assert r["mfa"] and not r["ok"]
    assert o.get("/api/library").status_code == 401
    # the same code cannot be used twice (replay)
    assert post(o, "/api/auth/mfa", {"code": code}).status_code == 401
    # a recovery code works once
    rc = en["recovery"][0]
    assert post(o, "/api/auth/mfa", {"code": rc}).json["ok"]
    assert o.get("/api/library").status_code == 200
    o2 = client.application.test_client()
    o2.csrf = o2.get("/api/auth/status").json["csrf"]
    login(o2, "morgan", "supersecret1!")
    assert post(o2, "/api/auth/mfa", {"code": rc}).status_code == 401
    # secret stored encrypted
    with db() as c:
        stored = c.execute("SELECT mfa_secret FROM users").fetchone()[0]
    assert secret not in stored
    # admin reset
    assert post(client, "/api/users/reset-mfa", {"username": "morgan"}).status_code == 403   # 0.6.1: asks the admin again
    assert post(client, "/api/users/reset-mfa", {"username": "morgan", "password": "supersecret1!", "code": en["recovery"][1]}).json["ok"]


def test_totp_rfc_vector():
    # RFC 6238 test secret "12345678901234567890", T = 59 s -> 94287082 (8 digits) -> 287082 with 6 digits
    import base64
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert auth.totp_at(secret, 59 // 30) == "287082"


def test_upload_limits(anon):
    client = anon
    make_admin(client)
    import io
    r = client.post("/api/tools/upload", data={"file": (io.BytesIO(b"hello,world\n1,2"), "x.csv")}, headers={"X-CSRF-Token": client.csrf})
    assert r.status_code == 400
    big = io.BytesIO(b"x" * (61 * 1024 * 1024))
    r = client.post("/api/tools/upload", data={"file": (big, "big.csv")}, headers={"X-CSRF-Token": client.csrf})
    assert r.status_code == 413
