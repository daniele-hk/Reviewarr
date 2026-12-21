"""0.8.6 Discover, delivery 4: on the page of any title outside the library, Not interested (each user, owner()),
⛔ Blocklist (admins; the title leaves Discover for every user), Add to Radarr / Sonarr (the Calendar's rules) and
Where to watch (TMDB / JustWatch, the user's country). The lists: search, kind, sort, 20 a page."""
import pytest

from conftest import OWNER, new_client, post
from test_v086_external import _guest, world  # noqa: F401  (the fixture: TMDB / MAL answers)
from reviewarr import auth, discover, dschide, routes_notify, tmdb
from reviewarr.db import set_prefs


def _rows():
    return {"ok": True, "kind": "all", "tmdb": True, "region": "", "rows": [
        {"id": "all:trending", "type": "posters", "title": "Trending", "items": [
            {"kind": "show", "tmdb": 500, "title": "Night Shift"}, {"kind": "movie", "tmdb": 500, "title": "Same id, a movie"},
            {"kind": "anime", "mal": 42, "title": "Hoshi no Uta"}, {"kind": "movie", "tmdb": 77, "title": "Other"}]},
        {"id": "movie:genres", "type": "tiles", "title": "Genres", "items": [{"name": "Drama"}]}]}


@pytest.fixture()
def rows(monkeypatch):
    monkeypatch.setattr(discover, "page", lambda kind, region="": _rows())


def _titles(c):
    j = c.get("/api/discover?kind=all").json
    return [i["title"] for i in j["rows"][0]["items"]], j["hidden_n"]


def test_title_page_has_the_discover_part(client, world):
    d = client.get("/api/item?key=tmdb:tv:500").json["dsc"]
    req = d.pop("req")   # 0.8.7: the Request part (an admin adds, never requests)
    assert d == {"kind": "show", "id": 500, "hidden": False, "blocked": False, "can_block": True, "arr": None}
    assert req["can"] is False and req["state"] == ""
    assert client.get("/api/item?key=mal:42").json["dsc"]["kind"] == "anime"
    assert client.get("/api/item?key=tmdb:tv:500:s1").json["dsc"] is None   # a season is not a Discover title
    assert "dsc" not in client.get("/api/item?key=200").json                 # the library's own page


def test_add_to_sonarr_and_radarr_follow_the_calendar_rules(client, world, monkeypatch):
    monkeypatch.setattr(routes_notify, "can_add", lambda app="radarr": True)
    monkeypatch.setattr(tmdb, "tv_tvdb", lambda tid: "81189" if str(tid) == "500" else "")
    assert client.get("/api/item?key=tmdb:tv:500").json["dsc"]["arr"] == {"app": "sonarr", "id": 81189, "term": "Night Shift", "anime": False}
    a = client.get("/api/item?key=mal:41").json["dsc"]["arr"]     # the Kometa table's TVDB id
    assert a["app"] == "sonarr" and a["id"] == 9000 and a["anime"]
    assert client.get("/api/item?key=mal:43").json["dsc"]["arr"]["app"] == "radarr"
    assert client.get("/api/item?key=mal:42").json["dsc"]["arr"]["id"] is None   # Sonarr's own search by title
    monkeypatch.setattr(routes_notify, "can_add", lambda app="radarr": False)
    assert client.get("/api/item?key=tmdb:tv:500").json["dsc"]["arr"] is None


def test_not_interested_is_per_user(client, world, rows):
    assert post(client, "/api/discover/hide", {"key": "tmdb:tv:500"}).json == {"ok": True, "hidden": True}
    assert post(client, "/api/discover/hide", {"key": "mal:42"}).json["ok"]
    assert _titles(client) == (["Same id, a movie", "Other"], 2)   # the movie with the same TMDB id stays
    assert client.get("/api/item?key=tmdb:tv:500").json["dsc"]["hidden"]
    lst = client.get("/api/discover/hidden").json
    assert lst["total"] == 2 and {(x["kind"], x["id"], x["title"], x["key"]) for x in lst["items"]} == {
        ("show", 500, "Night Shift", "tmdb:tv:500"), ("anime", 42, "Hoshi no Uta", "mal:42")}
    g = _guest(client)
    assert _titles(g) == (["Night Shift", "Same id, a movie", "Hoshi no Uta", "Other"], 0)
    assert g.get("/api/discover/hidden").json["total"] == 0
    # someone else's entry cannot be touched: "Show again" only ever deletes the user's own row
    assert post(g, "/api/discover/hide", {"kind": "show", "id": 500, "on": False}).json["ok"]
    assert client.get("/api/discover/hidden").json["total"] == 2
    assert post(client, "/api/discover/hide", {"kind": "show", "id": 500, "on": False}).json == {"ok": True, "hidden": False}
    assert _titles(client)[1] == 1


def test_only_titles_outside_the_library(client, world):
    for b in ({"key": "200"}, {"key": "tmdb:tv:500:s1"}, {"key": "tmdb:tv:abc"}, {"kind": "show", "id": 500},
              {"kind": "show", "id": 500, "on": True}, {"kind": "people", "id": 5, "on": False}, {"kind": "show", "id": "5", "on": False},
              {"kind": "show", "id": True, "on": False}, {"kind": "show", "id": 10 ** 12, "on": False}, {}):
        assert post(client, "/api/discover/hide", b).status_code == 404, b
        assert post(client, "/api/discover/block", b).status_code == 404, b
    assert client.get("/api/discover/hidden").json["total"] == 0


