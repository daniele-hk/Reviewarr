"""0.7.2: Settings › Account Preferences, the title page media server button (Plex ↗ ▾ / Jellyfin ↗ ▾)."""
import json
import os

from test_scan import fake_plex
from test_v071_jellyfin import J_ARRIVAL, _guest, _scanned, fake_jellyfin

STATIC = os.path.join(os.path.dirname(__file__), "..", "src", "static")


def _read(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


# ------------------------------------------------------------------ which servers are set up
def test_state_needs_a_sign_in(anon):
    assert anon.get("/api/state").status_code == 401


def test_state_names_the_servers_set_up(client, monkeypatch):
    assert client.get("/api/state").json["servers"] == []
    fake_plex(monkeypatch)
    assert client.get("/api/state").json["servers"] == ["plex"]
    fake_jellyfin(monkeypatch)
    assert client.get("/api/state").json["servers"] == ["plex", "jellyfin"]


def test_other_users_get_the_names_only(client, monkeypatch):
    _scanned(monkeypatch)
    g = _guest(client)
    s = g.get("/api/state").json
    assert s["servers"] == ["plex", "jellyfin"] and "192.168.1.6" not in json.dumps(s)


def test_a_title_on_both_servers_has_both_links(client, monkeypatch):
    _scanned(monkeypatch)
    ids = [lk["id"] for lk in client.get("/api/item?key=" + lkey("px", "1")).json["links"]]
    assert "plex" in ids and "jellyfin" in ids
    assert J_ARRIVAL in json.dumps(client.get("/api/item?key=" + lkey("px", "1")).json["links"])


# ------------------------------------------------------------------ the page
def test_title_buttons_have_their_own_file():
    html = _read("index.html")
    assert html.index("/static/titlebuttons.js") < html.index("/static/app.js")
    js, app = _read("titlebuttons.js"), _read("app.js")
    assert "function reviewSplit" in js and "function reviewSplit" not in app and "heroLinks(j)" in app


def test_server_button_follows_the_preferences():
    js, acc = _read("titlebuttons.js"), _read("account.js")
    assert 'pref("mainServer", "plex")' in js and 'pref("otherServer", true)' in js
    assert 'setPref("mainServer"' in acc and 'wirePref("w-othersrv", "otherServer"' in acc
    srv = acc[acc.index("async function setMyServers"):acc.index("async function setSignin")]   # 0.8.11: Settings › My servers
    assert "<h3>Title page button</h3>" in srv and "Automatic" not in srv   # the user picks Plex, Jellyfin or Emby
    assert "safeHref(other.url)" in js and "safeHref(l.url)" in js


def test_preferences_box_with_tips():
    acc = _read("account.js")
    # 0.8.11: the preferences are rows (label and help left, control right) in Profile & look, Reviews and My servers
    for k in ("watchedCheck", "queueNotes", "hoverTrailers", "remindRating", "rvPostedMarks", "otherServer"):
        assert 'wirePref("' in acc and '"' + k + '"' in acc
    assert acc.count('srow("') >= 15 and 'id="w-time"' in acc and 'id="w-aud"' in acc
    assert 'id="help-preferences"' in _read("help.html")


# ------------------------------------------------------------------ artwork sources: Stop and Undo
import threading  # noqa: E402
import time  # noqa: E402

from conftest import by_id, lkey, new_client, post  # noqa: E402
from reviewarr import images, library, plex  # noqa: E402


def _reset_job():
    images.art_job.update(status="idle", done=0, total=0, source="", ended=0.0)
    images._job["thread"] = None
    images._stop.clear()


def _wait_job(timeout=10):
    t = images._job["thread"]
    if t is not None:
        t.join(timeout)


def test_stop_and_undo_are_for_admins_only(client, monkeypatch):
    g, nobody = _guest(client), new_client(client)   # not the anon fixture: it would start a new install
    for body in ({"stop": True}, {"undo": True}):
        assert post(nobody, "/api/settings/images", body).status_code == 401
        assert post(g, "/api/settings/images", body).status_code == 403


def test_stop_ends_a_running_refresh_and_keeps_what_was_downloaded(client, monkeypatch):
    _reset_job()
    fake_plex(monkeypatch)
    library.lib["items"] = {}
    library.scan(include_episodes=False)
    images.clean_cache(everything=True)
    gate, got = threading.Event(), []

    def slow(*a):
        got.append(a)
        gate.wait(5)
        return b"plex"
    monkeypatch.setattr(plex, "fetch_image", slow)
    assert post(client, "/api/settings/images", {"stop": True}).json["ok"] is False   # nothing to stop
    images.art_job["status"] = "idle"
    assert images.start_refresh() and images.art_job["status"] == "running"
    r = post(client, "/api/settings/images", {"stop": True})
    assert r.json["ok"] is True
    gate.set()
    _wait_job()
    st = client.get("/api/state").json["art"]
    assert st["status"] == "stopped" and st["done"] <= st["total"]
    images.art_job["ended"] = time.time() - 61   # a minute later the top bar is back to normal
    assert client.get("/api/state").json["art"]["status"] == "idle"
    _reset_job()


def test_undo_goes_back_one_step_with_the_covers_from_the_cache(client, monkeypatch):
    _reset_job()
    items = _scanned(monkeypatch)
    images.clean_cache(everything=True)   # covers left by other tests
    plex_calls = []
    monkeypatch.setattr(plex, "fetch_image", lambda *a: plex_calls.append(a) or b"plex")
    assert post(client, "/api/settings/images", {"undo": True}).status_code == 400   # nothing to undo yet
    post(client, "/api/settings/images", {"sources": ["plex", "tmdb"]})
    _wait_job()
    images._src["at"] = 0
    for i in items.values():                         # every Plex cover is in the cache
        if i["level"] in ("movie", "show"):
            images.get_image(i, "poster")
    n = len(plex_calls)
    r = post(client, "/api/settings/images", {"sources": ["jellyfin", "plex"]})
    assert r.json["ok"] and r.json["prev"] == ["plex", "tmdb"]
    assert client.get("/api/settings").json["images"]["prev_sources"] == ["plex", "tmdb"]
    _wait_job()
    r = post(client, "/api/settings/images", {"undo": True})
    assert r.json["ok"] and r.json["sources"] == ["plex", "tmdb"]
    _wait_job()
    images._src["at"] = 0
    assert images.sources() == ["plex", "tmdb"]
    f, final = images.get_image(by_id("px", "1"), "poster")
    assert final and "-jellyfin-" not in os.path.basename(f)
    assert n and len(plex_calls) == n   # the covers in the cache are not downloaded again
    assert post(client, "/api/settings/images", {"undo": True}).status_code == 400   # one step only
    _reset_job()


def test_undo_refuses_a_stored_order_that_is_not_valid(client, monkeypatch):
    from reviewarr.settings import update_section
    update_section("images", prev_sources=["http://evil", 3, None])
    assert post(client, "/api/settings/images", {"undo": True}).status_code == 400
    update_section("images", prev_sources="plex")
    assert post(client, "/api/settings/images", {"undo": True}).status_code == 400


def test_library_settings_have_their_own_file():
    html, js, app = _read("index.html"), _read("libsettings.js"), _read("app.js")
    assert html.index("/static/libsettings.js") < html.index("/static/app.js")
    assert "async function setLibrary" in js and "async function setLibrary" not in app
    assert 'id="src-stop"' in js and 'id="src-undo"' in js and "artButtons();" in app


# ------------------------------------------------------------------ Home: arrows by three
def test_home_rows_move_three_covers_like_spotlight():
    app = _read("app.js")
    assert 'w.classList.contains("nwrow") || w.classList.contains("one")' in app   # To review and New ("one") with Spotlight
    assert "Math.min(3, whole)" in app and "three ? 1100" in app
    assert app.count('"one")') >= 2   # the two Home rows keep their class


# ------------------------------------------------------------------ Settings › System: Clean unused
import hashlib  # noqa: E402

from reviewarr import cleanup  # noqa: E402
from reviewarr.util import CACHE_DIR, DATA  # noqa: E402


def _put(*parts, data=b"x"):
    p = os.path.join(CACHE_DIR, *parts)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return p


def _clean_setup(client, monkeypatch):
    _reset_job()
    items = _scanned(monkeypatch)
    monkeypatch.setattr(plex, "fetch_image", lambda *a: b"plex")
    import shutil
    for d in ("img", "tmdb_img", "mal_img", "cast", "news_img"):   # files left by other tests
        shutil.rmtree(os.path.join(CACHE_DIR, d), ignore_errors=True)
    images.art_job["status"] = "idle"
    return items


def test_clean_unused_is_for_admins_only(client, monkeypatch):
    g, nobody = _guest(client), new_client(client)
    for body in ({}, {"remove": True}):
        assert post(nobody, "/api/system/clean", body).status_code == 401
        assert post(g, "/api/system/clean", body).status_code == 403


def test_clean_waits_for_the_library_and_the_artwork_refresh(client, monkeypatch):
    library.lib["items"] = {}
    r = post(client, "/api/system/clean", {})
    assert r.status_code == 409 and "Scan" in r.json["msg"]
    _clean_setup(client, monkeypatch)
    images.art_job["status"] = "running"
    r = post(client, "/api/system/clean", {"remove": True})
    assert r.status_code == 409 and "artwork refresh" in r.json["msg"]
    _reset_job()


def test_preview_removes_nothing_and_clean_removes_only_the_unused(client, monkeypatch):
    items = _clean_setup(client, monkeypatch)
    arrival = by_id("px", "1")
    plex_now = images.cache_file(arrival, "poster", images._path_for(arrival, "poster"))
    keep = [_put("img", "poster", os.path.basename(plex_now)),
            _put("img", "poster", arrival["key"] + "-tmdb.jpg"),                                              # TMDB is in the order
            _put("tmdb_img", hashlib.sha256(b"w342/kept0001.jpg").hexdigest() + ".img"),
            _put("img", "poster", "zzz-ghost.jpg.tmp")]                                          # a download under way
    by_id("px", "1")["tmdb_poster"] = "/kept0001.jpg"                                # an address Reviewarr keeps
    gone = [_put("img", "poster", arrival["key"] + "-0123456789ab.jpg"),                                       # an old Plex poster
            _put("img", "poster", "jf-tmdb.jpg1-tmdb.jpg"),                                    # a name no title has
            _put("img", "poster", "nokey-tmdb.jpg"),                                           # a title no longer there
            _put("cast", "nokey.json", data=b"{}"),
            _put("tmdb_img", hashlib.sha256(b"w342/gone0001.jpg").hexdigest() + ".img"),
            _put("img", "person", "f" * 20 + ".jpg")]
    outside = os.path.join(DATA, "keep-me.jpg")
    with open(outside, "wb") as f:
        f.write(b"x")
    r = post(client, "/api/system/clean", {})
    assert r.json["ok"] and r.json["files"] == len(gone) and r.json["by_age"] == ["arr_img"]
    assert all(os.path.exists(p) for p in keep + gone)                                         # the preview removes nothing
    r = post(client, "/api/system/clean", {"remove": True})
    assert r.json["files"] == len(gone)
    assert all(os.path.exists(p) for p in keep) and not any(os.path.exists(p) for p in gone) and os.path.exists(outside)
    assert post(client, "/api/system/clean", {}).json["files"] == 0


def test_the_previous_artwork_order_is_kept_for_undo(client, monkeypatch):
    items = _clean_setup(client, monkeypatch)
    arrival = by_id("px", "1")
    plex_file = _put("img", "poster", os.path.basename(images.cache_file(arrival, "poster", images._path_for(arrival, "poster"))))
    _put("img", "poster", "%s-jellyfin-%s.jpg" % (arrival["key"], J_ARRIVAL[:12]))
    monkeypatch.setattr(images, "start_refresh", lambda *a, **k: False)
    post(client, "/api/settings/images", {"sources": ["plex"]})
    post(client, "/api/settings/images", {"sources": ["jellyfin"]})                     # previous order: Plex
    images._src["at"] = 0
    r = post(client, "/api/system/clean", {"remove": True}).json
    assert r["undo"] >= 1 and os.path.exists(plex_file)                                  # Undo still finds its cover
    post(client, "/api/settings/images", {"sources": ["jellyfin", "tmdb"]})             # previous order: Jellyfin only
    images._src["at"] = 0
    r = post(client, "/api/system/clean", {}).json
    assert r["img_sources"]["plex"] >= 1
    post(client, "/api/system/clean", {"remove": True})
    assert not os.path.exists(plex_file)


def test_the_page_offers_clean_unused():
    js = _read("system.js")
    assert 'id="sysclean"' in js and '"/api/system/clean"' in js and "remove: true" in js
