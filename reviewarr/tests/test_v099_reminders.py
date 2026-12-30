"""0.9.9: "Time to review" only for what is really over, and titles outside the library on Silo's watchlist."""
import urllib.error
from datetime import date, datetime, timedelta, timezone

import pytest
from conftest import OWNER, post

from reviewarr import airing, arr, library, mal, notify, tmdb

TODAY = date.today()


def _days(n):
    return (TODAY - timedelta(days=n)).isoformat()


@pytest.fixture
def show(client, monkeypatch):
    """Frieren, both episodes out watched three days ago; reminders on since a month."""
    from reviewarr.db import change_prefs
    items = library.lib["items"]
    at = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat(timespec="seconds")
    for k in ("300", "301"):
        monkeypatch.setitem(items, k, dict(items[k], watched_at=at, added=_days(100), released=_days(100)))
    monkeypatch.setitem(items, "300", dict(items["300"], tmdb=""))
    change_prefs(OWNER, lambda p: p.setdefault("notify", {}).update(since=_days(20) + "T00:00:00+00:00"))
    monkeypatch.setattr(arr, "series_facts", lambda s: None)
    monkeypatch.setattr(tmdb, "tmdb_cache", {"shows": {}, "last_run": None, "error": ""})
    return items["300"]


def _knows(show, status="Returning Series", nxt=(None, None), seasons=None, end=None, last=""):
    tmdb.tmdb_cache["shows"][show["imdb"]] = {"status": status, "next_ep": {"season": nxt[0], "episode": nxt[1]}, "seasons": seasons or {},
                                              "ends": {"1": end} if end else {}, "last_air": last}


def _told(client):
    notify.due_for(OWNER)
    return [n for n in client.get("/api/notices").json["items"] if n["title"].startswith("Time to review Frieren")]


def test_two_episodes_of_eight_are_not_a_finished_show(client, show):
    _knows(show, nxt=(1, 3), seasons={"1": 8})
    assert not _told(client)
    _knows(show, seasons={"1": 8})                                   # the next date is not known yet: eight are planned all the same
    assert not _told(client)
    _knows(show, seasons={"1": 2}, last=_days(3))                     # TMDB lists only what is out, and nobody said finale
    assert not _told(client)


def test_a_finished_show_is_asked_once(client, show):
    _knows(show, status="Ended", seasons={"1": 2})
    assert len(_told(client)) == 1 and len(_told(client)) == 1


@pytest.mark.parametrize("facts", [
    dict(seasons={"1": 2}, end={"date": _days(3), "ep": 2, "finale": True}),   # the finale is out
    dict(seasons={"1": 2}, last=_days(40)),
    dict(nxt=(2, 1), seasons={"1": 2, "2": 10}),                                 # the next one opens another season
])
def test_a_finished_season_of_a_show_that_goes_on_is_asked(client, show, facts):
    _knows(show, **facts)
    assert len(_told(client)) == 1


def test_an_early_reminder_is_taken_back_and_comes_again_at_the_end(client, show):
    notify.add_notice(OWNER, "review", "Time to review Frieren (2023)?", "", "#/title/300", "rev:" + show["ref"], [])
    notify.add_notice(OWNER, "review", "Time to review Heat?", "", "#/title/101", "rev:tt0113277", [])
    _knows(show, nxt=(1, 3), seasons={"1": 8})
    assert not _told(client)
    assert any("Heat" in n["title"] for n in client.get("/api/notices").json["items"])   # the others stay
    _knows(show, status="Ended", seasons={"1": 2})
    assert len(_told(client)) == 1


def test_anime_numbered_in_another_way(show):
    season = library.lib["items"]["301"]
    _knows(show, nxt=(1, 30), seasons={"1": 48})
    assert airing.season_to_come(show, dict(season, season=2), TODAY)            # season 2 here, one long season on TMDB
    _knows(show, nxt=(2, 5), seasons={"1": 12, "2": 12})
    assert airing.season_to_come(show, dict(season, eps_total=16), TODAY)         # one long season here, two on TMDB
    assert not airing.season_to_come(show, dict(season, eps_total=12), TODAY)


def test_without_tmdb_the_others_are_asked(show, monkeypatch):
    season = library.lib["items"]["301"]
    monkeypatch.setattr(arr, "series_facts", lambda s: {"ended": False, "seasons": {1: {"next": False, "total": 8}}})
    assert airing.to_come(show, TODAY)
    monkeypatch.setattr(arr, "series_facts", lambda s: {"ended": True, "seasons": {1: {"next": False, "total": 2}}})
    assert not airing.to_come(show, TODAY)
    monkeypatch.setattr(arr, "series_facts", lambda s: None)
    monkeypatch.setattr(mal, "matches", lambda: {"301": {"mal": 5, "source": "id"}})
    monkeypatch.setattr(mal, "cached", lambda i: {"status": "currently_airing"})
    assert airing.to_come(show, TODAY) and airing.to_come(season, TODAY)
    monkeypatch.setattr(mal, "matches", lambda: {})
    assert not airing.to_come(show, TODAY)                                       # nobody knows, and quiet for 100 days
    monkeypatch.setitem(library.lib["items"], "301", dict(season, released=_days(5)))
    assert airing.to_come(show, TODAY)                                           # nobody knows, and an episode of this week


