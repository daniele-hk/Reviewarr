from conftest import OWNER  # noqa: E402
import pytest

from conftest import post
from reviewarr import colls, extras, feeds, library, mal, notify


def test_a_rating_alone_is_a_review(client):
    ref = library.lib["items"]["101"]["ref"]
    r = post(client, "/api/reviews", {"ref": ref, "key": "101", "title": "", "body": "", "rating": 7})
    assert r.json["ok"] and r.json["review"]["rating"] == 7
    assert post(client, "/api/reviews", {"ref": ref, "key": "101", "title": "", "body": ""}).status_code == 400


def test_short_titles_do_not_land_on_other_series(monkeypatch):
    rows = [{"id": 1, "title": "Tetsuwan Atom: Pluto no Maki", "title_en": "Astro Boy: Pluto", "type": "TV", "year": 2003},
            {"id": 2, "title": "Pluto", "title_en": "Pluto", "type": "ONA", "year": 2023}]
    monkeypatch.setattr(mal, "search", lambda q, limit=8: rows)
    assert mal._by_search("Pluto", 2023, "TV") == 2
    assert mal._by_search("Pluto", 2003, "TV") == 0          # the 2003 entry only has the word in a longer title
    assert mal._by_search("Pluto", None, "TV") == 2           # no year: only the identical title
    monkeypatch.setattr(mal, "search", lambda q, limit=8: rows[:1])
    assert mal._by_search("Pluto", None, "TV") == 0


def test_anilist_is_tried_when_mal_search_fails(monkeypatch):
    monkeypatch.setattr(mal, "_by_search", lambda t, y, k: 0)
    monkeypatch.setattr(mal, "_by_anilist", lambda t, y, k: 52991)
    assert mal._find("Sousou no Frieren", 2023, "TV") == (52991, "anilist")


def test_old_loose_matches_are_checked_again_once(client, tmp_path, monkeypatch):
    monkeypatch.setattr(mal, "RECHECK_FLAG", str(tmp_path / "flag"))
    mal.set_match("300", 9, "search")
    mal.set_match("301", 5, "manual")
    assert mal.recheck_search_matches() == 1
    assert "300" not in mal.matches() and mal.matches()["301"]["mal"] == 5
    mal.set_match("300", 9, "search")
    assert mal.recheck_search_matches() == 0                    # only once


def test_remove_an_entry_from_a_franchise(client, monkeypatch):
    data = {"by_id": {"1": "1", "2": "1", "3": "1"}, "groups": {"1": {"ids": [1, 2, 3], "at": 0}}}
    monkeypatch.setattr(mal, "_fr", {"data": data})
    monkeypatch.setattr(mal, "FR_PATH", mal.FR_PATH + ".test")
    assert post(client, "/api/franchise/exclude", {"fid": "a1", "mal": 2}).json["ok"]
    assert mal.group_ids(1) == [1, 3]
    assert post(client, "/api/franchise/exclude", {"fid": "a1", "mal": 9}).status_code == 404
    post(client, "/api/franchise/exclude", {"fid": "a1", "mal": 2, "on": False})
    assert mal.group_ids(1) == [1, 2, 3]


def test_feed_parsing_and_local_addresses():
    rss = b"""<?xml version="1.0"?><rss><channel><title>Trades</title><language>en-us</language>
      <item><title>Dune: Part Three gets a date</title><link>https://ex.com/a</link><guid>a</guid><pubDate>Mon, 09 Nov 2026 10:00:00 GMT</pubDate>
      <description>&lt;p&gt;Big news&lt;/p&gt;</description></item><item><title>No link</title></item></channel></rss>"""
    d = feeds.parse(rss)
    assert d["lang"] == "en" and len(d["items"]) == 1 and d["items"][0]["summary"] == "Big news"
    atom = b"""<feed xmlns="http://www.w3.org/2005/Atom" xml:lang="fr"><title>X</title><entry><id>1</id><title>Bonjour</title>
      <link href="https://ex.com/b"/><updated>2026-11-10T08:00:00Z</updated></entry></feed>"""
    assert feeds.parse(atom)["items"][0]["link"] == "https://ex.com/b"
    with pytest.raises(feeds.FeedError):
        feeds.parse(b"<!DOCTYPE x [<!ENTITY a 'aaaa'>]><rss>&a;</rss>")   # entity tricks are refused
    for bad in ("http://127.0.0.1/rss", "http://localhost/rss", "file:///etc/passwd", "http://user:pw@example.com/"):
        with pytest.raises(feeds.FeedError):
            feeds.check_url(bad)


