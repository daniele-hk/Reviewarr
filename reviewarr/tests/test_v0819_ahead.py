"""0.8.19: the first visits after a restart, the lighter Jellyfin scan, the time an episode goes on air."""
import threading
import time
from datetime import date, timedelta

import pytest

from conftest import post
from reviewarr import arr, discover, extras, jellyfin, mdblist, tmdb, warmup

WAIT = 0.3


@pytest.fixture()
def apps(client, monkeypatch):
    post(client, "/api/settings/integrations", {"values": {"radarr_url": "http://radarr:7878", "sonarr_url": "http://sonarr:8989"},
                                                "secrets": {"radarr_key": "radarrkey123", "sonarr_key": "sonarrkey123"}})
    arr.forget()
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setitem(tmdb._meta, "data", {})
    monkeypatch.setattr(tmdb, "flush_meta", lambda force=False: None)
    yield client
    arr.forget()
    arr.errors.clear()


def _wait(cond):
    for _ in range(80):
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_missing_release_dates_are_asked_together(apps, monkeypatch):
    soon = (date.today() + timedelta(days=3)).isoformat()
    monkeypatch.setattr(arr, "_get", lambda app, path, **p: [{"tmdbId": n, "title": "M%d" % n} for n in range(1, 7)] if app == "radarr" else [])
    asked = []

    def slow(path, **kw):
        asked.append(path)
        time.sleep(WAIT)
        return {"results": [{"iso_3166_1": "IT", "release_dates": [{"type": 3, "release_date": soon}]}]}
    monkeypatch.setattr(tmdb, "tmdb_get", slow)
    t0 = time.perf_counter()
    ev = arr.movie_events(date.today(), date.today() + timedelta(days=13), {"cinema": "IT", "digital": ""})
    assert time.perf_counter() - t0 < 3 * WAIT   # six, one after another, would take 6
    assert len(ev) == 6 and len(asked) == 6 and {e["date"] for e in ev} == {soon}


def test_every_calendar_view_of_a_month_uses_one_copy(apps, monkeypatch):
    calls = []
    monkeypatch.setattr(arr, "_get", lambda app, path, **p: calls.append((app, p["start"], p["end"])) or [])
    for a, b in ((date(2026, 3, 2), date(2026, 3, 8)), (date(2026, 3, 9), date(2026, 3, 22)), (date(2026, 3, 1), date(2026, 3, 31))):
        arr.events(a, b, {})
    assert sorted(calls) == [("radarr", "2026-03-01", "2026-04-01"), ("sonarr", "2026-03-01", "2026-04-01")]
    assert arr._months(date(2026, 12, 15), date(2027, 1, 2)) == (date(2026, 12, 1), date(2027, 2, 1))


def test_an_older_list_is_shown_while_the_new_one_is_read(apps, monkeypatch):
    monkeypatch.setattr(arr, "_get", lambda app, path, **p: [{"tmdbId": 2}])
    arr._lists["movies"] = (time.time() - 120, {1})
    assert arr.radarr_tmdb_ids() == {1}
    assert _wait(lambda: arr._lists["movies"][1] == {2})
    arr._lists["movies"] = (time.time() - 3600, {1})   # too old: never shown
    assert arr.radarr_tmdb_ids() == {2}


def test_a_list_dropped_meanwhile_is_not_put_back(apps, monkeypatch):
    go = threading.Event()
    monkeypatch.setattr(arr, "_get", lambda app, path, **p: go.wait(3) and [{"tmdbId": 2}])
    arr._lists["movies"] = (time.time() - 120, {1})
    arr.radarr_tmdb_ids()
    arr.forget()   # another Radarr address
    go.set()
    assert _wait(lambda: "movies" not in arr._refreshing)
    assert "movies" not in arr._lists


def test_discover_shows_the_older_row_and_reads_it_again(monkeypatch):
    discover._cache["x"] = (time.time() - discover.TTL - 60, ["old"])
    try:
        assert discover._cached("x", lambda: ["new"]) == ["old"]
        assert _wait(lambda: discover._cache["x"][1] == ["new"])
        discover._cache["x"] = (time.time() - discover.TTL - discover.STALE - 60, ["old"])
        assert discover._cached("x", lambda: ["new"]) == ["new"]
    finally:
        discover._cache.pop("x", None)


