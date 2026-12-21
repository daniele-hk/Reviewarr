from conftest import OWNER  # noqa: E402
import io
from urllib.parse import parse_qs, urlsplit

from conftest import post
from reviewarr import library, notify, tmdb

HOOK = "https://discord.com/api/webhooks/123456789012/abcdefghijklmnopqrstuvwxyz_ABCDEF-123"
INFO = {"tmdb": 77, "title": "Marty Supreme", "original": "Marty Supreme", "lang": "en", "year": 2025, "released": "2025-12-25",
        "overview": "Ping pong.", "poster": "/p.jpg", "backdrop": "/b.jpg", "genres": ["Drama"], "minutes": 149,
        "directors": ["Josh Safdie"], "actors": [], "imdb": "tt32916440", "trailer": {"key": "abcdef12345", "name": "Official Trailer", "lang": "en"}, "vote": 8}


def test_icon_address_and_no_apprise_logo():
    url, _ = notify.build_url("discord", {"webhook": HOOK, "icon": "https://example.org/i.png"}, False)
    q = parse_qs(urlsplit(url).query)
    assert q == {"avatar": ["yes"], "avatar_url": ["https://example.org/i.png"]}
    url, _ = notify.build_url("ntfy", {"topic": "abc", "icon": ""}, False)
    assert parse_qs(urlsplit(url).query) == {"image": ["no"]}
    for bad in ("http://example.org/i.png", "javascript:alert(1)", "file:///etc/passwd"):
        try:
            notify.build_url("discord", {"webhook": HOOK, "icon": bad}, False)
            assert False, bad
        except notify.ChannelError:
            pass


def test_channel_icon_endpoints(client, monkeypatch):
    cid = post(client, "/api/notify/channels", {"kind": "discord", "fields": {"webhook": HOOK}}).json["id"]
    assert post(client, "/api/notify/channels/icon", {"id": cid, "url": "https://example.org/x.png"}).json["ok"]
    assert "avatar_url=https" in notify.channel_url(OWNER, cid)["url"]
    sent = []

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"{}"
    import reviewarr.util as util
    monkeypatch.setattr(util, "urlopen", lambda req, timeout: sent.append(req) or Resp())
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 100
    r = client.post("/api/notify/channels/icon", data={"id": str(cid), "file": (io.BytesIO(png), "i.png")},
                    headers={"X-CSRF-Token": client.csrf}, content_type="multipart/form-data")
    assert r.json["ok"] and sent[0].get_method() == "PATCH" and sent[0].full_url.endswith("/123456789012/abcdefghijklmnopqrstuvwxyz_ABCDEF-123")
    u = notify.channel_url(OWNER, cid)["url"]
    assert "avatar=no" in u and "avatar_url" not in u
    r = client.post("/api/notify/channels/icon", data={"id": str(cid), "file": (io.BytesIO(b"<svg onload=x>"), "i.svg")},
                    headers={"X-CSRF-Token": client.csrf}, content_type="multipart/form-data")
    assert r.status_code == 400
    page = client.get("/api/notify").get_data(as_text=True)
    assert "abcdefghijklmnop" not in page


def test_trailer_in_the_original_language():
    vids = [{"site": "YouTube", "type": "Trailer", "key": "enTrailer01", "iso_639_1": "en", "official": True},
            {"site": "YouTube", "type": "Trailer", "key": "itTrailer01", "iso_639_1": "it", "official": True},
            {"site": "YouTube", "type": "Teaser", "key": "frTeaser001", "iso_639_1": "fr", "official": True},
            {"site": "YouTube", "type": "Trailer", "key": "frFanMade01", "iso_639_1": "fr", "official": False},
            {"site": "YouTube", "type": "Trailer", "key": "frOfficial1", "iso_639_1": "fr", "official": True}]
    assert tmdb._pick_trailer(vids, "fr")["key"] == "frOfficial1"
    assert tmdb._pick_trailer(vids, "ja")["key"] == "enTrailer01"
    assert tmdb._pick_trailer([{"site": "Vimeo", "type": "Trailer", "key": "x" * 10}], "en") is None


def test_movie_in_radarr_has_its_own_page_and_review(client, monkeypatch):
    monkeypatch.setattr(tmdb, "movie_info", lambda tid: INFO if str(tid) == "77" else {})
    j = client.get("/api/item?key=tmdb:movie:77").json
    assert j["found"] and j["external"] and j["label"] == "Marty Supreme (2025)" and j["poster"].startswith("/api/tmdb-img?p=/p.jpg")
    assert any(l["id"] == "trailer" for l in j["links"]) and not any(l["id"] == "plex" for l in j["links"])
    assert j["follow"]["kind"] == "movie"
    r = post(client, "/api/reviews", {"ref": "tt32916440", "key": "tmdb:movie:77", "title": "Fast", "body": "Very fast.", "rating": 8})
    assert r.json["ok"] and r.json["review"]["plex_key"] == "tmdb:movie:77"
    assert client.get("/api/item?ref=tt32916440").json["review"]["title"] == "Fast"
    assert client.get("/api/item?key=tmdb:movie:78").status_code == 404
    assert client.get("/api/item?key=tmdb:movie:../../x").status_code == 404
    # once it reaches the library, the library item wins
    library.lib["items"]["104"]["tmdb"] = "77"
    assert client.get("/api/item?key=tmdb:movie:77").json["key"] == "104"
