"""0.9.7: what a real Emby 4.10.3 and Jellyfin 12.4 answered, tried on this program: the shapes below are theirs."""
from datetime import datetime, timezone

import pytest

from reviewarr import emby, jellyfin, medialinks, plex, ratesync, watchmark

UID = "e" * 32
HEAT = {"Name": "Heat", "Id": "15", "Type": "Movie", "PremiereDate": "1995-04-30T22:00:00.0000000Z", "ProviderIds": {"Imdb": "tt0113277"}, "RunTimeTicks": 13200230000}


@pytest.fixture()
def server(monkeypatch):
    """A made-up Emby that, like the real one, gives the year, the play dates and the counts only when asked."""
    asked = []
    seasons = [{"Name": "Season %d" % n, "Id": "5%d" % n, "Type": "Season", "IndexNumber": n, "SeriesId": "30", "SeriesName": "The Bear"} for n in (0, 1)]
    eps = [{"Name": "Ep", "Id": "4%d" % n, "Type": "Episode", "SeriesId": "30", "SeasonId": "50" if n == 0 else "51"} for n in range(4)]

    def request(path, params=None, **kw):
        asked.append((path, dict(params or {}), kw.get("method")))
        if path == "/System/Info":
            return {"ServerName": "x", "Id": UID, "Version": "4.10.3.0"}
        if path == "/Library/VirtualFolders":
            return [{"Name": "Movies", "ItemId": "1", "CollectionType": "movies"}, {"Name": "Shows", "ItemId": "2", "CollectionType": "tvshows"}]
        if path.endswith("/Rating"):
            return {"PlaybackPositionTicks": 0, "PlayCount": 0, "IsFavorite": False, "Played": False}
        params = params or {}
        kind = params.get("IncludeItemTypes")
        rows = {"Movie": [dict(HEAT, **({"ProductionYear": 1995} if "ProductionYear" in params.get("Fields", "") else {}))], "Series": [{"Name": "The Bear", "Id": "30", "Type": "Series"}],
                "Season": seasons, "Episode": eps}.get(kind, [])
        return {"Items": rows if params.get("Limit") else [], "TotalRecordCount": len(rows)}
    monkeypatch.setattr(emby.SERVER, "request", request)
    monkeypatch.setattr(emby.SERVER, "thumbs", None)
    monkeypatch.setattr(emby.SERVER, "url", lambda: "http://emby")
    return asked


def test_the_year_and_the_day_of_the_premiere(server):
    items, _ = emby.SERVER.scan_items(False, lambda *a: None)
    assert (items["em15"]["year"], items["em15"]["released"]) == (1995, "1995-05-01")


def test_jellyfin_is_not_asked_for_what_it_always_gives(monkeypatch):
    asked = []
    monkeypatch.setattr(jellyfin.SERVER, "request", lambda path, params=None, **kw: asked.append(params) or {"Items": []})
    jellyfin.SERVER.library_items("a" * 32, "movie", 0)
    assert "ProductionYear" not in asked[0]["Fields"]


@pytest.mark.parametrize("raw, day", [("1995-04-30T22:00:00.0000000Z", "1995-05-01"), ("2001-05-01T00:00:00.0000000Z", "2001-05-01"), ("2001-05-01T05:00:00Z", "2001-05-01"),
                                      ("2020-12-31T23:00:00Z", "2021-01-01"), ("2024-02-30T00:00:00Z", ""), ("9999-12-31T23:00:00Z", ""), ("x", ""), (None, "")])
def test_the_nearest_midnight_is_the_day(raw, day):
    assert jellyfin._date(raw) == day


def test_a_scan_without_episodes_still_counts_them(server):
    items, _ = emby.SERVER.scan_items(False, lambda *a: None)
    assert {k: i["eps_total"] for k, i in items.items() if "eps_total" in i} == {"em30": 4, "em50": 1, "em51": 3}
    assert not any(i["level"] == "episode" for i in items.values())


def test_the_dates_of_the_plays_are_asked(server):
    emby.SERVER.user_items(UID, "tok", "reviewarr", ("movie",), True)
    assert server[-1][1]["Fields"] == "UserDataLastPlayedDate"


