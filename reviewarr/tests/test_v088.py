"""0.8.8 Plex watchlist: each user links their own Plex watchlist in My lists with a plex.tv key asked
separately (same account as their Plex link), kept encrypted only for it. New titles become their requests (an
admin's: straight to Radarr / Sonarr); a title taken off cancels its request while it waits, unless someone said
Me too. Checked every 15 minutes."""
import json
import os
import re
import urllib.error

import pytest

from conftest import post  # noqa: I001
from test_v086_external import _guest, world  # noqa: F401
from test_v087_requests import arrs  # noqa: F401
from reviewarr import medialinks, plex, plexwl, reqlists, reqs
from reviewarr.secretbox import get_secret

TOKEN = "acct_Token_1234567890"


def _allow(client, **kw):
    d = dict(reqs.DEFAULT_PERMS, lists=True)
    d.update(kw)
    assert post(client, "/api/users/discover", {"username": "", "defaults": d}).json["ok"]


@pytest.fixture
def plextv(monkeypatch):
    """plex.tv and Plex's metadata service, faked: the PIN is allowed at the second check by account 42."""
    st = {"checks": 0, "account": {"id": "42", "name": "giulia_plex"}, "wl": (True, []), "size": 3, "fail": None}
    monkeypatch.setattr(plex, "configured", lambda: True)
    monkeypatch.setattr(plex, "pin_create", lambda: {"id": "123", "code": "abcd1234"})
    monkeypatch.setattr(plex, "auth_url", lambda code: "https://app.plex.tv/auth#?code=" + code)

    def pin_token(pid, code):
        st["checks"] += 1
        return TOKEN if st["checks"] >= 2 else ""
    monkeypatch.setattr(plex, "pin_token", pin_token)
    monkeypatch.setattr(plex, "tv_account", lambda token: dict(st["account"]))
    monkeypatch.setattr(plex, "watchlist_size", lambda token: st["size"])

    def watchlist(token, known=None):
        assert token == TOKEN
        if st["fail"]:
            raise st["fail"]
        return st["wl"]
    monkeypatch.setattr(plex, "watchlist", watchlist)
    yield st
    plexwl._pins.clear()
    plexwl._held.clear()
    medialinks._starts.clear()


def _link_plex(who, account_id="42", name="giulia_plex"):
    medialinks._store_link(who, "plex", "server_key_123456", name, account_id, "Morgan's Plex", False)


def _allow_on_plextv(c, body=None):
    assert post(c, "/api/requests/plexwl/start", body or {}).json["url"].startswith("https://app.plex.tv/")
    assert post(c, "/api/requests/plexwl/check", {}).json["waiting"] is True
    return post(c, "/api/requests/plexwl/check", {}).json


