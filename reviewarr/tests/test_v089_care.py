"""0.8.9 Library care: admins delete in Radarr / Sonarr, with the files, what came in through
Reviewarr. Admins only, locked settings (Edit = password once per sign-in), a guard on big batches with the
password, protections, notices, the request becomes "removed" and is never approved on its own afterwards."""
from datetime import date, datetime, timedelta

import pytest

from conftest import OWNER, OWNER_PW, login, new_client, post  # noqa: I001
from reviewarr import arr, care, logs, medialinks, reqs
from reviewarr.db import db
from test_v086_external import _guest

ADMIN_ROUTES = [("get", "/api/care"), ("get", "/api/care/history"), ("post", "/api/care/unlock"), ("post", "/api/care/lock"),
                ("post", "/api/care/settings"), ("post", "/api/care/rules"), ("post", "/api/care/rules/1/delete"),
                ("post", "/api/care/preview"), ("post", "/api/care/plan"), ("post", "/api/care/spare"), ("post", "/api/care/date"),
                ("post", "/api/care/delete")]


@pytest.fixture
def world(monkeypatch):
    """Radarr with three movies (TMDB 11, 12, 13 = internal ids 1, 2, 3), watch data that is fresh, deletes recorded."""
    st = {"deleted": [], "overlay": {}, "fail": False}
    monkeypatch.setattr(arr, "configured", lambda app: app == "radarr")
    status = {11: {"id": 1, "size": 40 * 1024 ** 3, "has_file": True, "added": "2026-01-01T10:00:00", "seasons": {}},
              12: {"id": 2, "size": 20 * 1024 ** 3, "has_file": True, "added": "2026-01-01T10:00:00", "seasons": {}},
              13: {"id": 3, "size": 10 * 1024 ** 3, "has_file": True, "added": "2026-01-01T10:00:00", "seasons": {}}}
    st["status"] = status

    def care_status(app):
        if st["fail"]:
            raise OSError("down")
        return {k: v for k, v in status.items() if k not in st["deleted_tmdb"]} if st.get("deleted_tmdb") else dict(status)
    monkeypatch.setattr(arr, "care_status", care_status)
    monkeypatch.setattr(arr, "recycle_bin", lambda app: {"path": "", "days": 0})

    def radarr_delete(mid, exclude=False):
        st["deleted"].append(mid)
        st.setdefault("excluded", []).append(exclude)
        st.setdefault("deleted_tmdb", set()).update(t for t, v in status.items() if v["id"] == mid)
    monkeypatch.setattr(arr, "radarr_delete", radarr_delete)
    monkeypatch.setattr(medialinks, "overlay", lambda who, items: st["overlay"].get(who.lower()))
    monkeypatch.setattr(care, "watch_ok", lambda: (True, ""))
    care._status_cache["val"] = None
    care._grants.clear()
    yield st
    care._status_cache["val"] = None
    care._grants.clear()


def _request(owner, tmdb_id, key, arrived_days=30, title=None):
    at = (datetime.now() - timedelta(days=arrived_days)).isoformat(timespec="seconds")
    with db() as c:
        cur = c.execute("INSERT INTO requests (kind, ext_id, title, year, item_key, app, arr_id, owner, at, state, arrived_at, in_lib_at) "
                        "VALUES ('movie', ?, ?, '2024', ?, 'radarr', ?, ?, ?, 'available', ?, ?)",
                        (tmdb_id, title or "Movie %d" % tmdb_id, key, tmdb_id, owner, at, at, at))
        c.commit()
        return "r%d" % cur.lastrowid


def _link(who):
    with db() as c:
        c.execute("INSERT OR REPLACE INTO media_links (owner, server, account, linked, read_at) VALUES (?, 'plex', ?, ?, ?)", (who, who, "x", datetime.now().isoformat()))
        c.commit()


def _setup(client, **kw):
    body = dict({"hour": 4, "preview_only": False, "ask_first": False, "guard": True, "guard_pct": 20, "password": OWNER_PW}, **kw)
    r = post(client, "/api/care/settings", body)
    assert r.json["ok"], r.json


