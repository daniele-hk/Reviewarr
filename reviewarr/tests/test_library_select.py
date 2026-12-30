"""0.9.5 Library › Select: one change on many titles. Only the user's own data changes, only titles they can see count,
what reaches the servers goes a few at a time, and the admin changes stay with admins."""
import csv
import io

import pytest

from conftest import post
from reviewarr import care, library, manual, routes_library, watchlists, watchmark
from reviewarr.db import db
from reviewarr.library import lib
from test_v062 import _guest

BULK, SERVERS, ADMIN, EXPORT = "/api/library/bulk", "/api/library/bulk/servers", "/api/library/bulk/admin", "/api/library/export"


def _movies(c):
    return c.get("/api/library?cat=movie").json["items"]


def _keys(c):
    return [i["key"] for i in _movies(c)]


@pytest.mark.parametrize("path", [BULK, SERVERS, ADMIN, EXPORT])
def test_signed_out_is_refused(anon, path):
    anon.csrf = anon.get("/api/auth/status").json["csrf"]
    assert post(anon, path, {"keys": ["x"], "action": "seen"}).status_code == 401


def test_admin_changes_are_refused_to_users(client):
    keys, g = _keys(client), _guest(client)
    for change in ({"action": "kind", "anime": True}, {"action": "spare"}):
        assert post(g, ADMIN, dict(change, keys=keys)).status_code == 403
    assert _keys(client) == keys


@pytest.mark.parametrize("path,change", [(BULK, {"action": "delete"}), (BULK, {"action": "tags", "add": "x"}), (BULK, {"action": "follow"}),
                                         (BULK, {"action": "tags", "add": ["<b>"]}), (SERVERS, {"action": "watched"}),
                                         (SERVERS, {"action": "watched", "on": "yes"}), (ADMIN, {"action": "kind", "anime": 1})])
def test_wrong_requests(client, path, change):
    assert post(client, path, dict(change, keys=_keys(client))).status_code == 400


@pytest.mark.parametrize("keys", [None, "abc", [], [1, None, {}], ["../x", "nope"]])
def test_no_title_of_theirs(client, keys):
    assert post(client, BULK, {"action": "seen", "keys": keys}).status_code == 400
    assert post(client, EXPORT, {"keys": keys}).status_code == 400


def test_tags_are_only_the_users_own(client):
    keys, g = _keys(client), _guest(client)
    r = post(client, BULK, {"action": "tags", "keys": keys + ["nope"], "add": ["rewatch", "Rewatch", "4K"]}).json
    assert r["changed"] == len(keys)
    assert all(sorted(i["tags"]) == ["4K", "rewatch"] for i in _movies(client))
    assert all(i["tags"] == [] for i in _movies(g))
    post(g, BULK, {"action": "tags", "keys": keys, "remove": ["rewatch"]})
    assert all("rewatch" in i["tags"] for i in _movies(client))
    assert post(client, BULK, {"action": "tags", "keys": keys[:1], "remove": ["REWATCH"]}).json["changed"] == 1
    many = post(client, BULK, {"action": "tags", "keys": keys, "add": ["t%d" % n for n in range(20)]}).json
    assert many["changed"] == 0 and many["skipped"] == len(keys)   # over 20: left as they were


def test_new_marks_go_for_the_picked_titles_only(client):
    keys = _keys(client)[:2]
    old = {k: lib["items"][k].get("new_at") for k in keys}
    try:
        for k in keys:
            lib["items"][k]["new_at"] = "2999-01-01T00:00:00+00:00"
        library._marks["hit"] = (None, None)   # changed by hand, not by a scan
        assert post(client, BULK, {"action": "seen", "keys": keys[:1]}).json["changed"] == 1
        new = {k for k in keys if k in routes_library.new_keys("owner")[0]}
        assert keys[1] in new
    finally:
        for k, v in old.items():
            lib["items"][k]["new_at"] = v


def test_follow_and_stop(client):
    keys = _keys(client)
    a = post(client, BULK, {"action": "follow", "on": True, "keys": keys}).json
    assert a["ok"] and a["changed"] + a["skipped"] == len(keys)
    assert post(client, BULK, {"action": "follow", "on": True, "keys": keys}).json["changed"] == 0
    assert post(client, BULK, {"action": "follow", "on": False, "keys": keys}).json["changed"] == a["changed"]
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM follows").fetchone()[0] == 0