def test_a_user_links_their_watchlist_and_it_makes_requests(client, world, arrs, plextv):
    _allow(client)
    g = _guest(client)
    _link_plex("guest")
    j = g.get("/api/requests/lists").json
    assert j["plex"] == {"linked": True, "account": "giulia_plex", "waiting": 0, "allowed": False} and j["kinds"]["plex"] == "Plex watchlist" and j["ready"]["plex"]
    assert post(g, "/api/requests/lists", {"provider": "plex"}).status_code == 400          # not allowed on plex.tv yet
    post(g, "/api/requests/plexwl/start", {"name": "My Plex"})
    assert post(g, "/api/requests/plexwl/check", {}).json["waiting"] is True
    assert g.get("/api/requests/lists").json["plex"]["waiting"] > 0                       # picked up again after a reload
    assert get_secret("plexwl:guest") == "" and reqlists.lists_of("guest") == []
    a = post(g, "/api/requests/plexwl/check", {}).json                                    # allowed: linked by the server at once
    assert a["ok"] and a["waiting"] is False and a["account"] == "giulia_plex" and a["count"] == 3 and isinstance(a["list"], int)
    assert get_secret("plexwl:guest") == TOKEN
    r = g.get("/api/requests/lists").json
    assert r["plex"]["waiting"] == 0
    card = r["lists"][0]
    assert card["label"] == "My Plex" and card["provider"] == "plex" and card["account"] == "giulia_plex" and card["every"] == 900 and card["reauth"] is False
    assert TOKEN not in json.dumps(r) and TOKEN not in json.dumps(g.get("/api/requests/lists").json)
    assert TOKEN not in json.dumps(client.get("/api/users/discover").json)                # the admin never sees it
    rid = a["list"]
    plextv["wl"] = (True, [("aaaaaaaaaaaa01", "movie", 700)])
    assert reqlists.run(reqlists.get(rid)) == 0 and reqlists.get(rid)["seen"] == ["movie:700"]   # the first look: a picture
    plextv["wl"] = (True, [("aaaaaaaaaaaa01", "movie", 700), ("aaaaaaaaaaaa02", "show", 500)])
    assert reqlists.run(reqlists.get(rid)) == 1
    mine = g.get("/api/requests").json["items"]
    assert [m["title"] for m in mine] == ["Night Shift"] and mine[0]["source"] == "My Plex" and mine[0]["state"] == "pending"
    assert reqlists.get(rid)["made"] == {"show:500": mine[0]["id"]}
    assert post(g, "/api/requests/lists", {"provider": "plex"}).status_code == 400          # one watchlist per user
    plextv["checks"] = 0
    post(g, "/api/requests/plexwl/start", {})
    post(g, "/api/requests/plexwl/check", {})
    assert post(g, "/api/requests/plexwl/check", {}).status_code == 400 and len(reqlists.lists_of("guest")) == 1
    plextv["wl"] = (False, [("aaaaaaaaaaaa01", "movie", 700)])                              # cut short: nothing taken as removed
    reqlists.run(reqlists.get(rid))
    assert len(g.get("/api/requests").json["items"]) == 1
    plextv["wl"] = (True, [("aaaaaaaaaaaa01", "movie", 700)])                               # taken off: the request goes
    reqlists.run(reqlists.get(rid))
    assert g.get("/api/requests").json["items"] == [] and reqlists.get(rid)["made"] == {}


def test_me_too_or_approved_keeps_the_request(client, world, arrs, plextv):
    _allow(client)
    g = _guest(client)
    _link_plex("guest")
    rid = _allow_on_plextv(g)["list"]
    plextv["wl"] = (True, [])
    reqlists.run(reqlists.get(rid))
    plextv["wl"] = (True, [("aaaaaaaaaaaa02", "show", 500)])
    reqlists.run(reqlists.get(rid))
    req_id = g.get("/api/requests").json["items"][0]["id"]
    reqs.vote("owner", req_id, True)                                                        # someone else said Me too
    plextv["wl"] = (True, [])
    reqlists.run(reqlists.get(rid))
    assert reqs.get(req_id) is not None


def test_another_plex_account_is_refused(client, world, plextv):
    _allow(client)
    g = _guest(client)
    _link_plex("guest")
    plextv["account"] = {"id": "99", "name": "marco88"}
    post(g, "/api/requests/plexwl/start", {})
    post(g, "/api/requests/plexwl/check", {})
    r = post(g, "/api/requests/plexwl/check", {})
    assert r.status_code == 400 and "marco88" in r.json["msg"] and "giulia_plex" in r.json["msg"]
    assert post(g, "/api/requests/lists", {"provider": "plex"}).status_code == 400 and get_secret("plexwl:guest") == ""


def test_no_watchlist_without_a_plex_link(client, world, plextv):
    _allow(client)
    g = _guest(client)
    assert g.get("/api/requests/lists").json["plex"] == {"linked": False, "account": "", "waiting": 0, "allowed": False}
    r = post(g, "/api/requests/plexwl/start", {})
    assert r.status_code == 400 and "Link Plex first" in r.json["msg"]
    assert post(g, "/api/requests/lists", {"provider": "plex"}).status_code == 400


