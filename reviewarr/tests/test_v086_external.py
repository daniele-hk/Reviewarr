"""0.8.6 Discover, delivery 3: title pages for shows (tmdb:tv:<id>, its seasons and episodes) and anime (mal:<id>) that
are not in the library. They look like library items (review, draft, notes work), nothing is marked watched, the refs
follow the library's so a review stays with the title when it arrives, and the library item wins once it is there."""
import urllib.error

import pytest

from conftest import login, new_client, post
from reviewarr import external, mal, tmdb
from reviewarr.library import lib


def _guest(client):
    assert post(client, "/api/users", {"username": "guest", "password": "Guest-word-123!", "role": "user"}).json["ok"]
    g = new_client(client)
    login(g, "guest", "Guest-word-123!")
    return g


def _ep(n, title):
    return {"episode_number": n, "name": title, "air_date": "2024-03-0%d" % n, "overview": "Plot %d" % n, "still_path": "/e%d.jpg" % n, "runtime": 44}


SHOWS = {
    500: {"name": "Night Shift", "first_air_date": "2024-03-01", "overview": "Nurses at night.", "genres": [{"name": "Drama"}],
          "created_by": [{"name": "Ana Ruiz"}], "networks": [{"name": "HBO"}], "status": "Returning Series", "episode_run_time": [45],
          "poster_path": "/p500.jpg", "backdrop_path": "/b500.jpg", "origin_country": ["US"],
          "seasons": [{"season_number": 0, "name": "Specials", "episode_count": 1},
                      {"season_number": 1, "name": "Season 1", "episode_count": 2, "air_date": "2024-03-01", "poster_path": "/s1.jpg"},
                      {"season_number": 2, "name": "Season 2", "episode_count": 1, "air_date": "2025-03-01"}]},
    600: {"name": "Blade Hunters", "first_air_date": "2019-04-01", "overview": "Demons.", "genres": [{"name": "Animation"}, {"name": "Action"}],
          "origin_country": ["JP"], "status": "Ended", "poster_path": "/p600.jpg", "backdrop_path": "/b600.jpg",
          "seasons": [{"season_number": n, "name": "Season %d" % n, "episode_count": 2, "poster_path": "/a%d.jpg" % n} for n in (1, 2, 3)]},
}
EPISODES = {(500, 1): [_ep(1, "Pilot"), _ep(2, "Rounds")], (500, 2): [_ep(1, "Back")], (600, 3): [_ep(1, "Arc begins"), _ep(2, "Arc ends")]}
MAL = {
    41: {"id": 41, "title": "Kimetsu Arc (romaji)", "title_en": "Blade Hunters: Swordsmith Arc", "type": "TV", "year": 2023, "start": "2023-04-09",
         "episodes": 11, "synopsis": "The swordsmith village.", "genres": ["Action"], "picture": "https://cdn.myanimelist.net/images/anime/1/41l.jpg"},
    42: {"id": 42, "title": "Hoshi no Uta", "title_en": "", "type": "TV", "year": 2026, "start": "2026-01-05", "episodes": 12,
         "synopsis": "Songs of stars.", "genres": ["Drama"], "picture": "https://cdn.myanimelist.net/images/anime/2/42.jpg"},
    43: {"id": 43, "title": "Sora Movie", "title_en": "Sky: The Movie", "type": "Movie", "year": 2022, "start": "2022-07-01", "episodes": 1,
         "minutes": 104, "synopsis": "A flight.", "genres": ["Adventure"], "picture": "https://cdn.myanimelist.net/images/anime/3/43l.jpg"},
}