# ---------------------------------------------------------------- who may call what
def test_every_care_route_refuses_strangers_and_users(client):
    stranger = new_client(client)
    for m, path in ADMIN_ROUTES + [("get", "/api/care/leaving"), ("post", "/api/care/postpone")]:
        r = stranger.get(path) if m == "get" else post(stranger, path, {})
        assert r.status_code == 401, path
    g = _guest(client)
    for m, path in ADMIN_ROUTES:
        r = g.get(path) if m == "get" else post(g, path, {"refs": ["r1"], "ref": "r1", "password": "Guest-word-123!"})
        assert r.status_code == 403, path
    assert g.get("/api/care/leaving").json == {"ok": True, "items": []}


def test_a_user_postpones_only_their_own_title_and_once(client, world):
    g = _guest(client)
    ref = _request("guest", 11, "101")
    other = _request(OWNER, 12, "102")
    for r in (ref, other):
        care._put_plan(r, due=(date.today() + timedelta(days=3)).isoformat(), notified="x", why="rule: Never started")
    assert post(g, "/api/care/postpone", {"ref": other}).status_code == 404      # somebody else's request
    assert post(g, "/api/care/postpone", {"ref": "x; drop"}).status_code == 404
    r = post(g, "/api/care/postpone", {"ref": ref})
    assert r.json["ok"] and r.json["due"] == (date.today() + timedelta(days=33)).isoformat()
    assert post(g, "/api/care/postpone", {"ref": ref}).status_code == 409        # once
    items = g.get("/api/care/leaving").json["items"]
    assert [i["ref"] for i in items] == [other]                                  # the postponed one leaves in 33 days
    assert "owners" not in items[0] and "size" not in items[0]                   # who asked: admins only
    assert client.get("/api/care/leaving").json["items"][0]["owners"] == [OWNER]


# ---------------------------------------------------------------- the lock
def test_settings_are_locked_behind_edit_with_the_password(client, world):
    body = {"hour": 5, "preview_only": True, "ask_first": True, "guard": True, "guard_pct": 20}
    r = post(client, "/api/care/settings", body)                                  # first setup: the password comes with it
    assert r.status_code == 403 and r.json["reauth"]
    assert post(client, "/api/care/settings", dict(body, password="wrong")).status_code == 403
    assert post(client, "/api/care/settings", dict(body, password=OWNER_PW)).json["ok"]
    assert care.settings()["setup"] and care.settings()["hour"] == 5
    other = new_client(client)                                                    # the same admin, another sign-in
    login(other, OWNER, OWNER_PW)
    r = post(other, "/api/care/settings", dict(body, hour=6))
    assert r.status_code == 403 and r.json["locked"]
    assert post(other, "/api/care/rules", {"rule": {"id": 1, "days": 30, "state": "on"}}).status_code == 403
    assert post(other, "/api/care/unlock", {"password": "nope"}).status_code == 403
    assert post(other, "/api/care/unlock", {"password": OWNER_PW}).json["ok"]
    assert post(other, "/api/care/settings", dict(body, hour=6)).json["ok"]       # Save asks nothing once unlocked
    assert post(other, "/api/care/rules", {"rule": {"id": 1, "days": 30, "state": "on"}}).json["ok"]
    assert next(r for r in care.settings()["rules"] if r["id"] == 1)["state"] == "on"
    post(other, "/api/care/lock", {})
    assert post(other, "/api/care/settings", body).status_code == 403
    assert logs.query(q="Library care opened")


