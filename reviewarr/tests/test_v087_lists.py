"""0.8.7 Requests from lists: MDBList, TMDB lists, AniList Planning, MyAnimeList Plan to Watch. Every user with the
"lists" permission links their own (step 3); the first look takes a picture, later looks turn new titles
into requests. An admin's list adds straight to Radarr / Sonarr. Admins suspend a user's list, never edit it."""
import pytest

from conftest import post
from test_v086_external import _guest, world  # noqa: F401  (the fixture: TMDB / MAL answers)
from test_v087_requests import arrs  # noqa: F401
from reviewarr import mal, mdblist, notify, reqlists, reqs, tmdb


def _allow(client, **kw):
    d = dict(reqs.DEFAULT_PERMS, lists=True)
    d.update(kw)
    assert post(client, "/api/users/discover", {"username": "", "defaults": d, "quality": {"show": {"profile": 4, "root": "/media"}}}).json["ok"]


@pytest.mark.parametrize("provider,text,ref", [
    ("mdblist", "https://mdblist.com/lists/linaspurinis/top-watched-movies-of-the-week", "linaspurinis/top-watched-movies-of-the-week"),
    ("mdblist", "marco/best-of-2026", "marco/best-of-2026"),
    ("tmdb", "https://www.themoviedb.org/list/8291044-my-list", "8291044"), ("tmdb", "8291044", "8291044"),
    ("trakt", "https://trakt.tv/users/sean/lists/star-wars-in-machete-order?sort=rank,asc", "sean/star-wars-in-machete-order"),
    ("trakt", "https://app.trakt.tv/users/marco.r/watchlist", "marco.r/watchlist"), ("trakt", "sean/best-2026", "sean/best-2026"),
    ("anilist", "https://anilist.co/user/marco_al/animelist", "marco_al"), ("mal", "https://myanimelist.net/animelist/marco-92", "marco-92")])
def test_list_links_are_read_into_ids(provider, text, ref):
    assert reqlists.parse_ref(provider, text) == ref


@pytest.mark.parametrize("provider,text", [
    ("mdblist", "https://evil.example/lists/a/b"), ("mdblist", "a/b/../../x"), ("tmdb", "http://169.254.169.254/list/1"), ("tmdb", "12345678901"),
    ("anilist", "https://anilist.co.evil.example/user/x"), ("trakt", "https://trakt.tv.evil.example/users/a/lists/b"),
    ("trakt", "../watchlist"), ("trakt", "https://trakt.tv/users/../lists/x"), ("trakt", "a/b/c"), ("mal", "../../etc"), ("mdblist", ""), ("nope", "x")])
def test_other_addresses_are_refused(provider, text):
    assert reqlists.parse_ref(provider, text) is None


def _tmdb_list(monkeypatch):
    monkeypatch.setattr(tmdb, "key", lambda: "k" * 32)
    real = tmdb.tmdb_get
    monkeypatch.setattr(tmdb, "tmdb_get", lambda path, **k: {"items": [{"media_type": "movie", "id": 700}, {"media_type": "person", "id": 1}],
                                                              "total_pages": 1} if path == "/list/77" else real(path, **k))


def test_a_user_links_their_own_list_first_look_is_a_picture(client, world, arrs, monkeypatch):
    _allow(client)
    g = _guest(client)
    _tmdb_list(monkeypatch)
    j = g.get("/api/requests/lists").json
    assert j["may"] is True and j["admin"] is False and j["lists"] == [] and "defaults" not in j
    r = post(g, "/api/requests/lists", {"provider": "tmdb", "ref": "https://www.themoviedb.org/list/77", "opts": {"search": False}}).json
    assert r["ok"] and r["lists"][0]["ready"] is False and "direct" not in r["lists"][0]
    row = reqlists.lists_of("guest")[0]
    assert row["opts"] == {}                                    # a user's list takes no Radarr options
    assert reqlists.run(row) == 0 and reqlists.lists_of("guest")[0]["seen"] == ["movie:700"]   # only the picture
    monkeypatch.setattr(reqlists, "read", lambda provider, ref: [("movie", 700), ("show", 500)])
    assert post(g, "/api/requests/lists/%d/run" % row["id"], {}).json["made"] == 1    # Night Shift is new
    mine = g.get("/api/requests").json["items"]
    assert [m["title"] for m in mine] == ["Night Shift"] and mine[0]["source"] == "TMDB list 77" and not arrs
    assert reqlists.run(reqlists.lists_of("guest")[0]) == 0    # already seen
    assert post(g, "/api/requests/lists", {"provider": "tmdb", "ref": "77"}).status_code == 400   # twice
    assert post(g, "/api/requests/lists", {"provider": "mdblist", "ref": "a/b"}).status_code == 400  # no MDBList key
    c = g.get("/api/requests/counts").json
    assert c["badge"] == c["active"] == 1 and c["pending"] == 0


