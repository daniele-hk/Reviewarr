"""0.8.7 first delivery: Home › New since the last scan › See all (its own page, per user), Discover rows with two
TMDB pages (still 20 posters with the library hidden), the endless grid that keeps loading until the screen is full,
the poster marks, the ▾ buttons as one frame and the title page's side box in place."""
import os

from conftest import login, new_client, post
from reviewarr import discover, tmdb
from reviewarr import library
from reviewarr.library import lib

STATIC = os.path.join(os.path.dirname(__file__), "..", "src", "static")


def _read(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


def _guest(client):
    assert post(client, "/api/users", {"username": "guest", "password": "Guest-word-123!", "role": "user"}).json["ok"]
    g = new_client(client)
    login(g, "guest", "Guest-word-123!")
    return g


def _arrive(monkeypatch, key, days_ago, new=False):
    from datetime import datetime, timedelta, timezone
    at = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat(timespec="seconds")
    patch = {"added": at}
    if new:
        patch["new_at"] = at
    monkeypatch.setitem(lib["items"], key, dict(lib["items"][key], **patch))
    library._marks["hit"] = (None, None)


def test_new_page_lists_what_arrived_in_30_days_last_first(client, monkeypatch):
    _arrive(monkeypatch, "101", 2, new=True)
    _arrive(monkeypatch, "102", 10)          # arrived, already opened: listed without NEW
    _arrive(monkeypatch, "103", 45)          # too old
    _arrive(monkeypatch, "202", 1)           # season 2 of The Bear: the show comes, as the last arrived
    j = client.get("/api/new").json
    keys = [i["key"] for i in j["items"]]
    assert keys[:3] == ["200", "101", "102"] and "103" not in keys and j["days"] == 30
    by = {i["key"]: i for i in j["items"]}
    assert by["101"]["new"] is True and by["102"]["new"] is False
    assert all(lib["items"][k]["level"] in ("movie", "show") for k in keys)   # no seasons or episodes


def test_new_page_follows_each_users_own_seen_marks(client, monkeypatch):
    _arrive(monkeypatch, "101", 2, new=True)
    _arrive(monkeypatch, "102", 3, new=True)
    g = _guest(client)
    assert post(g, "/api/seen", {"key": "101"}).status_code == 200   # the guest opened Dune
    assert {i["key"]: i["new"] for i in g.get("/api/new").json["items"]}.items() >= {"101": False, "102": True}.items()
    assert {i["key"]: i["new"] for i in client.get("/api/new").json["items"]}.items() >= {"101": True, "102": True}.items()


def test_new_page_signed_out(client):
    assert new_client(client).get("/api/new").status_code == 401


def test_home_has_see_all_and_no_mark_all_as_seen():
    app = _read("app.js")
    assert 'Recently added<a class="more" href="#/new">See all →</a>' in app
    assert 'data-act="seenall"' not in app and 'act === "seenall"' not in app
    assert 'v === "new"' in app and 'setNav("home"); await viewNew(soft)' in app   # reached from Home, no menu entry
    index = _read("index.html")
    assert '<script src="/static/newtitles.js?v=' in index and index.index("newtitles.js") < index.index("/static/app.js")
    assert 'href="#/new"' not in index   # not in the sidebar
    new = _read("newtitles.js")
    assert "esc(" in new and "innerHTML" in new


# ---------------------------------------------------------------- Discover rows: two pages
def test_discover_rows_ask_two_pages_and_keep_each_title_once(client, monkeypatch):
    discover.clear()
    asked = []

    def get(path, **params):
        asked.append((path, params.get("page")))
        if path == "/movie/popular":
            page = params.get("page") or 1
            base = [{"id": i, "title": "M%d" % i, "release_date": "2020-01-01", "genre_ids": [18], "original_language": "en"} for i in range(1, 21)]
            if page == 2:   # TMDB pages move: M20 slid onto page 2, then 20 more
                base = [base[-1]] + [{"id": i, "title": "M%d" % i, "release_date": "2020-01-01", "genre_ids": [18], "original_language": "en"} for i in range(21, 40)]
            return {"results": base}
        return {"results": []}
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(tmdb, "tmdb_get", get)
    try:
        row = next(r for r in client.get("/api/discover?kind=movie").json["rows"] if r["id"] == "movie:popular")
    finally:
        discover.clear()
    assert ("/movie/popular", 1) in asked and ("/movie/popular", 2) in asked
    ids = [i["tmdb"] for i in row["items"]]
    assert len(ids) == len(set(ids)) == 39 and ids[:3] == [1, 2, 3]   # 40 asked, M20 once, up to 40 sent


def test_discover_row_survives_a_failing_second_page(client, monkeypatch):
    discover.clear()

    def get(path, **params):
        if path == "/movie/popular":
            if params.get("page") == 2:
                raise OSError("TMDB is slow")
            return {"results": [{"id": 7, "title": "Only page one", "release_date": "2020-01-01", "genre_ids": [18], "original_language": "en"}]}
        return {"results": []}
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(tmdb, "tmdb_get", get)
    try:
        row = next(r for r in client.get("/api/discover?kind=movie").json["rows"] if r["id"] == "movie:popular")
    finally:
        discover.clear()
    assert [i["title"] for i in row["items"]] == ["Only page one"]


def test_discover_page_shows_twenty_after_hiding():
    js = _read("discover.js")
    assert '.filter(i => i.mark !== "lib") : r.items).slice(0, 20)' in js


def test_grid_keeps_loading_while_its_end_is_on_screen():
    js = _read("dsclist.js")
    assert "const fill = () => requestAnimationFrame(" in js and "dry < 8" in js
    assert js.count("fill();") >= 2   # after the first page and after each further page
    # an error stops the chain (no loop on a failing TMDB): fill() is not called on the error path
    err = js[js.index('if (!r.ok) {'):js.index("pageN = r.page")]
    assert "fill()" not in err


# ---------------------------------------------------------------- marks, buttons, title page
def test_marks_are_rings_with_words_for_every_state():
    js = _read("discover.js")
    for k in ("lib", "part", "dl", "req", "dec", "blk"):
        assert '  %s: ["%s", ' % (k, k) in js
    # Approved: class "apv", not "wait" (a general .wait rule gave it a 10px gap: an oval instead of a ring)
    assert '  wait: ["apv", ' in js and ".dscb.apv," in _read("app.css")
    assert "<span><span>' + esc(d[2]) + \"</span></span></span>\"" in js and "title=\"' + esc(d[3])" in js   # words and tooltip escaped
    index = _read("index.html")
    for s in ("m-check", "m-down", "m-x", "m-block"):
        assert '<symbol id="%s"' % s in index
    css = _read("app.css")
    assert ".card:hover .dscb,.card:focus-visible .dscb{grid-template-columns:auto 1fr" in css and ".dscb.part{border-style:dashed}" in css
    assert "max-width:calc(100% - 16px)" in css   # never cut by the poster


def test_split_buttons_are_one_frame():
    css = _read("app.css")
    assert "span.rsplit,span.lfdd{border:1px solid var(--line)" in css
    assert "span.rsplit>.btn,span.lfdd>.btn,.acts span.rsplit>.btn{border:0" in css
    assert 'aria-expanded' in _read("titlebuttons.js")


def test_title_side_box_no_longer_follows_the_scroll():
    app, css = _read("app.js"), _read("app.css")
    assert '<div class="tgrid tgrid2"><div class="side2">${sideHTML(j)}</div><div class="tmain">' in app
    assert '<div id="castbox" class="twide">' in app and '<div id="simbox" class="twide">' in app
    tail = css[css.index("0.8.7 title page"):]
    assert ".tgrid2>.side2{float:right;width:342px" in tail and "position:static" in tail
    assert ".tgrid2>.tmain,.tgrid2>.twide{display:flow-root" in tail


# ---------------------------------------------------------------- Spotlight › Your shows board
def test_spotlight_moved_to_its_own_file_before_app_js():
    app, sp, index = _read("app.js"), _read("spotlight.js"), _read("index.html")
    assert "async function viewNews(" not in app and "async function viewHeadlines(" not in app
    assert "async function viewNews(" in sp and "async function viewHeadlines(" in sp and "function ysBoard(" in sp
    assert index.index("/static/spotlight.js") < index.index("/static/app.js")


def test_your_shows_board_escapes_every_letter_and_link():
    sp = _read("spotlight.js")
    assert "const ysLetters = t => [...t].map(c => '<span class=\"ch\">' + esc(c) + \"</span>\")" in sp
    assert "esc(safeHref(n.link || \"\"))" in sp and "a.href = safeHref(n.link || \"\")" in sp
    assert "const YS_ROWS = 7" in sp and "const many = items.length > YS_ROWS," in sp   # one table of 7 rows
    # the old letters stay until the wave reaches them, left to right, rows from the top
    # (also in the layout: no new word drawn under the old letters), each row starting from its poster
    assert "s.innerHTML = ysLetters(before.padEnd(v.length));" in sp and "else c.textContent = to;" in sp
    assert "const at = i * YS_ROW_MS" in sp and "ysTurn(f, v, at + YS_POSTER_MS + left * 17" in sp
    # a whole page of 7 every 10 s; the last page fills only its rows, the others go dark (no link)
    assert "const rows = shown().map(() => null);" in sp and "  step(0);" in sp   # every visit starts empty and fills
    assert "items[page * YS_ROWS + i] || null" in sp and "YS_EVERY = 10000" in sp and 'a.removeAttribute("href")' in sp
    # the timers go with the page (route() clears statTimers) and stop while the mouse is on the board
    assert "statTimers.push(setInterval(() => { if (!paused && !document.hidden" in sp


def test_your_shows_sends_the_whole_list_for_all(client):
    from reviewarr import news
    for n in range(70):
        news.add("renewed", "Board show %d" % n, "Season 2 ordered", "#/title/200", "", "v087-board-%d" % n, "x%d" % n)
    got = {i["title"] for i in client.get("/api/news?part=mine").json["items"]}
    assert {"Board show %d" % n for n in range(70)} <= got   # more than the 60 of before: "All N ›" lists them all


def test_your_shows_signed_out(client):
    assert new_client(client).get("/api/news?part=mine").status_code == 401


def test_collections_view_no_longer_hangs_the_library():
    f = _read("filters.js")
    assert 'if (!$("lfopen")) return;' in f   # Collections / Franchises have no filter bar: nothing to wire


def test_cast_goes_under_the_side_box_when_only_its_heading_is_beside_it():
    app, css = _read("app.js"), _read("app.css")
    assert "function twideFit()" in app and 'twideObs.observe(e, { box: "border-box" })' in app and "twideWatch();" in app
    assert ".tgrid2>.twide.tclr{clear:right}" in css


def test_library_title_opened_from_discover_goes_back_to_discover():
    app, disc, dl = _read("app.js"), _read("discover.js"), _read("dsclist.js")
    # 0.8.9: the page it was opened from first (pageFrom), then Discover, then the library section
    assert "const d = dscCrumb(j);" in app and "if (d) return d + tail;" in app
    assert "back: location.hash" in dl and "/^#\/discover\/[a-z]+\/list\//.test(dscFrom.back" in disc
    assert "esc(safeHref(back))" in disc
    assert 'if (!soft && !["title", "ref", "discover", "person"].includes(v)) dscFrom = null;' in app