def test_rules_are_checked(client, world):
    _setup(client)
    bad = [{"name": "", "spec": {"op": "and", "items": [{"p": "watched"}]}},
           {"name": "x", "spec": {"op": "xor", "items": [{"p": "watched"}]}},
           {"name": "x", "spec": {"op": "and", "items": [{"p": "rm -rf"}]}},
           {"name": "x", "spec": {"op": "and", "items": [{"p": "size_over", "n": True}]}},
           {"name": "x", "spec": {"op": "and", "items": [{"p": "watched"}] * 13}},
           {"id": 999, "name": "x", "spec": {"op": "and", "items": [{"p": "watched"}]}}]
    for rule in bad:
        assert post(client, "/api/care/rules", {"rule": rule}).status_code in (400, 404), rule
    r = post(client, "/api/care/rules", {"rule": {"name": "Big and watched", "state": "preview", "after": 14,
                                                   "spec": {"op": "and", "items": [{"p": "size_over", "n": 30}, {"op": "or", "items": [{"p": "watched"}, {"p": "arrived_over", "n": 180}]}]}}})
    assert r.json["ok"]
    assert post(client, "/api/care/rules/1/delete", {}).status_code == 400        # built in: only switched off
    assert post(client, "/api/care/rules/%d/delete" % r.json["id"], {}).json["ok"]


# ---------------------------------------------------------------- deleting
def test_delete_now_deletes_in_radarr_and_writes_it_down(client, world):
    _guest(client)
    _link("guest")
    world["overlay"]["guest"] = {}
    ref = _request("guest", 11, "101", title="Dune: Part Two")
    j = client.get("/api/care").json
    t = next(t for t in j["titles"] if t["ref"] == ref)
    assert t["size"] == 40 * 1024 ** 3 and t["people"] == [{"user": "guest", "state": "never", "at": ""}] and t["key"] == "101"
    assert post(client, "/api/care/delete", {"refs": ["r99999"]}).status_code == 404
    assert post(client, "/api/care/delete", {"refs": [ref, "../x"]}).status_code == 404
    r = post(client, "/api/care/delete", {"refs": [ref]})
    assert r.json["ok"] and r.json["deleted"] == [ref] and world["deleted"] == [1]
    with db() as c:
        assert c.execute("SELECT state FROM requests WHERE id = ?", (int(ref[1:]),)).fetchone()[0] == "removed"
        assert c.execute("SELECT title, by FROM care_history").fetchone() == ("Dune: Part Two", OWNER)
        assert c.execute("SELECT COUNT(*) FROM notices WHERE owner = 'guest' AND title LIKE '%was removed'").fetchone()[0] == 1
    assert [e for e in logs.query(cat="security", q="Library care deleted Dune")]
    assert care.removed_before("movie", 11)                                       # asked again: an admin decides
    assert client.get("/api/care/history").json["items"][0]["title"] == "Dune: Part Two"


def test_a_big_batch_needs_the_password(client, world):
    for n in range(6):
        world["status"][20 + n] = {"id": 20 + n, "size": 1, "has_file": True, "added": "", "seasons": {}}
    refs = [_request(OWNER, 20 + n, "") for n in range(6)]
    r = post(client, "/api/care/delete", {"refs": refs})
    assert r.status_code == 403 and r.json["guard"] and not world["deleted"]
    r = post(client, "/api/care/delete", {"refs": refs, "password": OWNER_PW})
    assert r.json["ok"] and len(world["deleted"]) == 6


def test_radarr_unreachable_deletes_nothing(client, world):
    ref = _request(OWNER, 11, "101")
    world["fail"] = True
    care._status_cache["val"] = None
    assert post(client, "/api/care/delete", {"refs": [ref]}).status_code == 502
    assert not world["deleted"]


# ---------------------------------------------------------------- the daily run
def test_the_daily_run_plans_with_a_notice_then_deletes_on_the_day(client, world):
    _guest(client)
    _link("guest")
    world["overlay"]["guest"] = {}
    _setup(client)
    assert post(client, "/api/care/rules", {"rule": {"id": 1, "days": 10, "state": "on"}}).json["ok"]
    ref = _request("guest", 11, "101", arrived_days=30)
    kept = _request("guest", 12, "102", arrived_days=30)
    with db() as c:   # somebody rated it: protected
        c.execute("INSERT INTO reviews (owner, ref, level, label, rating) VALUES ('owner', ?, 'movie', 'x', 8)", (client.get("/api/item?key=102").json["ref"],))
        c.commit()
    res = care.run()
    assert res["planned"] == 1 and not world["deleted"]
    p = care.plans()[ref]
    assert p["due"] == (date.today() + timedelta(days=7)).isoformat() and p["why"] == "rule: Never started"
    assert kept not in care.plans()
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM notices WHERE owner = 'guest' AND title LIKE '% leaves on %'").fetchone()[0] == 1
    care._put_plan(ref, due=date.today().isoformat())
    care.run()
    assert world["deleted"] == [1]


