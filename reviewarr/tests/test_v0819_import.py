"""0.8.19: Library sync › Reviews. Reviews can bring their own rating without the other
ratings, the review's own title can be changed in the list before the import (kept whatever the ticks), each row has
the date it will get."""
import pytest

from conftest import post
from reviewarr import importer, library, tmdb
from reviewarr.db import get_review
from test_v0818_import import LB_RATINGS, LB_REVIEWS, _guest, _send, _wait, _zip


@pytest.fixture(autouse=True)
def _no_tmdb(monkeypatch):
    monkeypatch.setattr(tmdb, "key", lambda: "")
    importer._pending.clear()
    importer._jobs.clear()


def _lb(client):
    j = _send(client, _zip({"reviews.csv": LB_REVIEWS, "ratings.csv": LB_RATINGS}), "letterboxd.zip").json
    assert j["ok"]
    return j


def _ids(client, opts, edits=None):
    p = post(client, "/api/import/preview", {"options": opts, "edits": edits or {}}).json
    return p, {r["title"]: r for r in p["rows"]}


def test_reviews_can_bring_only_their_own_rating(client):
    j = _lb(client)
    assert j["counts"]["review_ratings"] == 2 and j["options"]["review_ratings"]
    opts = dict(j["options"], titles=False, ratings=False, review_ratings=True)
    _p, rows = _ids(client, opts)
    assert rows["Past Lives"]["rating"] == 9 and "Perfect Days" not in rows   # a rating without a review stays out
    post(client, "/api/import/start", {"options": opts})
    assert _wait(client)["report"]["new"] == 2
    assert get_review(library.lib["items"]["102"]["ref"], "owner")["rating"] == 9
    assert get_review(library.lib["items"]["105"]["ref"], "owner") is None


def test_reviews_alone_still_come_without_a_rating(client):
    j = _lb(client)
    opts = dict(j["options"], titles=False, ratings=False, review_ratings=False)
    post(client, "/api/import/start", {"options": opts})
    _wait(client)
    assert get_review(library.lib["items"]["102"]["ref"], "owner")["rating"] is None


def test_a_review_title_changed_in_the_list_is_the_one_imported(client):
    j = _lb(client)
    opts = dict(j["options"], titles=False)
    p, rows = _ids(client, opts)
    pl, dune = rows["Past Lives"], rows["Dune: Part Two"]
    assert pl["rtitle"] == "A quiet ache" and pl["day"] == "2024-03-12" and pl["review"]
    assert rows["Perfect Days"]["review"] is False and rows["Perfect Days"]["day"] == "2024-06-01"
    # the program's title was a word too short: the user writes the whole first sentence; the text loses it once
    edits = {pl["id"]: "A quiet ache. Two people", dune["id"]: "  A   spectacle\nafter all  "}
    _p, rows = _ids(client, opts, edits)
    assert rows["Past Lives"]["rtitle"] == "A quiet ache. Two people"
    assert rows["Past Lives"]["body"].startswith("who almost")
    assert rows["Dune: Part Two"]["rtitle"] == "A spectacle after all"                   # one line
    assert rows["Dune: Part Two"]["body"].startswith("Sand, sound and fury.")           # not its start: the text stays whole
    # the edits stay whatever the First sentence tick
    _p, rows = _ids(client, dict(opts, first=False), edits)
    assert rows["Past Lives"]["rtitle"] == "A quiet ache. Two people"
    post(client, "/api/import/start", {"options": opts, "edits": edits})
    _wait(client)
    rv = get_review(library.lib["items"]["102"]["ref"], "owner")
    assert rv["title"] == "A quiet ache. Two people" and rv["body"] == "who almost& never.\nNext line"
    assert get_review(library.lib["items"]["101"]["ref"], "owner")["title"] == "A spectacle after all"


def test_an_empty_title_keeps_the_whole_text(client):
    j = _lb(client)
    opts = dict(j["options"], titles=False)
    _p, rows = _ids(client, opts)
    _p, rows = _ids(client, opts, {rows["Past Lives"]["id"]: ""})
    assert rows["Past Lives"]["rtitle"] == "" and rows["Past Lives"]["body"].startswith("A quiet ache.")


def test_edits_are_checked(client):
    assert importer.edits_of({"r1": "x" * 900, "r2": 5, "x9": "no", "r" + "1" * 12: "no", "r3": "a\x00b"}) == {"r1": "x" * 300, "r3": "a\x00b"[:3]}
    assert importer.edits_of(["r1"]) == {} and importer.edits_of(None) == {}
    j = _lb(client)
    r = post(client, "/api/import/preview", {"options": j["options"], "edits": {"r0": {"html": 1}, "../x": "y"}})
    assert r.status_code == 200 and r.json["ok"]


def test_edits_never_reach_another_users_file(client):
    j = _lb(client)
    g = _guest(client)
    r = post(g, "/api/import/start", {"options": j["options"], "edits": {"r0": "Mine now"}})
    assert r.status_code == 404
    assert post(g, "/api/import/preview", {"options": j["options"], "edits": {"r0": "Mine now"}}).status_code == 404


def test_the_page_sends_the_edits_and_shows_the_new_columns():
    import os
    js = open(os.path.join(os.path.dirname(__file__), "..", "src", "static", "libimport.js"), encoding="utf-8").read()
    assert js.count("edits: st.edits") >= 3 and "edits: impSaved.edits" in js
    assert '"With their own rating"' in js and 'esc("Date")' in js and 'class="impc"' in js
    assert "st.edits = {}" in js   # a new file starts again; the ticks never clear the edits


def test_the_written_title_matches_the_text_across_line_breaks():
    rec = {"rtitle": "", "body": "Bello\ncome una  mattina presto: il film segue Hirayama."}
    assert importer.edit_title(rec, "Bello come una mattina presto") == ("Bello come una mattina presto", "il film segue Hirayama.")
    assert importer.edit_title(rec, "Bello (.*) presto")[1] == rec["body"]          # written text, never a pattern
    assert importer.edit_title(dict(rec, rtitle="Own"), "Bello")[1] == rec["body"]   # the file had its own title: text untouched
