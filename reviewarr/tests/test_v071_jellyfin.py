"""0.7.1: Jellyfin as an admin integration (client through the network guard, scan merged with Plex, artwork)."""
import json
import urllib.error
import urllib.parse

import pytest

from conftest import by_id, lkey, login, new_client, post
from reviewarr import images, jellyfin, library, plex, secretbox, settings
from test_scan import Answer, fake_plex

KEY = "JFKEY0123456789"
SRV = "f" * 32
LIB_M, LIB_S = "1" * 32, "2" * 32
J_ARRIVAL, J_ONLY = "a" * 32, "b" * 32               # Arrival is on Plex too; Dune only on Jellyfin
J_PLUTO, J_PLUTO_S1, J_PLUTO_S2 = "c" * 32, "d" * 32, "e" * 32
J_EP = "9" * 32
J_SOLO, J_SOLO_S1 = "8" * 32, "7" * 32               # a show only on Jellyfin, without an IMDb id


def jf_rows():
    return {
        (LIB_M, "Movie"): [
            {"Id": J_ARRIVAL, "Name": "Arrival", "ProductionYear": 2016, "ProviderIds": {"Imdb": "tt2543164", "Tmdb": "329865"},
             "ImageTags": {"Primary": "x"}, "BackdropImageTags": ["y"]},
            {"Id": J_ONLY, "Name": "Dune", "ProductionYear": 2021, "ProviderIds": {"Imdb": "tt1160419"}, "Genres": ["Sci-Fi"],
             "ProductionLocations": ["United States of America"], "Studios": [{"Name": "Legendary"}],
             "People": [{"Name": "Denis Villeneuve", "Type": "Director"}, {"Name": "Zendaya", "Type": "Actor", "Role": "Chani"}],
             "DateCreated": "2025-03-01T10:20:30.0000000Z", "PremiereDate": "2021-10-22T00:00:00.0000000Z",
             "RunTimeTicks": 93600000000, "CommunityRating": 7.8, "CriticRating": 83, "Overview": "Spice.",
             "ImageTags": {"Primary": "x"}, "BackdropImageTags": []},
            {"Id": "../../etc", "Name": "Bad id"}],
        (LIB_S, "Series"): [
            {"Id": J_PLUTO, "Name": "Pluto", "ProviderIds": {"Tvdb": "999", "Imdb": "tt1"}, "ImageTags": {"Primary": "x"}},
            {"Id": J_SOLO, "Name": "Solo show", "ProviderIds": {}, "RecursiveItemCount": 3, "ChildCount": 1}],
        (LIB_S, "Season"): [
            {"Id": J_PLUTO_S1, "Name": "Season 1", "IndexNumber": 1, "SeriesId": J_PLUTO, "SeriesName": "Pluto"},
            {"Id": J_PLUTO_S2, "Name": "Season 2", "IndexNumber": 2, "SeriesId": J_PLUTO, "SeriesName": "Pluto", "RecursiveItemCount": 4},
            {"Id": J_SOLO_S1, "Name": "Season 1", "IndexNumber": 1, "SeriesId": J_SOLO, "SeriesName": "Solo show"}],
        (LIB_S, "Episode"): [
            {"Id": J_EP, "Name": "Pilot", "IndexNumber": 1, "ParentIndexNumber": 2, "SeriesId": J_PLUTO, "SeasonId": J_PLUTO_S2,
             "SeriesName": "Pluto", "RunTimeTicks": 36000000000}],
    }


