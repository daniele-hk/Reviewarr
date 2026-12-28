"""0.8.6 Discover, delivery 5: the grid behind "See all ›" and the cards (TMDB, AniList for anime),
its sort and filters (only clean values reach TMDB), the user's saved filter sets, the keyword search and "For you"."""
import pytest

from conftest import OWNER, new_client, post
from test_v086_external import _guest
from reviewarr import discover, dschide, dsclist, mal, tmdb
from reviewarr.db import db
from reviewarr.library import lib


def _r(i, title, **kw):
    return dict({"id": i, "title": title, "name": title, "release_date": "2024-05-01", "first_air_date": "2024-05-01", "overview": "Plot",
                 "poster_path": "/p%d.jpg" % i, "genre_ids": [18], "original_language": "en", "origin_country": ["US"]}, **kw)


@pytest.fixture()
def tm(client, monkeypatch):
    calls = []
    dsclist.clear()
    discover._cache.clear()
    monkeypatch.setattr(dsclist, "_fy", dsclist.OrderedDict())
    monkeypatch.setitem(tmdb._meta, "data", {})
    monkeypatch.setattr(tmdb, "flush_meta", lambda *a, **k: None)
    monkeypatch.setattr(tmdb, "key", lambda: "k" * 32)
    monkeypatch.setattr(discover, "_have", lambda: {"tmdb": {("movie", "104"): "104"}, "mal": {}, "radarr": {"5"}, "sonarr_tmdb": set(),
                                                     "sonarr_tvdb": set(), "mal2tvdb": {}})

    def get(path, **params):
        calls.append((path, params))
        if path == "/genre/movie/list":
            return {"genres": [{"id": 878, "name": "Science Fiction"}, {"id": 18, "name": "Drama"}]}
        if path.startswith("/discover/") or path.startswith("/trending/") or path == "/movie/popular":
            return {"total_pages": 900, "total_results": 18000, "results": [
                _r(1, "One"), _r(104, "In the library"), _r(5, "In Radarr"),
                _r(9, "Anime", original_language="ja", genre_ids=[16], origin_country=["JP"]), {"id": "x"}, "junk"]}
        if path.endswith("/recommendations"):
            seed = int(path.split("/")[2])
            return {"results": [_r(seed * 10, "Rec of %d" % seed), _r(31, "Shared"), _r(104, "In the library")]}
        if path == "/search/keyword":
            return {"results": [{"id": 4379, "name": "time travel"}, {"id": "bad", "name": "x"}]}
        raise AssertionError(path)
    monkeypatch.setattr(tmdb, "tmdb_get", get)
    return calls


def test_clean_drops_what_is_not_valid():
    f = dsclist.clean({"src": "evil", "sort": "1;DROP", "genre": "878,18,abc,99,12", "year_from": "1800", "year_to": "2020", "rt_min": "0",
                       "rt_max": "9999", "rating": "11", "lang": "EN", "country": "usa", "keywords": "1,2,3,4,5,6", "provider": "8,-1",
                       "cert": "<b>", "company": "41077", "network": "213"}, "movie")
    assert f == {"src": "discover", "sort": "popularity", "genre": [878, 18, 99], "year_to": 2020, "rt_min": 0, "keywords": [1, 2, 3, 4, 5],
                 "provider": [8], "company": 41077}
    a = dsclist.clean({"genre": "Action,Nope,Sci-Fi", "studio": "569", "lang": "ja", "src": "season"}, "anime")
    assert a == {"src": "season", "sort": "popularity", "genre": ["Action", "Sci-Fi"], "studio": 569}
    assert dsclist.as_query(dict(f)) == "company=41077&genre=878,18,99&keywords=1,2,3,4,5&provider=8&rt_min=0&sort=popularity&src=discover&year_to=2020"


