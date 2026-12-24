"""0.8.3 ratings in the lists: custom filters (checked by the server), the Audience rating source, the data /api/library gives."""
from pathlib import Path

import re

import pytest

from conftest import new_client, login, post
from reviewarr import libfilters

STATIC = Path(__file__).resolve().parents[1] / "src" / "static"


def _f(root, fid="fabc123", name="Mine", show=("movie",)):
    return {"id": fid, "name": name, "show": list(show), "root": root}


GOOD = {"op": "and", "items": [{"f": "status", "o": "is", "v": "unwatched"}, {"f": "imdb", "o": "gte", "v": 7},
                               {"op": "or", "items": [{"f": "language", "o": "any", "v": ["Korean"]}, {"f": "year", "o": "between", "v": 1999, "v2": 1990}]}]}


def test_clean_keeps_a_good_filter():
    out = libfilters.clean([_f(GOOD)])
    assert out[0]["root"]["items"][2]["items"][1] == {"f": "year", "o": "between", "v": 1990.0, "v2": 1999.0}   # put in order
    assert out[0]["show"] == ["movie"]


@pytest.mark.parametrize("root", [
    {"op": "xor", "items": [{"f": "status", "o": "is", "v": "watched"}]},
    {"op": "and", "items": []},
    {"op": "and", "items": [{"f": "nope", "o": "is", "v": 1}]},
    {"op": "and", "items": [{"f": "imdb", "o": "gte", "v": 11}]},
    {"op": "and", "items": [{"f": "imdb", "o": "gte", "v": True}]},
    {"op": "and", "items": [{"f": "imdb", "o": "gte", "v": "7"}]},
    {"op": "and", "items": [{"f": "imdb", "o": "any", "v": 7}]},
    {"op": "and", "items": [{"f": "status", "o": "is", "v": "<b>"}]},
    {"op": "and", "items": [{"f": "genres", "o": "any", "v": []}]},
    {"op": "and", "items": [{"f": "added", "o": "after", "v": "yesterday"}]},
    {"op": "and", "items": [{"op": "and", "items": [{"op": "and", "items": [{"op": "and", "items": [{"f": "new", "o": "yes"}]}]}]}]},   # too deep
    {"op": "and", "items": [{"f": "new", "o": "yes"}] * 31},
    "x", None, [1],
])
def test_clean_refuses(root):
    with pytest.raises(ValueError):
        libfilters.clean([_f(root)])


def test_clean_limits_and_ids():
    with pytest.raises(ValueError):
        libfilters.clean([_f(GOOD, fid="f%06x" % n) for n in range(21)])
    with pytest.raises(ValueError):
        libfilters.clean([_f(GOOD), _f(GOOD)])            # the same id twice
    for bad in ("1", "f<x>", "", None):
        with pytest.raises(ValueError):
            libfilters.clean([_f(GOOD, fid=bad)])
    with pytest.raises(ValueError):
        libfilters.clean([_f(GOOD, name="  ")])
    assert libfilters.clean([_f(GOOD, name="x" * 99, show=["movie", "evil"])])[0]["name"] == "x" * 40
    assert libfilters.clean([_f(GOOD, show=["movie", "evil"])])[0]["show"] == ["movie"]
    assert libfilters.clean([{"id": "fabc123", "name": "a", "show": "movie", "root": GOOD}])[0]["show"] == []
    with pytest.raises(ValueError):
        libfilters.clean([{}])
    with pytest.raises(ValueError):
        libfilters.clean([_f({"op": "and", "items": [{"f": "title", "o": "has", "v": ["x"]}]})])


def test_prefs_store_filters_and_source(client):
    assert client.get("/api/me/prefs").json["aud_src"] == {"movie": "auto", "show": "auto", "anime": "auto"}
    r = post(client, "/api/me/prefs", {"filters": [_f(GOOD)], "aud_src": {"movie": "lb", "anime": "mal"}})
    assert r.json["ok"]
    p = client.get("/api/me/prefs").json
    assert p["aud_src"] == {"movie": "lb", "show": "auto", "anime": "mal"} and p["filters"][0]["name"] == "Mine"
    for bad in ("lb", "nope", ["lb"], {}, {"show": "lb"}, {"movie": "mal"}, {"evil": "imdb"}, {"movie": ["imdb"]}):
        assert post(client, "/api/me/prefs", {"aud_src": bad}).status_code == 400, bad   # Letterboxd has no series, MAL only anime
    assert client.get("/api/me/prefs").json["aud_src"]["movie"] == "lb"
    assert post(client, "/api/me/prefs", {"filters": [_f({"op": "and", "items": [{"f": "imdb", "o": "gte", "v": 99}]})]}).status_code == 400
    assert client.get("/api/me/prefs").json["filters"][0]["name"] == "Mine"   # a refused save changes nothing