def fake_jellyfin(monkeypatch, calls=None, web=""):
    s = settings.load_settings()
    s["integrations"].update(jellyfin_url="http://192.168.1.6:8096", jellyfin_web_url=web)
    settings.save_settings(s)
    secretbox.set_secret("jellyfin_key", KEY)
    rows = jf_rows()

    def answer(req, timeout, **kw):
        u = urllib.parse.urlsplit(req.full_url)
        q = dict(urllib.parse.parse_qsl(u.query))
        if calls is not None:
            calls.append((req.get_method(), req.full_url, dict(req.header_items()), kw))
        if u.path == "/System/Info":
            body = {"ServerName": "Casa", "Version": "10.10.3", "Id": SRV}
        elif u.path == "/Library/VirtualFolders":
            body = [{"Name": "Films", "CollectionType": "movies", "ItemId": LIB_M},
                    {"Name": "Series", "CollectionType": "tvshows", "ItemId": LIB_S},
                    {"Name": "Music", "CollectionType": "music", "ItemId": "3" * 32}]
        elif u.path == "/Items" and "Ids" in q:
            body = {"Items": [{"Id": q["Ids"], "Type": "Movie", "People": [
                {"Name": "Zendaya", "Type": "Actor", "Role": "Chani", "Id": "5" * 32, "PrimaryImageTag": "t"},
                {"Name": "Denis Villeneuve", "Type": "Director"}], "Studios": [{"Name": "Legendary"}]}]}
        elif u.path == "/Items":
            got = rows.get((q["ParentId"], q["IncludeItemTypes"]), [])
            start, size = int(q["StartIndex"]), int(q["Limit"])
            body = {"TotalRecordCount": len(got), "Items": got[start:start + size]}
        elif u.path.startswith("/Items/") and "/Images/" in u.path:
            return Answer(b"\xff\xd8\xffjpeg", "image/jpeg")
        else:
            raise AssertionError(req.full_url)
        return Answer(json.dumps(body).encode())
    monkeypatch.setattr(jellyfin, "_urlopen", answer)


def _guest(client, name="guest", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


# ------------------------------------------------------------------ the client
def test_every_request_has_the_key_in_a_header_only(client, monkeypatch):
    calls = []
    fake_jellyfin(monkeypatch, calls)
    library.lib["items"] = {}
    library.scan(include_episodes=True)
    assert library.scan_state["status"] == "done", library.scan_state
    assert calls
    for method, url, headers, _ in calls:
        assert url.startswith("http://192.168.1.6:8096/") and KEY not in url and method == "GET"
        assert 'Token="%s"' % KEY in headers["Authorization"]


def test_ids_are_checked_before_a_path():
    assert jellyfin.clean_id("A" * 8 + "-" + "b" * 24) == "a" * 8 + "b" * 24
    for bad in ("../../etc", "a" * 31, "g" * 32, 5, None, "a" * 33):
        assert jellyfin.clean_id(bad) == ""
    with pytest.raises(ValueError):
        jellyfin.fetch_image("../x", "poster", 10, 10)
    with pytest.raises(ValueError):
        jellyfin.fetch_image("a" * 32, "logo", 10, 10)
    with pytest.raises(ValueError):
        jellyfin.cast_of("/Users")
    assert jellyfin.id_of("jf" + "a" * 32) == "a" * 32 and jellyfin.id_of("jf../x") == "" and jellyfin.id_of("123") == ""


def test_strange_answers_do_not_break_a_record():
    d = jellyfin.record({"Id": J_ONLY, "Name": ["x"], "ProductionYear": "2020", "ProviderIds": "no", "Genres": [1, {"a": 1}],
                         "People": "x", "Studios": [5], "CommunityRating": 99, "CriticRating": True, "RunTimeTicks": "9"}, "movie", "Films")
    assert d["key"] == "jf" + J_ONLY and d["title"] == "" and d["year"] == "" and d["imdb"] == "" and d["genres"] == []
    assert "aud" not in d and d["minutes"] == 0 and d["studio"] == ""


def test_not_configured_makes_no_request(client, monkeypatch):
    monkeypatch.setattr(jellyfin, "_urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no request")))
    assert not jellyfin.configured()
    assert jellyfin.test()["ok"] is False


# ------------------------------------------------------------------ the scan
def test_jellyfin_alone_fills_the_library(client, monkeypatch):
    fake_jellyfin(monkeypatch)
    library.lib["items"] = {}
    library.scan(include_episodes=True)
    items = library.lib["items"]
    dune = by_id("jf", J_ONLY)
    assert dune["ref"] == "tt1160419" and dune["source"] == "jellyfin" and dune["directors"] == ["Denis Villeneuve"]
    assert dune["minutes"] == 156 and dune["aud"] == {"tmdb": 7.8, "rt": 83} and dune["added"] == "2025-03-01T10:20:30+00:00"
    solo = by_id("jf", J_SOLO)
    assert solo["ref"] == solo["key"] == "tv-jf" + J_SOLO and by_id("jf", J_SOLO_S1)["ref"] == "tv-jf%s:s1" % J_SOLO
    assert dune["key"] == "mv-tt1160419" and by_id("jf", J_SOLO_S1)["key"] == "tv-jf%s~s1" % J_SOLO
    assert not any("etc" in k for k in items) and library.lib["jf_server"] == SRV
    assert all(not i["watched"] for i in items.values())   # viewing data comes with each user's own link