def test_movie_grid_with_filters(client, tm):
    j = client.get("/api/discover/list?kind=movie&genre=878&sort=rating&year_from=2020&rating=7&provider=8&lang=ko&page=2").json
    assert j["ok"] and j["title"] == "Science Fiction movies" and j["page"] == 2 and j["pages"] == 500 and j["total"] == 18000
    assert [(i["title"], i["mark"]) for i in j["items"]] == [("One", ""), ("In the library", "lib"), ("In Radarr", "wait")]   # no anime
    path, p = [c for c in tm if c[0].startswith("/discover/")][-1]
    assert path == "/discover/movie" and p["page"] == 2 and p["sort_by"] == "vote_average.desc" and p["vote_count.gte"] == 200
    assert p["with_genres"] == "878" and p["primary_release_date.gte"] == "2020-01-01" and p["vote_average.gte"] == 7
    assert p["with_original_language"] == "ko" and "with_watch_providers" not in p   # no country chosen: no provider filter
    assert j["items"][0]["link"] == "#/title/tmdb:movie:1" and j["items"][1]["link"] == "#/title/104"


def test_rows_lists_and_hidden_titles(client, tm):
    assert client.get("/api/discover/list?kind=movie&src=trending").json["title"] == "Trending movies"
    last = lambda: [p for p, _ in tm if not p.startswith("/genre/")][-1]   # the names of the genres are read once, whenever they are needed
    assert last() == "/trending/movie/week"
    assert client.get("/api/discover/list?kind=all&src=trending").json["ok"] and last() == "/trending/all/week"
    j = client.get("/api/discover/list?kind=show&network=213").json
    p = [c for c in tm if c[0] == "/discover/tv"][-1][1]
    assert j["title"] == "Netflix shows" and p["with_networks"] == "213" and p["without_genres"] == "10763,10767"
    assert client.get("/api/discover/list?kind=movie&company=41077").json["title"] == "A24 movies"
    dschide.set_hidden(OWNER, "movie", 1, {"title": "One"})
    assert [i["title"] for i in client.get("/api/discover/list?kind=movie&src=popular").json["items"]] == ["In the library", "In Radarr"]
    for bad in ("kind=people", "kind=all", "kind=all&src=popular", ""):
        assert client.get("/api/discover/list?" + bad).status_code == 400, bad
    assert client.get("/api/discover/list?kind=movie&page=99999").json["page"] == 500
    n = len(tm)
    assert client.get("/api/discover/list?kind=movie&src=popular").json["ok"] and len(tm) == n   # kept one hour


def test_anime_grid_from_anilist(client, tm, monkeypatch):
    seen = []

    def al(gql, variables=None, **kw):
        seen.append((gql, variables))
        media = [{"id": 1, "idMal": 41, "format": "TV", "title": {"english": "Blade"}, "startDate": {"year": 2023}, "coverImage": {"large": ""}},
                 {"id": 2, "title": {"english": "No MAL id"}}]
        if "Studio(" in gql:
            return {"Studio": {"media": {"pageInfo": {"lastPage": 3, "total": 120}, "nodes": media}}}
        return {"Page": {"pageInfo": {"lastPage": 7, "total": 280}, "media": media}}
    monkeypatch.setattr(mal, "anilist", al)
    j = client.get("/api/discover/list?kind=anime&genre=Action&year_from=2020&rating=8&sort=date").json
    assert j["ok"] and j["title"] == "Action anime" and j["pages"] == 7 and [i["link"] for i in j["items"]] == ["#/title/mal:41"]
    v = seen[-1][1]
    assert v["g"] == ["Action"] and v["from"] == 20200000 and v["score"] == 80 and v["sort"] == ["START_DATE_DESC"] and v["p"] == 1
    j = client.get("/api/discover/list?kind=anime&studio=569").json
    assert j["title"] == "MAPPA anime" and "Studio(" in seen[-1][0] and seen[-1][1]["id"] == 569 and j["pages"] == 3
    client.get("/api/discover/list?kind=anime&src=season")
    assert seen[-1][1]["season"] in ("WINTER", "SPRING", "SUMMER", "FALL")

    def down(*a, **k):
        raise ValueError("AniList did not answer")
    monkeypatch.setattr(mal, "anilist", down)
    assert client.get("/api/discover/list?kind=anime&genre=Drama").status_code == 502


