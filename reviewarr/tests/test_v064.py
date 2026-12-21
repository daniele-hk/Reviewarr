"""0.6.4: About you gets the curiosities, studio and language."""
from datetime import datetime, timedelta

from reviewarr import library, stats, tmdb


def test_studio_and_language_without_asking_tmdb(client, monkeypatch):
    calls = []
    monkeypatch.setattr(tmdb, "tmdb_get", lambda *a, **k: calls.append(a) or {})
    items = library.lib["items"]
    items["880"] = {"key": "880", "level": "movie", "title": "Spirited", "label": "Spirited", "ref": "tt880", "tmdb": "129",
                    "studio": "Studio Ghibli", "year": 2001, "minutes": 125}
    tmdb._meta_put("movie:129", {"info": {"lang": "ja", "v": 3}})
    plays = [{"dt": (datetime(2025, 3, 1, 21) + timedelta(days=k)).astimezone(), "kind": "movie", "top": "880", "ep": "880",
              "secs": 7500, "label": "Spirited"} for k in range(3)]
    cards = stats.about_you(plays, {}, lambda i: None, "tautulli")
    titles = {c["title"] for c in cards}
    assert "Studio Ghibli" in titles and "Japanese 100%" in titles
    assert not calls   # the page never waits for TMDB
    items.pop("880", None)


def test_unknown_language_is_not_guessed(client):
    assert tmdb.cached_lang("tv", "999999") == "" and tmdb.cached_lang("movie", "not-a-number") == ""
