"""0.9.5: the Library list without its empty values (slimlist.py), and no list at all when the page has it already."""
import fakelib
from conftest import login, new_client, post
from reviewarr import library


def _unpack(j):
    """What libUnpack of static/library.js does."""
    out = []
    for p in j["items"]:
        d = dict(j["base"], **p)
        label = "%s (%s)" % (d["title"], d["year"]) if d["year"] else d["title"]
        d.setdefault("label", label)
        d.setdefault("short", d["label"])
        d.setdefault("released", str(d["year"]) if d["year"] else "")
        d.setdefault("aud_txt", "" if d["aud"] is None else str(d["aud"]))
        d.setdefault("poster", "/api/img/%s/poster?v=0" % d["key"])
        out.append(d)
    return out


def _slim(c, cat="movie", have=""):
    return c.get("/api/library?slim=1&cat=%s&have=%s" % (cat, have)).json


def test_the_list_is_the_same_and_lighter(client):
    items = fakelib.install(library)
    items["104"].update(year=None, title="A title without a year", aud={"rt": 70})
    items["102"].update(aud={"imdb": 7.0})
    for cat in ("movie", "show", "anime"):
        full, slim = client.get("/api/library?cat=" + cat), client.get("/api/library?slim=1&cat=" + cat)
        assert full.json["items"] and _unpack(slim.json) == full.json["items"], cat
        assert len(slim.data) < len(full.data) * .75 or cat != "movie"
        assert set(full.json) == {"items"}   # without slim nothing changes


def test_the_same_list_is_not_sent_twice(client):
    items = fakelib.install(library)
    mark = _slim(client)["mark"]
    assert _slim(client, have=mark) == {"same": True, "mark": mark}
    items["104"]["title"] = "Another title"
    j = _slim(client, have=mark)
    assert "same" not in j and j["mark"] != mark and any(i["title"] == "Another title" for i in j["items"])
    assert "same" not in _slim(client, "show", mark) and "same" not in _slim(client, have="x" * 5000)


def test_each_user_has_their_own_list(client):
    items = fakelib.install(library)
    assert new_client(client).get("/api/library?slim=1").status_code == 401
    mark = _slim(client)["mark"]
    post(client, "/api/reviews", {"ref": items["104"]["ref"], "key": "104", "title": "", "body": "", "rating": 7})
    post(client, "/api/users", {"username": "guest", "password": "Passw0rd!x", "role": "user"})
    g = new_client(client)
    login(g, "guest", "Passw0rd!x")
    j = _slim(g, have=_slim(client, have=mark)["mark"])   # the mark of somebody else's list opens nothing
    assert "same" not in j and not any(i.get("my_rating") or i.get("reviewed") for i in j["items"])