def test_blocklist_is_for_admins_and_hides_for_everyone(client, world, rows):
    g = _guest(client)
    assert post(g, "/api/discover/block", {"key": "tmdb:tv:500"}).status_code == 403
    assert g.get("/api/discover/blocklist").status_code == 403
    assert post(client, "/api/discover/block", {"key": "tmdb:tv:500"}).json == {"ok": True, "blocked": True}
    assert _titles(g)[0] == ["Same id, a movie", "Hoshi no Uta", "Other"]
    gd = g.get("/api/item?key=tmdb:tv:500").json["dsc"]
    assert "blocked" not in gd and not gd["can_block"]   # users are not told about the blocklist
    assert client.get("/api/item?key=tmdb:tv:500").json["dsc"]["blocked"]
    b = client.get("/api/discover/blocklist").json
    assert b["total"] == 1 and b["items"][0]["title"] == "Night Shift"
    assert post(g, "/api/discover/block", {"kind": "show", "id": 500, "on": False}).status_code == 403
    assert post(client, "/api/discover/block", {"kind": "show", "id": 500, "on": False}).json["ok"]
    assert client.get("/api/discover/blocklist").json["total"] == 0


def test_lists_search_kind_sort_and_pages(client, world):
    for n in range(25):
        dschide.set_hidden(OWNER, "movie" if n % 2 else "show", 1000 + n, {"title": "Title %02d" % n, "year": 2020})
    dschide.set_hidden(OWNER, "anime", 7, {"title": "100% Pure_Fun", "year": None})
    p1 = client.get("/api/discover/hidden?sort=title").json
    assert p1["total"] == 26 and p1["pages"] == 2 and len(p1["items"]) == 20 and p1["items"][0]["title"] == "100% Pure_Fun"
    p2 = client.get("/api/discover/hidden?sort=title&page=2").json
    assert len(p2["items"]) == 6 and p2["page"] == 2
    assert client.get("/api/discover/hidden?page=99").json["page"] == 2
    assert client.get("/api/discover/hidden?page=x").json["page"] == 1
    assert client.get("/api/discover/hidden?kind=movie").json["total"] == 12
    assert client.get("/api/discover/hidden?q=%25").json["total"] == 1      # % is a letter, not a wildcard
    assert client.get("/api/discover/hidden?q=e_F").json["total"] == 1
    assert client.get("/api/discover/hidden?q=title 0").json["total"] == 10
    from reviewarr.db import db
    with db() as c:
        c.execute("UPDATE discover_hidden SET added = '2020-01-01T00:00:00+00:00' WHERE ext_id = 1010")
        c.commit()
    assert client.get("/api/discover/hidden?sort=old").json["items"][0]["title"] == "Title 10"
    assert client.get("/api/discover/hidden?sort=new").json["items"][-1]["title"] != "Title 10"
    assert client.get("/api/discover/hidden?sort=1;DROP").json["total"] == 26   # unknown sort: newest first


def test_where_to_watch(client, world, monkeypatch):
    get = tmdb.tmdb_get

    def fake(path, **params):
        if path == "/tv/500/watch/providers":
            return {"results": {"IT": {"link": "https://www.themoviedb.org/tv/500/watch?locale=IT",
                                       "flatrate": [{"provider_name": "Netflix", "logo_path": "/n.jpg", "display_priority": 2},
                                                    {"provider_name": "Bad <b>", "logo_path": "javascript:x", "display_priority": 1}],
                                       "buy": [{"provider_name": "Apple TV", "logo_path": "/a.png"}], "rent": []},
                                "US": {"link": "https://evil.example/x", "flatrate": [{"provider_name": "Hulu"}]}}}
        return get(path, **params)
    monkeypatch.setattr(tmdb, "tmdb_get", fake)
    j = client.get("/api/discover/watch?key=tmdb:tv:500").json
    assert j["ok"] and j["region"] == "" and j["groups"] == []   # no country chosen yet
    set_prefs(OWNER, {"regions": {"cinema": "US", "digital": "IT"}})
    j = client.get("/api/discover/watch?key=tmdb:tv:500:s1").json   # a season: its show
    assert j["region"] == "IT" and j["link"].startswith("https://www.themoviedb.org/")
    assert j["groups"] == [{"kind": "flatrate", "label": "Stream", "items": [{"name": "Bad <b>", "logo": ""}, {"name": "Netflix", "logo": "/api/tmdb-img?p=/n.jpg"}]},
                           {"kind": "buy", "label": "Buy", "items": [{"name": "Apple TV", "logo": "/api/tmdb-img?p=/a.png"}]}]
    set_prefs(OWNER, {"regions": {"cinema": "US"}})
    assert client.get("/api/discover/watch?key=tmdb:tv:500").json["link"] == ""   # not a TMDB address: dropped
    assert client.get("/api/discover/watch?key=200").status_code == 404
    assert client.get("/api/discover/watch?key=mal:42").status_code == 404     # no TMDB id
    assert client.get("/api/discover/watch?key=tmdb:tv:x").status_code == 404


def test_signed_out_and_deleted_users(client, world):
    out = new_client(client)
    for path in ("/api/discover/hidden", "/api/discover/blocklist", "/api/discover/watch?key=tmdb:tv:500"):
        assert out.get(path).status_code == 401, path
    for path in ("/api/discover/hide", "/api/discover/block"):
        assert post(out, path, {"key": "tmdb:tv:500"}).status_code == 401, path
    assert "discover_hidden" in auth.USER_TABLES   # an account deleted takes its list with it
