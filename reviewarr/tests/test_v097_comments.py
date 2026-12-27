"""0.9.7 comments under shared reviews: who reads, writes and deletes them, when they disappear, who is told, and what a
notice may still say."""
import pytest

from conftest import post
from reviewarr import auth, comments, notify, shared, tmdb
from reviewarr.db import db, init_db
from reviewarr.settings import update_section
from test_v0818_import import _guest
from test_v097_shared import _cards, _ref, _save


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(tmdb, "key", lambda: "")
    update_section("people", reviews=True)
    yield
    update_section("people", reviews=True)


def _shared(c, **kw):
    return _save(c, **dict({"shared": True, "spoilers": "no"}, **kw)).json["review"]["sid"]


def _say(c, sid, text="The sound, yes."):
    return post(c, "/api/shared/%s/comments" % sid, {"text": text})


def _read(c, sid):
    return c.get("/api/shared/%s/comments" % sid)


def _edit(c, sid, cid, text="Changed", spoiler=False):
    return post(c, "/api/shared/%s/comments/%s" % (sid, cid), {"text": text, "spoiler": spoiler})


def _drop(c, sid, cid):
    return post(c, "/api/shared/%s/comments/%s/delete" % (sid, cid))


def _bell(who):
    return [n for n in notify.notices(who)[0] if n["kind"] == "comment"]


def _all():
    with db() as c:
        return c.execute("SELECT COUNT(*) FROM review_comments").fetchone()[0]


def test_people_talk_under_a_shared_review(client):
    g, sid = _guest(client), _shared(client)
    assert _read(g, sid).json["items"] == [] and _cards(g)[0]["comments"] == 0
    a = _say(g, sid, "  First\r\n\r\n\r\n\r\nline\x00 <b>  ").json["items"]
    assert [(x["name"], x["body"], x["author"], x["can_delete"]) for x in a] == [("guest", "First\n\nline  <b>", False, True)]
    b = _say(client, sid, "Thanks!").json["items"]
    assert [x["name"] for x in b] == ["guest", "owner"] and b[1]["author"] is True
    assert _cards(g)[0]["comments"] == 2
    assert client.get("/api/item?key=101").json["people"]["talk"] == {sid: 2}   # beside "Shared here"
    assert [x["can_delete"] for x in _read(g, sid).json["items"]] == [True, False]


def test_strangers_and_wrong_requests(client, monkeypatch):
    g, sid = _guest(client), _shared(client)
    cid = _say(g, sid).json["items"][0]["id"]
    out = client.application.test_client()
    out.csrf = out.get("/api/auth/status").json["csrf"]
    assert _read(out, sid).status_code == 401 and _say(out, sid).status_code == 401 and _drop(out, sid, cid).status_code == 401 and _edit(out, sid, cid).status_code == 401
    for bad in ("", "   \n ", None, 5, ["x"], {"a": 1}, "x" * 1001):
        assert _say(g, sid, bad).status_code == 400 and _edit(g, sid, cid, bad).status_code == 400
    for bad in (None, 1, "yes", []):
        assert _edit(g, sid, cid, "x", bad).status_code == 400
        assert post(g, "/api/shared/%s/comments" % sid, {"text": "x", "spoiler": bad}).status_code == 400
    for wrong in ("0" * 16, "nope", "' OR 1=1"):
        assert _read(g, wrong).status_code == 404 and _say(g, wrong).status_code == 404 and _drop(g, wrong, cid).status_code == 404 and _edit(g, wrong, cid).status_code == 404
    for no in (999999, 2 ** 70):
        assert _drop(g, sid, no).status_code == 404 and _edit(g, sid, no).status_code == 404
    monkeypatch.setattr(comments, "MAX_ON_REVIEW", 1)
    assert _say(g, sid).status_code == 400 and _all() == 1


def test_too_many_comments_at_once(client):
    sid = _shared(client)
    auth._uses.clear()
    assert [_say(client, sid, "n%d" % i).status_code for i in range(21)] == [200] * 20 + [429]
    cid = _read(client, sid).json["items"][0]["id"]
    assert [_edit(client, sid, cid, "e%d" % i).status_code for i in range(31)] == [200] * 30 + [429]


