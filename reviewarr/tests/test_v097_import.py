"""0.9.7: the import of people from Plex, Jellyfin, Emby and Silo (srvpeople.py)."""
import json
import time

import pytest

from conftest import OWNER_PW, login, new_client, post
from reviewarr import auth, emby, history, jellyfin, plex, silo, srvpeople

J1, J2, J3 = "a" * 32, "b" * 32, "c" * 32
MACHINE = "d" * 40
XML = """<MediaContainer machineIdentifier="x"><User id="1001" title="Alex" username="alex" email="alex@mail.example" home="0" restricted="0"><Server machineIdentifier="%s"/></User>
<User id="1002" title="Stranger" username="s" email="s@mail.example" home="0"><Server machineIdentifier="other"/></User>
<User id="1003" title="Sofia" username="" email="" home="1" restricted="1"/><User id="1" title="Bad"/><User id="x" title="Bad" home="1"/></MediaContainer>""" % MACHINE


class Answer:
    def __init__(self, body):
        self.body = body if isinstance(body, bytes) else body.encode()

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture()
def servers(client, monkeypatch):
    srvpeople._kept.clear()
    monkeypatch.setattr(srvpeople, "CONFIGURED", {k: (lambda: True) for k in srvpeople.READERS})
    monkeypatch.setattr(plex, "server_info", lambda timeout=30: {"machineIdentifier": MACHINE})
    seen = []

    def plex_open(req, timeout=20, **kw):
        seen.append(req.full_url)
        return Answer(XML)
    monkeypatch.setattr(plex, "_urlopen", plex_open)
    monkeypatch.setattr(jellyfin.SERVER, "request", lambda path, **kw: [
        {"Id": J1, "Name": "Alex", "Policy": {"IsAdministrator": False}}, {"Id": J2, "Name": "Old", "Policy": {"IsDisabled": True}},
        {"Id": "../../etc", "Name": "Bad"}, {"Name": "No id"}, "text"])
    monkeypatch.setattr(emby.SERVER, "request", lambda path, **kw: [{"Id": J3, "Name": "Niccolò Rossi", "Policy": {"IsAdministrator": True}}])

    def silo_request(path, params=None, **kw):
        if path == "/admin/users":
            return {"items": [{"id": "u7", "username": "paolo", "email": "p@mail.example", "enabled": True}, {"id": "u8", "username": "off", "enabled": False}]}
        assert path == "/admin/users/u7/profiles"
        return {"items": [{"id": "p1", "name": "Paolo", "is_primary": True}, {"id": "p2", "name": "Kids"}]}
    monkeypatch.setattr(silo.SERVER, "request", silo_request)
    return seen


def _people(client):
    return {p["id"]: p for p in client.get("/api/users/server-people").json["people"]}


def test_everybody_on_the_servers_is_listed(client, servers):
    r = client.get("/api/users/server-people")
    p = {x["id"]: x for x in r.json["people"]}
    assert set(p) == {"plex:1001", "plex:1003", "jellyfin:" + J1, "emby:" + J3, "silo:u7/p1", "silo:u7/p2"}
    assert servers == ["https://plex.tv/api/users"] and r.json["notes"] == []
    assert "mail.example" not in r.get_data(as_text=True)                                   # no email leaves the server
    assert "Home" in p["plex:1003"]["note"] and "Admin" in p["emby:" + J3]["note"] and p["silo:u7/p2"]["note"] == "Profile of paolo"
    assert p["emby:" + J3]["username"] == "niccolo.rossi" and all(auth.USERNAME_RE.fullmatch(x["username"]) for x in p.values())


def test_one_server_that_fails_never_hides_the_others(client, servers, monkeypatch):
    def down(*a, **kw):
        raise OSError("down")
    monkeypatch.setattr(jellyfin.SERVER, "request", down)
    monkeypatch.setattr(plex, "tv_people", down)
    monkeypatch.setattr(plex, "_request", lambda path, **kw: {"Account": [{"id": 1, "name": "Owner"}, {"id": 0, "name": ""}, {"id": 1001, "name": "Alex"}]})
    j = client.get("/api/users/server-people").json
    assert {p["id"] for p in j["people"]} == {"plex:1001", "emby:" + J3, "silo:u7/p1", "silo:u7/p2"}
    assert {n["server"]: bool(n.get("bad")) for n in j["notes"]} == {"plex": False, "jellyfin": True}


@pytest.mark.parametrize("raw", ["<html/>", "not xml", '<!DOCTYPE a [<!ENTITY b "c">]><MediaContainer>&b;</MediaContainer>', json.dumps({"a": 1})])
def test_what_plex_tv_should_not_answer(servers, monkeypatch, raw):
    monkeypatch.setattr(plex, "_urlopen", lambda req, **kw: Answer(raw))
    with pytest.raises(ValueError):
        plex.tv_people(MACHINE)


def test_the_import_makes_normal_users_with_their_accounts(client, servers):
    _people(client)
    body = {"people": [{"accounts": ["plex:1001", "jellyfin:" + J1], "username": "alex", "role": "admin"}, {"accounts": ["silo:u7/p1"], "username": "no"},
                       {"accounts": ["emby:" + J3], "username": "nico"}], "password": OWNER_PW}
    r = post(client, "/api/users/server-import", body).json["results"]
    assert [x["ok"] for x in r] == [True, False, True]                                       # a bad one never stops the others
    users = {u["username"]: u for u in client.get("/api/users").json["users"]}
    assert users["alex"]["role"] == users["nico"]["role"] == "user" and "no" not in users
    own = history.owners()
    assert own["plex:1001"] == own["jellyfin:" + J1] == "alex" and own["emby:" + J3] == "nico"
    assert history._labels()["jellyfin:" + J1] == ("Alex", "Jellyfin")
    g, link = new_client(client), r[0]["links"]["home"]
    assert post(g, "/api/auth/invite", {"token": link.rsplit("/", 1)[1], "password": "Alex-pass-1!"}).json["ok"]
    assert login(g, "alex", "Alex-pass-1!").json["ok"]
    assert _people(client)["plex:1001"]["user"] == "alex"
    # the same account again, for somebody else: refused
    r = post(client, "/api/users/server-import", {"people": [{"accounts": ["plex:1001"], "username": "thief"}], "password": OWNER_PW}).json["results"]
    assert not r[0]["ok"] and "alex" in r[0]["msg"]