def test_a_thumb_emby_does_not_keep_is_said_once(client, server, monkeypatch):
    monkeypatch.setattr(medialinks, "links_of", lambda who: [{"server": "emby", "account_id": UID, "owned": False}])
    monkeypatch.setattr(emby.SERVER, "configured", lambda: True)
    assert medialinks.thumb_servers("x") == {"emby"} and "emby" in ratesync.targets("x", False)
    with pytest.raises(jellyfin.NoThumbs) as e:
        emby.SERVER.set_like(UID, "tok", "reviewarr", "15", True)
    assert "stays in Reviewarr" in ratesync.why("emby", e.value)
    assert medialinks.thumb_servers("x") == set() and "emby" not in ratesync.targets("x", False)


def test_an_emby_that_keeps_thumbs_goes_on(server, monkeypatch):
    monkeypatch.setattr(emby.SERVER, "request", lambda *a, **kw: {"Likes": True})
    emby.SERVER.set_like(UID, "tok", "reviewarr", "15", True)
    assert emby.SERVER.thumbs is True


def test_when_a_title_was_marked(server, monkeypatch):
    at = datetime(2026, 12, 26, 13, 5, 9, tzinfo=timezone.utc)
    emby.SERVER.set_played(UID, "tok", "reviewarr", "15", True, at)
    assert server[-1][1:] == ({"DatePlayed": "20261226130509"}, "POST")
    emby.SERVER.set_played(UID, "tok", "reviewarr", "15", False, at)
    assert server[-1][1:] == ({}, "DELETE")
    got = []
    monkeypatch.setattr(jellyfin.SERVER, "request", lambda path, params=None, **kw: got.append(params))
    monkeypatch.setattr(jellyfin.SERVER, "url", lambda: "http://jf")
    jellyfin.SERVER.set_played("a" * 32, "tok", "reviewarr", "b" * 32, True, at)
    assert got == [{"datePlayed": "2026-12-26T13:05:09Z"}]


@pytest.mark.parametrize("level, dated", [("movie", True), ("episode", True), ("season", False), ("show", False)])
def test_a_whole_show_keeps_the_dates_of_its_episodes(client, monkeypatch, level, dated):
    got = []
    monkeypatch.setattr(medialinks, "link_token", lambda who, s: ("tok", UID))
    monkeypatch.setattr(emby.SERVER, "set_played", lambda *a: got.append(a[-1]))
    watchmark._send("x", "emby", {"em": "15", "level": level}, True)
    assert (got[0] is not None) is dated


def test_a_show_never_started_with_specials(client, monkeypatch):
    """Emby's count of a show leaves the specials out (5 unplayed of 6): its seasons know better."""
    items = {"s": {"key": "s", "level": "show", "eps_total": 6}, "s0": {"key": "s0", "level": "season", "show_key": "s", "eps_total": 1}, "s1": {"key": "s1", "level": "season", "show_key": "s", "eps_total": 5}}
    monkeypatch.setattr(medialinks, "links_of", lambda who: [{"server": "emby", "account_id": UID, "owned": False}])
    rows = {"s": (0, "", 5), "s0": (0, "", 1), "s1": (0, "", 5)}
    monkeypatch.setattr(medialinks, "_key_rows", lambda *a: dict(rows))
    medialinks._cache.clear()
    assert medialinks.overlay("x", items) == {}
    del rows["s0"], rows["s1"]   # a server that says nothing of the seasons: the show's own count
    medialinks._cache.clear()
    assert medialinks.overlay("x", items)["s"][2] == 1
    medialinks._cache.clear()


def test_two_reviewarrs_are_two_devices(client, monkeypatch):
    a = jellyfin.device_of("marta")
    assert a == jellyfin.device_of("Marta") and jellyfin.DEVICE.fullmatch(a)
    monkeypatch.setattr(plex, "client_id", lambda: "reviewarr-" + "0" * 24)
    assert jellyfin.device_of("marta") != a
