"""0.8.13: Silo, through its own API (/api/v2): the library (movies, shows, seasons made from the episodes), artwork,
cast, the "Silo" buttons, Link Silo (account and profile, no key of the user kept, marks read with the admin's key),
the Tracearr plays, and who may call what."""
import base64
import hashlib
import json
import sqlite3
import urllib.error
import urllib.parse

import pytest

from conftest import by_id, lkey, login, new_client, post
from reviewarr import db as dbmod
from reviewarr import images, library, medialinks, secretbox, settings, silo, tracearr
from test_scan import Answer, fake_plex

KEY = "sa_SILOKEY0123456789abcdef"
LIB_M, LIB_S, LIB_MUSIC = "1", "2", "3"
ARRIVAL, HEAT, SOLO, EP1, EP2 = "movie.arrival-2016", "movie.heat-1995", "series.solo", "episode.solo-s1e1", "episode.solo-s1e2"
ACC_A, ACC_B = "11", "12"
PROF_A, PROF_A2, PROF_B = "21", "22", "31"
SESSION = "eyJhbGciOiJIUzI1NiJ9.session-token-anna-0123456789"
OPTS = {}     # personal_keys: Silo lets this account make its own key; logged_out; key_asked
USER_KEY = "sa_userkey0123456789abcdef"
DEVICE = {}   # device code -> {binding, approved: None | (account, name, profile chosen in Silo or "") | "canceled" | "consumed"}
POSTER = "/api/v2/artwork/poster.abcdef12.jpg?exp=1999999999&sig=abc"


def catalog():
    return {
        "movie": [
            {"content_id": ARRIVAL, "type": "movie", "title": "Arrival", "year": 2016, "imdb_id": "tt2543164", "library_ids": [LIB_M],
             "added_at": "2026-11-01T10:00:00.000Z", "versions": [{"file_id": "9", "library_id": LIB_M, "atmos": False, "file_size": 5}]},
            {"content_id": HEAT, "type": "movie", "title": "Heat", "year": 1995, "imdb_id": "tt0113277", "tmdb_id": "949",
             "library_ids": [LIB_M], "added_at": "2026-11-02T10:00:00.000Z", "poster_url": POSTER, "genres": ["Crime"],
             "crew": [{"name": "Michael Mann", "job": "Director"}], "cast": [{"name": "Al Pacino", "character": "Hanna", "order": 0}],
             "versions": [{"file_id": "10", "library_id": LIB_M, "atmos": False, "file_size": 7000}]},
            {"content_id": "../../etc", "type": "movie", "title": "Bad id", "library_ids": [LIB_M], "added_at": "2026-11-02T10:00:00.000Z", "versions": []},
            {"content_id": "movie.song", "type": "movie", "title": "In a music library", "library_ids": [LIB_MUSIC],
             "added_at": "2026-11-02T10:00:00.000Z", "versions": []}],
        "series": [{"content_id": SOLO, "type": "series", "title": "Solo", "library_ids": [LIB_S], "added_at": "2026-11-03T10:00:00.000Z",
                    "poster_url": POSTER, "versions": []}],
        "episode": [
            {"content_id": EP1, "type": "episode", "title": "Pilot", "series_id": SOLO, "series_title": "Solo", "season_number": 1,
             "episode_number": 1, "library_ids": [LIB_S], "added_at": "2026-11-03T10:00:00.000Z", "air_date": "2026-01-05", "versions": []},
            {"content_id": EP2, "type": "episode", "title": "Two", "series_id": SOLO, "series_title": "Solo", "season_number": 1,
             "episode_number": 2, "library_ids": [LIB_S], "added_at": "2026-11-04T10:00:00.000Z", "versions": []}],
    }