def test_a_refused_key_asks_to_allow_again(client, world, plextv):
    _allow(client)
    g = _guest(client)
    _link_plex("guest")
    rid = _allow_on_plextv(g)["list"]
    plextv["fail"] = urllib.error.HTTPError("https://metadata.provider.plex.tv/x", 401, "Unauthorized", {}, None)
    reqlists.run(reqlists.get(rid))
    card = g.get("/api/requests/lists").json["lists"][0]
    assert card["reauth"] is True and card["error"] == reqlists.PLEX_GONE
    plextv["fail"], plextv["checks"] = None, 0
    assert _allow_on_plextv(g, {"reauth": rid})["list"] == rid                              # Allow again: the same list
    card = g.get("/api/requests/lists").json["lists"][0]
    assert card["reauth"] is False and card["error"] == "" and len(reqlists.lists_of("guest")) == 1


def test_the_key_goes_with_the_list_the_link_and_the_user(client, world, plextv):
    _allow(client)
    g = _guest(client)
    _link_plex("guest")
    rid = _allow_on_plextv(g)["list"]
    assert post(g, "/api/requests/lists/%d/delete" % rid, {}).json["ok"] and get_secret("plexwl:guest") == ""
    plextv["checks"] = 0
    _allow_on_plextv(g)
    assert g.get("/api/me/media").json["links"][0]["watchlist"] is True
    assert post(g, "/api/me/media/unlink", {"server": "plex"}).json["ok"]                  # Unlink: the watchlist and its key go
    assert reqlists.lists_of("guest") == [] and get_secret("plexwl:guest") == ""
    _link_plex("guest")
    plextv["checks"] = 0
    _allow_on_plextv(g)
    medialinks.forget_keys("guest")                                                         # the user deleted
    assert get_secret("plexwl:guest") == ""


def test_an_admin_watchlist_adds_straight_away_and_removing_does_nothing(client, world, arrs, plextv, monkeypatch):
    _link_plex("owner", "7", "haki16")
    plextv["account"] = {"id": "7", "name": "haki16"}
    rid = _allow_on_plextv(client, {"opts": {"show": {"profile": 4, "root": "/media"}, "search": False}})["list"]
    card = client.get("/api/requests/lists").json["lists"][0]
    assert card["direct"] is True and card["opts"]["show"] == {"profile": 4, "root": "/media"} and card["opts"]["search"] is False
    plextv["wl"] = (True, [])
    reqlists.run(reqlists.get(rid))
    calls = []
    monkeypatch.setattr(reqs, "add_direct", lambda by, item, opts, source="": calls.append(item.get("title")) or True)   # 0.8.9: source = the list
    plextv["wl"] = (True, [("aaaaaaaaaaaa02", "show", 500)])
    assert reqlists.run(reqlists.get(rid)) == 1 and calls == ["Night Shift"]
    assert client.get("/api/requests").json["items"] == []
    plextv["wl"] = (True, [])
    assert reqlists.run(reqlists.get(rid)) == 0 and reqlists.get(rid)["made"] == {}


def test_the_admin_suspends_a_watchlist_like_any_list(client, world, plextv):
    _allow(client)
    g = _guest(client)
    _link_plex("guest")
    rid = _allow_on_plextv(g)["list"]
    assert post(client, "/api/users/discover/lists/suspend", {"id": rid, "reason": "400 titles"}).json["ok"]
    plextv["wl"] = (True, [("aaaaaaaaaaaa02", "show", 500)])
    reqlists._save(rid, [], new=0)
    assert reqlists.run(reqlists.get(rid)) == 0 and reqlists.get(rid)["last_error"].startswith("Suspended")


