"""0.8.15: the plex.tv permission of the watchlist in Settings › My servers, for every user with Plex
linked, apart from Requests; one key used by the watchlist button and, if linked, by the Plex watchlist list."""
from conftest import new_client, post
from reviewarr import plexwl, reqlists
from reviewarr.secretbox import get_secret
from test_v088 import TOKEN, _allow, _guest, _link_plex, plextv  # noqa: F401  (plextv: the fake plex.tv fixture)


def _allow_here(c):
    assert post(c, "/api/me/plextv/start", {}).json["url"].startswith("https://app.plex.tv/")
    assert post(c, "/api/me/plextv/check", {}).json["waiting"] is True
    return post(c, "/api/me/plextv/check", {}).json


def test_anonymous_is_refused(client):
    anon = new_client(client)
    for p in ("start", "check", "cancel", "remove"):
        assert post(anon, "/api/me/plextv/" + p, {}).status_code == 401


def test_a_user_allows_the_watchlist_without_requests(client, plextv):
    g = _guest(client)   # no "Requests from lists" permission
    assert g.get("/api/me/media").json["plextv"] is None   # no Plex link: no line
    assert post(g, "/api/me/plextv/start", {}).status_code == 400
    _link_plex("guest")
    assert g.get("/api/me/media").json["plextv"] == {"allowed": False, "waiting": 0, "list": False, "account": "giulia_plex"}
    r = _allow_here(g)
    assert r["ok"] and r["account"] == "giulia_plex"
    assert get_secret("plexwl:guest") == TOKEN and plexwl.kept("guest") and reqlists.lists_of("guest") == []   # no list made
    assert g.get("/api/me/media").json["plextv"]["allowed"] is True
    assert get_secret("plexwl:owner") == ""   # nobody else's key
    assert post(g, "/api/me/plextv/remove", {}).json["ok"]
    assert get_secret("plexwl:guest") == "" and not plexwl.kept("guest")


def test_another_plex_account_is_refused(client, plextv):
    g = _guest(client)
    _link_plex("guest")
    plextv["account"] = {"id": "99", "name": "marco88"}
    post(g, "/api/me/plextv/start", {})
    post(g, "/api/me/plextv/check", {})
    r = post(g, "/api/me/plextv/check", {})
    assert r.status_code == 400 and "marco88" in r.json["msg"] and get_secret("plexwl:guest") == ""


def test_one_key_for_the_button_and_the_list(client, plextv):
    _allow(client)
    g = _guest(client)
    _link_plex("guest")
    _allow_here(g)
    assert g.get("/api/requests/lists").json["plex"]["allowed"] is True
    j = post(g, "/api/requests/lists", {"provider": "plex", "name": "My Plex"}).json   # no second plex.tv sign-in
    assert j["ok"], j
    rid = reqlists.lists_of("guest")[0]["id"]
    assert g.get("/api/me/media").json["plextv"]["list"] is True
    assert reqlists.remove("guest", rid)
    assert get_secret("plexwl:guest") == TOKEN   # allowed in My servers: the key outlives the list


def test_a_key_given_by_the_list_still_goes_with_it(client, plextv):
    _allow(client)
    g = _guest(client)
    _link_plex("guest")
    post(g, "/api/requests/plexwl/start", {})
    post(g, "/api/requests/plexwl/check", {})
    rid = post(g, "/api/requests/plexwl/check", {}).json["list"]
    assert not plexwl.kept("guest")
    reqlists.remove("guest", rid)
    assert get_secret("plexwl:guest") == ""


# ---------------------------------------------------------------- 0.8.15: Mark unwatched wins over older plays
def _history(monkeypatch, plays):
    from reviewarr import medialinks, tautulli
    monkeypatch.setattr(medialinks, "_plays_user", lambda owner: "7" if owner == "guest" else None)
    monkeypatch.setattr(tautulli, "plays_rows", lambda uid: list(plays))
    monkeypatch.setattr(tautulli, "plays_count", lambda: len(plays))


