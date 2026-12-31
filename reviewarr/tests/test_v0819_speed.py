"""0.8.19 speed, from the 0.8.18 performance report: Home asked Radarr and Sonarr live, one after the other, at almost
every visit (about 1 s); Settings read each server's kept copy whole at its first visit (534 ms); Ratings sync read the
Like / Dislike thresholds from the database once per row (about 1 s)."""
import os
import time

from conftest import post
from reviewarr import ai, arr, library, ratesync

WAIT = 0.6


def _arr_on(client):
    post(client, "/api/settings/integrations", {"values": {"radarr_url": "http://radarr:7878", "sonarr_url": "http://sonarr:8989"},
                                                "secrets": {"radarr_key": "radarrkey123", "sonarr_key": "sonarrkey123"}})
    arr._cache.clear()


def test_home_asks_radarr_and_sonarr_together_and_then_not_again(client, monkeypatch):
    _arr_on(client)
    calls = []

    def slow(app, path, **params):
        calls.append(app)
        time.sleep(WAIT)
        return []
    monkeypatch.setattr(arr, "_get", slow)
    assert client.get("/api/home").json["coming_later"] is True and calls == []   # 0.9.9: Home itself never waits: the box asks
    t0 = time.perf_counter()
    assert client.get("/api/home/coming").status_code == 200
    assert time.perf_counter() - t0 < 1.7 * WAIT   # together: one wait, not two
    assert sorted(calls) == ["radarr", "sonarr"]
    for k, v in list(arr._cache.items()):   # older than two minutes: shown at once, refreshed behind the page
        arr._cache[k] = (v[0] - 600, v[1])
    t0 = time.perf_counter()
    assert client.get("/api/home").status_code == 200
    assert time.perf_counter() - t0 < WAIT
    for _ in range(50):
        if len(calls) == 4 and not arr._refreshing:
            break
        time.sleep(0.05)
    assert sorted(calls) == ["radarr", "radarr", "sonarr", "sonarr"]
    assert all(time.time() - v[0] < 60 for v in arr._cache.values())   # the fresh copies are kept


def test_a_failed_refresh_keeps_the_older_copy(client, monkeypatch):
    from datetime import date
    _arr_on(client)
    d = date(2026, 3, 1)
    arr._cache[("radarr", "2026-03-01", "2026-03-02")] = (time.time() - 600, [{"title": "Old"}])

    def down(app, path, **params):
        raise OSError("unreachable")
    monkeypatch.setattr(arr, "_get", down)
    assert arr._fetch("radarr", d, date(2026, 3, 2)) == [{"title": "Old"}]
    for _ in range(50):
        if not arr._refreshing:
            break
        time.sleep(0.05)
    assert arr._cache[("radarr", "2026-03-01", "2026-03-02")][1] == [{"title": "Old"}] and "radarr" in arr.errors
    arr.errors.clear()


def test_a_new_radarr_address_or_key_forgets_the_calendar(client):
    _arr_on(client)
    arr._cache[("radarr", "2026-03-01", "2026-03-02")] = (time.time(), [{"title": "From the old one"}])
    post(client, "/api/settings/integrations", {"secrets": {"radarr_key": "anotherkey456"}})
    assert arr._cache == {}


def test_settings_reads_the_small_file_not_the_whole_kept_copy(client, monkeypatch):
    items = {k: v for k, v in library.lib["items"].items()}
    library._save_server_cache("jellyfin", (items, "srv"), len(items))
    assert os.path.exists(library._meta_path("jellyfin"))
    library._kept.clear()   # a restart
    reads = []
    real = library.read_json
    monkeypatch.setattr(library, "read_json", lambda p, d: reads.append(os.path.basename(p)) or real(p, d))
    kept = client.get("/api/settings").json["library"]["kept"]
    assert kept["jellyfin"]["titles"] == sum(1 for i in items.values() if i["level"] in ("movie", "show"))
    assert "jellyfin.json" not in reads
    # a copy changed behind its back (or kept before 0.8.19): read whole once, as before
    library._save_server_cache("jellyfin", ({}, "srv"), 0)
    with open(library._meta_path("jellyfin"), "w", encoding="utf-8") as f:
        f.write('{"at": "x", "titles": 999, "stamp": [1, 2]}')
    library._kept.clear()
    assert client.get("/api/settings").json["library"]["kept"]["jellyfin"]["titles"] == 0
    library.drop_server_cache("jellyfin")
    assert not os.path.exists(library._meta_path("jellyfin"))


def test_ratings_sync_reads_the_thresholds_once(client, monkeypatch):
    for i in library.lib["items"].values():
        i["jf"] = "jf" + i["key"]
    rows = "\n".join("tt%07d,%d,2024-01-01,T,Movie,2000" % (n, 1 + n % 10) for n in range(200))
    ratesync.store("owner", ("Const,Your Rating,Date Rated,Title,Title Type,Year\n" + rows + "\n").encode(), "r.csv")
    monkeypatch.setattr(ratesync, "targets", lambda owner, admin: {"jellyfin": True})
    by = {"tt%07d" % n: [dict(library.lib["items"]["101"], jf="jf%d" % n, key="101")] for n in range(200)}
    monkeypatch.setattr(ratesync, "_items_by_imdb", lambda: by)
    n = []
    real = ai.ai_prefs
    monkeypatch.setattr(ai, "ai_prefs", lambda o: n.append(o) or real(o))
    got, _tg, _w = ratesync.build("owner", True)
    assert len(got) == 200 and len(n) == 1
    assert {e["want"] for r in got for e in r["servers"]} <= {0.0, 1.0, None}


def test_the_speed_routes_still_need_a_sign_in(anon):
    for path in ("/api/home", "/api/settings", "/api/tools/sync"):
        assert anon.get(path).status_code == 401
