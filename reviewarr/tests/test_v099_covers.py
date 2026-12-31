"""0.9.9: Library care shows the cover of a title that is not in the library yet, also when it was added by hand (no
poster is kept then): the picture Radarr / Sonarr have. Only pictures of their public sites, through Reviewarr."""
from datetime import datetime

from conftest import OWNER, OWNER_PW, post
from reviewarr import arr, care
from reviewarr.db import db
from test_v089_care import world  # noqa: F401

TMDB = "https://image.tmdb.org/t/p/original/jump24.jpg"


def _add(tmdb_id, title, poster=""):
    with db() as c:
        c.execute("INSERT INTO care_added (kind, ext_id, tmdb, app, arr_id, title, poster, owner, source, at) VALUES ('movie', ?, ?, 'radarr', ?, ?, ?, ?, 'Add to Radarr', ?)",
                  (tmdb_id, str(tmdb_id), tmdb_id, title, poster, OWNER, datetime.now().isoformat(timespec="seconds")))
        c.commit()


def test_care_status_carries_only_pictures_of_the_known_sites(monkeypatch):
    movies = [{"id": 1, "tmdbId": 11, "images": [{"coverType": "poster", "remoteUrl": TMDB}]},
              {"id": 2, "tmdbId": 12, "images": [{"coverType": "poster", "remoteUrl": "http://192.168.1.5/secret.jpg"}]},
              {"id": 3, "tmdbId": 13}]
    series = [{"id": 4, "tvdbId": 21, "images": [{"coverType": "poster", "remoteUrl": "https://artworks.thetvdb.com/banners/posters/21.jpg"}]}]
    monkeypatch.setattr(arr, "_get", lambda app, path, **k: movies if app == "radarr" else series)
    got = arr.care_status("radarr")
    assert got[11]["poster"] == "/api/arr-img?u=https%3A%2F%2Fimage.tmdb.org%2Ft%2Fp%2Fw342%2Fjump24.jpg"
    assert got[12]["poster"] == "" and got[13]["poster"] == ""
    assert arr.care_status("sonarr")[21]["poster"].startswith("/api/arr-img?u=https%3A%2F%2Fartworks.thetvdb.com")


def test_a_title_added_by_hand_has_its_cover_before_and_after_the_delete(client, world):  # noqa: F811
    pic = "/api/arr-img?u=https%3A%2F%2Fimage.tmdb.org%2Ft%2Fp%2Fw342%2Fjump24.jpg"
    world["status"][11]["poster"] = world["status"][12]["poster"] = pic
    _add(11, "By hand")
    _add(12, "From a list", "/kept.jpg")
    _add(13, "Nothing known")
    covers = {t["title"]: t["poster"] for t in client.get("/api/care").json["titles"]}
    care._status_cache["val"] = None
    world["status"][13]["has_file"] = False
    rows = {t["title"]: t for t in client.get("/api/care").json["titles"]}
    assert "not downloaded yet" in rows["Nothing known"]["protected"] and rows["Nothing known"]["has_file"] is False   # still protected
    assert not any("not downloaded yet" in rows[n]["protected"] for n in ("By hand", "From a list"))
    assert covers == {"By hand": pic, "From a list": "/api/tmdb-img?p=/kept.jpg", "Nothing known": ""}
    e = next(x for x in care.entities() if x["title"] == "By hand")
    assert care._pic(e["poster"]) == pic and care._pic("https://elsewhere.example/x.jpg") == "" and care._pic("") == ""
    r = post(client, "/api/care/unlock", {"password": OWNER_PW})
    assert r.json["ok"], r.json
    assert post(client, "/api/care/delete", {"refs": [e["ref"]]}).json["ok"]
    assert [x["poster"] for x in client.get("/api/care/history").json["items"] if x["title"] == "By hand"] == [pic]


def test_to_review_searches_on_the_computer_too_and_other_months_are_named():
    static = __import__("pathlib").Path(arr.__file__).parents[1] / "static"
    queue, cal, css = [(static / n).read_text(encoding="utf-8") for n in ("queue.js", "calendar.js", "app.css")]
    assert queue.count('id="qq"') == 2 and "phone ? queueQ" not in queue   # the phone's row and the computer's
    assert '(out ? " " + d.toLocaleDateString(undefined, { month: "short" }) : "")' in cal
    assert ".calgrid .cd.out:is(:hover,:focus-within)>*{opacity:1}" in css