def test_mark_unwatched_wins_over_an_older_play(client, monkeypatch):
    import time
    from reviewarr import medialinks, plex, watchmark
    from test_v0814 import _guest as guest, _link
    calls = []
    monkeypatch.setattr(watchmark, "_configured", lambda s: True)
    monkeypatch.setattr(plex, "scrobble", lambda key, watched, token=None: calls.append((key, watched, token)))
    plays = [{"rating_key": "102", "started": int(time.time()) - 86400}]   # watched yesterday (viewing history)
    _history(monkeypatch, plays)
    g = guest(client)
    _link("guest", "plex", "GUESTTOKEN42", "7")
    assert g.get("/api/item?key=102").json["mark"]["watched"] is True
    r = post(g, "/api/watchmark", {"key": "102", "watched": False})
    assert r.json["ok"] and calls == [("102", False, "GUESTTOKEN42")]
    j = g.get("/api/item?key=102").json
    assert j["mark"]["watched"] is False   # the button says Mark watched again, the poster loses its tick
    assert j["status"] == "unwatched"   # everywhere the library shows it (cards, To review, Stats)
    plays.append({"rating_key": "102", "started": int(time.time()) + 5})   # watched again after the mark
    medialinks._cache.clear()
    assert g.get("/api/item?key=102").json["mark"]["watched"] is True
    r = post(g, "/api/watchmark", {"key": "102", "watched": True})   # Watched: the servers decide again
    from reviewarr.db import db
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM local_marks").fetchone()[0] == 0


def test_an_unwatched_mark_is_the_users_own(client, monkeypatch):
    from reviewarr import watchmark
    from test_v0814 import _guest as guest, _link
    _history(monkeypatch, [{"rating_key": "102", "started": 1700000000}])
    g = guest(client)
    _link("guest", "plex", "GUESTTOKEN42", "7")
    watchmark._local("other", "102", False)   # someone else's mark never changes this user's view
    assert g.get("/api/item?key=102").json["mark"]["watched"] is True
    assert post(new_client(client), "/api/watchmark", {"key": "102", "watched": False}).status_code == 401


# ---------------------------------------------------------------- 0.8.15: MAL matches kept in memory
def test_mal_matches_follow_every_write(client):
    from reviewarr import mal
    mal.set_match("300", 52991, "auto")
    assert mal.matches()["300"]["mal"] == 52991
    mal.set_match("300", 11, "manual")
    assert mal.matches()["300"] == {"mal": 11, "source": "manual"}
    mal.reset("300")
    assert "300" not in mal.matches()


def test_mark_unwatched_on_a_show_covers_its_episodes(client, monkeypatch):
    import time
    from reviewarr import plex, watchmark
    from test_v0814 import _guest as guest, _link
    monkeypatch.setattr(watchmark, "_configured", lambda s: True)
    monkeypatch.setattr(plex, "scrobble", lambda key, watched, token=None: None)
    t = int(time.time()) - 3600
    _history(monkeypatch, [{"rating_key": k, "started": t} for k in ("211", "212", "221", "222")])
    g = guest(client)
    _link("guest", "plex", "GUESTTOKEN42", "7")
    assert g.get("/api/item?key=200").json["status"] == "watched"
    assert post(g, "/api/watchmark", {"key": "200", "watched": False}).json["ok"]
    assert g.get("/api/item?key=200").json["status"] == "unwatched"
    assert g.get("/api/item?key=201").json["status"] == "unwatched" and g.get("/api/item?key=211").json["status"] == "unwatched"


# ---------------------------------------------------------------- 0.8.15: a draft copied from ChatGPT
def test_a_chatgpt_copy_loses_its_line_breaks():
    from reviewarr.ai import parse_draft
    for br in ("\\", "/"):
        t, b = parse_draft("TITLE: A quiet storm %s\nREVIEW:%s\nFirst line.%s\nSecond, and/or third.\n" % (br, br, br))
        assert t == "A quiet storm" and b == "First line.\nSecond, and/or third."
    assert parse_draft("TITLE: AC/DC\nREVIEW:\nRated 8/\n10 by me")[0] == "AC/DC"


def test_parse_draft_needs_a_session(client):
    assert post(new_client(client), "/api/parse-draft", {"text": "TITLE: x\nREVIEW:\ny"}).status_code == 401


# ---------------------------------------------------------------- 0.8.15: To review waits for the end of the season
def test_a_show_still_airing_is_not_to_review(client, monkeypatch):
    from reviewarr import library, tmdb
    show = library.lib["items"]["300"]   # Frieren: every episode in the library watched
    assert "300" in {i["key"] for i in client.get("/api/queue").json["items"]}
    monkeypatch.setitem(tmdb.tmdb_cache["shows"], show["imdb"], {"status": "Returning Series", "next_ep": {"season": 1, "episode": 3}, "seasons": {"1": 28}})
    assert "300" not in {i["key"] for i in client.get("/api/queue").json["items"]}
    monkeypatch.setitem(tmdb.tmdb_cache["shows"], show["imdb"], {"status": "Ended", "next_ep": {}, "seasons": {"1": 2}})
    assert "300" in {i["key"] for i in client.get("/api/queue").json["items"]}
    assert new_client(client).get("/api/queue").status_code == 401


