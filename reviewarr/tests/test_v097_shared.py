"""0.9.7 reviews shared with the people of this Reviewarr: private until the author says so, the spoiler answer asked
when sharing, covered text never sent to a card, the right review followed when two swap places, and who may do what."""
import sqlite3

import pytest

from conftest import post
from reviewarr import importer, library, shared, tmdb
from reviewarr.db import get_review, init_db
from reviewarr.settings import update_section
from test_v0818_import import _guest


def _ref(key="101"):
    return library.lib["items"][key]["ref"]


def _save(c, body="It stays with you.", **kw):
    return post(c, "/api/reviews", dict({"ref": _ref(), "key": "101", "title": "T", "body": body, "rating": 8}, **kw))


def _cards(c, key="101"):
    return c.get("/api/item?key=" + key).json["people"]["reviews"]


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(tmdb, "key", lambda: "")
    update_section("people", reviews=True)
    yield
    update_section("people", reviews=True)


def test_a_review_is_private_until_it_is_shared(client):
    g = _guest(client)
    assert _save(client).json["review"]["shared"] == 0
    assert _cards(g) == []
    r = _save(client, shared=True, spoilers="no").json["review"]
    c = _cards(g)
    assert len(c) == 1 and c[0]["name"] == "owner" and c[0]["start"] == "It stays with you." and c[0]["sid"] == r["sid"]
    assert _cards(client) == []                                     # never your own among the others'
    one = g.get("/api/shared/" + r["sid"]).json
    assert one["body"] == "It stays with you." and one["mine"] is False and one["key"] == "101"
    assert client.get("/api/shared/" + r["sid"]).json["mine"] is True
    _save(client, shared=False)
    assert _cards(g) == [] and g.get("/api/shared/" + r["sid"]).status_code == 404
    assert _save(client, shared=True, spoilers="no").json["review"]["sid"] == r["sid"]   # shared again: the same address


def test_the_spoiler_answer_is_asked_only_for_words_that_are_shared(client):
    r = _save(client, shared=True)
    assert r.status_code == 400 and r.json["need"] == "spoilers" and get_review(_ref(), "owner") is None
    assert _save(client, shared=False).json["ok"]
    assert post(client, "/api/reviews", {"ref": _ref("102"), "key": "102", "rating": 7, "shared": True}).json["ok"]   # a rating alone
    assert _cards(_guest(client), "102") == [] and get_review(_ref("102"), "owner")["shared"] == 0   # nothing to read, nothing shared
    for bad in ({"shared": "yes"}, {"shared": 1}, {"shared": True, "spoilers": "maybe"}, {"shared": True, "spoilers": ["no"]}):
        assert _save(client, **bad).status_code == 400


@pytest.mark.parametrize("title,body,rating,shared_,spoilers,status,public", [
    ("", "", None, False, "", 400, 0),        # nothing at all
    ("", "", None, True, "no", 400, 0),
    ("   ", " \n ", None, True, "no", 400, 0),  # spaces are nothing
    ("", "", 8, False, "", 200, 0),           # a rating alone, whatever the choice says: saved, never shared
    ("", "", 8, True, "", 200, 0),
    ("", "", 8, True, "no", 200, 0),
    ("", "Words.", None, False, "", 200, 0),  # words, only for me: nothing to answer
    ("T", "", None, False, "", 200, 0),
    ("", "Words.", 8, True, "", 400, 0),      # shared words, no answer: refused, with or without a title or a rating
    ("T", "", 8, True, "", 400, 0),
    ("T", "Words.", None, True, "", 400, 0),
    ("", "Words.", None, True, "no", 200, 1),  # answered: saved, without a title or a rating too
    ("T", "", None, True, "yes", 200, 1),
    ("T", "Words.", 8, True, "yes", 200, 1)])
def test_every_way_a_save_can_go(client, title, body, rating, shared_, spoilers, status, public):
    g = _guest(client)
    r = post(client, "/api/reviews", {"ref": _ref(), "key": "101", "title": title, "body": body, "rating": rating, "shared": shared_, "spoilers": spoilers})
    assert r.status_code == status and len(_cards(g)) == public
    assert (get_review(_ref(), "owner") is not None) == (status == 200)


