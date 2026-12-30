"""0.8.11: Emby (experimental), next to Plex and Jellyfin: the same client as Jellyfin with Emby's differences
(numeric ids, X-Emby-Token, the /emby path, its web app's links), the library, artwork, cast, Link Emby, Tracearr."""
import json
import sqlite3
import urllib.error
import urllib.parse

import pytest

from conftest import by_id, lkey, login, new_client, post
from reviewarr import db as dbmod
from reviewarr import emby, images, jellyfin, library, medialinks, secretbox, settings, tracearr
from test_scan import Answer, fake_plex

KEY = "EMBYKEY0123456789abcdef"
SRV = "e" * 32
LIB_M, LIB_S = "101", "102"
E_ARRIVAL, E_ONLY, E_SHOW, E_S1, E_EP = "2001", "2002", "2003", "2004", "2005"   # Arrival is on Plex too
UID_A, UID_B = "c3" * 16, "d4" * 16
TOK_A, TOK_B = "a" * 32, "b" * 32
ACCOUNTS = {("anna", "em-pass-1"): (UID_A, TOK_A, "Anna"), ("bruno", "em-pass-2"): (UID_B, TOK_B, "Bruno")}


def rows():
    return {
        (LIB_M, "Movie"): [
            {"Id": E_ARRIVAL, "Name": "Arrival", "ProductionYear": 2016, "ProviderIds": {"Imdb": "tt2543164"},
             "ImageTags": {"Primary": "x"}, "BackdropImageTags": ["y"]},
            {"Id": E_ONLY, "Name": "Heat", "ProductionYear": 1995, "ProviderIds": {"Imdb": "tt0113277", "Tmdb": "949"},
             "People": [{"Name": "Michael Mann", "Type": "Director"}], "ImageTags": {"Primary": "x"}},
            {"Id": "../../etc", "Name": "Bad id"}, {"Id": "12a", "Name": "Bad id too"}],
        (LIB_S, "Series"): [{"Id": E_SHOW, "Name": "Solo", "ProviderIds": {}, "RecursiveItemCount": 1, "ChildCount": 1}],
        (LIB_S, "Season"): [{"Id": E_S1, "Name": "Season 1", "IndexNumber": 1, "SeriesId": E_SHOW, "SeriesName": "Solo"}],
        (LIB_S, "Episode"): [{"Id": E_EP, "Name": "Pilot", "IndexNumber": 1, "ParentIndexNumber": 1, "SeriesId": E_SHOW,
                              "SeasonId": E_S1, "SeriesName": "Solo"}],
    }


def fake_emby(monkeypatch, calls=None, web=""):
    s = settings.load_settings()
    s["integrations"].update(emby_url="http://192.168.1.7:8096", emby_web_url=web)
    settings.save_settings(s)
    secretbox.set_secret("emby_key", KEY)
    data = rows()

    def answer(req, timeout, **kw):
        u = urllib.parse.urlsplit(req.full_url)
        q = dict(urllib.parse.parse_qsl(u.query))
        head = dict(req.header_items())
        if calls is not None:
            calls.append((req.get_method(), req.full_url, head, req.data))
        assert u.path.startswith("/emby/"), u.path
        path = u.path[len("/emby"):]
        if path == "/Users/AuthenticateByName":
            b = json.loads(req.data)
            acc = ACCOUNTS.get((b["Username"], b["Pw"]))
            if not acc:
                raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)
            return Answer(json.dumps({"AccessToken": acc[1], "User": {"Id": acc[0], "Name": acc[2], "Policy": {}}}).encode())
        tok = head.get("X-emby-token", "")
        if path == "/Sessions/Logout":
            return Answer(b"")
        if path.startswith("/Users/") and path.endswith("/Items"):
            uid = path.split("/")[2]
            if {UID_A: TOK_A, UID_B: TOK_B}.get(uid) != tok:
                raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)
            got = [{"Id": E_ONLY, "UserData": {"Played": True, "LastPlayedDate": "2026-11-03T20:00:00.0000000Z"}}] \
                if uid == UID_A and q.get("IsPlayed") == "true" else []
            return Answer(json.dumps({"Items": got}).encode())
        assert tok == KEY, "the admin's key in X-Emby-Token"
        if path == "/System/Info":
            body = {"ServerName": "Salotto", "Version": "4.8.10.0", "Id": SRV}
        elif path == "/Library/VirtualFolders":
            body = [{"Name": "Film", "CollectionType": "movies", "ItemId": LIB_M},
                    {"Name": "Serie", "CollectionType": "tvshows", "ItemId": LIB_S}]
        elif path == "/Items" and "Ids" in q:
            body = {"Items": [{"Id": q["Ids"], "Type": "Movie", "People": [
                {"Name": "Al Pacino", "Type": "Actor", "Role": "Hanna", "Id": "3001", "PrimaryImageTag": "t"},
                {"Name": "Michael Mann", "Type": "Director"}]}]}
        elif path == "/Items":
            got = data.get((q["ParentId"], q["IncludeItemTypes"]), [])
            start, size = int(q["StartIndex"]), int(q["Limit"])
            body = {"TotalRecordCount": len(got), "Items": got[start:start + size]}
        elif path.startswith("/Items/") and "/Images/" in path:
            return Answer(b"\xff\xd8\xffjpeg", "image/jpeg")
        else:
            raise AssertionError(req.full_url)
        return Answer(json.dumps(body).encode())
    monkeypatch.setattr(emby, "_urlopen", answer)


