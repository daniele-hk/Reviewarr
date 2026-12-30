"""0.9.8, security: a review made private stays so, words with spoilers wait for who asks, notices end with what they are about,
Share and Delete touch only the review the page showed, Fix match gives back only what it moved."""
import sqlite3
from contextlib import closing

import pytest

from conftest import OWNER, post
from reviewarr import comments, fixmatch, history, importer, library, notify, playlog, reviewstack, shared, tmdb
from reviewarr.db import db, get_review
from reviewarr.settings import update_section
from test_v0813_fixmatch import ULTRA, _fake_tmdb, _install
from test_v0818_import import _guest
from test_v097_comments import _bell, _read, _say, _shared
from test_v097_shared import _cards, _ref, _save


@pytest.fixture(autouse=True)
def _no_tmdb(monkeypatch):
    monkeypatch.setattr(tmdb, "key", lambda: "")
    update_section("people", reviews=True)
    yield
    update_section("people", reviews=True)


def _bulk(c, action, **kw):
    return post(c, "/api/reviews/bulk", dict({"refs": [_ref()], "action": action}, **kw))


def _draft(c, **kw):
    return post(c, "/api/drafts", dict({"ref": _ref(), "key": "101", "title": "", "body": "Being written.", "rating": 7}, **kw))


# ---------------------------------------------------------------- private again
def test_only_me_reaches_the_drafts(client):
    _shared(client)
    _draft(client, shared=True, spoilers="no")
    _draft(client, shared=True, spoilers="no", again=True)
    assert _bulk(client, "share", shared=False).json["ok"]
    j = client.get("/api/item?key=101").json
    assert j["draft"]["shared"] == 0 and j["more_drafts"]["again"]["shared"] == 0 and j["draft"]["body"] == "Being written."


def test_a_page_left_open_does_not_share_it_again(client):
    g, sid = _guest(client), _shared(client)
    _bulk(client, "share", shared=False)
    old = {"shared": True, "spoilers": "no", "was_shared": True}   # what the open page still sends
    _draft(client, **old)
    assert client.get("/api/item?key=101").json["draft"]["shared"] == 0
    r = _save(client, "Changed a word.", **old)
    assert r.status_code == 409 and r.json["need"] == "share" and g.get("/api/shared/" + sid).status_code == 404
    assert get_review(_ref(), OWNER)["body"] != "Changed a word."
    assert _save(client, "Changed a word.", shared=True, spoilers="no", was_shared=False).json["review"]["shared"] == 1   # chosen again: shared


def test_the_same_for_an_earlier_review(client):
    _save(client, "First.", written="2024-03-12", shared=True, spoilers="no")
    r = _save(client, "Second.", again=True, shared=False).json
    rid = next(x["id"] for x in r["stack"] if x["id"])
    _bulk(client, "share", shared=False)
    r = _save(client, "First, changed.", older=rid, shared=True, spoilers="no", was_shared=True)
    assert r.status_code == 409 and not any(x["shared"] for x in reviewstack.stack(OWNER, _ref()))


# ---------------------------------------------------------------- spoilers wait for who asks
def test_a_covered_review_sends_no_words(client):
    g = _guest(client)
    sid = _save(client, "They all die.", title="The death of Paul", shared=True, spoilers="yes").json["review"]["sid"]
    assert "Paul" not in g.get("/api/item?key=101").get_data(as_text=True)
    r = g.get("/api/shared/" + sid)
    assert r.json["covered"] is True and r.json["title"] == r.json["body"] == "" and "die" not in r.get_data(as_text=True)
    r = g.get("/api/shared/" + sid + "?open=1").json
    assert r["body"] == "They all die." and r["title"] == "The death of Paul"
    assert client.get("/api/shared/" + sid).json["body"] == "They all die."       # its author reads it at once
    _bulk(client, "spoilers", spoilers="no")
    assert g.get("/api/shared/" + sid).json["body"] == "They all die." and _cards(g)[0]["title"] == "The death of Paul"


