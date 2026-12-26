"""0.9.7: the import of people from start to end over real HTTP, against stand-in servers that answer in the format of the
real ones (fakeservers.py). Only plex.tv is turned to its stand-in, here and never in the app; every request still goes
through util.urlopen and netguard."""
import time
import urllib.request
from contextlib import closing

import pytest

import fakeservers as F
from conftest import OWNER_PW, login, new_client, post
from reviewarr import auth, history, plex, silo, srvpeople, util


@pytest.fixture()
def house(client, monkeypatch):
    srvpeople._kept.clear()
    h = F.household()
    real = plex._urlopen

    def to_stand_in(req, timeout=20, **kw):
        if req.full_url == "https://plex.tv/api/users":
            req = urllib.request.Request(h["plex_tv"].url + "/api/users", headers=dict(req.header_items()))
            kw["extra_origin"] = ("127.0.0.1", h["plex_tv"].port)
        return real(req, timeout=timeout, **kw)
    monkeypatch.setattr(plex, "_urlopen", to_stand_in)
    monkeypatch.setattr(silo, "_pace", lambda: None)
    monkeypatch.setattr(silo, "_sleep", lambda s: None)
    r = post(client, "/api/settings/integrations", {
        "values": {k + "_url": h[k].url for k in ("plex", "jellyfin", "emby", "silo")}, "password": OWNER_PW,
        "secrets": {"plex_token": F.KEYS["plex"], "jellyfin_key": F.KEYS["jellyfin"], "emby_key": F.KEYS["emby"], "silo_key": F.KEYS["silo"]}})
    assert r.json["ok"]
    util.forget_origins()
    yield h
    for s in h.values():
        s.close()
    util.forget_origins()


def _read(client):
    auth._uses.clear()
    j = client.get("/api/users/server-people").json
    return {p["id"]: p for p in j["people"]}, {n["server"]: n for n in j["notes"]}


def _import(client, people):
    return post(client, "/api/users/server-import", {"people": people, "password": OWNER_PW}).json["results"]


def test_nobody_is_asked_when_no_server_is_set_up(client):
    assert client.get("/api/users/server-people").json == {"ok": True, "people": [], "servers": [], "notes": []}


def test_who_is_listed_and_who_is_not(client, house):
    r = client.get("/api/users/server-people")
    p = {x["id"]: x for x in r.json["people"]}
    assert "mail.example" not in r.get_data(as_text=True)                                # also when an email is the name on the server
    assert p["jellyfin:" + F.uid(10)]["name"] == "luca" and p["plex:2006"]["name"] == "zoe"
    names = {x["name"] for x in p.values()}
    assert not names & {"Old account", "gone", "newborn", "Elsewhere", "Lost share", "owner"} and {"Hidden Hugo", "Дмитрий", "山田太郎", "🦊", F.HTML} <= names
    assert "invite" in p["plex:2003"]["note"] and "Home" in p["plex:2002"]["note"] and "Profile of famiglia" == p["silo:3/p-b"]["note"]
    assert all("If it is you" in p[i]["note"] for i in ("jellyfin:" + F.uid(1), "emby:" + F.uid(21), "silo:1/p-owner"))
    assert all(auth.USERNAME_RE.fullmatch(x["username"]) and len(x["name"]) <= 80 for x in p.values())
    assert [n for n in r.json["notes"]] == [{"server": "silo", "msg": "Silo accounts not listed, because they have no profile yet: newborn"}]
    assert house["jellyfin"].seen == ["/Users"] and house["emby"].seen == ["/emby/Users"] and house["plex_tv"].seen == ["/api/users"]
    assert not any(k in s for h in house.values() for s in h.seen for k in F.KEYS.values())   # no key in an address


def test_from_the_list_to_the_sign_in(client, house):
    _read(client)
    r = _import(client, [{"accounts": ["plex:2001", "jellyfin:" + F.uid(2), "emby:" + F.uid(22)], "username": "marta"},
                         {"accounts": ["silo:2/p-test"], "username": "test"}, {"accounts": ["jellyfin:" + F.uid(9)], "username": "html"}])
    assert [x["ok"] for x in r] == [True] * 3
    guest, token = new_client(client), r[1]["links"]["home"].rsplit("/", 1)[1]
    assert post(guest, "/api/auth/invite", {"token": token, "password": "Test-pass-1!"}).json["ok"]
    assert not post(new_client(client), "/api/auth/invite", {"token": token, "password": "Test-pass-2!"}).json["ok"]
    assert login(guest, "test", "Test-pass-1!").json["ok"] and auth.get_user("test")["role"] == "user"
    assert "silo:2/p-test" in history.ids_of(auth.get_user("test")) and guest.get("/api/users/server-people").status_code == 403
    p, _ = _read(client)
    assert p["silo:2/p-test"]["user"] == "test" and p["emby:" + F.uid(22)]["user"] == "marta" and p["plex:2006"]["user"] == ""
    # a second import: who is in already stays, the others go in
    r = _import(client, [{"accounts": ["silo:2/p-test"], "username": "again"}, {"accounts": ["plex:2006"], "username": "zoe"}])
    assert [x["ok"] for x in r] == [False, True] and not auth.get_user("again")