def test_watched_uses_the_users_own_link_and_leaves_the_same_alone(client, monkeypatch):
    calls = []
    monkeypatch.setattr(watchmark, "mark", lambda who, i, on: calls.append((who, i["key"], on)) or [{"server": "plex", "name": "Plex", "ok": True, "msg": ""}])
    ms = _movies(client)
    todo = [i["key"] for i in ms if i["status"] != "watched"][:10]
    seen = [i["key"] for i in ms if i["status"] == "watched"]
    assert todo and seen
    r = post(client, SERVERS, {"action": "watched", "on": True, "keys": todo}).json
    assert r["done"] == len(todo) == r["changed"] and calls == [("owner", k, True) for k in todo]
    calls.clear()
    r = post(client, SERVERS, {"action": "watched", "on": True, "keys": seen[:10]}).json
    assert r["same"] == len(seen[:10]) and not calls   # a second mark would count as another viewing


def test_a_few_titles_at_a_time(client, monkeypatch):
    monkeypatch.setattr(watchlists, "set_on", lambda who, i, on: [{"server": "plex", "name": "Plex", "ok": False, "msg": "refused"}])
    k = _keys(client)[0]
    r = post(client, SERVERS, {"action": "watchlist", "on": True, "keys": [k] * 50}).json
    assert r["done"] == routes_library.SERVER_MAX and r["changed"] == 0 and r["why"] == ["Plex: refused"]
    clock = iter([0] + [routes_library.SERVER_TIME + 1] * 99)
    monkeypatch.setattr(routes_library.time, "monotonic", lambda: next(clock))
    assert post(client, SERVERS, {"action": "watchlist", "on": True, "keys": [k] * 5}).json["done"] == 1


def test_no_linked_server_says_so(client):
    k = next(i["key"] for i in _movies(client) if i["status"] != "watched")
    r = post(client, SERVERS, {"action": "watched", "on": True, "keys": [k]}).json
    assert r["ok"] and r["changed"] == 0 and r["skipped"] == 1 and r["why"]


def test_move_to_anime_and_back(client):
    keys = _keys(client)[:2]
    try:
        assert post(client, ADMIN, {"action": "kind", "anime": True, "keys": keys}).json["changed"] == 2
        assert set(keys) <= {i["key"] for i in client.get("/api/library?cat=anime").json["items"]}
    finally:
        assert post(client, ADMIN, {"action": "kind", "anime": False, "keys": keys}).json["changed"] == 2
    assert set(keys) <= set(_keys(client))


def test_library_care_only_for_the_titles_it_looks_after(client, monkeypatch):
    keys, plans = _keys(client)[:3], []
    monkeypatch.setattr(care, "entities", lambda: [{"ref": "r1", "key": keys[0]}, {"ref": "a2", "key": "other"}])
    monkeypatch.setattr(care, "_drop_plan", lambda ref: None)
    monkeypatch.setattr(care, "_put_plan", lambda ref, **kw: plans.append((ref, kw["mode"])))
    r = post(client, ADMIN, {"action": "spare", "keys": keys}).json
    assert r["changed"] == 1 and r["skipped"] == 2 and plans == [("r1", "spare")]
    monkeypatch.setattr(care, "entities", lambda: None)
    assert post(client, ADMIN, {"action": "spare", "keys": keys}).status_code == 502


def test_the_list_as_csv_never_runs_as_a_formula(client):
    keys = _keys(client)
    i = lib["items"][keys[0]]
    old = i["title"]
    try:
        i["title"] = "=HYPERLINK(1)"
        r = post(client, EXPORT, {"keys": keys})
        rows = list(csv.reader(io.StringIO(r.get_data(as_text=True).lstrip("\ufeff"))))
    finally:
        i["title"] = old
    assert r.mimetype == "text/csv" and len(rows) == len(keys) + 1 and rows[0][:3] == ["Title", "Year", "Type"]
    assert rows[1][0] == "'=HYPERLINK(1)" and all(len(x) == len(rows[0]) for x in rows)


def test_a_title_another_user_added_by_hand_is_not_found(client, monkeypatch):
    key, g = "man:owner:1", _guest(client)
    asked = []
    monkeypatch.setattr(manual, "get", lambda who, k: asked.append(who) or (dict(lib["items"]["101"], key=key, ref="m1", manual=True) if who == "owner" and k == key else None))
    assert post(g, BULK, {"action": "tags", "add": ["x"], "keys": [key]}).status_code == 400 and asked[-1] == "guest"
    assert post(client, BULK, {"action": "tags", "add": ["x"], "keys": [key]}).json["changed"] == 1
    r = post(client, SERVERS, {"action": "watched", "on": True, "keys": [key]}).json
    assert r["skipped"] == 1 and "by hand" in r["why"][0]
