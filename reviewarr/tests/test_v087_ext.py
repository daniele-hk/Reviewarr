"""0.8.7, the rest of 0.8.6 on pages of titles outside the library (Discover): Cast (TMDB; AniList's voice actors
for an anime TMDB does not know), Details, Audience & critics (MDBList asked on demand), More like this with TMDB's
titles outside the library, In theaters from … in Where to watch, Not interested · N in the grid, For you with
anime and a quicker first answer."""
import re
import time

from conftest import OWNER, new_client, post
from test_v086_external import _guest, world  # noqa: F401  (the fixture: TMDB / MAL answers)
from reviewarr import colls, discover, dschide, dsclist, extras, mal, mdblist, tmdb
from reviewarr.db import set_prefs
from reviewarr.library import lib


# ---------------------------------------------------------------- Cast
def test_cast_of_a_show_from_discover(client, world):
    j = client.get("/api/cast?key=tmdb:tv:500").json
    assert j["cast"] == [{"name": "Lee Park", "role": "Nurse", "img": ""}]


def test_cast_of_a_movie_from_tmdb(client, world, monkeypatch):
    monkeypatch.setattr(tmdb, "movie_cast", lambda tid: {"cast": [{"name": "Aoi", "role": "Pilot", "photo": "/api/tmdb-img?p=/a.jpg"}],
                                                       "directors": ["Mori"], "writers": ["Ken"]})
    j = client.get("/api/cast?key=mal:43").json   # an anime movie: its TMDB movie
    assert j["cast"][0] == {"name": "Aoi", "role": "Pilot", "img": "/api/tmdb-img?p=/a.jpg"} and j["directors"] == ["Mori"] and j["writers"] == ["Ken"]


def test_movie_cast_keeps_only_tmdb_picture_paths(world, monkeypatch):
    monkeypatch.setattr(tmdb, "tmdb_get", lambda path, **k: {"cast": [
        {"name": "A", "character": "Hero", "profile_path": "/ok_1-x.jpg"}, {"name": "B <i>", "character": "x", "profile_path": "javascript:alert(1)"},
        {"name": ""}], "crew": [{"name": "D", "job": "Director"}, {"name": "W", "department": "Writing"}]})
    c = tmdb.movie_cast(9)
    assert c["cast"] == [{"name": "A", "role": "Hero", "photo": "/api/tmdb-img?p=/ok_1-x.jpg"}, {"name": "B <i>", "role": "x", "photo": ""}]
    assert c["directors"] == ["D"] and c["writers"] == ["W"]


def test_cast_of_an_anime_from_anilist(client, world, monkeypatch):
    def anilist(gql, variables=None, **kw):
        if "characters" in gql:
            assert variables == {"id": 42}
            return {"Media": {"characters": {"edges": [
                {"node": {"name": {"full": "Hoshi"}}, "voiceActors": [{"name": {"full": "Kana Ito"},
                                                                          "image": {"medium": "https://s4.anilist.co/file/anilistcdn/staff/medium/n1-a.jpg"}}]},
                {"node": {"name": {"full": "Bad"}}, "voiceActors": [{"name": {"full": "Evil"}, "image": {"medium": "https://evil.example/x.jpg"}}]},
                {"node": {"name": {"full": "No VA"}}, "voiceActors": []}]}}}
        return {"Media": None}
    monkeypatch.setattr(mal, "anilist", anilist)
    j = client.get("/api/cast?key=mal:42").json
    assert j["cast"][0] == {"name": "Kana Ito", "role": "Hoshi", "img": "/api/mal-img?u=https%3A%2F%2Fs4.anilist.co%2Ffile%2Fanilistcdn%2Fstaff%2Fmedium%2Fn1-a.jpg"}
    assert j["cast"][1] == {"name": "Evil", "role": "Bad", "img": ""} and len(j["cast"]) == 2   # another host: no picture


def test_anilist_staff_photos_only_from_anilist():
    ok = "https://s4.anilist.co/file/anilistcdn/staff/large/n123-abc.png"
    assert re.fullmatch(colls.AL_IMG_RE, ok) and colls.al_img(ok).startswith("/api/mal-img?u=")
    for bad in ("https://s4.anilist.co/file/anilistcdn/user/avatar/x.png", "https://evil.example/file/anilistcdn/staff/large/x.png",
                "https://s4.anilist.co/file/anilistcdn/staff/large/../x.png", "http://s4.anilist.co/file/anilistcdn/staff/large/x.png"):
        assert not re.fullmatch(colls.AL_IMG_RE, bad) and colls.al_img(bad) == "", bad


