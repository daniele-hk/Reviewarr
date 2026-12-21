import json
import os

from conftest import TMP, post
from reviewarr import library, plex, routes


def test_person_page(client):
    for k in ("101", "102"):
        library.lib["items"][k]["directors"] = ["Denis Villeneuve"]
    library.lib["items"]["105"]["actors"] = ["Denis Villeneuve"]
    ref = library.lib["items"]["101"]["ref"]
    post(client, "/api/reviews", {"ref": ref, "key": "101", "title": "T", "body": "B", "rating": 9})
    p = client.get("/api/person?name=denis villeneuve").json
    assert p["found"] and p["name"] == "Denis Villeneuve" and p["count"] == 3
    assert p["roles"] == ["Actor", "Director"] and p["best_key"] == "101" and p["reviewed"] == 1
    assert p["photo"].startswith("/api/person-img?name=Denis")
    assert client.get("/api/person?name=Nobody At All").status_code == 404


def test_person_photo_comes_from_the_cast(client, monkeypatch):
    library.lib["items"]["101"]["directors"] = ["Jane Director"]
    monkeypatch.setattr(plex, "configured", lambda: True)
    monkeypatch.setattr(plex, "cast_of", lambda key: {"cast": [], "crew": [{"name": "Jane Director", "job": "Director", "thumb": "https://metadata-static.plex.tv/j.jpg"}],
                                                       "directors": ["Jane Director"], "writers": [], "studio": ""})
    monkeypatch.setattr(plex, "fetch_image", lambda url, w, h: b"\xff\xd8\xffjane")
    routes._people["at"] = 0
    r = client.get("/api/person-img?name=Jane%20Director")
    assert r.status_code == 200 and r.data == b"\xff\xd8\xffjane"
    r.close()
    assert client.get("/api/person-img?name=").status_code == 404
