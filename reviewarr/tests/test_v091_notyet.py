"""0.9.1 a title not on the media server yet: the cinema while it is on, OMDb asked when its page opens,
and the day it was watched (at the cinema) that stays in the Diary once the file reaches the library."""
import threading
from datetime import date, datetime, timedelta, timezone

from conftest import OWNER, new_client, post
from reviewarr import auth, diary, library, manual, omdb
from reviewarr.routes_media import CINEMA_RUN, cinema_window
from test_v083_manual import _add, _guest, fake_tmdb  # noqa: F401 (the fixture)

TODAY = date(2026, 12, 18)


def test_cinema_window():
    assert cinema_window({"3": "2026-12-25"}, TODAY) == ("2026-12-25", "soon")
    assert cinema_window({"3": "2026-12-17"}, TODAY) == ("2026-12-17", "now")              # opened yesterday
    assert cinema_window({"2": "2026-12-10"}, TODAY) == ("2026-12-10", "now")              # a limited release
    assert cinema_window({"3": "2026-12-01", "4": "2027-02-01"}, TODAY) == ("2026-12-01", "now")   # digital still to come
    assert cinema_window({"3": "2026-09-01", "4": "2026-12-01"}, TODAY) == ("", "")         # out on digital: no longer
    old = (TODAY - timedelta(days=CINEMA_RUN + 1)).isoformat()
    assert cinema_window({"3": old}, TODAY) == ("", "")                                     # four months on, nothing known
    assert cinema_window({"3": old, "4": "2027-01-10"}, TODAY) == (old, "now")              # a digital day still to come
    assert cinema_window({"3": "soon"}, TODAY) == ("", "") and cinema_window({}, TODAY) == ("", "")


def _omdb(monkeypatch):
    monkeypatch.setattr(omdb, "key", lambda: "k")
    monkeypatch.setattr(threading.Thread, "start", lambda self: None)   # no request to OMDb in the tests
    omdb._ensure()
    monkeypatch.setitem(omdb.state, "until", 0.0)
    monkeypatch.setattr(omdb, "_asked", {})


def test_omdb_asked_only_for_the_page_opened(monkeypatch):
    _omdb(monkeypatch)
    ext = {"external": True, "level": "movie", "imdb": "tt31378509"}
    assert omdb.ask(ext) is True
    assert omdb.todo()[0] == "tt31378509"                                # first in the queue
    assert omdb.ask(dict(ext, external=False)) is False                  # the library has its own pace
    assert omdb.ask(dict(ext, level="episode")) is False
    assert omdb.ask(dict(ext, imdb="nm123")) is False and omdb.ask(dict(ext, imdb="")) is False
    monkeypatch.setitem(omdb.state["items"], "tt31378510", {"f": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    assert omdb.ask(dict(ext, imdb="tt31378510")) is False               # read this week: kept
    old = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat(timespec="seconds")
    monkeypatch.setitem(omdb.state["items"], "tt31378511", {"f": old})
    assert omdb.ask(dict(ext, imdb="tt31378511")) is True                # older than a week: asked again
    for n in range(60):                                                  # never more than 50 waiting
        omdb.ask(dict(ext, imdb="tt%08d" % (40000000 + n)))
    assert len(omdb._asked) == omdb.ASKED_MAX
    monkeypatch.setattr(omdb, "key", lambda: "")
    assert omdb.ask(dict(ext, imdb="tt31378599")) is False               # no key: nothing


def test_watched_at_the_cinema_stays_when_the_file_arrives(client, fake_tmdb):  # noqa: F811
    key = _add(client, tid=777, watched="2026-12-16").json["key"]      # Paterson, tt5247022, seen at the cinema
    days = [p["dt"].date().isoformat() for p in diary._manual_plays(OWNER)]
    assert "2026-12-16" in days
    items = dict(library.lib["items"])
    items["998"] = dict(items["101"], key="998", title="Paterson", label="Paterson (2016)", imdb="tt5247022", tmdb="777", ref="tt5247022")
    assert manual.absorb(items) == 1
    library.lib["items"]["998"] = items["998"]
    try:
        moved = client.get("/api/item?key=" + key)                       # the old address leads to the library item
        assert moved.status_code == 200 and moved.json["key"] == "998"
        assert manual.kept(OWNER) == [("998", "2026-12-16")]
        plays = [p for p in diary._manual_plays(OWNER) if p["top"] == "998"]
        assert [p["dt"].date().isoformat() for p in plays] == ["2026-12-16"] and plays[0]["dateonly"]
        assert manual.kept("someoneelse") == []                          # only the user who watched it
    finally:
        library.lib["items"].pop("998", None)


def test_kept_dates_go_with_the_account(client):
    assert "manual_kept" in auth.USER_TABLES


def test_mark_watched_on_a_page_from_discover_is_the_users_own(client, fake_tmdb):  # noqa: F811
    r = _add(client, tid=10494, watched="2026-12-16")                     # what Mark watched sends
    assert r.json["ok"]
    g = _guest(client, "guestny")
    assert g.get("/api/item?key=" + r.json["key"]).status_code == 404    # nobody else sees it
    assert post(g, "/api/manual/watch", {"key": r.json["key"], "watched": "2026-12-01"}).status_code == 404
    a = new_client(client)
    assert a.post("/api/manual/add", json={"kind": "movie", "tmdb": 1, "watched": "2026-12-16"}, headers={"X-CSRF-Token": a.csrf}).status_code == 401
    assert _add(client, tid=1, watched="16/12/2026").status_code == 400   # a date only as YYYY-MM-DD