def test_cast_of_unknown_or_bad_keys(client, world):
    for key in ("tmdb:tv:x", "mal:abc", "tmdb:tv:999", "javascript:x", "tmdb:" + "9" * 60):
        j = client.get("/api/cast?key=" + key).json
        assert j["cast"] == [], key


def test_cast_from_outside_is_throttled(client, world):
    codes = [client.get("/api/cast?key=tmdb:tv:500").status_code for _ in range(70)]
    assert 429 in codes


# ---------------------------------------------------------------- Details
def test_details_of_a_page_from_discover(client, world, monkeypatch):
    seen = []

    def fake(i, page=None):
        seen.append((i["key"], i["level"], (page or {}).get("key")))
        return {"details": [["Status", "Returning series"]], "facts": []}
    monkeypatch.setattr(extras, "item_extra", fake)
    assert client.get("/api/item/extra?key=tmdb:tv:500").json["details"] == [["Status", "Returning series"]]
    assert client.get("/api/item/extra?key=mal:41").json["details"]   # an anime season from MAL: its own entry
    assert seen[0] == ("tmdb:tv:500", "show", "tmdb:tv:500") and seen[1][1] == "show" and seen[1][2] == "mal:41"
    assert client.get("/api/item/extra?key=tmdb:tv:x").json == {"details": [], "facts": []}


# ---------------------------------------------------------------- Audience & critics
def test_ratings_of_a_page_from_discover_are_asked_now(client, world, monkeypatch):
    monkeypatch.setattr(mdblist, "key", lambda: "m" * 20)
    monkeypatch.setitem(mdblist.state, "items", {})
    monkeypatch.setattr(mdblist, "_asked", {})
    started = []
    monkeypatch.setattr(mdblist, "_kick", lambda: started.append(mdblist.refresh))
    r = client.get("/api/item?key=tmdb:tv:500").json["ratings"]
    assert r["pending"] and r["src"] == {} and started == [mdblist.refresh]
    assert mdblist.todo()[0] == ("imdb:tt7000005", ("imdb", "show", "tt7000005"))   # before every library title
    mdblist.state["items"]["imdb:tt7000005"] = {"r": {"imdb": [7.5, 1200]}, "f": mdblist.now()}   # read just now (a fixed date fell due a week later)
    r = client.get("/api/item?key=tmdb:tv:500").json["ratings"]
    assert "pending" not in r and r["src"]["imdb"]["v"] == 7.5
    assert all(ck != "imdb:tt7000005" for ck, _ in mdblist.todo())   # once known, out of the queue


def test_ratings_queue_is_bounded(client, world, monkeypatch):
    monkeypatch.setattr(mdblist, "key", lambda: "m" * 20)
    monkeypatch.setattr(mdblist, "_asked", {"tmdb:movie:%d" % n: (("tmdb", "movie", str(n)), 0) for n in range(50)})
    monkeypatch.setattr(mdblist, "_kick", lambda: None)
    assert not mdblist.ask({"level": "show", "imdb": "tt1234567", "key": "x"})
    assert len(mdblist._asked) == 50


# ---------------------------------------------------------------- More like this
def test_more_like_this_from_outside(client, world, monkeypatch):
    get = tmdb.tmdb_get

    def fake(path, **params):
        if path == "/tv/500/recommendations":
            return {"results": [{"id": 501, "name": "Day Shift", "first_air_date": "2025-01-01", "poster_path": "/d.jpg"},
                                {"id": 502, "name": "Hidden by me"}, {"id": 503, "name": "In the library"}, {"id": "x"}]}
        return get(path, **params)
    monkeypatch.setattr(tmdb, "tmdb_get", fake)
    monkeypatch.setattr(discover, "_have", lambda: {"tmdb": {("show", "503"): "200"}, "mal": {}, "radarr": set(), "sonarr_tmdb": {"501"},
                                                   "sonarr_tvdb": set(), "mal2tvdb": {}})
    assert dschide.set_hidden(OWNER, "show", 502, {"title": "Hidden by me", "label": "Hidden by me", "level": "show", "year": ""})
    j = client.get("/api/similar?key=tmdb:tv:500").json
    assert j["ok"] and [i["title"] for i in j["outside"]] == ["Day Shift"]   # not the hidden one, not the library's
    o = j["outside"][0]
    assert o["link"] == "#/title/tmdb:tv:501" and o["mark"] == "wait" and o["poster"] == "/api/tmdb-img?p=/d.jpg"
    g = _guest(client)
    assert [i["title"] for i in g.get("/api/similar?key=tmdb:tv:500").json["outside"]] == ["Day Shift", "Hidden by me"]   # per user
    assert client.get("/api/similar?key=tmdb:tv:x").status_code == 404
    assert "outside" in client.get("/api/similar?key=101").json   # a library page keeps working