@pytest.fixture()
def world(client, monkeypatch):
    calls = []
    monkeypatch.setitem(tmdb._meta, "data", {})
    monkeypatch.setattr(tmdb, "flush_meta", lambda *a, **k: None)
    monkeypatch.setattr(tmdb, "key", lambda: "k" * 32)

    def get(path, **params):
        calls.append(path)
        parts = path.strip("/").split("/")
        if parts[0] == "tv" and int(parts[1]) in SHOWS:
            tid = int(parts[1])
            if len(parts) == 2:
                return SHOWS[tid]
            if parts[2] == "external_ids":
                return {"imdb_id": "tt70000%02d" % (tid // 100)}
            if parts[2] == "aggregate_credits":
                return {"cast": [{"name": "Lee Park", "total_episode_count": 3, "roles": [{"character": "Nurse"}]}]}
            if parts[2] == "season" and (tid, int(parts[3])) in EPISODES:
                return {"episodes": EPISODES[(tid, int(parts[3]))]}
        if path == "/find/9000" and params.get("external_source") == "tvdb_id":
            return {"tv_results": [{"id": 600}]}
        if path == "/find/tt7000043":
            return {"movie_results": [{"id": 700}]}
        raise urllib.error.HTTPError("https://api.themoviedb.org" + path, 404, "Not Found", {}, None)

    monkeypatch.setattr(tmdb, "tmdb_get", get)
    monkeypatch.setattr(tmdb, "movie_info", lambda tid: {"title": "Sky", "imdb": "tt7000043", "poster": "/m700.jpg", "backdrop": "/mb700.jpg",
                                                         "directors": ["Mori"], "actors": ["Aoi"], "minutes": 104} if str(tid) == "700" else {})
    monkeypatch.setattr(mal, "get", lambda mid, refresh=False: MAL.get(int(mid)))
    monkeypatch.setattr(mal, "cached", lambda mid: MAL.get(int(mid)))
    monkeypatch.setattr(mal, "load_ids", lambda download=True: {"mal2tvdb": {41: 9000}, "mal2season": {41: ("9000", 3)},
                                                                "imdb": {"tt7000043": 43}, "tvdb": {}, "mal2al": {}})
    monkeypatch.setattr(mal, "matches", lambda: {})
    monkeypatch.setattr(external, "_al_seen", {})

    def anilist(gql, variables=None, **kw):
        calls.append("anilist:%s" % variables["m"])
        if variables["m"] != 77:
            return {"Media": None}
        return {"Media": {"format": "TV_SHORT", "title": {"romaji": "Tsuki no Ie", "english": "House of the Moon"},
                          "startDate": {"year": 2026, "month": 4, "day": 2}, "episodes": 12, "duration": 24, "genres": ["Drama", 5],
                          "description": "A <b>quiet</b> story &amp; a moon.<br>",
                          "coverImage": {"large": "https://s4.anilist.co/file/anilistcdn/media/anime/cover/large/bx77-abc.jpg"}}}
    monkeypatch.setattr(mal, "anilist", anilist)
    return calls


def test_show_page_from_tmdb(client, world):
    j = client.get("/api/item?key=tmdb:tv:500").json
    assert j["found"] and j["external"] and j["discover"] and j["level"] == "show" and j["label"] == "Night Shift (2024)"
    assert j["poster"] == "/api/tmdb-img?p=/p500.jpg&s=w342" and j["backdrop"].startswith("/api/tmdb-img?p=/b500.jpg")
    assert j["genres"] == ["Drama"] and j["summary"] == "Nurses at night." and j["imdb"] == "tt7000005" and j["ref"] == "tt7000005"
    assert j["directors"] == ["Ana Ruiz"] and not j["anime"]
    assert [k["key"] for k in j["children"]] == ["tmdb:tv:500:s1", "tmdb:tv:500:s2"]   # no specials, read-only
    assert all(not k["watched"] and k["status"] == "unwatched" for k in j["children"]) and j["status"] == "unwatched"
    assert j["eps_total"] == 3 and not j["eps_seen"]
    assert {"id": "tmdb", "label": "TMDB", "url": "https://www.themoviedb.org/tv/500"} in j["links"]
    assert not any(lk["id"] in ("plex", "jellyfin") for lk in j["links"])
    assert j["follow"]["kind"] == "show" and j["follow"]["tmdb"] == "500"


def test_season_and_episode_pages(client, world):
    s = client.get("/api/item?key=" + "tmdb:tv:500:s1").json
    assert s["level"] == "season" and s["ref"] == "tt7000005:s1" and s["eps_total"] == 2
    assert [c["key"] for c in s["crumbs"]] == ["tmdb:tv:500", "tmdb:tv:500:s1"] and s["crumbs"][0]["label"] == "Night Shift (2024)"
    assert [k["key"] for k in s["children"]] == ["tmdb:tv:500:s1e1", "tmdb:tv:500:s1e2"]
    assert s["siblings"] == {"prev": None, "next": {"key": "tmdb:tv:500:s2", "label": "Season 2"}}
    assert s["poster"] == "/api/tmdb-img?p=/s1.jpg&s=w342" and s["genres"] == ["Drama"] and s["summary"] == "Nurses at night."
    e = client.get("/api/item?key=tmdb:tv:500:s1e2").json
    assert e["level"] == "episode" and e["title"] == "Rounds" and e["ref"] == "tt7000005:s1e2" and e["summary"] == "Plot 2"
    assert [c["key"] for c in e["crumbs"]] == ["tmdb:tv:500", "tmdb:tv:500:s1", "tmdb:tv:500:s1e2"]
    assert e["siblings"]["prev"]["key"] == "tmdb:tv:500:s1e1" and e["siblings"]["next"] is None
    assert e["links"][-1]["url"] == "https://www.themoviedb.org/tv/500/season/1/episode/2"
    for bad in ("tmdb:tv:500:s7", "tmdb:tv:500:s1e9", "tmdb:tv:501"):
        assert client.get("/api/item?key=" + bad).status_code == 404


def test_review_draft_and_note_on_a_season(client, world):
    r = post(client, "/api/reviews", {"ref": "tt7000005:s1", "key": "tmdb:tv:500:s1", "title": "Good", "body": "Strong first season.", "rating": 8})
    assert r.json["ok"] and r.json["review"]["plex_key"] == "tmdb:tv:500:s1"
    assert client.get("/api/item?key=tmdb:tv:500:s1").json["review"]["title"] == "Good"
    assert post(client, "/api/drafts", {"ref": "tt7000005", "key": "tmdb:tv:500", "body": "Notes on the show"}).json["ok"]
    assert client.get("/api/item?key=tmdb:tv:500").json["draft"]["body"] == "Notes on the show"
    assert post(client, "/api/notes", {"key": "tmdb:tv:500:s1e1", "ref": "tt7000005:s1e1", "body": "Great pilot"}).json["ok"]


def test_library_item_wins(client, world, monkeypatch):
    monkeypatch.setitem(lib["items"]["200"], "tmdb", "500")
    assert client.get("/api/item?key=tmdb:tv:500").json["key"] == "200"
    assert client.get("/api/item?key=tmdb:tv:500:s2").json["key"] == "202"
    assert client.get("/api/item?key=tmdb:tv:500:s2e1").json["key"] == "221"
    monkeypatch.setattr(mal, "matches", lambda: {"301": {"mal": 42, "source": "auto"}})
    assert client.get("/api/item?key=mal:42").json["key"] == "301"


def test_anime_season_from_mal_with_tmdb_episodes(client, world):
    j = client.get("/api/item?key=mal:41").json
    assert j["found"] and j["external"] and j["discover"] and j["key"] == "mal:41" and j["level"] == "season" and j["anime"]
    assert j["title"] == "Blade Hunters: Swordsmith Arc" and j["summary"] == "The swordsmith village." and j["season"] == 3
    assert j["ref"] == "tt7000006:s3"   # the library's ref of that season: the review follows it
    assert [c["key"] for c in j["crumbs"]] == ["tmdb:tv:600", "mal:41"]
    assert [k["key"] for k in j["children"]] == ["tmdb:tv:600:s3e1", "tmdb:tv:600:s3e2"]
    assert j["poster"] == "/api/tmdb-img?p=/a3.jpg&s=w342" and j["backdrop"].startswith("/api/tmdb-img?p=/b600.jpg")
    assert j["mal"]["id"] == 41 and any(lk["id"] == "mal" and lk["url"].endswith("/anime/41") for lk in j["links"])
    assert client.get("/api/item?key=tmdb:tv:600").json["anime"]   # Japanese animation


def test_anime_without_tmdb_uses_mal_picture(client, world):
    j = client.get("/api/item?key=mal:42").json
    assert j["level"] == "show" and j["label"] == "Hoshi no Uta (2026)" and j["ref"] == "mal:42" and j["children"] == []
    assert j["poster"] == "/api/mal-img?u=https%3A%2F%2Fcdn.myanimelist.net%2Fimages%2Fanime%2F2%2F42.jpg" and j["backdrop"] == ""
    assert not any(lk["id"] == "tmdb" for lk in j["links"])
    r = post(client, "/api/reviews", {"ref": "mal:42", "key": "mal:42", "title": "Nice", "body": "Lovely songs.", "rating": 7})
    assert r.json["ok"] and client.get("/api/item?key=mal:42").json["review"]["title"] == "Nice"


def test_anime_movie_borrows_its_tmdb_movie(client, world):
    j = client.get("/api/item?key=mal:43").json
    assert j["level"] == "movie" and j["title"] == "Sky: The Movie" and j["ref"] == "tt7000043" and j["minutes"] == 104
    assert j["poster"] == "/api/tmdb-img?p=/m700.jpg&s=w342" and j["directors"] == ["Mori"]
    assert {"id": "tmdb", "label": "TMDB", "url": "https://www.themoviedb.org/movie/700"} in j["links"]


def test_bad_keys_never_reach_outside(client, world):
    for bad in ("tmdb:tv:abc", "tmdb:tv:12345678901", "tmdb:tv:5:s1e", "tmdb:tv:5:s1234", "tmdb:tv:-5", "tmdb:tv:5/../x",
                "mal:-1", "mal:1234567890", "mal:1e3", "mal:", "mal:7 ", "tmdb:show:5"):
        assert client.get("/api/item?key=" + bad).status_code == 404, bad
    assert world == []
    assert client.get("/api/item?key=mal:99").status_code == 404   # unknown on MAL


def test_without_tmdb_key(client, world, monkeypatch):
    monkeypatch.setattr(tmdb, "key", lambda: "")
    assert client.get("/api/item?key=tmdb:tv:500").status_code == 404
    j = client.get("/api/item?key=mal:41").json   # MAL still describes it
    assert j["level"] == "show" and j["poster"].startswith("/api/mal-img?u=") and j["ref"] == "mal:41"


def test_signed_out_and_other_users(client, world):
    signed_out = new_client(client)
    assert signed_out.get("/api/item?key=tmdb:tv:500").status_code == 401
    assert signed_out.get("/api/item?key=mal:41").status_code == 401
    assert post(client, "/api/drafts", {"ref": "tt7000005", "key": "tmdb:tv:500", "body": "Mine"}).json["ok"]
    assert post(client, "/api/reviews", {"ref": "mal:42", "key": "mal:42", "title": "Mine", "body": "Owner's review.", "rating": 7}).json["ok"]
    g = _guest(client)
    j = g.get("/api/item?key=tmdb:tv:500").json
    assert j["found"] and j["draft"] is None and j["review"] is None
    assert g.get("/api/item?key=mal:42").json["review"] is None
    assert post(signed_out, "/api/drafts", {"ref": "tt7000005", "key": "tmdb:tv:500", "body": "x"}).status_code == 401
    assert post(signed_out, "/api/reviews", {"ref": "mal:42", "key": "mal:42", "body": "x"}).status_code == 401


def test_anilist_describes_it_when_mal_does_not_answer(client, world):
    j = client.get("/api/item?key=mal:77").json   # mal.get gives None (Jikan down): AniList by the MAL id
    assert j["found"] and j["level"] == "show" and j["title"] == "House of the Moon" and j["year"] == 2026 and j["genres"] == ["Drama"]
    assert j["summary"] == "A quiet story & a moon." and j["released"] == "2026-04-02" and j["mal"]["id"] == 77
    assert j["poster"].startswith("/api/mal-img?u=https%3A%2F%2Fs4.anilist.co%2F")
    client.get("/api/item?key=mal:77")
    assert world.count("anilist:77") == 1   # remembered: no second wait for MAL or AniList
    assert client.get("/api/item?key=mal:78").status_code == 404
