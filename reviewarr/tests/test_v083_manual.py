"""0.8.3 titles added by hand: personal titles from TMDB (movies, shows with their seasons and episodes) until the same
title reaches the library; rate limits; nobody else ever sees or changes them."""
import pytest

from conftest import OWNER, new_client, login, post
from reviewarr import library, manual, tmdb


def _movie(tid):
    if int(tid) == 10494:
        return {"title": "Perfect Blue", "year": 1997, "imdb": "tt0156887", "genres": ["Animation", "Thriller"], "overview": "A pop idol.",
                "minutes": 81, "released": "1997-08-05", "poster": "/pb.jpg", "backdrop": "/pbb.jpg", "countries": [{"iso": "JP", "name": "Japan"}]}
    return {"title": "Paterson", "year": 2016, "imdb": "tt5247022", "genres": ["Drama"], "countries": [{"iso": "US", "name": "United States of America"}]}


@pytest.fixture
def fake_tmdb(monkeypatch):
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(tmdb, "movie_info", _movie)
    monkeypatch.setattr(tmdb, "tv_info", lambda tid: {"name": "Mushishi", "first": "2005-10-23", "genres": ["Animation"], "overview": "Ginko.",
                                                       "countries": [{"iso": "JP", "name": "Japan"}], "runtime": 24,
                                                       "seasons_list": [{"n": 1, "name": "Season 1", "date": "2005-10-23", "episodes": 2}]})
    monkeypatch.setattr(tmdb, "tv_imdb", lambda tid: "tt0807832")
    monkeypatch.setattr(tmdb, "tmdb_get", lambda path, **k: {"episodes": [{"episode_number": 1, "name": "The Green Seat", "air_date": "2005-10-23"},
                                                                          {"episode_number": 2, "name": "The Light of the Eyelid"}]})
    monkeypatch.setattr(tmdb, "multi_search", lambda q: [{"kind": "movie", "tmdb": 10494, "title": "Perfect Blue", "year": 1997, "poster": "/pb.jpg", "anime": True},
                                                         {"kind": "movie", "tmdb": 1, "title": "Dune", "year": 2024, "poster": "", "anime": False}])
    monkeypatch.setattr(manual, "_start", lambda: None)   # the seasons are read by hand in the tests


