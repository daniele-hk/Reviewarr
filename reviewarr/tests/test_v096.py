"""0.9.6: Soon in theaters without TMDB, the age of the last scan, the scale of text sizes, the greys of the themes."""
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from conftest import login, post
from reviewarr import arr, library, tmdb
from reviewarr.settings import update_section

STATIC = Path(__file__).resolve().parents[1] / "src" / "static"


def _radarr(client, monkeypatch):
    post(client, "/api/settings/integrations", {"values": {"radarr_url": "http://radarr:7878"}, "secrets": {"radarr_key": "radarrkey123"}})
    arr._cache.clear()
    monkeypatch.setattr(tmdb, "key", lambda: "")
    day = lambda n: (date.today() + timedelta(days=n)).isoformat() + "T00:00:00Z"
    rows = [{"title": "Later <b>", "year": 2027, "tmdbId": 2, "imdbId": "tt2", "inCinemas": day(40), "youTubeTrailerId": '"><script>'},
            {"title": "Soon", "year": 2027, "tmdbId": 1, "imdbId": "tt1", "inCinemas": day(5), "digitalRelease": day(9),
             "images": [{"coverType": "poster", "remoteUrl": "https://evil.example/x.jpg"}]},
            {"title": "Out", "year": 2026, "tmdbId": 3, "inCinemas": day(-5)}, {"title": "Far", "year": 2027, "tmdbId": 4, "inCinemas": day(200)},
            {"title": "At home only", "year": 2026, "tmdbId": 5, "digitalRelease": day(5)}]
    monkeypatch.setattr(arr, "_get", lambda app, path, **k: rows)


def test_theaters_without_tmdb_shows_the_movies_of_radarr(client, monkeypatch):
    _radarr(client, monkeypatch)
    j = client.get("/api/theaters").json
    assert j["enabled"] and j["source"] == "radarr"
    assert [(m["title"], m["days"]) for m in j["items"]] == [("Soon", 5), ("Later <b>", 40)]
    assert j["items"][0]["art"] == "" and j["items"][1]["trailer"] == ""   # an address or a trailer id that is not one never reaches the page


def test_theaters_with_neither_says_what_is_missing(client, monkeypatch):
    monkeypatch.setattr(tmdb, "key", lambda: "")
    j = client.get("/api/theaters").json
    assert not j["enabled"] and j["items"] == [] and j["source"] == "tmdb"


def test_theaters_needs_a_sign_in(anon):
    assert anon.get("/api/theaters").status_code == 401


def test_theaters_for_a_user_gives_no_radarr_address_and_no_add(client, monkeypatch):
    _radarr(client, monkeypatch)
    post(client, "/api/users", {"username": "guest", "password": "Guest-pass-1!", "role": "user"})
    login(client, "guest", "Guest-pass-1!")
    r = client.get("/api/theaters")
    assert r.json["can_add"] is False and "radarr:7878" not in r.get_data(as_text=True)


@pytest.mark.parametrize("hours,schedule,want", [(1, {"enabled": True, "mode": "24h"}, "ok"), (71, {"enabled": True, "mode": "24h"}, "ok"),
                                                (100, {"enabled": True, "mode": "24h"}, "old"), (400, {"enabled": True, "mode": "24h"}, "off"),
                                                (170, {"enabled": True, "mode": "cron", "cron": "0 4 * * 1"}, "ok"),
                                                (300, {"enabled": True, "mode": "cron", "cron": "0 4 * * 1"}, "old"),
                                                (100, {"enabled": False}, "old"), (400, {"enabled": False}, "off"),
                                                (100, {"enabled": True, "mode": "cron", "cron": "nonsense"}, "old")])
def test_the_dot_knows_how_old_the_last_scan_is(client, monkeypatch, hours, schedule, want):
    update_section("schedule", **schedule)
    monkeypatch.setitem(library.lib, "scanned_at", (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds"))
    r = client.get("/api/state"); assert r.status_code == 200, r.get_data(as_text=True)[:300]
    assert r.json["scan_age"] == want


def test_never_scanned_has_no_age(client, monkeypatch):
    monkeypatch.setitem(library.lib, "scanned_at", None)
    assert library.scan_age() == ""


def test_text_sizes_stay_on_the_scale():
    """New rules use these sizes; the few outside are tiny badges and big numbers."""
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    scale = {11, 12, 13, 14, 15, 16, 18, 20, 22, 24, 0}
    odd = [float(x) for x in re.findall(r"font-size:\s*([\d.]+)px", css) if float(x) not in scale]
    assert len(odd) <= 24 and all(x < 10 or x == 19 or x > 26 for x in odd), sorted(odd)


def _light(h):
    v = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    v = [x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in v]
    return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]


def test_the_faintest_grey_of_every_theme_can_be_read():
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    themes = re.findall(r'^\[data-theme="(\w+)"\]\{(--[^}]*--dim:[^}]*)\}', css, re.M)
    assert len(themes) == 10
    for name, body in themes:
        c = dict(re.findall(r"--(\w+):(#[0-9a-f]{6})", body))
        for ground in ("bg", "panel"):
            a, b = sorted((_light(c["dim"]), _light(c[ground])))
            assert (b + .05) / (a + .05) >= 4.5, (name, ground)


def test_one_edit_on_the_title_page_opens_the_review_in_front():
    assert "r-edit" not in (STATIC / "review.js").read_text(encoding="utf-8")
    assert "rvEditTab()" in (STATIC / "app.js").read_text(encoding="utf-8")


def test_memory_goes_back_after_a_scan_also_when_it_fails(client, monkeypatch):
    calls = []
    monkeypatch.setattr(library, "give_back", lambda: calls.append(library._by_ref["stamp"] is library.lib["items"]))
    monkeypatch.setattr(library, "_scan", lambda *a: None)
    library.scan()
    assert calls == [True]
    monkeypatch.setattr(library, "_scan", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        library.scan()
    assert calls == [True, True]


def test_giving_memory_back_works_on_every_system():
    from reviewarr.util import give_back
    give_back()
    give_back()


def test_memory_is_tidied_every_five_minutes(monkeypatch):
    from reviewarr import scheduler
    calls = []
    monkeypatch.setattr(scheduler, "give_back", lambda: calls.append(1))
    monkeypatch.setitem(scheduler._tidied, "at", 0)
    scheduler.tidy_memory()
    scheduler.tidy_memory()
    assert calls == [1]


def test_repeated_texts_are_kept_once_with_the_same_values():
    import json
    raw = {str(n): {"key": str(n), "show_title": "A long title %d" % (n % 2), "genres": ["Drama", "Crime %d" % (n % 2)], "season": n, "parts": [{"a": 1}, None], "x": None} for n in range(6)}
    a, before = json.loads(json.dumps(raw)), json.dumps(raw)
    lists = a["0"]["genres"]
    library.share_texts(a)
    assert json.dumps(a) == before and a["0"]["genres"] is lists   # the same lists: nobody is left with an old one
    assert a["0"]["show_title"] is a["2"]["show_title"] and a["1"]["genres"][0] is a["4"]["genres"][0]


def test_the_container_sets_how_memory_is_kept():
    docker = (STATIC.parent / "Dockerfile").read_text(encoding="utf-8")
    assert "ENV MALLOC_ARENA_MAX=2 MALLOC_TRIM_THRESHOLD_=131072 MALLOC_MMAP_THRESHOLD_=131072" in docker
