"""0.6.0: security release after the audit of 0.5.12."""
import hashlib
import ipaddress
import json
import os
import time

import pytest

from conftest import OWNER, OWNER_PW, TMP, login, new_client, post
from reviewarr import auth, netguard, secretbox
from reviewarr.db import db
from reviewarr.logs import log, query


# ---------------------------------------------------------------- first admin
def test_nothing_is_open_before_the_first_admin(anon):
    s = anon.get("/api/auth/status").json
    assert s["setup"] and s["required"] and s["setup_open"] and 0 < s["setup_minutes"] <= 15
    for path in ("/api/library", "/api/settings", "/api/home", "/api/stats", "/api/logs"):
        r = anon.get(path)
        assert r.status_code == 401 and r.json.get("setup"), path
    assert post(anon, "/api/scan").status_code == 401
    assert post(anon, "/api/settings/integrations", {"secrets": {"plex_token": "x" * 20}}).status_code == 401


def test_first_admin_after_the_window_needs_the_setup_code(anon):
    auth.STARTED = time.time() - 31 * 60
    r = post(anon, "/api/users", {"username": "morgan", "password": "supersecret1!"})
    assert r.status_code == 403 and r.json["setup_closed"]
    code = auth.setup_code()
    assert not os.path.exists(os.path.join(TMP, "setup-code.txt"))   # 0.6.2: never in the data folder
    assert len(code.replace("-", "")) == 16                         # 80 bits
    assert post(anon, "/api/users", {"username": "morgan", "password": "supersecret1!", "setup_code": "AAAA-BBBB-CCCC"}).status_code == 403
    r = post(anon, "/api/users", {"username": "morgan", "password": "supersecret1!", "setup_code": code.lower()})
    assert r.json["ok"] and r.json["first"]
    assert not os.path.exists(os.path.join(TMP, "setup-code.txt"))   # used once, then gone
    anon.csrf = r.json["csrf"]
    assert anon.get("/api/library").status_code == 200


def test_setup_code_guessing_is_slowed_down(anon):
    auth.STARTED = time.time() - 31 * 60
    for _ in range(5):
        post(anon, "/api/users", {"username": "x_user", "password": "supersecret1!", "setup_code": "0000-0000-0000"})
    r = post(anon, "/api/users", {"username": "x_user", "password": "supersecret1!", "setup_code": auth.setup_code()})
    assert r.status_code == 429


# ---------------------------------------------------------------- sessions
def _cookie(c):
    ck = c.get_cookie("reviewarr_sid")
    return ck.value if ck else None


def test_logout_really_ends_the_session(client):
    old = _cookie(client)
    assert client.get("/api/library").status_code == 200
    r = post(client, "/api/auth/logout")
    assert r.json["ok"] and r.json["csrf"] != client.csrf     # a new CSRF token
    thief = client.application.test_client()
    thief.set_cookie("reviewarr_sid", old)                    # the copied cookie is worth nothing now
    assert thief.get("/api/library").status_code == 401


def test_csrf_token_changes_at_sign_in(client):
    o = new_client(client)
    before = o.csrf
    r = post(o, "/api/auth/login", {"username": OWNER, "password": OWNER_PW}).json
    assert r["ok"] and r["csrf"] != before
    assert post(o, "/api/me/prefs", {"accent": "violet"}, ).status_code == 403   # old token refused
    o.csrf = r["csrf"]
    assert post(o, "/api/me/prefs", {"accent": "violet"}).json["ok"]


def test_session_id_is_stored_hashed(client):
    with client.session_transaction() as s:
        sid = s["sid"]
    with db() as c:
        rows = [r[0] for r in c.execute("SELECT sid FROM sessions")]
    assert sid not in rows and hashlib.sha256(("reviewarr-session:" + sid).encode()).hexdigest() in rows


