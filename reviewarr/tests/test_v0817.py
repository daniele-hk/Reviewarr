"""0.8.17: Server activity over a year and all time; title trail is frontend only."""
import time as _t
from contextlib import closing

from reviewarr import plex


def test_server_activity_a_year_and_all_time(client, monkeypatch):
    from reviewarr import serverstats, silo, tautulli
    monkeypatch.setattr(plex, "configured", lambda: True)
    monkeypatch.setattr(silo, "configured", lambda: True)
    monkeypatch.setattr(silo.SERVER, "request", lambda *a, **k: (_ for _ in ()).throw(AssertionError("Silo asked for all time")))
    def n(days):
        serverstats._cache.clear()
        return client.get("/api/hub/servers?server=silo&days=%d" % days).json["stats"]
    before = {d: n(d)["plays"] for d in (90, 365, 0)}   # plays other tests left behind
    now = int(_t.time())
    with closing(tautulli.hdb()) as c:
        for i, ago in enumerate([3600, 200 * 86400, 800 * 86400]):   # an hour, 200 days and 800 days ago
            c.execute("INSERT INTO plays (row_id, user_id, user, media_type, rating_key, parent_key, grand_key, title, show_title, year, started, duration, percent, watched, server_type, decision, player, source) "
                      "VALUES (?, 'plex:7', 'Someone', 'movie', '%d', '', '', 'Film', '', '', ?, 3600, 100, 1, 'silo', 'direct play', 'Web', 'builtin')" % (500 + i), (881000 + i, now - ago))
        c.commit()
    try:
        assert n(90)["plays"] - before[90] == 1
        y = n(365)
        assert y["days"] == 365 and y["source"] == "history" and y["plays"] - before[365] == 2
        a = n(0)   # all time: never Silo's own 30-day numbers
        assert a["days"] == 0 and a["source"] == "history" and a["plays"] - before[0] == 3
        assert client.get("/api/hub/servers?server=silo&days=12").json["stats"]["days"] == 7   # anything else: 7 days
    finally:
        with closing(tautulli.hdb()) as c:
            c.execute("DELETE FROM plays WHERE row_id BETWEEN 881000 AND 881010")
            c.commit()


# ---------------------------------------------------------------- Discover rows
def _guest(client, name="rowguest", pw="Passw0rd!x"):
    from conftest import login, new_client, post
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


def test_discover_rows_are_for_admins_only(client):
    from conftest import new_client, post
    from reviewarr import dscrows
    g = _guest(client)
    anon = new_client(client)
    assert post(anon, "/api/discover/rows", {"kind": "anime", "order": ["anime:popular"]}).status_code in (401, 403)
    assert post(g, "/api/discover/rows", {"kind": "anime", "order": ["anime:popular"]}).status_code == 403
    assert dscrows.config()["order"].get("anime") is None   # nothing stored by them
    j = g.get("/api/discover?kind=anime").json
    assert "rows_custom" not in j and "rows_hidden" not in j   # the admin's own setup stays theirs


def test_discover_rows_order_hide_and_own_rows(client, monkeypatch):
    from conftest import post
    from reviewarr import dscrows
    r = post(client, "/api/discover/rows", {"kind": "anime", "order": ["anime:popular", "bad id!", "anime:trending"], "hidden": ["anime:next", "<x>"],
                                            "custom": [{"title": "  Mecha  picks ", "kind": "anime", "q": "genre=Mecha&src=search&q=x&evil=1"},
                                                       {"title": "Wrong", "kind": "music", "q": ""}]}).json
    c = r["rows"]
    assert c["order"]["anime"] == ["anime:popular", "anime:trending"] and c["hidden"] == ["anime:next"]
    assert len(c["custom"]) == 1 and c["custom"][0]["title"] == "Mecha picks" and c["custom"][0]["id"].startswith("c:")
    assert "evil" not in c["custom"][0]["q"] and "src=search" not in c["custom"][0]["q"]   # only checked filters, never a search
    rows = [{"id": i, "title": i} for i in ("anime:trending", "anime:season", "anime:popular", "anime:next")]
    assert [x["id"] for x in dscrows.arrange("anime", rows)] == ["anime:popular", "anime:trending", "anime:season"]
    assert [x.get("hidden", False) for x in dscrows.arrange("anime", rows, editing=True)] == [False, False, False, True]
    post(client, "/api/discover/rows", {"reset": True})
    assert dscrows.config() == {"order": {}, "hidden": [], "custom": []}


# ---------------------------------------------------------------- Spotlight › Most watched on the servers
def test_most_watched_counts_people_never_names(client, monkeypatch):
    from reviewarr import library, plex, serverstats, tautulli
    monkeypatch.setattr(plex, "configured", lambda: True)
    serverstats._cache.clear()
    now = int(_t.time())
    key = next(iter(library.lib["items"]))
    rk = library.lib["items"][key].get("rating_key") or key
    with closing(tautulli.hdb()) as c:
        for i, (uid, user) in enumerate([("plex:1", "Alice"), ("plex:2", "Bob"), ("plex:2", "Bob")]):
            c.execute("INSERT INTO plays (row_id, user_id, user, media_type, rating_key, parent_key, grand_key, title, show_title, year, started, duration, percent, watched, server_type, decision, player, source) "
                      "VALUES (?, ?, ?, 'movie', ?, '', '', 'Spot', '', '', ?, 3600, 100, 1, 'plex', 'direct play', 'Web', 'builtin')", (882000 + i, uid, user, str(rk), now - 3600 - i * 3 * 86400))
        c.commit()
    try:
        g = _guest(client, "spotguest")
        j = g.get("/api/news?part=servers").json   # every signed-in user
        assert "Alice" not in str(j) and "Bob" not in str(j)
        mw = serverstats.most_watched(7)
        assert all(set(x) == {"title", "key", "views", "people"} for x in mw["items"])
    finally:
        with closing(tautulli.hdb()) as c:
            c.execute("DELETE FROM plays WHERE row_id BETWEEN 882000 AND 882010")
            c.commit()


def test_discover_see_all_of_people_and_collections(client, monkeypatch):
    from conftest import new_client
    from reviewarr import tmdb
    assert new_client(client).get("/api/discover/more?what=people").status_code == 401
    assert client.get("/api/discover/more?what=secrets").status_code == 400
    monkeypatch.setattr(tmdb, "key", lambda: "")
    j = client.get("/api/discover/more?what=people").json
    assert j["ok"] and j["items"] == [] and j["tmdb"] is False   # without TMDB: says so, asks nothing
    assert client.get("/api/discover/more?what=franchises&q=x").json["ok"]   # the library's own franchises
    sent = []
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(tmdb, "tmdb_get", lambda path, **kw: sent.append((path, kw)) or {"total_pages": 99, "results": [
        {"id": 5, "name": "A <b>Person</b>", "known_for_department": "Directing", "profile_path": "/../../etc.jpg"},
        {"id": 6, "name": "Adult", "adult": True}]})
    j = client.get("/api/discover/more?what=people&q=  some   name ").json
    assert sent[-1][0] == "/search/person" and sent[-1][1]["query"] == "some name"
    assert j["pages"] == 20 and [p["name"] for p in j["items"]] == ["A <b>Person</b>"] and j["items"][0]["photo"] == ""   # a bad path is never used