def test_filters_are_per_user(client):
    post(client, "/api/me/prefs", {"filters": [_f(GOOD)]})
    post(client, "/api/users", {"username": "guestf", "password": "Passw0rd!x", "role": "user"})
    g = new_client(client)
    login(g, "guestf", "Passw0rd!x")
    assert g.get("/api/me/prefs").json["filters"] == []
    assert post(g, "/api/me/prefs", {"filters": []}).json["ok"]
    assert client.get("/api/me/prefs").json["filters"][0]["id"] == "fabc123"


def test_anonymous_refused(client):
    a = new_client(client)
    assert a.post("/api/me/prefs", json={"filters": []}, headers={"X-CSRF-Token": a.csrf}).status_code == 401
    assert a.get("/api/library?cat=movie").status_code == 401


def test_library_gives_filter_data(client):
    items = client.get("/api/library?cat=movie").json["items"]
    assert items and all("f" in i for i in items)
    with_imdb = [i for i in items if (i["f"].get("r") or {}).get("imdb")]
    assert with_imdb and all(isinstance(i["f"]["r"]["imdb"][0], float) for i in with_imdb)


def test_frontend_wiring():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert html.index("/static/filters.js") < html.index("/static/library.js") < html.index("/static/app.js")
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "async function viewLibrary" not in app and "function rateOf" not in app   # moved to library.js
    js = (STATIC / "filters.js").read_text(encoding="utf-8")
    for field in libfilters.NUM:
        assert '["%s", ' % field in js
    for field in libfilters.LISTS + libfilters.TEXTS + tuple(libfilters.ENUMS) + libfilters.BOOLS + libfilters.DATES:
        assert '["%s", ' % field in js


def test_jellyfin_collections_never_enter_the_library(client, monkeypatch):
    """0.8.3: with "Group movies into collections" on, Jellyfin answered with BoxSets in place of the movies."""
    from test_v071_jellyfin import fake_jellyfin, jf_rows, LIB_M
    from reviewarr import jellyfin, library
    import test_v071_jellyfin as t71
    rows = jf_rows()
    rows[(LIB_M, "Movie")].append({"Id": "6" * 32, "Name": "Dune Collection", "Type": "BoxSet", "ProductionYear": 2021,
                                   "ProviderIds": {"Tmdb": "726871"}})
    monkeypatch.setattr(t71, "jf_rows", lambda: rows)
    calls = []
    t71.fake_jellyfin(monkeypatch, calls)
    library.lib["items"] = {}
    library.scan(include_episodes=False)
    assert library.scan_state["status"] == "done", library.scan_state
    assert "jf" + "6" * 32 not in library.lib["items"]
    assert not any("Collection" in (i.get("title") or "") for i in library.lib["items"].values())
    items_calls = [u for _, u, _, _ in calls if "/Items?" in u]
    assert items_calls and all("CollapseBoxSetItems=false" in u for u in items_calls)


def test_the_phone_layout_keeps_the_controls_of_the_library():
    """0.9.5: libphone.js only moves the controls; each one library.js wires must still be drawn there."""
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert html.index("/static/filters.js") < html.index("/static/libphone.js") < html.index("/static/library.js")
    phone = (STATIC / "libphone.js").read_text(encoding="utf-8")
    for piece in ("p.search", "p.genreSel", "p.sortSel", "p.dirBtn", "p.views", "p.filter", "p.slider", "p.legend", 'id="lstat"', 'id="lman"', 'id="lsel"'):
        assert piece in phone, piece


def code_of_the_page():
    """library.js, where the page is put together."""
    code = (STATIC / "library.js").read_text(encoding="utf-8")
    assert "ldHead({ title: CAT_NAMES[cat], sub, views, add, coll, legend, slider: coll ||" in code
    return code


