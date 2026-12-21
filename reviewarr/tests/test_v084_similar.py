"""0.8.4 More like this: library titles only, a genre in common, not watched first, the viewer's own titles added by
hand, MyAnimeList for anime, answers cached, the route for signed-in users only."""
import pytest

from conftest import login, new_client, post
from reviewarr import mal, manual, similar, tmdb
from reviewarr.library import lib


@pytest.fixture()
def fake(monkeypatch):
    similar._cache["data"] = {}
    monkeypatch.setattr(similar, "write_json", lambda *a, **k: None)
    items = lib["items"]
    for k, t in (("101", 1001), ("102", 1002), ("103", 1003), ("104", 1004), ("105", 1005), ("200", 2000)):
        monkeypatch.setitem(items, k, dict(items[k], tmdb=str(t)))
    monkeypatch.setitem(items, "104", dict(items["104"], genres=["Drama"]))   # Civil War, not watched: a drama here
    calls = []
    answers = {"/movie/1002/recommendations": [1001, 1003, 1005, 1004, 999999], "/movie/1002/similar": [1003]}

    def get(path, **kw):
        calls.append(path)
        return {"results": [{"id": i} for i in answers.get(path, [])]}
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(tmdb, "tmdb_get", get)
    yield calls
    similar._cache["data"] = {}


def _keys(who, key="102"):
    return [i["key"] for i, _ in similar.candidates(lib["items"][key], who)]


def test_only_library_titles_with_a_genre_in_common_not_watched_first(client, fake):
    # Past Lives (Drama, Romance): Dune (sci-fi) is dropped, Civil War (not watched) comes first, then Oppenheimer
    # (named by two sources), then Perfect Days; the TMDB id missing from the library is ignored
    assert _keys("owner") == ["104", "103", "105"]


def test_answers_are_cached(client, fake):
    _keys("owner")
    n = len(fake)
    _keys("owner")
    assert len(fake) == n


def test_a_failing_source_is_not_asked_at_once(client, fake, monkeypatch):
    # 0.8.5: the local score still finds the library titles alike (likeness.py), the source is not asked again
    def boom(path, **kw):
        fake.append(path)
        raise OSError("down")
    monkeypatch.setattr(tmdb, "tmdb_get", boom)
    first = _keys("owner")
    n = len([p for p in fake if not p.endswith("/keywords")])
    assert _keys("owner") == first and len([p for p in fake if not p.endswith("/keywords")]) == n


def test_titles_added_by_hand_count_for_their_owner_only(client, fake, monkeypatch):
    mine = {"key": "m7", "level": "movie", "title": "Aftersun", "year": 2022, "tmdb": "1005", "imdb": "", "genres": ["Drama"],
            "manual": True, "anime": False, "ref": "m7", "label": "Aftersun", "short": "Aftersun"}
    monkeypatch.setattr(manual, "tops", lambda who, cat=None: [mine] if who == "owner" else [])
    assert "m7" in _keys("owner")
    assert "m7" not in _keys("someone-else")


def test_anime_uses_myanimelist(client, fake, monkeypatch):
    items = lib["items"]
    monkeypatch.setitem(items, "777", dict(items["300"], key="777", ref="777", title="Mushishi", tvdb="", imdb="tt0807832", watched=False))
    monkeypatch.setattr(mal, "matches", lambda: {"300": {"mal": 52991, "source": "ids"}, "777": {"mal": 457, "source": "ids"}})
    monkeypatch.setattr(mal, "enabled", lambda: True)
    asked = []
    monkeypatch.setattr(similar, "_from_mal", lambda mid: asked.append(mid) or [["mal", "457", ""], ["mal", "1", ""]])
    assert _keys("owner", "300") == ["777"] and asked == [52991]


def test_mdblist_recommendations_are_read_loosely():
    assert similar._mdb_ids({"ids": {"tmdb": 12, "imdb": "tt0111161"}, "mediatype": "movie"}, "movie") == [["tmdb", "12", "movie"], ["imdb", "tt0111161", "movie"]]
    assert similar._mdb_ids({"id": 44, "type": "show"}, "movie") == [["tmdb", "44", "show"]]
    assert similar._mdb_ids({"imdb_id": "<script>", "id": "x"}, "movie") == []


def test_the_route(client, fake):
    r = client.get("/api/similar?key=102")
    assert r.status_code == 200 and [i["key"] for i in r.json["items"]] == ["104", "103", "105"]
    assert r.json["items"][1]["status"] == "watched" and "poster" in r.json["items"][0]
    assert client.get("/api/similar?key=nope").status_code == 404


def test_the_route_needs_an_account_and_never_shows_another_users_title(client, fake, monkeypatch):
    nobody = new_client(client)
    assert nobody.get("/api/similar?key=102").status_code == 401
    post(client, "/api/users", {"username": "guestsim", "password": "Passw0rd!x", "role": "user"})
    g = new_client(client)
    login(g, "guestsim", "Passw0rd!x")
    monkeypatch.setattr(manual, "get", lambda who, key: {"key": key, "level": "movie"} if who == "owner" else None)
    assert g.get("/api/similar?key=m42").status_code == 404     # the owner's title added by hand


def test_the_route_is_rate_limited(client, fake):
    codes = [client.get("/api/similar?key=102").status_code for _ in range(121)]
    assert codes[-1] == 429 and set(codes[:120]) == {200}
