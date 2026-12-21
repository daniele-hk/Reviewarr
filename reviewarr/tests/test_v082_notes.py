"""0.8.2 Quick note: private notes on a title, saved as you type, edited and deleted; given to the assistant only on request."""
from conftest import new_client, login, post


def _guest(client, name="guest", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


def _note(c, body, key="101", nid=None):
    b = {"key": key, "body": body}
    if nid is not None:
        b["id"] = nid
    return post(c, "/api/notes", b)


def test_create_edit_delete_and_title_page(client):
    r = _note(client, "The second hour drags").json
    assert r["ok"] and r["note"]["id"] and len(r["notes"]) == 1
    nid = r["note"]["id"]
    r = _note(client, "The second hour drags, the ending saves it", nid=nid).json
    assert r["ok"] and r["note"]["id"] == nid and r["notes"][0]["body"].endswith("saves it")
    _note(client, "Score too loud")
    item = client.get("/api/item?key=101").json
    assert [n["body"] for n in item["notes"]] == ["Score too loud", "The second hour drags, the ending saves it"]   # newest first
    assert post(client, "/api/notes/delete", {"id": nid}).json["ok"]
    assert len(client.get("/api/item?key=101").json["notes"]) == 1
    assert post(client, "/api/notes/delete", {"id": nid}).status_code == 404   # already gone


def test_empty_text_deletes_or_creates_nothing(client):
    assert _note(client, "   ").json["note"] is None
    nid = _note(client, "x").json["note"]["id"]
    r = _note(client, "", nid=nid).json
    assert r["ok"] and r["notes"] == []


def test_limits_and_bad_input(client):
    r = _note(client, "a" * 9000).json
    assert len(r["note"]["body"]) == 5000
    assert _note(client, "x", key="nope").status_code == 404
    for bad in ("1", True, -3, 0, [1], {"a": 1}, 1.5, 10 ** 30):
        assert post(client, "/api/notes", {"key": "101", "body": "x", "id": bad}).status_code == 404
        assert post(client, "/api/notes/delete", {"id": bad}).status_code == 404
    assert post(client, "/api/notes", {"key": ["101"], "body": {"x": 1}}).status_code == 404


def test_anonymous_refused(client):
    nid = _note(client, "mine").json["note"]["id"]
    a = new_client(client)
    assert a.post("/api/notes", json={"key": "101", "body": "x"}, headers={"X-CSRF-Token": a.csrf}).status_code == 401
    assert a.post("/api/notes/delete", json={"id": nid}, headers={"X-CSRF-Token": a.csrf}).status_code == 401


def test_csrf_required(client):
    assert client.post("/api/notes", json={"key": "101", "body": "x"}).status_code in (400, 403)


def test_other_users_notes_are_private(client):
    nid = _note(client, "owner's secret").json["note"]["id"]
    g = _guest(client)
    assert g.get("/api/item?key=101").json["notes"] == []
    assert _note(g, "taken over", nid=nid).status_code == 404            # someone else's id: refused
    assert post(g, "/api/notes/delete", {"id": nid}).status_code == 404
    assert client.get("/api/item?key=101").json["notes"][0]["body"] == "owner's secret"
    assert _note(g, "guest's own").json["ok"]
    assert len(client.get("/api/item?key=101").json["notes"]) == 1
    hits = g.get("/api/search?q=dune").json["titles"]
    assert hits and hits[0]["notes"] == 1                               # the guest's own count, not the owner's
    assert client.get("/api/search?q=dune").json["titles"][0]["notes"] == 1


def test_counts_in_search_and_queue(client):
    _note(client, "one")
    _note(client, "two")
    assert client.get("/api/search?q=dune").json["titles"][0]["notes"] == 2
    q = {i["key"]: i for i in client.get("/api/queue").json["items"]}
    assert q["101"]["notes"] == 2 and all(i["notes"] == 0 for k, i in q.items() if k != "101")


def test_assistant_gets_notes_only_when_asked(client):
    _note(client, "Fanning steals every scene")
    p = post(client, "/api/review-prompt", {"key": "101", "notes": "great ending", "rating": 7}).json["prompt"]
    assert "Fanning" not in p and "great ending" in p                    # never by default
    p = post(client, "/api/review-prompt", {"key": "101", "notes": "great ending", "quick_notes": "yes"}).json["prompt"]
    assert "Fanning" not in p                                            # only a real true
    p = post(client, "/api/review-prompt", {"key": "101", "notes": "great ending", "quick_notes": True}).json["prompt"]
    assert "Fanning steals every scene" in p and "great ending" in p
    g = _guest(client)
    p = post(g, "/api/review-prompt", {"key": "101", "quick_notes": True}).json["prompt"]
    assert "Fanning" not in p                                            # never another user's notes


def test_notes_go_with_the_deleted_user(client):
    from conftest import OWNER_PW
    from reviewarr.db import db
    g = _guest(client)
    _note(g, "bye")
    r = post(client, "/api/users/delete", {"username": "guest", "password": OWNER_PW})
    assert r.json["ok"], r.json
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM notes WHERE owner = 'guest'").fetchone()[0] == 0