def test_active_sessions_and_ending_the_others(client):
    o = new_client(client)
    login(o, OWNER, OWNER_PW)
    items = client.get("/api/me/sessions").json["items"]
    assert len(items) == 2 and sum(i["current"] for i in items) == 1
    other = next(i for i in items if not i["current"])
    assert post(client, "/api/me/sessions/end", {"id": other["id"]}).json["count"] == 1
    assert o.get("/api/library").status_code == 401
    assert client.get("/api/library").status_code == 200
    login(o, OWNER, OWNER_PW)
    assert post(client, "/api/me/sessions/end", {"others": True}).json["count"] == 1
    assert post(client, "/api/me/sessions/end", {"id": "../../x"}).status_code == 400


def test_role_change_and_2fa_reset_sign_the_user_out(client):
    post(client, "/api/users", {"username": "guest", "password": "Passw0rd!x", "role": "user"})
    g = new_client(client)
    login(g, "guest", "Passw0rd!x")
    assert g.get("/api/library").status_code == 200
    post(client, "/api/users/role", {"username": "guest", "role": "admin", "password": OWNER_PW})
    assert g.get("/api/library").status_code == 401


def test_cookie_is_secure_on_https_and_hsts(client, monkeypatch):
    r = client.get("/api/auth/status")
    assert "Strict-Transport-Security" not in r.headers
    o = client.application.test_client()
    r = o.get("/api/auth/status", base_url="https://reviewarr.example")
    assert r.headers["Strict-Transport-Security"].startswith("max-age=")
    assert "Secure" in r.headers.get("Set-Cookie", "")


# ---------------------------------------------------------------- proxies and throttling
def test_forwarded_for_only_from_a_trusted_proxy(client, monkeypatch):
    app = client.application
    with app.test_request_context("/", environ_base={"REMOTE_ADDR": "10.0.0.2"}, headers={"X-Forwarded-For": "1.2.3.4"}):
        assert auth.client_ip() == "10.0.0.2"     # nobody declared: the header is ignored
    monkeypatch.setenv("TRUSTED_PROXIES", "10.0.0.2")
    with app.test_request_context("/", environ_base={"REMOTE_ADDR": "10.0.0.2"},
                                  headers={"X-Forwarded-For": "6.6.6.6, 1.2.3.4", "X-Forwarded-Proto": "https"}):
        assert auth.client_ip() == "1.2.3.4" and auth.is_https()   # the last hop before the proxy
    with app.test_request_context("/", environ_base={"REMOTE_ADDR": "10.0.0.9"}, headers={"X-Forwarded-For": "1.2.3.4"}):
        assert auth.client_ip() == "10.0.0.9"     # not the proxy: ignored
    info = client.get("/api/security").json["connection"]
    assert info["trusted_proxies"] == ["10.0.0.2/32"] and "client" in info


@pytest.mark.parametrize("path,body", [("/api/mfa/recovery", {"code": "000000"}), ("/api/mfa/disable", {"password": "x", "code": "000000"}),
                                       ("/api/users/password", {"current": "wrong", "new": "Another1!pw"}),
                                       ("/api/security/reveal", {"password": "wrong"})])
def test_every_secret_check_is_slowed_down(client, path, body):
    if "mfa" in path:
        with db() as c:
            c.execute("UPDATE users SET mfa_enabled = 1, mfa_secret = ? WHERE username = ?", (secretbox.encrypt("JBSWY3DPEHPK3PXP"), OWNER))
            c.commit()
    for _ in range(5):
        post(client, path, body)
    r = post(client, path, body)
    assert r.status_code in (400, 429) and "Too many" in r.json["msg"], path


# ---------------------------------------------------------------- passwords, codes, CLI
def test_temporary_password_must_be_changed(client):
    post(client, "/api/users", {"username": "guest", "password": "Passw0rd!x", "role": "user"})
    assert post(client, "/api/users/set-password", {"username": "guest", "password": "wrong"}).status_code == 403
    r = post(client, "/api/users/set-password", {"username": "guest", "password": OWNER_PW}).json
    temp = r["password"]
    assert auth.password_problem(temp) is None
    g = new_client(client)
    assert login(g, "guest", "Passw0rd!x").status_code == 401
    lr = login(g, "guest", temp).json
    assert lr["ok"] and lr["must_change"]
    r = g.get("/api/library")
    assert r.status_code == 403 and r.json["must_change"]
    assert g.get("/api/auth/status").json["must_change"]
    assert post(g, "/api/users/password", {"current": temp, "new": "MyOwnPass1!"}).json["ok"]
    assert g.get("/api/library").status_code == 200


