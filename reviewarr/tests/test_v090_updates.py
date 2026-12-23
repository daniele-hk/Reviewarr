"""0.9.0 Settings › System, updates: who may look, what is asked to GitHub, and an answer that is never trusted."""
import io
import json
import urllib.error

import pytest

from conftest import login, new_client, post


@pytest.fixture()
def up(client, monkeypatch):
    import os
    from reviewarr import updates
    from reviewarr.db import db
    asked = []
    answers = {}

    def get(path):
        asked.append(path)
        a = next(v for k, v in answers.items() if path.startswith(k))
        if isinstance(a, Exception):
            raise a
        return a
    monkeypatch.setattr(updates, "_get", get)
    monkeypatch.setattr(updates, "VERSION", "0.9.0")

    def wipe():
        if os.path.exists(updates.PATH):
            os.remove(updates.PATH)
        with db() as c:
            c.execute("DELETE FROM notices WHERE dkey LIKE 'update:%'")
            c.commit()
    wipe()
    updates.asked, updates.answers = asked, answers
    yield updates
    wipe()


def _rel(v, body="## What's new\n\n- **Faster**\n\n## Update\n\ndocker pull", **kw):
    return dict({"tag_name": "v" + v, "name": "Reviewarr " + v, "published_at": "2027-01-01T10:00:00Z", "body": body, "html_url": "https://evil.example/"}, **kw)


def _notices():
    from reviewarr.db import db
    with db() as c:
        return c.execute("SELECT owner, title, body, link FROM notices WHERE dkey LIKE 'update:%'").fetchall()


def test_only_admins(client):
    post(client, "/api/users", {"username": "guest", "password": "Passw0rd!x", "role": "user"})
    guest, anon = new_client(client), new_client(client)
    login(guest, "guest", "Passw0rd!x")
    assert anon.get("/api/system/updates").status_code == 401 and guest.get("/api/system/updates").status_code == 403
    for u in ("/api/system/updates/check", "/api/system/updates/auto"):
        assert post(guest, u, {"on": False}).status_code == 403
        assert post(anon, u, {"on": False}).status_code in (401, 403)
    assert client.get("/api/system/updates").json["check"] is True


def test_a_newer_release_is_told_once_with_links_made_here(client, up):
    up.answers["/releases"] = [_rel("0.9.0"), _rel("0.10.0"), _rel("0.9.1"), _rel("0.8.19"), _rel("2.0.0", draft=True), _rel("3.0.0", prerelease=True), _rel("9.9.9-x"), "junk", None]
    r = post(client, "/api/system/updates/check", {}).json
    assert [x["id"] for x in r["newer"]] == ["0.10.0", "0.9.1"]
    assert r["newer"][0]["notes"] == "- **Faster**"
    assert r["newer"][0]["link"] == "https://github.com/daniele-hk/reviewarr/releases/tag/v0.10.0" and "evil.example" not in json.dumps(r)
    up.check()
    assert [n[1] for n in _notices()] == ["Reviewarr 0.10.0 is available"] and _notices()[0][3].endswith("/releases/tag/v0.10.0")


def test_nothing_newer_tells_nobody(client, up):
    up.answers["/releases"] = [_rel("0.9.0"), _rel("0.8.19")]
    r = post(client, "/api/system/updates/check", {}).json
    assert r["ok"] and r["newer"] == [] and r["at"] and _notices() == []


def test_develop_tells_only_builds_that_passed(client, up, monkeypatch):
    monkeypatch.setattr(up, "CHANNEL", "develop")
    ids = ["a" * 40, "b" * 40, "c" * 40]
    monkeypatch.setattr(up, "COMMIT", "c" * 7)
    commits = [{"sha": s, "commit": {"message": "Change %s\n\nmore" % s[0], "committer": {"date": "2027-01-01T10:00:00Z"}}} for s in ids]
    up.answers.update({"/actions": {"workflow_runs": [{"head_sha": ids[0]}]}, "/commits": commits})
    r = post(client, "/api/system/updates/check", {}).json
    assert [(x["id"], x["name"]) for x in r["newer"]] == [("aaaaaaa", "Change a"), ("bbbbbbb", "Change b")] and r["count"] == 2
    assert r["newer"][0]["link"].endswith("/compare/ccccccc...aaaaaaa")
    up.answers["/actions"] = {"workflow_runs": [{"head_sha": ids[2]}]}
    assert post(client, "/api/system/updates/check", {}).json["newer"] == []
    up.answers["/actions"] = {"workflow_runs": [{"head_sha": "../../evil"}]}   # not a commit: nothing more is asked
    n = len(up.asked)
    assert post(client, "/api/system/updates/check", {}).json["newer"] == [] and len(up.asked) == n + 1


@pytest.mark.parametrize("bad", [urllib.error.HTTPError("u", 404, "x", {}, io.BytesIO()), OSError("secret detail"), {"message": "no"}, "text", [{"tag_name": 5, "body": {}}]])
def test_a_private_project_or_a_broken_answer_breaks_nothing(client, up, bad):
    up.answers["/releases"] = bad
    r = post(client, "/api/system/updates/check", {})
    assert r.status_code == 200 and "secret detail" not in r.text and _notices() == []
    if isinstance(bad, urllib.error.HTTPError):
        assert r.json["msg"] == "The project's releases are not public yet"
    assert client.get("/api/system/updates").json["newer"] == []


def test_once_a_day_and_never_when_turned_off(client, up):
    up.answers["/releases"] = []
    up.tick()
    up.tick()
    assert len(up.asked) == 1
    assert post(client, "/api/system/updates/auto", {"on": False}).json["on"] is False
    import os
    os.remove(up.PATH)
    up.tick()
    assert len(up.asked) == 1
    assert post(client, "/api/system/updates/auto", {"on": True}).json["on"] is True


def test_an_answer_read_by_another_version_is_forgotten(client, up, monkeypatch):
    up.answers["/releases"] = [_rel("0.9.1")]
    up.check()
    assert client.get("/api/system/updates").json["newer"]
    monkeypatch.setattr(up, "VERSION", "0.9.1")
    assert client.get("/api/system/updates").json["newer"] == []


def test_checks_by_hand_are_limited(client, up):
    up.answers["/releases"] = []
    codes = [post(client, "/api/system/updates/check", {}).status_code for _ in range(8)]
    assert codes[-1] == 429


def test_the_notes_of_this_version_come_with_the_app():
    import os
    from reviewarr import VERSION, updates
    when, notes = updates.changelog(VERSION)
    assert when and notes.startswith(("- ", "### "))   # a list, or a list under small titles
    flow = open(os.path.join(os.path.dirname(__file__), "..", "..", ".github", "workflows", "build.yml"), encoding="utf-8").read()
    assert "cp reviewarr/CHANGELOG.md reviewarr/src/reviewarr/CHANGELOG.md" in flow


def test_the_row_updates_is_for_admins():
    from reviewarr import notify
    assert "admin_update" in notify.RULES and "admin_update" in notify.ADMIN_RULES and "admin_update" in notify.DEFAULT_RULES
