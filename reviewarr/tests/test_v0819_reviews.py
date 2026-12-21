"""0.8.19 several reviews of one title: Review it again, the newest in front, earlier ones edited
or deleted by their id, never the same text twice, Keep both in Library sync. Every review is the owner's own."""

import pytest

from conftest import post
from reviewarr import importer, library, reviewstack, tmdb
from reviewarr.db import db, get_review
from test_v0818_import import _guest, _send, _wait


def _ref(key="101"):
    return library.lib["items"][key]["ref"]


def _save(c, body, **kw):
    return post(c, "/api/reviews", dict({"ref": _ref(), "key": "101", "title": "T", "body": body, "rating": 8}, **kw))


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(tmdb, "key", lambda: "")
    importer._pending.clear()
    importer._jobs.clear()


def test_review_it_again_keeps_the_first_behind(client):
    assert _save(client, "First time.", written="2024-03-12").json["ok"]
    r = _save(client, "Second time, it hurts more.", again=True, rating=9).json
    assert r["ok"] and [x["body"] for x in r["stack"]] == ["Second time, it hurts more.", "First time."]
    assert r["stack"][0]["id"] == 0 and r["stack"][1]["id"] > 0
    assert get_review(_ref(), "owner")["rating"] == 9          # one number per title: the newest
    it = client.get("/api/item?key=101").json
    assert len(it["reviews"]) == 2 and it["review"]["body"] == "Second time, it hurts more."
    mine = {x["ref"]: x for x in client.get("/api/reviews").json["reviews"]}
    assert mine[_ref()]["count"] == 2 and len(mine) == 1      # My reviews: one row per title


def test_the_newest_by_date_is_always_in_front(client):
    _save(client, "Recent one.", written="2025-06-01")
    r = _save(client, "Written about an old viewing.", again=True, written="2023-01-02").json
    assert [x["body"] for x in r["stack"]] == ["Recent one.", "Written about an old viewing."]
    older_id = r["stack"][1]["id"]
    r = _save(client, "Written about an old viewing.", older=older_id, written="2026-01-05").json   # its date moved on
    assert r["stack"][0]["body"] == "Written about an old viewing." and get_review(_ref(), "owner")["created"].startswith("2026-01-05")


def test_never_the_same_text_twice(client):
    _save(client, "A quiet ache.\n\nTwo people.")
    r = _save(client, "  a QUIET ache. Two   people. ", again=True)
    assert r.status_code == 409 and r.json["same"]["id"] == 0
    r2 = _save(client, "Another text.", again=True).json
    old_id = r2["stack"][1]["id"]
    assert _save(client, "another text.", older=old_id).status_code == 409   # an earlier one copied from the front one
    assert _save(client, "Another text, edited.").json["ok"]                     # editing the same one is fine
    assert _save(client, "", again=True, title="").status_code == 400            # a new review needs words


def test_delete_one_review_brings_the_next_forward(client):
    _save(client, "Old.", written="2023-01-01")
    st = _save(client, "New.", again=True).json["stack"]
    r = post(client, "/api/reviews/delete", {"ref": _ref()}).json
    assert r["left"] == 1 and get_review(_ref(), "owner")["body"] == "Old."
    st = _save(client, "Newer.", again=True).json["stack"]
    r = post(client, "/api/reviews/delete", {"ref": _ref(), "older": st[1]["id"]}).json
    assert r["left"] == 1 and get_review(_ref(), "owner")["body"] == "Newer."
    assert post(client, "/api/reviews/delete", {"ref": _ref(), "older": "1"}).status_code == 400


def test_another_user_never_reaches_my_earlier_reviews(client):
    _save(client, "Mine, first.", written="2023-01-01")
    oid = _save(client, "Mine, second.", again=True).json["stack"][1]["id"]
    g = _guest(client)
    assert post(g, "/api/reviews/delete", {"ref": _ref(), "older": oid}).status_code == 404
    r = post(g, "/api/reviews", {"ref": _ref(), "key": "101", "body": "Hijack", "older": oid})
    assert r.status_code == 404
    assert [x["body"] for x in reviewstack.stack("owner", _ref())] == ["Mine, second.", "Mine, first."]
    assert g.get("/api/item?key=101").json["reviews"] == []