def test_set_password_is_admin_only(client):
    post(client, "/api/users", {"username": "guest", "password": "Passw0rd!x", "role": "user"})
    g = new_client(client)
    login(g, "guest", "Passw0rd!x")
    assert post(g, "/api/users/set-password", {"username": OWNER, "password": "Passw0rd!x"}).status_code == 403


def test_recovery_codes_are_salted_and_old_ones_still_work(client):
    codes, hashes = auth.new_recovery_codes()
    assert all(h.startswith("s1:") for h in hashes) and len({h.split(":")[1] for h in hashes}) == 10
    old_code = "abcdef-123456"
    old_hash = hashlib.sha256(("reviewarr-recovery:" + "abcdef123456").encode()).hexdigest()
    with db() as c:
        c.execute("UPDATE users SET recovery = ? WHERE username = ?", (json.dumps(hashes[:1] + [old_hash]), OWNER))
        c.commit()
    u = auth.get_user(OWNER)
    assert auth.verify_second_factor(u, old_code)
    assert auth.verify_second_factor(auth.get_user(OWNER), codes[0])
    assert not auth.verify_second_factor(auth.get_user(OWNER), codes[0])   # once only


def test_long_current_password_is_cut(client):
    r = post(client, "/api/users/password", {"current": "x" * 100000, "new": "Another1!pw"})
    assert r.status_code == 400


def test_cli_reset_password_and_2fa(client):
    temp = auth.cli_reset_password(OWNER)
    assert temp and auth.get_user(OWNER)["must_change"] == 1
    assert client.get("/api/library").status_code == 401        # signed out everywhere
    assert auth.cli_reset_password("nobody") is None
    assert auth.cli_reset_2fa(OWNER) and not auth.cli_reset_2fa("nobody")


# ---------------------------------------------------------------- keys
def test_master_key_hkdf_and_v1_upgrade(client):
    base = secretbox.master_key()
    import base64
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = os.urandom(12)
    v1 = "v1:" + base64.b64encode(nonce + AESGCM(base).encrypt(nonce, b"old-secret-value", b"reviewarr")).decode()
    with db() as c:
        c.execute("INSERT INTO secrets (name, value, updated) VALUES ('tmdb_key', ?, '')", (v1,))
        c.commit()
    secretbox.clear_cache()
    assert secretbox.get_secret("tmdb_key") == "old-secret-value"
    assert secretbox.upgrade_v1() == 1
    with db() as c:
        assert c.execute("SELECT value FROM secrets WHERE name = 'tmdb_key'").fetchone()[0].startswith("v2:")
    assert secretbox.get_secret("tmdb_key") == "old-secret-value"
    assert secretbox.subkey(base, "cookie") != secretbox.subkey(base, "secrets")


def test_short_master_key_variable_is_refused(monkeypatch):
    monkeypatch.setenv("REVIEWARR_MASTER_KEY", "too-short")
    assert not secretbox.master_ok()
    monkeypatch.setenv("REVIEWARR_MASTER_KEY", "x" * 32)
    assert secretbox.master_ok()


# ---------------------------------------------------------------- permissions
def test_scan_is_for_admins(client, monkeypatch):
    from reviewarr import plex
    monkeypatch.setattr(plex, "configured", lambda: False)
    post(client, "/api/users", {"username": "guest", "password": "Passw0rd!x", "role": "user"})
    g = new_client(client)
    login(g, "guest", "Passw0rd!x")
    assert post(g, "/api/scan").status_code == 403
    assert post(client, "/api/scan").status_code == 400      # admin: allowed (here no media server)


