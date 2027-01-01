"""0.9.9: every review of a title has its own Posted on marks, and Review on… copies the review in front."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import post
from reviewarr import reviewstack
from reviewarr.db import db, get_review
from test_v0819_reviews import _clean, _ref, _save  # noqa: F401 (the fixture too)

STATIC = Path(__file__).parents[1] / "src" / "static"


def _marks(r):
    return [(x["body"], x["posted"]) for x in r["stack"]]


def _two(c):
    """An old review on Letterboxd and a new one on IMDb; the id of the old one."""
    _save(c, "First.", written="2024-03-12", posted=["letterboxd"])
    r = _save(c, "Second.", again=True, posted=["imdb"]).json
    assert _marks(r) == [("Second.", ["imdb"]), ("First.", ["letterboxd"])]
    return r["stack"][1]["id"]


def _stack():
    return [(x["body"], x["posted"]) for x in reviewstack.stack("owner", _ref())]


def test_the_marks_of_an_older_review_are_its_own(client):
    rid = _two(client)
    r = post(client, "/api/reviews/posted", {"ref": _ref(), "older": rid, "posted": ["letterboxd", "imdb"]}).json
    assert r["ok"] and sorted(r["posted"]) == ["imdb", "letterboxd"] and get_review(_ref(), "owner")["posted"] == ["imdb"]
    post(client, "/api/reviews/posted", {"ref": _ref(), "older": rid, "posted": []})
    assert _stack() == [("Second.", ["imdb"]), ("First.", [])]
    post(client, "/api/reviews/posted", {"ref": _ref(), "posted": []})
    assert _stack() == [("Second.", []), ("First.", [])]


def test_saving_an_older_review_leaves_the_newest_alone(client):
    rid = _two(client)
    assert _marks(_save(client, "First, again.", older=rid, posted=[]).json) == [("Second.", ["imdb"]), ("First, again.", [])]
    _save(client, "First, again.", older=rid, posted=["letterboxd"])
    assert _marks(_save(client, "First, once more.", older=rid).json)[1] == ("First, once more.", ["letterboxd"])   # not sent: as it was


def test_the_marks_follow_their_review_when_the_two_swap(client):
    rid = _two(client)
    with db() as c:
        c.execute("UPDATE reviews SET created = '2025-01-01T12:00:00+00:00' WHERE owner = 'owner'")
        c.commit()
    r = _save(client, "First.", older=rid, written="2026-01-05", posted=["letterboxd"]).json
    assert _marks(r) == [("First.", ["letterboxd"]), ("Second.", ["imdb"])]
    post(client, "/api/reviews/delete", {"ref": _ref()})
    assert _stack() == [("Second.", ["imdb"])]
    rows = client.get("/api/reviews/export?format=json").json
    assert [x["posted"] for x in rows] == [["imdb"]]


def test_an_export_gives_each_review_its_marks(client):
    _two(client)
    rows = client.get("/api/reviews/export?format=json").json
    assert sorted((x["body"], x["posted"]) for x in rows) == [("First.", ["letterboxd"]), ("Second.", ["imdb"])]


def test_marks_only_on_a_review_of_ones_own(client):
    rid = _two(client)
    for bad in (True, "1", -1, 0.5, 2 ** 60):
        assert post(client, "/api/reviews/posted", {"ref": _ref(), "older": bad, "posted": []}).status_code == 400
    assert post(client, "/api/reviews/posted", {"ref": _ref(), "older": rid + 999, "posted": []}).status_code == 404
    with db() as c:   # the same title reviewed by somebody else, with an earlier review too
        c.execute("INSERT INTO reviews (owner, ref, title, body, created, updated) VALUES ('other', ?, '', 'Theirs.', '2026', '2026')", (_ref(),))
        other = c.execute("INSERT INTO review_older (owner, ref, body, posted) VALUES ('other', ?, 'Theirs, old.', 'imdb')", (_ref(),)).lastrowid
        c.commit()
    assert post(client, "/api/reviews/posted", {"ref": _ref(), "older": other, "posted": []}).status_code == 404
    with db() as c:
        assert c.execute("SELECT posted FROM review_older WHERE id = ?", (other,)).fetchone()[0] == "imdb"
        c.execute("DELETE FROM reviews WHERE owner = 'other'"); c.execute("DELETE FROM review_older WHERE owner = 'other'")
        c.commit()


def test_the_marks_need_a_sign_in(anon):
    assert post(anon, "/api/reviews/posted", {"ref": "x", "older": 1, "posted": []}).status_code == 401


def test_the_page_copies_and_marks_the_review_in_front():
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    on, stack = ((STATIC / f).read_text(encoding="utf-8") for f in ("reviewon.js", "reviewstack.js"))
    js = """