def _guest(client, name="guest", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


def _scanned(monkeypatch, calls=None, web=""):
    fake_plex(monkeypatch)
    fake_emby(monkeypatch, calls, web)
    library.lib["items"] = {}
    library.scan(include_episodes=True)
    assert library.scan_state["status"] == "done", library.scan_state
    return library.lib["items"]


# ------------------------------------------------------------------ the client
def test_every_request_uses_the_emby_path_and_header(client, monkeypatch):
    calls = []
    _scanned(monkeypatch, calls)
    assert calls
    for method, url, head, _ in calls:
        assert url.startswith("http://192.168.1.7:8096/emby/") and KEY not in url and method == "GET"
        assert head["X-emby-token"] == KEY and "Authorization" not in head
        assert 'Client="Reviewarr"' in head["X-emby-authorization"] and KEY not in head["X-emby-authorization"]


def test_ids_are_checked_before_a_path():
    assert emby.clean_id("2001") == "2001" and emby.clean_id("A" * 32) == "a" * 32
    for bad in ("../../etc", "12a", "1" * 20, "", None, 5, "a" * 31):
        assert emby.clean_id(bad) == "", bad
    with pytest.raises(ValueError):
        emby.fetch_image("../x", "poster", 10, 10)
    with pytest.raises(ValueError):
        emby.cast_of("/Users")
    assert emby.id_of("em2001") == "2001" and emby.id_of("jf2001") == "" and emby.id_of("em../x") == ""
    assert jellyfin.clean_id("2001") == ""   # Jellyfin keeps its own rule


def test_not_configured_makes_no_request(client, monkeypatch):
    monkeypatch.setattr(emby, "_urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no request")))
    fake_plex(monkeypatch)
    library.lib["items"] = {}
    library.scan(include_episodes=False)
    assert library.scan_state["status"] == "done" and not emby.configured()


# ------------------------------------------------------------------ the library
def test_titles_join_the_plex_ones(client, monkeypatch):
    items = _scanned(monkeypatch)
    assert lkey("em", E_ARRIVAL) == lkey("px", "1") and by_id("px", "1")["em"] == E_ARRIVAL and by_id("px", "1")["source"] == "plex"
    heat = by_id("em", E_ONLY)
    assert heat["source"] == "emby" and heat["ref"] == "tt0113277" and heat["directors"] == ["Michael Mann"]
    solo = by_id("em", E_SHOW)
    assert solo["ref"] == "tv-em" + E_SHOW and by_id("em", E_EP)["season_key"] == lkey("em", E_S1)
    assert not any("etc" in k or "12a" in k for k in items) and library.lib["em_server"] == SRV
    assert "Emby: 3 movies and shows, 1 also on another server, 2 only on Emby" in library.scan_state["msg"]


def test_a_failing_emby_fails_the_scan_cleanly(client, monkeypatch):
    fake_plex(monkeypatch)
    fake_emby(monkeypatch)
    library.lib["items"] = {"keep": {"key": "keep"}}
    monkeypatch.setattr(emby, "_urlopen", lambda *a, **k: (_ for _ in ()).throw(ConnectionError("X-Emby-Token=%s refused" % KEY)))
    library.scan()
    assert library.scan_state["status"] == "error" and KEY not in library.scan_state["msg"]
    assert library.lib["items"] == {"keep": {"key": "keep"}}


def test_open_in_emby_and_no_address_for_users(client, monkeypatch):
    _scanned(monkeypatch)
    ids = lambda c, key: {lk["id"]: lk["url"] for lk in c.get("/api/item?key=" + key).json["links"]}  # noqa: E731
    assert ids(client, lkey("em", E_ONLY))["emby"] == "http://192.168.1.7:8096/web/index.html#!/item?id=%s&serverId=%s" % (E_ONLY, SRV)
    assert "plex" in ids(client, lkey("px", "1")) and E_ARRIVAL in ids(client, lkey("px", "1"))["emby"]
    g = _guest(client)
    assert "192.168.1.7" not in json.dumps(g.get("/api/item?key=" + lkey("em", E_ONLY)).json)
    _scanned(monkeypatch, web="https://emby.example.org")
    assert ids(g, lkey("em", E_ONLY))["emby"].startswith("https://emby.example.org/web/index.html#!/item?id=" + E_ONLY)


