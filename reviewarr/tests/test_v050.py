from conftest import OWNER  # noqa: E402
import os
from datetime import date, timedelta

from conftest import post
from reviewarr import library, news, notify, tmdb
from reviewarr.tmdb import tmdb_cache

SOON = (date.today() + timedelta(days=40)).isoformat()


def test_review_keeps_the_original_date(client):
    ref = library.lib["items"]["101"]["ref"]
    r = post(client, "/api/reviews", {"ref": ref, "key": "101", "title": "T", "body": "B", "rating": 8, "written": "2019-03-02"})
    assert r.json["review"]["created"].startswith("2019-03-02")
    r = post(client, "/api/reviews", {"ref": ref, "key": "101", "title": "T2", "body": "B", "rating": 8, "written": "2019-03-02"})
    assert r.json["review"]["created"].startswith("2019-03-02") and r.json["review"]["title"] == "T2"
    future = (date.today() + timedelta(days=2)).isoformat()
    assert post(client, "/api/reviews", {"ref": ref, "key": "101", "title": "T", "body": "B", "written": future}).status_code == 400


def test_release_steps_can_be_chosen(client, monkeypatch):
    today = date.today().isoformat()
    monkeypatch.setattr(tmdb, "release_dates", lambda tid: {"US": {"3": "2020-01-01", "4": today, "5": today}})
    monkeypatch.setattr(tmdb, "movie_info", lambda tid: {"imdb": ""})
    post(client, "/api/follow", {"kind": "movie", "tmdb": "9", "title": "Nine"})
    fk = notify.follows(OWNER)[0]["fkey"]
    steps = client.get("/api/follows").json["items"][0]["steps"]
    assert [s["what"] for s in steps] == ["Cinema", "Digital", "Physical"] and all(s["on"] for s in steps)
    assert post(client, "/api/follow/steps", {"fkey": fk, "steps": ["digital"]}).json["steps"] == ["digital"]
    titles = []
    monkeypatch.setattr(notify, "add_notice", lambda who, kind, title, *a, **k: titles.append(title) or True)
    notify.due_for(OWNER)
    assert any("digital" in t for t in titles) and not any("disc" in t for t in titles)


def test_follow_a_person(client, monkeypatch):
    monkeypatch.setattr(tmdb, "person_search", lambda name: {"id": 137427, "name": "Denis Villeneuve", "photo": "/p.jpg", "dept": "Directing"})
    monkeypatch.setattr(tmdb, "person_upcoming", lambda pid: [{"tmdb": 1170608, "title": "Dune: Part Three", "date": SOON, "role": "Directed by them", "poster": ""}])
    assert client.get("/api/person/follow?name=Denis Villeneuve").json == {"can": True, "on": False, "id": 137427}
    assert post(client, "/api/person/follow", {"name": "Denis Villeneuve"}).json["on"]
    f = client.get("/api/follows").json["items"][0]
    assert f["kind"] == "person" and f["what"] == "Dune: Part Three" and f["link"].startswith("#/person/")
    assert notify.due_for(OWNER) == 1
    assert "New from Denis Villeneuve" in notify.notices(OWNER)[0][0]["title"]


def test_autofollow_finished_shows_that_continue(client):
    post(client, "/api/notify/rules", {"rules": {"autofollow": {"on": True}}})
    tmdb_cache["shows"]["tt22248376"] = {"status": "Returning Series"}   # Frieren: watched in full
    notify.due_for(OWNER)
    assert any(f["imdb"] == "tt22248376" for f in notify.follows(OWNER))
    tmdb_cache["shows"].pop("tt22248376")


def test_news_from_status_changes(client, monkeypatch, tmp_path):
    monkeypatch.setattr(news, "STATE_PATH", str(tmp_path / "state.json"))
    tmdb_cache["shows"]["tt14452776"] = {"status": "Ended", "next": ""}
    assert news.watch_shows() == 0                    # first check: only a picture
    tmdb_cache["shows"]["tt14452776"] = {"status": "Returning Series", "next": SOON, "next_ep": {"season": 5, "episode": 1}}
    assert news.watch_shows() == 2                    # back, and a date for the new season
    kinds = [n["kind"] for n in client.get("/api/news?part=mine").json["items"]]
    assert sorted(kinds) == ["dated", "renewed"]
    assert news.watch_shows() == 0
    tmdb_cache["shows"].pop("tt14452776")
