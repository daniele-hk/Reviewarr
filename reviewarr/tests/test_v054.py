import io
import json

from conftest import post
from reviewarr import colls, extras, library, plex, system


def test_anime_only_when_japan_is_the_main_country():
    assert plex.is_anime(["Animation"], ["Japan"], "Movies")
    assert not plex.is_anime(["Animation", "Comedy"], ["United States of America", "Japan"], "Movies")   # Super Mario Bros.
    assert plex.is_anime(["Anime"], [], "Movies") and plex.is_anime([], [], "Anime")


def test_move_a_title_between_movies_and_anime(client, tmp_path, monkeypatch):
    monkeypatch.setattr(library, "KIND_PATH", str(tmp_path / "kind.json"))
    key = next(k for k, i in library.lib["items"].items() if i["level"] == "movie")
    assert post(client, "/api/item/kind", {"key": key, "anime": True}).json["anime"] is True
    library.lib["items"][key]["anime"] = False   # a scan would set it back...
    library.apply_kind(library.lib["items"])     # ...the choice by hand wins
    assert library.lib["items"][key]["anime"] is True
    post(client, "/api/item/kind", {"key": key, "anime": None})
    assert key not in library.kind_overrides()


def test_long_series_get_a_band_with_seasons_and_your_place(client, monkeypatch):
    items = {"sh": {"key": "sh", "level": "show", "title": "Bleach"}}
    eps = [("2004-10-05", 1, 1, True), ("2005-06-01", 1, 30, True), ("2006-03-01", 2, 1, True), ("2006-09-01", 2, 20, False), ("2007-02-01", 3, 1, False)]
    for n, (d, s, e, w) in enumerate(eps):
        items["e%d" % n] = {"key": "e%d" % n, "level": "episode", "show_key": "sh", "season": s, "episode": e, "released": d, "watched": w}
    for s in (1, 2, 3):
        items["s%d" % s] = {"key": "s%d" % s, "level": "season", "show_key": "sh", "season": s, "eps_total": 2, "eps_seen": 1}
    monkeypatch.setattr(library, "lib", {"items": items})
    parts = [{"title": "Bleach", "kind": "TV", "mal": 269, "date": "2004-10-05", "episodes": 366, "status_mal": "finished_airing"},
             {"title": "Memories of Nobody", "kind": "Movie", "mal": 1686, "date": "2006-12-16"}]
    colls._series_bands(parts, {269: [items["s1"], items["s2"], items["s3"]]})
    b = parts[0]["band_info"]
    assert [s["n"] for s in b["seasons"]] == [1, 2, 3] and b["place"]["s"] == 2 and b["next"]["e"] == 20
    assert parts[1]["arc"]["text"] == "during season 2 · ep. ~4" and parts[0]["seasons_n"] == 3


def test_wikipedia_trivia(monkeypatch):
    text = ("Intro line.\n== Production ==\nThe director originally wanted a different actor, who turned down the role two weeks before filming began in 2019.\n"
            "It was filmed.\n== Box office ==\nThe film grossed $500 million and became the highest-grossing film of the year in many markets worldwide.\n")
    body = json.dumps({"query": {"pages": [{"extract": text}]}}).encode()
    monkeypatch.setattr(extras, "urlopen", lambda req, timeout=15: io.BytesIO(body))
    monkeypatch.setattr(extras.tmdb, "_meta_get", lambda k, a: None)
    monkeypatch.setattr(extras.tmdb, "_meta_put", lambda k, v: None)
    s = extras.trivia("Some Film", "tt0000001")
    assert len(s) == 1 and s[0].startswith("The director originally")   # box office numbers are already in Details


def test_system_page(client, monkeypatch):
    monkeypatch.setattr(system, "MEASURING", True)   # off by default since 0.9.3
    system.record("GET /api/home", 0.2)
    r = client.get("/api/system").json
    assert "caches" in r and r["measuring"] and any(x["endpoint"] == "GET /api/home" for x in r["timings"]["rows"])
    assert post(client, "/api/system/clear", {"cache": "../../etc"}).status_code == 400