def test_for_you_from_the_best_rated(client, tm, monkeypatch):
    monkeypatch.setitem(lib["items"]["101"], "tmdb", "3")
    monkeypatch.setitem(lib["items"]["102"], "tmdb", "4")
    monkeypatch.setitem(lib["items"]["103"], "tmdb", "6")
    for key, rating in (("101", 9), ("102", 8), ("103", 6)):   # 6 is not a favourite
        assert post(client, "/api/reviews", {"ref": lib["items"][key]["ref"], "key": key, "title": "T", "body": "Body of the review.", "rating": rating}).json["ok"]
    assert [s[:2] for s in dsclist.seeds(OWNER)] == [("movie", 3), ("movie", 4)]
    monkeypatch.setattr(discover, "page", lambda kind, region="": {"ok": True, "kind": kind, "tmdb": True, "region": "", "rows": [
        {"id": "trending", "type": "posters", "title": "Trending", "items": []}, {"id": "movie:popular", "type": "posters", "title": "Popular", "items": []}]})
    from reviewarr import dscrows
    monkeypatch.setattr(dscrows, "_people", lambda: [])   # the People row of an earlier test, or of this one, is not what is tried here
    discover._cache.pop("people", None)
    rows = client.get("/api/discover?kind=all").json["rows"]
    assert [r["id"] for r in rows] == ["trending", "foryou", "movie:popular"]
    assert [i["title"] for i in rows[1]["items"]] == ["Shared", "Rec of 3", "Rec of 4"]   # recommended twice first; the library's left out
    j = client.get("/api/discover/list?kind=all&src=foryou").json
    assert j["title"] == "For you" and j["pages"] == 1 and "In the library" in [i["title"] for i in j["items"]]
    g = _guest(client)
    assert all(r["id"] != "foryou" for r in g.get("/api/discover?kind=all").json["rows"])   # someone else's ratings never show


def test_keywords_search(client, tm):
    assert client.get("/api/discover/keywords?q=time").json == {"ok": True, "items": [{"id": 4379, "name": "time travel"}]}
    assert client.get("/api/discover/keywords?q=t").json["items"] == []   # one letter: nothing asked
    codes = [client.get("/api/discover/keywords?q=w%d" % n).status_code for n in range(45)]
    assert 429 in codes


def test_saved_filter_sets_are_per_user(client, tm):
    r = post(client, "/api/discover/sets", {"name": "  Korean   thrillers ", "kind": "movie", "filters": {"genre": "53", "lang": "ko", "src": "x", "evil": "1"}})
    assert r.json["ok"] and r.json["sets"] == [{"name": "Korean thrillers", "kind": "movie", "q": "genre=53&lang=ko&sort=popularity&src=discover"}]
    assert post(client, "/api/discover/sets", {"name": "korean THRILLERS", "kind": "movie", "filters": {"lang": "ko"}}).json["sets"][0]["q"] == "lang=ko&sort=popularity&src=discover"
    for bad in ({"name": "", "kind": "movie"}, {"name": "x", "kind": "people"}, {"name": "x", "kind": "movie", "filters": "genre=1"}):
        assert post(client, "/api/discover/sets", bad).status_code in (200, 400)
    assert post(client, "/api/discover/sets", {"name": "", "kind": "movie"}).status_code == 400
    for n in range(25):
        post(client, "/api/discover/sets", {"name": "s%d" % n, "kind": "show", "filters": {}})
    assert len(client.get("/api/discover/sets").json["sets"]) == 20
    assert post(client, "/api/discover/sets", {"name": "one more", "kind": "show"}).status_code == 400
    g = _guest(client)
    assert g.get("/api/discover/sets").json["sets"] == []
    assert post(g, "/api/discover/sets/delete", {"name": "s1"}).json["sets"] == []
    assert any(s["name"] == "s1" for s in client.get("/api/discover/sets").json["sets"])
    assert post(client, "/api/discover/sets/delete", {"name": "S1"}).json["ok"]
    assert not any(s["name"] == "s1" for s in client.get("/api/discover/sets").json["sets"])


def test_signed_out(client):
    out = new_client(client)
    with db() as c:   # 0.8.18: the admin's own setup state is a prefs row already; nothing may be added by a stranger
        before = c.execute("SELECT owner, data FROM prefs ORDER BY owner").fetchall()
    for path in ("/api/discover/list?kind=movie", "/api/discover/keywords?q=time", "/api/discover/sets"):
        assert out.get(path).status_code == 401, path
    for path in ("/api/discover/sets", "/api/discover/sets/delete"):
        assert post(out, path, {"name": "x", "kind": "movie"}).status_code == 401, path
    with db() as c:
        assert c.execute("SELECT owner, data FROM prefs ORDER BY owner").fetchall() == before