def test_who_can_delete_a_comment(client):
    g, h = _guest(client), _guest(client, "third")
    sid = _shared(g)                                    # the review of a user who is not an admin
    ids = [_say(c, sid, t).json["items"][-1]["id"] for c, t in ((h, "one"), (h, "two"), (h, "three"), (client, "four"))]
    assert _drop(h, sid, ids[3]).status_code == 403     # somebody else's
    assert _drop(g, sid, ids[1]).status_code == 403     # not even under one's own review
    assert not any(x["can_delete"] for x in _read(g, sid).json["items"])
    assert _drop(h, sid, ids[0]).json["ok"] and _drop(h, sid, ids[1]).json["ok"]   # their own
    assert _drop(client, sid, ids[2]).json["ok"]        # an admin, any
    assert [x["body"] for x in _read(g, sid).json["items"]] == ["four"]
    other = _shared(client)
    assert _drop(client, other, ids[3]).status_code == 404 and _all() == 1   # a comment only at its own review


def test_only_who_wrote_a_comment_changes_it(client):
    g, h = _guest(client), _guest(client, "third")
    sid = _shared(g)
    cid = _say(h, sid, "One").json["items"][0]["id"]
    assert _edit(g, sid, cid).status_code == 403 and _edit(client, sid, cid).status_code == 403   # the author of the review, an admin
    x = _edit(h, sid, cid, "One", True).json["items"][0]
    assert x["spoiler"] is True and x["edited"] == "" and x["body"] == "One"   # only the mark: not an edit
    x = _edit(h, sid, cid, " Two\x00 ").json["items"][0]
    assert x["body"] == "Two" and x["edited"] and x["spoiler"] is False
    assert [i["mine"] for i in _read(h, sid).json["items"]] == [True] and [i["mine"] for i in _read(g, sid).json["items"]] == [False]
    other = _shared(client)
    assert _edit(h, other, cid).status_code == 404
    _save(g, shared=False)
    assert _edit(h, sid, cid).status_code == 404


def test_a_notice_follows_the_comment(client):
    g, sid = _guest(client), _shared(client)
    post(g, "/api/shared/%s/comments" % sid, {"text": "He dies", "spoiler": True})
    cid = _read(g, sid).json["items"][0]["id"]
    assert _bell("owner")[0]["body"] == comments.COVERED      # never the words, not even to the author of the review
    with db() as c:
        assert "dies" not in c.execute("SELECT body FROM notices WHERE kind = 'comment'").fetchone()[0]
    _edit(g, sid, cid, "Nice", False)
    assert _bell("owner")[0]["body"] == "“Nice”" and len(_bell("owner")) == 1   # changed, not told twice
    _edit(g, sid, cid, "Nice, he dies", True)
    assert _bell("owner")[0]["body"] == comments.COVERED


def _reply(c, sid, parent, text="An answer"):
    return post(c, "/api/shared/%s/comments" % sid, {"text": text, "parent": parent})


def test_an_answer_belongs_to_a_comment_of_the_same_review(client):
    g, sid = _guest(client), _shared(client)
    a = _say(g, sid, "One").json["items"][0]["id"]
    b = _reply(client, sid, a).json["items"][1]
    assert b["parent"] == a and _read(g, sid).json["items"][0]["parent"] == 0
    other = _shared(g)
    far = _say(g, other, "Elsewhere").json["items"][0]["id"]
    for bad in (far, 999999):
        assert _reply(client, sid, bad).status_code == 404
    for bad in (-1, 2 ** 70, "1", True, None, [a]):
        assert _reply(client, sid, bad).status_code == 400
    assert len(_read(g, sid).json["items"]) == 2


def test_a_deleted_comment_leaves_its_answers_in_place(client):
    g, sid = _guest(client), _shared(client)
    a = _say(g, sid, "SECRET").json["items"][0]["id"]
    b = _reply(client, sid, a, "Two").json["items"][1]["id"]
    c = _reply(g, sid, b, "Three").json["items"][2]["id"]
    left = _drop(g, sid, a)
    assert left.json["items"][0] == {"id": a, "parent": 0, "gone": True} and b"SECRET" not in left.data
    with db() as x:
        assert x.execute("SELECT owner, body FROM review_comments WHERE id = ?", (a,)).fetchone() == ("", "")
    assert _cards(g)[0]["comments"] == 2                        # an empty place is not a comment
    for who in (g, client):                                       # nothing more can be done with it
        assert _drop(who, sid, a).status_code == 404 and _edit(who, sid, a).status_code == 404 and _reply(who, sid, a).status_code == 404
    _drop(client, sid, b)
    assert [i.get("gone", False) for i in _read(g, sid).json["items"]] == [True, True, False]
    assert _drop(g, sid, c).json["items"] == [] and _all() == 0   # the last answer takes the empty places with it