def test_a_covered_comment_sends_no_words(client):
    g, sid = _guest(client), _shared(client)
    post(g, "/api/shared/%s/comments" % sid, {"text": "He dies", "spoiler": True})
    r = _read(client, sid)
    c = r.json["items"][0]
    assert c["spoiler"] and c["body"] is None and "dies" not in r.get_data(as_text=True)
    assert _read(g, sid).json["items"][0]["body"] == "He dies"                      # who wrote it
    url = "/api/shared/%s/comments/%d/words" % (sid, c["id"])
    assert client.get(url).json == {"ok": True, "body": "He dies"}
    assert client.get("/api/shared/%s/comments/%d/words" % (sid, 2 ** 60)).status_code == 404
    assert client.get("/api/shared/%s/comments/%d/words" % (sid, c["id"] + 1)).status_code == 404
    assert client.get("/api/shared/%s/comments/%d/words" % ("0" * 16, c["id"])).status_code == 404   # of another review
    _bulk(client, "share", shared=False)
    assert client.get(url).status_code == 404 and g.get(url).status_code == 404


def test_the_words_of_a_comment_need_a_sign_in(anon):
    assert anon.get("/api/shared/%s/comments/1/words" % ("a" * 16)).status_code == 401


# ---------------------------------------------------------------- notices
@pytest.mark.parametrize("how", ["private", "deleted", "off", "author"])
def test_no_notice_names_who_took_the_review_back(client, monkeypatch, how):
    from conftest import OWNER_PW
    g, h = _guest(client), _guest(client, "third")
    sid = _shared(g)
    _say(h, sid, "One")
    _say(client, sid, "Two")
    assert "guest" in _bell("third")[0]["title"] and notify.notices("third", 0)[1] == 1
    with db() as c:
        c.execute("UPDATE notices SET pending = '[1]', sent_at = '' WHERE kind = 'comment'")
        c.commit()
    if how == "private":
        assert _bulk(g, "share", shared=False).json["changed"] == 1
    elif how == "deleted":
        assert _bulk(g, "delete").json["changed"] == 1
    elif how == "off":
        update_section("people", reviews=False)
    else:
        assert post(client, "/api/users/delete", {"username": "guest", "password": OWNER_PW}).json["ok"]
    assert _bell("third") == [] and notify.notices("third", 0)[1] == 0
    sent = []
    monkeypatch.setattr(notify, "send", lambda url, title, body, local_ok=True: sent.append(title) or (True, "Sent"))
    monkeypatch.setattr(notify, "channels", lambda who, with_secret=False: [{"id": 1, "enabled": True, "url": "x", "name": "n"}])
    monkeypatch.setattr(notify, "in_quiet", lambda q, at=None: False)
    notify.deliver("third")
    assert sent == []


def test_shared_again_the_notices_come_back(client):
    g, sid = _guest(client), _shared(client)
    _say(g, sid)
    _bulk(client, "share", shared=False)
    assert _bell(OWNER) == []
    _bulk(client, "share", shared=True, spoilers="no")
    assert len(_bell(OWNER)) == 1


# ---------------------------------------------------------------- another text, another review
def test_an_imported_text_starts_as_a_review_of_its_own(client):
    g, sid = _guest(client), _shared(client)
    _say(g, sid)
    it = library.find("101", _ref())
    importer._write(OWNER, it, ("", "From the file.", 5, "2025-01-02"), get_review(_ref(), OWNER), True)
    r = get_review(_ref(), OWNER)
    assert r["body"] == "From the file." and (r["shared"], r["spoilers"], r["sid"]) == (0, "", "") and _bell(OWNER) == []
    _bulk(client, "share", shared=True, spoilers="later")
    c = _cards(g)[0]
    assert c["sid"] != sid and c["comments"] == 0 and c["spoilers"] == "" and c["start"] == ""


def test_an_import_of_the_same_text_changes_nothing(client):
    g, sid = _guest(client), _shared(client)
    _say(g, sid)
    r = get_review(_ref(), OWNER)
    importer._write(OWNER, library.find("101", _ref()), (r["title"], r["body"], 5, "2025-01-02"), r, True)
    r = get_review(_ref(), OWNER)
    assert (r["shared"], r["spoilers"], r["sid"]) == (1, "no", sid) and len(_read(g, sid).json["items"]) == 1


