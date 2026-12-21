from conftest import OWNER  # noqa: E402
import io
from datetime import date, timedelta

from conftest import post
from reviewarr import library, notify, tmdb
from reviewarr.tmdb import tmdb_cache

HOOK = "https://discord.com/api/webhooks/123456789012/abcdefghijklmnopqrstuvwxyz_ABCDEF-123"
SOON = (date.today() + timedelta(days=20)).isoformat()
INFO = {"tmdb": 77, "title": "Sunrise", "year": 2026, "released": SOON, "overview": "", "poster": "/p.jpg", "backdrop": "",
        "genres": [], "minutes": 120, "directors": [], "actors": [], "imdb": "tt1234567", "trailer": None}


def test_follow_from_the_page_of_a_movie_only_in_radarr(client, monkeypatch):
    monkeypatch.setattr(tmdb, "movie_info", lambda tid: INFO if str(tid) == "77" else {})
    monkeypatch.setattr(tmdb, "release_dates", lambda tid: {})
    j = client.get("/api/item?key=tmdb:movie:77").json
    assert j["follow"]["can"] and j["follow"]["tmdb"] == "77"
    r = post(client, "/api/follow", {"key": "tmdb:movie:77", "kind": "movie", "title": "Sunrise"})
    assert r.json["ok"], r.json
    assert client.get("/api/item?key=tmdb:movie:77").json["follow"]["on"]


def test_follow_only_where_something_is_still_to_come(client, monkeypatch):
    monkeypatch.setattr(tmdb, "release_dates", lambda tid: {})
    library.lib["items"]["101"]["tmdb"] = "5"     # released in 2024, nothing ahead
    assert not client.get("/api/item?key=101").json["follow"]["can"]
    monkeypatch.setattr(tmdb, "release_dates", lambda tid: {"US": {"4": SOON}})   # a digital release ahead
    assert client.get("/api/item?key=101").json["follow"]["can"]
    tmdb_cache["shows"]["tt14452776"] = {"status": "Ended"}
    assert not client.get("/api/item?key=200").json["follow"]["can"]
    tmdb_cache["shows"]["tt14452776"] = {"status": "Returning Series"}
    assert client.get("/api/item?key=200").json["follow"]["can"]
    tmdb_cache["shows"].pop("tt14452776")


def test_mute_keeps_the_title_followed_but_quiet(client, monkeypatch):
    monkeypatch.setattr(tmdb, "release_dates", lambda tid: {"IT": {"3": date.today().isoformat()}})
    monkeypatch.setattr(tmdb, "movie_info", lambda tid: {"imdb": "tt7654321"})
    post(client, "/api/follow", {"kind": "movie", "tmdb": "88", "title": "Loud"})
    fk = notify.follows(OWNER)[0]["fkey"]
    assert post(client, "/api/follow/mute", {"fkey": fk, "days": 7}).json["muted"]
    assert notify.due_for(OWNER) == 0
    items = client.get("/api/follows").json["items"]
    assert items[0]["muted_now"] and items[0]["imdb"] == "tt7654321" and items[0]["link"] == "#/title/tmdb:movie:88"
    post(client, "/api/follow/mute", {"fkey": fk, "days": 0})
    assert notify.due_for(OWNER) == 1
    assert post(client, "/api/follow/mute", {"fkey": fk, "days": 3}).status_code == 400


def test_uploaded_icon_is_shown_to_its_owner(client, monkeypatch):
    cid = post(client, "/api/notify/channels", {"kind": "discord", "fields": {"webhook": HOOK}}).json["id"]

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"{}"
    import reviewarr.util as util
    monkeypatch.setattr(util, "urlopen", lambda req, timeout: Resp())
    png = b"\x89PNG\r\n\x1a\n" + b"1" * 50
    client.post("/api/notify/channels/icon", data={"id": str(cid), "file": (io.BytesIO(png), "i.png")},
                headers={"X-CSRF-Token": client.csrf}, content_type="multipart/form-data")
    assert client.get("/api/notify").json["channels"][0]["icon"]
    r = client.get("/api/notify/channels/%d/icon" % cid)
    assert r.status_code == 200 and r.data == png
    r.close()
    assert client.get("/api/notify/channels/999/icon").status_code == 404
    post(client, "/api/notify/channels/delete", {"id": cid})
    assert notify.icon_file(cid)[0] is None