def fake_silo(monkeypatch, calls=None, web="", scoped=True):
    s = settings.load_settings()
    s["integrations"].update(silo_url="http://192.168.1.8:8090", silo_web_url=web)
    settings.save_settings(s)
    secretbox.set_secret("silo_key", KEY)
    DEVICE.clear()
    OPTS.clear()
    monkeypatch.setattr(silo, "PER_SECOND", 100000)
    medialinks._starts.clear()   # the limit on sign-ins started is per process: each test starts afresh
    medialinks._silo.clear()
    data = catalog()

    def answer(req, timeout, **kw):
        u = urllib.parse.urlsplit(req.full_url)
        q = urllib.parse.parse_qs(u.query)
        one = {k: v[0] for k, v in q.items()}
        head = dict(req.header_items())
        if calls is not None:
            calls.append((req.get_method(), req.full_url, head, req.data))
        if u.path.startswith("/api/v2/artwork/"):
            assert "Authorization" not in head
            return Answer(b"\xff\xd8\xffjpeg", "image/jpeg")
        assert u.path.startswith("/api/v2/"), u.path
        path = u.path[len("/api/v2"):]
        if path == "/auth/device/start":
            b = json.loads(req.data)
            assert "Authorization" not in head and len(b["binding"]) == 43 and b["client_purpose"] == "device_login"
            n = len(DEVICE) + 1
            DEVICE["dc%d" % n] = {"binding": b["binding"], "approved": None}
            return Answer(json.dumps({"device_code": "dc%d-0123456789" % n, "user_code": "4821-773%d" % n, "match_code": "x",
                                      "verification_uri": "http://192.168.1.8:8090/activate", "verification_uri_complete": "x",
                                      "expires_at": "2026-12-07T20:00:00Z", "expires_in": 900, "interval": 5, "device_name": "Reviewarr",
                                      "device_platform": "Reviewarr", "client_purpose": "device_login", "temporary": False}).encode())
        if path in ("/auth/device/poll", "/auth/device/cancel"):
            b = json.loads(req.data)
            req_ = DEVICE.get(b["device_code"].split("-")[0])
            if req_ is None:
                raise urllib.error.HTTPError(req.full_url, 404, "Not found", {}, None)
            if path.endswith("cancel"):
                req_["approved"] = "canceled"
                return Answer(b'{"status": "canceled"}')
            secret = base64.urlsafe_b64decode(b["binding_secret"] + "=")
            if base64.urlsafe_b64encode(hashlib.sha256(secret).digest()).rstrip(b"=").decode() != req_["binding"]:
                raise urllib.error.HTTPError(req.full_url, 403, "device_binding_mismatch", {}, None)
            acc = req_["approved"]
            if acc in (None, "canceled", "denied"):
                return Answer(json.dumps({"status": acc or "pending", "poll_after": 5, "opened": False, "profile_id": "", "profile_token": "", "temporary": False}).encode())
            req_["approved"] = "consumed"
            return Answer(json.dumps({"status": "approved", "poll_after": 0, "opened": True, "profile_id": acc[2], "profile_token": "", "temporary": False,
                                      "tokens": {"access_token": SESSION, "refresh_token": "r" * 40, "expires_in": 900,
                                                 "user": {"id": acc[0], "username": acc[1], "role": "user"}}}).encode())
        if path == "/auth/logout":
            assert head["Authorization"] == "Bearer " + SESSION
            OPTS["logged_out"] = True
            return Answer(b"{}")
        if path == "/api-keys/scopes":   # 0.8.13: the scopes a personal key may have on this Silo
            assert head["Authorization"] == "Bearer " + SESSION and not OPTS.get("logged_out")
            names = ["watch:read", "catalog:read"] + OPTS.get("extra_scopes", [])
            return Answer(json.dumps({"available": True, "user_keys_enabled": True, "max_user_keys": 5,
                                      "scopes": [{"name": n, "description": n, "audience": "user"} for n in names]
                                      + [{"name": "admin:monitor:read", "description": "x", "audience": "admin"}]}).encode())
        if path.startswith("/ratings/"):   # 0.8.13: the profile's rating, with its own key
            assert req.get_method() == "PUT" and head["Authorization"] == "Bearer " + USER_KEY
            OPTS["rated"] = (urllib.parse.unquote(path[len("/ratings/"):]), head.get("X-profile-id"), json.loads(req.data))
            if not set(silo.RATING_SCOPES) & set((OPTS.get("key_asked") or ("", {}))[1].get("scopes", [])):
                raise urllib.error.HTTPError(req.full_url, 403, "permission_denied", {}, None)
            return Answer(b"")
        if path == "/api-keys":
            assert head["Authorization"] == "Bearer " + SESSION and not OPTS.get("logged_out"), "made with the live session"
            body = json.loads(req.data)
            OPTS["key_asked"] = (head.get("X-profile-id"), body)
            if not OPTS.get("personal_keys"):
                raise urllib.error.HTTPError(req.full_url, 403, "permission_denied", {}, None)
            return Answer(json.dumps({"id": "77", "user_id": ACC_A, "label": body["label"], "key": USER_KEY, "rate_tier": "standard",
                                      "scopes": body["scopes"], "profile_id": body["profile_id"], "created_at": "2026-12-07T10:00:00Z"}).encode())
        if path == "/progress":
            assert head["Authorization"] == "Bearer " + USER_KEY and one["status"] == "completed"
            body = {"items": [{"media_item_id": ARRIVAL, "completed": True, "position_seconds": 0, "duration_seconds": 1,
                               "updated_at": "2025-03-01T20:00:00.000Z"},   # imported from Plex: never played on Silo
                              {"media_item_id": EP2, "completed": True, "position_seconds": 0, "duration_seconds": 1,
                               "updated_at": "2025-03-02T20:00:00.000Z"}], "page": {"has_more": False}}
            return Answer(json.dumps(body).encode())
        assert head["Authorization"] == "Bearer " + KEY, "the admin's key in the Authorization header"
        if path == "/admin/catalog/capabilities":
            body = {"ok": True}
        elif path == "/admin/system/build":
            if scoped:
                raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, None)
            body = {"display": "3339 · 77cc29e2", "revision": "77cc29e2", "dirty": False, "build_number": 3339, "available": True}
        elif path == "/user/libraries":
            if q:   # Silo answers this list in one go and refuses paging parameters
                raise urllib.error.HTTPError(req.full_url, 422, "validation_failed", {}, None)
            body = {"items": [{"id": LIB_M, "name": "Film", "type": "movie"}, {"id": LIB_S, "name": "Serie", "type": "series"},
                              {"id": LIB_MUSIC, "name": "Musica", "type": "music"}]}
        elif path == "/admin/catalog/items":
            if "content_ids" in q:
                got = [x for t in data.values() for x in t if x["content_id"] in q["content_ids"]]
            else:
                got = data[one["type"]]
            start = int(one.get("cursor") or 0)
            size = int(one["limit"])
            more = start + size < len(got)
            body = {"items": got[start:start + size], "page": {"has_more": more, "next_cursor": str(start + size) if more else ""}}
        elif path.startswith("/admin/users/") and path.endswith("/profiles") and q:
            raise urllib.error.HTTPError(req.full_url, 422, "validation_failed", {}, None)
        elif path == "/admin/users/%s/profiles" % ACC_A:
            body = {"items": [{"id": PROF_A2, "name": "Kids", "is_primary": False}, {"id": PROF_A, "name": "Anna", "is_primary": True}]}
        elif path == "/admin/users/%s/profiles" % ACC_B:
            body = {"items": [{"id": PROF_B, "name": "Bruno", "is_primary": True}]}
        elif path == "/admin/playback-history":
            assert one["completed"] == "true"
            got = [{"media_item_id": HEAT, "ended_at": "2026-11-05T21:00:00.000Z", "started_at": "2026-11-05T19:00:00.000Z"},
                   {"media_item_id": EP1, "ended_at": "2026-11-06T21:00:00.000Z"}] \
                if (one["user_id"], one["profile_id"]) == (ACC_A, PROF_A) else []
            body = {"items": got, "page": {"has_more": False}}
        elif path.endswith("/catalog") and path.startswith("/admin/users/"):
            if scoped:
                raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, None)
            got = [{"content_id": ARRIVAL, "type": "movie", "user_state": {"played": True}, "progress_updated_at": "2026-11-07T10:00:00.000Z"}] \
                if one["type"] == "movie" and path == "/admin/users/%s/profiles/%s/catalog" % (ACC_A, PROF_A) else []
            body = {"items": got, "page": {"has_more": False}}
        else:
            raise AssertionError(req.full_url)
        return Answer(json.dumps(body).encode())
    monkeypatch.setattr(silo, "_urlopen", answer)