def test_titles_on_both_servers_stay_one(client, monkeypatch):
    fake_plex(monkeypatch)
    fake_jellyfin(monkeypatch)
    library.lib["items"] = {}
    library.scan(include_episodes=True)
    assert library.scan_state["status"] == "done", library.scan_state
    items = library.lib["items"]
    assert lkey("jf", J_ARRIVAL) == lkey("px", "1") and by_id("px", "1")["jf"] == J_ARRIVAL and by_id("px", "1")["source"] == "plex"
    assert by_id("px", "2")["jf"] == J_PLUTO and by_id("px", "3")["jf"] == J_PLUTO_S1      # show by IMDb, season by number
    s2 = by_id("jf", J_PLUTO_S2)                                               # only on Jellyfin, under the Plex show
    assert s2["show_key"] == lkey("px", "2") and s2["ref"] == "tt1:s2"
    ep = by_id("jf", J_EP)
    assert ep["show_key"] == lkey("px", "2") and ep["season_key"] == lkey("jf", J_PLUTO_S2)
    assert by_id("jf", J_ONLY)["ref"] == "tt1160419"
    assert len([i for i in items.values() if i.get("imdb") == "tt2543164"]) == 1


def test_a_failing_jellyfin_fails_the_scan_cleanly(client, monkeypatch):
    fake_plex(monkeypatch)
    fake_jellyfin(monkeypatch)
    library.lib["items"] = {"keep": {"key": "keep"}}

    def boom(req, timeout, **kw):
        raise ConnectionError("http://10.0.0.1:8096/ Token=%s refused" % KEY)
    monkeypatch.setattr(jellyfin, "_urlopen", boom)
    library.scan()
    assert library.scan_state["status"] == "error" and KEY not in library.scan_state["msg"]
    assert library.lib["items"] == {"keep": {"key": "keep"}}   # the old library stays


def test_scan_route_accepts_jellyfin_alone(client, monkeypatch):
    fake_jellyfin(monkeypatch)
    monkeypatch.setattr(library, "start_scan", lambda *a: True)
    import reviewarr.routes as routes
    monkeypatch.setattr(routes, "start_scan", lambda *a: True)
    assert post(client, "/api/scan").json["ok"] is True
    assert client.get("/api/state").json["plex"] is True


# ------------------------------------------------------------------ links, cast, artwork
def _scanned(monkeypatch, web=""):
    fake_plex(monkeypatch)
    fake_jellyfin(monkeypatch, web=web)
    library.lib["items"] = {}
    library.scan(include_episodes=True)
    return library.lib["items"]


def test_jellyfin_button_and_no_plex_button_on_jellyfin_titles(client, monkeypatch):
    _scanned(monkeypatch)
    ids = lambda key: {lk["id"]: lk["url"] for lk in client.get("/api/item?key=" + key).json["links"]}  # noqa: E731
    dune, arrival = ids(lkey("jf", J_ONLY)), ids(lkey("px", "1"))
    assert "plex" not in dune and dune["jellyfin"] == "http://192.168.1.6:8096/web/#/details?id=%s&serverId=%s" % (J_ONLY, SRV)
    assert "plex" in arrival and J_ARRIVAL in arrival["jellyfin"]


def test_other_users_never_see_the_servers_address(client, monkeypatch):
    items = _scanned(monkeypatch)
    g = _guest(client)
    page = g.get("/api/item?key=" + lkey("jf", J_ONLY)).json
    assert "192.168.1.6" not in json.dumps(page)
    _scanned(monkeypatch, web="https://jf.example.org")
    page = g.get("/api/item?key=" + lkey("jf", J_ONLY)).json
    assert "https://jf.example.org/web/#/details?id=" + J_ONLY in json.dumps(page) and "192.168.1.6" not in json.dumps(page)
    assert items


