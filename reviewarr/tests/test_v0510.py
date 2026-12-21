import os
import re

from reviewarr import VERSION, library

SRC = os.path.join(os.path.dirname(__file__), "..", "src")


def _read(*p):
    with open(os.path.join(SRC, *p), encoding="utf-8") as f:
        return f.read()


def test_the_version_is_the_same_everywhere():
    """The version shown in the app comes from __init__.py; the page, the image label and app.js must say the same."""
    assert re.search(r'app\.js\?v=([\d.]+)"', _read("static", "index.html")).group(1) == VERSION
    assert re.search(r'app\.css\?v=([\d.]+)"', _read("static", "index.html")).group(1) == VERSION
    assert set(re.findall(r'\?v=([\d.]+)"', _read("static", "index.html"))) == {VERSION}   # every script and stylesheet (help.js too)
    assert re.search(r'image\.version="([\d.]+)"', _read("Dockerfile")).group(1) == VERSION
    assert re.search(r'const APP_JS = "([\d.]+)"', _read("static", "app.js")).group(1) == VERSION
    changelog = open(os.path.join(SRC, "..", "CHANGELOG.md"), encoding="utf-8").read()
    assert "## %s " % VERSION in changelog


def test_season_names():
    assert library._season_part("Demon Slayer: Kimetsu no Yaiba Entertainment District Arc", "Demon Slayer: Kimetsu no Yaiba") == "Entertainment District Arc"
    assert library._season_part("Attack on Titan Season 2", "Attack on Titan") == ""
    assert library._season_part("Mob Psycho 100 II", "Mob Psycho 100") == ""


def test_specials_come_after_the_seasons(monkeypatch):
    items = {"sh": {"key": "sh", "level": "show"}}
    for n in (0, 1, 2):
        items["s%d" % n] = {"key": "s%d" % n, "level": "season", "show_key": "sh", "season": n}
    monkeypatch.setattr(library, "lib", {"items": items})
    assert [k["season"] for k in library.children(items["sh"])] == [1, 2, 0]


def test_calendar_pictures_from_radarr_and_sonarr():
    from reviewarr import arr
    s = {"images": [{"coverType": "poster", "remoteUrl": "https://artworks.thetvdb.com/banners/posters/1.jpg"},
                    {"coverType": "fanart", "remoteUrl": "https://image.tmdb.org/t/p/original/abc.jpg"}]}
    assert arr.fanart_of(s) == "/api/arr-img?u=https%3A%2F%2Fimage.tmdb.org%2Ft%2Fp%2Fw780%2Fabc.jpg"
    assert arr.fanart_of(s, ("poster",)).endswith("posters%2F1.jpg")
    assert arr.fanart_of({"images": [{"coverType": "fanart", "remoteUrl": "http://192.168.1.2/x.jpg"}]}) == ""   # only known sites


def test_arr_picture_proxy_refuses_other_addresses(client):
    assert client.get("/api/arr-img?u=http://127.0.0.1/x.jpg").status_code == 404
    assert client.get("/api/arr-img?u=https://evil.example/x.jpg").status_code == 404


def test_replay_data_from_plex_without_tautulli(monkeypatch):
    from reviewarr import colls, library, tautulli
    items = {"sh": {"key": "sh", "level": "show"}, "s1": {"key": "s1", "level": "season", "show_key": "sh", "season": 1},
             "m1": {"key": "m1", "level": "movie", "watched": True, "watched_at": "2024-03-01T20:00:00"}}
    for e in (1, 2, 3):
        items["e%d" % e] = {"key": "e%d" % e, "level": "episode", "show_key": "sh", "season_key": "s1", "season": 1, "episode": e,
                            "released": "2020-01-0%d" % e, "watched": e < 3, "watched_at": "2024-02-0%dT21:00:00" % e}
    monkeypatch.setattr(library, "lib", {"items": items})
    monkeypatch.setattr(tautulli, "plays_count", lambda: 0)
    page = {"parts": [{"key": "s1", "title": "Season 1", "date": "2020-01-01"}, {"key": "m1", "title": "The Movie", "date": "2021-05-01"}]}
    r = colls.replay_data(page)
    assert r["source"] == "plex" and [p["l"] for p in r["plays"]] == ["S1 E1", "S1 E2", "The Movie"] and r["total"] == 4