def test_what_sonarr_says_of_a_season(client, monkeypatch):
    monkeypatch.setattr(arr, "configured", lambda app: True)
    asked = []

    def rows(app, path, **k):
        asked.append(path)
        return [{"tvdbId": 9, "tmdbId": 8, "status": "continuing", "seasons": [
            {"seasonNumber": 1, "statistics": {"nextAiring": "2027-01-04T02:00:00Z", "totalEpisodeCount": 8}}, "broken", {"seasonNumber": 2}]}]
    monkeypatch.setattr(arr, "_get", rows)
    arr._lists.pop("series:facts", None)
    try:
        assert arr.series_facts({"tvdb": "9"}) == {"ended": False, "seasons": {1: {"next": True, "total": 8}, 2: {"next": False, "total": 0}}}
        assert arr.series_facts({"tmdb": "8"}) and arr.series_facts({"tvdb": "7"}) is None and asked == ["series"]
    finally:
        arr._lists.pop("series:facts", None)


# ---------------------------------------------------------------- Silo's watchlist, titles outside the library
def test_the_silo_link_asks_for_the_permission_only_when_silo_has_it(client, monkeypatch):
    from test_v0813_silo import OPTS, PROF_A, _guest, _link, _scanned
    from reviewarr import medialinks
    _scanned(monkeypatch)
    OPTS["personal_keys"] = True
    OPTS["extra_scopes"] = ["watch:write", "requests", "notifications"]
    assert _link(_guest(client), pick=PROF_A).json["ok"]
    assert OPTS["key_asked"][1]["scopes"] == ["watch:read", "watch:write", "requests"]   # what it uses, nothing else
    assert medialinks.silo_can_wish("guest") is True and medialinks.silo_can_write("guest") is True


def test_a_silo_that_refuses_the_permission_still_links(client, monkeypatch):
    import io
    import json
    from reviewarr import silo
    asked = []

    def request(path, *a, body=None, **k):
        asked.append(body["scopes"])
        if "requests" in body["scopes"]:
            raise urllib.error.HTTPError("http://silo", 403, "no", {}, io.BytesIO(json.dumps({"type": "permission_denied"}).encode()))
        return {"key": "sa_abcdefgh12345678", "scopes": body["scopes"]}
    monkeypatch.setattr(silo.SERVER, "request", request)
    got = []
    assert silo.SERVER.personal_key("t" * 40, "p1", "p1", "Reviewarr", "dev", rate="watch:write", scopes_out=got, wish=True)
    assert asked == [["watch:read", "watch:write", "requests"], ["watch:read", "watch:write"]] and got == ["watch:read", "watch:write"]


def test_the_message_says_what_to_do(client, monkeypatch):
    from reviewarr import medialinks, watchlists
    no = urllib.error.HTTPError("http://silo", 403, "no", {}, None)
    out = {"external": True, "level": "movie"}
    monkeypatch.setattr(medialinks, "silo_can_wish", lambda o: False)
    assert "one more permission (link Silo again" in watchlists._why("silo", no, OWNER, out)
    assert "may not change the watchlist" in watchlists._why("silo", no, OWNER, {"si": "x"})
    monkeypatch.setattr(medialinks, "silo_can_wish", lambda o: True)
    assert "link Silo again" not in watchlists._why("silo", no, OWNER, out)   # linking again would not help


# ---------------------------------------------------------------- Home › Recently added
def test_recently_added_keeps_what_was_opened(client, monkeypatch):
    items = library.lib["items"]
    for k, i in items.items():
        monkeypatch.setitem(items, k, dict(i, added=_days(200) + "T10:00:00+00:00"))
    movies = [k for k, i in items.items() if i["level"] == "movie"][:3]
    for n, k in enumerate(movies):   # the first is the last arrived
        monkeypatch.setitem(items, k, dict(items[k], added=_days(n + 1) + "T10:00:00+00:00", new_at=_days(n + 1) + "T11:00:00+00:00"))
    episode = next(k for k, i in items.items() if i["level"] in ("season", "episode") and i.get("show_key") == "300")
    monkeypatch.setitem(items, episode, dict(items[episode], added=TODAY.isoformat() + "T00:00:01+00:00"))
    library._marks["hit"] = (None, None)

    def row():
        return [i["key"] for i in client.get("/api/home").json["new"]]
    assert row()[:4] == ["300"] + movies                    # a show comes back with its new episode
    post(client, "/api/seen", {"key": movies[0]})
    assert client.get("/api/item?key=" + movies[0]).json["new"] is False
    assert row()[:4] == ["300"] + movies                    # opened: still there
    assert len(row()) > 4                                    # older ones follow, also after a month without arrivals
    assert [i["key"] for i in client.get("/api/new").json["items"]] == ["300"] + movies   # See all: the last 30 days


# ---------------------------------------------------------------- the pages
def test_the_top_bar_and_more_like_this():
    import os
    here = os.path.join(os.path.dirname(__file__), "..", "src", "static")
    app, system = (open(os.path.join(here, f), encoding="utf-8").read() for f in ("app.js", "system.js"))
    assert 'if (r.ok) poll();' in system and 'r.id === "scan" && r.state === "running"' in system   # the bar follows Run now and any other start
    assert "free - top <= TWIDE_HOLE" in app   # a row goes under the side box only when that leaves no hole
