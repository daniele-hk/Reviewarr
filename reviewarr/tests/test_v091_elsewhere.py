"""0.9.1 views made away from the servers: their own day, counted in Stats and on the title page beside the
servers' plays; ratings and Details of the titles added by hand; the ratings' pace; impressions kept as a note; the empty
day's words on a Diary page already kept."""
import os
from datetime import date, datetime, timedelta, timezone

import pytest
from conftest import OWNER, new_client, post
from reviewarr import auth, diary, extras, library, manual, mdblist, notes, omdb, routes, stats
from test_v083_manual import _add, _guest, fake_tmdb  # noqa: F401 (the fixture)

ST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "static")


def _read(n):
    with open(os.path.join(ST, n), encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def arrived(client, fake_tmdb):  # noqa: F811
    """Paterson, seen at the cinema on 16 December, then its file reaches the library (key 997)."""
    old = _add(client, tid=777, watched="2026-12-16").json["key"]
    it = dict(library.lib["items"]["101"], key="997", title="Paterson", label="Paterson (2016)", imdb="tt5247022", tmdb="777", ref="tt5247022",
              watched=False, watched_at="")
    manual.absorb(dict(library.lib["items"], **{"997": it}))
    library.lib["items"]["997"] = it
    yield old
    library.lib["items"].pop("997", None)
    from reviewarr.db import db
    with db() as c:
        c.execute("DELETE FROM manual_kept WHERE item_key = '997'")
        c.commit()


# ---------------------------------------------------------------- after the file arrives
def test_the_server_stays_unwatched_and_the_view_counts(client, arrived):
    j = client.get("/api/item?key=" + arrived).json
    assert j["key"] == "997" and j["status"] == "unwatched"                      # the server is never marked
    assert j["plays"]["count"] == 1 and j["plays"]["elsewhere"] == "2026-12-16"
    assert any(i["key"] == "997" for i in routes.queue_items(OWNER))             # still to review
    g = _guest(client, "guestel")
    assert g.get("/api/item?key=" + arrived).status_code == 404                  # another user's old address leads nowhere
    assert "elsewhere" not in (g.get("/api/item?key=997").json["plays"] or {})
    a = new_client(client)
    assert a.get("/api/item?key=" + arrived).status_code == 401


def test_seen_again_at_home_is_one_more(monkeypatch):
    item = {"key": "997", "level": "movie", "minutes": 118}
    monkeypatch.setattr(manual, "seen_elsewhere", lambda who, i: "2026-12-16")
    home = {"count": 1, "first": "2027-02-10T21:00:00+00:00", "last": "2027-02-10T21:00:00+00:00", "episodes": 1, "hours": 2}
    monkeypatch.setattr(routes, "item_plays", lambda i: home)
    p = routes.plays_of(OWNER, item)
    assert p["count"] == 2 and p["first"][:10] == "2026-12-16" and p["last"][:10] == "2027-02-10" and home["count"] == 1
    monkeypatch.setattr(routes, "item_plays", lambda i: dict(home, first="2026-12-16T12:00:00+00:00"))
    assert routes.plays_of(OWNER, item)["count"] == 1                             # the same day: the same view
    monkeypatch.setattr(manual, "seen_elsewhere", lambda who, i: "")
    monkeypatch.setattr(routes, "item_plays", lambda i: home)
    assert routes.plays_of(OWNER, item) == home


def test_the_day_is_changed_only_by_its_owner(client, arrived):
    g = _guest(client, "guestel2")
    assert post(g, "/api/manual/watch", {"key": "997", "watched": "2026-12-01"}).status_code == 404
    assert post(new_client(client), "/api/manual/watch", {"key": "997", "watched": ""}).status_code in (401, 403)
    assert post(client, "/api/manual/watch", {"key": "997", "watched": "1 Dec"}).status_code == 400
    assert post(client, "/api/manual/watch", {"key": "102", "watched": "2026-12-01"}).status_code == 404   # no day to change
    assert post(client, "/api/manual/watch", {"key": "997", "watched": "2026-12-15"}).json["ok"]
    assert manual.seen_elsewhere(OWNER, library.lib["items"]["997"]) == "2026-12-15"
    assert post(client, "/api/manual/watch", {"key": "997", "watched": ""}).json["ok"]
    assert manual.seen_elsewhere(OWNER, library.lib["items"]["997"]) == ""
    assert "manual_moved" in auth.USER_TABLES


# ---------------------------------------------------------------- Stats
def test_stats_count_the_view_only_in_your_own_history(client, arrived, monkeypatch):
    monkeypatch.setattr(stats, "collect_plays", lambda uid="", since=0: ([], "tautulli"))
    monkeypatch.setattr(diary, "whose", lambda me=None: "plex:1|7")
    d = stats.dashboard(OWNER, "2026", "7|plex:1")
    assert d["kpis"]["movies"] == 1 and any(x["d"] == "2026-12-16" for x in d["heat"]["days"])
    assert d["habits"]["hours"] == [] and all(p["n"] == 0 for p in d["habits"]["parts"])   # a day, never an hour
    assert stats.dashboard(OWNER, "2026", "9")["kpis"]["movies"] == 0              # another person's history
    assert stats.month_summary(OWNER, "7|plex:1")


def test_stats_know_a_title_still_added_by_hand(client, fake_tmdb, monkeypatch):  # noqa: F811
    key = _add(client, tid=777, watched="2026-12-16").json["key"]
    try:
        monkeypatch.setattr(stats, "collect_plays", lambda uid="", since=0: ([], "tautulli"))
        monkeypatch.setattr(diary, "whose", lambda me=None: "")
        d = stats.dashboard(OWNER, "2026", "")
        assert d["kpis"]["movies"] == 1 and any(g["name"] == "Drama" for g in d["genres"])
    finally:
        manual.remove(OWNER, key)


def test_the_same_film_on_the_same_day_is_one_view(client, arrived):
    at = datetime(2026, 12, 16, 21, tzinfo=timezone.utc)
    play = {"dt": at, "kind": "movie", "top": "997", "ep": "997", "secs": 60, "label": "Paterson"}
    n = lambda plays: sum(1 for p in diary.with_elsewhere(plays, OWNER) if p["top"] == "997")  # noqa: E731
    assert n([play]) == 1 and n([dict(play, dt=at + timedelta(days=9))]) == 2


# ---------------------------------------------------------------- Details and ratings of a title added by hand
def test_details_of_a_title_added_by_hand(client, fake_tmdb, monkeypatch):  # noqa: F811
    key = _add(client, tid=777).json["key"]
    try:
        monkeypatch.setattr(extras, "item_extra", lambda i, page=None: {"details": [["Writers", i["title"]]], "facts": []})
        monkeypatch.setattr(extras, "releases_row", lambda i, r: None)
        assert client.get("/api/item/extra?key=" + key).json["details"] == [["Writers", "Paterson"]]
        assert _guest(client, "guestel3").get("/api/item/extra?key=" + key).json["details"] == []
        assert new_client(client).get("/api/item/extra?key=" + key).status_code == 401
    finally:
        manual.remove(OWNER, key)


def test_ratings_of_titles_added_by_hand_are_read_again(client, fake_tmdb, monkeypatch):  # noqa: F811
    key = _add(client, tid=777).json["key"]
    try:
        assert [(i["imdb"], i["tmdb"]) for i in manual.everyone()] == [("tt5247022", "777")]
        assert all("owner" not in i for i in manual.everyone())
        assert "imdb:tt5247022" in [ck for ck, _ in mdblist.todo()] and "tt5247022" in omdb.todo()
    finally:
        manual.remove(OWNER, key)


def test_nearly_due_titles_share_the_request(client, monkeypatch):
    sent, now_ = [], datetime.now(timezone.utc)
    soon = (now_ - timedelta(hours=20)).isoformat(timespec="seconds")
    monkeypatch.setattr(mdblist, "key", lambda: "k")
    monkeypatch.setattr(mdblist, "_save", lambda: None)
    monkeypatch.setattr(mdblist, "_anilist_step", lambda at, stamp: 0)
    monkeypatch.setattr(mdblist, "_episode_step", lambda stamp: 0)
    monkeypatch.setattr(mdblist, "batch", lambda prov, kind, ids, k=None: sent.append(list(ids)) or [])
    new = {str(n): {"key": str(n), "level": "movie", "imdb": "tt900000%d" % n, "released": (date.today() - timedelta(days=40)).isoformat()} for n in (1, 2)}
    monkeypatch.setitem(library.lib, "items", new)
    mdblist._ensure()
    monkeypatch.setitem(mdblist.state, "until", 0.0)
    e = {"r": {"imdb": [7, 1]}}
    monkeypatch.setitem(mdblist.state, "items", {"imdb:tt9000001": dict(e, f=(now_ - timedelta(hours=25)).isoformat()), "imdb:tt9000002": dict(e, f=soon)})
    mdblist.refresh()
    assert sent == [["tt9000001", "tt9000002"]]                                  # one request, not two
    mdblist.refresh()
    assert len(sent) == 1
    mdblist.state["items"]["imdb:tt9000002"]["f"] = soon
    mdblist.refresh()
    assert len(sent) == 1                                                        # nothing due: nothing leaves


def test_a_page_asks_again_when_its_ratings_are_old(monkeypatch):
    monkeypatch.setattr(mdblist, "key", lambda: "k")
    monkeypatch.setattr(mdblist, "_kick", lambda: None)
    monkeypatch.setattr(mdblist, "_asked", {})
    mdblist._ensure()
    out = {"external": True, "key": "tmdb:movie:5", "level": "movie", "imdb": "tt9100001", "released": date.today().isoformat()}
    e = {"r": {"imdb": [7.9, 10]}, "f": (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(timespec="seconds")}
    monkeypatch.setitem(mdblist.state["items"], "imdb:tt9100001", e)
    j = mdblist.for_item(out)
    assert j["pending"] and j["src"]["imdb"]["v"] == 7.9 and mdblist._asked_todo() == [("imdb:tt9100001", ("imdb", "movie", "tt9100001"))]
    monkeypatch.setitem(mdblist.state["items"], "imdb:tt9100001", dict(e, f=(datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat(timespec="seconds")))
    assert not mdblist._asked_todo() and "pending" not in mdblist.for_item(out)


def test_omdb_reads_new_titles_every_week():
    today = date(2026, 12, 19)
    age = lambda n: omdb.interval({"released": (today - timedelta(days=n)).isoformat()}, {}, today).days  # noqa: E731
    assert [age(5), age(90), age(91), age(700), age(4000)] == [7, 7, 30, 90, 365]


# ---------------------------------------------------------------- impressions, and the Diary
def test_the_impressions_note_is_not_sent_twice(client):
    i = library.lib["items"]["103"]
    for t in ("Slow start", "The dog"):
        notes.save(OWNER, i, t)
    try:
        assert "Slow start" not in notes.for_ai(OWNER, i["ref"], "Slow start ") and "The dog" in notes.for_ai(OWNER, i["ref"], "Slow start")
        assert "Slow start" in notes.for_ai(OWNER, i["ref"])
    finally:
        notes.clear(OWNER, i["ref"])


def test_nothing_yet_today_goes_when_the_day_has_something():
    def page():
        return {"items": [{"k": "fact", "text": "Nothing yet today"}, {"k": "fact", "text": "A year ago: Heat"},
                          {"k": "text", "text": "Nothing yet today"}, {"k": "eps", "id": "e:1"}]}
    d, today = date(2026, 12, 16), date(2026, 12, 19)
    p = page()
    diary.drop_empty(p, d, 0, today)
    assert [i["k"] for i in p["items"]] == ["fact", "text", "eps"] and p["items"][0]["text"] == "A year ago: Heat"
    p = page()
    diary.drop_empty(p, d, 1, today)                                             # over, and really empty
    assert p["items"][0]["text"] == "Nothing on that day" and p["items"][2]["text"] == "Nothing yet today"
    p = page()
    diary.drop_empty(p, today, 1, today)
    assert p == page()                                                           # still today, still empty


def test_one_calendar_everywhere():
    html, man, ny = _read("index.html"), _read("manual.js"), _read("notyet.js")
    assert html.index("/static/datepick.js") < html.index("/static/app.js")
    assert "function datePicker" in _read("datepick.js") and "function datePicker" not in _read("app.js")
    assert 'type="date"' not in man + ny and "datePicker(" in man and "datePicker(" in ny
    assert "toISOString().slice(0, 10)" not in man                                # the user's own day, not the UTC one