def _guest(client, name="guest", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


def _scanned(monkeypatch, calls=None, web="", scoped=True):
    fake_plex(monkeypatch)
    fake_silo(monkeypatch, calls, web, scoped)
    library.lib["items"] = {}
    library.scan(include_episodes=True)
    assert library.scan_state["status"] == "done", library.scan_state
    return library.lib["items"]


# ------------------------------------------------------------------ the client
def test_every_request_carries_the_key_in_the_header_only(client, monkeypatch):
    calls = []
    _scanned(monkeypatch, calls)
    assert calls
    for method, url, head, _ in calls:
        assert url.startswith("http://192.168.1.8:8090/api/v2/") and KEY not in url and method == "GET"
        assert head["Authorization"] == "Bearer " + KEY


def test_ids_are_checked_before_a_path():
    assert silo.clean_id(HEAT) == HEAT and silo.clean_id(SOLO + "~s1") == SOLO + "~s1"
    for bad in ("../../etc", "a/b", "..", "a..b", "", None, 5, "a" * 200, "x?y=1", "x y"):
        assert silo.clean_id(bad) == "", bad
    with pytest.raises(ValueError):
        silo.SERVER.fetch_image("../x", "poster", 10, 10)
    with pytest.raises(ValueError):
        silo.SERVER.cast_of("a/b")
    with pytest.raises(ValueError):
        silo.SERVER.watched("1/2", "3")
    with pytest.raises(ValueError):
        silo.SERVER.profiles("../users")
    assert silo.id_of("si_" + HEAT) == HEAT and silo.id_of("em2001") == "" and silo.id_of("si_../x") == ""
    assert silo.season_of(SOLO + "/season/2") == SOLO + "~s2" and silo.season_of("../x/season/2") == ""


def test_lists_silo_answers_in_one_go_get_no_paging_parameters(client, monkeypatch):
    calls = []
    fake_silo(monkeypatch, calls)
    assert [lb["title"] for lb in silo.SERVER.libraries()] == ["Film", "Serie"]
    assert [p["name"] for p in silo.SERVER.profiles(ACC_A)] == ["Anna", "Kids"]   # the primary one first
    for _, url, _, _ in calls:
        assert "?" not in url


def test_not_configured_makes_no_request(client, monkeypatch):
    monkeypatch.setattr(silo, "_urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no request")))
    fake_plex(monkeypatch)
    library.lib["items"] = {}
    library.scan(include_episodes=False)
    assert library.scan_state["status"] == "done" and not silo.configured()