def test_no_lists_without_the_permission_or_when_paused(client, world, arrs, monkeypatch):
    _allow(client)
    g = _guest(client)
    _tmdb_list(monkeypatch)
    rid = post(g, "/api/requests/lists", {"provider": "tmdb", "ref": "77"}).json["id"]
    _allow(client, lists=False)
    assert g.get("/api/requests/lists").json["may"] is False
    assert post(g, "/api/requests/lists", {"provider": "tmdb", "ref": "78"}).status_code == 403
    assert post(g, "/api/requests/lists/%d/run" % rid, {}).status_code == 403
    assert post(g, "/api/requests/lists/%d/edit" % rid, {"ref": "79"}).status_code == 403
    monkeypatch.setattr(reqlists, "read", lambda provider, ref: [("show", 500)])
    reqlists._save(rid, [], new=0)
    assert reqlists.run(reqlists.lists_of("guest")[0]) == 0 and reqlists.lists_of("guest")[0]["last_error"] == "Not allowed for this user"
    _allow(client)
    post(client, "/api/users/discover", {"username": "guest", "paused": 7})
    assert reqlists.run(reqlists.lists_of("guest")[0]) == 0 and reqlists.lists_of("guest")[0]["seen"] == []   # waits for the resume
    _allow(client, lists=False)
    assert post(g, "/api/requests/lists/%d/delete" % rid, {}).json["ok"]   # removing always works


def test_an_admin_list_adds_straight_to_radarr_and_sonarr(client, world, arrs, monkeypatch):
    _tmdb_list(monkeypatch)
    j = client.get("/api/requests/lists").json
    assert j["may"] and j["admin"] and set(j["defaults"]) == {"movie", "show", "anime"}
    opts = {"movie": {"profile": 5, "root": "/media"}, "show": {"profile": 4, "root": "/media"}, "search": False}
    r = post(client, "/api/requests/lists", {"provider": "tmdb", "ref": "77", "opts": opts}).json
    assert r["ok"] and r["lists"][0]["direct"] is True and r["lists"][0]["opts"]["movie"] == {"profile": 5, "root": "/media"}
    rid = r["id"]
    reqlists.run(reqlists.get(rid))                           # the picture
    calls = []
    monkeypatch.setattr(reqlists, "read", lambda provider, ref: [("movie", 700), ("show", 500), ("movie", 701)])
    from reviewarr import arr
    real_add = arr.sonarr_add
    monkeypatch.setattr(arr, "sonarr_add", lambda tvdb, prof, root, search, anime=False, seasons=None: calls.append(("sonarr", tvdb, prof, search)) or real_add(tvdb, prof, root, search, anime, seasons))
    made = reqlists.run(reqlists.get(rid))
    assert made >= 1 and ("sonarr", 8500, 4, False) in calls and any(a[0] == "sonarr" for a in arrs)
    assert client.get("/api/requests").json["items"] == []    # no request: added straight away
    assert post(client, "/api/requests/lists/%d/edit" % rid, {"opts": dict(opts, search=True)}).json["changed"] is True
    assert reqlists.get(rid)["opts"]["search"] is True
    assert post(client, "/api/requests/lists/%d/edit" % rid, {"opts": dict(opts, search=True)}).json["changed"] is False