def test_cast_and_artwork_of_an_emby_title(client, monkeypatch):
    items = _scanned(monkeypatch)
    r = client.get("/api/cast?key=" + lkey("em", E_ONLY)).json
    assert r["cast"][0]["name"] == "Al Pacino" and emby.cast_of(E_ONLY)["cast"][0]["thumb"] == "emp:3001"
    img = client.get(r["cast"][0]["img"])
    assert img.status_code == 200 and img.data.startswith(b"\xff\xd8")
    assert post(client, "/api/settings/images", {"sources": ["emby", "plex"]}).json["ok"]
    images._src["at"] = 0
    images.clean_cache(everything=True)
    f, final = images.get_image(by_id("em", E_ONLY), "poster")
    assert final and "-emby-" in f
    assert images.get_person("emp:../x") is None


# ------------------------------------------------------------------ admin settings: who may call
def test_emby_settings_are_for_admins_only(client, monkeypatch):
    fake_emby(monkeypatch)
    g = _guest(client)
    a = new_client(client)
    for c, code in ((a, 401), (g, 403)):
        assert post(c, "/api/integrations/test", {"service": "emby"}).status_code == code
        assert post(c, "/api/settings/integrations", {"values": {"emby_url": "http://10.0.0.9:8096"}}).status_code == code
    assert settings.integ("emby_url") == "http://192.168.1.7:8096"


def test_admin_test_save_and_key_to_a_new_address(client, monkeypatch):
    fake_emby(monkeypatch)
    r = post(client, "/api/integrations/test", {"service": "emby"}).json
    assert r["ok"] and "Salotto" in r["msg"] and "Emby 4.8.10.0" in r["msg"]
    s = client.get("/api/settings").json
    assert s["emby"]["configured"] and KEY not in json.dumps(s)
    r = post(client, "/api/settings/integrations", {"values": {"emby_url": "http://10.0.0.9:8096"}})
    assert r.status_code == 403 and r.json.get("reauth")
    assert settings.integ("emby_url") == "http://192.168.1.7:8096"


def test_the_emby_address_is_an_allowed_local_origin(client, monkeypatch):
    from reviewarr import netguard, util
    fake_emby(monkeypatch)
    util.forget_origins()
    assert netguard.origin("http://192.168.1.7:8096/x") in util.integration_origins()
    assert netguard.origin("http://192.168.1.7:8097/x") not in util.integration_origins()


# ------------------------------------------------------------------ Link Emby
def test_link_emby_who_may_call(client, monkeypatch):
    _scanned(monkeypatch)
    o = new_client(client)
    assert post(o, "/api/me/media/emby", {"username": "anna", "password": "em-pass-1"}).status_code == 401
    g = _guest(client)
    assert post(g, "/api/me/media/emby", {"username": "anna", "password": "em-pass-1"}).json["ok"]
    h = _guest(client, "other")
    r = post(h, "/api/me/media/emby", {"username": "anna", "password": "em-pass-1"})   # someone else's account
    assert r.status_code == 400 and "another user" in r.json["msg"]
    assert post(h, "/api/users/media/unlink", {"username": "guest", "server": "emby", "password": "Passw0rd!x"}).status_code == 403
    assert medialinks.links_of("guest") and not medialinks.links_of("other")


def test_link_keeps_the_key_encrypted_and_reads_the_marks(client, monkeypatch):
    calls = []
    _scanned(monkeypatch, calls)
    medialinks._last.clear()
    g = _guest(client)
    r = post(g, "/api/me/media/emby", {"username": "anna", "password": "em-pass-1"})
    assert r.json == {"ok": True, "account": "Anna"}
    sign = next(c for c in calls if c[1].endswith("/emby/Users/AuthenticateByName"))
    assert sign[0] == "POST" and "X-emby-token" not in sign[2] and 'DeviceId="reviewarr-' in sign[2]["X-emby-authorization"]
    with sqlite3.connect(dbmod.DB_PATH) as c:
        dump = "\n".join(c.iterdump())
    assert TOK_A not in dump and "em-pass-1" not in dump
    assert medialinks.get_secret("link:emby:guest") == TOK_A
    page = g.get("/api/me/media").json
    assert page["main"] == "emby" and "emby" in page["can_link"] and "192.168.1.7" not in json.dumps(page)
    assert g.get("/api/item?key=" + lkey("em", E_ONLY)).json["status"] == "watched"     # Anna's own mark
    assert g.get("/api/item?key=" + lkey("px", "1")).json["status"] == "unwatched"


