"""0.9.7 ⋯ › Refresh ratings and info: one title asked again at once, never more often than every ten minutes, within the
daily limits, and told plainly when a service does not answer."""
import json
import time
import urllib.error
from datetime import datetime, timedelta, timezone

import pytest

from conftest import post
from reviewarr import auth, library, mal, mdblist, omdb, titlerefresh, tmdb
from test_v0818_import import _guest


@pytest.fixture()
def asked(client, monkeypatch):
    """MDBList answers with a rating that has moved; the other services are not set up."""
    mdblist.state.update(items={}, last_run=None, error="", until=0.0, left=None)
    mdblist._loaded["done"] = True
    mdblist._asked.clear()
    mdblist._ep_queue.clear()
    calls = []

    def batch(prov, kind, ids, k=None):
        calls.append(list(ids))
        return [{"imdb_id": i, "ids": {"imdb": i}, "ratings": [{"source": "imdb", "value": 8.8, "votes": 10}]} for i in ids]
    monkeypatch.setattr(mdblist, "key", lambda: "k")
    monkeypatch.setattr(mdblist, "batch", batch)
    for m in (tmdb, omdb):
        monkeypatch.setattr(m, "key", lambda: "")
    monkeypatch.setattr(mal, "enabled", lambda: False)
    yield calls
    mdblist.state.update(items={}, error="", until=0.0)
    mdblist._asked.clear()
    mdblist._ep_queue.clear()


def _movie():
    return next(i for i in library.lib["items"].values() if i["level"] == "movie" and i.get("imdb"))


def _go(c, key):
    return post(c, "/api/title/refresh", {"key": key})


def _known(item):
    """Read an hour ago: not due by itself."""
    at = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds")
    mdblist.state["items"]["imdb:" + item["imdb"]] = {"r": {"imdb": [7.0, 5]}, "f": at}


def test_the_ratings_are_read_again_at_once(client, asked):
    m = _movie()
    _known(m)
    r = _go(_guest(client), m["key"]).json              # every user can
    assert r["ok"] and r["msg"] == "Read again from MDBList" and m["imdb"] in asked[0]
    assert client.get("/api/item?key=" + m["key"]).json["ratings"]["src"]["imdb"]["v"] == 8.8
    n = len(asked)
    again = _go(client, m["key"]).json                  # somebody else, a moment later
    assert again["fresh"] and "10 minutes" in again["msg"] and len(asked) == n
    titlerefresh._last[m["key"]] = time.time() - 601
    assert "fresh" not in _go(client, m["key"]).json


def test_who_can_and_what(client, asked):
    out = client.application.test_client()
    out.csrf = out.get("/api/auth/status").json["csrf"]
    assert _go(out, _movie()["key"]).status_code == 401
    for bad in (None, 5, "", "nope", ["101"], "x" * 5000):
        assert _go(client, bad).status_code == 404
    assert asked == []
    auth._uses.clear()
    codes = {_go(client, _movie()["key"]).status_code for _ in range(30)}
    assert codes == {200} and _go(client, _movie()["key"]).status_code == 429


def test_another_users_own_title_is_not_found(client, asked):
    from reviewarr import manual
    g = _guest(client)
    with manual.db() as c:
        c.execute("INSERT INTO manual_titles (owner, kind, tmdb, added, data) VALUES ('owner', 'movie', 5, '2026-01-01', ?)", (json.dumps({"title": "Mine"}),))
        key = "m%d" % c.execute("SELECT MAX(id) FROM manual_titles").fetchone()[0]
        c.commit()
    manual.forget_all()
    assert _go(g, key).status_code == 404


def test_the_daily_limit_holds(client, asked, monkeypatch):
    m = _movie()
    _known(m)
    mdblist.state["until"] = time.time() + 3600
    r = _go(client, m["key"]).json
    assert r["ok"] is False and "MDBList" in r["msg"] and asked == []
    assert m["key"] not in titlerefresh._last           # nothing was read: it can be asked again
    mdblist.state["until"] = 0.0

    def no(*a, **k):
        raise urllib.error.HTTPError("https://api.mdblist.com", 429, "limit", {"Retry-After": "600"}, None)
    monkeypatch.setattr(mdblist, "batch", no)
    assert _go(client, m["key"]).json["ok"] is False
    assert mdblist.state["items"]["imdb:" + m["imdb"]]["r"]["imdb"] == [7.0, 5]   # what was known stays


def test_nothing_set_up(client, asked, monkeypatch):
    monkeypatch.setattr(mdblist, "key", lambda: "")
    r = _go(client, _movie()["key"]).json
    assert r["ok"] is False and "Settings › Integrations" in r["msg"]


def test_omdb_reads_only_this_title(client, asked, monkeypatch):
    got = []
    monkeypatch.setattr(mdblist, "key", lambda: "")
    monkeypatch.setattr(omdb, "key", lambda: "k")
    monkeypatch.setattr(omdb, "fetch", lambda imdb, k: got.append(imdb) or {})
    omdb.state.update(items={}, until=0.0, error="", day="", sent=0)
    omdb._loaded["done"] = True
    m = _movie()
    assert _go(client, m["key"]).json["msg"] == "Read again from OMDb" and got == [m["imdb"]]
    titlerefresh._last.clear()
    omdb.state["sent"] = omdb.DAY_CAP
    assert _go(client, m["key"]).json["ok"] is False and got == [m["imdb"]]
    omdb.state.update(items={}, day="", sent=0)


def test_what_tmdb_said_counts_as_old_but_is_kept(client, asked, monkeypatch):
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    tmdb._meta_put("movie:77", {"info": {"x": 1}})
    assert tmdb.renew({"level": "movie", "tmdb": "77"}) is True
    assert tmdb._meta_get("movie:77", 30 * 86400) is None and tmdb._meta_get("movie:77", 365 * 86400)["info"] == {"x": 1}
    assert tmdb.renew({"level": "movie", "tmdb": "7/../x"}) is None

    def down(imdb):
        raise OSError("down")
    monkeypatch.setattr(tmdb, "tmdb_lookup", down)
    was = json.dumps(tmdb.tmdb_cache)
    assert tmdb.renew({"level": "show", "tmdb": "8", "imdb": "tt0000008"}) is False and json.dumps(tmdb.tmdb_cache) == was


def test_an_episode_asks_for_its_show(client, asked):
    e = next(i for i in library.lib["items"].values() if i["level"] == "episode")
    show = library.parent_of(e)
    if not show.get("imdb"):
        pytest.skip("the fake show has no IMDb id")
    assert _go(client, e["key"]).json["ok"] and show["imdb"] in asked[0] and show["key"] in titlerefresh._last
