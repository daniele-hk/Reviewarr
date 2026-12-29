"""0.8.6 Discover, the rows: movies and shows from TMDB, anime from AniList (Jikan when AniList fails);
every signed-in user sees them; each poster says whether the title is in the library or waiting in Radarr / Sonarr;
Japanese animation stays in the Anime rows; pictures only through Reviewarr's proxies."""
import pytest

from conftest import login, new_client, post
from reviewarr import arr, colls, discover, mal, tmdb
from reviewarr.library import lib


def _guest(client):
    assert post(client, "/api/users", {"username": "guest", "password": "Guest-word-123!", "role": "user"}).json["ok"]
    g = new_client(client)
    login(g, "guest", "Guest-word-123!")
    return g


def _m(i, title, **kw):
    return dict({"id": i, "title": title, "release_date": "2026-05-01", "overview": "Plot of %s" % title, "poster_path": "/p%d.jpg" % i,
                 "genre_ids": [18], "original_language": "en"}, **kw)


def _tv(i, name, **kw):
    return dict({"id": i, "name": name, "first_air_date": "2026-02-01", "overview": "Plot", "poster_path": "/t%d.jpg" % i,
                 "genre_ids": [18], "original_language": "en", "origin_country": ["US"]}, **kw)


def _al(i, mal_id, title):
    return {"id": i, "idMal": mal_id, "format": "TV", "title": {"romaji": title + " (romaji)", "english": title}, "startDate": {"year": 2026},
            "description": "A <i>story</i> &amp; more<br>", "coverImage": {"large": "https://s4.anilist.co/file/anilistcdn/media/anime/cover/large/bx%d-abc.jpg" % i}}


@pytest.fixture()
def world(client, monkeypatch):
    discover.clear()
    calls = {"tmdb": [], "al": 0, "jikan": []}

    def get(path, **params):
        calls["tmdb"].append((path, params))
        if path == "/genre/movie/list":
            return {"genres": [{"id": 28, "name": "Action"}, {"id": 18, "name": "Drama"}]}
        if path == "/genre/tv/list":
            return {"genres": [{"id": 80, "name": "Crime"}]}
        if path in ("/movie/popular", "/trending/movie/week", "/discover/movie"):
            return {"results": [_m(693134, "Dune: Part Two"), _m(2, "Waiting Movie"), _m(3, "Free Movie"),
                                _m(4, "Anime Movie", original_language="ja", genre_ids=[16])]}
        if path in ("/discover/tv", "/trending/tv/week"):
            return {"results": [_tv(10, "Free Show"), _tv(11, "Sonarr Show"), _tv(12, "Anime Show", original_language="ja", genre_ids=[16, 10759])]}
        if path == "/trending/all/week":
            return {"results": [dict(_m(3, "Free Movie"), media_type="movie"), dict(_tv(10, "Free Show"), media_type="tv"),
                                {"id": 99, "name": "A Person", "media_type": "person"}]}
        return {"results": []}

    def anilist(gql, variables=None, max_bytes=0):
        calls["al"] += 1
        calls["vars"] = variables
        rows = [_al(1, 5114, "Library Anime"), _al(2, 6000, "Sonarr Anime"), _al(3, 7000, "Free Anime"), {"id": 4, "idMal": None}]
        return {k: {"media": rows} for k in ("trending", "season", "next", "popular")}

    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(tmdb, "tmdb_get", get)
    monkeypatch.setattr(mal, "anilist", anilist)
    monkeypatch.setattr(mal, "matches", lambda: {"301": {"mal": 5114, "source": "auto"}})
    monkeypatch.setitem(mal._ids, "mal2tvdb", {6000: 555})
    monkeypatch.setattr(arr, "radarr_tmdb_ids", lambda: {2})
    monkeypatch.setattr(arr, "_series_ids", lambda: [(555, None), (777, 11)])
    items = lib["items"]
    monkeypatch.setitem(items, "101", dict(items["101"], tmdb="693134"))
    monkeypatch.setitem(items, "301", dict(items["101"], key="301", level="show", tmdb="", anime=True, show_key=""))
    yield calls
    discover.clear()


def _row(page, rid):
    return next((r for r in page["rows"] if r["id"] == rid), None)


def _by_title(row):
    return {i["title"]: i for i in row["items"]}