def _guest(client, name="guestm", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


def _add(c, kind="movie", tid=10494, watched="2026-11-20"):
    return post(c, "/api/manual/add", {"kind": kind, "tmdb": tid, "watched": watched})


def test_a_movie_added_by_hand(client, fake_tmdb):
    r = _add(client).json
    assert r["ok"] and r["key"].startswith("m")
    key = r["key"]
    anime = client.get("/api/library?cat=anime").json["items"]
    mine = [i for i in anime if i["key"] == key]
    assert mine and mine[0]["f"]["manual"] and mine[0]["status"] == "watched" and mine[0]["poster"] == "/api/tmdb-img?p=/pb.jpg&s=w342"
    assert not any(i["key"] == key for i in client.get("/api/library?cat=movie").json["items"])   # anime: not in Movies
    item = client.get("/api/item?key=" + key).json
    assert item["found"] and item["manual"]["watched_at"] == "2026-11-20" and item["ref"] == "tt0156887"
    assert any(i["key"] == key for i in client.get("/api/queue").json["items"])            # watched, not reviewed
    assert any(t["key"] == key for t in client.get("/api/search?q=perfect").json["titles"])
    assert post(client, "/api/manual/watch", {"key": key, "watched": ""}).json["ok"]
    assert client.get("/api/item?key=" + key).json["manual"]["watched_at"] == ""
    assert not any(i["key"] == key for i in client.get("/api/queue").json["items"])
    assert _add(client).status_code == 409                                               # added twice
    assert post(client, "/api/manual/remove", {"key": key}).json["ok"]
    assert client.get("/api/item?key=" + key).status_code == 404


def test_a_show_with_its_seasons_and_episodes(client, fake_tmdb):
    key = _add(client, "show", 2000, "").json["key"]
    assert client.get("/api/item?key=" + key).json["manual"]["ready"] is False
    manual.fetch_seasons(OWNER, int(key[1:]))
    show = client.get("/api/item?key=" + key).json
    assert show["manual"]["ready"] and [k["key"] for k in show["children"]] == [key + "s1"]
    season = client.get("/api/item?key=" + key + "s1").json
    assert [k["title"] for k in season["children"]] == ["The Green Seat", "The Light of the Eyelid"]
    assert season["crumbs"][0]["key"] == key
    assert post(client, "/api/manual/watch", {"key": key + "s1e1", "watched": "2026-11-21"}).json["ok"]
    rows = {i["key"]: i for i in client.get("/api/library?cat=anime").json["items"]}
    assert rows[key]["status"] == "progress" and rows[key]["eps_seen"] == 1
    assert post(client, "/api/manual/watch", {"key": key + "s1", "watched": "2026-11-22"}).json["ok"]
    rows = {i["key"]: i for i in client.get("/api/library?cat=anime").json["items"]}
    assert rows[key]["status"] == "watched"
    ep = client.get("/api/item?key=" + key + "s1e2").json
    assert ep["ref"] == "tt0807832:s1e2" and ep["manual"]["watched_at"] == "2026-11-22" and ep["siblings"]["prev"]["key"] == key + "s1e1"


def test_a_show_added_as_watched_marks_every_episode(client, fake_tmdb):
    key = _add(client, "show", 2000, "2026-11-01").json["key"]
    manual.fetch_seasons(OWNER, int(key[1:]))
    rows = {i["key"]: i for i in client.get("/api/library?cat=anime").json["items"]}
    assert rows[key]["status"] == "watched" and rows[key]["eps_total"] == 2


def test_never_seen_or_changed_by_another_user(client, fake_tmdb):
    key = _add(client).json["key"]
    g = _guest(client)
    assert g.get("/api/item?key=" + key).status_code == 404
    assert not any(i["key"] == key for i in g.get("/api/library?cat=anime").json["items"])
    assert not any(t["key"] == key for t in g.get("/api/search?q=perfect").json["titles"])
    assert post(g, "/api/manual/watch", {"key": key, "watched": ""}).status_code == 404
    assert post(g, "/api/manual/remove", {"key": key}).status_code == 404
    assert client.get("/api/item?key=" + key).json["manual"]["watched_at"] == "2026-11-20"   # untouched
    assert _add(g).json["ok"]                                                                 # the guest has their own


def test_already_in_the_library_and_bad_input(client, fake_tmdb):
    dune = library.lib["items"]["101"]
    old = dune.get("tmdb")
    dune["tmdb"] = "1"
    try:
        r = _add(client, tid=1)
        assert r.status_code == 409 and r.json["msg"] == "Already in your library"
        res = client.get("/api/manual/search?q=dune").json["results"]
        assert [x["have"] for x in res] == [False, True]
    finally:
        dune["tmdb"] = old
    for body in ({"kind": "book", "tmdb": 1}, {"kind": "movie", "tmdb": "1"}, {"kind": "movie", "tmdb": True}, {"kind": "movie", "tmdb": -4},
                 {"kind": "movie", "tmdb": 10 ** 12}, {"kind": "movie", "tmdb": 5, "watched": "yesterday"}, {"kind": ["movie"], "tmdb": 5}):
        assert post(client, "/api/manual/add", body).status_code == 400, body
    for key in ("", "101", "m", "m1x", "../m1", "m" + "9" * 12, ["m1"]):
        assert post(client, "/api/manual/watch", {"key": key, "watched": ""}).status_code == 404, key
    key = _add(client).json["key"]
    assert post(client, "/api/manual/watch", {"key": key, "watched": "2026-13"}).status_code == 400
    assert client.get("/api/manual/search?q=a").json["results"] == []


def test_rate_limits(client, fake_tmdb, monkeypatch):
    monkeypatch.setattr(manual, "add", lambda who, kind, tid, at: ("m1", None))
    codes = [_add(client, tid=n + 1).status_code for n in range(21)]
    assert codes[:20] == [200] * 20 and codes[20] == 429
    codes = [client.get("/api/manual/search?q=dune%d" % n).status_code for n in range(61)]
    assert codes[:60] == [200] * 60 and codes[60] == 429


def test_anonymous_refused(client):
    a = new_client(client)
    h = {"X-CSRF-Token": a.csrf}
    assert a.get("/api/manual/search?q=dune").status_code == 401
    for path in ("/api/manual/add", "/api/manual/watch", "/api/manual/remove"):
        assert a.post(path, json={"kind": "movie", "tmdb": 1, "key": "m1"}, headers=h).status_code == 401
    assert client.post("/api/manual/add", json={"kind": "movie", "tmdb": 1}).status_code in (400, 403)   # no CSRF token


def test_the_same_title_reaching_the_library_takes_its_place(client, fake_tmdb):
    key = _add(client, tid=777).json["key"]          # Paterson, tt5247022
    assert post(client, "/api/reviews", {"ref": "tt5247022", "key": key, "title": "Quiet", "body": "Poems and buses.", "rating": 8}).json["ok"]
    post(client, "/api/notes", {"key": key, "body": "the dog"})
    items = dict(library.lib["items"])
    items["999"] = dict(items["101"], key="999", title="Paterson", label="Paterson (2016)", imdb="tt5247022", tmdb="777", ref="tt5247022")
    assert manual.absorb(items) == 1
    library.lib["items"]["999"] = items["999"]
    try:
        assert client.get("/api/item?key=" + key).json["key"] == "999"   # 0.9.1: its old address leads there
        it = client.get("/api/item?key=999").json
        assert it["review"]["title"] == "Quiet" and [n["body"] for n in it["notes"]] == ["the dog"]
    finally:
        library.lib["items"].pop("999", None)


def test_the_other_parts_of_the_page_work(client, fake_tmdb, monkeypatch):
    key = _add(client).json["key"]
    for path in ("/api/cast?key=", "/api/item/extra?key="):
        r = client.get(path + key)
        assert r.status_code in (200, 404), (path, r.status_code)
    g = _guest(client, "guestx")
    for path in ("/api/cast?key=", "/api/item/extra?key="):
        r = g.get(path + key)
        assert r.status_code != 500


def test_the_cast_of_a_title_added_by_hand(client, fake_tmdb, monkeypatch):
    """0.9.5: TMDB's, for the show and its seasons too; only for who added it."""
    monkeypatch.setattr(tmdb, "movie_cast", lambda tid: {"cast": [{"name": "Junko Iwao", "role": "Mima", "photo": "/api/tmdb-img?p=/j.jpg"}, {"name": "Rica M", "role": "Rumi", "photo": ""}],
                                                         "directors": ["Satoshi Kon"], "writers": []} if str(tid) == "10494" else {})
    monkeypatch.setattr(tmdb, "tv_cast", lambda tid: [{"name": "Yuto Nakano", "role": "Ginko", "photo": ""}] if str(tid) == "777" else [])
    key = _add(client).json["key"]
    j = client.get("/api/cast?key=" + key).json
    assert [(c["name"], c["img"]) for c in j["cast"]] == [("Junko Iwao", "/api/tmdb-img?p=/j.jpg"), ("Rica M", "/api/person-img?name=Rica%20M")] and j["directors"] == ["Satoshi Kon"]
    show = _add(client, "show", 777).json["key"]
    manual.fetch_seasons(OWNER, int(show[1:]))
    for k in (show, show + "s1"):
        assert [c["name"] for c in client.get("/api/cast?key=" + k).json["cast"]] == ["Yuto Nakano"]
    assert client.get("/api/cast?key=" + key + "9").json["cast"] == []
    assert _guest(client).get("/api/cast?key=" + key).json["cast"] == []
    assert new_client(client).get("/api/cast?key=" + key).status_code == 401


def test_the_banner_views_have_the_picture_of_a_title_added_by_hand(client, fake_tmdb):
    key, bare = _add(client).json["key"], _add(client, tid=5).json["key"]
    want = "/api/tmdb-img?p=/pbb.jpg&s=w780"
    for url in ("/api/library?cat=anime", "/api/library?slim=1&cat=anime", "/api/queue"):
        assert next(i for i in client.get(url).json["items"] if i["key"] == key)["backdrop"] == want, url
    films = client.get("/api/library?cat=movie").json["items"]
    assert next(i for i in films if i["key"] == bare)["backdrop"] == ""                   # none on TMDB: nothing is asked for
    assert all("backdrop" not in i for i in films if not i["f"].get("manual"))             # the library's own go by their key
    assert post(client, "/api/reviews", {"ref": "tt0156887", "key": key, "title": "Mima", "body": "Who is she?", "rating": 9}).json["ok"]
    assert next(r for r in client.get("/api/reviews").json["reviews"] if r["key"] == key)["backdrop"] == want
    assert all(i["key"] != key for i in _guest(client).get("/api/library?cat=anime").json["items"])   # still nobody else's


@pytest.fixture
def saga(monkeypatch):
    """A TMDB collection of two movies: Perfect Blue (added by hand in the tests) and one nobody has."""
    from reviewarr import arr, colls
    parts = [{"title": "Perfect Blue", "date": "1997-08-05", "tmdb": 10494, "poster": "/pb.jpg"}, {"title": "Perfect Green", "date": "2099-01-01", "tmdb": 10495, "poster": ""}]
    monkeypatch.setattr(colls, "collection_of", lambda t: {"id": 5, "name": "Blue"} if str(t) == "10494" else {})
    monkeypatch.setattr(colls, "collection", lambda cid, fetch=True: {"name": "Blue", "overview": "x", "parts": parts, "backdrop": "/b.jpg", "poster": ""})
    monkeypatch.setattr(tmdb, "prefetch", lambda ids: None)
    monkeypatch.setattr(arr, "configured", lambda app: False)
    movie = tmdb.movie_info
    monkeypatch.setattr(tmdb, "movie_info", lambda t: dict(movie(t), genres=["Thriller"], countries=[]))   # not an anime here


def test_collections_know_the_movies_added_by_hand(client, fake_tmdb, saga):
    from reviewarr import colls
    g = _guest(client)
    key = _add(client).json["key"]
    mine = client.get("/api/collections?cat=movie").json["items"]
    assert [(c["id"], c["owned"], c["total"], c["watched"]) for c in mine] == [("m5", 1, 2, 1)]
    a, b = client.get("/api/collection?id=m5").json["parts"]
    assert a["key"] == key and a["status"] == "watched" and a["by_hand"] and not a["in_radarr"] and "key" not in b
    assert g.get("/api/collections?cat=movie").json["items"] == []                          # somebody else's never show
    assert not any(p.get("key") for p in g.get("/api/collection?id=m5").json["parts"])
    assert colls.movie_collections(OWNER, by_hand=False) == []                              # Discover: what the servers miss


def test_a_persons_page_knows_them_too(client, fake_tmdb, monkeypatch):
    from reviewarr import extras
    monkeypatch.setattr(extras, "person_full", lambda name: {"name": name, "photo": "", "credits": {"Director": [
        {"kind": "movie", "tmdb": 10494, "title": "Perfect Blue", "poster": "/pb.jpg"}]}})
    key = _add(client).json["key"]
    row = client.get("/api/person/filmography?name=Satoshi").json["credits"]["Director"][0]
    assert row["have"] == "library" and row["link"] == "#/title/" + key
    assert _guest(client).get("/api/person/filmography?name=Satoshi").json["credits"]["Director"][0]["have"] == ""


def test_time_to_review_only_when_marked_watched(client, fake_tmdb):
    from datetime import date, timedelta
    from reviewarr import notify
    from reviewarr.db import get_prefs, set_prefs
    p = get_prefs(OWNER)
    p.setdefault("notify", {})["since"] = (date.today() - timedelta(days=20)).isoformat() + "T00:00:00+00:00"
    set_prefs(OWNER, p)

    def told():
        notify.due_for(OWNER)
        return [n["title"] for n in client.get("/api/notices").json["items"] if "Perfect Blue" in n["title"]]
    key = _add(client, watched="").json["key"]
    assert told() == []                                                                      # added, not watched: nothing to review
    post(client, "/api/manual/watch", {"key": key, "watched": date.today().isoformat()})
    assert told() == []                                                                      # the days of the rule first
    post(client, "/api/manual/watch", {"key": key, "watched": (date.today() - timedelta(days=5)).isoformat()})
    assert told() == ["Time to review Perfect Blue (1997)?"] and told() == ["Time to review Perfect Blue (1997)?"]   # once
    other = _add(client, tid=777, watched=(date.today() - timedelta(days=5)).isoformat()).json["key"]
    post(client, "/api/reviews", {"ref": "tt5247022", "key": other, "title": "Q", "body": "Poems.", "rating": 8})
    notify.due_for(OWNER)
    assert not any("Paterson" in n["title"] for n in client.get("/api/notices").json["items"])   # reviewed already
