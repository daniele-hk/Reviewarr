"""0.8.3: Erase all notes of a title; Review on asks "Posted?" (frontend wiring); the season crumb says Seasons."""
from pathlib import Path

from conftest import new_client, login, post

STATIC = Path(__file__).resolve().parents[1] / "src" / "static"


def _read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def _guest(client, name="guest3", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


def _note(c, body, key="101"):
    return post(c, "/api/notes", {"key": key, "body": body}).json


def test_clear_erases_only_this_title(client):
    ref = client.get("/api/item?key=101").json["ref"]
    _note(client, "one")
    _note(client, "two")
    other = client.get("/api/item?key=102").json["ref"]
    _note(client, "elsewhere", key="102")
    r = post(client, "/api/notes/clear", {"ref": ref}).json
    assert r["ok"] and r["erased"] == 2
    assert client.get("/api/item?key=101").json["notes"] == []
    assert [n["body"] for n in client.get("/api/item?key=102").json["notes"]] == ["elsewhere"]
    assert post(client, "/api/notes/clear", {"ref": ref}).json["erased"] == 0
    assert other


def test_clear_bad_input(client):
    for bad in ("", "   ", None, 5, ["x"], {"a": 1}):
        assert post(client, "/api/notes/clear", {"ref": bad}).status_code == 404


def test_clear_never_touches_another_user(client):
    ref = client.get("/api/item?key=101").json["ref"]
    _note(client, "admin's")
    g = _guest(client)
    assert post(g, "/api/notes/clear", {"ref": ref}).json["erased"] == 0
    assert [n["body"] for n in client.get("/api/item?key=101").json["notes"]] == ["admin's"]


def test_clear_anonymous_and_csrf(client):
    a = new_client(client)
    assert a.post("/api/notes/clear", json={"ref": "x"}, headers={"X-CSRF-Token": a.csrf}).status_code == 401
    assert client.post("/api/notes/clear", json={"ref": "x"}).status_code in (400, 403)


def test_review_on_wiring():
    html, tb, rv, app = _read("index.html"), _read("titlebuttons.js"), _read("reviewon.js"), _read("app.js")
    assert html.index("/static/titlebuttons.js") < html.index("/static/reviewon.js") < html.index("/static/app.js")
    assert "data-rv=" in tb and "Review on Plex" not in tb.split("function serverSplit")[1]   # the plain server button asks nothing
    assert "sessionStorage" in rv and "30 * 60 * 1000" in rv and "/api/reviews/posted" in rv
    assert "localStorage" not in rv
    assert 'id="rvask"' in app and "rvMaybeAsk()" in app


def test_season_crumb_says_seasons():
    app = _read("app.js")
    assert 'title="All the seasons">Seasons</a>' in app