def test_cast_of_a_jellyfin_title(client, monkeypatch):
    _scanned(monkeypatch)
    r = client.get("/api/cast?key=" + lkey("jf", J_ONLY)).json
    assert r["cast"][0]["name"] == "Zendaya" and r["directors"] == ["Denis Villeneuve"]
    img = client.get(r["cast"][0]["img"])
    assert img.status_code == 200 and img.data.startswith(b"\xff\xd8")


def test_no_rating_push_on_a_jellyfin_title(client, monkeypatch):
    _scanned(monkeypatch)
    assert client.get("/api/item?key=" + lkey("jf", J_ONLY)).json.get("can_push") is False
    assert client.get("/api/item?key=" + lkey("px", "1")).json.get("can_push") is True


def test_artwork_source_order_with_jellyfin(client, monkeypatch):
    items = _scanned(monkeypatch)
    plex_calls = []
    monkeypatch.setattr(plex, "fetch_image", lambda *a: plex_calls.append(a) or b"plex")
    assert "jellyfin" in client.get("/api/settings").json["images"]["available"]
    r = post(client, "/api/settings/images", {"sources": ["jellyfin", "plex"]})
    assert r.json["ok"]
    images._src["at"] = 0
    images.clean_cache(everything=True)
    f, final = images.get_image(by_id("px", "1"), "poster")          # on both: Jellyfin first, as chosen
    assert final and "-jellyfin-" in f and not plex_calls
    post(client, "/api/settings/images", {"sources": ["plex", "jellyfin"]})
    images._src["at"] = 0
    f, _ = images.get_image(by_id("px", "1"), "poster")
    assert "-jellyfin-" not in f and plex_calls
    f, final = images.get_image(by_id("jf", J_ONLY), "poster")  # only on Jellyfin: Plex has nothing, Jellyfin does
    assert final and "-jellyfin-" in f


# ------------------------------------------------------------------ admin settings: who may call
def test_jellyfin_settings_are_for_admins_only(client, monkeypatch):
    fake_jellyfin(monkeypatch)
    g = _guest(client)
    a = new_client(client)
    for c, code in ((a, 401), (g, 403)):
        assert post(c, "/api/integrations/test", {"service": "jellyfin"}).status_code == code
        assert post(c, "/api/settings/integrations", {"values": {"jellyfin_url": "http://10.0.0.9:8096"}}).status_code == code
        assert c.get("/api/settings").status_code == code
    assert settings.integ("jellyfin_url") == "http://192.168.1.6:8096"


def test_admin_test_and_save(client, monkeypatch):
    fake_jellyfin(monkeypatch)
    r = post(client, "/api/integrations/test", {"service": "jellyfin"}).json
    assert r["ok"] and "Casa" in r["msg"] and "10.10.3" in r["msg"]
    s = client.get("/api/settings").json
    assert s["jellyfin"]["configured"] and KEY not in json.dumps(s)


def test_stored_key_to_a_new_address_needs_the_password(client, monkeypatch):
    fake_jellyfin(monkeypatch)
    r = post(client, "/api/settings/integrations", {"values": {"jellyfin_url": "http://10.0.0.9:8096"}})
    assert r.status_code == 403 and r.json.get("reauth")
    assert settings.integ("jellyfin_url") == "http://192.168.1.6:8096"


def test_the_jellyfin_address_is_the_only_local_one_allowed(client, monkeypatch):
    from reviewarr import netguard, util
    fake_jellyfin(monkeypatch)
    util.forget_origins()
    assert netguard.origin("http://192.168.1.6:8096/x") in util.integration_origins()
    assert netguard.origin("http://192.168.1.6:8097/x") not in util.integration_origins()


def test_the_scan_message_says_what_jellyfin_added(client, monkeypatch):
    _scanned(monkeypatch)
    msg = library.scan_state["msg"]
    assert "Jellyfin: 4 movies and shows, 2 also on another server, 2 only on Jellyfin" in msg, msg
    g = _guest(client)
    assert "Jellyfin" not in g.get("/api/state").json["scan"]["msg"]   # only the total for users who are not admins


