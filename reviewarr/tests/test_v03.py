import io
import json
import urllib.error

from conftest import post
from reviewarr import arr, images, integrations, library, tmdb


def test_integration_test_uses_form_values_and_saves_nothing(client, monkeypatch):
    seen = {}

    def fake_get(url, headers=None, timeout=15):
        seen["url"], seen["headers"] = url, headers
        return {"version": "5.9", "instanceName": "Radarr"}
    monkeypatch.setattr(integrations, "_get", fake_get)
    r = post(client, "/api/integrations/test", {"service": "radarr", "values": {"radarr_url": "http://radarr:7878/"}, "secrets": {"radarr_key": "abc123456"}}).json
    assert r["ok"] and "Radarr 5.9" in r["msg"]
    assert seen["url"] == "http://radarr:7878/api/v3/system/status" and seen["headers"]["X-Api-Key"] == "abc123456"
    s = client.get("/api/settings").json
    assert s["arr"]["radarr"]["url"] == "" and s["secrets"]["radarr_key"] == ""      # nothing stored


def test_integration_test_plain_reasons(client, monkeypatch):
    def refused(url, headers=None, timeout=15):
        raise urllib.error.HTTPError(url, 401, "Unauthorized", None, None)
    monkeypatch.setattr(integrations, "_get", refused)
    r = post(client, "/api/integrations/test", {"service": "sonarr", "values": {"sonarr_url": "http://sonarr:8989"}, "secrets": {"sonarr_key": "SECRETKEY99"}}).json
    assert not r["ok"] and "refused the key" in r["msg"] and "SECRETKEY99" not in r["msg"]

    def down(url, headers=None, timeout=15):
        raise urllib.error.URLError(ConnectionRefusedError("refused"))
    monkeypatch.setattr(integrations, "_get", down)
    r = post(client, "/api/integrations/test", {"service": "tautulli", "values": {"tautulli_url": "http://tt:8181"}, "secrets": {"tautulli_key": "k1234567"}}).json
    assert not r["ok"] and "Could not reach Tautulli" in r["msg"]
    assert post(client, "/api/integrations/test", {"service": "radarr", "values": {"radarr_url": "file:///etc/passwd"}, "secrets": {"radarr_key": "x"}}).json["ok"] is False
    assert post(client, "/api/integrations/test", {"service": "radarr"}).json["msg"] == "Enter the address first."
    assert any("Test of Tautulli failed" in e["msg"] for e in client.get("/api/logs").json["events"])


def test_regions_and_cinema_dates(client, monkeypatch):
    assert post(client, "/api/me/prefs", {"regions": {"cinema": "it", "digital": ""}}).json["ok"]
    assert post(client, "/api/me/prefs", {"regions": {"cinema": "Italy"}}).status_code == 400
    assert client.get("/api/me/prefs").json["regions"] == {"cinema": "IT", "digital": ""}
    post(client, "/api/settings/integrations", {"values": {"radarr_url": "http://radarr:7878"}, "secrets": {"radarr_key": "radarrkey123", "tmdb_key": "tmdbkey12345"}})
    arr._cache.clear()
    monkeypatch.setattr(arr, "_get", lambda app, path, **p: [{"title": "Bugonia", "year": 2025, "imdbId": "tt1", "tmdbId": 701387,
        "inCinemas": "2026-10-24T00:00:00Z", "digitalRelease": "2026-12-01T00:00:00Z", "runtime": 118, "ratings": {"imdb": {"value": 7.4}}, "genres": ["Comedy"]}])
    monkeypatch.setattr(tmdb, "release_dates", lambda tid: {"IT": {"3": "2026-11-06"}, "US": {"3": "2026-10-24", "4": "2026-12-01"}})
    ev = client.get("/api/calendar?start=2026-11-01&days=42").json["events"]
    subs = {(e["date"], e["sub"]) for e in ev}
    assert ("2026-11-06", "In cinemas (IT)") in subs            # the Italian cinema date, not the US one
    assert ("2026-12-01", "Digital release") in subs            # digital follows the original release
    bug = next(e for e in ev if e["date"] == "2026-11-06")
    assert bug["runtime"] == 118 and bug["rating"] == 7.4