def test_ask_first_and_preview_only_delete_nothing(client, world):
    _guest(client)
    _link("guest")
    world["overlay"]["guest"] = {}
    _setup(client, ask_first=True)
    # 0.8.13 (hardening): on the day a plan is deleted only if a rule still asks for it, so a rule does here
    assert post(client, "/api/care/rules", {"rule": {"id": 1, "days": 10, "state": "on"}}).json["ok"]
    ref = _request("guest", 11, "101")
    care._put_plan(ref, due=date.today().isoformat(), notified="x", why="test")
    care.run()
    assert not world["deleted"] and care.plans()[ref]["held"] == "ask"
    care._save(preview_only=True)
    care._put_plan(ref, held="")
    res = care.run()
    assert res["preview"] and not world["deleted"] and care.plans()[ref]["held"] == ""


def test_without_watch_data_the_run_stops(client, world, monkeypatch):
    _setup(client)
    _request(OWNER, 11, "101")
    monkeypatch.setattr(care, "watch_ok", lambda: (False, "No fresh watch data"))
    res = care.run()
    assert res["stopped"] and not world["deleted"]
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM notices WHERE owner = 'owner' AND title LIKE 'Library care stopped%'").fetchone()[0] == 1


def test_a_user_without_a_link_is_never_guessed(client, world):
    _guest(client)                                                                # no Plex / Jellyfin link
    _setup(client)
    assert post(client, "/api/care/rules", {"rule": {"id": 1, "days": 1, "state": "on"}}).json["ok"]
    ref = _request("guest", 11, "101", arrived_days=400)
    assert care.run()["planned"] == 0
    assert post(client, "/api/care/plan", {"ref": ref, "mode": "watched"}).status_code == 400
    assert post(client, "/api/care/plan", {"ref": ref, "mode": "after", "days": 30}).json["ok"]


def test_a_new_request_after_a_removal_waits_for_an_admin(client, world):
    src = open(reqs.__file__, encoding="utf-8").read()
    assert "gone = removed_before(kind, ext_id)" in src and "if auto and not gone:" in src


def test_conditions_join_with_and_or_per_step(client, world, monkeypatch):
    from reviewarr import care as cm
    vals = {"a": True, "b": False, "c": True}
    monkeypatch.setattr(cm, "_piece", lambda p, e, f: vals[p["v"]])
    rule = lambda items: {"spec": {"items": items}}   # noqa: E731
    a, b, c = {"p": "x", "v": "a"}, {"p": "x", "v": "b"}, {"p": "x", "v": "c"}
    assert cm.matches(rule([a, dict(b, join="and"), dict(c, join="or")]), {}, None)          # (a AND b) OR c
    assert not cm.matches(rule([b, dict(a, join="and"), dict(b, join="or")]), {}, None)
    assert cm.matches(rule([c, {"join": "and", "items": [b, dict(a, join="or")]}]), {}, None)  # c AND (b OR a)
    assert not cm.matches(rule([b, {"join": "or", "items": [a, dict(b, join="and")]}]), {}, None)
    assert cm.matches({"spec": {"op": "or", "items": [b, a]}}, {}, None)                     # a rule saved before: one op for all


