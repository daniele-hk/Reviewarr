"""0.9.5: the app's own files leave compressed and are kept longer; the phone's home screen icon; empty pages that lead somewhere."""
import gzip
import json
import os

import reviewarr

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "static")
GZ = {"Accept-Encoding": "gzip, deflate, br"}


def _raw(name):
    with open(os.path.join(STATIC, name), "rb") as f:
        return f.read()


def test_text_files_are_compressed_for_browsers_that_ask(anon):
    for name in ("app.js", "app.css", "help.html", "app.webmanifest"):
        r = anon.get("/static/" + name, headers=GZ)
        assert r.status_code == 200 and r.headers["Content-Encoding"] == "gzip" and "Accept-Encoding" in r.headers["Vary"], name
        assert gzip.decompress(r.data) == _raw(name) and int(r.headers["Content-Length"]) == len(r.data)
        assert "script-src 'self'" in r.headers["Content-Security-Policy"] and r.headers["X-Content-Type-Options"] == "nosniff"
    assert len(anon.get("/static/app.js", headers=GZ).data) < len(_raw("app.js")) / 2


def test_the_others_get_the_plain_file(anon):
    for headers in ({}, {"Accept-Encoding": "identity"}, {"Accept-Encoding": "gzip;q=0"}):
        r = anon.get("/static/app.js", headers=headers)
        assert "Content-Encoding" not in r.headers and r.data == _raw("app.js") and "Accept-Encoding" in r.headers["Vary"]
    r = anon.get("/static/icon-64.png", headers=GZ)
    assert "Content-Encoding" not in r.headers and r.data == _raw("icon-64.png")


def test_a_file_the_browser_has_is_not_sent_again(anon):
    for headers in ({}, GZ):
        tag = anon.get("/static/app.js", headers=headers).headers["ETag"]
        r = anon.get("/static/app.js", headers=dict(headers, **{"If-None-Match": tag}))
        assert r.status_code == 304 and not r.data
    assert anon.get("/static/app.js").headers["ETag"] != anon.get("/static/app.js", headers=GZ).headers["ETag"]


def test_answers_of_the_app_are_never_compressed(client):
    """Their length would tell something about a secret in them (BREACH)."""
    for path in ("/api/auth/status", "/api/settings", "/api/library?cat=movie"):
        r = client.get(path, headers=GZ)
        assert r.status_code == 200 and "Content-Encoding" not in r.headers and r.headers["Cache-Control"] == "no-store", path


def test_outside_the_static_folder_nothing_is_served(anon):
    for path in ("/static/../app.py", "/static/%2e%2e/app.py", "/static/..%5capp.py", "/static/none.js"):
        assert anon.get(path, headers=GZ).status_code in (400, 404), path


def test_only_the_files_of_this_build_are_kept_for_a_year(anon, monkeypatch):
    age = lambda v: anon.get("/static/app.js" + v).headers["Cache-Control"]
    here = "?v=" + reviewarr.VERSION
    monkeypatch.setattr(reviewarr, "COMMIT", "")
    assert "max-age=3600" in age(here)   # a local build changes under the same address
    monkeypatch.setattr(reviewarr, "COMMIT", "abc1234")
    monkeypatch.setattr(reviewarr, "CHANNEL", "stable")
    assert "max-age=31536000" in age(here) and "max-age=3600" in age("") and "max-age=3600" in age("?v=0.0.1")
    monkeypatch.setattr(reviewarr, "CHANNEL", "develop")
    assert "max-age=31536000" in age(here + "-abc1234") and "max-age=3600" in age(here) and "max-age=3600" in age(here + "-fff0000")


