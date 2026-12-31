"""0.9.8, security: reviews, drafts, comments, files brought in and notices, second round."""
import json
import os
import re
import urllib.error
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from conftest import OWNER, ROOT, post
from reviewarr import (arr, comments, images, importer, library, notify, plex, ratesync, reqlists, reqs, reviewlinks, shared, silo, tmdb)
from reviewarr.db import db, get_review
from reviewarr.settings import update_section
from test_v0818_import import _guest
from test_v086_external import world  # noqa: F401  (a fixture)
from test_v087_requests import _defaults
from test_v097_comments import _say, _shared
from test_v097_shared import _cards, _ref, _save


def _js(name):
    with open(os.path.join(ROOT, "src", "static", name), encoding="utf-8") as f:
        return f.read()


PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 30


def _draft(c, **kw):
    return post(c, "/api/drafts", dict({"ref": _ref(), "key": "101", "title": "", "body": "", "notes": "", "rating": None}, **kw))


def _drafts(ref=None):
    with db() as c:
        return c.execute("SELECT title, body, notes, rating, shared, spoilers FROM drafts WHERE ref = ?", (ref or _ref(),)).fetchall()


@pytest.fixture(autouse=True)
def _on():
    yield
    update_section("people", reviews=True)


# ---------------------------------------------------------------- who reads
def test_only_me_counts_while_sharing_is_switched_off(client):
    assert _save(client, shared=True, spoilers="no").json["ok"]
    update_section("people", reviews=False)
    assert _save(client, body="Something private.", shared=False).json["review"]["shared"] == 0
    assert _save(client, body="Not shared by this.", shared=True, spoilers="no").json["review"]["shared"] == 0
    update_section("people", reviews=True)
    assert not _cards(_guest(client))
    assert "people || all.some(r => r.shared)" in _js("myreviews.js")


def test_a_new_text_never_takes_the_address_and_the_comments_of_an_erased_one(client):
    g, sid = _guest(client), _shared(client)
    _say(g, sid)
    assert _save(client, title="", body="An older one, still there.", again=True, written="2020-01-01").json["ok"]
    update_section("people", reviews=False)
    assert _save(client, title="", body="", rating=5).json["review"]["shared"] == 0         # erased while sharing is off
    update_section("people", reviews=True)
    r = _save(client, title="", body="A new one.", shared=True, spoilers="no").json["review"]
    assert r["sid"] and r["sid"] != sid
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM review_comments").fetchone()[0] == 0


def test_an_answer_about_spoilers_is_not_undone_by_a_draft_or_an_old_page(client):
    assert _save(client, shared=True, spoilers="no").json["ok"]
    _draft(client, body="More words", shared=True, spoilers="no")
    r = post(client, "/api/reviews/bulk", {"refs": [_ref()], "action": "spoilers", "spoilers": "yes"})
    assert r.json["ok"] and _drafts()[0][5] == "yes"
    r = _save(client, body="More words", shared=True, spoilers="no", was_shared=True, was_spoilers="no")
    assert r.status_code == 409 and r.json["need"] == "covered" and get_review(_ref(), OWNER)["spoilers"] == "yes"
    assert _save(client, body="More words", shared=True, spoilers="no", was_shared=True, was_spoilers="yes").json["ok"]     # said again, knowing it
    src = _js("sharedreviews.js")
    assert "was_spoilers: E.wasSpoil" in src and 'r.need === "covered"' in _js("review.js")
    assert 'if (yes || !x.id || x.spoilers !== "yes")' in src                               # the page: the rule of the server


# ---------------------------------------------------------------- drafts
def test_the_draft_of_a_deleted_review_goes_with_it(client):
    assert _save(client, body="The first, private.", written="2020-01-01").json["ok"]
    assert _save(client, body="The second.", again=True).json["ok"]
    _draft(client, body="A change of the second", shared=True, spoilers="no")
    r = post(client, "/api/reviews/delete", {"ref": _ref()})
    assert r.json["ok"] and r.json["review"]["body"] == "The first, private." and not r.json["draft"] and not _drafts()


def test_a_draft_of_notes_alone_follows_its_review(client):
    assert _save(client, body="The first.", written="2020-01-01").json["ok"]
    _draft(client, notes="remember the train", body="", title="")
    assert _save(client, body="The second.", again=True).json["ok"]
    with db() as c:
        assert c.execute("SELECT notes FROM draft_more WHERE owner = ? AND target != 'again'", (OWNER,)).fetchall() == [("remember the train",)]


def test_an_answer_that_comes_late_touches_no_other_page():
    save, drop = _js("review.js"), _js("reviewstack.js")
    save = save[save.index("async function saveReview("):save.index("/* ---------- Posted on")]
    drop = drop[drop.index("async function rvDelete("):drop.index("/* My reviews keeps one row")]
    assert save.index("if (!here())") < save.index("rvAfter(") and drop.index("still()") < drop.index("rvAfter(")
    assert "saved in the meantime" not in save and '"/api/drafts"' in save                  # a refused text is not lost