def test_words_erased_and_written_anew_are_another_review(client):
    g, sid = _guest(client), _shared(client)
    _say(g, sid)
    assert _save(client, body="", title="", rating=6).json["ok"]
    r = _save(client, body="Another one.", shared=True, spoilers="yes").json["review"]
    assert r["sid"] and r["sid"] != sid and g.get("/api/shared/%s/comments?open=1" % r["sid"]).json["items"] == []
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM review_comments").fetchone()[0] == 0


# ---------------------------------------------------------------- the review the page showed
def _newer(ref):
    with db() as c:   # changed from another page, later than the second the tests run in
        c.execute("UPDATE reviews SET body = 'Written later.', updated = '2031-01-01T00:00:00+00:00' WHERE ref = ?", (ref,))
        c.commit()


def test_a_stale_delete_changes_nothing(client):
    seen = _save(client).json["review"]["updated"]
    _newer(_ref())
    r = post(client, "/api/reviews/delete", {"ref": _ref(), "seen": seen})
    assert r.status_code == 409 and "Reload" in r.json["msg"] and get_review(_ref(), OWNER)["body"] == "Written later."
    assert post(client, "/api/reviews/delete", {"ref": _ref(), "seen": "2031-01-01T00:00:00+00:00"}).json["ok"]
    assert get_review(_ref(), OWNER) is None


def test_a_stale_selection_leaves_the_changed_one_alone(client):
    g = _guest(client)
    seen = {_ref(): _save(client).json["review"]["updated"]}
    _newer(_ref())
    r = _bulk(client, "share", shared=True, spoilers="no", seen=seen).json
    assert (r["changed"], r["stale"]) == (0, 1) and _cards(g) == []
    r = _bulk(client, "delete", seen=seen).json
    assert (r["changed"], r["stale"]) == (0, 1) and get_review(_ref(), OWNER)
    seen = {_ref(): "2031-01-01T00:00:00+00:00"}
    assert _bulk(client, "share", shared=True, spoilers="no", seen=seen).json["changed"] == 1
    assert _bulk(client, "share", shared=False, seen={_ref(): "x"}).json["changed"] == 1 and _cards(g) == []   # Only me: always


# ---------------------------------------------------------------- Fix match
def _rows():
    with db() as c:
        return {t: sorted(c.execute("SELECT %s FROM %s" % (cols, t)).fetchall()) for t, cols in (
            ("reviews", "owner, ref, body"), ("review_older", "id, owner, ref, body"), ("notes", "id, owner, ref"), ("tags", "owner, ref, tag"), ("drafts", "owner, ref, body"))}


def test_fix_match_and_back_leaves_everybodys_rows_where_they_were(client, monkeypatch):
    items = _install()
    _fake_tmdb(monkeypatch)
    mine, there = items[ULTRA]["ref"], "tt9471678"
    with db() as c:
        def rev(who, ref, body):
            c.execute("INSERT INTO reviews (owner, ref, level, label, title, body, rating, created, updated) VALUES (?,?,'movie','x','',?,7,'2025-01-01','2025-01-01')", (who, ref, body))
        rev("owner", mine, "On the badly matched one")
        rev("anna", there, "Anna, on the real one")              # reviewed the right title, before the match
        rev("both", mine, "Both, first")
        rev("both", there, "Both, second")
        for who, ref in (("both", mine), ("both", there), ("anna", there), ("owner", mine)):
            c.execute("INSERT INTO review_older (owner, ref, body, created) VALUES (?,?,'older','2024-01-01')", (who, ref))
            c.execute("INSERT INTO notes (owner, ref, body, created, updated) VALUES (?,?,'n','','')", (who, ref))
            c.execute("INSERT INTO tags (owner, ref, tag) VALUES (?,?,'tag')", (who, ref))
        c.commit()
    before = _rows()
    assert post(client, "/api/match/fix", {"key": ULTRA, "q": there, "kind": "movie"}).json["ok"]
    assert get_review(there, "owner")["body"] == "On the badly matched one"      # the reviews follow the match
    assert post(client, "/api/match/fix", {"key": ULTRA, "reset": True}).json["ok"]
    assert _rows() == before