def test_tautulli_history_is_per_user(client):
    from reviewarr import tautulli
    from reviewarr.settings import update_section
    update_section("tautulli", user_id="1")
    post(client, "/api/users", {"username": "guest", "password": "Passw0rd!x", "role": "user"})
    g = new_client(client)
    login(g, "guest", "Passw0rd!x")
    app = client.application
    with app.test_request_context("/api/stats?user=all"):
        from flask import g as fg
        fg.rv_user = auth.get_user("guest")
        assert tautulli.tautulli_user() == tautulli.NOBODY        # not linked yet: sees no one's history
        assert tautulli.tautulli_users() == []
    assert post(client, "/api/users/tautulli", {"username": "guest", "tautulli_user": "5"}).json["ok"]
    assert post(client, "/api/users/tautulli", {"username": "guest", "tautulli_user": "5 OR 1=1"}).status_code == 400
    assert post(g, "/api/users/tautulli", {"username": "guest", "tautulli_user": "1"}).status_code == 403
    with app.test_request_context("/api/stats?user=1"):
        from flask import g as fg
        fg.rv_user = auth.get_user("guest")
        assert tautulli.tautulli_user() == "5|plex:5"             # ?user= is ignored for users (0.8.13: with the Plex account of Tautulli user 5)
    with app.test_request_context("/api/stats?user=all"):
        from flask import g as fg
        fg.rv_user = auth.get_user(OWNER)
        assert tautulli.tautulli_user() == ""                     # an admin may look at everybody
    with app.test_request_context("/api/stats"):
        from flask import g as fg
        fg.rv_user = auth.get_user(OWNER)
        assert tautulli.tautulli_user() == "1"


def test_headlines_only_from_your_own_feeds(client):
    from reviewarr import feeds
    with db() as c:
        c.execute("INSERT INTO feed_items (feed, guid, title, link, at, summary, seen, image) VALUES (?,?,?,?,?,?,?,?)",
                  ("ffffffffffffffff", "a" * 24, "Private", "http://192.168.1.2/x", "2099-01-01T00:00:00+00:00", "", "", ""))
        c.commit()
    assert not feeds.visible(OWNER, "a" * 24)
    assert client.get("/api/headlines/read?id=" + "a" * 24).status_code == 404
    assert client.get("/api/headlines/img?id=" + "a" * 24).status_code == 404


def test_logs_search_treats_wildcards_as_text(client):
    log("app", "plain message one")
    log("app", "100% done")
    assert [e["msg"] for e in query(q="%")] == ["100% done"]
    assert query(q="_") == [] or all("_" in e["msg"] or "_" in e["user"] for e in query(q="_"))


def test_api_rate_limit(client, monkeypatch):
    import app as appmod
    monkeypatch.setattr(appmod, "API_PER_MINUTE", 3)
    appmod._hits.clear()
    codes = [client.get("/api/version").status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[-1] == 429
    appmod._hits.clear()


# ---------------------------------------------------------------- outgoing requests
def test_only_global_addresses():
    for ip in ("127.0.0.1", "10.1.2.3", "192.168.1.1", "100.64.0.1", "100.101.102.103", "169.254.1.1", "::1", "fd00::1",
               "::ffff:127.0.0.1", "0.0.0.0", "224.0.0.1"):
        assert not netguard.is_public(ipaddress.ip_address(ip)), ip
    assert netguard.is_public(ipaddress.ip_address("93.184.216.34"))
    with pytest.raises(netguard.NetError):
        netguard.check_url("http://127.0.0.1/feed")
    with pytest.raises(netguard.NetError):
        netguard.check_url("file:///etc/passwd")
    assert netguard.check_url("http://127.0.0.1/feed", allow_local={("127.0.0.1", 80)})        # 0.6.2: exact host and port
    with pytest.raises(netguard.NetError):
        netguard.check_url("http://127.0.0.1:8080/feed", allow_local={("127.0.0.1", 80)})


def test_connection_goes_to_the_checked_address(monkeypatch):
    """DNS rebinding: the name resolves to a local address at connect time: refused, nothing is opened."""
    answers = iter(["93.184.216.34", "127.0.0.1"])
    import socket

    def fake(host, *a, **k):   # only this test's name: a lookup from another thread must not take one of its answers
        if host != "rebind.example":
            raise socket.gaierror("not in this test")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (next(answers), 0))]
    monkeypatch.setattr(socket, "getaddrinfo", fake)
    with pytest.raises(netguard.NetError):
        netguard.open_url("http://rebind.example/feed", timeout=2)