# ---------------------------------------------------------------- comments
def test_a_notice_goes_when_the_review_has_no_words(client):
    g, sid = _guest(client), _shared(client)
    _say(g, sid)
    with db() as c:
        c.execute("UPDATE reviews SET title = '', body = '' WHERE owner = ?", (OWNER,))
        c.commit()
        key = c.execute("SELECT dkey FROM notices WHERE owner = ? AND kind = 'comment'", (OWNER,)).fetchone()[0]
    assert not comments.readable(key) and not comments.wrote("guest")


def test_the_comments_of_a_covered_review_come_with_its_words(client):
    g, sid = _guest(client), _shared(client)
    _say(g, sid)
    assert _save(client, shared=True, spoilers="yes").json["ok"]
    r = g.get("/api/shared/%s/comments" % sid)
    assert r.status_code == 403 and "items" not in r.json
    assert len(g.get("/api/shared/%s/comments?open=1" % sid).json["items"]) == 1
    assert len(client.get("/api/shared/%s/comments" % sid).json["items"]) == 1              # the author
    assert '"?open=1"' in _js("comments.js") and "cmStart(r.sid, cid, true)" in _js("sharedreviews.js")


# ---------------------------------------------------------------- titles of every alphabet
def test_titles_of_other_alphabets_are_told_apart():
    plain_title = importer.norm_title
    names = ["Сталкер", "Зеркало", "千と千尋の神隠し", "もののけ姫", "がらす", "からす", "Ορφέας", "الرسالة", "दंगल", "दगल"]
    assert len({plain_title(n) for n in names}) == len(names) and all(plain_title(n) for n in names)
    assert plain_title("Amélie!") == plain_title("AMELIE") == "amelie" and plain_title("Spider-Man: No Way  Home") == "spider man no way home"
    assert plain_title("!!!") == ""
    assert ratesync.norm_title("Зеркало") == plain_title("ЗЕРКАЛО")


def test_an_import_does_not_put_a_review_on_another_title(monkeypatch):
    items = {"1": {"key": "1", "title": "Зеркало", "year": 1975, "level": "movie", "ref": "a", "label": "x"},
             "2": {"key": "2", "title": "!!!", "year": 1975, "level": "movie", "ref": "b", "label": "y"}}
    monkeypatch.setitem(library.lib, "items", items)
    loc = importer.Local.__new__(importer.Local)
    loc.by_title = {}
    for i in items.values():
        p = importer.norm_title(i["title"])
        if p:
            loc.by_title.setdefault(p, []).append(i)
    loc.by_imdb, loc.by_tmdb = {}, {}
    rec = {"imdb": "", "tmdb": 0, "kind": "movie", "year": 1975}
    assert loc.find(dict(rec, title="Зеркало"))["key"] == "1"
    assert loc.find(dict(rec, title="Сталкер")) is None and loc.find(dict(rec, title="???")) is None


def test_the_rows_of_two_titles_are_not_joined(client):
    from test_v0818_import import _send
    j = _send(client, "Title,Year,Rating\nСталкер,1979,8\nЗеркало,1979,3\n???,1979,5\n!!!,1979,6\n", "mine.csv").json
    assert j["counts"]["titles"] == 4 if "titles" in j["counts"] else j["rows"] == 4
    e = importer.pending(OWNER)
    assert len(importer.records(e)) == 4


def test_the_skips_of_ordinary_titles_keep_their_name():
    assert ratesync._own_id("Amélie", "2001") == "lb:am lie:2001" and ratesync._own_id("Heat", "1995") == "lb:heat:1995"
    assert ratesync._own_id("Сталкер", "1979") != ratesync._own_id("Зеркало", "1979")


# ---------------------------------------------------------------- lists
def test_a_suspended_list_is_the_same_however_it_is_written(client, monkeypatch):
    monkeypatch.setattr(reqlists, "available", lambda: {k: True for k in reqlists.PROVIDERS})
    _guest(client)
    i = reqlists.add("guest", "tmdb", "77", None)
    with db() as c:
        c.execute("UPDATE request_lists SET suspended = '2026-01-01', deleted = 1 WHERE id = ?", (i,))
        c.commit()
    assert reqlists.add("guest", "tmdb", "077", None) == i
    k = reqlists.add("guest", "anilist", "Someone", None)
    with pytest.raises(ValueError, match="already linked"):
        reqlists.add("guest", "anilist", "someOne", None)
    assert k != i