@pytest.mark.parametrize("kind", ["jellyfin", "emby", "silo", "plex"])
@pytest.mark.parametrize("mode, said", [(401, "refused the token"), (403, "refused the token"), (429, "slow down"), (500, "HTTP 500"), ("html", "unexpected answer"), ("redirect", "HTTP 302")])
def test_a_server_with_a_problem_is_named_and_the_others_are_listed(client, house, kind, mode, said):
    house[kind].mode = mode
    p, notes = _read(client)
    assert notes[kind]["bad"] and said in notes[kind]["msg"] and "secret-detail" not in str(notes)
    assert {i.split(":")[0] for i in p} == {"jellyfin", "emby", "silo", "plex"} - {kind}


@pytest.mark.parametrize("mode", [401, 429, 500, "html"])
def test_without_plex_tv_the_names_of_the_server_are_used(client, house, mode):
    house["plex_tv"].mode = mode
    p, notes = _read(client)
    assert {i for i in p if i.startswith("plex:")} == {"plex:2001", "plex:2009"} and "remembers" in notes["plex"]["msg"]   # the owner (1) and nobody (0) left out


def test_a_server_that_is_off_or_slow_makes_nobody_wait_twice(client, house):
    house["jellyfin"].close()
    for k in ("emby", "plex_tv"):
        house[k].mode, house[k].delay = "slow", 1.5
    house["silo"].people = house["silo"].people[1:2]
    t = time.time()
    p, notes = _read(client)
    assert notes["jellyfin"]["bad"] and "plex:2001" in p and "emby:" + F.uid(22) in p
    assert time.time() - t < 2.9                                                       # together, not one after the other


def test_many_silo_accounts_and_one_that_does_not_answer(client, house):
    s = house["silo"]
    s.people = [{"id": n, "name": "person %d" % n, "profiles": [("p%d" % n, "person %d" % n)]} for n in range(1, 206)]
    s.fail = {"/api/v2/admin/users/7/profiles": 500}
    p, notes = _read(client)
    assert sum(i.startswith("silo:") for i in p) == srvpeople.MAX_SILO - 1 and "silo:7/p7" not in p
    assert "1 of its accounts" in notes["silo"]["msg"] and "first 200" in notes["silo"]["msg"] and "bad" not in notes["silo"]
    assert [x for x in s.seen if "profiles" not in x] == ["/api/v2/admin/users?limit=200", "/api/v2/admin/users?limit=200&cursor=c200"]


def test_silo_that_stops_answering_is_not_asked_for_everybody(client, house):
    s = house["silo"]
    s.people = [{"id": n, "name": "person %d" % n, "profiles": [("p%d" % n, "person %d" % n)]} for n in range(1, 41)]
    s.fail = {"/api/v2/admin/users/%d/profiles" % n: 503 for n in range(4, 41)}
    p, notes = _read(client)
    assert sum(i.startswith("silo:") for i in p) == 3 and "37 of its accounts" in notes["silo"]["msg"] and len(s.seen) == 9


def test_silo_asks_to_slow_down_once(client, house, monkeypatch):
    path, slept = "/api/v2/admin/users/2/profiles", []
    house["silo"].fail = {path: 429}
    monkeypatch.setattr(silo, "_sleep", lambda s: (slept.append(s), house["silo"].fail.clear()))
    p, notes = _read(client)
    assert slept == [1] and "silo:2/p-test" in p and "did not answer" not in notes["silo"]["msg"]


@pytest.mark.parametrize("raw, name", [("a\nb\tc", "a b c"), ("\u202eevil", "evil"), ("@anna", "@anna"), ("x@y.example", "x"), ("DJ @ home", "DJ @ home"), ("  ", ""), ("👩\u200d🚀", "👩\u200d🚀"), (None, "")])
def test_names_on_one_line_and_without_the_email(raw, name):
    assert srvpeople.plain_name(raw) == name


def test_the_old_test_user_deleted_leaves_nothing_in_the_way(client, house):
    """A user "test" with their Silo account and imported plays, deleted: the import makes a new, empty one."""
    from reviewarr.db import db
    from reviewarr.tautulli import hdb
    post(client, "/api/users", {"username": "test", "password": "Test-pass-1!", "role": "user"})
    with db() as c:
        c.execute(history.ACC_DDL)
        c.execute("INSERT INTO history_accounts (account, username) VALUES ('silo:2/p-test', 'test')")
        c.commit()
    with closing(hdb()) as c:
        c.execute("INSERT OR REPLACE INTO plays (row_id, user_id, title, source, imported, dup) VALUES (99000001, 'rv:test', 'Old play', 'builtin', 'tautulli', 0)")
        c.execute("INSERT OR REPLACE INTO plays (row_id, user_id, title, source, imported, dup) VALUES (99000002, 'silo:2/p-test', 'Their play', 'builtin', '', 0)")
        c.commit()
    assert _read(client)[0]["silo:2/p-test"]["user"] == "test"
    assert post(client, "/api/users/delete", {"username": "test", "password": OWNER_PW}).json["ok"]
    assert _read(client)[0]["silo:2/p-test"]["user"] == ""
    assert _import(client, [{"accounts": ["silo:2/p-test"], "username": "test"}])[0]["ok"]
    assert history.ids_of(auth.get_user("test")) == ["silo:2/p-test"]                   # not the plays imported for the old user
    with closing(hdb()) as c:
        assert c.execute("SELECT row_id FROM plays WHERE row_id IN (99000001, 99000002)").fetchall() == [(99000002,)]
        c.execute("DELETE FROM plays WHERE row_id = 99000002")
        c.commit()