def test_own_lists_only(client, world, arrs, monkeypatch):
    _allow(client)
    g = _guest(client)
    _tmdb_list(monkeypatch)
    from test_v087_requests import _second
    f = _second(client)
    rid = post(g, "/api/requests/lists", {"provider": "tmdb", "ref": "77"}).json["id"]
    for path in ("edit", "delete", "run", "reply"):            # another user's id: as if it did not exist
        assert post(f, "/api/requests/lists/%d/%s" % (rid, path), {"ref": "78", "text": "x"}).status_code == 404
        assert post(client, "/api/requests/lists/%d/%s" % (rid, path), {"ref": "78", "text": "x"}).status_code == 404   # the admin too
    assert f.get("/api/requests/lists").json["lists"] == []
    assert reqlists.get(rid)["ref"] == "77"
    assert post(g, "/api/users/discover/lists/suspend", {"id": rid}).status_code == 403
    own = post(client, "/api/requests/lists", {"provider": "tmdb", "ref": "77"}).json["id"]
    assert post(client, "/api/users/discover/lists/suspend", {"id": own}).status_code == 404   # an admin's own list
    a = client.application.test_client()
    csrf = a.get("/api/auth/status").json["csrf"]
    assert a.get("/api/requests/lists").status_code == 401
    for path in ("/api/requests/lists", "/api/requests/lists/%d/edit" % rid, "/api/requests/lists/%d/delete" % rid,
                 "/api/requests/lists/%d/run" % rid, "/api/requests/lists/%d/reply" % rid, "/api/users/discover/lists/suspend"):
        assert a.post(path, json={"id": rid}, headers={"X-CSRF-Token": csrf}).status_code == 401
    assert reqlists.get(rid) is not None


def test_suspend_reply_edit_and_resume(client, world, arrs, monkeypatch):
    _allow(client)
    g = _guest(client)
    _tmdb_list(monkeypatch)
    rid = post(g, "/api/requests/lists", {"provider": "tmdb", "ref": "77"}).json["id"]
    reqlists.run(reqlists.get(rid))
    assert post(g, "/api/requests/lists/%d/reply" % rid, {"text": "hi"}).status_code == 400   # not suspended
    r = post(client, "/api/users/discover/lists/suspend", {"id": rid, "reason": "  too   many <b>titles</b> "}).json
    assert r["ok"] and r["list"]["suspended"] and r["list"]["reason"] == "too many <b>titles</b>" and r["list"]["suspended_by"] == "owner"
    assert notify.notices("guest")[0][0]["title"].startswith("owner suspended your list")
    monkeypatch.setattr(reqlists, "read", lambda provider, ref: [("show", 500)])
    assert reqlists.run(reqlists.get(rid)) == 0 and reqlists.get(rid)["last_error"] == "Suspended by owner"
    assert post(g, "/api/requests/lists/%d/run" % rid, {}).json["made"] == 0
    before = len(notify.notices("owner")[0])
    assert post(g, "/api/requests/lists/%d/edit" % rid, {"ref": "77"}).json["changed"] is False   # the same: nobody is told
    assert len(notify.notices("owner")[0]) == before
    assert post(g, "/api/requests/lists/%d/delete" % rid, {}).json["ok"] and g.get("/api/requests/lists").json["lists"] == []
    again = post(g, "/api/requests/lists", {"provider": "tmdb", "ref": "77"}).json
    assert again["id"] == rid and again["lists"][0]["suspended"]   # removing and linking again keeps the suspension
    assert len(notify.notices("owner")[0]) == before
    assert post(g, "/api/requests/lists/%d/edit" % rid, {"ref": "88"}).json["changed"] is True
    assert notify.notices("owner")[0][0]["title"] == "guest changed a list you suspended"
    assert reqlists.get(rid)["suspended"]                      # only an admin resumes it
    r = post(g, "/api/requests/lists/%d/reply" % rid, {"text": "Cut it down to 20, please look"}).json
    assert r["ok"] and r["list"]["reply"] == "Cut it down to 20, please look"
    assert notify.notices("owner")[0][0]["title"] == "guest replied about a suspended list"
    r = post(client, "/api/users/discover/lists/suspend", {"id": rid, "on": False}).json
    assert r["ok"] and not r["list"]["suspended"] and not r["list"]["reply"]
    assert notify.notices("guest")[0][0]["title"].startswith("Your list")
    d = client.get("/api/users/discover").json
    assert [l["id"] for u in d["users"] if u["username"] == "guest" for l in u["lists"]] == [rid]


def test_readers_keep_only_ids(monkeypatch):
    monkeypatch.setattr(mdblist, "key", lambda: "m" * 20)
    seen = {}

    def fake_json(req, max_bytes=0):
        seen["url"] = req.full_url
        return {"movies": [{"id": 1, "tmdb_id": 11, "mediatype": "movie", "title": "<b>x</b>"}, {"tmdb_id": "javascript:1"}],
                "shows": [{"ids": {"tmdb": 22}, "mediatype": "show"}]}
    monkeypatch.setattr(reqlists, "_json", fake_json)
    assert reqlists.read("mdblist", "a.b/c-d") == [("movie", 11), ("show", 22)]
    assert seen["url"].startswith("https://api.mdblist.com/lists/a.b/c-d/items?")
    monkeypatch.setattr(mal, "anilist", lambda gql, variables=None, **k: {"MediaListCollection": {"lists": [{"entries": [
        {"media": {"idMal": 41}}, {"media": {"idMal": None}}, {"media": {"idMal": "x"}}]}]}})
    assert reqlists.read("anilist", "marco") == [("anime", 41)]
    monkeypatch.setattr(mal, "_api", lambda path, **k: {"data": [{"node": {"id": 42}}, {"node": {}}]} if path == "/users/marco/animelist" else {})
    assert reqlists.read("mal", "marco") == [("anime", 42)]