const document = { addEventListener() {}, querySelectorAll: () => [], querySelector: () => null }, window = { addEventListener() {} };
const sessionStorage = { getItem: () => null, setItem() {}, removeItem() {} }, $ = () => null, sent = [], CSS = { escape: String };
const api = async (p, b) => { sent.push([b.older || 0, b.posted]); return { ok: true, posted: b.posted }; }, toast = () => {}, renderTab = () => {};
let T, E;
%s
%s
(async () => {
  const fresh = () => { T = { key: "k", ref: "r", review: { title: "New", body: "two", posted: ["imdb"] }, reviews: [{ id: 0, title: "New", body: "two", posted: ["imdb"] }, { id: 7, title: "Old", body: "one", posted: [] }] };
    E = { tab: "review", title: "New", body: "two", posted: ["imdb"], target: null }; rvAt(); };
  const out = [];
  fresh(); out.push(rvText(), rvMarked());
  RV_AT = 1; out.push(rvText(), rvMarked());
  await rvAnswer(true, { key: "k", site: "imdb", name: "IMDb", of: rvOf() });
  out.push(sent.pop(), T.review.posted, rvMarked());
  E = { tab: "edit", title: "Third", body: "three", posted: [], target: { mode: "again" } };
  out.push(rvText(), rvMarked());
  await rvAnswer(true, { key: "k", site: "imdb", name: "IMDb", of: rvOf() });
  out.push(sent.length, E.posted, T.review.posted);
  const p = { of: "again", n: 2 }, far = [rvAsked(p)];   // in the editor; then only a draft; then saved
  E = { tab: "review", posted: [], target: null }; far.push(rvAsked(p)); T.reviews.unshift({ id: 0 }); far.push(rvAsked(p));
  out.push(far);
  console.log(JSON.stringify(out));
})();
""" % (stack, on)
    r = subprocess.run(["node", "-"], input=js, capture_output=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-800:]
    assert json.loads(r.stdout) == ["New\n\ntwo", ["imdb"], "Old\n\none", [], [7, ["imdb"]], ["imdb"], ["imdb"], "Third\n\nthree", [], 0, ["imdb"], ["imdb"], ["again", None, 0]]
    assert re.search(r'api\("/api/reviews/posted", \{ ref: t\.ref, posted: e\.posted, \.\.\.', (STATIC / "review.js").read_text(encoding="utf-8"))


def test_a_database_of_before_gets_the_column_and_keeps_its_reviews():
    import sqlite3
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE review_older (id INTEGER PRIMARY KEY, owner TEXT, ref TEXT, body TEXT)")
    c.execute("INSERT INTO review_older VALUES (1, 'a', 'r', 'Old words.')")
    reviewstack.add_columns(c)
    reviewstack.add_columns(c)   # at every start
    assert c.execute("SELECT body, posted FROM review_older").fetchall() == [("Old words.", "")]


def test_an_edge_rises_until_its_line_can_be_read():
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    fan = re.search(r"^\.rvfan\{([^}]*)\}\.rvfan\.n2\{--p:(\d+)px\}\.rvfan\.n3\{--p:(\d+)px\}", css, re.M)
    v = {k: int(n) for k, n in re.findall(r"--(\w+):(\d+)px", fan.group(1))}
    assert v["up"] >= 28   # a line of 13px with its space
    assert int(fan.group(3)) - v["e"] - v["s"] - v["up"] >= -18   # the last of three never reaches the line of the tabs
    assert ".rvedge.e1:is(:hover,:focus-visible)~.rvedge" in css and 'class="rvfan ${esc("n" + ' in (STATIC / "reviewstack.js").read_text(encoding="utf-8")