def test_an_account_goes_to_a_user_only_when_told(client, servers):
    post(client, "/api/users", {"username": "Alex", "password": "Alex-pass-1!", "role": "user"})
    _people(client)
    r = post(client, "/api/users/server-import", {"people": [{"accounts": ["plex:1001"], "username": "alex"}], "password": OWNER_PW}).json["results"]
    assert not r[0]["ok"] and "plex:1001" not in history.owners()                            # the same name is not the same person
    r = post(client, "/api/users/server-import", {"people": [{"accounts": ["plex:1001"], "link_to": "alex"}], "password": OWNER_PW}).json["results"]
    assert r[0]["ok"] and r[0]["linked"] and "links" not in r[0] and history.owners()["plex:1001"] == "Alex"


def test_a_new_user_with_an_old_name_gets_nothing(client, servers):
    _people(client)
    post(client, "/api/users/server-import", {"people": [{"accounts": ["plex:1001"], "username": "alex"}], "password": OWNER_PW})
    assert post(client, "/api/users/delete", {"username": "alex", "password": OWNER_PW}).json["ok"]
    post(client, "/api/users", {"username": "alex", "password": "Other-pass-1!", "role": "user"})
    assert "plex:1001" not in history.owners()


def test_what_is_not_an_import_is_refused(client, servers):
    good = [{"accounts": ["plex:1001"], "username": "alex"}]
    assert post(client, "/api/users/server-import", {"people": good, "password": OWNER_PW}).status_code == 409         # nothing was read yet
    _people(client)
    for bad in (None, [], "x", [1], [{"accounts": []}], [{"accounts": [1]}], [{"accounts": ["a", "a"]}], good * 2, [{"accounts": [str(n)]} for n in range(51)]):
        assert post(client, "/api/users/server-import", {"people": bad, "password": OWNER_PW}).status_code == 400, bad
    r = post(client, "/api/users/server-import", {"people": [{"accounts": ["plex:9999"], "username": "ghost"}], "password": OWNER_PW}).json["results"]
    assert not r[0]["ok"] and not auth.get_user("ghost")                                     # only who was in the list
    srvpeople._kept["owner"]["at"] = time.time() - srvpeople.KEEP - 1
    assert post(client, "/api/users/server-import", {"people": good, "password": OWNER_PW}).status_code == 409


def test_no_password_to_import_but_still_for_delete_admins_and_roles(client, servers):
    """0.9.7, the maintainer's choice: an import only makes normal users, whatever is sent; the three below keep the password."""
    _people(client)
    r = post(client, "/api/users/server-import", {"people": [{"accounts": ["plex:1001"], "username": "alex", "role": "admin"}], "role": "admin"}).json["results"]
    assert r[0]["ok"] and auth.get_user("alex")["role"] == "user"
    assert post(client, "/api/users/delete", {"username": "alex"}).status_code == 403
    assert post(client, "/api/users/role", {"username": "alex", "role": "admin"}).status_code == 403
    assert not post(client, "/api/users", {"username": "boss", "password": "Boss-pass-12!", "role": "admin"}).json["ok"]
    assert auth.get_user("alex")["role"] == "user" and not auth.get_user("boss")


def test_the_import_is_for_admins(client, servers):
    post(client, "/api/users", {"username": "guest", "password": "Guest-pass-1!", "role": "user"})
    g, a = new_client(client), new_client(client)
    login(g, "guest", "Guest-pass-1!")
    body = {"people": [{"accounts": ["plex:1001"], "username": "alex"}], "password": "Guest-pass-1!"}
    assert g.get("/api/users/server-people").status_code == 403 and post(g, "/api/users/server-import", body).status_code == 403
    assert a.get("/api/users/server-people").status_code == 401 and post(a, "/api/users/server-import", body).status_code in (401, 403)


def test_an_imported_account_can_be_taken_back(client, servers):
    _people(client)
    post(client, "/api/users/server-import", {"people": [{"accounts": ["plex:1001"], "username": "alex"}], "password": OWNER_PW})
    assert not auth.get_user("alex").get("tautulli_user")                                    # no Tautulli here: nothing to link
    history.remove_account("alex", "plex:1001", "owner")
    assert "plex:1001" not in history.owners()


@pytest.mark.parametrize("src, person, field", [("tautulli", {"id": "1001", "name": "Alex"}, "tautulli_user"),
                                                ("tracearr", {"id": "11111111-1111-4111-8111-111111111111", "name": "Alex", "plex": "1001"}, "tracearr_user")])
def test_a_plex_person_known_to_the_history_source_is_linked_there(client, servers, monkeypatch, src, person, field):
    from reviewarr import settings, tautulli
    real = settings.load_settings
    monkeypatch.setattr(tautulli, "history_source", lambda: src)
    monkeypatch.setattr(settings, "load_settings", lambda: dict(real(), **{src: dict(real()[src], users=[person])}))
    _people(client)
    post(client, "/api/users/server-import", {"people": [{"accounts": ["plex:1001"], "username": "alex"}], "password": OWNER_PW})
    assert auth.get_user("alex")[field] == person["id"]
