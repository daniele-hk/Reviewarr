"""0.9.0: a cast where only some people have a photo on the server: the others take theirs from TMDB, one by one."""
import pytest

from conftest import new_client


@pytest.fixture()
def cast(client, monkeypatch):
    from reviewarr import images, routes, tmdb
    monkeypatch.setattr(routes, "_cast_data", lambda item: {"cast": [{"name": "Al Pacino", "role": "Hanna", "thumb": "/a/1"}, {"name": "Val Kilmer", "role": "Chris", "thumb": ""},
                                                                     {"name": "Amy & Co/Ltd", "role": "Eady", "thumb": ""}], "directors": ["Michael Mann"]})
    monkeypatch.setattr(routes, "_people_photos", lambda: {})
    monkeypatch.setattr(images, "get_person", lambda url: None)
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(tmdb, "movie_cast", lambda tid: {"cast": [{"name": "Val Kilmer", "role": "Chris", "photo": "/api/tmdb-img?p=/v.jpg"}, {"name": "Al Pacino", "role": "", "photo": "/api/tmdb-img?p=/no.jpg"}]})
    from reviewarr.library import lib
    was, lib["items"]["101"]["tmdb"] = lib["items"]["101"].get("tmdb"), "949"
    yield client
    lib["items"]["101"]["tmdb"] = was


def test_each_missing_photo_is_looked_for(cast):
    got = [c["img"] for c in cast.get("/api/cast?key=101").json["cast"]]
    assert got == ["/api/cast-img/101/0", "/api/tmdb-img?p=/v.jpg", "/api/person-img?name=Amy%20%26%20Co%2FLtd"]


def test_a_photo_by_name_goes_only_through_the_tmdb_proxy(cast, monkeypatch):
    from reviewarr import tmdb
    for found, where in (({"name": "Amy Brenneman", "photo": "/amy.jpg"}, "/api/tmdb-img?p=/amy.jpg"), ({"name": "Amy Brenneman", "photo": "//evil.example/x.jpg"}, None),
                         ({"name": "Somebody Else", "photo": "/else.jpg"}, None), ({}, None)):
        monkeypatch.setattr(tmdb, "person_search", lambda n, found=found: found)
        r = cast.get("/api/person-img?name=Amy%20Brenneman")
        assert (r.status_code, r.headers.get("Location")) == ((302, where) if where else (404, None))


def test_the_photos_need_a_sign_in(cast):
    for u in ("/api/cast?key=101", "/api/person-img?name=Amy", "/api/cast-img/101/0"):
        assert new_client(cast).get(u).status_code == 401