def test_the_icon_on_the_phone(anon):
    html = _raw("index.html").decode("utf-8")
    assert 'rel="manifest" href="/static/app.webmanifest"' in html and "apple-mobile-web-app-capable" in html
    r = anon.get("/static/app.webmanifest")
    assert r.mimetype == "application/manifest+json"
    m = json.loads(r.data)
    assert m["display"] == "standalone" and m["start_url"] == "/" and m["scope"] == "/"
    for icon in m["icons"]:
        assert os.path.isfile(os.path.join(STATIC, icon["src"].rsplit("/", 1)[1]))


def test_media_hub_and_empty_pages():
    hub, app = _raw("reqcenter.js").decode("utf-8"), _raw("app.js").decode("utf-8")
    assert hub.count('aria-label="Media hub">${rail}</nav>') == 2   # the computer's column and the phone's panel
    assert "function emptyGo(" in app
    for name in ("library.js", "myreviews.js"):
        assert "emptyGo(" in _raw(name).decode("utf-8"), name
    assert "folStart()" in _raw("following.js").decode("utf-8")   # 0.9.9: its own start, with three ways in


def test_the_back_button_of_the_phone():
    """phoneback.js: only the phone, every kind of window, and never the ones that show a key or codes once."""
    js, html = _raw("phoneback.js").decode("utf-8"), _raw("index.html").decode("utf-8")
    assert html.index("/static/palette.js") < html.index("/static/phoneback.js")   # after the files of the windows
    assert '#mk-ok,#mc-ok' in js and "!shownOnce()" in js and "!phone()" in js
    for close in ("Theatre.close", "closeModal", "lfClose", "maClose", "closePal", "closeReader", "stopReplay", "rqPopClose", "nyWatchClose", "closeBell",
                  "closeSheet", "lpClose"):
        assert close + "()" in js, close
        name = close.split(".")[0]
        assert any(("function %s(" % name) in _raw(f).decode("utf-8") or ("const %s =" % name) in _raw(f).decode("utf-8")
                   for f in os.listdir(STATIC) if f.endswith(".js")), name


def test_the_wide_tables_have_their_lines_on_the_phone():
    """Viewing history and the caches: the phone draws lines, with the same controls as the tables."""
    hist, system = _raw("history.js").decode("utf-8"), _raw("system.js").decode("utf-8")
    assert "lpOn() ? `<div class=\"histsort\">" in hist and "plays.map(line)" in hist and "plays.map(row)" in hist
    assert "lpOn() ? cacheLines(" in system
    lines = system[system.index("function cacheLines("):system.index("function devPanel(")]
    for wired in ("data-unused=", "data-undo=", "data-clr="):
        assert wired in lines, wired


def test_clickable_text_works_from_the_keyboard():
    """keys.js: loaded last, knows the ratings, chips and switches, and leaves shortcuts to the browser."""
    js, html = _raw("keys.js").decode("utf-8"), _raw("index.html").decode("utf-8")
    assert html.index("/static/phoneback.js") < html.index("/static/keys.js")
    for kind in (".seg>span", "span.chip", ".rate>span", ".tabsline>span", ".bigtabs>span", ".tiles>.tile"):
        assert kind in js, kind
    assert "e.ctrlKey || e.metaKey || e.altKey" in js and "innerHTML" not in js
    assert "[data-kb]:focus-visible{outline:2px" in _raw("app.css").decode("utf-8")


def test_the_first_setup_never_loses_what_was_typed():
    """onboard.js: Continue tests a typed address or key by itself; the server still refuses an address without http(s)."""
    js, app = _raw("onboard.js").decode("utf-8"), _raw("app.js").decode("utf-8")
    assert js.count("!tested && obTyped(") == 2 and "obBehind(true)" in js and "obBehind(false)" in js
    assert "function fullAddress" in app and 'if (ok) done(); else toast("Copy failed' in app


def test_the_server_still_wants_a_whole_address(client):
    from conftest import post
    for bad in ("192.168.1.10:32400", "ftp://192.168.1.10", "javascript:alert(1)"):
        assert post(client, "/api/settings/integrations", {"values": {"plex_url": bad}}).status_code == 400, bad
