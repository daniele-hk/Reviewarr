"""The container reinstalled without its master key file: Reviewarr says that the key changed (sign-in, Settings ›
Security, log) instead of calling the authenticator codes wrong. The second factor stays required all along."""
import os
import time

import pytest

import app as appmod
from conftest import OWNER, OWNER_PW, login, new_client, post
from reviewarr import auth, secretbox
from reviewarr.util import MASTER_PATH

EXTERNAL = "an-external-master-key-of-32-chars-or-more"


def _next_code(secret):
    return auth.totp_at(secret, int(time.time() // 30) + 1)


@pytest.fixture()
def owner_2fa(client):
    """Two-factor on and an API key stored, both under an external master key."""
    os.environ["REVIEWARR_MASTER_KEY"] = EXTERNAL
    secretbox.clear_cache()
    secretbox.set_secret("tmdb_key", "tmdb-value-1")
    secret = post(client, "/api/mfa/setup", {"password": OWNER_PW}).json["secret"]
    en = post(client, "/api/mfa/enable", {"code": auth.totp_at(secret, int(time.time() // 30))}).json
    client.csrf = client.get("/api/auth/status").json["csrf"]
    yield client, secret, en["recovery"]
    os.environ.pop("REVIEWARR_MASTER_KEY", None)
    secretbox.clear_cache()


def _reinstalled():
    os.environ.pop("REVIEWARR_MASTER_KEY", None)
    if os.path.exists(MASTER_PATH):
        os.remove(MASTER_PATH)
    secretbox.clear_cache()


def _keyok(c):
    return next(x for x in c.get("/api/security").json["checks"] if x["id"] == "keyok")


def test_sign_in_says_the_key_changed_and_still_wants_a_second_factor(owner_2fa):
    client, secret, recovery = owner_2fa
    _reinstalled()
    o = new_client(client)
    assert login(o, OWNER, OWNER_PW).json["mfa"]
    o.csrf = o.get("/api/auth/status").json["csrf"]
    r = post(o, "/api/auth/mfa", {"code": _next_code(secret)})
    assert r.status_code == 401 and r.json["msg"] == auth.KEY_CHANGED
    assert o.get("/api/auth/status").json["user"] is None
    assert post(o, "/api/auth/mfa", {"code": recovery[0]}).json["ok"]


def test_wrong_code_with_the_right_key_stays_wrong(owner_2fa):
    client, _secret, _rec = owner_2fa
    o = new_client(client)
    login(o, OWNER, OWNER_PW)
    o.csrf = o.get("/api/auth/status").json["csrf"]
    r = post(o, "/api/auth/mfa", {"code": "abcdef"})
    assert r.status_code == 401 and r.json["msg"] == "Wrong code"


def test_wrong_password_never_tells_about_the_key(owner_2fa):
    client, _secret, _rec = owner_2fa
    _reinstalled()
    r = login(new_client(client), OWNER, "not-the-password")
    assert r.status_code == 401 and r.json["msg"] == "Wrong username or password"
    r = post(client, "/api/mfa/disable", {"password": "not-the-password", "code": "000000"})
    assert r.status_code == 400 and r.json["msg"] == "Wrong password or code"
    r = post(client, "/api/mfa/disable", {"password": OWNER_PW, "code": "000000"})
    assert r.status_code == 400 and r.json["msg"] == auth.KEY_CHANGED


def test_checklist_and_start_log(owner_2fa, capsys):
    client, _secret, _rec = owner_2fa
    assert secretbox.unreadable() == 0 and _keyok(client)["ok"] is True
    _reinstalled()
    assert secretbox.unreadable() == 2
    k = _keyok(client)
    assert k["ok"] is False and k["hint"].startswith("2 stored keys") and client.get("/api/security").json["unreadable"] == 2
    appmod.startup()
    out = capsys.readouterr().out
    assert "2 stored keys" in out and "tmdb-value-1" not in out


def test_everything_is_back_once_the_key_is_connected_again(owner_2fa):
    client, secret, _rec = owner_2fa
    _reinstalled()
    secretbox.set_secret("omdb_key", "stored-meanwhile")   # saved with the new key made in the data folder
    os.environ["REVIEWARR_MASTER_KEY"] = EXTERNAL
    appmod.startup()
    assert secretbox.unreadable() == 0
    assert secretbox.get_secret("tmdb_key") == "tmdb-value-1" and secretbox.get_secret("omdb_key") == "stored-meanwhile"
    assert auth.verify_second_factor(auth.get_user(OWNER), _next_code(secret))


def test_no_key_at_all_counts_every_stored_value(owner_2fa, monkeypatch):
    monkeypatch.setenv("REVIEWARR_MASTER_KEY_FILE", "/nowhere/master.key")
    assert secretbox.unreadable() == 2