@pytest.mark.parametrize("title,body,ok", [
    ("Great film", "Great film", False), ("Great  FILM", "great film.", False), ("Great film", "Great film, twice.", True), ("", "Great film", True), ("Great film", "", True)])
def test_the_title_never_says_the_review_again(client, title, body, ok):
    r = _save(client, body, title=title)
    assert r.json["ok"] is ok and (ok or (r.status_code == 400 and r.json["need"] == "title"))


def test_a_draft_is_never_published(client):
    g = _guest(client)
    post(client, "/api/drafts", {"ref": _ref(), "key": "101", "title": "T", "body": "Not yet.", "rating": 8, "shared": True, "spoilers": "no"})
    assert _cards(g) == []
    _save(client, "Saved.", shared=True, spoilers="no")
    post(client, "/api/drafts", {"ref": _ref(), "key": "101", "title": "T", "body": "Not yet.", "rating": 8, "shared": True, "spoilers": "no"})
    assert [x["start"] for x in _cards(g)] == ["Saved."]


def test_an_edit_that_says_nothing_leaves_the_choice_as_it_was(client):
    _save(client, shared=True, spoilers="yes")
    r = _save(client, "Other words.").json["review"]
    assert r["shared"] == 1 and r["spoilers"] == "yes"


def test_covered_text_is_never_on_a_card(client):
    g = _guest(client)
    _save(client, "They all die.", shared=True, spoilers="yes")
    c = _cards(g)[0]
    assert c["spoilers"] == "yes" and c["start"] == "" and "die" not in g.get("/api/item?key=101").get_data(as_text=True)
    assert g.get("/api/shared/" + c["sid"]).json["spoilers"] == "yes"   # its page has it, behind a click


def test_only_the_words_are_shared(client):
    g = _guest(client)
    post(client, "/api/tags", {"ref": _ref(), "tags": ["secret-tag"]})
    post(client, "/api/drafts", {"ref": _ref(), "key": "101", "title": "", "body": "half written", "notes": "secret note", "shared": True})
    _save(client, shared=True, spoilers="no")
    post(client, "/api/drafts", {"ref": _ref(), "key": "101", "title": "", "body": "half written", "notes": "secret note", "shared": True})
    page = g.get("/api/item?key=101").get_data(as_text=True) + g.get("/api/shared/" + _cards(g)[0]["sid"]).get_data(as_text=True)
    assert not any(x in page for x in ("secret", "half written"))


def test_a_draft_keeps_who_can_read_it(client):
    post(client, "/api/drafts", {"ref": _ref(), "key": "101", "title": "", "body": "x", "shared": False, "spoilers": "no"})
    d = client.get("/api/item?key=101").json["draft"]
    assert d["shared"] == 0 and d["spoilers"] == "no"
    post(client, "/api/drafts", {"ref": _ref(), "key": "101", "title": "", "body": "x", "shared": "?"})
    assert client.get("/api/item?key=101").json["draft"]["shared"] is None


def test_the_choice_follows_its_own_review(client):
    """A new review starts private; when two swap places by date, each keeps its choice, its answer and its address."""
    g = _guest(client)
    sid = _save(client, "First.", written="2024-03-12", shared=True, spoilers="no").json["review"]["sid"]
    r = _save(client, "Second.", again=True).json
    assert [(x["body"], x["shared"], x["sid"]) for x in r["stack"]] == [("Second.", 0, ""), ("First.", 1, sid)]
    assert [x["start"] for x in _cards(g)] == ["First."] and g.get("/api/shared/" + sid).json["body"] == "First."
    r = _save(client, "Older still.", written="2020-01-01").json     # the one in front goes back in time: they swap
    assert [(x["body"], x["shared"], x["sid"]) for x in r["stack"]] == [("First.", 1, sid), ("Older still.", 0, "")]
    old = r["stack"][1]["id"]
    r = _save(client, "Older still.", older=old, shared=True, spoilers="yes").json
    assert r["stack"][1]["shared"] == 1 and len(_cards(g)) == 2
    post(client, "/api/reviews/delete", {"ref": _ref()})             # the one in front goes: the earlier takes its place, marks too
    assert get_review(_ref(), "owner")["spoilers"] == "yes" and g.get("/api/shared/" + sid).status_code == 404