def test_deleting_a_user_forgets_their_lists(client, world, monkeypatch):
    _allow(client)
    g = _guest(client)
    monkeypatch.setattr(tmdb, "key", lambda: "k" * 32)
    post(g, "/api/requests/lists", {"provider": "tmdb", "ref": "77"})
    assert reqlists.lists_of("guest")
    reqs.forget_user("guest")
    assert reqlists.lists_of("guest", deleted=True) == []


def test_trakt_lists_read_only_tmdb_ids_with_the_client_id(monkeypatch):
    """0.8.7 step 3: a public Trakt list or watchlist, read with the admin's Trakt Client ID (no sign-in)."""
    monkeypatch.setattr(reqlists, "trakt_key", lambda: "c" * 64)
    seen = []

    def fake_json(req, max_bytes=0):
        seen.append((req.full_url, req.get_header("Trakt-api-key")))
        return [{"type": "movie", "movie": {"ids": {"tmdb": 11, "imdb": "tt1"}}}, {"type": "show", "show": {"ids": {"tmdb": "javascript:1"}}},
                {"type": "person", "person": {"ids": {"tmdb": 9}}}, {"type": "show", "show": {"ids": {"tmdb": 22}}}, "x"]
    monkeypatch.setattr(reqlists, "_json", fake_json)
    assert reqlists.read("trakt", "sean/my-list") == [("movie", 11), ("show", 22)]
    assert seen[0][0].startswith("https://api.trakt.tv/users/sean/lists/my-list/items/movie,show?") and seen[0][1] == "c" * 64
    reqlists.read("trakt", "sean/watchlist")
    assert seen[-1][0].startswith("https://api.trakt.tv/users/sean/watchlist/movie,show?")
    monkeypatch.setattr(reqlists, "trakt_key", lambda: "")
    assert reqlists.available()["trakt"] is False


def test_a_list_has_a_name_and_shows_its_last_titles(client, world, arrs, monkeypatch):
    _allow(client)
    g = _guest(client)
    _tmdb_list(monkeypatch)
    r = post(g, "/api/requests/lists", {"provider": "tmdb", "ref": "77", "name": "  Weekend   <b>movies</b> "}).json
    rid = r["id"]
    assert r["lists"][0]["label"] == "Weekend <b>movies</b>" and r["lists"][0]["recent"] == []   # escaped by the page
    reqlists.run(reqlists.get(rid))
    monkeypatch.setattr(reqlists, "read", lambda provider, ref: [("movie", 700), ("show", 500)])
    assert reqlists.run(reqlists.get(rid)) == 1
    lst = g.get("/api/requests/lists").json["lists"][0]
    assert [x["title"] for x in lst["recent"]] == ["Night Shift"] and lst["recent"][0]["key"] == "tmdb:tv:500"
    assert g.get("/api/requests").json["items"][0]["source"] == "Weekend <b>movies</b>"
    e = post(g, "/api/requests/lists/%d/edit" % rid, {"name": "Sunday"}).json
    assert e["changed"] is True and e["list"]["label"] == "Sunday" and reqlists.get(rid)["seen"] is not None   # a name keeps the picture
    assert post(g, "/api/requests/lists/%d/edit" % rid, {"name": ""}).json["list"]["label"] == "TMDB list 77"


def test_trakt_test_button_uses_the_fixed_host(monkeypatch):
    from reviewarr import integrations
    calls = []
    monkeypatch.setattr(integrations, "_get", lambda url, headers=None, **k: calls.append((url, headers)) or [])
    assert integrations._probe("trakt", "", "k" * 64, {}) == "Trakt accepted the Client ID."
    assert calls[0][0] == "https://api.trakt.tv/movies/trending?limit=1" and calls[0][1]["trakt-api-key"] == "k" * 64