def test_watchlist_routes_refuse_anonymous_others_and_users_without_lists(client, world, plextv):
    _allow(client)
    g = _guest(client)
    _link_plex("guest")
    rid = _allow_on_plextv(g)["list"]
    a = client.application.test_client()
    csrf = a.get("/api/auth/status").json["csrf"]
    for path in ("/api/requests/plexwl/start", "/api/requests/plexwl/check", "/api/requests/plexwl/cancel"):
        assert a.post(path, json={}, headers={"X-CSRF-Token": csrf}).status_code == 401
    from test_v087_requests import _second
    f = _second(client)
    assert post(f, "/api/requests/plexwl/start", {"reauth": rid}).status_code in (403, 404)  # another user's watchlist
    assert post(client, "/api/requests/plexwl/start", {"reauth": rid}).status_code == 404  # the admin too
    _allow(client, lists=False)
    for path in ("/api/requests/plexwl/start", "/api/requests/plexwl/check"):
        assert post(g, path, {}).status_code == 403
    assert get_secret("plexwl:guest") == TOKEN


def test_reading_the_watchlist_keeps_only_ids_from_the_fixed_host(monkeypatch):
    seen = []
    pages = {"/library/sections/watchlist/all": {"MediaContainer": {"totalSize": 4, "Metadata": [
        {"ratingKey": "5d776b59ad5437001f79c6f8", "type": "movie", "Guid": [{"id": "imdb://tt1"}, {"id": "tmdb://700"}]},
        {"ratingKey": "5d9c086c46115600200aa2fe", "type": "show"},                               # no Guid: one look at the title
        {"ratingKey": "../../etc", "type": "movie", "Guid": [{"id": "tmdb://1"}]},              # refused
        {"ratingKey": "5d776b59ad5437001f79c6f9", "type": "episode", "Guid": [{"id": "tmdb://2"}]}]}},
        "/library/metadata/5d9c086c46115600200aa2fe": {"MediaContainer": {"Metadata": [{"Guid": [{"id": "tmdb://javascript:1"}, {"id": "tmdb://500"}]}]}}}

    class R:
        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n=None):
            return json.dumps(self.body).encode()

    def fake(req, timeout=None, max_bytes=None, **k):
        seen.append((req.full_url, req.get_header("X-plex-token")))
        path = re.sub(r"^https://(discover|metadata)\.provider\.plex\.tv", "", req.full_url).split("?")[0]
        return R(pages[path])
    monkeypatch.setattr(plex, "_urlopen", fake)
    monkeypatch.setattr(plex, "client_id", lambda: "reviewarr-" + "0" * 24)
    complete, rows = plex.watchlist(TOKEN)
    assert complete is True and rows == [("5d776b59ad5437001f79c6f8", "movie", 700), ("5d9c086c46115600200aa2fe", "show", 500)]
    assert all(u.startswith("https://discover.provider.plex.tv/library/") and t == TOKEN for u, t in seen) and len(seen) == 2
    seen.clear()
    plex.watchlist(TOKEN, {"5d9c086c46115600200aa2fe": ["show", 500]})                     # known: no second look
    assert len(seen) == 1


def test_a_watchlist_is_due_every_15_minutes(client, world, plextv, monkeypatch):
    _allow(client)
    g = _guest(client)
    _link_plex("guest")
    rid = _allow_on_plextv(g)["list"]
    from datetime import datetime, timedelta
    old = (datetime.now() - timedelta(minutes=20)).isoformat(timespec="seconds")
    from reviewarr.db import db
    with db() as c:
        c.execute("UPDATE request_lists SET last_run = ? WHERE id = ?", (old, rid))
        c.commit()
    ran = []
    monkeypatch.setattr(reqlists, "run", lambda row, force=False: ran.append(row["id"]))
    reqlists.tick()
    assert ran == [rid]


def test_the_page_loads_the_watchlist_script_and_the_guide_tells_it():
    here = os.path.join(os.path.dirname(__file__), "..", "src", "static")
    index = open(os.path.join(here, "index.html"), encoding="utf-8").read()
    assert '<script src="/static/plexwl.js?v=' in index and index.index("plexwl.js") < index.index("/static/app.js")
    help_ = open(os.path.join(here, "help.html"), encoding="utf-8").read()
    assert "Plex watchlist" in help_