def test_many_at_once(client):
    g = _guest(client)
    _save(client)
    post(client, "/api/reviews", {"ref": _ref("102"), "key": "102", "title": "", "body": "Fine.", "rating": 6})
    refs = [_ref(), _ref("102")]

    def bulk(c=client, **kw):
        return post(c, "/api/reviews/bulk", dict({"refs": refs}, **kw))
    assert bulk(action="share", shared=True).status_code == 400 and bulk(action="share").status_code == 400
    assert bulk(action="spoilers", spoilers="later").status_code == 400
    assert bulk(action="share", shared=True, spoilers="later").json["changed"] == 2
    assert [r["covered"] for r in client.get("/api/reviews").json["reviews"]] == [True, True]
    assert _cards(g)[0]["spoilers"] == "" and _cards(g)[0]["start"] == ""        # nobody answered: covered
    assert bulk(action="spoilers", spoilers="no").json["ok"] and _cards(g)[0]["start"] == "It stays with you."
    assert not any(r["covered"] for r in client.get("/api/reviews").json["reviews"])
    assert bulk(action="share", shared=True, spoilers="later").json["ok"] and _cards(g)[0]["spoilers"] == "no"   # an answer given stays
    assert bulk(g, action="share", shared=False).json["changed"] == 0 and len(_cards(g)) == 1                    # another user's refs: nothing
    assert bulk(g, action="spoilers", spoilers="yes").json["changed"] == 0 and _cards(g)[0]["spoilers"] == "no"
    assert bulk(action="share", shared=False).json["changed"] == 2 and _cards(g) == []


def test_an_imported_text_is_private(client):
    g = _guest(client)
    _save(client, shared=True, spoilers="no")
    item = library.lib["items"]["101"]
    importer._write("owner", item, ("T", "It stays with you.", 9, "2024-01-01"), get_review(_ref(), "owner"), True)
    assert len(_cards(g)) == 1                                       # the same words: nothing changes
    importer._write("owner", item, ("T", "Words from a file.", 9, "2024-01-01"), get_review(_ref(), "owner"), True)
    assert _cards(g) == []


def test_the_admin_switches_it_off(client):
    g = _guest(client)
    sid = _save(client, shared=True, spoilers="no").json["review"]["sid"]
    assert post(g, "/api/settings/people", {"reviews": False}).status_code == 403
    assert post(client, "/api/settings/people", {"reviews": "no"}).status_code == 400
    assert post(client, "/api/settings/people", {"reviews": False}).json["ok"]
    assert "people" not in g.get("/api/item?key=101").json and g.get("/api/shared/" + sid).status_code == 404
    assert post(client, "/api/reviews/bulk", {"refs": [_ref()], "action": "share", "shared": True, "spoilers": "no"}).status_code == 403
    assert _save(client, "Edited meanwhile.", shared=True).json["review"]["shared"] == 1   # as it was: nothing asked, nothing changed
    post(client, "/api/settings/people", {"reviews": True})
    assert _cards(g)[0]["start"] == "Edited meanwhile."


def test_who_reads_new_reviews_is_each_users_own(client):
    g = _guest(client)
    assert client.get("/api/me/prefs").json["share_new"] is None
    assert post(client, "/api/me/share-new", {"on": True}).json["ok"] and post(client, "/api/me/share-new", {"on": "x"}).status_code == 400
    assert client.get("/api/item?key=101").json["people"]["new"] is True and g.get("/api/me/prefs").json["share_new"] is None
    _save(client)
    assert _cards(g) == []                                           # a program that says nothing shares nothing


def test_ratings_have_one_switch_for_all(client):
    g = _guest(client)
    post(client, "/api/reviews", {"ref": _ref("102"), "key": "102", "rating": 7})
    _save(client, "Only for me.", title="Private title")
    assert _cards(g) == [] and _cards(g, "102") == []                # private at first
    assert post(client, "/api/me/share-ratings", {"on": 1}).status_code == 400
    assert post(client, "/api/me/share-ratings", {"on": True}).json["ok"]
    assert [(c["name"], c["rating"], c["sid"]) for c in _cards(g, "102")] == [("owner", 7, "")]
    page = g.get("/api/item?key=101").get_data(as_text=True)         # a private review: the rating, never its words
    assert _cards(g)[0]["rating"] == 8 and "Only for me" not in page and "Private title" not in page
    assert _cards(client, "102") == [] and g.get("/api/me/prefs").json["share_ratings"] is False
    _save(client, "For all.", shared=True, spoilers="no")
    assert [(c["start"], c["rating"]) for c in _cards(g)] == [("For all.", 8)]   # one card each: the review has the rating
    post(client, "/api/me/share-ratings", {"on": False})
    assert _cards(g, "102") == [] and len(_cards(g)) == 1            # the review shared on purpose stays, with its rating
    post(client, "/api/me/share-ratings", {"on": True})
    update_section("people", reviews=False)
    assert "people" not in g.get("/api/item?key=102").json