# ---------------------------------------------------------------- In theaters from …
def test_in_theaters_from_in_the_users_cinema_country(client, world, monkeypatch):
    monkeypatch.setattr(tmdb, "watch_providers", lambda kind, tid, region: {"groups": [], "link": ""})
    future = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 20 * 86400))
    monkeypatch.setattr(tmdb, "release_dates", lambda tid: {"IT": {"3": future, "4": "2027-03-01"}, "US": {"3": "2020-01-01"}})
    set_prefs(OWNER, {"regions": {"cinema": "IT", "digital": "IT"}})
    j = client.get("/api/discover/watch?key=mal:43").json   # an anime movie with its TMDB movie
    assert j["cinema"] == "IT" and j["cinema_day"] == future
    set_prefs(OWNER, {"regions": {"cinema": "US", "digital": "IT"}})
    j = client.get("/api/discover/watch?key=mal:43").json
    assert j["cinema_day"] == "" and j["cinema"] == ""   # already out in the US: no line
    set_prefs(OWNER, {"regions": {"cinema": "", "digital": "IT"}})
    assert client.get("/api/discover/watch?key=mal:43").json["cinema_day"] == ""   # no cinema country: nothing
    set_prefs(OWNER, {"regions": {"cinema": "IT", "digital": "IT"}})
    assert client.get("/api/discover/watch?key=tmdb:tv:500").json["cinema_day"] == ""   # shows have no cinema date


# ---------------------------------------------------------------- Not interested · N in the grid
def test_grid_says_how_many_are_not_interesting(client, world, monkeypatch):
    monkeypatch.setattr(dsclist, "grid", lambda kind, f, page, region="", wregion="": ([{"kind": "show", "tmdb": 500, "title": "Night Shift"},
                                                                                          {"kind": "show", "tmdb": 7, "title": "Other"}], 1, 2))
    monkeypatch.setattr(discover, "_have", lambda: {"tmdb": {}, "mal": {}, "radarr": set(), "sonarr_tmdb": set(), "sonarr_tvdb": set(), "mal2tvdb": {}})
    j = client.get("/api/discover/list?kind=show").json
    assert j["hidden_n"] == 0 and j["blocked_n"] == 0
    assert post(client, "/api/discover/hide", {"key": "tmdb:tv:500"}).json["ok"]
    j = client.get("/api/discover/list?kind=show").json
    assert j["hidden_n"] == 1 and [i["title"] for i in j["items"]] == ["Other"]
    assert post(client, "/api/discover/block", {"key": "tmdb:tv:500"}).json["ok"]
    assert client.get("/api/discover/list?kind=show").json["blocked_n"] == 1
    g = _guest(client).get("/api/discover/list?kind=show").json
    assert g["hidden_n"] == 0 and "blocked_n" not in g   # the Blocklist's size is for admins only


# ---------------------------------------------------------------- For you
def test_for_you_answers_quickly_then_completes(client, monkeypatch):
    monkeypatch.setattr(dsclist, "_fy", dsclist.OrderedDict())
    monkeypatch.setattr(tmdb, "key", lambda: "k" * 32)
    picks = [("movie", n, 9) for n in range(1, 9)] + [("anime", 42, 8)]
    monkeypatch.setattr(dsclist, "seeds", lambda who, n=12: picks)
    asked = []

    def recs(s):
        asked.append(s[:2])
        if s[0] == "anime":
            return s, [{"kind": "anime", "mal": 77, "title": "Anime rec"}]
        return s, [{"kind": "movie", "tmdb": 100 + s[1], "title": "Rec %d" % s[1]}]
    monkeypatch.setattr(dsclist, "_recs", recs)
    started = []
    monkeypatch.setattr(dsclist, "_background", lambda who, k: started.append((who, k)))   # the thread itself is not run here
    first = dsclist.for_you(OWNER)
    assert len(first) == 6 and ("anime", 42) not in asked and len(started) == 1   # 6 movies first, the rest later
    dsclist._full(*started[0])
    full = dsclist.for_you(OWNER)
    assert len(full) == 9 and "Anime rec" in [i["title"] for i in full] and len(started) == 1   # complete: no new background run