def test_a_deleted_user_leaves_the_answers_of_the_others(client):
    from conftest import OWNER_PW
    g, sid = _guest(client), _shared(client)
    a = _say(g, sid, "By guest").json["items"][0]["id"]
    _reply(client, sid, a, "Mine")
    _say(g, sid, "Alone")
    assert post(client, "/api/users/delete", {"username": "guest", "password": OWNER_PW}).json["ok"]
    items = _read(client, sid).json["items"]
    assert [i.get("gone", False) for i in items] == [True, False] and items[1]["body"] == "Mine"
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM review_comments WHERE owner = 'guest' OR body LIKE '%guest%'").fetchone()[0] == 0


def test_who_is_answered_is_told_so(client):
    g, h, sid = _guest(client), _guest(client, "third"), _shared(client)
    a = _say(g, sid, "One").json["items"][0]["id"]
    b = _say(h, sid, "Two").json["items"][1]["id"]
    _reply(h, sid, a, "To guest")
    assert _bell("guest")[0]["title"].startswith("third replied to you under owner's review of ") and _bell("guest")[0]["body"] == "“To guest”"
    mine = _reply(client, sid, b, "To third").json["items"][-1]["id"]
    assert _bell("third")[0]["title"].startswith("owner replied to you under their review of ")
    assert "also commented" in _bell("guest")[0]["title"]
    n = len(_bell("owner"))
    _reply(g, sid, mine, "To the author")
    assert _bell("owner")[0]["title"].startswith("guest replied to you under your review of ") and len(_bell("owner")) == n + 1   # one notice, not two
    _reply(g, sid, a, "To myself")
    assert not any(x["title"].startswith("guest") for x in _bell("guest"))


def test_a_review_that_is_private_again_hides_its_comments(client):
    g, sid = _guest(client), _shared(client)
    _say(g, sid)
    _save(client, shared=False)
    assert _read(g, sid).status_code == 404 and _read(client, sid).status_code == 404 and _say(g, sid).status_code == 404
    _save(client, shared=True, spoilers="no")
    assert len(_read(g, sid).json["items"]) == 1        # shared again: they are back
    assert post(client, "/api/settings/people", {"reviews": False}).json["ok"]
    assert _read(g, sid).status_code == 404 and _say(g, sid).status_code == 404 and _drop(g, sid, 1).status_code == 404


def test_comments_follow_their_review_and_go_with_it(client):
    g, sid = _guest(client), _shared(client)
    _say(g, sid)
    _save(client, body="A second look.", again=True, shared=True, spoilers="no")
    assert len(_read(g, sid).json["items"]) == 1        # an earlier review now, the same comments
    new = client.get("/api/item?key=101").json["reviews"]
    assert _read(g, new[0]["sid"]).json["items"] == []
    _say(g, new[0]["sid"], "Under the second")
    assert post(client, "/api/reviews/delete", {"ref": _ref(), "older": new[1]["id"]}).json["ok"]
    assert _all() == 1 and _read(g, sid).status_code == 404
    assert post(client, "/api/reviews/bulk", {"refs": [_ref()], "action": "delete"}).json["ok"]
    assert _all() == 0


def test_the_author_and_who_commented_are_told(client):
    g, h, sid = _guest(client), _guest(client, "third"), _shared(client)
    _say(g, sid, "The sound, yes.")
    n = _bell("owner")
    assert len(n) == 1 and n[0]["title"].startswith("guest commented on your review of ") and n[0]["body"] == "“The sound, yes.”" and n[0]["link"] == "#/review/%s/%d" % (sid, _read(client, sid).json["items"][0]["id"])   # on the comment
    assert _bell("guest") == []                          # never about your own words
    _say(h, sid, "Me too")
    assert "third also commented on owner's review of" in _bell("guest")[0]["title"] and len(_bell("owner")) == 2 and _bell("third") == []
    _say(client, sid, "Thanks")
    assert "owner also commented on their review of" in _bell("third")[0]["title"] and len(_bell("owner")) == 2
    cid = _read(client, sid).json["items"][1]["id"]
    _drop(h, sid, cid)
    assert len(_bell("owner")) == 1 and len(_bell("guest")) == 1   # a deleted comment takes its notices with it