def test_who_asked_is_one_of_the_users_and_ratings_have_a_source(client, world):
    _setup(client)
    _guest(client)
    ok = {"name": "Guest's", "spec": {"items": [{"p": "asked_by", "v": "GUEST"}, {"p": "rating_under", "src": "anilist", "n": 6.5, "join": "or"}]}}
    r = post(client, "/api/care/rules", {"rule": ok})
    assert r.json["ok"]
    saved = next(x for x in care.settings()["rules"] if x["id"] == r.json["id"])
    # a rating of the first builder (under 6.5 / 10) becomes AniList's own scale: under 65 %
    assert saved["spec"]["items"] == [{"p": "asked_by", "v": "guest"}, {"p": "rating", "src": "anilist", "op": "lt", "n": 65.0, "join": "or"}]
    for bad in ({"p": "asked_by", "v": "nobody-here"}, {"p": "rating_under", "src": "evil", "n": 5}, {"p": "rating", "src": "imdb", "op": "lt", "n": 11},
                {"p": "rating", "src": "tomatoes", "op": "like", "n": 50}, {"p": "rating", "src": "letterboxd", "op": "ge", "n": 6}):
        assert post(client, "/api/care/rules", {"rule": {"name": "x", "spec": {"items": [bad]}}}).status_code == 400
    assert post(client, "/api/care/rules", {"rule": {"name": "x", "spec": {"items": [{"p": "watched"}, {"p": "watched", "join": "xor"}]}}}).status_code == 400
    j = client.get("/api/care").json
    assert "guest" in j["users"] and j["rating_sources"]["myanimelist"] == {"name": "MyAnimeList", "of": 10, "step": 0.01}


def test_a_rating_compares_on_the_sources_own_scale(monkeypatch):
    from reviewarr import care as cm
    vals = {"imdb": 7.5, "tomatoes": 85.0, "letterboxd": 3.75}
    monkeypatch.setattr(cm, "_rating", lambda e, f, src: vals.get(src))
    hit = lambda **p: cm._piece(dict({"p": "rating"}, **p), {}, None)   # noqa: E731
    assert hit(src="imdb", op="lt", n=8) and not hit(src="imdb", op="gt", n=7.5) and hit(src="imdb", op="ge", n=7.5)
    assert hit(src="imdb", op="eq", n=7.5) and not hit(src="imdb", op="eq", n=7.6)
    assert hit(src="tomatoes", op="ge", n=85) and hit(src="tomatoes", op="le", n=90) and not hit(src="tomatoes", op="lt", n=85)
    assert hit(src="letterboxd", op="eq", n=3.75) and not hit(src="letterboxd", op="eq", n=3.8)
    assert not hit(src="metacritic", op="lt", n=100)                          # no rating from that source: never
    assert cm._piece({"p": "rating_under", "src": "tomatoes", "n": 9}, {}, None)   # first builder: under 9 / 10 = under 90 %


def test_titles_the_admins_lists_added_earlier_are_looked_after(client, world):
    from reviewarr import reqlists
    with db() as c:
        c.execute("INSERT INTO request_lists (owner, provider, ref, added, name, recent) VALUES (?, 'mdblist', 'haki/movies', 'x', 'Movies 7+', ?)",
                  (OWNER, '[{"key": "tmdb:movie:12", "title": "Furious", "year": "2025"}, {"key": "tmdb:movie:999", "title": "Gone"}, {"key": "mal:5"}]'))
        c.execute("INSERT INTO request_lists (owner, provider, ref, added, recent) VALUES ('guest', 'mdblist', 'g/x', 'x', '[{\"key\": \"tmdb:movie:13\"}]')")
        c.commit()
    assert reqlists.PROVIDERS["mdblist"] == "MDBList"
    titles = client.get("/api/care").json["titles"]
    assert [(t["title"], t["list"], t["source"]) for t in titles] == [("Furious", True, "Movies 7+")]   # not in Radarr, not an admin's list: left out
    ref = titles[0]["ref"]
    assert post(client, "/api/care/delete", {"refs": [ref]}).json["ok"] and world["deleted"] == [2]
    world["deleted_tmdb"] = set()   # Radarr's own list brings it back: Library care does not take it again
    care._status_cache["val"] = None
    assert client.get("/api/care").json["titles"] == []


