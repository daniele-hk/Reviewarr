"""0.7.1: Reviewarr's own Plex client (replaces plexapi, every request through the network guard)."""
import pathlib

import pytest

from reviewarr import netguard, plex
from test_scan import Answer, fake_plex

SRC = pathlib.Path(__file__).resolve().parent.parent / "src"


def test_plexapi_is_gone():
    """The last outgoing request outside the network guard (audit 0.7.0, C4) is gone with plexapi."""
    for f in SRC.rglob("*.py"):
        assert "import plexapi" not in f.read_text(encoding="utf-8") and "from plexapi" not in f.read_text(encoding="utf-8"), f
    assert "plexapi" not in (SRC / "requirements.txt").read_text(encoding="utf-8").lower()


def test_every_plex_request_goes_through_the_guard_to_the_configured_server(client, monkeypatch):
    fake_plex(monkeypatch)
    from reviewarr import util
    monkeypatch.setattr(plex, "_urlopen", util.urlopen)   # the real path: util.urlopen, then the guard
    seen = []

    def guarded(req, timeout=20, allow_local=None, **kw):
        seen.append((req.full_url, allow_local, dict(req.header_items())))
        return Answer(b'{"MediaContainer": {"friendlyName": "Home", "version": "1", "machineIdentifier": "m1"}}')
    monkeypatch.setattr(netguard, "open_url", guarded)
    assert plex.test()["ok"] is True
    url, allow, headers = seen[0]
    assert url == "http://192.168.1.5:32400/" and ("192.168.1.5", 32400) in allow   # only the server an admin set
    assert "SECRETTOKEN123" not in url and headers.get("X-plex-token") == "SECRETTOKEN123"


def test_the_token_never_travels_in_an_address(client, monkeypatch):
    calls = []
    fake_plex(monkeypatch, calls)
    items, machine = plex.scan_items(False, lambda *a: None)
    plex.cast_of("1")
    plex.rate("1", 8.5)
    assert machine == "m1" and set(items) == {"1", "2", "3"}
    assert calls and all("SECRETTOKEN123" not in u and h.get("X-plex-token") == "SECRETTOKEN123" for _, u, h in calls)
    assert all(h.get("Accept") == "application/json" for _, _, h in calls)   # JSON answers: no XML is parsed


def test_rating_is_a_put_to_the_rate_address(client, monkeypatch):
    calls = []
    fake_plex(monkeypatch, calls)
    plex.rate("1", 7)
    method, url, _ = calls[-1]
    assert method == "PUT" and url.startswith("http://192.168.1.5:32400/:/rate?") and "key=1&" in url and "rating=7.0" in url


@pytest.mark.parametrize("key", ["1/../../accounts", "1?x=1", "", "abc", "1" * 13])
def test_item_ids_are_digits_only(client, monkeypatch, key):
    calls = []
    fake_plex(monkeypatch, calls)
    for call in (lambda: plex.cast_of(key), lambda: plex.rate(key, 5)):
        with pytest.raises(ValueError):
            call()
    assert calls == []   # refused before any request


@pytest.mark.parametrize("rating", [-1, 10.5, "nan", "inf"])
def test_ratings_out_of_range_are_refused(client, monkeypatch, rating):
    calls = []
    fake_plex(monkeypatch, calls)
    with pytest.raises(ValueError):
        plex.rate("1", rating)
    assert calls == []


def test_a_season_shows_the_cast_of_its_show(client, monkeypatch):
    import test_scan
    monkeypatch.setitem(test_scan.SHOW, "Role", [{"tag": "Kenji", "role": "Gesicht", "thumb": "/p/1"}])
    calls = []
    fake_plex(monkeypatch, calls)
    c = plex.cast_of("3")
    assert c["cast"] == [{"name": "Kenji", "role": "Gesicht", "thumb": "/p/1"}]
    assert [u.rsplit("/", 1)[1] for _, u, _ in calls] == ["3", "2"]


def test_strange_answers_do_not_break_the_scan():
    """Answers are external data: wrong types become empty values, never an exception or an object in the library."""
    odd = {"ratingKey": "9", "title": {"x": 1}, "year": "2020", "Guid": "imdb://tt1", "userRating": "9", "viewCount": True,
           "addedAt": 10 ** 20, "originallyAvailableAt": "<script>", "Genre": [{"tag": ["Drama"]}, "Comedy", {"tag": "Anime"}],
           "Country": None, "duration": "100", "index": {"a": 1}, "thumb": ["/t"]}
    r = plex.record(odd, "movie", "Movies")
    assert r["title"] == "" and r["year"] == "" and r["imdb"] == "" and r["rating"] is None and r["watched"] is False
    assert r["added"] == "" and r["released"] == "" and r["genres"] == ["Anime"] and r["anime"] is True
    assert r["minutes"] == 0 and r["thumb"] == ""
    e = plex.record(odd, "episode", "TV")
    assert e["episode"] is None


def test_an_answer_that_is_not_json_gives_a_plain_error(client, monkeypatch):
    fake_plex(monkeypatch)
    monkeypatch.setattr(plex, "_urlopen", lambda req, timeout, **kw: Answer(b"<html>SECRETTOKEN123</html>", "text/html"))
    r = plex.test()
    assert r["ok"] is False and "SECRETTOKEN123" not in r["msg"] and "<" not in r["msg"]
    monkeypatch.setattr(plex, "_urlopen", lambda req, timeout, **kw: Answer(b'{"MediaContainer": []}'))
    assert plex.test()["ok"] is False


def test_not_configured_makes_no_request(client, monkeypatch):
    monkeypatch.setattr(plex, "configured", lambda: False)
    monkeypatch.setattr(plex, "_urlopen", lambda *a, **k: pytest.fail("no request without a configured server"))
    assert plex.test()["ok"] is False