def test_a_poster_address_from_silo_must_be_its_own_api(client, monkeypatch):
    fake_silo(monkeypatch)
    for bad in ("http://169.254.169.254/latest", "//evil.example/x.jpg", "/api/v2/../admin", "/elsewhere/x.jpg"):
        monkeypatch.setattr(silo.SERVER, "_catalog_item", lambda cid, people=False, b=bad: {"content_id": HEAT, "poster_url": b})
        with pytest.raises(LookupError):
            silo.SERVER.fetch_image(HEAT, "poster", 10, 10)


# ------------------------------------------------------------------ the library
def test_titles_join_the_plex_ones_and_seasons_come_from_episodes(client, monkeypatch):
    items = _scanned(monkeypatch)
    assert lkey("si", ARRIVAL) == lkey("px", "1") and by_id("px", "1")["si"] == ARRIVAL and by_id("px", "1")["source"] == "plex"
    heat = by_id("si", HEAT)
    assert heat["source"] == "silo" and heat["ref"] == "tt0113277" and heat["directors"] == ["Michael Mann"] and heat["section"] == "Film"
    solo = by_id("si", SOLO)
    assert solo["ref"] == "tv-si" + SOLO and solo["eps_total"] == 2 and solo["seasons_n"] == 1
    s1 = items[lkey("si", SOLO) + "~s1"]
    assert s1["level"] == "season" and s1["show_key"] == lkey("si", SOLO) and s1["eps_total"] == 2 and s1["title"] == "Season 1"
    assert by_id("si", EP1)["season_key"] == lkey("si", SOLO) + "~s1" and by_id("si", EP1)["episode"] == 1
    assert not any("etc" in k or "song" in k for k in items)
    assert "Silo: 3 movies and shows, 1 also on another server, 2 only on Silo" in library.scan_state["msg"]