# ---------------------------------------------------------------- the rows
def test_all_has_the_rows_in_order(world):
    p = discover.page("all", "IT")
    assert p["ok"] and p["tmdb"]
    assert [r["id"] for r in p["rows"]] == ["trending", "movie:popular", "movie:genres", "movie:upcoming", "movie:studios", "show:popular",
                                           "show:genres", "show:upcoming", "show:networks", "anime:season", "anime:popular", "anime:next",
                                           "anime:genres", "anime:studios"]
    assert _row(p, "movie:upcoming")["note"] == "in IT"
    assert _row(p, "anime:season")["note"] == "%s %s" % tuple(x.title() if isinstance(x, str) else x for x in discover.season_of()[0])


def test_each_switch_keeps_only_its_rows(world):
    for kind, first in (("movie", "movie:trending"), ("show", "show:trending"), ("anime", "anime:trending")):
        ids = [r["id"] for r in discover.page(kind)["rows"]]
        assert ids[0] == first and all(i.startswith(kind) for i in ids)


def test_marks_links_and_pictures(world):
    p = discover.page("all")
    movies = _by_title(_row(p, "movie:popular"))
    assert movies["Dune: Part Two"]["mark"] == "lib" and movies["Dune: Part Two"]["link"] == "#/title/101"
    assert movies["Waiting Movie"]["mark"] == "wait" and movies["Waiting Movie"]["link"] == "#/title/tmdb:movie:2"
    assert movies["Free Movie"]["mark"] == "" and movies["Free Movie"]["poster"] == "/api/tmdb-img?p=/p3.jpg"
    shows = _by_title(_row(p, "show:popular"))
    assert shows["Sonarr Show"]["mark"] == "wait" and shows["Free Show"]["link"] == "#/title/tmdb:tv:10"
    anime = _by_title(_row(p, "anime:season"))
    assert anime["Library Anime"]["mark"] == "lib" and anime["Library Anime"]["link"] == "#/title/301"
    assert anime["Sonarr Anime"]["mark"] == "wait" and anime["Free Anime"]["link"] == "#/title/mal:7000"
    assert anime["Free Anime"]["plot"] == "A story & more" and anime["Free Anime"]["poster"].startswith("/api/mal-img?u=https%3A%2F%2Fs4.anilist.co")
    assert len(anime) == 3   # an entry without a MyAnimeList id has no title page: left out


def test_japanese_animation_only_in_the_anime_rows(world):
    p = discover.page("all")
    assert "Anime Movie" not in _by_title(_row(p, "movie:popular"))
    assert "Anime Show" not in _by_title(_row(p, "show:popular"))
    assert "A Person" not in _by_title(_row(p, "trending"))


def test_trending_of_all_mixes_in_anime(world):
    titles = [i["title"] for i in _row(discover.page("all"), "trending")["items"]]
    assert titles[:3] == ["Free Movie", "Free Show", "Library Anime"]


def test_upcoming_uses_the_region_and_dates(world):
    discover.page("movie", "IT")
    up = [p for path, p in world["tmdb"] if path == "/discover/movie"][0]
    assert up["region"] == "IT" and up["release_date.gte"] and up["with_release_type"] == "2|3"
    discover.clear()
    world["tmdb"].clear()
    discover.page("movie", "it; drop")   # not a country code: ignored
    up = [p for path, p in world["tmdb"] if path == "/discover/movie"][0]
    assert "region" not in up and up["primary_release_date.gte"]


def test_rows_are_kept_and_one_anilist_query_serves_four_rows(world):
    discover.page("all")
    n, al = len(world["tmdb"]), world["al"]
    assert al == 1
    discover.page("all")
    assert len(world["tmdb"]) == n and world["al"] == al


def test_without_a_tmdb_key_only_anime(world, monkeypatch):
    monkeypatch.setattr(tmdb, "key", lambda: "")
    p = discover.page("all")
    assert not p["tmdb"] and p["rows"] and all(r["id"].startswith("anime") for r in p["rows"])
    assert not world["tmdb"]


def test_jikan_when_anilist_fails(world, monkeypatch):
    def broken(*a, **k):
        raise ValueError("down")

    def jikan(path, **params):
        world["jikan"].append(path)
        return {"data": [{"mal_id": 42, "title": "Jikan Anime", "type": "TV", "year": 2026, "synopsis": "From MAL",
                          "images": {"jpg": {"large_image_url": "https://cdn.myanimelist.net/images/anime/1/2l.jpg"}}}]}
    monkeypatch.setattr(mal, "anilist", broken)
    monkeypatch.setattr(mal, "_jikan", jikan)
    it = _row(discover.page("anime"), "anime:season")["items"][0]
    assert it["title"] == "Jikan Anime" and it["link"] == "#/title/mal:42" and it["poster"].startswith("/api/mal-img?u=")
    assert "/seasons/now" in world["jikan"]


