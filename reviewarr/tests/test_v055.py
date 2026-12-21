from conftest import post
from reviewarr import extras, library, mal


def test_long_titles_are_searched_in_shorter_ways():
    v = mal._variants("Fate/Grand Order the Movie: Divine Realm of the Round Table: Camelot 1 Wandering; Agateram")
    assert any(x.startswith("Camelot") for x in v) or any("Movie" not in x for x in v)
    assert mal._variants("Pluto") == []


def test_variant_results_must_still_look_like_the_title(monkeypatch):
    rows = [{"id": 7, "title": "Koukaku Kidoutai Arise: Pyrophoric Cult", "title_en": "Ghost in the Shell Arise: Pyrophoric Cult", "type": "Movie", "year": 2015},
            {"id": 8, "title": "Pyrophoric", "title_en": "", "type": "Movie", "year": 2015}]
    monkeypatch.setattr(mal, "search", lambda q, limit=8: rows if "Pyrophoric" in q and "Ghost" not in q else [])
    monkeypatch.setattr(mal, "_by_anilist", lambda *a, **k: 0)
    assert mal._find("Ghost in the Shell: Arise - Border 5: Pyrophoric Cult", 2015, "Movie") == (7, "search")


def test_animation_that_is_not_anime_goes_back_to_movies(client, tmp_path, monkeypatch):
    monkeypatch.setattr(library, "KIND_AUTO_PATH", str(tmp_path / "auto.json"))
    monkeypatch.setattr(library, "KIND_PATH", str(tmp_path / "kind.json"))
    key = next(k for k, i in library.lib["items"].items() if i["level"] == "movie")
    item = dict(library.lib["items"][key], anime=True, genres=["Animation", "Comedy"], section="Movies", tmdb="502356")
    monkeypatch.setitem(library.lib["items"], key, item)
    mal.set_match(key, 0, "manual")
    monkeypatch.setattr(mal, "matches", lambda: {key: {"mal": 0, "source": "manual"}})
    monkeypatch.setattr("reviewarr.tmdb.orig_lang", lambda kind, t: "en")
    assert mal.reclassify() == 1 and library.lib["items"][key]["anime"] is False


def test_trivia_sentences_stand_on_their_own():
    assert not extras._standalone("However, due to scheduling conflicts, he exited the project in January 2025.")
    assert not extras._standalone("Smith and Christopher Wilkinson; only Smith received final credit for the screenplay.")
    assert extras._standalone("Ridley Scott originally wanted Paul Mescal for the lead, before Jacob Elordi was cast in 2025.")
    s = extras._sentences("The script was written by Mark L. Smith and Chris Wilkinson. Only Smith got the credit.")
    assert s[0].endswith("Chris Wilkinson.") and len(s) == 2


def test_match_now_tries_the_not_found_again(client, monkeypatch):
    monkeypatch.setattr(mal, "test", lambda cid=None: {"ok": True})
    monkeypatch.setattr(mal, "tick", lambda **k: 0)
    monkeypatch.setitem(mal.state, "running", False)   # a matching run left by an earlier test would answer "running"
    mal.set_match("x1", 0, "none")
    assert post(client, "/api/mal/run", {}).json["count"] >= 1
    assert "x1" not in mal.matches()