def test_a_failing_silo_fails_the_scan_cleanly(client, monkeypatch):
    fake_plex(monkeypatch)
    fake_silo(monkeypatch)
    library.lib["items"] = {"keep": {"key": "keep"}}
    monkeypatch.setattr(silo, "_urlopen", lambda *a, **k: (_ for _ in ()).throw(ConnectionError("Bearer %s refused" % KEY)))
    library.scan()
    assert library.scan_state["status"] == "error" and KEY not in library.scan_state["msg"]
    assert library.lib["items"] == {"keep": {"key": "keep"}}


def test_open_in_silo_and_no_address_for_users(client, monkeypatch):
    _scanned(monkeypatch)
    ids = lambda c, key: {lk["id"]: lk["url"] for lk in c.get("/api/item?key=" + key).json["links"]}  # noqa: E731
    assert ids(client, lkey("si", HEAT))["silo"] == "http://192.168.1.8:8090/item/" + HEAT
    assert ids(client, lkey("si", SOLO) + "~s1")["silo"] == "http://192.168.1.8:8090/item/" + SOLO
    assert "plex" in ids(client, lkey("px", "1")) and ARRIVAL in ids(client, lkey("px", "1"))["silo"]
    g = _guest(client)
    assert "192.168.1.8" not in json.dumps(g.get("/api/item?key=" + lkey("si", HEAT)).json)
    _scanned(monkeypatch, web="https://silo.example.org")
    assert ids(g, lkey("si", HEAT))["silo"] == "https://silo.example.org/item/" + HEAT
    secretbox.set_secret("silo_key", "")
    assert "silo" not in ids(g, lkey("si", HEAT))


def test_cast_and_artwork_of_a_silo_title(client, monkeypatch):
    calls = []
    items = _scanned(monkeypatch, calls)
    r = client.get("/api/cast?key=" + lkey("si", HEAT)).json
    assert r["cast"][0]["name"] == "Al Pacino" and r["cast"][0]["role"] == "Hanna"
    assert post(client, "/api/settings/images", {"sources": ["silo", "plex"]}).json["ok"]
    images._src["at"] = 0
    images.clean_cache(everything=True)
    f, final = images.get_image(by_id("si", HEAT), "poster")
    assert final and "-silo-" in f
    art = [c for c in calls if "/api/v2/artwork/" in c[1]]
    assert art and art[-1][1] == "http://192.168.1.8:8090" + POSTER


# ------------------------------------------------------------------ admin settings: who may call
def test_silo_settings_are_for_admins_only(client, monkeypatch):
    fake_silo(monkeypatch)
    g = _guest(client)
    a = new_client(client)
    for c, code in ((a, 401), (g, 403)):
        assert post(c, "/api/integrations/test", {"service": "silo"}).status_code == code
        assert post(c, "/api/settings/integrations", {"values": {"silo_url": "http://10.0.0.9:8090"}}).status_code == code
    assert settings.integ("silo_url") == "http://192.168.1.8:8090"


def test_admin_test_with_a_scoped_and_a_full_key(client, monkeypatch):
    fake_silo(monkeypatch)
    r = post(client, "/api/integrations/test", {"service": "silo"}).json
    assert r["ok"] and r["msg"] == "Connected to Silo."
    fake_silo(monkeypatch, scoped=False)
    assert "3339 · 77cc29e2" in post(client, "/api/integrations/test", {"service": "silo"}).json["msg"]
    s = client.get("/api/settings").json
    assert s["silo"]["configured"] and KEY not in json.dumps(s)
    r = post(client, "/api/settings/integrations", {"values": {"silo_url": "http://10.0.0.9:8090"}})
    assert r.status_code == 403 and r.json.get("reauth")


def test_the_silo_address_is_an_allowed_local_origin(client, monkeypatch):
    from reviewarr import netguard, util
    fake_silo(monkeypatch)
    util.forget_origins()
    assert netguard.origin("http://192.168.1.8:8090/x") in util.integration_origins()
    assert netguard.origin("http://192.168.1.8:8091/x") not in util.integration_origins()