def test_the_old_watchlist_host_is_tried_when_the_new_one_has_no_page(monkeypatch):
    hosts = []

    class R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n=None):
            return b'{"MediaContainer": {"totalSize": 7}}'

    def fake(req, timeout=None, max_bytes=None, **k):
        hosts.append(req.full_url.split("/library")[0])
        if "discover." in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
        return R()
    monkeypatch.setattr(plex, "_urlopen", fake)
    monkeypatch.setattr(plex, "client_id", lambda: "reviewarr-" + "0" * 24)
    assert plex.watchlist_size(TOKEN) == 7
    assert hosts == ["https://discover.provider.plex.tv", "https://metadata.provider.plex.tv"]

    def refused(req, timeout=None, max_bytes=None, **k):
        hosts.append("x")
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)
    hosts.clear()
    monkeypatch.setattr(plex, "_urlopen", refused)
    with pytest.raises(urllib.error.HTTPError):
        plex.watchlist_size(TOKEN)
    assert hosts == ["x"]                                                                   # a refused key is not tried twice


# ---------------------------------------------------------------- global search › More in Discover (0.8.8)
def test_discover_search_lists_tmdb_and_anilist_results(client, world, monkeypatch):
    from reviewarr import dsclist, mal, tmdb
    dsclist.clear()
    monkeypatch.setattr(tmdb, "key", lambda: "k" * 32)
    asked = []

    def tget(path, **k):
        asked.append((path, k.get("query")))
        return {"results": [{"id": 700, "media_type": "movie", "title": "Dune", "release_date": "2021-10-22"},
                            {"id": 9, "media_type": "person", "name": "x"}], "total_pages": 1, "total_results": 1}
    monkeypatch.setattr(tmdb, "tmdb_get", tget)
    j = client.get("/api/discover/list?kind=all&src=search&q=  dune   part ").json
    assert j["ok"] and j["title"] == "Results for “dune part”" and [i["title"] for i in j["items"]] == ["Dune"]
    assert ("/search/multi", "dune part") in asked and j["filters"] == {"src": "search", "sort": "popularity", "q": "dune part"}
    client.get("/api/discover/list?kind=show&src=search&q=dune")
    assert ("/search/tv", "dune") in asked
    seen = []
    monkeypatch.setattr(mal, "anilist", lambda gql, v, **k: seen.append(v) or {"Page": {"pageInfo": {"lastPage": 1, "total": 0}, "media": []}})
    assert client.get("/api/discover/list?kind=anime&src=search&q=frieren").json["ok"] and seen[-1]["q"] == "frieren"
    assert client.get("/api/discover/list?kind=all&src=search&q=x").status_code == 400      # too short: not a search, not "all"
    assert client.get("/api/discover/list?kind=all&src=popular").status_code == 400


def test_ctrl_k_leads_to_discover():
    here = os.path.join(os.path.dirname(__file__), "..", "src", "static")
    man = open(os.path.join(here, "manual.js"), encoding="utf-8").read()
    assert "More in Discover…" in man and 'dlRoute("all", { src: "search", q: t.dataset.mamore })' in man and "More from TMDB" not in man


# ---------------------------------------------------------------- Ready to watch (0.8.8)
def test_a_requested_title_in_the_library_tells_who_asked(client, world, arrs):
    from test_v087_requests import _defaults, _second
    from reviewarr import notify
    from reviewarr.library import lib
    _defaults(client, auto_show=True)
    g = _guest(client)
    f = _second(client)
    rid = post(g, "/api/requests", {"key": "tmdb:tv:500"}).json["id"]
    post(f, "/api/requests/%d/vote" % rid, {})
    assert reqs.in_library() == 0
    lib["items"]["s500"] = {"key": "s500", "level": "show", "title": "Night Shift", "tmdb": "500"}
    try:
        assert reqs.in_library() == 1 and reqs.in_library() == 0
    finally:
        lib["items"].pop("s500", None)
    r = reqs.get(rid)
    assert r["state"] == "available" and r["item_key"] == "s500"
    for who in ("guest", "friend"):
        n = [x for x in notify.notices(who)[0] if x["title"] == "Ready to watch: Night Shift"]
        assert n and n[0]["link"] == "#/title/s500"


