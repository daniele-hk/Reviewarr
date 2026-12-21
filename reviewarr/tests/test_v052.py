from conftest import OWNER  # noqa: E402
from datetime import date

from reviewarr import colls, library, lists


def test_a_theme_does_not_repeat_titles_for_a_month():
    pool = [{"key": str(n)} for n in range(60)]   # 5 weeks of 12
    weeks = [{i["key"] for i in lists.rotate(pool, "theme0", w)} for w in range(5)]
    assert all(len(w) == 12 for w in weeks)
    assert len(set().union(*weeks)) == 60          # every title once before any comes back
    assert lists.rotate(pool, "theme0", 2) == lists.rotate(pool, "theme0", 2)   # stable for the whole period
    assert lists.rotate(pool, "theme0", 5) != lists.rotate(pool, "theme0", 0)   # a new order in the next cycle


def test_daily_lists(client):
    secs = lists.daily(OWNER, date(2026, 11, 16))   # a Monday
    assert secs and secs[-1]["id"] == "different"
    assert any(s["title"].startswith("Monday") for s in secs) or all(s["id"] != "theme" for s in secs)
    r = client.get("/api/news?part=daily").json
    assert "sections" in r


def test_seasonal_lists_come_before_their_day():
    ids = lambda d: [s["id"] for s in lists.seasons_now(d)]   # noqa: E731
    assert "halloween" in ids(date(2026, 10, 20)) and "halloween" not in ids(date(2026, 11, 2))
    assert "christmas" in ids(date(2026, 12, 3)) and "newyear" in ids(date(2026, 12, 29))
    assert "mother" in ids(date(2026, 5, 7)) and lists._nth(2026, 5, 6, 2) == date(2026, 5, 10)
    assert lists._easter(2026) == date(2026, 4, 5) and "easter" in ids(date(2026, 4, 1))
    assert "friday13" in ids(date(2026, 11, 12))          # Friday 13 November 2026
    assert ids(date(2026, 3, 3)) == []


def test_daily_lists_with_seasons_on_top(client, monkeypatch):
    item = dict(library.lib["items"]["101"])
    monkeypatch.setitem(library.lib["items"], "101", dict(item, genres=["Horror"], summary="A haunted house."))
    secs = lists.daily(OWNER, date(2026, 10, 25))
    assert secs[0]["id"] == "season-halloween" and secs[0]["items"][0]["link"] == "#/title/101"
    assert secs[0]["items"][0]["have"] == "" and "rate" in secs[0]["items"][0]


def test_faces_of_a_collection(monkeypatch):
    monkeypatch.setattr(colls, "collection", lambda cid, fetch=True: {"parts": [{"tmdb": 1}, {"tmdb": 2}, {"tmdb": 3}]})
    ppl = {1: [("Danny Boyle", "Director"), ("Cillian Murphy", "Actor")], 2: [("Alex Garland", "Writer"), ("Rose Byrne", "Actor")],
           3: [("Danny Boyle", "Director"), ("Alex Garland", "Writer"), ("Cillian Murphy", "Actor")]}
    monkeypatch.setattr(colls.tmdb, "movie_info", lambda t: {"people": [{"name": n, "role": r, "photo": ""} for n, r in ppl[t]]})
    f = colls.faces(1)
    assert [x["name"] for x in f][:3] == ["Danny Boyle", "Alex Garland", "Cillian Murphy"] and f[0]["n"] == 2
    assert [x["name"] for x in f][3:] == ["Rose Byrne"]   # 0.5.3: filled with the leads of single movies
