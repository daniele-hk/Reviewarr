"""0.8.13 (hardening), logic:
- an unused invite ends when the password is set another way (own change, temporary password, command line);
- Library care deletes a planned title on its day only if its plan or an active rule still asks for it;
- an admin's list no longer approves a waiting request for a title Library care removed before (an admin decides),
  and adds a series to Sonarr by title only when the search gives one series."""
from datetime import date

import pytest

from conftest import OWNER, OWNER_PW, login, new_client, post
from reviewarr import arr, auth, care, invites, logs, reqs
from reviewarr.db import db
from test_v089_care import _link, _request, _setup, world  # noqa: F401  (fixture)

PW, NEW = "Passw0rd!x", "N3w-Passw0rd!x"


def _bob(client):
    assert post(client, "/api/users", {"username": "bob", "password": PW, "role": "user"}).json["ok"]
    return invites.create("bob", OWNER)


def _invite_works(client, token):
    return post(new_client(client), "/api/auth/invite", {"token": token, "password": "Evil-Passw0rd!1"}).status_code == 200


# ---------------------------------------------------------------- invites
def _cancelled():
    return len(logs.query(cat="security", q="Unused invite of bob cancelled"))


def test_changing_ones_password_ends_an_unused_invite(client):
    token = _bob(client)
    before = _cancelled()
    b = new_client(client)
    login(b, "bob", PW)
    assert post(b, "/api/users/password", {"current": PW, "new": NEW}).json["ok"]
    assert invites.who(token) is None and not _invite_works(client, token)
    assert _cancelled() == before + 1
    o = new_client(client)
    assert login(o, "bob", NEW).json["ok"]   # the password bob chose is still the one


def test_a_temporary_password_ends_an_unused_invite(client):
    token = _bob(client)
    r = post(client, "/api/users/set-password", {"username": "bob", "password": OWNER_PW})
    assert r.json["ok"]
    assert invites.who(token) is None and not _invite_works(client, token)


def test_a_reset_from_the_command_line_ends_an_unused_invite(client):
    token = _bob(client)
    before = _cancelled()
    assert auth.cli_reset_password("bob")
    assert invites.who(token) is None
    assert _cancelled() == before + 1


def test_no_invite_no_event_and_an_untouched_invite_still_works(client):
    _bob(client)
    invites.forget("bob")
    before = len(logs.query(cat="security", q="Unused invite of bob"))
    b = new_client(client)
    login(b, "bob", PW)
    assert post(b, "/api/users/password", {"current": PW, "new": NEW}).json["ok"]
    assert len(logs.query(cat="security", q="Unused invite of bob")) == before
    token = invites.create("bob", OWNER)   # a new invite, no password set since: it works as before
    assert _invite_works(client, token)


# ---------------------------------------------------------------- Library care: the rule is asked again on the day
def _planned_by_rule(client, world):  # noqa: F811
    post(client, "/api/users", {"username": "guest", "password": PW, "role": "user"})
    _link("guest")
    world["overlay"]["guest"] = {}
    _setup(client)
    assert post(client, "/api/care/rules", {"rule": {"id": 1, "days": 10, "state": "on"}}).json["ok"]
    ref = _request("guest", 11, "101", arrived_days=30)
    assert care.run()["planned"] == 1
    care._put_plan(ref, due=date.today().isoformat())
    return ref


def test_a_title_whose_rule_was_turned_off_is_not_deleted_on_its_day(client, world):  # noqa: F811
    ref = _planned_by_rule(client, world)
    logged = len(logs.query(q="no rule asks for it any more"))
    assert post(client, "/api/care/rules", {"rule": {"id": 1, "days": 10, "state": "off"}}).json["ok"]
    res = care.run()
    assert not world["deleted"] and res["deleted"] == 0 and res["dropped"] == 1
    assert care.plans()[ref]["due"] == "" and care.plans()[ref]["why"] == ""
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM notices WHERE owner = ? AND title LIKE 'Library care kept%'", (OWNER,)).fetchone()[0] == 1
    assert len(logs.query(q="no rule asks for it any more")) == logged + 1


def test_a_title_whose_rule_changed_is_not_deleted_on_its_day(client, world):  # noqa: F811
    ref = _planned_by_rule(client, world)
    assert post(client, "/api/care/rules", {"rule": {"id": 1, "days": 60, "state": "on"}}).json["ok"]   # 30 days old: no longer
    assert care.run()["dropped"] == 1 and not world["deleted"] and care.plans()[ref]["due"] == ""