def test_wrong_password_is_counted_and_mentions_emby_connect(client, monkeypatch):
    _scanned(monkeypatch)
    g = _guest(client)
    r = post(g, "/api/me/media/emby", {"username": "anna", "password": "nope"})
    assert r.status_code == 400 and "Emby Connect" in r.json["msg"]
    from reviewarr import auth
    for _ in range(12):
        r = post(g, "/api/me/media/emby", {"username": "anna", "password": "nope"})
    assert r.status_code == 429
    with client.application.test_request_context():
        assert not auth.throttled("guest")   # the Reviewarr sign-in is not slowed down by them


def test_unlink_tells_emby_to_forget_the_key(client, monkeypatch):
    calls = []
    _scanned(monkeypatch, calls)
    g = _guest(client)
    post(g, "/api/me/media/emby", {"username": "anna", "password": "em-pass-1"})
    assert post(g, "/api/me/media/unlink", {"server": "emby"}).json["ok"]
    assert any(c[1].endswith("/emby/Sessions/Logout") and c[2].get("X-emby-token") == TOK_A for c in calls)
    assert not medialinks.links_of("guest") and not medialinks.get_secret("link:emby:guest")


# ------------------------------------------------------------------ Tracearr
def test_tracearr_emby_plays_get_the_library_keys(client, monkeypatch):
    _scanned(monkeypatch)
    m = tracearr._key_maps()
    assert tracearr.keys_for("emby", E_ARRIVAL, m) == lkey("px", "1")   # on Plex too: the same title
    assert tracearr.keys_for("emby", E_ONLY, m) == lkey("em", E_ONLY)     # only on Emby
    assert tracearr.keys_for("emby", "../x", m) == ""


# ------------------------------------------------------------------ 0.8.11 follow-ups
def test_artwork_sources_offer_only_what_is_set_up(client, monkeypatch):
    fake_plex(monkeypatch)
    av = client.get("/api/settings").json["images"]["available"]
    assert "emby" not in av and "jellyfin" not in av and "local" in av
    fake_emby(monkeypatch)
    assert "emby" in client.get("/api/settings").json["images"]["available"]


def test_no_emby_button_once_emby_is_removed(client, monkeypatch):
    _scanned(monkeypatch)
    assert "emby" in {lk["id"] for lk in client.get("/api/item?key=" + lkey("em", E_ONLY)).json["links"]}
    secretbox.set_secret("emby_key", "")
    assert "emby" not in {lk["id"] for lk in client.get("/api/item?key=" + lkey("em", E_ONLY)).json["links"]}


def test_lowest_rated_rebuilds_on_resize_and_carets_unlight():
    import os
    st = os.path.join(os.path.dirname(__file__), "..", "src", "static")
    sp = open(os.path.join(st, "statsplus.js"), encoding="utf-8").read()
    app = open(os.path.join(st, "app.js"), encoding="utf-8").read()
    css = open(os.path.join(st, "app.css"), encoding="utf-8").read()
    assert "function wireLowest(" in sp and 'lowResize = new ResizeObserver(' in sp and "lowResize.observe(box)" in sp and "wireLowest(s, page)" in app
    assert 'id="lowg"' in app and "const lg = $(\"lowg\");\n  if (lg)" not in app
    assert "span.rsplit:focus-within" not in css and "span.rsplit:has(:focus-visible)" in css


def test_big_screens_grow_in_proportion():
    import os
    st = os.path.join(os.path.dirname(__file__), "..", "src", "static")
    css = open(os.path.join(st, "app.css"), encoding="utf-8").read()
    app = open(os.path.join(st, "app.js"), encoding="utf-8").read()
    assert "@media (min-width:2880px){:root{zoom:1.25;--zf:1.25}}" in css and "@media (min-width:3400px){:root{zoom:1.5;--zf:1.5}}" in css
    assert css.index(":root{--zf:1}") < css.index("@media (min-width:2880px)")   # the default first, the tiers win
    import re
    assert not re.findall(r"(?<![\w.(-])\d+(?:\.\d+)?v[hw]\b(?! / var\(--zf\))", css)   # every vh / vw divided by the zoom
    assert "Element.prototype.rvRect" in app
    for name in os.listdir(st):   # positions turned into CSS go through rvRect / zW / zH (help.js and dsclist.js compare screen values only)
        if name.endswith(".js") and name not in ("help.js", "dsclist.js"):
            src = open(os.path.join(st, name), encoding="utf-8").read()
            assert src.count("getBoundingClientRect()") == (1 if name == "app.js" else 0), name
