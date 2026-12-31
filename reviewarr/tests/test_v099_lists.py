"""0.9.9: a list open on two devices never loses what the other one added, and Home does not wait for other sites."""
import time

import pytest

from conftest import login, new_client, post
from reviewarr import arr, libfilters
from reviewarr.library import lib


def _ref():
    return next(i["ref"] for i in lib["items"].values() if i["level"] == "movie")


def _user(client, name="zoe", pw="Zoe-Passw0rd!"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    c = new_client(client)
    login(c, name, pw)
    return c


def _f(fid, name):
    return {"id": fid, "name": name, "show": ["movie"], "root": {"op": "and", "items": [{"f": "year", "o": "gte", "v": 2000}]}}


def test_tags_one_at_a_time(client):
    ref = _ref()
    post(client, "/api/tags", {"ref": ref, "add": ["from phone"]})
    assert post(client, "/api/tags", {"ref": ref, "add": ["From PC", "FROM PHONE"]}).json["tags"] == ["From PC", "from phone"]
    assert post(client, "/api/tags", {"ref": ref, "remove": ["from pc"]}).json["tags"] == ["from phone"]
    assert post(client, "/api/tags", {"ref": ref, "add": ["<b>"]}).status_code == 400
    assert post(client, "/api/tags", {"ref": ref, "add": "x"}).status_code == 400
    assert post(client, "/api/tags", {"ref": ref, "add": ["t%d" % n for n in range(20)]}).status_code == 400   # 21 in all
    assert post(client, "/api/tags", {"ref": "imdb:tt0", "add": ["x"]}).status_code == 404
    assert [t["tag"] for t in client.get("/api/tags").json["tags"]] == ["from phone"]


def test_filters_one_at_a_time(client):
    post(client, "/api/me/prefs", {"filter": _f("faaa1111", "Phone")})
    assert [f["name"] for f in post(client, "/api/me/prefs", {"filter": _f("fbbb2222", "PC")}).json["filters"]] == ["Phone", "PC"]
    assert [f["name"] for f in post(client, "/api/me/prefs", {"filter": _f("faaa1111", "Renamed")}).json["filters"]] == ["Renamed", "PC"]
    assert post(client, "/api/me/prefs", {"filter": _f("nope", "x")}).status_code == 400
    assert post(client, "/api/me/prefs", {"filter": ["x"]}).status_code == 400
    assert [f["name"] for f in post(client, "/api/me/prefs", {"filter_gone": "faaa1111"}).json["filters"]] == ["PC"]
    for n in range(libfilters.MAX_FILTERS - 1):
        assert post(client, "/api/me/prefs", {"filter": _f("fcc%05x" % n, "n%d" % n)}).status_code == 200
    r = post(client, "/api/me/prefs", {"filter": _f("fddd3333", "one more")})
    assert r.status_code == 400 and len(client.get("/api/me/prefs").json["filters"]) == libfilters.MAX_FILTERS


def test_newer_instructions_are_not_replaced(client):
    first = client.get("/api/me/assistant").json["prefs"]["instructions"]
    assert post(client, "/api/me/assistant", {"instructions": "Phone", "seen": first}).status_code == 200
    r = post(client, "/api/me/assistant", {"instructions": "Old page", "seen": first, "label": "L"})
    assert r.status_code == 409 and r.json["need"] == "newer" and r.json["instructions"] == "Phone"
    p = client.get("/api/me/assistant").json["prefs"]
    assert p["instructions"] == "Phone" and p["label"] != "L"   # nothing of a refused save is kept
    assert post(client, "/api/me/assistant", {"instructions": "Phone\r\n", "seen": first}).status_code == 200   # the same words
    assert post(client, "/api/me/assistant", {"instructions": "PC", "seen": "Phone"}).json["prefs"]["instructions"] == "PC"
    assert post(client, "/api/me/assistant", {"label": "Only this"}).json["prefs"]["instructions"] == "PC"


def test_what_one_user_changes_is_only_theirs(client):
    zoe, ref = _user(client), _ref()
    post(client, "/api/tags", {"ref": ref, "add": ["mine"]})
    post(client, "/api/me/prefs", {"filter": _f("faaa1111", "Mine")})
    post(client, "/api/me/assistant", {"instructions": "Secret of the admin"})
    assert post(zoe, "/api/tags", {"ref": ref, "remove": ["mine"]}).json["tags"] == []
    assert post(zoe, "/api/me/prefs", {"filter_gone": "faaa1111"}).json["filters"] == []
    r = post(zoe, "/api/me/assistant", {"instructions": "x", "seen": "y"})
    assert r.status_code == 409 and "Secret" not in r.get_data(as_text=True)
    assert client.get("/api/tags").json["tags"][0]["tag"] == "mine" and client.get("/api/me/prefs").json["filters"]


@pytest.fixture()
def slow_radarr(monkeypatch):
    asked = []

    def ask(app, start, end):
        from reviewarr import netguard
        netguard.waits()   # what open_url does first
        asked.append(app)
        time.sleep(.6)
        from datetime import date
        return [{"title": "Late film", "tmdbId": 5, "digitalRelease": date.today().isoformat() + "T12:00:00Z"}] if app == "radarr" else []
    arr.forget()
    monkeypatch.setattr(arr, "configured", lambda app: True)
    monkeypatch.setattr(arr, "_ask", ask)
    yield asked
    arr.forget()


def test_home_does_not_wait_for_radarr(client, slow_radarr):
    j = client.get("/api/home").json
    assert slow_radarr == [] and j["coming_later"] is True and j["coming"] == [] and j["queue_n"] is not None
    late = client.get("/api/home/coming").json
    assert [e["title"] for e in late["coming"]] == ["Late film"] and sorted(slow_radarr) == ["radarr", "sonarr"]
    j = client.get("/api/home").json   # kept now: shown at once
    assert j["coming_later"] is False and [e["title"] for e in j["coming"]] == ["Late film"] and len(slow_radarr) == 2


def test_coming_needs_a_sign_in(anon):
    assert anon.get("/api/home/coming").status_code == 401
    assert post(anon, "/api/tags", {"ref": "x", "add": ["a"]}).status_code in (401, 403)