def test_whole_season_is_one_entry(client, monkeypatch):
    post(client, "/api/settings/integrations", {"values": {"sonarr_url": "http://sonarr:8989"}, "secrets": {"sonarr_key": "sonarrkey123"}})
    arr._cache.clear()
    eps = [{"airDateUtc": "2026-06-27T07:00:00Z", "seasonNumber": 3, "episodeNumber": n, "title": "Ep %d" % n, "hasFile": False,
            "series": {"id": 9, "title": "Squid Game", "imdbId": "tt10919420", "network": "Netflix", "runtime": 60}} for n in range(1, 7)]
    eps.append({"airDateUtc": "2026-06-27T20:00:00Z", "seasonNumber": 22, "episodeNumber": 7, "title": "TBA", "hasFile": False,
                "series": {"id": 3, "title": "Grey's Anatomy", "imdbId": "tt0413573", "network": "ABC", "runtime": 43}})
    monkeypatch.setattr(arr, "_get", lambda app, path, **p: eps)
    ev = client.get("/api/calendar?start=2026-06-20&days=14").json["events"]
    sq = [e for e in ev if e["title"] == "Squid Game"]
    assert len(sq) == 1 and sq[0]["count"] == 6 and "E01 to E06 (6 episodes)" in sq[0]["sub"] and "whole season" in sq[0]["sub"]
    assert sq[0]["network"] == "Netflix" and sq[0]["time"]
    grey = next(e for e in ev if e["title"] == "Grey's Anatomy")
    assert grey["sub"] == "S22E07" and grey["count"] == 1


def test_artwork_sources(client, monkeypatch):
    assert post(client, "/api/settings/images", {"sources": ["tmdb", "plex", "nope"]}).json["ok"]
    assert client.get("/api/settings").json["images"]["sources"] == ["tmdb", "plex"]
    assert post(client, "/api/settings/images", {"sources": []}).status_code == 400
    post(client, "/api/settings/integrations", {"secrets": {"tmdb_key": "tmdbkey12345"}})
    real_fetch = tmdb.fetch_image
    with __import__("pytest").raises(ValueError):
        real_fetch("../../etc/passwd", "w342")
    monkeypatch.setattr(tmdb, "art_path", lambda media, tid, imdb, season=None, kind="poster": "/clean%s.jpg" % kind)
    monkeypatch.setattr(tmdb, "fetch_image", lambda path, size: b"\xff\xd8\xffclean-" + path.encode())
    images._missing.clear()
    # 0.7.4: the four download threads are shared by every test. Downloads queued by earlier tests (with the real
    # TMDB, which does not answer here) could still hold title 101 "in the queue" or keep the threads busy: this test
    # starts from an empty queue and without a saved picture, and waits up to 10 s (it was flaky on Windows).
    import os
    with images._qlock:
        images._queue.clear()
        images._queued.clear()
    f = images._tmdb_file(library.lib["items"]["101"], "poster")
    if os.path.exists(f):
        os.remove(f)
    r = client.get("/api/img/101/poster")       # not ready yet: queued in the background, the page does not wait
    assert r.status_code == 404 and "max-age=60" in r.headers["Cache-Control"]
    import time
    for _ in range(200):
        r = client.get("/api/img/101/poster")
        if r.status_code == 200:
            break
        time.sleep(0.05)
    assert r.status_code == 200 and r.data.endswith(b"/cleanposter.jpg") and "max-age=2592000" in r.headers["Cache-Control"]
    r.close()
    ready = client.get("/api/art/recent?since=0").json
    assert {"key": "101", "kind": "poster"} in ready["items"] and ready["now"] > 0   # the page swaps it in by itself
    assert client.get("/api/art/recent?since=%s" % ready["now"]).json["items"] == []
    v0 = images.epoch()
    post(client, "/api/settings/images", {"sources": ["plex"]})
    assert images.epoch() == v0 + 1                 # new image URLs after a change of source
    assert "?v=%d" % (v0 + 1) in client.get("/api/library?cat=movie").json["items"][0]["poster"]


def test_stats_new_blocks(client):
    for k in ("101", "102", "105"):
        ref = library.lib["items"][k]["ref"]
        post(client, "/api/reviews", {"ref": ref, "key": k, "title": "T", "body": "x" * 900, "rating": 9 if k == "101" else 5})
    s = client.get("/api/stats?period=2025").json
    assert len(s["facts"]) >= 12 and len({f["label"] for f in s["facts"]}) == len(s["facts"])
    assert set(s["review_habits"]) >= {"coverage", "in_target", "delay", "rated"}
    assert client.get("/api/stats?period=all").json["review_habits"]["in_target"] == 100   # reviews written today, 900 characters
    assert s["habits"]["top_part"] and s["habits"]["best_day"]
    assert s["top_rated"][0]["key"] == "101"
    assert s["lowest"] == []          # with few rated titles they would only repeat the top ones
    assert set(s["people"]) == {"Director", "Actor"}


def test_library_sort_fields(client):
    m = {i["key"]: i for i in client.get("/api/library?cat=movie").json["items"]}
    assert m["101"]["aud"] == 7.5 and m["101"]["minutes"] == 120 and m["101"]["watched_at"]
