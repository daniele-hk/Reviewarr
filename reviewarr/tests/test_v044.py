import json
import os
import time

from conftest import post
from reviewarr import colls, library, mal, reviewlinks, tmdb
from reviewarr.db import get_prefs

FRIEREN = {"id": 52991, "title": "Sousou no Frieren", "title_en": "Frieren: Beyond Journey's End", "type": "TV", "start": "2023-09-29",
           "year": 2023, "episodes": 28, "minutes": 24, "score": 9.3, "votes": 500000, "rank": 1, "status": "finished_airing",
           "picture": "", "related": [{"id": 56885, "rel": "sequel"}, {"id": 99, "rel": "character"}]}
S2 = dict(FRIEREN, id=56885, title="Sousou no Frieren 2nd Season", title_en="Frieren Season 2", start="2026-01-16", year=2026,
          score=None, status="not_yet_aired", related=[{"id": 52991, "rel": "prequel"}])


def _fake_mal(monkeypatch, entries):
    calls = []
    monkeypatch.setattr(mal, "fetch", lambda i: calls.append(i) or entries[int(i)])
    mal._cache["data"] = {}
    mal._fr["data"] = {"by_id": {}, "groups": {}}
    return calls


def test_id_table_matches_seasons(client, monkeypatch, tmp_path):
    table = {"17617": {"tvdb_id": 424536, "tvdb_season": 1, "tvdb_epoffset": 0, "mal_id": 52991, "anilist_id": 1},
             "18000": {"tvdb_id": 424536, "tvdb_season": 2, "tvdb_epoffset": 0, "mal_id": 56885},
             "18001": {"tvdb_epoffset": 0, "mal_id": 1, "imdb_id": "tt15239678"}}
    p = tmp_path / "ids.json"
    p.write_text(json.dumps(table))
    monkeypatch.setattr(mal, "IDS_PATH", str(p))
    mal._ids["at"] = 0
    ids = mal.load_ids(download=False)
    assert ids["tvdb"][("424536", 1)] == [(0, 52991)] and ids["imdb"]["tt15239678"] == 1
    show, season = library.lib["items"]["300"], library.lib["items"]["301"]
    assert mal.match_one(show) == (52991, "table") and mal.match_one(season) == (52991, "table")
    monkeypatch.setattr(mal, "search", lambda q, limit=8: [dict(FRIEREN, id=7, type="Movie", year=2016, title="Your Name", title_en="Your Name.")])
    movie = dict(library.lib["items"]["101"], imdb="tt0", title="Your Name", year=2016)
    assert mal.match_one(movie) == (7, "search")
    assert mal.match_one(dict(movie, year=2001))[0] == 0     # a year too far is not a match
    mal._ids["at"] = 0


def test_tick_matches_scores_and_franchise(client, monkeypatch):
    calls = _fake_mal(monkeypatch, {52991: FRIEREN, 56885: S2})
    monkeypatch.setattr(mal, "recheck_long_shows", lambda: 0)   # it downloads the ID table: a slow network used up the time of the tick
    monkeypatch.setattr(mal, "match_one", lambda i: (52991, "table"))
    mal.state.update(last=0, running=False)
    assert mal.tick() > 0
    assert mal.mal_of(library.lib["items"]["301"]) == 52991
    assert mal.franchise_of(52991) == "52991" and mal.franchises()["groups"]["52991"]["ids"] == [52991, 56885]
    assert 99 not in calls                                   # "character" relations are not part of a franchise
    library._mm["at"] = 0
    src, val, txt = library.audience(library.lib["items"]["300"])
    assert (src, val, txt) == ("mal", 9.3, "9.30")
    j = client.get("/api/item?key=301").json
    assert j["mal"]["id"] == 52991 and j["mal"]["score"] == 9.3 and j["group"] == {"kind": "Franchise", "id": "a52991", "count": 2}
    assert any(l["id"] == "mal" and l["url"].endswith("/52991") for l in j["links"])
    assert j["review_buttons"]["section"] == "anime" and j["review_buttons"]["buttons"][0]["id"] == "mal"
    page = client.get("/api/collection?id=a52991").json
    assert [p["title"] for p in page["parts"]] == ["Frieren: Beyond Journey's End", "Frieren Season 2"]
    assert page["parts"][0]["key"] and not page["parts"][1].get("key")
    assert client.get("/api/collections?cat=anime").json["items"][0]["owned"] == 1
    # episodes never get a MAL link
    assert not any(l["id"] == "mal" for l in client.get("/api/item?key=211").json["links"])