# ------------------------------------------------------------------ Link Silo (a code approved in Silo)
def _approve(account, name, profile=""):
    """What the user does in Silo: approve the latest code, signed in as that account."""
    code = sorted(DEVICE)[-1]
    DEVICE[code]["approved"] = (account, name, profile)


def _link(c, account=ACC_A, name="anna", profile="", pick=None):
    r = post(c, "/api/me/media/silo/start", {}).json
    assert r["ok"] and r["code"].startswith("4821-")
    assert post(c, "/api/me/media/silo/check", {}).json["waiting"]
    _approve(account, name, profile)
    r = post(c, "/api/me/media/silo/check", {})
    if pick is not None and r.json.get("profiles"):
        r = post(c, "/api/me/media/silo/profile", {"profile": pick})
    return r


def test_link_silo_who_may_call(client, monkeypatch):
    _scanned(monkeypatch)
    o = new_client(client)
    for path in ("start", "check", "profile", "cancel"):
        assert post(o, "/api/me/media/silo/" + path, {"profile": PROF_A}).status_code == 401
    g = _guest(client)
    r = _link(g, pick=PROF_A)
    assert r.json["ok"] and r.json["account"] == "anna · Anna"
    h = _guest(client, "other")
    r = _link(h, pick=PROF_A)   # someone else's profile
    assert r.status_code == 400 and "another user" in r.json["msg"]
    assert _link(h, pick=PROF_A2).json["ok"]   # another profile of the same account
    assert medialinks.links_of("guest")[0]["account_id"] == ACC_A + "/" + PROF_A
    assert medialinks.links_of("other")[0]["account_id"] == ACC_A + "/" + PROF_A2
    assert post(h, "/api/users/media/unlink", {"username": "guest", "server": "silo", "password": "Passw0rd!x"}).status_code == 403


def test_a_profile_chosen_in_silo_or_a_single_one_links_at_once(client, monkeypatch):
    _scanned(monkeypatch)
    g = _guest(client)
    assert _link(g, profile=PROF_A2).json["account"] == "anna · Kids"   # Silo said which profile approved it
    h = _guest(client, "bruno")
    assert _link(h, ACC_B, "bruno").json["account"] == "bruno"         # one profile only: no question


def test_the_code_belongs_to_its_session_and_cannot_be_collected_by_others(client, monkeypatch):
    _scanned(monkeypatch)
    g = _guest(client)
    assert post(g, "/api/me/media/silo/start", {}).json["ok"]
    g2 = new_client(client)
    login(g2, "guest", "Passw0rd!x")   # the same user, another sign-in
    r = post(g2, "/api/me/media/silo/check", {})
    assert r.status_code == 400 and "another session" in r.json["msg"]
    secret = medialinks._silo["guest"]["secret"]
    with pytest.raises(urllib.error.HTTPError):   # the code alone is not enough: Silo wants the secret of its binding
        silo.SERVER.device_poll(medialinks._silo["guest"]["code"], "A" * 43, "reviewarr")
    assert secret not in json.dumps(post(g, "/api/me/media/silo/check", {}).json)
    assert post(g2, "/api/me/media/silo/profile", {"profile": PROF_A}).status_code == 400


def test_link_keeps_nothing_of_the_user_and_reads_the_marks(client, monkeypatch):
    calls = []
    _scanned(monkeypatch, calls)
    medialinks._last.clear()
    g = _guest(client)
    assert _link(g, pick=PROF_A).json == {"ok": True, "account": "anna · Anna"}
    assert any(c[1].endswith("/api/v2/auth/logout") and c[2]["Authorization"] == "Bearer " + SESSION for c in calls)
    with sqlite3.connect(dbmod.DB_PATH) as c:
        dump = "\n".join(c.iterdump())
    assert SESSION not in dump and "r" * 40 not in dump
    page = g.get("/api/me/media").json
    assert page["main"] == "silo" and "silo" in page["can_link"] and "192.168.1.8" not in json.dumps(page)
    assert g.get("/api/item?key=" + lkey("si", HEAT)).json["status"] == "watched"   # a play Anna finished
    assert g.get("/api/item?key=" + lkey("px", "1")).json["status"] == "unwatched"          # Arrival: no play with a scoped key


