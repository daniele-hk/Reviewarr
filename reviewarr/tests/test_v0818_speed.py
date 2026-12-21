"""0.8.18 speed: the first visit of a title asks its outside sources together, not one after another (the 0.8.17
performance report: title extras 3 to 5 seconds, More like this about 2)."""
import time

import pytest

from reviewarr import extras, similar, tmdb
from reviewarr.library import lib

WAIT = 0.4   # each fake source takes this long: one after another they would add up


def _slow(log, name, answer):
    def fn(*a, **k):
        log.append(name)
        time.sleep(WAIT)
        return answer
    return fn


def test_title_extras_ask_tmdb_and_wikidata_together(monkeypatch):
    log = []
    monkeypatch.setattr(tmdb, "movie_info", _slow(log, "movie", {}))
    monkeypatch.setattr(tmdb, "release_dates", _slow(log, "dates", {}))
    monkeypatch.setattr(extras, "wikidata", _slow(log, "wikidata", {}))
    t0 = time.perf_counter()
    extras._warm({"level": "movie", "tmdb": "1", "imdb": "tt0000001"})
    took = time.perf_counter() - t0
    assert sorted(log) == ["dates", "movie", "wikidata"]
    assert took < 2 * WAIT   # together: about one wait, not three


def test_a_show_warms_its_tv_details_and_a_lone_lookup_starts_no_threads(monkeypatch):
    log = []
    monkeypatch.setattr(tmdb, "tv_info", _slow(log, "tv", {}))
    monkeypatch.setattr(extras, "wikidata", _slow(log, "wikidata", {}))
    extras._warm({"level": "show", "tmdb": "2", "imdb": "tt0000002"})
    assert sorted(log) == ["tv", "wikidata"]
    log.clear()
    extras._warm({"level": "show", "tmdb": "2", "imdb": ""})   # one source only: item_extra asks it itself
    assert log == []


def test_a_failing_lookup_while_warming_never_breaks_the_page(monkeypatch):
    def boom(*a, **k):
        raise OSError("down")
    monkeypatch.setattr(tmdb, "movie_info", boom)
    monkeypatch.setattr(tmdb, "release_dates", boom)
    monkeypatch.setattr(extras, "wikidata", lambda imdb: {})
    extras._warm({"level": "movie", "tmdb": "1", "imdb": "tt0000001"})   # no exception


@pytest.fixture()
def fake(monkeypatch):
    similar._cache["data"] = {}
    monkeypatch.setattr(similar, "write_json", lambda *a, **k: None)
    items = lib["items"]
    for k, t in (("101", 1001), ("102", 1002), ("103", 1003), ("104", 1004), ("105", 1005), ("200", 2000)):
        monkeypatch.setitem(items, k, dict(items[k], tmdb=str(t)))
    monkeypatch.setitem(items, "104", dict(items["104"], genres=["Drama"]))
    answers = {"/movie/1002/recommendations": [1001, 1003, 1005, 1004], "/movie/1002/similar": [1003]}

    def get(path, **kw):
        if not path.endswith("/keywords"):
            time.sleep(WAIT)
        return {"results": [{"id": i} for i in answers.get(path, [])]}
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(tmdb, "tmdb_get", get)
    yield
    similar._cache["data"] = {}


def test_more_like_this_asks_its_sources_together_and_keeps_the_same_order(client, fake):
    t0 = time.perf_counter()
    got = [i["key"] for i, _ in similar.candidates(lib["items"]["102"], "owner")]
    took = time.perf_counter() - t0
    assert got == ["104", "103", "105"]   # the same answer as 0.8.4's test (sources read in the same order)
    assert took < 2 * WAIT


def test_a_source_raising_outside_its_cache_guard_counts_as_empty(client, fake, monkeypatch):
    def boom(kind, tid):
        raise OSError("down")
    monkeypatch.setattr(similar, "_from_mdblist", boom)
    assert [i["key"] for i, _ in similar.candidates(lib["items"]["102"], "owner")] == ["104", "103", "105"]


def test_settings_reads_a_server_copy_again_only_when_it_changes(client, monkeypatch):
    import json
    import os

    from reviewarr import library
    path = os.path.join(library.SERVER_CACHE, "emby.json")
    os.makedirs(library.SERVER_CACHE, exist_ok=True)
    reads = []
    real = library.read_json
    monkeypatch.setattr(library, "read_json", lambda p, d=None: (reads.append(p), real(p, d))[1])
    library._kept.pop("emby", None)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"at": "2026-12-01", "items": {"a": {"key": "a", "level": "movie"}, "b": {"key": "b", "level": "episode"}}}, f)
        assert library._kept_copy("emby") == {"at": "2026-12-01", "titles": 1}
        assert library._kept_copy("emby") == {"at": "2026-12-01", "titles": 1}
        assert reads.count(path) == 1   # the second visit of Settings did not read the file
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"at": "2026-12-02", "items": {"a": {"key": "a", "level": "movie"}, "c": {"key": "c", "level": "show"}}}, f)
        os.utime(path, ns=(1, 2_000_000_000_000_000_000))   # a new time, whatever the clock's resolution
        assert library._kept_copy("emby") == {"at": "2026-12-02", "titles": 2}
        os.remove(path)
        assert library._kept_copy("emby") is None   # forgotten: no copy, nothing listed
    finally:
        if os.path.exists(path):
            os.remove(path)
        library._kept.pop("emby", None)


def test_settings_lists_the_kept_copies_as_before(client):
    r = client.get("/api/settings")
    assert r.status_code == 200 and isinstance(r.get_json()["library"]["kept"], dict)