def test_headlines_about_you(client, monkeypatch):
    post(client, "/api/follow", {"kind": "movie", "tmdb": "1170608", "title": "Dune: Part Three"})
    feeds._match_cache.clear()
    url = feeds.DEFAULT_FEEDS[0]["url"]
    feeds.store(url, [{"guid": "a", "title": "Dune: Part Three gets a date", "link": "https://ex.com/a", "at": "", "summary": ""},
                      {"guid": "b", "title": "Box office weekend", "link": "https://ex.com/b", "at": "", "summary": ""}])
    mine = client.get("/api/headlines?mine=1").json["items"]
    assert [h["title"] for h in mine] == ["Dune: Part Three gets a date"] and mine[0]["about"][0]["followed"]
    assert len(client.get("/api/headlines").json["items"]) == 2
    feeds.alert_all()
    assert any("In the news: Dune: Part Three" == n["title"] for n in notify.notices(OWNER)[0])


def test_headlines_go_on_page_by_page(client):
    """Every headline kept is reached exactly once, also when many carry the same time; a made-up cursor is ignored."""
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    url = feeds.DEFAULT_FEEDS[0]["url"]
    feeds.store(url, [{"guid": "g%d" % i, "title": "Film news %d" % i, "link": "https://ex.com/%d" % i, "summary": "",
                       "at": (now - timedelta(hours=i // 70 * 40 + 1)).isoformat(timespec="seconds")} for i in range(200)])
    seen, before = [], ""
    for _ in range(9):
        j = client.get("/api/headlines", query_string={"before": before}).json
        seen += [h["title"] for h in j["items"] if h["title"].startswith("Film news")]
        before = j["next"]
        if not before:
            break
    assert not before and len(seen) == len(set(seen)) == 200
    first = client.get("/api/headlines").json["items"]
    assert len(first) == 60
    assert client.get("/api/headlines", query_string={"before": "' OR 1=1 --"}).json["items"] == first


def test_headlines_need_a_login(anon):
    assert anon.get("/api/headlines?before=x").status_code == 401


def test_user_feeds(client):
    r = post(client, "/api/me/feeds", {"off": ["variety"]}).json
    assert r["ok"] and not next(f for f in r["items"] if f["id"] == "variety")["on"]
    # an admin may add a feed on the local network on purpose; a user may not (and gets no hint why)
    r = post(client, "/api/me/feeds", {"custom": [{"url": "http://192.168.1.10/rss", "name": "NAS"}]})
    assert r.status_code == 200
    from conftest import login, new_client
    post(client, "/api/users", {"username": "guest", "password": "Passw0rd!x", "role": "user"})
    g = new_client(client)
    login(g, "guest", "Passw0rd!x")
    for url in ("http://192.168.1.10/rss", "http://100.100.1.1/rss", "http://[::1]/rss", "http://localhost/rss"):
        r = post(g, "/api/me/feeds", {"custom": [{"url": url, "name": "NAS"}]})
        assert r.status_code == 400 and "only public" in r.json["msg"], url


def test_awards_line_and_facts(monkeypatch):
    f = {"won": ["Academy Award for Best Sound", "Saturn Award for Best Actor"],
         "nominated": ["Academy Award for Best Picture", "Academy Award for Best Sound"], "filmed": ["San Diego"], "music": ["Hans Zimmer"]}
    assert extras.awards_line(f) == "1 Oscar · 2 nominations"
    monkeypatch.setattr(extras, "wikidata", lambda imdb: f)
    monkeypatch.setattr(extras.tmdb, "movie_info", lambda t: {"imdb": "tt1745960", "writers": ["A", "B"], "actors": ["X", "Y", "Z", "W"],
                                                             "budget": 170000000, "revenue": 1496000000})
    x = extras.item_extra({"level": "movie", "tmdb": 361743, "imdb": "tt1745960"})
    d = dict(x["details"])
    assert d["Stars"] == "X, Y, Z" and d["Budget"].startswith("$170 M") and d["Worldwide gross"] == "$1.5 B"
    assert "The film won the Oscar for Best Sound." in x["facts"] and "Music by Hans Zimmer." in x["facts"]
    assert not any("budget" in (s if isinstance(s, str) else s["x"]) for s in x["facts"])   # budget and gross are in Details


def test_collection_gets_a_description(monkeypatch):
    def nope(*a, **k):
        raise OSError("offline")
    monkeypatch.setattr("reviewarr.util.urlopen", nope)
    c = {"name": "Test Collection", "parts": [{"title": "One", "date": "2002-01-01"}, {"title": "Three", "date": "2025-06-01"}]}
    assert colls.describe(99999, c) == "A series of 2 movies released between 2002 and 2025, from One to Three."


def test_imdb_redirect(client, monkeypatch):
    monkeypatch.setattr(extras.tmdb, "movie_info", lambda t: {"imdb": "tt1745960"})
    r = client.get("/go/imdb?kind=movie&tmdb=361743")
    assert r.status_code == 302 and r.headers["Location"] == "https://www.imdb.com/title/tt1745960/"
    monkeypatch.setattr(extras.tmdb, "tv_imdb", lambda t: "")
    assert client.get("/go/imdb?kind=tv&tmdb=1").headers["Location"] == "https://www.themoviedb.org/tv/1"