def test_delete_now_can_add_the_list_exclusion(client, world):
    ref = _request(OWNER, 11, "101")
    assert post(client, "/api/care/delete", {"refs": [ref], "exclude": True}).json["ok"]
    assert world["excluded"] == [True]
    assert "excluded from Radarr's lists" in client.get("/api/care/history").json["items"][0]["why"]
    ref2 = _request(OWNER, 12, "102")
    assert post(client, "/api/care/delete", {"refs": [ref2], "exclude": "yes"}).json["ok"] and world["excluded"][-1] is False   # only a real true


def test_sonarr_excludes_only_a_whole_series(monkeypatch):
    calls = []
    monkeypatch.setattr(arr, "radarr_delete", lambda mid, exclude=False: calls.append(("r", exclude)))
    monkeypatch.setattr(arr, "sonarr_delete", lambda sid, seasons=None, exclude=False: calls.append(("s", seasons, exclude)))
    monkeypatch.setattr(care, "_ext_of", lambda e: 1)
    base = {"ref": "a999", "kind": "show", "app": "sonarr", "arr_id": 5, "arr_key": 7, "title": "T", "year": "", "poster": "", "owners": [OWNER],
            "list": True, "size": 1, "seasons": [2]}
    care.delete(base, OWNER, "x", exclude=True)
    care.delete(dict(base, seasons=[]), OWNER, "x", exclude=True)
    assert calls == [("s", [2], False), ("s", None, True)]


def test_an_admin_add_from_a_title_page_is_looked_after(client, world, monkeypatch):
    monkeypatch.setattr(arr, "radarr_add", lambda tmdb_id, profile, root, search: "Sinners")
    assert post(client, "/api/radarr/add", {"tmdb": 13, "profile": 1, "root": "/m"}).json["ok"]
    titles = client.get("/api/care").json["titles"]
    assert [(t["title"], t["source"]) for t in titles] == [("Sinners", "Add to Radarr")]


def test_a_removed_request_can_be_hidden_by_who_asked(client, world):
    g = _guest(client)
    ref = _request("guest", 11, "101")
    assert post(client, "/api/care/delete", {"refs": [ref]}).json["ok"]
    assert post(client, "/api/requests/%s/hide" % ref[1:], {}).status_code == 404   # not the admin's own request
    assert post(g, "/api/requests/%s/hide" % ref[1:], {}).json["ok"]
    assert care.removed_before("movie", 11)                                       # the history stays


def test_a_delete_never_takes_the_users_reviews_ratings_tags_or_notes(client, world):
    """0.8.16: an admin may delete a title to make room on the servers; the reviews, ratings, tags and
    notes of every user stay, also once the title has left the library."""
    g = _guest(client)
    _link("guest")
    from reviewarr import library
    ref101 = library.lib["items"]["101"]["ref"]
    for c_ in (client, g):
        r = post(c_, "/api/reviews", {"ref": ref101, "key": "101", "title": "Mine", "body": "Kept for ever.", "rating": 7.5})
        assert r.json.get("ok"), r.json
    ref = _request("guest", 11, "101", title="Dune: Part Two")
    assert post(client, "/api/care/delete", {"refs": [ref]}).json["ok"] and world["deleted"] == [1]
    library.lib["items"].pop("101", None)   # the next scan no longer finds it
    for c_ in (client, g):
        mine = [r for r in c_.get("/api/reviews").json["reviews"] if r["title"] == "Mine"]
        assert len(mine) == 1 and mine[0]["rating"] == 7.5 and mine[0]["body"] == "Kept for ever."


def test_the_daily_run_switch_needs_the_password(client, world):
    """0.9.5: Preview / On stands on Overview; it is the same locked setting."""
    body = {"hour": 4, "guard_pct": 20, "preview_only": False, "ask_first": True, "guard": True}
    assert not post(client, "/api/care/settings", body).json["ok"] and client.get("/api/care").json["settings"]["preview_only"] is True
    assert post(client, "/api/care/settings", dict(body, password=OWNER_PW)).json["ok"]
    assert client.get("/api/care").json["settings"]["preview_only"] is False
    post(client, "/api/care/lock")
    assert not post(client, "/api/care/settings", dict(body, preview_only=True)).json["ok"]
    assert client.get("/api/care").json["settings"]["preview_only"] is False