def test_preview_drops_nothing_and_a_rule_still_on_deletes(client, world):  # noqa: F811
    ref = _planned_by_rule(client, world)
    assert post(client, "/api/care/rules", {"rule": {"id": 1, "days": 10, "state": "off"}}).json["ok"]
    assert care.run(preview=True)["dropped"] == 1 and care.plans()[ref]["due"] == date.today().isoformat()
    assert post(client, "/api/care/rules", {"rule": {"id": 1, "days": 10, "state": "on"}}).json["ok"]
    res = care.run()
    assert res["dropped"] == 0 and world["deleted"] == [1]


# ---------------------------------------------------------------- an admin's list
@pytest.fixture
def direct(monkeypatch):
    st = {"approved": [], "added": [], "lookup": [], "gone": None, "active": None, "app": ("radarr", 11)}
    monkeypatch.setattr(arr, "configured", lambda app: True)
    monkeypatch.setattr(reqs, "_arr_id", lambda item, kind: st["app"])
    monkeypatch.setattr(reqs, "in_arr", lambda app, arr_id: False)
    monkeypatch.setattr(reqs, "_blocked", lambda kind, ext_id: False)
    monkeypatch.setattr(reqs, "active_for", lambda kind, ext_id: st["active"])
    monkeypatch.setattr(reqs, "approve", lambda by, rid, prof=None, root=None, **kw: st["approved"].append(rid))
    monkeypatch.setattr(care, "removed_before", lambda kind, ext_id: st["gone"])
    monkeypatch.setattr(care, "note_added", lambda *a, **k: None)
    monkeypatch.setattr(arr, "lookup", lambda app, term: list(st["lookup"]))
    monkeypatch.setattr(arr, "radarr_add", lambda *a, **k: st["added"].append(("radarr", a[0])))
    monkeypatch.setattr(arr, "sonarr_add", lambda *a, **k: st["added"].append(("sonarr", a[0])))
    return st


MOVIE = {"external": True, "level": "movie", "key": "tmdb:movie:11", "tmdb": 11, "title": "Dune", "year": "2021"}
SHOW = {"external": True, "level": "show", "key": "tmdb:tv:500", "tmdb": 500, "title": "The Office", "year": "2005"}


def test_a_list_leaves_a_removed_title_to_an_admin(client, direct):
    direct["active"] = {"id": 7, "state": "pending"}
    direct["gone"] = {"at": "2026-11-01T10:00:00", "why": "rule: Never started"}
    assert reqs.add_direct(OWNER, MOVIE, {}) is False and direct["approved"] == []
    direct["gone"] = None
    assert reqs.add_direct(OWNER, MOVIE, {}) is True and direct["approved"] == [7]   # never removed: approved as before


def test_a_list_adds_a_series_only_when_the_search_is_one_series(client, direct):
    direct["app"] = ("sonarr", 0)
    direct["lookup"] = [{"id": 1, "title": "The Office", "year": 2005}, {"id": 2, "title": "The Office (US)", "year": 2005},
                        {"id": 3, "title": "The Office", "year": 2001}]
    assert reqs.add_direct(OWNER, SHOW, {}) is True and direct["added"] == [("sonarr", 1)]   # the one with that very title
    direct["added"].clear()
    logged = len(logs.query(q="not added to Sonarr"))
    direct["lookup"] = [{"id": 1, "title": "The Office", "year": 2005}, {"id": 4, "title": "the office", "year": 2005}]
    assert reqs.add_direct(OWNER, SHOW, {}) is False and direct["added"] == []                # two: not the first one
    assert len(logs.query(q="not added to Sonarr")) == logged + 1
    direct["lookup"] = [{"id": 5, "title": "The Office (US)", "year": 2005}, {"id": 6, "title": "Office Space", "year": 2005}]
    assert reqs.add_direct(OWNER, SHOW, {}) is False and direct["added"] == []                # none with that title
    direct["lookup"] = [{"id": 8, "title": "The Office", "year": 2005}]
    assert reqs.add_direct(OWNER, SHOW, {}) is True and direct["added"] == [("sonarr", 8)]   # one: as before