def test_for_you_seeds_anime_tmdb_does_not_know(client, monkeypatch):
    monkeypatch.setitem(lib["items"]["101"], "tmdb", "3")
    monkeypatch.setitem(lib["items"], "300", dict(lib["items"]["300"], tmdb="", anime=True))
    monkeypatch.setattr(mal, "matches", lambda: {"300": {"mal": 52991, "source": "auto"}})
    for key, rating in (("101", 9), ("300", 10)):
        assert post(client, "/api/reviews", {"ref": lib["items"][key]["ref"], "key": key, "title": "T", "body": "Body of the review.", "rating": rating}).json["ok"]
    assert [s[:2] for s in dsclist.seeds(OWNER)] == [("anime", 52991), ("movie", 3)]


def test_anime_recommendations_from_anilist(monkeypatch):
    monkeypatch.setattr(mal, "anilist", lambda gql, variables=None, **k: {"Media": {"recommendations": {"nodes": [
        {"mediaRecommendation": {"idMal": 5114, "title": {"english": "Rec"}, "format": "TV", "coverImage": {"large": "https://evil.example/x.jpg"}}},
        {"mediaRecommendation": {"idMal": None}}, {"mediaRecommendation": None}]}}})
    s, items = dsclist._recs(("anime", 42, 9))
    assert [(i["kind"], i["mal"], i["title"], i["poster"]) for i in items] == [("anime", 5114, "Rec", "")]


def test_a_new_rating_refreshes_for_you(client, monkeypatch):
    monkeypatch.setattr(dsclist, "_fy", dsclist.OrderedDict({OWNER.lower(): (time.time(), [{"title": "old"}], True)}))
    ref = lib["items"]["101"]["ref"]
    assert post(client, "/api/reviews", {"ref": ref, "key": "101", "title": "T", "body": "Body of the review.", "rating": 9}).json["ok"]
    assert OWNER.lower() not in dsclist._fy
    dsclist._fy[OWNER.lower()] = (time.time(), [], True)
    assert post(client, "/api/reviews/delete", {"ref": ref}).json["ok"]
    assert OWNER.lower() not in dsclist._fy


# ---------------------------------------------------------------- signed out, and the page
def test_signed_out(client):
    out = new_client(client)
    for path in ("/api/cast?key=tmdb:tv:500", "/api/item/extra?key=tmdb:tv:500", "/api/similar?key=tmdb:tv:500",
                 "/api/discover/watch?key=tmdb:tv:500", "/api/discover/list?kind=show"):
        assert out.get(path).status_code == 401, path


def test_title_page_shows_cast_details_and_more_on_discover_pages():
    import os
    st = os.path.join(os.path.dirname(__file__), "..", "src", "static")
    app = open(os.path.join(st, "app.js"), encoding="utf-8").read()
    assert 'const castable = j.in_library && ["movie", "show", "season"].includes(j.level);' in app
    assert 'if (j.in_library && ["movie", "show", "season", "episode"].includes(j.level)) loadExtra(j.key);' in app
    sim = open(os.path.join(st, "similar.js"), encoding="utf-8").read()
    assert 'outside.map(it => dscCard(it, "More like this"))' in sim
    dh = open(os.path.join(st, "dschide.js"), encoding="utf-8").read()
    assert "esc(fmtDate(w.cinema_day" in dh
    notes = open(os.path.join(st, "notes.js"), encoding="utf-8").read()
    assert 'if (!j.in_library || j.external || !j.ref) return "";' in notes   # no ✎ Note on pages from outside
    dl = open(os.path.join(st, "dsclist.js"), encoding="utf-8").read()
    assert '${dhButtons(first, "dl")}' in dl and 'dhWireButtons("dl")' in dl


def test_lists_are_popups_with_both_buttons_always_there():
    import os
    st = os.path.join(os.path.dirname(__file__), "..", "src", "static")
    dh = open(os.path.join(st, "dschide.js"), encoding="utf-8").read()
    app = open(os.path.join(st, "app.js"), encoding="utf-8").read()
    disc = open(os.path.join(st, "discover.js"), encoding="utf-8").read()
    assert 'Not interested${esc(j ? " · " + (j.hidden_n || 0) : "")}' in dh and "(isAdmin() ? `<button" in dh   # at 0 too; Blocklist for admins
    assert 'id="${esc(idPrefix)}-rq"' not in dh   # 0.8.15: the Media hub is in the menu, no button on Discover
    assert "function setDiscover" not in dh and '["discover", "Discover"]' not in app and "settings/discover" not in disc
    assert 'dhButtons(j, "dsc")' in disc


def test_discover_page_blocked_n_for_admins_only(client, world, monkeypatch):
    from test_v086_dschide import _rows
    monkeypatch.setattr(discover, "page", lambda kind, region="": _rows())
    assert client.get("/api/discover?kind=all").json["blocked_n"] == 0
    assert "blocked_n" not in _guest(client).get("/api/discover?kind=all").json