def test_the_reviews_of_the_seasons_follow_their_show(client, monkeypatch):
    items = _install()
    _fake_tmdb(monkeypatch)
    monkeypatch.setattr(fixmatch, "lookup", lambda q, level: {"imdb": "tt7777777", "tmdb": "77", "tvdb": "", "mal": 0, "kind": "show", "title": "Ultraman", "year": 2024,
                                                              "genres": [], "anime": False, "source": "imdb"})
    s1 = items[ULTRA + "~s1"]["ref"]
    with db() as c:
        c.execute("INSERT INTO reviews (owner, ref, level, label, title, body, created, updated) VALUES ('owner', ?, 'season', 'x', '', 'Season one', '', '')", (s1,))
        c.commit()
    assert post(client, "/api/match/fix", {"key": ULTRA, "q": "tt7777777", "kind": "show"}).json["ok"]
    now = library.lib["items"][ULTRA + "~s1"]["ref"]
    assert now == "tt7777777:s1" and get_review(now, "owner")["body"] == "Season one"
    assert post(client, "/api/match/fix", {"key": ULTRA, "reset": True}).json["ok"]
    assert library.lib["items"][ULTRA + "~s1"]["ref"] == s1 and get_review(s1, "owner")["body"] == "Season one"


# ---------------------------------------------------------------- plays of two people
def _play(c, rid, uid, source, started, server="plex", est=0, watched=1, imported=""):
    c.execute("INSERT INTO plays (row_id, user_id, source, server_type, media_type, rating_key, title, started, duration, stopped, watched, percent, est, dup, imported) "
              "VALUES (?,?,?,?,'movie','101','Dune',?,6000,?,?,99,?,0,?)", (rid, uid, source, server, started, started + 6000, watched, est, imported))


def _dups():
    with closing(playlog.hdb()) as c:
        playlog.mark_dups(c)
        c.commit()
        c.row_factory = sqlite3.Row
        return {r["row_id"]: r["dup"] for r in c.execute("SELECT row_id, dup FROM plays")}


def test_a_play_never_hides_the_one_of_somebody_else(client, monkeypatch):
    monkeypatch.setattr(history, "owners", lambda: {"plex:1": "Anna", "501": "Anna", "jellyfin:b": "Berto", "plex:2": "Berto"})
    with closing(playlog.hdb()) as c:
        _play(c, 1, "501", "tautulli", 1000000)
        _play(c, 2, "jellyfin:b", playlog.SOURCE, 1000300, "jellyfin")            # five minutes later, another person
        _play(c, 3, "plex:1", playlog.SOURCE, 1000100)                            # Anna's own copy: one play
        _play(c, 4, "plex:2", playlog.SOURCE, 1000400, est=1)                     # Berto's mark of his own evening
        _play(c, 5, "plex:9", playlog.SOURCE, 1000200)                            # nobody knows whose: joined, as before
        c.commit()
    assert _dups() == {1: 0, 2: 0, 3: 1, 4: 1, 5: 1}


def test_an_import_skips_only_the_plays_of_the_same_person(client, monkeypatch):
    _guest(client, "berto")
    monkeypatch.setattr(history, "_source", lambda: "tautulli")
    monkeypatch.setattr(history, "owners", lambda: {"plex:1": OWNER})
    with closing(playlog.hdb()) as c:
        _play(c, 1, "plex:1", playlog.SOURCE, 1000000)
        _play(c, 2, "77", "tautulli", 1000300)
        c.commit()
    assert history._pending("tautulli", {"77": "rv:berto"}) == 1 and history._pending("tautulli", {"77": "rv:" + OWNER}) == 0
    assert history.run_import({"77": "berto"}, OWNER)["imported"] == 1