def test_the_approval_page_link_follows_the_buttons_address(client, monkeypatch):
    _scanned(monkeypatch)
    assert post(client, "/api/me/media/silo/start", {}).json["url"] == "http://192.168.1.8:8090/activate?code=48217731"
    g = _guest(client)
    assert post(g, "/api/me/media/silo/start", {}).json["url"] == ""   # a user never learns the internal address
    s = settings.load_settings()
    s["integrations"]["silo_web_url"] = "https://silo.example.org"
    settings.save_settings(s)
    assert post(g, "/api/me/media/silo/start", {}).json["url"].startswith("https://silo.example.org/activate?code=")


def test_a_refused_or_cancelled_code_links_nothing(client, monkeypatch):
    _scanned(monkeypatch)
    g = _guest(client)
    post(g, "/api/me/media/silo/start", {})
    DEVICE[sorted(DEVICE)[-1]]["approved"] = "denied"
    r = post(g, "/api/me/media/silo/check", {})
    assert r.status_code == 400 and "refused" in r.json["msg"]
    post(g, "/api/me/media/silo/start", {})
    assert post(g, "/api/me/media/silo/cancel", {}).json["ok"]
    assert DEVICE[sorted(DEVICE)[-1]]["approved"] == "canceled"
    assert post(g, "/api/me/media/silo/check", {}).status_code == 400
    assert not medialinks.links_of("guest")


def test_starting_codes_is_limited(client, monkeypatch):
    _scanned(monkeypatch)
    g = _guest(client)
    for _ in range(5):
        assert post(g, "/api/me/media/silo/start", {}).json["ok"]
    r = post(g, "/api/me/media/silo/start", {})
    assert r.status_code == 400 and "Too many" in r.json["msg"]


def test_a_personal_read_key_gives_every_mark_imported_ones_too(client, monkeypatch):
    _scanned(monkeypatch)
    OPTS["personal_keys"] = True
    g = _guest(client)
    assert _link(g, pick=PROF_A).json["ok"]
    acting, body = OPTS["key_asked"]
    assert acting == PROF_A and body["scopes"] == ["watch:read"] and body["profile_id"] == PROF_A   # read only, bound to the profile
    assert OPTS["logged_out"]   # the session ends right after the key is made
    with sqlite3.connect(dbmod.DB_PATH) as c:
        dump = "\n".join(c.iterdump())
    assert USER_KEY not in dump and SESSION not in dump   # the key is kept encrypted, the session not at all
    assert medialinks.get_secret("link:silo:guest") == USER_KEY
    assert g.get("/api/item?key=" + lkey("px", "1")).json["status"] == "watched"   # Arrival: marked on Silo by the Plex import
    assert g.get("/api/me/media").json["links"][0]["full"] is True


def test_without_personal_keys_the_finished_plays_still_count(client, monkeypatch):
    _scanned(monkeypatch)
    g = _guest(client)
    assert _link(g, pick=PROF_A).json["ok"] and OPTS["logged_out"]
    assert medialinks.get_secret("link:silo:guest") == "profile:" + PROF_A
    assert g.get("/api/me/media").json["links"][0]["full"] is False
    assert g.get("/api/item?key=" + lkey("si", HEAT)).json["status"] == "watched"


def test_a_full_key_adds_the_profiles_own_marks(client, monkeypatch):
    _scanned(monkeypatch, scoped=False)
    g = _guest(client)
    _link(g, pick=PROF_A)
    assert g.get("/api/item?key=" + lkey("px", "1")).json["status"] == "watched"            # marked watched in Silo by hand


def test_the_password_way_is_gone(client, monkeypatch):
    _scanned(monkeypatch)
    g = _guest(client)
    assert post(g, "/api/me/media/silo", {"username": "anna", "password": "x"}).status_code in (404, 405)


def test_unlink_removes_the_link_and_its_marks(client, monkeypatch):
    calls = []
    _scanned(monkeypatch, calls)
    g = _guest(client)
    _link(g, pick=PROF_A)
    n = len(calls)
    assert post(g, "/api/me/media/unlink", {"server": "silo"}).json["ok"]
    assert not any("/auth/" in c[1] for c in calls[n:])   # no session of the user was kept
    assert not medialinks.links_of("guest") and not medialinks.get_secret("link:silo:guest")
    with sqlite3.connect(dbmod.DB_PATH) as c:
        assert not c.execute("SELECT COUNT(*) FROM media_watched WHERE owner = 'guest'").fetchone()[0]