def test_change_match_by_hand(client, monkeypatch):
    _fake_mal(monkeypatch, {52991: FRIEREN, 56885: S2})
    r = post(client, "/api/mal/match", {"key": "301", "mal": 56885})
    assert r.json["ok"] and mal.matches()["301"] == {"mal": 56885, "source": "manual"}
    assert post(client, "/api/mal/match", {"key": "211", "mal": 1}).status_code == 404     # not on episodes
    monkeypatch.setattr(mal, "get", lambda i, refresh=False: None)
    assert post(client, "/api/mal/match", {"key": "301", "mal": 123}).status_code == 404


def test_audience_fallbacks():
    i = dict(library.lib["items"]["101"], aud={"tmdb": 7.9, "rt": 91})
    assert library.audience(i) == ("tmdb", 7.9, "7.9")
    assert library.audience(dict(i, aud={"rt": 91})) == ("rt", 9.1, "91%")
    assert library.audience(dict(i, aud={})) == (None, None, "")


def test_review_buttons(client):
    p = client.get("/api/me/review-buttons").json
    assert [b["id"] for b in p["buttons"]][:2] == ["imdb", "mal"] and p["defaults"]["anime"] == "mal" and "{tmdb}" not in p["placeholders"]
    r = post(client, "/api/me/review-buttons", {"custom": [{"name": "Serializd", "url": "https://www.serializd.com/search?q={title}", "sections": ["show"]}],
                                               "defaults": {"movie": "letterboxd"}})
    assert r.json["ok"], r.json
    assert post(client, "/api/me/review-buttons", {"custom": [{"name": "X", "url": "javascript:alert(1)"}]}).status_code == 400
    assert post(client, "/api/me/review-buttons", {"custom": [{"name": "X", "url": "https://x.org/{password}"}]}).status_code == 400
    library.lib["items"]["101"]["tmdb"] = "693134"
    b = client.get("/api/item?key=101").json["review_buttons"]["buttons"]
    assert b[0]["id"] == "letterboxd" and b[0]["url"] == "https://letterboxd.com/tmdb/693134/"
    show = client.get("/api/item?key=200").json["review_buttons"]["buttons"]
    assert any(x["name"] == "Serializd" and x["url"].endswith("q=The%20Bear") for x in show)
    # a site that needs an id the title lacks is left out
    library.lib["items"]["101"]["tmdb"] = ""
    assert all(x["id"] != "letterboxd" for x in client.get("/api/item?key=101").json["review_buttons"]["buttons"])


def test_movie_collections(client, monkeypatch):
    monkeypatch.setattr(tmdb, "key", lambda: "k" * 32)
    for k, t in (("101", "693134"), ("102", "438631")):
        library.lib["items"][k]["tmdb"] = t
    calls = []

    def fake(path, **params):
        calls.append(path)
        if path.startswith("/movie/"):
            return {"belongs_to_collection": {"id": 726871, "name": "Dune Collection"}}
        return {"name": "Dune Collection", "overview": "Arrakis.", "parts": [
            {"id": 693134, "title": "Dune: Part Two", "release_date": "2024-02-27", "poster_path": "/b.jpg"},
            {"id": 438631, "title": "Dune", "release_date": "2021-09-15", "poster_path": "/a.jpg"},
            {"id": 1170608, "title": "Dune: Part Three", "release_date": "2099-12-18", "poster_path": "/c.jpg"}]}
    monkeypatch.setattr(tmdb, "tmdb_get", fake)
    colls._state["last"] = 0
    assert sorted(colls.todo()) == ["438631", "693134"]
    colls._state["running"] = True
    colls._run(colls.todo())          # what tick() starts in the background
    assert not colls.todo() and not colls._state["running"]
    items = client.get("/api/collections?cat=movie").json["items"]
    assert items[0]["name"] == "Dune Collection" and items[0]["owned"] == 2 and items[0]["total"] == 3 and items[0]["next"]["title"] == "Dune: Part Three"
    page = client.get("/api/collection?id=m726871").json
    assert [p["title"] for p in page["parts"]] == ["Dune", "Dune: Part Two", "Dune: Part Three"]
    assert page["parts"][2]["link"] == "" and "key" not in page["parts"][2]    # neither in the library nor in Radarr: no page to open
    assert client.get("/api/item?key=101").json["group"]["kind"] == "Collection"
    assert client.get("/api/collection?id=x1").status_code == 404
