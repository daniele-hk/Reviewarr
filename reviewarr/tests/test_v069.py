"""0.6.9: Background activity (Settings › System): table, Run now, persistent Pause, the sidebar dot."""
import os

from conftest import ROOT, login, new_client, post
from reviewarr import activity, library, notify, settings, trailers

STATIC = os.path.join(ROOT, "src", "static")


def _guest(client, name="guest", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


# ---------------------------------------------------------------- permissions
def test_activity_refuses_anonymous(client):
    a = new_client(client)
    assert a.get("/api/admin/activity").status_code == 401
    assert post(a, "/api/admin/activity/feeds/run").status_code == 401
    assert post(a, "/api/admin/activity/mal/pause", {"on": True}).status_code == 401
    assert not activity.paused("mal")


def test_activity_refuses_users(client):
    g = _guest(client)
    assert g.get("/api/admin/activity").status_code == 403
    assert post(g, "/api/admin/activity/feeds/run").status_code == 403
    assert post(g, "/api/admin/activity/trailers/pause", {"on": True}).status_code == 403
    assert not activity.paused("trailers")
    assert g.get("/api/state").json["bg"] == ""   # the dot is for admins only


# ---------------------------------------------------------------- table
def test_table_lists_every_worker_in_order(client):
    rows = client.get("/api/admin/activity").json["rows"]
    assert [r["id"] for r in rows] == list(activity.ORDER)
    for r in rows:
        assert r["state"] in ("running", "queued", "paused", "resting", "idle", "off", "error")
        assert r["can_pause"] == (r["id"] in activity.PAUSABLE)


def test_one_broken_worker_never_hides_the_others(client, monkeypatch):
    monkeypatch.setattr(activity, "_artwork", lambda t: 1 / 0)
    rows = {r["id"]: r for r in client.get("/api/admin/activity").json["rows"]}
    assert rows["artwork"]["state"] == "error" and rows["artwork"]["error"] == "Status not available"
    assert len(rows) == len(activity.ORDER)


def test_estimate_needs_five_items():
    activity._seen.clear()
    assert activity._eta("x", True, 0, 100) is None
    activity._seen["x"] = (activity.time.time() - 50, 0)
    assert activity._eta("x", True, 3, 100) is None
    eta = activity._eta("x", True, 10, 100)
    assert 400 <= eta <= 500   # 10 items in 50 s, 90 to go
    assert activity._eta("x", False, 10, 100) is None and "x" not in activity._seen


# ---------------------------------------------------------------- pause
def test_pause_is_kept_in_settings_until_resumed(client):
    r = post(client, "/api/admin/activity/trailers/pause", {"on": True})
    assert r.json == {"ok": True, "paused": True}
    p = settings.load_settings()["paused"]["trailers"]   # read again from disk: it survives a restart
    assert p and p["by"] == "owner" and p["at"]
    rows = {x["id"]: x for x in client.get("/api/admin/activity").json["rows"]}
    assert rows["trailers"]["state"] == "paused" and not rows["trailers"]["can_run"]
    assert post(client, "/api/admin/activity/trailers/run").status_code == 409
    assert client.get("/api/state").json["bg"] in ("paused", "run")
    post(client, "/api/admin/activity/trailers/pause", {"on": False})
    assert not activity.paused("trailers")


def test_pause_needs_a_real_true(client):
    post(client, "/api/admin/activity/mal/pause", {"on": "yes"})
    assert not activity.paused("mal")


def test_only_some_workers_pause(client):
    assert post(client, "/api/admin/activity/backup/pause", {"on": True}).status_code == 404
    assert post(client, "/api/admin/activity/nope/run").status_code == 404
    assert "backup" not in settings.load_settings()["paused"]


def test_paused_warm_up_queues_nothing(client, monkeypatch):
    monkeypatch.setattr(trailers.tmdb, "key", lambda: "k")
    activity.set_paused("trailers", True, "owner")
    try:
        trailers._warm.update(at=0.0, done_at=0.0, pos=0)
        assert trailers.warm_tick() == 0 and trailers._warm["pos"] == 0
    finally:
        activity.set_paused("trailers", False)


def test_unknown_pause_names_are_ignored():
    assert activity.set_paused("../x", True) is False
    assert activity.paused("backup") is None


# ---------------------------------------------------------------- run now
def test_run_now_starts_feeds(client, monkeypatch):
    called = []
    monkeypatch.setattr(activity, "_bg", lambda fn: called.append(fn))
    r = post(client, "/api/admin/activity/feeds/run")
    assert r.json["ok"] and len(called) == 1


def test_run_now_explains_what_is_missing(client):
    r = post(client, "/api/admin/activity/tautulli/run")
    assert r.status_code == 409 and "Tautulli" in r.json["msg"]


# ---------------------------------------------------------------- page
def test_panel_lives_in_its_own_file():
    html = open(os.path.join(STATIC, "index.html"), encoding="utf-8").read()
    assert "/static/system.js?v=" in html
    js = open(os.path.join(STATIC, "system.js"), encoding="utf-8").read()
    assert "/api/admin/activity" in js and "innerHTML" in js and "esc(" in js


# ================================================================ B1 · Posted on
def _review(c, ref_key, posted=None, **kw):
    body = dict(ref=library.lib["items"][ref_key]["ref"], key=ref_key, title="T", body="B", rating=8, **kw)
    if posted is not None:
        body["posted"] = posted
    return post(c, "/api/reviews", body)


def test_posted_on_refuses_anonymous(client):
    a = new_client(client)
    assert a.get("/api/reviews").status_code == 401
    assert post(a, "/api/reviews", {"ref": library.lib["items"]["101"]["ref"], "rating": 8, "posted": ["imdb"]}).status_code == 401


def test_posted_on_is_saved_cleaned_and_kept(client):
    r = _review(client, "101", ["letterboxd", "imdb", "imdb", "nope", "mal", "<b>"])
    assert r.json["ok"] and r.json["review"]["posted"] == ["imdb", "letterboxd"]   # in the sites' order, each once, movie sites only
    assert _review(client, "101", "imdb").status_code == 400                         # a list, nothing else
    assert _review(client, "101").json["review"]["posted"] == ["imdb", "letterboxd"]  # not sent: left as it was
    assert _review(client, "101", []).json["review"]["posted"] == []
    sites = client.get("/api/item?key=101").json["posted_sites"]
    assert {s["id"] for s in sites} == {"imdb", "letterboxd", "trakt", "plex", "rt"}


def test_posted_on_belongs_to_its_owner(client):
    _review(client, "101", ["imdb"])
    g = _guest(client)
    assert g.get("/api/reviews").json["reviews"] == []
    assert _review(g, "101", ["trakt"]).json["review"]["posted"] == ["trakt"]
    from reviewarr.db import get_review
    assert get_review(library.lib["items"]["101"]["ref"], "owner")["posted"] == ["imdb"]


def test_anime_sites_only_where_they_take_anime(client):
    ids = lambda k: [s["id"] for s in client.get("/api/item?key=%s" % k).json["posted_sites"]]  # noqa: E731
    assert ids("101") == ["imdb", "letterboxd", "trakt", "plex", "rt"]
    assert ids("200") == ["imdb", "trakt", "plex", "rt"]
    assert ids("301") == ["imdb", "mal", "trakt", "plex", "anilist"]          # anime series: no Letterboxd, no Rotten Tomatoes
    library.lib["items"]["102"]["anime"] = True
    try:
        assert ids("102") == ["imdb", "mal", "letterboxd", "trakt", "plex", "rt", "anilist"]   # an anime movie takes them all
        assert _review(client, "102", ["rt"]).json["review"]["posted"] == ["rt"]
    finally:
        library.lib["items"]["102"]["anime"] = False
    assert _review(client, "301", ["letterboxd", "rt", "mal"]).json["review"]["posted"] == ["mal"]
    # and a site that does not fit gets no review button either
    assert all(b["id"] not in ("letterboxd", "rt") for b in client.get("/api/item?key=301").json["review_buttons"]["buttons"])


def test_rotten_tomatoes_searches_by_title(client):
    b = {x["id"]: x for x in client.get("/api/item?key=101").json["review_buttons"]["buttons"]}
    assert b["rt"]["url"] == "https://www.rottentomatoes.com/search?search=Dune%3A%20Part%20Two"


def test_custom_review_buttons_grow_the_list(client):
    post(client, "/api/me/review-buttons", {"custom": [{"name": "Serializd", "url": "https://www.serializd.com/search?q={title}", "sections": ["show"]}]})
    sites = client.get("/api/item?key=200").json["posted_sites"]
    cid = next(s["id"] for s in sites if s["name"] == "Serializd")
    assert _review(client, "200", [cid]).json["review"]["posted"] == [cid]
    assert _review(client, "101", [cid]).json["review"]["posted"] == []   # a show site is not offered on a movie


def test_old_databases_get_the_posted_column(tmp_path):
    import sqlite3
    from reviewarr.db import init_db
    path = str(tmp_path / "old.db")
    with sqlite3.connect(path) as c:
        c.execute("""CREATE TABLE reviews (owner TEXT NOT NULL DEFAULT '', ref TEXT NOT NULL, level TEXT, label TEXT, imdb TEXT,
                     plex_key TEXT, title TEXT, body TEXT, rating REAL, created TEXT, updated TEXT, genres TEXT DEFAULT '',
                     PRIMARY KEY (owner, ref))""")
        c.execute("INSERT INTO reviews (owner, ref, title) VALUES ('a', 'r', 'x')")
    init_db(path)
    with sqlite3.connect(path) as c:
        assert c.execute("SELECT posted FROM reviews").fetchone() == ("",)


def test_review_code_lives_in_its_own_files():
    html = open(os.path.join(STATIC, "index.html"), encoding="utf-8").read()
    for f in ("review.js", "myreviews.js", "tools.js"):
        assert "/static/%s?v=" % f in html
    app = open(os.path.join(STATIC, "app.js"), encoding="utf-8").read()
    assert "function renderEditor" not in app and "function viewReviews" not in app and "function toolCompare" not in app
    js = open(os.path.join(STATIC, "review.js"), encoding="utf-8").read()
    assert "function postedMarks" in js and "esc(s.name)" in js


# ================================================================ A · Season finished, review already written
def _finale(days_ago=3, ep=2, total=2, next_season=None):
    from datetime import date, timedelta
    from reviewarr.tmdb import tmdb_cache
    tmdb_cache["shows"]["tt14452776"] = {"status": "Returning Series", "seasons": {"1": total, "2": 2},
                                        "next_ep": {"season": next_season}, "fetched": "2099-01-01T00:00:00+00:00",
                                        "ends": {"1": {"date": (date.today() - timedelta(days=days_ago)).isoformat(), "ep": ep}}}


def _age_review(who, ref, day):
    from reviewarr.db import db
    with db() as c:
        c.execute("UPDATE reviews SET updated = ? WHERE owner = ? AND ref = ?", (day + "T10:00:00+00:00", who, ref))
        c.commit()


def _seasonrev(who):
    return [n for n in notify.notices(who)[0] if n["kind"] == "seasonrev"]


def test_season_finished_after_the_review_asks_once(client):
    from reviewarr.tmdb import tmdb_cache
    try:
        _finale()
        ref = library.lib["items"]["201"]["ref"]
        _review(client, "201")
        _age_review("owner", ref, "2020-01-01")
        notify.due_for("owner")
        n = _seasonrev("owner")
        assert len(n) == 1 and n[0]["link"] == "#/title/201/edit" and "Season 1 finished" in n[0]["title"]
        notify.due_for("owner")
        assert len(_seasonrev("owner")) == 1
        # Keep as it is: remembered, never asked again for that season
        g = _guest(client)
        assert post(g, "/api/notices/keep", {"id": n[0]["id"]}).status_code == 404     # not their notice
        assert post(new_client(client), "/api/notices/keep", {"id": n[0]["id"]}).status_code == 401
        assert post(client, "/api/notices/keep", {"id": n[0]["id"]}).json["ok"]
        assert _seasonrev("owner") == []
        notify.due_for("owner")
        assert _seasonrev("owner") == []
    finally:
        tmdb_cache["shows"].pop("tt14452776", None)


def test_no_question_when_the_review_is_newer_or_the_season_still_airs(client):
    from reviewarr.tmdb import tmdb_cache
    try:
        _review(client, "201")                       # written today, after the finale
        _finale()
        notify.due_for("owner")
        assert _seasonrev("owner") == []
        _age_review("owner", library.lib["items"]["201"]["ref"], "2020-01-01")
        for kw in ({"next_season": 1}, {"ep": 1}, {"days_ago": 200}):   # still airing, episodes missing, too long ago
            _finale(**kw)
            notify.due_for("owner")
            assert _seasonrev("owner") == [], kw
    finally:
        tmdb_cache["shows"].pop("tt14452776", None)


def test_a_show_review_asks_only_for_seasons_watched(client):
    from reviewarr.tmdb import tmdb_cache
    try:
        ref = library.lib["items"]["200"]["ref"]
        _review(client, "200")
        _age_review("owner", ref, "2020-01-01")
        _finale()
        notify.due_for("owner")
        n = _seasonrev("owner")   # season 1 is watched to the end on the Plex account
        assert len(n) == 1 and n[0]["link"] == "#/title/200/edit" and "Season 1 " in n[0]["title"]
        g = _guest(client)
        assert post(g, "/api/notices/keep", {"id": n[0]["id"]}).status_code == 404   # not theirs
        # season 2 finished too, but it is not watched: no question about it
        tmdb_cache["shows"]["tt14452776"]["ends"]["2"] = dict(tmdb_cache["shows"]["tt14452776"]["ends"]["1"])
        notify.due_for("owner")
        assert len(_seasonrev("owner")) == 1
        # a plain user has no viewing data: a review of the whole show never asks
        _review(g, "200")
        _age_review("guest", ref, "2020-01-01")
        notify.due_for("guest")
        assert _seasonrev("guest") == []
    finally:
        tmdb_cache["shows"].pop("tt14452776", None)


def test_keep_refuses_other_kinds(client):
    notify.add_notice("owner", "review", "x", "", "#/home", "rev:x", [])
    nid = notify.notices("owner")[0][0]["id"]
    assert post(client, "/api/notices/keep", {"id": nid}).status_code == 404
    assert len(notify.notices("owner")[0]) == 1


def test_tmdb_keeps_the_finale_of_each_season(monkeypatch):
    from reviewarr import tmdb
    last = {"season_number": 1, "episode_number": 8, "air_date": "2026-10-01"}
    monkeypatch.setattr(tmdb, "tmdb_get", lambda path, **kw: {"tv_results": [{"id": 5}]} if path.startswith("/find") else {"last_episode_to_air": dict(last)})
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(tmdb, "write_json", lambda *a, **k: None)
    try:
        tmdb.tmdb_refresh(force=True)
        last.update(season_number=2, episode_number=1, air_date="2026-11-01")
        tmdb.tmdb_refresh(force=True)
        assert tmdb.tmdb_cache["shows"]["tt14452776"]["ends"] == {"1": {"date": "2026-10-01", "ep": 8}, "2": {"date": "2026-11-01", "ep": 1}}
    finally:
        for k in ("tt14452776", "tt22248376"):
            tmdb.tmdb_cache["shows"].pop(k, None)


# ================================================================ D · Ratings sync with Letterboxd and Trakt
def _upload(c, text, name="ratings.csv"):
    import io
    return c.post("/api/tools/upload", data={"file": (io.BytesIO(text.encode("utf-8")), name)}, headers={"X-CSRF-Token": c.csrf})


def _drop_csv():
    from reviewarr import ratesync
    ratesync.remove("owner")


def test_ratings_csv_refuses_anonymous(client):
    # 0.8.14: every user has their own file (tests/test_v0814.py); anonymous is still refused
    assert _upload(new_client(client), "Const,Your Rating\ntt1234567,8").status_code == 401


def test_the_format_comes_from_the_header():
    from reviewarr.ratesync import csv_format
    assert csv_format("Const,Your Rating,Date Rated,Title") == "imdb"
    assert csv_format("Date,Name,Year,Letterboxd URI,Rating") == "letterboxd"
    assert csv_format("rated_at,type,title,year,rating,trakt_id,imdb_id,tmdb_id") == "trakt"
    assert csv_format("title,year,rating") == "" and csv_format("") == ""


def test_letterboxd_half_stars_matched_by_title_and_year(client, monkeypatch):
    from reviewarr import plex
    monkeypatch.setattr(plex, "configured", lambda: True)   # the admin writes on the server account
    try:
        r = _upload(client, "Date,Name,Year,Letterboxd URI,Rating\n2026-01-01,Dune: Part Two,2024,https://boxd.it/a,4.5\n"
                            "2026-01-02,Past Lives,2023,https://boxd.it/b,0.5\n2026-01-03,Unknown Film,1999,https://boxd.it/c,3\n"
                            "2026-01-04,Oppenheimer,2023,https://boxd.it/d,\n")
        assert r.json["ok"] and r.json["source"] == "Letterboxd" and r.json["rows"] == 3
        rows = {x["imdb_title"]: x for x in client.get("/api/tools/sync").json["rows"]}
        assert rows["Dune: Part Two"]["imdb"] == "tt15239678" and rows["Dune: Part Two"]["imdb_rating"] == 9
        assert rows["Past Lives"]["imdb_rating"] == 1
        assert rows["Unknown Film"]["status"] == "missing" and rows["Unknown Film"]["id"].startswith("lb:")
        assert post(client, "/api/tools/skip", {"ids": [rows["Past Lives"]["id"]]}).json["ok"]
        rows = {x["imdb_title"]: x for x in client.get("/api/tools/sync").json["rows"]}
        assert rows["Past Lives"]["status"] in ("skipped", "same")
    finally:
        _drop_csv()


def test_trakt_csv_keeps_whole_titles(client):
    try:
        r = _upload(client, "rated_at,type,title,year,rating,imdb_id\n2026-01-01,movie,Dune: Part Two,2024,8,tt15239678\n"
                            "2026-01-01,episode,The Bear,2022,9,tt9110000\n2026-01-01,show,The Bear,2022,7,tt14452776\n"
                            "2026-01-01,movie,Bad,2020,11,tt1234567\n")
        assert r.json["ok"] and r.json["source"] == "Trakt" and r.json["rows"] == 2
        assert client.get("/api/tools/csv").json["source"] == "Trakt"
    finally:
        _drop_csv()


def test_ratings_csv_limits(client, monkeypatch):
    from reviewarr import ratesync
    try:
        assert _upload(client, "title,year,rating\nx,2020,5").status_code == 400
        monkeypatch.setattr(ratesync, "MAX_ROWS", 3)
        assert _upload(client, "Const,Your Rating\n" + "tt1234567,8\n" * 5).status_code == 400
        assert _upload(client, "Const,Your Rating\n" + "tt1234567,8\n" * 2).json["ok"]
        monkeypatch.setattr(ratesync, "MAX_BYTES", 10)
        assert _upload(client, "Const,Your Rating\ntt1234567,8\n").status_code == 400
    finally:
        _drop_csv()


# ---------------------------------------------------------------- 0.6.9 review fixes
def test_plex_takes_reviews_too(client):
    # 0.7.0: Plex is a Posted on mark only; the title page's own Plex button opens the media on the user's server
    j = client.get("/api/item?key=101").json
    assert "plex" not in {x["id"] for x in j["review_buttons"]["buttons"]}
    assert "plex" in {s["id"] for s in j["posted_sites"]}


def test_posted_alone_keeps_the_review_as_it_is(client):
    ref = library.lib["items"]["101"]["ref"]
    _review(client, "101")
    _age_review("owner", ref, "2020-01-01")
    r = post(client, "/api/reviews/posted", {"ref": ref, "posted": ["plex", "nope", "mal", "imdb"]})
    assert r.json["ok"] and r.json["posted"] == ["imdb", "plex"]
    from reviewarr.db import get_review
    rv = get_review(ref, "owner")
    assert rv["posted"] == ["imdb", "plex"] and rv["updated"].startswith("2020-01-01") and rv["body"] == "B"
    assert post(client, "/api/reviews/posted", {"ref": ref, "posted": "imdb"}).status_code == 400


def test_posted_alone_refuses_anonymous_and_other_users(client):
    ref = library.lib["items"]["101"]["ref"]
    _review(client, "101", ["imdb"])
    assert post(new_client(client), "/api/reviews/posted", {"ref": ref, "posted": ["plex"]}).status_code == 401
    g = _guest(client)
    assert post(g, "/api/reviews/posted", {"ref": ref, "posted": ["plex"]}).status_code == 404   # they have no review of it
    from reviewarr.db import get_review
    assert get_review(ref, "owner")["posted"] == ["imdb"]


def test_a_broken_csv_is_refused_and_never_breaks_the_tool(client):
    from reviewarr import ratesync
    try:
        huge = "Const,Your Rating,Title\ntt1234567,8,\"" + "x" * 200000 + "\"\n"
        r = _upload(client, huge)
        assert r.status_code == 400 and "cell" in r.json["msg"]
        os.makedirs(ratesync.DIR, exist_ok=True)
        with open(ratesync.path_of("owner"), "w", encoding="utf-8") as f:   # a file broken on disk reads as empty, not as a 500
            f.write(huge)
        ratesync._cache.clear()
        assert client.get("/api/tools/csv").status_code == 200
        assert client.get("/api/tools/sync").status_code == 200
    finally:
        _drop_csv()


def test_a_review_over_several_lines_is_one_row(client, monkeypatch):
    from reviewarr import ratesync
    monkeypatch.setattr(ratesync, "MAX_ROWS", 2)
    try:
        text = "Date,Name,Year,Letterboxd URI,Rating,Review\n" + "2026-01-01,Past Lives,2023,https://boxd.it/b,4,\"one\ntwo\nthree\"\n" * 2
        assert _upload(client, text).json["ok"]
    finally:
        _drop_csv()


# ---------------------------------------------------------------- My reviews › Select (bulk changes)
def _bulk(c, refs, action, add=None, remove=None):
    return post(c, "/api/reviews/bulk", {"refs": refs, "action": action, "add": add or [], "remove": remove or []})


def test_bulk_refuses_anonymous_and_bad_input(client):
    ref = library.lib["items"]["101"]["ref"]
    _review(client, "101")
    assert _bulk(new_client(client), [ref], "posted", ["imdb"]).status_code == 401
    assert post(new_client(client), "/api/reviews/export", {"refs": [ref], "format": "json"}).status_code == 401
    assert _bulk(client, [ref], "rename").status_code == 400
    assert _bulk(client, "x", "posted").status_code == 400
    assert post(client, "/api/reviews/bulk", {"refs": [ref], "action": "tags", "add": "x"}).status_code == 400
    assert _bulk(client, [ref], "tags", ["<b>"]).status_code == 400


def test_bulk_posted_only_where_the_site_fits(client):
    from reviewarr.db import get_review
    movie, show = library.lib["items"]["101"]["ref"], library.lib["items"]["200"]["ref"]
    _review(client, "101", ["imdb"])
    _review(client, "200")
    _age_review("owner", movie, "2020-01-01")
    r = _bulk(client, [movie, show], "posted", ["letterboxd", "plex", "nope"])
    assert r.json["ok"] and r.json["changed"] == 2 and r.json["skipped"] == 1     # no Letterboxd on a show
    assert get_review(movie, "owner")["posted"] == ["imdb", "letterboxd", "plex"]
    assert get_review(movie, "owner")["updated"].startswith("2020-01-01")       # text and dates stay as they are
    assert get_review(show, "owner")["posted"] == ["plex"]
    assert _bulk(client, [movie, show], "posted", remove=["plex"]).json["changed"] == 2
    assert get_review(movie, "owner")["posted"] == ["imdb", "letterboxd"]


def test_bulk_never_touches_other_users(client):
    from reviewarr.db import get_review
    ref = library.lib["items"]["101"]["ref"]
    _review(client, "101", ["imdb"])
    g = _guest(client)
    assert _bulk(g, [ref], "posted", ["plex"]).json["changed"] == 0
    assert _bulk(g, [ref], "tags", ["mine"]).json["changed"] == 0
    assert _bulk(g, [ref], "delete").json["changed"] == 0
    r = post(g, "/api/reviews/export", {"refs": [ref], "format": "json"})
    assert r.status_code == 200 and r.get_json() == []
    rv = get_review(ref, "owner")
    assert rv and rv["posted"] == ["imdb"]
    from reviewarr.db import tag_map
    assert tag_map("owner").get(ref) is None


def test_bulk_tags_add_remove_and_limit(client, monkeypatch):
    from reviewarr import routes
    from reviewarr.db import tag_map
    a, b = library.lib["items"]["101"]["ref"], library.lib["items"]["102"]["ref"]
    _review(client, "101")
    _review(client, "102")
    assert _bulk(client, [a, b], "tags", ["rewatch", "Rewatch", " fav "]).json["changed"] == 2
    assert sorted(tag_map("owner")[a]) == ["fav", "rewatch"]
    assert _bulk(client, [a, b], "tags", remove=["REWATCH"]).json["changed"] == 2
    assert tag_map("owner")[b] == ["fav"]
    monkeypatch.setattr(routes, "TAGS_PER_ITEM", 1)
    r = _bulk(client, [a], "tags", ["more"])
    assert r.json["changed"] == 0 and r.json["skipped"] == 1 and tag_map("owner")[a] == ["fav"]


def test_bulk_delete_and_export_some(client):
    from reviewarr.db import get_review
    a, b = library.lib["items"]["101"]["ref"], library.lib["items"]["102"]["ref"]
    _review(client, "101")
    _review(client, "102")
    r = post(client, "/api/reviews/export", {"refs": [a], "format": "json"})
    assert [x["ref"] for x in r.get_json()] == [a]
    assert post(client, "/api/reviews/export", {"refs": [], "format": "csv"}).status_code == 400
    assert _bulk(client, [a], "delete").json["changed"] == 1
    assert get_review(a, "owner") is None and get_review(b, "owner")


def test_letterboxd_year_one_apart_when_the_title_is_unique(client):
    try:
        _upload(client, "Date,Name,Year,Letterboxd URI,Rating\n2026-01-01,Dune: Part Two,2023,https://boxd.it/a,4\n"
                        "2026-01-02,Past Lives,2020,https://boxd.it/b,3\n")
        rows = {x["imdb_title"]: x for x in client.get("/api/tools/sync").json["rows"]}
        assert rows["Dune: Part Two"]["imdb"] == "tt15239678"     # 2023 on Letterboxd, 2024 on Plex: the only Dune: Part Two
        assert rows["Past Lives"]["imdb"] == ""                     # three years apart: not the same film
    finally:
        _drop_csv()


def test_account_lives_in_its_own_file():
    html = open(os.path.join(STATIC, "index.html"), encoding="utf-8").read()
    assert html.index("account.js") < html.index("/static/app.js")
    app = open(os.path.join(STATIC, "app.js"), encoding="utf-8").read()
    assert "async function setAccount" not in app
    acc = open(os.path.join(STATIC, "account.js"), encoding="utf-8").read()   # 0.8.11: the Account tab split in four
    assert all("async function " + f in acc for f in ("setLook", "setReviews", "setMyServers", "setSignin"))


def test_select_works_in_every_view_and_marks_are_opt_in():
    js = open(os.path.join(STATIC, "myreviews.js"), encoding="utf-8").read()
    assert 'mode = pref("rvMode", "cards")' in js                # Select no longer forces the cards view
    assert '"row2", r)' in js and '"bn", r)' in js               # list rows and banners can be picked
    assert 'pref("rvPostedMarks", false)' in js                  # Posted on marks outside Select: off by default
    assert 'pref("rvPostedMarks", false)' in open(os.path.join(STATIC, "account.js"), encoding="utf-8").read()
    assert "confirm(" not in js                                   # delete asks with its own warning, not a browser confirm
    assert "typed = n >= 5 || (every && n > 1)" in js