def test_a_source_not_set_up_is_skipped_by_the_refresh(client, monkeypatch):
    fake_plex(monkeypatch)
    library.lib["items"] = {}
    library.scan(include_episodes=False)
    post(client, "/api/settings/images", {"sources": ["jellyfin", "plex"]})
    images._src["at"] = 0
    assert "jellyfin" not in client.get("/api/settings").json["images"]["available"]   # 0.8.11: a source not set up is not offered
    monkeypatch.setattr(images.threading, "Thread", lambda target, daemon: type("T", (), {"start": lambda self: None})())
    monkeypatch.setattr(images, "art_job", dict(images.art_job, status="idle"))   # its own copy: the job that never runs is not left "running" for the next tests
    assert images.start_refresh() and images.art_job["source"] == "plex"


def test_saved_jellyfin_settings_survive_a_restart(client, monkeypatch):
    r = post(client, "/api/settings/integrations", {"values": {"jellyfin_url": "http://192.168.1.6:8096"}, "secrets": {"jellyfin_key": KEY}})
    assert r.json["ok"]
    secretbox.clear_cache()
    assert jellyfin.configured() and client.get("/api/settings").json["jellyfin"]["configured"]


# ------------------------------------------------------------------ 0.9.9: a key without administrator rights (issue 5)
def _limited(monkeypatch, views, folders=403, calls=None):
    """The server refuses the list of the libraries; views: what /UserViews answers (a code = that error)."""
    fake_jellyfin(monkeypatch, calls)
    usual = jellyfin._urlopen

    def refuse(req, code):
        raise urllib.error.HTTPError(req.full_url, code, "no", None, None)

    def answer(req, timeout, **kw):
        path = urllib.parse.urlsplit(req.full_url).path
        if path == "/Library/VirtualFolders":
            refuse(req, folders)
        if path == "/UserViews":
            if calls is not None:
                calls.append((req.get_method(), req.full_url, dict(req.header_items()), kw))
            if isinstance(views, int):
                refuse(req, views)
            return Answer(json.dumps(views).encode())
        return usual(req, timeout, **kw)
    monkeypatch.setattr(jellyfin, "_urlopen", answer)


VIEWS = {"Items": [{"Name": "Films", "CollectionType": "movies", "Id": LIB_M}, {"Name": "Series", "CollectionType": "tvshows", "Id": LIB_S},
                   {"Name": "Music", "CollectionType": "music", "Id": "3" * 32}, {"Name": "Bad", "CollectionType": "movies", "Id": "../../etc"}]}


def test_a_key_without_admin_rights_reads_the_views_of_its_user(client, monkeypatch):
    calls = []
    fake_jellyfin(monkeypatch)
    usual = jellyfin.libraries()
    _limited(monkeypatch, VIEWS, calls=calls)
    assert jellyfin.libraries() == usual
    library.lib["items"] = {}
    library.scan(include_episodes=True)
    assert library.scan_state["status"] == "done", library.scan_state
    assert any(i["title"] == "Dune" for i in library.lib["items"].values())
    for method, url, headers, _ in calls:
        assert method == "GET" and KEY not in url and 'Token="%s"' % KEY in headers["Authorization"]
    r = post(client, "/api/integrations/test", {"service": "jellyfin"}).json
    assert r["ok"] and "no administrator rights" in r["msg"]


@pytest.mark.parametrize("views", [403, 401, 404, 400, {"Items": []}, {"Items": "x"}, []])
def test_no_library_at_all_says_why_and_keeps_the_old_ones(client, monkeypatch, views):
    _limited(monkeypatch, views)
    library.lib["items"] = {"keep": {"key": "keep"}}
    library.scan()
    assert library.scan_state["status"] == "error" and "accepted the key" in library.scan_state["msg"]
    assert library.lib["items"] == {"keep": {"key": "keep"}}
    r = post(client, "/api/integrations/test", {"service": "jellyfin"}).json
    assert not r["ok"] and "accepted the key" in r["msg"] and KEY not in r["msg"]


def test_a_wrong_key_or_a_broken_server_never_asks_for_the_views(client, monkeypatch):
    for code in (401, 500):
        calls = []
        _limited(monkeypatch, VIEWS, folders=code, calls=calls)
        with pytest.raises(urllib.error.HTTPError):
            jellyfin.libraries()
        assert not any("/UserViews" in c[1] for c in calls)
    _limited(monkeypatch, 500)   # the views broken: the real reason, not the one about the key
    with pytest.raises(urllib.error.HTTPError):
        jellyfin.libraries()