# ------------------------------------------------------------------ Tracearr
def test_tracearr_silo_plays_get_the_library_keys(client, monkeypatch):
    _scanned(monkeypatch)
    m = tracearr._key_maps()
    assert tracearr.keys_for("silo", ARRIVAL, m) == lkey("px", "1")          # on Plex too: the same title
    assert tracearr.keys_for("silo", HEAT, m) == lkey("si", HEAT)                 # only on Silo
    assert tracearr.keys_for("silo", SOLO + "/season/1", m) == lkey("si", SOLO) + "~s1"
    assert tracearr.keys_for("silo", "../x", m) == ""


def test_artwork_sources_offer_silo_only_when_set_up(client, monkeypatch):
    fake_plex(monkeypatch)
    assert "silo" not in client.get("/api/settings").json["images"]["available"]
    fake_silo(monkeypatch)
    assert "silo" in client.get("/api/settings").json["images"]["available"]


# ------------------------------------------------------------------ 0.8.13 phase 3: your rating on Silo
def _review(c, key, rating, push=True):
    from conftest import post as _post
    item = c.get("/api/item?key=" + key).json
    return _post(c, "/api/reviews", {"ref": item["ref"], "key": key, "title": "", "body": "Good.", "rating": rating, "push_rating": push})


def test_a_review_rating_goes_to_silo_when_silo_offers_the_scope(client, monkeypatch):
    _scanned(monkeypatch)
    OPTS["personal_keys"] = True
    OPTS["extra_scopes"] = ["ratings:write", "library:delete"]
    g = _guest(client)
    assert _link(g, pick=PROF_A).json["ok"]
    assert OPTS["key_asked"][1]["scopes"] == ["watch:read", "ratings:write"]       # only what it needs, never more
    heat = lkey("si", HEAT)
    assert g.get("/api/item?key=" + heat).json["can_push"] is True
    r = _review(g, heat, 7.5)
    assert r.json["ok"] and r.json["pushed"] and "Silo" in r.json["push_msg"]
    assert OPTS["rated"] == (HEAT, PROF_A, {"rating": 8})
    assert g.get("/api/me/media").json["can_push"] is True


def test_without_the_scope_silo_says_no_and_the_review_is_saved(client, monkeypatch):
    _scanned(monkeypatch)
    OPTS["personal_keys"] = True
    g = _guest(client)
    assert _link(g, pick=PROF_A).json["ok"]
    assert OPTS["key_asked"][1]["scopes"] == ["watch:read"]
    r = _review(g, lkey("si", HEAT), 6)
    assert r.json["ok"] and not r.json["pushed"] and "link Silo again" in r.json["push_msg"]
    assert USER_KEY not in r.get_data(as_text=True)


def test_a_key_with_more_than_asked_is_refused(client, monkeypatch):
    fake_silo(monkeypatch)
    real = silo.SERVER.request
    monkeypatch.setattr(silo.SERVER, "request", lambda path, *a, **k: {"key": USER_KEY, "scopes": ["watch:read", "admin:all"]}
                        if path == "/api-keys" else real(path, *a, **k))
    with pytest.raises(ValueError):
        silo.SERVER.personal_key(SESSION, PROF_A, PROF_A, "x", "d" * 32, rate="ratings:write")
    with pytest.raises(ValueError):
        silo.SERVER.set_rating(USER_KEY, PROF_A, "../../etc", 5)


def test_watch_write_is_the_scope_silo_3339_offers(client, monkeypatch):
    """A real Silo: watch:write marks watched, syncs progress and edits ratings and the watchlist."""
    _scanned(monkeypatch)
    OPTS["personal_keys"] = True
    OPTS["extra_scopes"] = ["watch:write"]
    g = _guest(client)
    assert _link(g, pick=PROF_A).json["ok"]
    assert OPTS["key_asked"][1]["scopes"] == ["watch:read", "watch:write"]
    assert _review(g, lkey("si", HEAT), 9).json["pushed"] and OPTS["rated"][2] == {"rating": 9}
