"""0.8.5 More like this, the local side (likeness.py): library titles alike by genres, TMDB keywords, people, studio,
collection and year count even when no outside source names them; the sources add to that score; weak matches only
fill in when there are few; the library items are never changed; keywords are looked up in the background and kept."""
import pytest

from fakelib import _base
from reviewarr import likeness, similar, tmdb
from reviewarr.library import lib


@pytest.fixture()
def world(monkeypatch):
    similar._cache["data"] = {}
    monkeypatch.setattr(similar, "write_json", lambda *a, **k: None)
    monkeypatch.setattr(tmdb, "write_json", lambda *a, **k: None)
    monkeypatch.setitem(tmdb._meta, "data", {})
    monkeypatch.setattr(likeness, "_failed", {})
    likeness._idf_cache.update(sig=None)
    items = lib["items"]
    # the seed: a heist drama by a director; every other movie shares Drama with it
    monkeypatch.setitem(items, "102", dict(items["102"], tmdb="1002", genres=["Drama", "Crime"], directors=["Ann Lee"], studio="A24"))
    extra = {
        "120": dict(genres=["Drama", "Crime"], directors=["Ann Lee"], kw=["heist", "bank robbery", "betrayal"]),   # very alike, no source
        "121": dict(genres=["Drama"], kw=["heist"]),                                                                # a little alike
        "122": dict(genres=["Drama"], kw=[]),                                                                      # only the genre
        "123": dict(genres=["Comedy"], kw=["heist", "bank robbery"]),                                              # no genre in common
        "124": dict(genres=["Drama"], kw=[], watched=True, named=True),                                            # named by TMDB
    }
    for n, (k, x) in enumerate(extra.items()):
        monkeypatch.setitem(items, k, _base(k, "movie", "Extra %s" % k, year=2020, tmdb=str(1200 + n), genres=x["genres"],
                                            directors=x.get("directors", []), watched=x.get("watched", False)))
    # 0.8.5: a show and an anime movie, as alike as can be: never under a movie
    monkeypatch.setitem(items, "130", _base("130", "show", "Heist Show", year=2020, tmdb="1300", genres=["Drama", "Crime"], directors=["Ann Lee"]))
    monkeypatch.setitem(items, "131", _base("131", "movie", "Heist Anime", year=2020, tmdb="1310", genres=["Drama", "Crime"], directors=["Ann Lee"],
                                            anime=True, section="Anime"))
    kw = {"1002": ["heist", "bank robbery", "betrayal", "family"], "1300": ["heist", "bank robbery"], "1310": ["heist", "bank robbery"]}
    kw.update({str(1200 + n): x["kw"] for n, x in enumerate(extra.values())})
    calls = []

    def get(path, **params):
        calls.append(path)
        parts = path.strip("/").split("/")
        if parts[-1] == "keywords":
            return {"keywords": [{"id": n, "name": w} for n, w in enumerate(kw.get(parts[1], []))]}
        if path == "/movie/1002/recommendations":
            return {"results": [{"id": 1204}]}
        return {"results": []}
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(tmdb, "tmdb_get", get)
    for k in list(extra) + ["101", "102", "103", "104", "105", "130", "131"]:
        i = items[k]
        if i.get("tmdb"):
            likeness._lookup(i["level"], int(i["tmdb"]))
    calls.clear()
    yield calls
    similar._cache["data"] = {}


def _keys(key="102", who="owner"):
    return [i["key"] for i, _ in similar.candidates(lib["items"][key], who)]


def test_a_close_library_title_shows_up_without_any_source(client, world):
    got = _keys()
    assert got[0] == "120"            # same director, genres and rare keywords: first, though no source names it
    assert "123" not in got           # keywords in common but no genre: still dropped


def test_the_sources_add_to_the_local_score(client, world):
    s = {i["key"]: i for i, _ in similar.candidates(lib["items"]["102"], "owner")}
    assert "124" in s                 # only a genre in common, but TMDB names it


def test_weak_matches_only_fill_in_when_there_are_few(client, world, monkeypatch):
    assert "122" in _keys()           # few good ones: the closest of the rest fill in
    monkeypatch.setattr(similar, "FILL", 2)
    got = _keys()
    assert "122" not in got and "120" in got and "124" in got   # the close one and the one a source names stay


def test_watched_titles_still_come_last(client, world):
    got = _keys()
    assert got[-1] == "124" or lib["items"][got[-1]].get("watched")


def test_the_library_items_are_not_changed(client, world):
    before = {k: dict(v) for k, v in lib["items"].items()}
    _keys()
    assert {k: dict(v) for k, v in lib["items"].items()} == before


def test_keywords_are_kept_and_only_missing_ones_are_asked(client, world, monkeypatch):
    assert likeness.keywords_of(lib["items"]["120"]) == {"heist", "bank robbery", "betrayal"}
    assert _keys() and not any(p.endswith("/keywords") for p in world)   # all known: nothing asked
    tmdb._meta["data"].pop("kw:movie:1002")
    _keys()
    assert [p for p in world if p.endswith("/keywords")] == ["/movie/1002/keywords"]   # only the missing one, the page's


def test_the_background_lookup_stops_when_tmdb_refuses(client, world, monkeypatch):
    import urllib.error
    monkeypatch.setitem(tmdb._meta, "data", {})
    n = {"c": 0}

    def refuse(path, **params):
        n["c"] += 1
        raise urllib.error.HTTPError(path, 429, "Too Many Requests", {}, None)
    monkeypatch.setattr(tmdb, "tmdb_get", refuse)
    jobs = likeness.todo()
    assert jobs
    likeness._state["running"] = True
    likeness._run(jobs)
    assert likeness.progress()["error"] and not likeness.progress()["running"]
    assert n["c"] <= 6 + 1            # the running workers finish, nothing more is asked


def test_a_failed_seed_lookup_is_not_repeated_at_once(client, world, monkeypatch):
    monkeypatch.setitem(tmdb._meta, "data", {})
    n = {"c": 0}

    def down(path, **params):
        n["c"] += 1
        raise OSError("down")
    monkeypatch.setattr(tmdb, "tmdb_get", down)
    assert likeness.ensure_keywords(lib["items"]["102"]) == set()
    assert likeness.ensure_keywords(lib["items"]["102"]) == set() and n["c"] == 1


def test_only_titles_of_the_same_section(client, world):
    from reviewarr.library import section_of
    got = _keys()
    assert got and "130" not in got and "131" not in got          # a movie: movies only, no shows, no anime
    assert all(section_of(lib["items"][k]) == "movie" for k in got)
    assert all(section_of(lib["items"][k]) == "anime" for k in _keys("131"))   # an anime: anime only
    assert "131" not in _keys("130") and "300" not in _keys("130")             # a show: shows only, no anime


def test_with_enough_good_titles_not_watched_no_watched_one_is_shown(client, world, monkeypatch):
    monkeypatch.setattr(similar, "LIMIT", 1)   # one good title not watched (120): the watched one named by TMDB (124) is left out
    monkeypatch.setattr(similar, "FILL", 0)
    got = _keys()
    assert got == ["120"]


def test_the_route_still_needs_a_signed_in_user(anon):
    assert anon.get("/api/similar?key=102").status_code == 401