def test_the_routes_need_a_sign_in(anon):
    assert post(anon, "/api/reviews", {"ref": "x", "body": "y", "again": True}).status_code == 401
    assert post(anon, "/api/reviews/delete", {"ref": "x", "older": 1}).status_code == 401


def test_select_delete_and_export_take_every_review_of_the_title(client):
    _save(client, "One.", written="2023-01-01")
    _save(client, "Two.", again=True)
    csv = client.get("/api/reviews/export?format=csv").get_data(as_text=True)
    assert "One." in csv and "Two." in csv
    post(client, "/api/reviews/bulk", {"refs": [_ref()], "action": "delete"})
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM review_older").fetchone()[0] == 0


def test_a_deleted_user_takes_their_earlier_reviews():
    from reviewarr import auth
    assert "review_older" in auth.USER_TABLES




def _imp(client, body, day, policy, choices=None):
    lb = ("Date,Name,Year,Letterboxd URI,Rating,Rewatch,Review,Tags,Watched Date\n%s,Dune: Part Two,2024,https://boxd.it/b,4,,\"%s\",,\n" % (day, body))
    j = _send(client, lb, "reviews.csv").json
    opts = dict(j["options"], titles=False, first=False)
    p = post(client, "/api/import/preview", {"options": opts}).json
    post(client, "/api/import/start", {"options": opts, "policy": policy, "choices": choices or {}})
    return p, _wait(client)["report"]


def test_import_keep_both_only_for_a_different_review(client):
    _save(client, "Sand and sound.", written="2024-05-02")
    p, rep = _imp(client, "Big, loud and a little hollow.", "2023-05-02", "both")
    assert p["conflicts"][0]["kind"] == "text" and p["conflicts"][0]["both"]
    assert rep["both"] == 1
    assert [x["body"] for x in reviewstack.stack("owner", _ref())] == ["Sand and sound.", "Big, loud and a little hollow."]
    # the same text on the same day: nothing to do
    p, rep = _imp(client, "sand and   SOUND.", "2024-05-02", "both")
    assert p["counts"]["same"] == 1 and not p["conflicts"] and rep["same"] == 1
    assert len(reviewstack.stack("owner", _ref())) == 2


def test_import_same_text_another_day_asks_for_the_date(client):
    _save(client, "Sand and sound.", written="2024-05-02")
    p, rep = _imp(client, "Sand and sound.", "2022-01-09", "both")
    cf = p["conflicts"][0]
    assert cf["kind"] == "date" and not cf["both"] and cf["mine"]["day"] == "2024-05-02" and cf["file"]["day"] == "2022-01-09"
    assert rep["kept"] == 1 and get_review(_ref(), "owner")["created"].startswith("2024-05-02")   # both for all: my date
    p, rep = _imp(client, "Sand and sound.", "2022-01-09", "each", {p["conflicts"][0]["id"]: "file"})
    assert rep["dates"] == 1 and get_review(_ref(), "owner")["created"].startswith("2022-01-09")
    assert len(reviewstack.stack("owner", _ref())) == 1


def test_a_new_review_written_today_goes_in_front_of_one_from_earlier_today(client):
    from datetime import date
    _save(client, "This morning.")   # no date sent: the time of the save
    r = _save(client, "This evening.", again=True, written=date.today().isoformat()).json
    assert r["stack"][0]["body"] == "This evening."


def test_a_huge_review_id_is_refused_not_a_server_error(client):
    assert post(client, "/api/reviews/delete", {"ref": _ref(), "older": 10 ** 30}).status_code == 400
    assert _save(client, "x", older=10 ** 30).status_code == 400
