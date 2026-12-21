"""0.8.14: Tools › Ratings sync for every user, each with their own file and on their own linked
accounts; Mark watched kept in Reviewarr only when the user turns the servers switch off."""
import io
import os

from conftest import login, new_client, post
from reviewarr import library, medialinks, plex, ratesync, watchmark
from reviewarr.db import db

JF = "0123456789abcdef0123456789abcdef"
JF_UID = "fedcba9876543210fedcba9876543210"
IMDB = "Const,Your Rating,Title,Title Type,Year\ntt15239678,9,Dune: Part Two,movie,2024\ntt13238346,2,Past Lives,movie,2023\n"


def _guest(client, name="guest", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


def _upload(c, text=IMDB, name="ratings.csv"):
    return c.post("/api/tools/upload", data={"file": (io.BytesIO(text.encode("utf-8")), name)}, headers={"X-CSRF-Token": c.csrf})


def _link(who, server, token, account_id):
    medialinks._store_link(who, server, token, "acct", account_id, server.title(), False)


def _plex(monkeypatch, calls):
    monkeypatch.setattr(plex, "configured", lambda: True)
    monkeypatch.setattr(plex, "rate", lambda key, rating, token=None: calls.append(("plex", key, rating, token)))


def _jellyfin(monkeypatch, calls):
    monkeypatch.setattr(type(medialinks.MB["jellyfin"]), "configured", lambda self: True)
    monkeypatch.setattr(medialinks.MB["jellyfin"], "set_like",
                        lambda uid, token, device, iid, likes: calls.append(("jellyfin", uid, token, iid, likes)))
    library.lib["items"]["101"]["jf"] = JF


# ---------------------------------------------------------------- who can call it
def test_anonymous_is_refused_everywhere(client):
    anon = new_client(client)
    for path in ("/api/tools/csv", "/api/tools/sync", "/api/tools/unrated"):
        assert anon.get(path).status_code == 401
    for path in ("/api/tools/apply", "/api/tools/skip", "/api/tools/unskip", "/api/tools/rate", "/api/tools/use", "/api/tools/remove"):
        assert post(anon, path, {}).status_code == 401
    assert _upload(anon).status_code == 401


def test_each_user_has_their_own_file(client):
    g = _guest(client)
    r = _upload(g, name="../../etc/passwd.csv")
    assert r.json["ok"] and r.json["rows"] == 2 and r.json["name"] == "passwd.csv"
    assert os.path.exists(ratesync.path_of("guest")) and os.path.dirname(ratesync.path_of("guest")) == ratesync.DIR
    assert client.get("/api/tools/csv").json["name"] == ""   # the admin does not see the guest's file
    assert client.get("/api/tools/sync").json["need"] == "csv"
    assert g.get("/api/tools/csv").json["name"] == "passwd.csv"
    assert post(client, "/api/tools/use", {"id": "tt15239678"}).status_code == 404   # not in the admin's file
    assert post(client, "/api/tools/remove").json["ok"]   # removes only the admin's own (none)
    assert g.get("/api/tools/csv").json["rows"] == 2
    assert post(g, "/api/tools/remove").json["ok"]
    assert not os.path.exists(ratesync.path_of("guest")) and g.get("/api/tools/csv").json["name"] == ""


def test_skips_belong_to_their_user(client, monkeypatch):
    _plex(monkeypatch, [])
    g = _guest(client)
    _link("guest", "plex", "GUESTTOKEN42", "7")
    _upload(g)
    _upload(client)
    assert post(client, "/api/tools/skip", {"ids": ["tt13238346"]}).json["ok"]
    with db() as c:
        assert c.execute("SELECT owner FROM sync_skips").fetchall() == [("owner",)]
    rows = {r["id"]: r for r in g.get("/api/tools/sync").json["rows"]}
    assert rows["tt13238346"]["status"] != "skipped"


def test_a_user_without_links_has_nowhere_to_write(client, monkeypatch):
    calls = []
    _plex(monkeypatch, calls)
    g = _guest(client)
    _upload(g)
    j = g.get("/api/tools/sync").json
    assert j["servers"] == [] and {r["status"] for r in j["rows"]} == {"nowhere"}
    r = post(g, "/api/tools/apply", {"ids": ["tt15239678"], "only_watched": False})
    assert r.status_code == 400 and calls == []   # never the server account for a user


# ---------------------------------------------------------------- writes, always with the user's own link
def test_the_admin_without_a_plex_link_writes_on_the_server_account(client, monkeypatch):
    calls = []
    _plex(monkeypatch, calls)
    _upload(client)
    j = client.get("/api/tools/sync").json
    assert [s["detail"] for s in j["servers"]] == ["the server account"]
    r = post(client, "/api/tools/apply", {"ids": ["tt15239678"], "only_watched": False})
    assert r.json["ok"] and r.json["done"] == {"Plex": 1} and calls == [("plex", "101", 9, None)]
    assert library.lib["items"]["101"]["rating"] == 9.0
    rows = {x["id"]: x for x in client.get("/api/tools/sync").json["rows"]}
    assert rows["tt15239678"]["status"] == "same"


def test_a_user_writes_with_their_own_plex_and_jellyfin_links(client, monkeypatch):
    calls = []
    _plex(monkeypatch, calls)
    _jellyfin(monkeypatch, calls)
    _link("owner", "plex", "OWNERTOKEN99", "1")
    g = _guest(client)
    _link("guest", "plex", "GUESTTOKEN42", "7")
    _link("guest", "jellyfin", "GuestJellyfinToken0001", JF_UID)
    post(g, "/api/me/media/push", {"dislike_upto": 4, "like_from": 7})
    _upload(g)
    j = g.get("/api/tools/sync").json
    assert {s["server"] for s in j["servers"]} == {"plex", "jellyfin"}
    r = post(g, "/api/tools/apply", {"ids": ["tt15239678", "tt13238346"], "only_watched": False})
    assert r.json["total"] == 3 and r.json["likes"] == 1   # Dune: Plex 9 + Like; Past Lives: Plex 2 (not on Jellyfin)
    assert ("plex", "101", 9, "GUESTTOKEN42") in calls and ("plex", "102", 2, "GUESTTOKEN42") in calls
    assert ("jellyfin", JF_UID, "GuestJellyfinToken0001", JF, True) in calls
    assert not any(c[0] == "plex" and c[3] in (None, "OWNERTOKEN99") for c in calls)   # never the admin's account
    rows = {x["id"]: x for x in g.get("/api/tools/sync").json["rows"]}
    assert rows["tt15239678"]["status"] == "same"   # what Reviewarr set is remembered at once
    with db() as c:
        assert {o for (o,) in c.execute("SELECT owner FROM media_ratings")} == {"guest"}


def test_left_out_servers_are_not_written(client, monkeypatch):
    calls = []
    _plex(monkeypatch, calls)
    _jellyfin(monkeypatch, calls)
    g = _guest(client)
    _link("guest", "plex", "GUESTTOKEN42", "7")
    _link("guest", "jellyfin", "GuestJellyfinToken0001", JF_UID)
    _upload(g)
    r = post(g, "/api/tools/apply", {"ids": ["tt15239678"], "only_watched": False, "servers": ["jellyfin", "nope"]})
    assert r.json["done"] == {"Jellyfin": 1} and [c[0] for c in calls] == ["jellyfin"]


def test_only_watched_titles_by_default(client, monkeypatch):
    calls = []
    _plex(monkeypatch, calls)
    g = _guest(client)
    _link("guest", "plex", "GUESTTOKEN42", "7")   # the guest watched nothing on their account
    _upload(g)
    r = post(g, "/api/tools/apply", {"ids": ["tt15239678"]})
    assert r.json["blocked"] == 1 and calls == []


def test_ratings_read_from_the_link_compare(client, monkeypatch):
    _plex(monkeypatch, [])
    g = _guest(client)
    _link("guest", "plex", "GUESTTOKEN42", "7")
    ratesync.keep_read("guest", "plex", {"101": 9.0, "102": 6.0})
    _upload(g)
    rows = {x["id"]: x for x in g.get("/api/tools/sync").json["rows"]}
    assert rows["tt15239678"]["status"] == "same" and rows["tt13238346"]["status"] == "diff"
    assert rows["tt13238346"]["servers"][0]["now"] == 6.0


def test_plex_read_collects_the_accounts_ratings(monkeypatch):
    page = [{"ratingKey": "101", "viewCount": 1, "userRating": 8.0}, {"ratingKey": "102", "userRating": 4}, {"ratingKey": "103"}]
    monkeypatch.setattr(plex, "sections", lambda token=None: [{"key": "1", "type": "movie"}])
    monkeypatch.setattr(plex, "_section_page", lambda key, t, start, size, token=None: {"MediaContainer": {"Metadata": page if start == 0 else []}})
    monkeypatch.setattr(plex, "_list", lambda d, k: (d.get("MediaContainer") or {}).get(k) or [])
    got = {}
    rows = plex.user_items("TOKEN", ratings=got)
    assert [r[0] for r in rows] == ["101"] and got == {"101": 8.0, "102": 4.0}


def test_rate_one_and_use_on_my_review(client, monkeypatch):
    calls = []
    _plex(monkeypatch, calls)
    g = _guest(client)
    _link("guest", "plex", "GUESTTOKEN42", "7")
    assert post(g, "/api/tools/rate", {"key": "101", "rating": 11, "only_watched": False}).status_code == 400
    assert post(g, "/api/tools/rate", {"key": "nope", "rating": 5}).status_code == 404
    assert post(g, "/api/tools/rate", {"key": "101", "rating": 7}).status_code == 400   # not watched by the guest
    r = post(g, "/api/tools/rate", {"key": "101", "rating": 7, "only_watched": False})
    assert r.json["ok"] and r.json["done"] == ["Plex"] and calls == [("plex", "101", 7.0, "GUESTTOKEN42")]
    _upload(g)
    assert post(g, "/api/tools/use", {"id": "tt15239678"}).json["where"] == "draft"
    with db() as c:
        assert c.execute("SELECT owner, rating FROM drafts").fetchall() == [("guest", 9.0)]   # nobody else's


def test_the_old_shared_file_goes_to_the_first_admin(client):
    from reviewarr.util import CSV_PATH
    g = _guest(client)
    with open(CSV_PATH, "w", encoding="utf-8") as f:
        f.write(IMDB)
    assert g.get("/api/tools/csv").json["name"] == ""   # a user never takes it
    assert client.get("/api/tools/csv").json["rows"] == 2
    assert not os.path.exists(CSV_PATH) and os.path.exists(ratesync.path_of("owner"))


def test_a_deleted_user_loses_their_file(client):
    g = _guest(client)
    _upload(g)
    ratesync.keep_read("guest", "plex", {"101": 5.0})
    r = post(client, "/api/users/delete", {"username": "guest", "password": "Passw0rd!x"})
    assert r.json["ok"], r.json
    assert not os.path.exists(ratesync.path_of("guest"))
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM media_ratings WHERE owner = 'guest'").fetchone()[0] == 0


# ---------------------------------------------------------------- Mark watched in Reviewarr only
def test_mark_watched_can_stay_in_reviewarr(client, monkeypatch):
    calls = []
    monkeypatch.setattr(watchmark, "_configured", lambda s: True)
    monkeypatch.setattr(plex, "scrobble", lambda key, watched, token=None: calls.append(("plex", key, watched, token)))
    g = _guest(client)
    _link("guest", "plex", "GUESTTOKEN42", "7")
    assert post(g, "/api/me/media/push", {"watched": False}).json["watched"] is False
    assert g.get("/api/item?key=102").json["mark"]["local"] is True
    r = post(g, "/api/watchmark", {"key": "102", "watched": True})
    assert r.json["results"] == [{"server": "reviewarr", "name": "Reviewarr", "ok": True, "msg": ""}] and calls == []
    assert g.get("/api/item?key=102").json["mark"]["watched"] is True
    other = _guest(client, "other")
    _link("other", "plex", "OTHERTOKEN11", "8")
    assert other.get("/api/item?key=102").json["mark"]["watched"] is False   # one user's mark is theirs only
    post(g, "/api/me/media/push", {"watched": True})
    r = post(g, "/api/watchmark", {"key": "102", "watched": False})
    assert calls == [("plex", "102", False, "GUESTTOKEN42")]
    with db() as c:
        # 0.8.15: Unwatched is kept with its time (older plays and servers not changed no longer undo it)
        assert [tuple(r[:2]) for r in c.execute("SELECT key, watched, at FROM local_marks")] == [("102", 0)]


def test_the_switch_is_each_users_own(client):
    g = _guest(client)
    assert post(new_client(client), "/api/me/media/push", {"watched": False}).status_code == 401
    post(g, "/api/me/media/push", {"watched": False, "on": False})
    assert client.get("/api/me/media").json["push_watched"] is True and client.get("/api/me/media").json["push"] is True
    assert g.get("/api/me/media").json["push_watched"] is False


# ---------------------------------------------------------------- Fix match across several servers
def _two_servers(monkeypatch, scans):
    """Plex has the movie (with its IMDb id), Jellyfin the same title as a "series" with no ids."""
    import copy

    import fakelib
    from test_v0813_fixmatch import _ultraman
    from reviewarr import jellyfin
    px = fakelib._base("900", "movie", "Ultraman: Rising", year=2024, imdb="tt9471678", watched=False)
    monkeypatch.setattr(library, "_plan", lambda fresh: [("plex", "read"), ("jellyfin", "read")])
    monkeypatch.setattr(plex, "scan_items", lambda eps, sub: (scans.append("plex") or {"900": copy.deepcopy(px)}, "pxsrv"))
    monkeypatch.setattr(jellyfin, "scan_items", lambda eps, sub: (scans.append("jf") or copy.deepcopy(_ultraman()), "jfsrv"))


def _scan():
    library.scan(trigger="test")
    assert library.scan_state["status"] == "done", library.scan_state["msg"]


def test_a_fixed_series_joins_the_movie_of_another_server(client, monkeypatch):
    from test_v0813_fixmatch import _fake_tmdb
    _fake_tmdb(monkeypatch)
    scans, started = [], []
    _two_servers(monkeypatch, scans)
    monkeypatch.setattr(library, "start_scan", lambda *a, **kw: started.append(a) or True)
    monkeypatch.setattr(library, "media_configured", lambda: True)
    _scan()
    items = library.lib["items"]
    movie = next(k for k, i in items.items() if i.get("px") == "900")
    show = next(k for k, i in items.items() if i.get("jf") == "ultra" and i["level"] == "show")
    assert movie != show
    ref = items[movie]["ref"]
    with db() as c:
        c.execute("INSERT INTO reviews (owner, ref, level, label, imdb, plex_key, title, body, rating, created, updated) "
                  "VALUES ('owner', ?, 'movie', 'Ultraman', 'tt9471678', ?, '', 'Fun', 8, '2025', '2025')", (ref, movie))
        c.commit()
    assert post(client, "/api/match/fix", {"key": show, "q": "tt9471678", "kind": "movie", "anime": False}).json["ok"]
    assert started   # the same title on another server: a scan joins them
    for _ in range(2):   # and they stay one title, scan after scan
        _scan()
        items = library.lib["items"]
        both = [k for k, i in items.items() if i.get("imdb") == "tt9471678" and i["level"] in ("movie", "show")]
        assert len(both) == 1, both
        i = items[both[0]]
        assert i["level"] == "movie" and i.get("px") == "900" and i.get("jf") == "ultra" and i["watched"]
        assert not any(c.get("show_key") == both[0] for c in items.values())   # no episodes under a movie
        assert client.get("/api/item?key=" + both[0]).json["review"]["body"] == "Fun"
    assert list(__import__("reviewarr.fixmatch", fromlist=["x"]).overrides()) == both


def test_other_servers_titles_keep_their_match(client, monkeypatch):
    """A fix on the Jellyfin copy never changes the Plex copy of another title."""
    from test_v0813_fixmatch import _fake_tmdb
    import copy

    import fakelib
    from reviewarr import fixmatch, jellyfin
    _fake_tmdb(monkeypatch)
    other = fakelib._base("901", "movie", "Heat", year=1995, imdb="tt0113277")
    jfmovie = dict(fakelib._base("x", "movie", "Ultraman", year=2024), source="jellyfin", jf="jfu", px="")
    jfmovie.pop("px")
    monkeypatch.setattr(library, "_plan", lambda fresh: [("plex", "read"), ("jellyfin", "read")])
    monkeypatch.setattr(plex, "scan_items", lambda eps, sub: ({"901": copy.deepcopy(other)}, "pxsrv"))
    monkeypatch.setattr(jellyfin, "scan_items", lambda eps, sub: ({"jfu": dict(copy.deepcopy(jfmovie), key="jfu")}, "jfsrv"))
    monkeypatch.setattr(library, "start_scan", lambda *a, **kw: True)
    _scan()
    k = next(k for k, i in library.lib["items"].items() if i.get("jf") == "jfu")
    assert post(client, "/api/match/fix", {"key": k, "q": "tt9471678"}).json["ok"]
    _scan()
    items = library.lib["items"]
    heat = next(i for i in items.values() if i.get("px") == "901")
    fixed = next(i for i in items.values() if i.get("jf") == "jfu")
    assert heat["imdb"] == "tt0113277" and heat["title"] == "Heat" and not heat.get("fixed")
    assert fixed["imdb"] == "tt9471678" and fixed["fixed"]
    assert fixmatch.apply_raw("px", {"901": dict(other)}) == 0   # the Plex copy is never touched


def test_silo_takes_ratings_of_whole_titles_only(client):
    assert ratesync.takes("silo", {"level": "movie", "si": "mv_a"}) and ratesync.takes("silo", {"level": "show", "si": "sr_a"})
    assert not ratesync.takes("silo", {"level": "episode", "si": "ep_a"}) and not ratesync.takes("silo", {"level": "season", "si": "sr_a~s1"})
    assert ratesync.takes("plex", {"level": "episode", "px": "12"})
    tg = {"silo": ("sa_key", "1")}
    ep = {"key": "e1", "level": "episode", "si": "ep_a"}
    assert ratesync.entries("guest", tg, type("N", (), {"of": lambda self, s, i: None, "silo": {}})(), [ep], 8) == []


def test_your_people_count_the_titles_you_marked_watched(client):
    from reviewarr import stats
    got = stats._watched_titles({}, "all")
    watched = {k for k, i in library.lib["items"].items() if i["level"] in ("movie", "show") and library.status_of(i) != "unwatched"}
    assert watched and set(got) == watched   # no play needed: the marks count
    assert stats._watched_titles({}, "1990") == {}   # a year: only marks of that year


# ---------------------------------------------------------------- performance and TMDB fallback
def test_the_plays_are_read_again_when_the_history_changes(client):
    from contextlib import closing
    from reviewarr import stats, tautulli
    with closing(tautulli.hdb()) as c:
        c.execute("INSERT INTO plays (row_id, user_id, user, media_type, rating_key, parent_key, grand_key, title, show_title, year, started, duration, percent, watched) "
                  "VALUES (990001, '1', 'owner', 'movie', '101', '', '', 'Dune', '', '', 1700000000, 3000, 100, 1)")
        c.commit()
    tautulli.reset_counts()
    first, _ = stats.collect_plays("")
    again, _ = stats.collect_plays("")
    assert again == first and again is not stats._plays_cache["hit"][1]   # the same plays, a copy of the kept list
    with closing(tautulli.hdb()) as c:
        c.execute("INSERT INTO plays (row_id, user_id, user, media_type, rating_key, parent_key, grand_key, title, show_title, year, started, duration, percent, watched) "
                  "VALUES (990002, '1', 'owner', 'movie', '102', '', '', 'Past Lives', '', '', 1700100000, 3000, 100, 1)")
        c.commit()
    tautulli.reset_counts()
    assert len(stats.collect_plays("")[0]) == len(first) + 1
    with closing(tautulli.hdb()) as c:
        c.execute("DELETE FROM plays WHERE row_id IN (990001, 990002)")
        c.commit()
    tautulli.reset_counts()


def test_settings_read_once_and_every_save_seen(client):
    from reviewarr import settings
    settings.update_section("schedule", mode="daily")
    assert settings.load_settings()["schedule"]["mode"] == "daily"
    a = settings.load_settings()
    a["schedule"]["mode"] = "changed in memory only"
    assert settings.load_settings()["schedule"]["mode"] == "daily"   # every caller gets its own copy
    settings.update_section("schedule", mode="weekly")
    assert settings.load_settings()["schedule"]["mode"] == "weekly"   # a save is never hidden by the cache


def test_the_sidebar_dot_is_kept_a_few_seconds(client, monkeypatch):
    from reviewarr import activity
    calls = []
    monkeypatch.setattr(activity, "table", lambda: calls.append(1) or [{"state": "running"}])
    assert activity.brief() == "run" and activity.brief() == "run" and len(calls) == 1


def test_tmdb_fills_what_the_servers_did_not_give(client, monkeypatch):
    from reviewarr import tmdb
    i = library.lib["items"]["101"]
    i.update(tmdb="693134", summary="", genres=[], minutes=None)
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(tmdb, "movie_info", lambda tid: {"overview": "Paul unites with the Fremen.", "genres": ["Science Fiction"], "minutes": 166, "year": 2024})
    j = client.get("/api/item?key=101").json
    assert j["summary"] == "Paul unites with the Fremen." and j["genres"] == ["Science Fiction"] and j["minutes"] == 166
    i.update(summary="The server's own plot.", genres=["Drama"], minutes=150)
    j = client.get("/api/item?key=101").json
    assert j["summary"] == "The server's own plot." and j["genres"] == ["Drama"] and j["minutes"] == 150   # the server first
    monkeypatch.setattr(tmdb, "key", lambda: "")
    i.update(summary="")
    assert client.get("/api/item?key=101").json["summary"] == ""   # no TMDB: nothing invented


# ---------------------------------------------------------------- the performance report (Settings › System)
def test_the_report_is_for_admins_and_says_nothing_personal(client, monkeypatch):
    import json
    from reviewarr import system
    monkeypatch.setattr(system, "MEASURING", True)   # off by default since 0.9.3
    g = _guest(client, "secretperson")
    assert new_client(client).get("/api/system/report").status_code == 401
    assert g.get("/api/system/report").status_code == 403
    assert post(g, "/api/system/timings/reset").status_code == 403
    client.get("/api/item?key=101")
    system.record_slow("GET /api/item", 0.9, 3, "admin")
    system.record_out("http://192.168.1.20:32400/library/metadata/12345?X-Plex-Token=SECRET", 0.4, True)
    system.record_out("https://api.themoviedb.org/3/movie/693134/credits?api_key=SECRET", 0.2, False)
    r = client.get("/api/system/report")
    assert r.status_code == 200 and "attachment" in r.headers["Content-Disposition"]
    text = r.get_data(as_text=True)
    j = json.loads(text)
    for k in ("requests", "by_hour", "slow", "outgoing", "library", "background", "scans", "setup", "threads"):
        assert k in j
    assert any(x["request"] == "GET /api/item" for x in j["requests"])
    assert j["slow"][-1]["together"] == 3 and j["slow"][-1]["ms"] == 900
    svc = {(o["service"], o["path"]) for o in j["outgoing"]}
    assert ("local address", "/library/metadata/{id}") in svc and ("api.themoviedb.org", "/3/movie/{id}/credits") in svc
    assert "SECRET" not in text and "192.168" not in text and "secretperson" not in text and "Dune" not in text
    assert post(client, "/api/system/timings/reset").json["ok"]
    j = client.get("/api/system/report").json   # what was measured before is forgotten (other threads may add new ones)
    assert not any(x["request"] == "GET /api/item" for x in j["slow"]) and ("local address", "/library/metadata/{id}") not in {(o["service"], o["path"]) for o in j["outgoing"]}


def test_requests_running_together_are_counted_and_released(client):
    from reviewarr import system
    before = system._inflight["n"]
    client.get("/api/state")
    assert new_client(client).get("/api/state").status_code in (200, 401)
    assert system._inflight["n"] == before   # every request counted by the guard is released, errors too


def test_no_scan_starts_without_a_server(client, monkeypatch):
    """A fix that meets a twin starts a scan only when a media server is set up (CI: a real scan thread raced a test)."""
    from test_v0813_fixmatch import _fake_tmdb, _install, ULTRA
    _fake_tmdb(monkeypatch)
    _install()
    started = []
    monkeypatch.setattr(library, "start_scan", lambda *a, **kw: started.append(a) or True)
    library.lib["items"]["101"]["imdb"] = "tt9471678"   # a twin in the library
    library.lib["items"]["101"]["level"] = "movie"
    assert post(client, "/api/match/fix", {"key": ULTRA, "q": "tt9471678", "kind": "movie"}).json["ok"]
    assert started == []


# ---------------------------------------------------------------- one watchlist button
def _wl(monkeypatch):
    from reviewarr import plexwl, silo, silowl, watchlists
    calls, silo_on, plex_rows = [], set(), []
    monkeypatch.setattr(type(silo.SERVER), "configured", lambda self: True)
    monkeypatch.setattr(silo.SERVER, "on_watchlist", lambda key, profile, cid: calls.append(("silo-read", key, cid)) or (key, cid) in silo_on)
    monkeypatch.setattr(silo.SERVER, "watchlist_titles", lambda key, profile, limit=2000: (True, []))

    def silo_set(key, profile, on, cid="", kind="", tmdb_id=0):
        calls.append(("silo-set", key, on, cid or "%s/%s" % (kind, tmdb_id)))
        (silo_on.add if on else silo_on.discard)((key, cid))
    monkeypatch.setattr(silo.SERVER, "set_watchlist", silo_set)
    monkeypatch.setattr(plexwl, "key_of", lambda owner: {"guest": "PLEXTV-GUEST"}.get(owner, ""))
    monkeypatch.setattr(plex, "watchlist", lambda token: calls.append(("plex-read", token)) or (True, list(plex_rows)))

    def plex_set(token, rk, on):
        calls.append(("plex-set", token, rk, on))
        if on:
            plex_rows.append((rk, "movie", 693134))
        else:
            plex_rows[:] = [r for r in plex_rows if r[0] != rk]
    monkeypatch.setattr(plex, "set_watchlist", plex_set)
    monkeypatch.setattr(plex, "configured", lambda: True)
    library.lib["items"]["101"].update(si="mv_dune2", pg="5d776be17a53e9001e732ab5", tmdb="693134")
    silowl._cache.clear()
    watchlists._plex.clear()
    return calls


def test_the_watchlist_needs_a_sign_in_and_a_list(client, monkeypatch):
    _wl(monkeypatch)
    anon = new_client(client)
    assert anon.get("/api/watchlist?key=101").status_code == 401
    assert post(anon, "/api/watchlist", {"key": "101", "on": True}).status_code == 401
    assert client.get("/api/item?key=101").json["watchlist"] == []   # no link: no button
    assert post(client, "/api/watchlist", {"key": "101", "on": True}).status_code == 400
    assert post(client, "/api/watchlist", {"key": "101", "on": "yes"}).status_code == 400
    assert post(client, "/api/watchlist", {"key": "nope", "on": True}).status_code == 404
    _link("owner", "jellyfin", "OwnerJellyfinToken01", JF_UID)
    assert client.get("/api/item?key=101").json["watchlist"] == []   # Jellyfin keeps no watchlist


def test_each_user_fills_their_own_watchlists(client, monkeypatch):
    calls = _wl(monkeypatch)
    g = _guest(client)
    _link("guest", "silo", "sa_guestsilokey01", "acct/prof1")
    _link("guest", "plex", "GUESTTOKEN42", "7")
    _link("owner", "silo", "sa_ownersilokey01", "acct/prof9")
    _link("owner", "plex", "OWNERTOKEN99", "1")
    page = g.get("/api/item?key=101").json["watchlist"]
    assert [(t["server"], t["ok"]) for t in page] == [("silo", True), ("plex", True)]
    assert g.get("/api/watchlist?key=101").json["on"] is False
    r = post(g, "/api/watchlist", {"key": "101", "on": True}).json
    assert r["ok"] and [x["name"] for x in r["results"] if x["ok"]] == ["Silo", "Plex"]
    assert ("silo-set", "sa_guestsilokey01", True, "mv_dune2") in calls and ("plex-set", "PLEXTV-GUEST", "5d776be17a53e9001e732ab5", True) in calls
    j = g.get("/api/watchlist?key=101").json
    assert j["on"] is True and j["where"] == ["Silo", "Plex"]
    assert not any("owner" in str(c) or "OWNER" in str(c) for c in calls)   # never the admin's key or list
    o = client.get("/api/watchlist?key=101").json   # the admin has no plex.tv permission: Plex says why
    assert o["on"] is False and next(t for t in o["targets"] if t["server"] == "plex")["why"].startswith("allow the watchlist on plex.tv")
    assert post(g, "/api/watchlist", {"key": "101", "on": False}).json["ok"]
    assert g.get("/api/watchlist?key=101").json["on"] is False


def test_removing_touches_only_the_lists_it_is_on(client, monkeypatch):
    calls = _wl(monkeypatch)
    g = _guest(client)
    _link("guest", "silo", "sa_guestsilokey01", "acct/prof1")
    _link("guest", "plex", "GUESTTOKEN42", "7")
    plex.set_watchlist("PLEXTV-GUEST", "5d776be17a53e9001e732ab5", True)   # added from the Plex app
    calls.clear()
    assert g.get("/api/watchlist?key=101").json["where"] == ["Plex"]
    post(g, "/api/watchlist", {"key": "101", "on": False})
    assert [c[0] for c in calls if c[0].endswith("-set")] == ["plex-set"]


def test_plextv_id_comes_from_the_scan(client):
    assert plex.record({"ratingKey": "5", "guid": "plex://movie/5d776be17a53e9001e732ab5", "title": "X"}, "movie", "Movies")["pg"] == "5d776be17a53e9001e732ab5"
    assert plex.record({"ratingKey": "5", "guid": "com.plexapp.agents.imdb://tt1", "title": "X"}, "movie", "Movies")["pg"] == ""


# ---------------------------------------------------------------- Media hub › Servers
def test_server_activity_is_for_admins(client, monkeypatch):
    g = _guest(client)
    assert new_client(client).get("/api/hub/servers").status_code == 401
    assert g.get("/api/hub/servers").status_code == 403
    assert client.get("/api/hub/servers").json == {"ok": True, "servers": [], "stats": None}   # no server set up


def test_server_activity_from_the_history_and_from_silo(client, monkeypatch):
    import time as _t
    from contextlib import closing
    from reviewarr import serverstats, silo, tautulli
    monkeypatch.setattr(plex, "configured", lambda: True)
    monkeypatch.setattr(silo, "configured", lambda: True)
    serverstats._cache.clear()
    now = int(_t.time())
    with closing(tautulli.hdb()) as c:
        for n, (srv, dec) in enumerate([("plex", "transcode"), ("plex", "direct play"), ("plex", "direct play"), ("silo", "direct play")]):
            c.execute("INSERT INTO plays (row_id, user_id, user, media_type, rating_key, parent_key, grand_key, title, show_title, year, started, duration, percent, watched, server_type, decision, player, source) "
                      "VALUES (?, 'plex:7', 'Someone', 'movie', '101', '', '', 'Dune', '', '', ?, 3600, 100, 1, ?, ?, 'Plex Web', 'builtin')", (880000 + n, now - 3600, srv, dec))
        c.commit()
    j = client.get("/api/hub/servers?server=plex&days=7").json
    s = j["stats"]
    assert [x["server"] for x in j["servers"]] == ["plex", "silo"] and s["source"] == "history"
    assert s["plays"] == 3 and s["transcoded"] == 33 and s["top"]["movies"][0]["key"] == "101" and s["players"][0]["name"] == "Plex Web"

    def fake(path, params=None, **kw):
        if path == "/admin/stats/top-activity":
            assert dict(params)["days"] == 30
            return {"titles": [{"media_item_id": "mv_dune2", "title": "Dune Two", "plays": 5, "total_seconds": 7200}],
                    "profiles": [{"profile_name": "Profile A", "plays": 5, "total_seconds": 7200}]}
        return {"buckets": [{"direct": 3, "remux": 1, "transcode": 1}], "profiles_active_24h": 2,
                "reliability": {"sessions_started": 5, "completion_rate": 0.8, "unique_profiles": 2}}
    monkeypatch.setattr(silo.SERVER, "request", fake)
    library.lib["items"]["101"]["si"] = "mv_dune2"
    s = client.get("/api/hub/servers?server=silo&days=30").json["stats"]
    assert s["source"] == "silo" and s["completed"] == 80 and s["transcoded"] == 20 and s["top"]["movies"][0]["key"] == "101"
    assert s["views"] is True and s["top"]["movies"][0]["plays"] == 1   # 0.9.0: finished views from the history, not the 5 starts Silo counts
    s = client.get("/api/hub/servers?server=silo&days=90").json["stats"]   # beyond Silo's 30 days: the history
    assert s["source"] == "history" and s["plays"] == 1
    a = client.get("/api/hub/servers").json["stats"]   # more than one server: All first, every server together
    assert a["server"] == "all" and a["plays"] == 4 and {x["name"]: x["plays"] for x in a["servers"]} == {"Plex": 3, "Silo": 1}
    with closing(tautulli.hdb()) as c:
        c.execute("DELETE FROM plays WHERE row_id BETWEEN 880000 AND 880010")
        c.commit()


def test_the_top_titles_are_split_by_kind():
    from reviewarr import serverstats
    rows = [{"title": "Show %d" % n, "key": "", "plays": 50 - n, "hours": 1, "group": "shows"} for n in range(8)]
    rows += [{"title": "Movie", "key": "101", "plays": 2, "hours": 2, "group": "movies"}, {"title": "Frieren", "key": "", "plays": 9, "hours": 1, "group": "anime"}]
    top = serverstats._split(rows)
    assert len(top["shows"]) == 5 and top["movies"][0]["title"] == "Movie" and top["anime"][0]["title"] == "Frieren"   # a movie is never hidden by episodes
