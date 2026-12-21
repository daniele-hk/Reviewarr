import io
import json

from reviewarr import colls, extras, library


def test_seasons_count_the_episodes_you_watched():
    items = {"sh": {"key": "sh", "level": "show", "eps_total": 3, "eps_seen": 0},
             "s1": {"key": "s1", "level": "season", "show_key": "sh", "eps_total": 3, "eps_seen": 0}}
    for n, w in enumerate([True, True, False]):
        items["e%d" % n] = {"key": "e%d" % n, "level": "episode", "season_key": "s1", "show_key": "sh", "watched": w}
    library.recount(items)
    assert items["s1"]["eps_seen"] == 2 and items["sh"]["eps_seen"] == 2 and not items["s1"]["watched"]


def test_no_season_bar_when_seasons_are_their_own_entries(client, monkeypatch):
    items = {"sh": {"key": "sh", "level": "show", "title": "Ascendance of a Bookworm"}}
    for s, d0 in ((1, "2019-10-03"), (2, "2020-04-05"), (3, "2022-04-12")):
        items["s%d" % s] = {"key": "s%d" % s, "level": "season", "show_key": "sh", "season": s}
        for e in range(1, 4):
            items["e%d%d" % (s, e)] = {"key": "e%d%d" % (s, e), "level": "episode", "show_key": "sh", "season": s, "episode": e,
                                       "released": d0, "watched": False}
    monkeypatch.setattr(library, "lib", {"items": items})
    monkeypatch.setattr("reviewarr.mal.matches", lambda: {"sh": {"mal": 1, "source": "table"}, "s2": {"mal": 2, "source": "table"}, "s3": {"mal": 3, "source": "table"}})
    parts = [{"title": "Bookworm", "kind": "TV", "mal": 1, "date": "2019-10-03", "episodes": 14}]
    colls._series_bands(parts, {1: [items["sh"]]})
    assert "band_info" not in parts[0]


def test_one_curiosity_per_subject(monkeypatch):
    text = ("== Production ==\nThe composer originally wrote the main theme in a single night before recording began in 2002.\n"
            "The score was first performed live with a full orchestra in Tokyo, a record for an anime series at the time.\n"
            "== Music ==\nNaruto Original Soundtrack was released on April 3, 2003, and contains 22 tracks used during the first season.\n"
            "== Casting ==\nThe lead actor auditioned three times and was originally turned down for the role in 2001.\n")
    body = json.dumps({"query": {"pages": [{"extract": text}]}}).encode()
    monkeypatch.setattr(extras, "urlopen", lambda req, timeout=15: io.BytesIO(body))
    monkeypatch.setattr(extras.tmdb, "_meta_get", lambda k, a: None)
    monkeypatch.setattr(extras.tmdb, "_meta_put", lambda k, v: None)
    s = extras.trivia("Naruto", "tt1")
    assert len(s) == 2 and not any("Soundtrack" in x for x in s)          # one about the music, one about the cast; no album
    assert extras.trivia("Naruto", "tt1", skip={"music"}) == [x for x in s if "auditioned" in x]


def test_set_in_a_made_up_world_is_left_out(monkeypatch):
    monkeypatch.setattr(extras, "wikidata", lambda imdb: {"set": ["Naruto World"]})
    monkeypatch.setattr(extras.tmdb, "movie_info", lambda t: {})
    x = extras.item_extra({"level": "show", "imdb": "tt0409591", "title": "Naruto"})
    assert not any("Naruto World" in (f if isinstance(f, str) else f["x"]) for f in x["facts"])
