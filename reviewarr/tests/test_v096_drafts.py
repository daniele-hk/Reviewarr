"""0.9.6: a second review of a title, and the changes to an earlier one, are kept as drafts while they are written."""
import pytest

from conftest import login, new_client, post
from reviewarr import reviewstack
from reviewarr.db import db


@pytest.fixture
def one(client):
    """A title with one review saved: (key, ref)."""
    t = client.get("/api/queue").json["items"][0]
    assert _review(client, t, "The first.").json["ok"]
    return t


def _review(c, t, body, **k):
    return post(c, "/api/reviews", dict({"ref": t["ref"], "key": t["key"], "title": "T", "body": body, "rating": 7}, **k))


def _draft(c, t, body, **k):
    return post(c, "/api/drafts", dict({"ref": t["ref"], "key": t["key"], "title": "", "body": body, "notes": "", "rating": None}, **k))


def _item(c, t):
    return c.get("/api/item?key=" + t["key"]).json


def test_a_second_review_is_kept_while_it_is_written(client, one):
    assert _draft(client, one, "Seen again", again=True).json["ok"]
    j = _item(client, one)
    assert j["more_drafts"]["again"]["body"] == "Seen again" and j["draft"] is None and j["review"]["body"] == "The first."
    row = next(d for d in client.get("/api/drafts").json["drafts"] if d["ref"] == one["ref"])
    assert row["of"] == "again" and row["key"] == one["key"]
    assert not any(i["key"] == one["key"] for i in client.get("/api/queue").json["items"])   # still reviewed
    r = _review(client, one, "Seen again, done", again=True).json
    assert r["ok"] and r["more_drafts"] == {} and len(r["stack"]) == 2


def test_an_earlier_review_has_its_own_draft(client, one):
    r = _review(client, one, "The second.", again=True).json
    rid = r["stack"][1]["id"]
    _draft(client, one, "Front, changed")
    assert _draft(client, one, "First, changed", older=rid, written="2026-01-02").json["ok"]
    j = _item(client, one)
    assert j["draft"]["body"] == "Front, changed" and j["more_drafts"][str(rid)]["body"] == "First, changed"
    assert j["more_drafts"][str(rid)]["written"] == "2026-01-02"
    assert _review(client, one, "First, saved", older=rid, written="2026-01-02").json["more_drafts"] == {}
    assert _item(client, one)["draft"]["body"] == "Front, changed"                  # the other one is not touched


def test_a_new_review_never_takes_the_draft_of_the_one_before(client, one):
    _draft(client, one, "The first, being corrected")
    _draft(client, one, "New", again=True)
    r = _review(client, one, "New, saved", again=True).json
    rid = str(r["stack"][1]["id"])
    assert r["more_drafts"][rid]["body"] == "The first, being corrected" and _item(client, one)["draft"] is None
    r = post(client, "/api/reviews/delete", {"ref": one["ref"]}).json               # the one before is in front again, with its draft
    assert r["review"]["body"] == "The first." and r["draft"]["body"] == "The first, being corrected" and r["more_drafts"] == {}


def test_deleting_the_only_review_keeps_the_second_being_written(client, one):
    _draft(client, one, "Seen again", again=True)
    assert post(client, "/api/reviews/delete", {"ref": one["ref"]}).json["left"] == 0
    j = _item(client, one)
    assert j["review"] is None and j["draft"]["body"] == "Seen again" and j["more_drafts"] == {}


def test_thrown_away_or_emptied(client, one):
    _draft(client, one, "x", again=True)
    assert post(client, "/api/drafts/delete", {"ref": one["ref"], "again": True}).json["ok"] and _item(client, one)["more_drafts"] == {}
    _draft(client, one, "x", again=True); _draft(client, one, " ", again=True)
    assert _item(client, one)["more_drafts"] == {}


def test_what_is_not_valid_and_what_is_not_yours(client, one):
    for bad in (0, -1, True, "1", 2 ** 60, [1]):
        assert _draft(client, one, "x", older=bad).status_code == 400
        assert post(client, "/api/drafts/delete", {"ref": one["ref"], "older": bad}).status_code == 400
    assert _draft(client, one, "x", older=99999).status_code == 404
    _draft(client, one, "Mine", again=True)
    rid = _review(client, one, "The second.", again=True).json["stack"][1]["id"]
    _draft(client, one, "Mine too", older=rid)
    post(client, "/api/users", {"username": "guest", "password": "Guest-pass-1!", "role": "user"})
    g = new_client(client)
    login(g, "guest", "Guest-pass-1!")
    assert _draft(g, one, "x", older=rid).status_code == 404 and _draft(g, one, "x", again=True).status_code == 404   # no review of theirs
    post(g, "/api/drafts/delete", {"ref": one["ref"], "older": rid})
    assert _item(g, one)["more_drafts"] == {} and g.get("/api/drafts").json["drafts"] == []
    assert _item(client, one)["more_drafts"][str(rid)]["body"] == "Mine too"


def test_the_drafts_follow_the_title_and_go_with_the_user(client, one):
    from reviewarr import auth, keys, manual
    assert "draft_more" in auth.USER_TABLES and ("draft_more", None) in manual.MOVED
    _draft(client, one, "x", again=True)
    keys.move_db({}, {one["ref"]: "tt9999999"})
    with db() as c:
        owner, ref = c.execute("SELECT owner, ref FROM draft_more").fetchone()
        assert ref == "tt9999999"
        reviewstack.drop_titles(c, owner, [ref])
        assert c.execute("SELECT COUNT(*) FROM draft_more").fetchone()[0] == 0


def test_drafts_need_a_sign_in(anon):
    assert post(anon, "/api/drafts", {"ref": "tt1", "body": "x", "again": True}).status_code == 401
    assert post(anon, "/api/drafts/delete", {"ref": "tt1", "again": True}).status_code == 401


def test_no_draft_of_a_review_that_is_being_saved():
    """A slow save: the autosave waited in the wings and wrote the draft again after the review was saved."""
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "src/static/review.js").read_text(encoding="utf-8")
    assert "!T || E.saving || E.clash) return;" in js
    save = js[js.index("async function saveReview("):]
    assert save.index("e.saving = true") < save.index("await draftSent") < save.index('opReview(e, data)') < save.index("resetEditorFromSource()") < save.index("E.dirty = E.saving = false")
