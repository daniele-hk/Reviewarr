"""0.9.6: Invite someone (no password made up by the admin) and the public address of the invite links."""
import pytest

from conftest import OWNER_PW, login, new_client, post
from reviewarr import auth


def _token(link):
    return link.rsplit("/", 1)[1]


def test_an_invited_user_chooses_the_password(client):
    r = post(client, "/api/users", {"username": "marta", "role": "user", "invite": True}).json
    assert r["ok"] and r["username"] == "marta" and r["home"] is True and "/#/invite/" in r["link"]   # http://localhost
    u = next(x for x in client.get("/api/users").json["users"] if x["username"] == "marta")
    assert u["role"] == "user" and u["invite"] > 0
    g = new_client(client)
    assert post(g, "/api/auth/login", {"username": "marta", "password": ""}).status_code in (400, 401)
    assert post(g, "/api/auth/invite", {"token": _token(r["link"]), "password": "Marta-pass-1!"}).json["ok"]
    assert login(g, "marta", "Marta-pass-1!").json["ok"]
    assert post(new_client(client), "/api/auth/invite", {"token": _token(r["link"]), "password": "Other-pass-1!"}).status_code == 400   # once


def test_an_invite_never_skips_the_checks(client):
    assert post(client, "/api/users", {"username": "boss", "role": "admin", "invite": True}).status_code == 403   # an admin: password again
    assert post(client, "/api/users", {"username": "boss", "role": "admin", "invite": True, "admin_password": OWNER_PW}).json["link"]
    assert post(client, "/api/users", {"username": "x", "invite": True}).status_code == 400
    assert post(client, "/api/users", {"username": "boss", "invite": True}).status_code == 409
    for v in ("yes", 1, None):   # only a real true
        assert post(client, "/api/users", {"username": "nobody", "invite": v}).status_code == 400
    post(client, "/api/users", {"username": "guest", "password": "Guest-pass-1!", "role": "user"})
    g = new_client(client)
    login(g, "guest", "Guest-pass-1!")
    assert post(g, "/api/users", {"username": "pal", "invite": True}).status_code == 403
    assert post(g, "/api/users/address", {"address": "https://evil.example", "password": "Guest-pass-1!"}).status_code == 403
    assert g.get("/api/users").json["address"] == ""
    anon = new_client(client)
    assert post(anon, "/api/users", {"username": "pal", "invite": True}).status_code in (401, 403)
    assert post(anon, "/api/users/address", {"address": ""}).status_code in (401, 403)


def test_the_public_address_goes_in_the_links(client):
    assert post(client, "/api/users/address", {"address": "https://rv.example.com", "password": "wrong"}).status_code == 403
    assert client.get("/api/users").json["address"] == ""
    assert post(client, "/api/users/address", {"address": "https://RV.example.com/", "password": OWNER_PW}).json["address"] == "https://rv.example.com"
    r = post(client, "/api/users", {"username": "marta", "invite": True}).json
    assert r["link"].startswith("https://rv.example.com/#/invite/") and r["home"] is False
    assert post(client, "/api/users/invite", {"username": "marta", "password": OWNER_PW}).json["link"].startswith("https://rv.example.com/#/")
    assert post(client, "/api/users/address", {"address": "", "password": OWNER_PW}).json["ok"]
    assert post(client, "/api/users/invite", {"username": "marta", "password": OWNER_PW}).json["link"].startswith("http://localhost/#/")


@pytest.mark.parametrize("bad", ["javascript:alert(1)", "ftp://a.b", "https://u:p@a.b", "https://a.b/path", "https://a.b?x=1", "https://a.b#x",
                                 "https://a b", "a.b", "https://", "https://a.b:99999", "https://a.b:0", 5, ["https://a.b"], "https://a.b\n.evil.com"])
def test_what_is_not_an_address_is_refused(client, bad):
    if isinstance(bad, str):
        assert auth.clean_address(bad) is None
        assert post(client, "/api/users/address", {"address": bad, "password": OWNER_PW}).status_code == 400
    else:
        assert auth.clean_address(bad) == ""


def test_home_addresses():
    for a in ("http://192.168.1.20:8099", "http://localhost", "http://tower:8099", "http://nas.local", "http://100.64.1.2", "http://[fd00::1]:80"):
        assert auth.home_only(a), a
    for a in ("https://rv.example.com", "http://8.8.8.8:80"):
        assert not auth.home_only(a), a
