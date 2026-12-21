from conftest import OWNER  # noqa: E402
import urllib.error

import pytest

from conftest import post
from reviewarr import feeds, library, mal


def test_titles_with_extra_words_still_match(monkeypatch):
    rows = [{"id": 2251, "title": "Kara no Kyoukai Movie 1: Fukan Fuukei", "title_en": "the Garden of sinners Chapter 1: Overlooking View",
             "type": "Movie", "year": 2007},
            {"id": 9, "title": "Pluto Nash", "title_en": "", "type": "Movie", "year": 2002}]
    monkeypatch.setattr(mal, "search", lambda q, limit=8: rows)
    assert mal._by_search("The Garden of Sinners: Overlooking View", 2007, "Movie") == 2251
    assert mal._by_search("Pluto", 2002, "Movie") == 0          # one word is not enough


def test_a_library_movie_can_be_a_tv_special(monkeypatch):
    rows = [{"id": 41, "title": "One Piece: Episode of Skypiea", "title_en": "One Piece: Episode of Skypiea", "type": "Special", "year": 2018}]
    monkeypatch.setattr(mal, "search", lambda q, limit=8: rows)
    assert mal._by_search("One Piece: Episode of Skypiea", 2018, "Movie") == 41
    assert mal._by_search("One Piece: Episode of Skypiea", 2019, "Movie") == 0   # another kind needs the same year


def test_busy_services_are_tried_later(monkeypatch):
    def busy(*a):
        raise urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None)
    monkeypatch.setattr(mal, "_by_search", busy)
    with pytest.raises(mal.Later):
        mal._find("Anything", 2020, "TV")


def test_long_shows_kept_as_one_entry(client, monkeypatch):
    show = dict(library.lib["items"]["201"]) if "201" in library.lib["items"] else {"key": "s1", "level": "show", "title": "One Piece"}
    show.update(key="op", level="show", title="One Piece", tvdb="81797", anime=True)
    seasons = {"op1": {"key": "op1", "level": "season", "show_key": "op", "season": 1, "eps_total": 61},
               "op2": {"key": "op2", "level": "season", "show_key": "op", "season": 2, "eps_total": 16}}
    monkeypatch.setitem(library.lib["items"], "op", show)
    for k, v in seasons.items():
        monkeypatch.setitem(library.lib["items"], k, v)
    ids = {"tvdb": {("81797", -1): [(0, 21)]}, "imdb": {}}
    assert mal._absolute(show, 2, ids) == 21
    ids2 = {"tvdb": {("74796", -1): [(0, 269), (366, 41467)]}}
    show2 = dict(show, key="bl", tvdb="74796")
    monkeypatch.setitem(library.lib["items"], "bl1", {"key": "bl1", "level": "season", "show_key": "bl", "season": 1, "eps_total": 366})
    assert mal._absolute(show2, 1, ids2) == 269 and mal._absolute(show2, 2, ids2) == 41467


def test_set_by_hand_can_go_back_to_automatic(client, monkeypatch):
    monkeypatch.setattr(mal, "tick", lambda **k: 0)
    key = next(k for k, i in library.lib["items"].items() if i["level"] in ("movie", "show"))
    mal.set_match(key, 0, "manual")
    assert key not in {x["key"] for x in mal.not_found()}       # "Not on MyAnimeList" is an answer, not a miss
    assert any(x["key"] == key for x in client.get("/api/mal/manual").json["items"])
    assert post(client, "/api/mal/match", {"key": key, "reset": True}).json["ok"]
    assert key not in mal.matches()


def _hit(text, name="FROM", followed=True, person=False, monkeypatch=None):
    import re
    rx = re.compile(r"(?<!\w)(" + re.escape(name.lower()) + r")(?!\w)", re.I)
    monkeypatch.setattr(feeds, "_names", lambda who: (rx, {name.lower(): (name, followed, "#/person/x" if person else "")}))
    return [a["name"] for a in feeds.about(OWNER, text)]


def test_common_words_are_not_titles(monkeypatch):
    assert _hit("Ten Fantasy Books That Hooked Me from the Opening Chapter", monkeypatch=monkeypatch) == []
    assert _hit("Bands performed mid-flight during a ground stop, from Los Angeles", monkeypatch=monkeypatch) == []
    assert _hit("'From' season 4 trailer: the town strikes back", monkeypatch=monkeypatch) == ["FROM"]
    assert _hit("From Season 4 gets a date", monkeypatch=monkeypatch) == ["FROM"]
    assert _hit("both teams have the Hancock Whitney Stadium", name="Hancock", monkeypatch=monkeypatch) == []
    assert _hit("Children of Blood and Bone hooked me", name="Blood and Bone", monkeypatch=monkeypatch) == []
    assert _hit("Alien meets Interstellar in a new show", name="Interstellar", monkeypatch=monkeypatch) == ["Interstellar"]


def test_feed_pictures_and_the_reader():
    rss = b"""<?xml version="1.0"?><rss xmlns:media="http://search.yahoo.com/mrss/"><channel><title>T</title>
      <item><title>A</title><link>https://ex.com/a</link><guid>a</guid><media:content url="https://img.ex.com/a.jpg" medium="image"/></item>
      <item><title>B</title><link>https://ex.com/b</link><guid>b</guid><description>&lt;img src="http://img.ex.com/b.jpg"&gt;</description></item>
    </channel></rss>"""
    items = feeds.parse(rss)["items"]
    assert items[0]["image"] == "https://img.ex.com/a.jpg" and items[1]["image"] == ""   # only https pictures
    p = feeds._Article()
    p.feed("""<html><head><meta property="og:image" content="https://ex.com/i.jpg"><meta name="description" content="The lede."></head>
      <body><nav><p>Menu menu menu menu menu menu menu menu menu menu menu menu menu menu</p></nav><article>
      <p>First real paragraph of the article, long enough to be kept by the reader for sure.</p><script>var x = 1;</script>
      <p>Second real paragraph of the article, also long enough to be kept by the reader.</p></article></body></html>""")
    body = p.body()
    assert p.meta["og:image"] == "https://ex.com/i.jpg" and body[0]["x"].startswith("First real")
    assert [b["t"] for b in body] == ["p", "p"]   # the menu and the script are not part of the article


def test_reader_only_reads_stored_headlines(client):
    assert client.get("/api/headlines/read?id=../../etc").status_code == 404
    assert client.get("/api/headlines/img?id=http://127.0.0.1/").status_code == 404
    assert client.get("/api/headlines/read?id=" + "0" * 24).status_code == 404


def test_recently_reviewed_is_one_and_six(client):
    assert len(client.get("/api/home").json["recent"]) <= 7