def test_a_failure_keeps_the_last_good_row(world, monkeypatch):
    discover.page("movie")
    for k, (at, v) in list(discover._cache.items()):
        discover._cache[k] = (at - discover.TTL - 1, v)   # every row is old

    def down(path, **params):
        raise OSError("TMDB down")
    monkeypatch.setattr(tmdb, "tmdb_get", down)
    assert "Free Movie" in _by_title(_row(discover.page("movie"), "movie:popular"))


def test_seasons():
    import datetime
    assert discover.season_of(datetime.date(2026, 11, 28)) == (("FALL", 2026), ("WINTER", 2027))
    assert discover.season_of(datetime.date(2026, 12, 31)) == (("FALL", 2026), ("WINTER", 2027))   # 0.9.7: Winter starts in January
    assert discover.season_of(datetime.date(2027, 1, 1)) == (("WINTER", 2027), ("SPRING", 2027))
    assert discover.season_of(datetime.date(2027, 2, 2)) == (("WINTER", 2027), ("SPRING", 2027))
    assert discover.season_of(datetime.date(2027, 7, 1)) == (("SUMMER", 2027), ("FALL", 2027))


def test_plots_are_plain_text_and_bad_pictures_dropped(world, monkeypatch):
    it = discover._tm(_m(5, "X", poster_path="/../../etc/passwd"), "movie")
    assert it["poster"] == ""
    assert discover._plain("<script>alert(1)</script>Hi &lt;b&gt;") == "alert(1)Hi <b>"   # shown with esc() on the page


# ---------------------------------------------------------------- pictures
def test_anilist_covers_go_through_the_proxy_only_from_anilist():
    assert colls.al_img("https://s4.anilist.co/file/anilistcdn/media/anime/cover/large/bx1-abc.jpg").startswith("/api/mal-img?u=")
    assert colls.al_img("https://s4.anilist.co/file/anilistcdn/media/anime/banner/1-abc.jpg").startswith("/api/mal-img?u=")
    assert colls.al_img("https://s4.anilist.co/file/anilistcdn/user/avatar/large/1.png") == ""
    assert colls.al_img("https://evil.example/file/anilistcdn/media/anime/cover/large/bx1.jpg") == ""


def test_proxy_refuses_other_addresses(client):
    assert client.get("/api/mal-img?u=https://s4.anilist.co/file/anilistcdn/user/avatar/large/1.png").status_code == 404
    assert client.get("/api/mal-img?u=https://s4.anilist.co.evil.example/file/anilistcdn/media/anime/cover/large/bx1.jpg").status_code == 404


# ---------------------------------------------------------------- the route
def test_route_for_every_signed_in_user(client, world):
    r = client.get("/api/discover?kind=movie")
    assert r.status_code == 200 and r.json["ok"] and r.json["rows"]
    g = _guest(client)
    assert g.get("/api/discover").json["ok"]
    assert g.get("/api/discover?kind=anime").json["rows"][0]["id"] == "anime:trending"


def test_route_signed_out_and_bad_section(client, world):
    assert client.get("/api/discover?kind=../etc").status_code == 400
    assert new_client(client).get("/api/discover").status_code == 401


def test_route_before_the_first_account(anon):
    assert anon.get("/api/discover").status_code == 401


def test_route_uses_the_users_own_region(client, world):
    from conftest import OWNER
    from reviewarr.db import set_prefs
    set_prefs(OWNER, {"regions": {"cinema": "FR"}})
    assert _row(client.get("/api/discover?kind=movie").json, "movie:upcoming")["note"] == "in FR"


# ---------------------------------------------------------------- the page
def test_page_in_the_menu_and_its_own_script():
    import os
    from conftest import ROOT
    st = os.path.join(ROOT, "src", "static")
    html = open(os.path.join(st, "index.html"), encoding="utf-8").read()
    assert html.count('href="#/discover"') == 2   # side menu and the phone's More sheet
    assert html.index('data-r="library/anime"') < html.index('data-r="discover"') < html.index('<div class="sec">Reviews</div>')
    assert "/static/discover.js?v=" in html
    app = open(os.path.join(st, "app.js"), encoding="utf-8").read()
    assert 'v === "discover"' in app and "function viewDiscover" not in app   # the page lives in discover.js
    js = open(os.path.join(st, "discover.js"), encoding="utf-8").read()
    assert 'pref("dscHide"' in js and 'pref("dscKind"' in js and "esc(it.plot)" in js
    assert 'id="help-discover"' in open(os.path.join(st, "help.html"), encoding="utf-8").read()