def test_a_chatgpt_copy():
    from reviewarr.ai import parse_draft
    t, b = parse_draft('TITLE: A Childhood Fantasy Lost in the Shadows\\\nREVIEW:\\\n"Peter Pan\'s Neverland Nightmare" takes a familiar '
                       'childhood fantasy.\n\nThe performances are a mixed bag.\n')
    assert t == "A Childhood Fantasy Lost in the Shadows"
    assert b.startswith('"Peter Pan') and b.endswith("mixed bag.") and "\\" not in b


# ---------------------------------------------------------------- 0.8.15
def test_the_server_owner_is_marked_for_admins_only(client):
    from reviewarr import medialinks
    from test_v0814 import _guest as guest
    g = guest(client)
    medialinks._store_link("owner", "plex", "OWNERTOKEN1", "morgan", "1", "Plex", True)
    medialinks._store_link("guest", "plex", "GUESTTOKEN2", "giulia", "2", "Plex", False)
    us = {u["username"]: u for u in client.get("/api/users").json["users"]}
    assert us["owner"]["server_owner"] is True and us["guest"]["server_owner"] is False
    mine = g.get("/api/users").json["users"]   # a user sees only themself, without the media fields
    assert [u["username"] for u in mine] == ["guest"] and "server_owner" not in mine[0]
    assert new_client(client).get("/api/users").status_code == 401


def test_rating_icons_lead_somewhere_on_episodes(client):
    from reviewarr import library, mal
    lib = library.lib["items"]
    ep = dict(lib["211"], imdb="tt1234567")
    assert library.rating_links(ep, lib["200"]) == {"imdb": "https://www.imdb.com/title/tt1234567/"}
    mal.set_match("301", 52991, "auto")
    library._mm["at"] = 0
    anime_ep = dict(lib["211"], key="3011", show_key="300", season_key="301", imdb="", anime=True)
    assert library.rating_links(anime_ep, lib["300"]) == {"myanimelist": "https://myanimelist.net/anime/52991"}


def test_tmdb_vote_is_checked():
    from reviewarr.library import tmdb_vote
    assert tmdb_vote({"vote": 7.456}) == {"tmdb": 7.5}
    for bad in (None, 0, 11, "8", True, -1):
        assert tmdb_vote({"vote": bad}) == {}


# ---------------------------------------------------------------- 0.8.15: the most watched count whole views
def test_most_watched_counts_only_finished_views(client, monkeypatch):
    import time as _t
    from contextlib import closing
    from reviewarr import plex, serverstats, tautulli
    monkeypatch.setattr(plex, "configured", lambda: True)
    serverstats._cache.clear()
    now = int(_t.time())
    # Wildwood: paused, the player closed, started again three times, then watched to the end once (all one view);
    # Dune: watched to the end on two days (two views); Past Lives: only started
    rows = [("101", now - 5 * 3600, 20, 0), ("101", now - 4 * 3600, 45, 0), ("101", now - 3 * 3600, 70, 0), ("101", now - 2 * 3600, 98, 1),
            ("103", now - 3 * 86400, 100, 1), ("103", now - 86400, 92, 0), ("102", now - 3600, 10, 0)]
    with closing(tautulli.hdb()) as c:
        for n, (rk, at, pct, w) in enumerate(rows):
            c.execute("INSERT INTO plays (row_id, user_id, user, media_type, rating_key, parent_key, grand_key, title, show_title, year, started, duration, percent, watched, server_type, decision, player, source) "
                      "VALUES (?, 'plex:7', 'Someone', 'movie', ?, '', '', 'T', '', '', ?, 1800, ?, ?, 'plex', 'direct play', 'Plex Web', 'builtin')", (881000 + n, rk, at, pct, w))
        c.commit()
    try:
        s = client.get("/api/hub/servers?server=plex&days=7").json["stats"]
        views = {m["key"]: m["plays"] for m in s["top"]["movies"]}
        assert views == {"101": 1, "103": 2} and s["plays"] == 7   # the plays and hours keep every session
        assert new_client(client).get("/api/hub/servers").status_code == 401
    finally:
        with closing(tautulli.hdb()) as c:
            c.execute("DELETE FROM plays WHERE row_id BETWEEN 881000 AND 881010")
            c.commit()