def test_a_draft_rating_is_not_shared(client):
    g = _guest(client)
    post(client, "/api/me/share-ratings", {"on": True})
    post(client, "/api/drafts", {"ref": _ref(), "key": "101", "title": "", "body": "", "rating": 3})
    assert _cards(g) == []


def test_alone_nothing_is_asked(client):
    assert client.get("/api/item?key=101").json["people"]["others"] is False
    _guest(client)
    assert client.get("/api/item?key=101").json["people"]["others"] is True


def test_photos_only_through_a_shared_review(client):
    import base64
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
    from reviewarr import routes_me
    import os
    os.makedirs(routes_me.AVATAR_DIR, exist_ok=True)
    path = routes_me._avatar_base("owner") + ".png"
    with open(path, "wb") as f:
        f.write(png)
    try:
        g = _guest(client)
        _save(client, shared=True, spoilers="no")
        assert _cards(g)[0]["photo"] is True and g.get("/api/shared/photo/owner").status_code == 200
        assert g.get("/api/avatar/owner").status_code == 404
        _save(client, shared=False)
        assert g.get("/api/shared/photo/owner").status_code == 404
        post(client, "/api/me/share-ratings", {"on": True})          # or through the ratings they share
        assert g.get("/api/shared/photo/owner").status_code == 200 and g.get("/api/shared/photo/nobody").status_code == 404
        update_section("people", reviews=False)
        assert g.get("/api/shared/photo/owner").status_code == 404
    finally:
        os.remove(path)


def test_strangers_and_wrong_addresses(client):
    sid = _save(client, shared=True, spoilers="no").json["review"]["sid"]
    assert client.get("/api/shared/nope").status_code == 404 and client.get("/api/shared/" + "0" * 16).status_code == 404
    import app as a
    out = a.app.test_client()
    for path in ("/api/shared/" + sid, "/api/shared/photo/owner"):
        assert out.get(path).status_code == 401
    for path in ("/api/me/share-new", "/api/me/share-ratings", "/api/settings/people", "/api/reviews/bulk"):
        assert out.post(path, json={}).status_code in (401, 403)


def test_a_deleted_user_shares_nothing(client):
    g = _guest(client)
    _save(g, "From the guest.", shared=True, spoilers="no")
    assert len(_cards(client)) == 1
    from reviewarr.db import db
    with db() as c:
        c.execute("DELETE FROM users WHERE username = 'guest'")
        c.commit()
    assert shared.of_title(_ref(), "owner") == []


def test_reviews_of_an_older_version_start_private(tmp_path):
    p = str(tmp_path / "old.db")
    with sqlite3.connect(p) as c:
        c.execute("CREATE TABLE reviews (owner TEXT NOT NULL DEFAULT '' COLLATE NOCASE, ref TEXT NOT NULL, level TEXT, label TEXT, imdb TEXT, plex_key TEXT, title TEXT, "
                  "body TEXT, rating REAL, created TEXT, updated TEXT, genres TEXT DEFAULT '', posted TEXT NOT NULL DEFAULT '', PRIMARY KEY (owner, ref))")
        c.execute("INSERT INTO reviews (owner, ref, body) VALUES ('a', 'imdb:tt1', 'x')")
    init_db(p)
    init_db(p)
    with sqlite3.connect(p) as c:
        assert c.execute("SELECT shared, spoilers, sid FROM reviews").fetchall() == [(0, "", "")]
        c.execute("SELECT shared FROM review_older"), c.execute("SELECT shared FROM drafts"), c.execute("SELECT spoilers FROM draft_more")
