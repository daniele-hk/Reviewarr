"""0.9.9: directors and actors in the search at the top, from the library alone."""
from reviewarr import tmdb
from reviewarr.library import lib


def _cast(monkeypatch, rows):
    keys = [k for k, i in lib["items"].items() if i["level"] == "movie"]
    for k in lib["items"]:
        monkeypatch.setitem(lib["items"][k], "directors", [])
        monkeypatch.setitem(lib["items"][k], "actors", [])
    for k, (d, a) in zip(keys, rows):
        monkeypatch.setitem(lib["items"][k], "directors", d)
        monkeypatch.setitem(lib["items"][k], "actors", a)


def test_people_are_found(client, monkeypatch):
    monkeypatch.setattr(tmdb, "person_search", lambda *a, **k: 1 / 0)   # the search itself asks nothing outside
    _cast(monkeypatch, [(["Ann Marlow"], ["Ann Marlow", "Otto Marlowe"]), (["Ann Marlow"], ["Zoe Ann Bell"]), ([], ["Jo <b>Marlow</b>"]), ([], ["Kim Marlowski"])])
    r = client.get("/api/search?q=marlow").json["people"]
    assert [p["name"] for p in r][0] == "Ann Marlow" and len(r) == 3   # at most three, who has more titles first
    assert r[0] == {"name": "Ann Marlow", "role": "Director", "count": 2, "img": "/api/person-img?name=Ann%20Marlow"}   # director and actor of one title: one title
    assert client.get("/api/search?q=bell").json["people"][0]["role"] == "Actor"
    assert client.get("/api/search?q=ma").json["people"] == [] and client.get("/api/search?q=m").json["people"] == []
    assert client.get("/api/search?q=zzzz").json["people"] == []


def test_a_name_that_starts_so_comes_first(client, monkeypatch):
    _cast(monkeypatch, [([], ["Carmen Ray"]), ([], ["Carmen Ray"]), ([], ["Menno Vos"])])
    assert [p["name"] for p in client.get("/api/search?q=men").json["people"]] == ["Menno Vos", "Carmen Ray"]


def test_the_search_needs_a_sign_in(client, anon):
    r = anon.get("/api/search?q=marlow")
    assert r.status_code == 401 and "people" not in (r.json or {})