def test_the_notices_can_be_switched_off(client):
    g, sid = _guest(client), _shared(client)
    assert "comments" in notify.RULES and notify.rules("owner")["comments"]["on"] is True
    notify.save_rules("owner", {"comments": {"on": False}}, [])
    _say(g, sid)
    assert _bell("owner") == []


def test_a_notice_says_only_what_can_still_be_read(client, monkeypatch):
    g, h, sid = _guest(client), _guest(client, "third"), _shared(client)
    _say(g, sid, "One")
    _say(h, sid, "Two")
    assert _bell("guest")[0]["body"] == "“Two”"
    post(client, "/api/reviews/bulk", {"refs": [_ref()], "action": "spoilers", "spoilers": "yes"})
    assert _bell("guest")[0]["body"] == "" and _bell("owner")[0]["body"] == "“Two”"   # covered: the author still reads it
    _say(h, sid, "He dies")
    assert _bell("guest")[0]["body"] == ""
    assert _bell("guest")[0]["title"]                      # covered, not gone: the review can still be opened
    _save(client, shared=False)
    assert _bell("owner") == [] and _bell("guest") == [] and notify.notices("guest", 0)[1] == 0   # 0.9.8: not even the names
    # the channels too: it may have waited for the end of the quiet hours
    sent = []
    monkeypatch.setattr(notify, "send", lambda url, title, body, local_ok=True: sent.append(body) or (True, "Sent"))
    monkeypatch.setattr(notify, "channels", lambda who, with_secret=False: [{"id": 1, "enabled": True, "url": "x", "name": "n"}])
    monkeypatch.setattr(notify, "in_quiet", lambda q, at=None: False)
    with db() as c:
        c.execute("UPDATE notices SET pending = '[1]', sent_at = '' WHERE owner = 'owner' AND kind = 'comment'")
        c.commit()
    notify.deliver("owner")
    assert sent == []                                      # 0.9.8: nothing leaves, title included
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM notices WHERE owner = 'owner' AND kind = 'comment' AND sent_at = ''").fetchone()[0] == 0   # and it is not tried again


def test_a_deleted_user_leaves_no_comments(client):
    from conftest import OWNER_PW
    g, sid = _guest(client), _shared(client)
    _say(g, sid)
    mine = _shared(g)
    _say(client, mine)
    assert _all() == 2 and "review_comments" in auth.USER_TABLES
    assert post(client, "/api/users/delete", {"username": "guest", "password": OWNER_PW}).json["ok"]
    assert _all() == 0 and _bell("owner") == []            # 0.9.8: nor a notice with their name


def test_the_photo_of_who_comments(client, monkeypatch):
    from reviewarr import routes_me
    g, sid = _guest(client), _shared(client)
    monkeypatch.setattr(routes_me, "send_photo", lambda name: ("photo", 200))
    assert client.get("/api/shared/photo/guest").status_code == 404
    _say(g, sid)
    assert client.get("/api/shared/photo/guest").status_code == 200
    _save(client, shared=False)
    assert client.get("/api/shared/photo/guest").status_code == 404 and not shared.seen("guest")


def test_the_table_comes_with_the_update(client):
    with db() as c:
        c.execute("DROP TABLE review_comments")
        c.commit()
    init_db()
    assert _all() == 0
    with db() as c:   # the first comments had no edit and no spoiler mark
        c.execute("DROP TABLE review_comments")
        c.execute("CREATE TABLE review_comments (id INTEGER PRIMARY KEY AUTOINCREMENT, sid TEXT NOT NULL, owner TEXT NOT NULL COLLATE NOCASE, body TEXT NOT NULL, at TEXT NOT NULL)")
        c.commit()
    sid = _shared(client)
    with db() as c:
        c.execute("INSERT INTO review_comments (sid, owner, body, at) VALUES (?, 'owner', 'Old', '2026-12-26T10:00:00+00:00')", (sid,))
        c.commit()
    init_db()
    x = _read(client, sid).json["items"][0]
    assert x["body"] == "Old" and x["spoiler"] is False and x["edited"] == "" and x["parent"] == 0