# ---------------------------------------------------------------- issue reports (0.8.8)
def _lib_key():
    from reviewarr.library import lib
    return next(k for k, i in lib["items"].items() if i["level"] == "movie" and not i.get("external"))


def test_a_user_reports_a_problem_and_the_admin_fixes_it(client, world):
    from reviewarr import notify
    _allow(client)
    g = _guest(client)
    key = _lib_key()
    assert g.get("/api/requests/counts").json["may_issue"] is True
    r = post(g, "/api/issues", {"key": key, "what": "audio", "text": "  no   sound <b>after</b> 20 min "}).json
    assert r["ok"] and r["issue"]["text"] == "no sound <b>after</b> 20 min" and r["issue"]["state"] == "open"
    assert post(g, "/api/issues", {"key": key, "what": "audio"}).status_code == 400             # already open
    assert post(g, "/api/issues", {"key": "tmdb:movie:700", "what": "video"}).status_code == 404  # not a library title
    assert post(g, "/api/issues", {"key": key, "what": "smell"}).status_code == 400
    iid = r["issue"]["id"]
    assert any(n["title"].startswith("guest reports a problem") for n in notify.notices("owner")[0])
    assert client.get("/api/requests/counts").json["issues_open"] == 1
    assert [x["id"] for x in client.get("/api/issues?scope=open").json["items"]] == [iid]
    assert g.get("/api/issues?scope=open").status_code == 403                                  # only who manages
    assert post(g, "/api/issues/%d/fix" % iid, {}).status_code == 403
    assert post(client, "/api/issues/%d/fix" % iid, {"reply": "replaced the file"}).json["issue"]["state"] == "fixed"
    n = [x for x in notify.notices("guest")[0] if x["title"].startswith("Fixed:")]
    assert n and "replaced the file" in n[0]["body"] and n[0]["link"] == "#/title/" + key
    assert post(g, "/api/issues/%d/delete" % iid, {}).status_code == 404                       # fixed: no longer the user's to take back
    assert post(client, "/api/issues/%d/fix" % iid, {"on": False}).json["issue"]["state"] == "open"
    assert post(g, "/api/issues/%d/delete" % iid, {}).json["ok"] and g.get("/api/issues").json["items"] == []


def test_issue_routes_refuse_anonymous_others_and_users_without_the_permission(client, world):
    from test_v087_requests import _second
    _allow(client)
    g = _guest(client)
    iid = post(g, "/api/issues", {"key": _lib_key(), "what": "video"}).json["issue"]["id"]
    f = _second(client)
    assert f.get("/api/issues").json["items"] == []                                              # only their own
    assert post(f, "/api/issues/%d/delete" % iid, {}).status_code == 404
    assert post(f, "/api/issues/%d/fix" % iid, {}).status_code == 403
    a = client.application.test_client()
    csrf = a.get("/api/auth/status").json["csrf"]
    assert a.get("/api/issues").status_code == 401
    for path in ("/api/issues", "/api/issues/%d/fix" % iid, "/api/issues/%d/delete" % iid):
        assert a.post(path, json={"key": _lib_key(), "what": "video"}, headers={"X-CSRF-Token": csrf}).status_code == 401
    _allow(client, issues=False)
    assert post(g, "/api/issues", {"key": _lib_key(), "what": "other"}).status_code == 403
    assert g.get("/api/requests/counts").json["may_issue"] is False
    reqs.forget_user("guest")
    assert client.get("/api/issues?scope=open").json["items"] == []