# ---------------------------------------------------------------- notices
def test_what_a_slow_channel_did_not_try_waits(client, monkeypatch):
    t = {"now": 0.0}
    monkeypatch.setattr(notify, "in_quiet", lambda *a: False)
    monkeypatch.setattr(notify, "channels", lambda who, full=False: [{"id": 5, "enabled": True, "url": "x", "name": "c", "kind": "ntfy"}])
    monkeypatch.setattr(notify, "mark_channel", lambda *a: None)
    monkeypatch.setattr(notify.time, "monotonic", lambda: t["now"])
    ok, tried = {"v": False}, []

    def send(url, title, body, local_ok=True):
        tried.append(title)
        t["now"] += 0 if ok["v"] else 15
        return ok["v"], "no"
    monkeypatch.setattr(notify, "send", send)
    at, old = datetime.now(timezone.utc).isoformat(timespec="seconds"), (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(timespec="seconds")
    with db() as c:
        c.execute("DELETE FROM notices")
        c.executemany("INSERT INTO notices (owner, at, kind, title, body, link, dkey, pending, app, read) VALUES (?,?,'news',?,'b','',?,'[5]',1,0)",
                      [(OWNER, at, "A", "k:1"), (OWNER, at, "B", "k:2"), (OWNER, old, "C", "k:3")])
        c.commit()
    notify.deliver(OWNER)
    assert tried == ["A"]
    with db() as c:
        assert c.execute("SELECT title FROM notices WHERE sent_at = ''").fetchall() == [("B",)]     # C waited for two days: given up
    ok["v"] = True
    notify.deliver(OWNER)
    assert tried == ["A", "B"]


# ---------------------------------------------------------------- requests
def test_an_answer_lost_by_radarr_does_not_make_it_somebody_elses(client, world, monkeypatch):  # noqa: F811
    there, added = set(), {}
    monkeypatch.setattr(arr, "configured", lambda app: True)
    monkeypatch.setattr(arr, "has", lambda app, i: i in there)
    monkeypatch.setattr(arr, "_series_ids", lambda: [])
    monkeypatch.setattr(tmdb, "tv_tvdb", lambda tid: "8500")
    monkeypatch.setattr(arr, "added_at", lambda app, i: added.get(i), raising=False)

    def add(i, *a, **k):
        there.add(i)
        added[i] = datetime.now(timezone.utc)
        raise urllib.error.URLError("timed out")
    monkeypatch.setattr(arr, "sonarr_add", add)
    _defaults(client)
    g = _guest(client)
    rid = post(g, "/api/requests", {"key": "tmdb:tv:500", "seasons": [1]}).json["id"]
    r = post(client, "/api/requests/%d/approve" % rid, {})
    assert r.status_code == 502, r.json
    assert post(client, "/api/requests/%d/approve" % rid, {}).json["ok"]
    r = reqs.get(rid)
    assert r["state"] == "approved" and r["arr_id"] == 8500
    with db() as c:      # added there at another time: the admin's own
        c.execute("UPDATE requests SET state = 'pending', adding = '2020-01-01T00:00:00+00:00' WHERE id = ?", (rid,))
        c.commit()
    post(client, "/api/requests/%d/approve" % rid, {})
    assert reqs.get(rid)["state"] == "available" and not reqs.get(rid)["arr_id"]


def test_when_a_title_was_added(monkeypatch):
    monkeypatch.setattr(arr, "_get", lambda app, path, **k: [{"tmdbId": 5, "added": "2026-12-01T10:00:00Z"}, {"tmdbId": 6}])
    assert arr.added_at("radarr", 5) == datetime(2026, 12, 1, 10, tzinfo=timezone.utc) and arr.added_at("radarr", 7) is None


def test_me_too_asks_the_permission_of_the_title(client, monkeypatch):
    g = _guest(client)
    with db() as c:
        c.execute("INSERT INTO requests (kind, ext_id, title, owner, at, app, perm) VALUES ('show', 900, 'An anime', ?, '2026-01-01', 'sonarr', 'anime')", (OWNER,))
        rid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        c.commit()
    _defaults(client, anime=False, see_others=True)
    r = post(g, "/api/requests/%d/vote" % rid, {"on": True, "key": "tmdb:tv:900"})
    assert r.status_code == 403
    _defaults(client, anime=True, see_others=True)
    assert post(g, "/api/requests/%d/vote" % rid, {"on": True, "key": "tmdb:tv:900"}).json["ok"]


# ---------------------------------------------------------------- pictures
@pytest.mark.parametrize("mod", ["plex", "jellyfin", "silo", "tmdb"])
def test_a_picture_is_known_by_its_bytes(monkeypatch, mod):
    from reviewarr import jellyfin

    class A:
        headers = {"Content-Type": "image/jpeg"}
        body = b"<html>a page of error</html>"
        __enter__ = lambda s: s
        __exit__ = lambda s, *a: None

        def read(self, n=0):
            return self.body
    m = {"plex": plex, "jellyfin": jellyfin, "silo": silo, "tmdb": tmdb}[mod]
    monkeypatch.setattr(m, "_urlopen", lambda *a, **k: A())
    update_section("integrations", plex_url="http://192.168.1.5:1", jellyfin_url="http://192.168.1.5:2", silo_url="http://192.168.1.5:3")
    monkeypatch.setattr(silo.SERVER, "_catalog_item", lambda *a, **k: {"poster_url": "/api/v2/images/x.jpg"})
    call = {"plex": lambda: plex.fetch_image("/library/metadata/1/thumb/2", 10, 10), "tmdb": lambda: tmdb.fetch_image("/abc.jpg", "w342"),
            "jellyfin": lambda: jellyfin.SERVER.fetch_image("a" * 32, "poster", 10, 10), "silo": lambda: silo.SERVER.fetch_image("movie-tt1", "poster", 10, 10)}[mod]
    try:
        with pytest.raises(ValueError, match="not an image"):
            call()
        A.body = PNG
        assert call() == PNG
    finally:
        update_section("integrations", plex_url="", jellyfin_url="", silo_url="")


def test_a_picture_is_sent_as_what_it_is(client, tmp_path):
    f = tmp_path / "x.jpg"
    f.write_bytes(PNG)
    assert images.type_of(str(f)) == "image/png"
    f.write_bytes(b"??")
    assert images.type_of(str(f)) == "image/jpeg"
    for name in ("routes.py", "routes_notify.py", "routes_media.py"):
        with open(os.path.join(ROOT, "src", "reviewarr", name), encoding="utf-8") as h:
            assert not re.search(r"send_file\(f, mimetype=\"image", h.read()), name


def test_a_photo_never_leaves_as_it_was():
    app, acc = _js("channels.js"), _js("account.js")   # 0.9.9: moved out of app.js
    up = app[app.index("async function uploadIcon("):app.index("function iconModal(")]
    assert "await redraw(file" in up and 'fd.append("file", file)' not in up
    assert "|| f)" not in acc and ": file)" not in acc[acc.index("async function avatarSquare("):]


def test_the_ratings_file_is_replaced_whole(client, monkeypatch):
    ratesync.store(OWNER, b"old", "a.csv")
    monkeypatch.setattr(os, "replace", lambda *a: (_ for _ in ()).throw(OSError("full")))
    with pytest.raises(OSError):
        ratesync.store(OWNER, b"new", "b.csv")
    monkeypatch.undo()
    with open(ratesync.path_of(OWNER), "rb") as f:
        assert f.read() == b"old"
    ratesync.remove(OWNER)


# ---------------------------------------------------------------- odd values
def test_values_of_another_kind_are_no_server_error(client):
    assert reviewlinks.save({}, {"custom": {"a": 1}, "sections": {"imdb": [[1], "movie"]}})["review_buttons"]["custom"] == []
    with pytest.raises(ValueError):
        reviewlinks.check_url(7)
    assert reviewlinks.save({}, {"custom": [{"name": "X", "url": "https://x.example/{title}", "sections": 5}]})["review_buttons"]["custom"][0]["sections"] == []
    assert importer.plan_of({"²": "title", "9" * 5000: "title", "1": "title"}) == {1: "title"}
    assert importer.clean_markup("a &#" + "9" * 5000 + "; b").startswith("a ")
    for port in ("²", "9" * 5000):
        with pytest.raises(notify.ChannelError):
            notify.build_url("email", {"server": "smtp.example.com", "port": port, "user": "u", "password": "p", "to": "a@example.com"}, True)
    assert post(client, "/api/notify/rules", {"rules": {"news": {"channels": ["²", "9" * 5000]}}}).status_code == 200
    for day in ("9999-12-31", "0001-01-01"):
        assert client.get("/api/calendar?start=" + day).status_code == 400


def test_a_year_that_cannot_be_is_no_server_error(client):
    for y in ("0000", "9999", "2024"):
        assert client.get("/api/stats?period=" + y).status_code == 200


def test_a_file_left_half_way_does_not_stay_in_memory(client, monkeypatch):
    from reviewarr import scheduler
    importer.read(OWNER, b"Title,Year,Rating\nHeat,1995,8\n", "a.csv")
    importer._pending[OWNER]["at"] -= importer.KEEP_FOR + 60
    monkeypatch.setitem(scheduler._tidied, "at", 0)
    scheduler.tidy_memory()
    assert OWNER not in importer._pending


def test_a_line_of_an_exported_review_is_never_a_formula():
    from reviewarr.routes import _cell
    assert _cell("Nice film\n=1+1") == "Nice film\n'=1+1" and _cell("a\r\n  @x") == "a\r\n  '@x" and _cell("two\nlines = fine") == "two\nlines = fine"