def test_following_asks_together_and_needs_a_sign_in(apps, anon, monkeypatch):
    from reviewarr import notify
    mine = [{"fkey": "movie:%d" % n, "kind": "movie", "tmdb": str(n), "imdb": "tt%07d" % n, "title": "M", "year": "", "poster": "", "key": "",
             "created": "", "muted": "", "steps": []} for n in range(1, 7)]
    monkeypatch.setattr(notify, "follows", lambda who: mine)
    monkeypatch.setattr(tmdb, "tmdb_get", lambda path, **kw: time.sleep(WAIT) or {"results": []})
    from reviewarr.routes_notify import follows_ahead
    t0 = time.perf_counter()
    follows_ahead(mine)
    assert time.perf_counter() - t0 < 3 * WAIT
    assert tmdb.dates_ahead(range(1, 7)) == []
    for path in ("/api/follows", "/api/calendar", "/api/discover"):
        assert anon.get(path).status_code == 401


def test_the_pages_are_read_ahead_and_a_failure_stops_nothing(apps, monkeypatch):
    seen = []
    monkeypatch.setattr(arr, "events", lambda *a: seen.append("calendar"))

    def down(kind, region=""):
        raise OSError("unreachable")
    monkeypatch.setattr(discover, "page", down)
    done = warmup.run()
    assert seen and done and "discover" not in done and "following" in done


def test_jellyfin_gives_only_what_each_level_needs(monkeypatch):
    sent = []
    monkeypatch.setattr(jellyfin.SERVER, "request", lambda path, params=None, **kw: sent.append(params) or {"Items": [], "TotalRecordCount": 7})
    jellyfin.SERVER.library_items("a" * 32, "episode", 0)
    assert jellyfin.SERVER.library_total("a" * 32, "episode") == 7
    jellyfin.SERVER.library_items("a" * 32, "movie", 0)
    ep, total, movie = sent
    assert "People" not in ep["Fields"] and "Overview" not in ep["Fields"] and "ProviderIds" in ep["Fields"]
    assert ep["EnableTotalRecordCount"] == "false" and total["EnableTotalRecordCount"] == "true"
    assert all(f in movie["Fields"] for f in ("People", "Studios", "Genres", "Overview", "ProductionLocations"))


def test_the_time_an_episode_airs(apps, monkeypatch):
    calls = []

    def get(app, path, **p):
        calls.append(path)
        return [{"id": 9, "tvdbId": 77, "tmdbId": 5}] if path == "series" else [
            {"episodeNumber": 1, "airDateUtc": "2026-12-09T02:00:00Z"}, {"episodeNumber": 2, "airDateUtc": "<b>"}, {"episodeNumber": 3}]
    monkeypatch.setattr(arr, "_get", get)
    show = {"tvdb": "77", "tmdb": "5"}
    assert arr.air_time(show, 1, 1, "2026-12-08") == "2026-12-09T02:00:00Z"
    assert arr.air_time(show, 1, 1, "2026-11-01") == ""   # another numbering
    assert arr.air_time(show, 1, 2, "2026-12-08") == "" == arr.air_time(show, 1, 3, "2026-12-08")
    assert arr.air_time(show, None, 1, "2026-12-08") == "" == arr.air_time({}, 1, 1, "2026-12-08")
    assert calls == ["series", "episode"]   # the season is asked once
    monkeypatch.setattr(tmdb, "tv_info", lambda tid: {})
    monkeypatch.setattr(mdblist, "key", lambda: "")
    ep = {"released": "2026-12-08", "season": 1, "episode": 1}
    assert extras.episode_rows(ep, show)[0] == ["Aired", {"d": "2026-12-08", "t": "2026-12-09T02:00:00Z"}]
    assert arr.air_time({"tvdb": "404"}, 1, 1, "2026-12-08") == ""   # not in Sonarr