def test_collections_have_their_controls_on_the_phone_and_on_the_computer():
    """0.9.5: collections.js draws the controls it wires, in both layouts, and shows the text it filters with."""
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert html.index("/static/libphone.js") < html.index("/static/collections.js") < html.index("/static/app.js")
    code = (STATIC / "collections.js").read_text(encoding="utf-8")
    bar = code[code.index("function clBar("):code.index("function clWire(")]
    computer, phone = bar.split("const row =")
    computer += (STATIC / "libdesk.js").read_text(encoding="utf-8") + code_of_the_page()   # 0.9.6: the views and the cover size are beside the title
    for part in (computer, phone):
        for piece in ("p.search", "p.views", 'id="clshow"', "sizeSlider()"):
            assert piece in part, piece
    for piece in ('id="lpopen"', 'id="clst"', 'id="cltag"', 'id="clnum"', 'id="lpgo"'):
        assert piece in phone, piece
    assert 'id="lpreset"' in (STATIC / "libphone.js").read_text(encoding="utf-8")
    assert "loadCollections" not in (STATIC / "app.js").read_text(encoding="utf-8")


def test_the_other_pages_keep_their_controls_on_the_phone():
    """0.9.5: My reviews, Discover and Settings draw on the phone every control they wire on the computer."""
    read = lambda name: (STATIC / name).read_text(encoding="utf-8")
    reviews = read("myreviews.js")
    bar = reviews[reviews.index("const bar = !phone"):reviews.index("page.innerHTML = `${bar}", reviews.index("const bar = !phone"))]
    computer, phone = bar.split('class="lprow"')
    for part in (computer, phone):
        for piece in ("${search}", "sortSel", "views", "selBtn", "expSel", 'id="rk"', "${np}"):
            assert piece in part, piece
    discover = read("discover.js")
    bar = discover[discover.index("const bar = !phone"):discover.index("page.innerHTML = '<h1")]
    computer, phone = bar.split('class="lprow dscp"')
    for part in (computer, phone):
        for piece in ("seg", "hideSw", "dscEditBadge()", 'dhButtons(j, "dsc")', "legend"):
            assert piece in part, piece
    settings = read("settings.js")
    assert settings.count('id="stabs2"') == 2 and "phoneTabs(\"you\")" in settings and "phoneTabs(\"srv\")" in settings


def test_the_editor_has_every_piece_on_the_phone_and_on_the_computer():
    """0.9.5: the phone only changes the order of the editor; no piece is lost, and each is drawn once per layout."""
    code = (STATIC / "review.js").read_text(encoding="utf-8")
    drawn = code[code.index("box.innerHTML = phone ?"):code.index("lpPanelWire();", code.index("box.innerHTML = phone ?"))]
    phone, computer = drawn.split(": `<div class=\"edpc\">")
    for piece in ("${title}", "${text}", "${count}", "${saved}", "${save}", "${rest}", "${msg}", "postedRow()", "qnEditorHTML()"):
        assert phone.count(piece) == 1 and computer.count(piece) == 1, piece
    assert "lpPanel(ai," in phone and "${ai}" in computer and all(x in side for x in ("${top}", "${push}") for side in (phone, computer))
    for id_ in ("rate", "e-title", "e-body", "e-notes", "e-paste", "e-save", "e-saved", "e-count", "e-msg", "e-date", "ai-web", "ai-use"):
        assert code.count('id="%s"' % id_) == 1, id_


def test_the_phone_menus_reach_every_page():
    """0.9.5: the menu of the three dots has every page of the side menu (open, it covers the bottom bar), and can scroll;
    Library asks which one."""
    html, css = (STATIC / "index.html").read_text(encoding="utf-8"), (STATIC / "app.css").read_text(encoding="utf-8")
    links = lambda a, z: set(re.findall(r'href="(#/[^"]+)"', html[html.index(a):html.index(z, html.index(a))]))
    side, bar = links('id="nav"', "</nav>"), links('id="bnav"', "</nav>")
    choice, more = links('id="libpop"', "</div>"), links('id="sheet"', 'id="logoutM"')
    assert side | bar <= more and choice == {"#/library/movie", "#/library/show", "#/library/anime"} and choice <= more
    sheet = css[css.rindex(".sheet.open{"):]
    assert "max-height" in sheet[:400] and "overflow-y:auto" in sheet[:400]
