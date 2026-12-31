"""0.9.9: the same review on two pages or devices (otherpage.js): newer words are never replaced without asking; a Diary page and
a preference the server could not take are sent again."""
from pathlib import Path

from conftest import post
from reviewarr import stats
from reviewarr.db import db

STATIC = Path(stats.__file__).parents[1] / "static"
REF = "tt7000001"


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def ref_of(client):
    return client.get("/api/item?key=101").json["ref"]


def later(table, ref, at="2030-01-01T00:00:00+00:00"):
    with db() as c:   # the clock counts whole seconds: the other device saved later
        c.execute("UPDATE %s SET updated = ? WHERE ref = ?" % table, (at, ref))
        c.commit()


def test_a_review_never_replaces_newer_words(client):
    ref = ref_of(client)
    r = post(client, "/api/reviews", {"ref": ref, "key": "101", "title": "T", "body": "First words", "rating": 7, "seen": ""}).json
    assert r["ok"]
    seen = r["review"]["updated"]
    assert post(client, "/api/reviews", {"ref": ref, "key": "101", "title": "T", "body": "Words of the phone", "rating": 8, "seen": seen}).json["ok"]
    later("reviews", ref)
    old = post(client, "/api/reviews", {"ref": ref, "key": "101", "title": "T", "body": "Words of the computer", "rating": 7, "seen": seen})
    assert old.status_code == 409 and old.json["need"] == "newer" and old.json["newer"]["body"] == "Words of the phone" and old.json["newer"]["rating"] == 8
    assert client.get("/api/item?key=101").json["review"]["body"] == "Words of the phone"
    # the same words again (the first answer was lost), and the user's choice to keep these
    assert post(client, "/api/reviews", {"ref": ref, "key": "101", "title": "T", "body": "Words of the phone", "rating": 8, "seen": seen}).json["ok"]
    now = client.get("/api/item?key=101").json["review"]["updated"]
    assert post(client, "/api/reviews", {"ref": ref, "key": "101", "title": "T", "body": "Words of the computer", "rating": 7, "seen": now}).json["ok"]


def test_an_earlier_review_too_and_a_new_one_is_always_free(client):
    ref = ref_of(client)
    post(client, "/api/reviews", {"ref": ref, "key": "101", "body": "One", "rating": 7, "written": "2026-01-02"})
    assert post(client, "/api/reviews", {"ref": ref, "key": "101", "body": "Two", "again": True, "seen": "long ago"}).json["ok"]
    old = client.get("/api/item?key=101").json["reviews"][1]
    bad = post(client, "/api/reviews", {"ref": ref, "key": "101", "body": "Three", "older": old["id"], "seen": "2020-01-01T00:00:00+00:00"})
    assert bad.status_code == 409 and bad.json["newer"]["body"] == "One"
    assert post(client, "/api/reviews", {"ref": ref, "key": "101", "body": "Three", "older": old["id"], "seen": old["updated"]}).json["ok"]


def test_a_draft_never_replaces_a_newer_one(client):
    ref = ref_of(client)
    d = {"ref": ref, "key": "101"}
    at = post(client, "/api/drafts", dict(d, body="Morning", seen="")).json["at"]
    assert client.get("/api/item?key=101").json["draft"]["updated"] == at   # what the page is told is what is stored
    later("drafts", ref)
    r = post(client, "/api/drafts", dict(d, body="Computer", seen=at))
    assert r.status_code == 409 and r.json["need"] == "newer" and r.json["draft"]["body"] == "Morning"
    assert post(client, "/api/drafts", dict(d, body="Morning", seen=at)).json["ok"]   # the same words
    now = client.get("/api/item?key=101").json["draft"]["updated"]
    assert post(client, "/api/drafts", dict(d, body="Computer", seen=now)).json["ok"]
    assert post(client, "/api/drafts", dict(d, body="Without saying", seen=5)).json["ok"]   # not a date: as before


def test_the_other_version_is_only_ever_ones_own(client):
    ref = ref_of(client)
    with db() as c:
        c.execute("INSERT INTO drafts (owner, ref, item_key, label, level, title, body, notes, rating, updated) VALUES ('someone-else',?,'101','x','movie','','Their secret','',NULL,'2030-01-01')", (ref,))
        c.commit()
    r = post(client, "/api/drafts", {"ref": ref, "key": "101", "body": "Mine", "seen": ""})
    assert r.json["ok"] and "secret" not in r.get_data(as_text=True)


def test_nothing_without_signing_in(anon):
    for path in ("/api/drafts", "/api/reviews"):
        assert anon.post(path, json={"ref": REF, "body": "x", "seen": ""}, headers={"X-CSRF-Token": anon.csrf}).status_code == 401


def test_the_page_says_which_version_it_was_opened_with():
    js, rv = read("otherpage.js"), read("review.js")
    assert "data.seen = e.seenDraft" in js and "data.seen = e.seenReview" in js
    assert "opReview(e, data)" in rv and "opDraft(e, data" in rv and "E.clash && !await opDraftAsk()" in rv
    assert 'api("/api/drafts", ' not in rv and 'api("/api/reviews", ' not in rv   # no way around it


def test_diary_pages_and_preferences_are_sent_again():
    dy, app = read("diarypage.js"), read("app.js")
    assert "if (r.away)" in dy and 'keepUnsent(key, { path: "/api/diary/page"' in dy and 'UNSENT.get("diary|" + v.day)' in dy
    assert 'keepUnsent("prefs"' in app and 'if (!UNSENT.has("prefs")) UI' in app
