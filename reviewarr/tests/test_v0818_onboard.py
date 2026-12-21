"""0.8.18: the first sign-in. /api/onboard keeps only where the signed-in user is in their own setup;
the admin facts are yes / no only and never reach a user."""
from conftest import login, new_client, post
from reviewarr import onboard
from reviewarr.db import get_prefs, set_prefs


def _guest(client, name="guest", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


def test_onboard_needs_a_sign_in(anon):
    assert anon.get("/api/onboard").status_code == 401
    assert post(anon, "/api/onboard", {"action": "done"}).status_code == 401


def test_a_new_admin_opens_the_setup_and_finishes_it(client):
    s = client.get("/api/onboard").json
    assert s["state"] == "todo" and s["admin"] and s["key_saved"] is False and "server" in s and "tmdb" in s
    assert post(client, "/api/onboard", {"action": "done"}).json["ok"]
    assert client.get("/api/onboard").json["state"] == "done"
    post(client, "/api/onboard", {"action": "close"})
    assert client.get("/api/onboard").json["gs_closed"] is True
    post(client, "/api/onboard", {"action": "again"})
    s = client.get("/api/onboard").json
    assert s["state"] == "todo" and s["gs_closed"] is False
    assert post(client, "/api/onboard", {"action": "admin"}).status_code == 400


def test_an_older_account_is_left_alone(client):
    p = get_prefs("owner")
    p.pop("intro", None)
    set_prefs("owner", p)
    assert client.get("/api/onboard").json["state"] == ""


def test_users_get_their_own_light_setup_and_no_admin_facts(client):
    g = _guest(client)
    s = g.get("/api/onboard").json
    assert s["state"] == "todo" and s["admin"] is False
    assert not {"key_saved", "key_shown", "server", "tmdb", "services", "people"} & set(s)
    post(g, "/api/onboard", {"action": "done"})
    assert g.get("/api/onboard").json["state"] == "done" and client.get("/api/onboard").json["state"] == "todo"   # each their own


def test_a_bad_intro_value_in_prefs_is_ignored(client):
    set_prefs("owner", {"intro": {"state": "<script>", "gs_closed": 1}})
    assert onboard.state("owner", True)["state"] == ""
