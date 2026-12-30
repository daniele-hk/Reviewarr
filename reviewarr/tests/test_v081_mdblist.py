"""0.8.1: ratings from MDBList (and AniList for anime), refreshed in the background; the key is admin-only."""
import io
import json
import time
import urllib.error
from datetime import date, datetime, timedelta, timezone

import pytest

from conftest import OWNER, OWNER_PW, login, new_client, post
from reviewarr import mdblist, secretbox

SAMPLE = {"title": "Dune: Part Two", "imdb_id": "tt15239678", "ids": {"imdb": "tt15239678", "tmdb": 693134}, "score": 84,
          "ratings": [{"source": "imdb", "value": 8.5, "score": 85, "votes": 612345, "popular": 12},
                      {"source": "metacritic", "value": 79, "score": 79, "votes": 67},
                      {"source": "popcorn", "value": 95, "score": 95, "votes": 10000},
                      {"source": "letterboxd", "value": 4.4, "score": 88, "votes": 899000},
                      {"source": "tmdb", "value": None, "score": 81, "votes": 5000},
                      {"source": "trakt", "value": 0, "score": 0, "votes": 0},
                      {"source": "rogerebert", "value": 3.5, "score": 88}]}


@pytest.fixture(autouse=True)
def _clean():
    mdblist.state.update(items={}, last_run=None, error="", until=0.0, left=None)
    mdblist._ep_queue.clear()
    mdblist._loaded["done"] = True
    mdblist._al_wait["until"] = 0.0
    yield
    mdblist.state.update(items={}, error="", until=0.0)


def _user(client):
    assert post(client, "/api/users", {"username": "guest", "password": "Guest-word-123!", "role": "user"}).json["ok"]
    g = new_client(client)
    login(g, "guest", "Guest-word-123!")
    return g


# ---------------------------------------------------------------- parsing
def test_parse_keeps_each_source_on_its_own_scale():
    p = mdblist.parse(SAMPLE)
    assert p["score"] == 84 and p["pop"] == 12
    assert p["r"]["imdb"] == [8.5, 612345] and p["r"]["letterboxd"] == [4.4, 899000] and p["r"]["metacritic"] == [79, 67]
    assert p["r"]["tmdb"] == [81, 5000]                # only the 0-100 score: brought back to TMDB's own scale
    assert "trakt" not in p["r"]                       # 0 = no rating yet
    assert "rogerebert" not in p["r"]                  # not shown, not kept


@pytest.mark.parametrize("bad", [None, [], "x", 5, {"ratings": "x"}, {"ratings": [None, 3, "a", []]}, {"score": "90"},
                                 {"ratings": [{"source": "imdb", "value": 99}]}, {"ratings": [{"source": "imdb", "value": True}]},
                                 {"ratings": [{"source": "imdb", "value": float("nan")}]}, {"ratings": [{"source": ["imdb"], "value": 7}]},
                                 {"score": 1e300}, {"ratings": [{"source": "imdb", "value": 7, "votes": -5}]}])
def test_parse_never_trusts_the_answer(bad):
    p = mdblist.parse(bad)
    assert isinstance(p, dict) and isinstance(p["r"], dict)
    for v in p["r"].values():
        assert v[1] is None or v[1] >= 0
    assert "imdb" not in p["r"] or 0 < p["r"]["imdb"][0] <= 10


def test_ids_only_real_ids():
    assert mdblist._ids({"ids": {"imdb": "tt123", "tmdb": 9}}) == ("tt123", "9")
    assert mdblist._ids({"imdb_id": "<script>", "tmdb_id": "12a"}) == ("", "")
    assert mdblist._ids({"ids": {"tmdb": True}}) == ("", "")


# ---------------------------------------------------------------- tiers
@pytest.mark.parametrize("age,days", [(-10, 7), (0, .25), (3, .25), (14, .25), (15, 1), (90, 1), (91, 7), (365, 7), (366, 30), (1095, 30), (2000, 90)])
def test_tiered_refresh(age, days):
    today = date(2026, 11, 25)
    item = {"released": (today - timedelta(days=age)).isoformat()}
    assert mdblist.interval(item, today=today) == timedelta(days=days)
    assert mdblist.interval(item, ongoing=True, today=today) <= timedelta(days=14)


def test_due_after_its_interval_only():
    item = {"released": "2000-01-01"}
    at = datetime(2026, 11, 25, tzinfo=timezone.utc)
    assert mdblist.due(None, item, at)
    assert not mdblist.due({"f": (at - timedelta(days=10)).isoformat(), "r": {"imdb": [7, 1]}}, item, at)
    assert mdblist.due({"f": (at - timedelta(days=181)).isoformat(), "r": {"imdb": [7, 1]}}, item, at)
    assert mdblist.due({"f": "not a date"}, item, at)


# ---------------------------------------------------------------- refresh
def test_refresh_stores_ratings_and_the_title_page_shows_them(client, monkeypatch):
    secretbox.set_secret("mdblist_key", "k" * 30)
    calls = []

    def fake(prov, kind, ids, k=None):
        calls.append((prov, kind, len(ids)))
        return [SAMPLE] if "tt15239678" in ids else []
    monkeypatch.setattr(mdblist, "batch", fake)
    monkeypatch.setattr(mdblist, "_anilist_step", lambda at, stamp: 0)
    for _ in range(3):
        mdblist.refresh()
    assert calls and all(n <= mdblist.BATCH for _, _, n in calls)
    assert len(calls) == len({(p, k) for p, k, _ in calls})   # every title asked once, not every 20 s
    e = mdblist.state["items"]["imdb:tt15239678"]
    assert e["score"] == 84 and e["r"]["imdb"][0] == 8.5
    assert mdblist.state["items"]["imdb:tt13238346"]["r"] == {}   # unknown to MDBList: kept empty until its next turn
    j = client.get("/api/item?key=101").json
    assert j["ratings"]["score"] == 84 and j["ratings"]["src"]["imdb"] == {"v": 8.5, "n": 612345, "of": 10}
    assert j["ratings"]["pop"] == 12
    assert client.get("/api/item?key=201").json.get("ratings") is None    # a season: the media server's ratings


def test_daily_limit_waits_for_the_reset(client, monkeypatch):
    secretbox.set_secret("mdblist_key", "k" * 30)
    n = []

    def full(prov, kind, ids, k=None):
        n.append(1)
        raise urllib.error.HTTPError("https://api.mdblist.com", 429, "limit", {"Retry-After": "3600"}, io.BytesIO(b""))
    monkeypatch.setattr(mdblist, "batch", full)
    monkeypatch.setattr(mdblist, "_anilist_step", lambda at, stamp: 0)
    mdblist.refresh()
    mdblist.refresh()
    assert len(n) == 1 and mdblist.state["until"] > time.time() + 3000
    assert "limit" in mdblist.state["error"]


def test_unreachable_waits_and_never_shows_the_key(client, monkeypatch):
    k = "secret-mdblist-key-1234567890"
    secretbox.set_secret("mdblist_key", k)

    def down(prov, kind, ids, kk=None):
        raise urllib.error.URLError("https://api.mdblist.com/imdb/movie/?apikey=%s refused" % k)
    monkeypatch.setattr(mdblist, "batch", down)
    monkeypatch.setattr(mdblist, "_anilist_step", lambda at, stamp: 0)
    mdblist.refresh()
    assert k not in mdblist.state["error"] and mdblist.state["until"] > time.time()
    s = client.get("/api/settings")
    assert k not in s.get_data(as_text=True)
    assert s.json["mdblist"]["key"] is True
    assert k not in client.get("/api/logs").get_data(as_text=True)


def test_anilist_scores_for_anime(client, monkeypatch):
    from reviewarr import mal
    monkeypatch.setattr(mal, "enabled", lambda: True)
    monkeypatch.setattr(mal, "mal_of", lambda i: 52991 if i.get("key") == "300" else None)
    monkeypatch.setattr(mdblist, "anilist_scores", lambda ids: {52991: [91, 400000]})
    mdblist.refresh()
    j = client.get("/api/item?key=300").json
    assert j["ratings"]["al"] == {"v": 91, "n": 400000, "of": 100}


def test_anilist_answer_is_checked(monkeypatch):
    class R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    body = {"data": {"Page": {"media": [{"idMal": 1, "averageScore": 500}, {"idMal": "2", "averageScore": 80},
                                         {"idMal": 3, "averageScore": 77, "popularity": -1}, "x"]}}}
    monkeypatch.setattr(mdblist, "urlopen", lambda req, **kw: R(json.dumps(body).encode()))
    assert mdblist.anilist_scores([1, 2, 3]) == {1: [None, None], 3: [77, None]}


# ---------------------------------------------------------------- who can do what
def test_settings_and_test_are_admin_only(client, monkeypatch):
    monkeypatch.setattr(mdblist, "test", lambda k: "MDBList accepted the key.")
    r = post(client, "/api/integrations/test", {"service": "mdblist", "secrets": {"mdblist_key": "abc123abc123abc123"}})
    assert r.json == {"ok": True, "msg": "MDBList accepted the key."}
    g = _user(client)
    assert g.get("/api/settings").status_code == 403
    assert post(g, "/api/integrations/test", {"service": "mdblist", "secrets": {"mdblist_key": "abc"}}).status_code == 403
    assert post(g, "/api/admin/activity/mdblist/run").status_code == 403
    a = new_client(client)
    assert a.get("/api/settings").status_code == 401
    assert post(a, "/api/integrations/test", {"service": "mdblist"}).status_code == 401


def test_every_user_sees_ratings_but_not_the_status(client, monkeypatch):
    mdblist.state["items"]["imdb:tt15239678"] = dict(mdblist.parse(SAMPLE), f="2026-11-25T10:00:00+00:00")
    g = _user(client)
    j = g.get("/api/item?key=101").json
    assert j["ratings"]["score"] == 84
    assert set(j["ratings"]) <= {"score", "pop", "at", "src", "al", "mode", "whole", "pending"}   # ratings only: no key state, no errors


def test_activity_row_and_run_now(client):
    rows = {r["id"]: r for r in client.get("/api/admin/activity").json["rows"]}
    assert rows["mdblist"]["state"] == "off" and rows["mdblist"]["can_pause"]
    r = post(client, "/api/admin/activity/mdblist/run")
    assert r.json["ok"] is False and "key" in r.json["msg"]


def test_pause_is_kept(client):
    from reviewarr import activity
    activity.set_paused("mdblist", True, OWNER)
    assert activity.paused("mdblist")
    activity.set_paused("mdblist", False, OWNER)
    assert not activity.paused("mdblist")


# ---------------------------------------------------------------- seasons and episodes
def test_season_of_a_show_shows_the_whole_show(client):
    mdblist.state["items"]["imdb:tt14452776"] = dict(mdblist.parse(SAMPLE), f="2026-11-25T10:00:00+00:00")
    r = client.get("/api/item?key=201").json["ratings"]
    assert r["whole"] == "The Bear" and r["score"] == 84 and r["mode"] == "all"


def test_anime_season_is_its_own_mal_entry(client, monkeypatch):
    from reviewarr import mal
    monkeypatch.setattr(mal, "mal_of", lambda i: 52991 if i.get("key") == "301" else None)
    secretbox.set_secret("mdblist_key", "k" * 30)
    asked = []

    def fake(prov, kind, ids, k=None):
        asked.append((prov, kind, tuple(ids)))
        return [dict(SAMPLE, ids={"mal": 52991})] if prov == "mal" else []
    monkeypatch.setattr(mdblist, "batch", fake)
    monkeypatch.setattr(mdblist, "_anilist_step", lambda at, stamp: 0)
    for _ in range(4):
        mdblist.refresh()
    assert ("mal", "show", ("52991",)) in asked
    r = client.get("/api/item?key=301").json["ratings"]
    assert r["mode"] == "only" and r["score"] == 84


def test_episode_ratings_from_tmdb_asked_once_in_the_background(client, monkeypatch):
    from reviewarr import library, tmdb
    library.lib["items"]["200"]["tmdb"] = "136315"
    library.lib["items"]["211"]["aud"] = {"imdb": 8.7}
    secretbox.set_secret("tmdb_key", "t" * 32)
    asked = []
    monkeypatch.setattr(mdblist, "season_episodes", lambda tid, sn: (asked.append((tid, sn)) or ({"1": [82, 140]}, False)))
    r = client.get("/api/item?key=211").json["ratings"]
    assert r["pending"] and r["src"]["imdb"]["v"] == 8.7          # the page never waits for TMDB
    client.get("/api/item?key=212")                               # same season: queued once
    mdblist.refresh()
    assert asked == [("136315", 1)]
    r = client.get("/api/item?key=211").json["ratings"]
    assert r["src"]["tmdb"] == {"v": 82, "n": 140, "of": 100} and r["mode"] == "only" and not r.get("pending")
    assert client.get("/api/item?key=212").json["ratings"] is None   # no rating anywhere: the old box, no dashes


def test_season_episodes_answer_is_checked(monkeypatch):
    from reviewarr import tmdb
    monkeypatch.setattr(tmdb, "tmdb_get", lambda path, **kw: {"episodes": [
        {"episode_number": 1, "vote_average": 8.24, "vote_count": 12, "air_date": "2001-01-01"},
        {"episode_number": "2", "vote_average": 9}, {"episode_number": 3, "vote_average": 11, "vote_count": 5},
        {"episode_number": 4, "vote_average": 7, "vote_count": 0}, None, {"episode_number": True, "vote_average": 5, "vote_count": 3}]})
    assert mdblist.season_episodes("1", 1) == ({"1": [82, 12]}, False)


def test_not_found_is_asked_again_after_a_week():
    item = {"released": "2000-01-01"}
    at = datetime(2026, 11, 25, tzinfo=timezone.utc)
    assert not mdblist.due({"f": (at - timedelta(days=6)).isoformat(), "r": {}, "nf": 1}, item, at)
    assert mdblist.due({"f": (at - timedelta(days=8)).isoformat(), "r": {}, "nf": 1}, item, at)
    mdblist.state["items"].update({"imdb:tt1": {"r": {"imdb": [7, 1]}}, "imdb:tt2": {"r": {}, "nf": 1}, "al:5": {"al": [80, 1]}})
    assert mdblist.counts() == (1, 1)


def test_run_now_reads_every_title_again(client, monkeypatch):
    secretbox.set_secret("mdblist_key", "k" * 30)
    monkeypatch.setattr(mdblist, "_anilist_step", lambda at, stamp: 0)
    monkeypatch.setattr(mdblist, "batch", lambda prov, kind, ids, k=None: [SAMPLE])
    for _ in range(4):
        mdblist.refresh()
    assert not mdblist.todo()                      # every title up to date: a plain run finds nothing to do
    mdblist.state["items"]["tv:1:1"] = {"e": {}, "f": "2026-11-25T10:00:00+00:00"}
    mdblist.run_now()
    assert len(mdblist.todo()) >= 5 and "tv:1:1" not in mdblist.state["items"]
    for _ in range(4):
        mdblist.refresh()
    assert not mdblist.todo()


def test_episode_matrix_is_checked():
    # the shape MDBList sent on 2026-11-25: every rating 0-100 (imdb_rating 91 = 9.1)
    d = {"episode_ratings": {"seasons": [
        {"avg": 87, "label": "S1", "episodes": [
            {"votes": 88686, "rating": 91, "episode_number": 1, "imdb_rating": 91, "imdb_votes": 88039, "tmdb_rating": 85, "tmdb_votes": 584},
            {"episode_number": 2, "imdb_rating": 101}, {"episode_number": "3", "imdb_rating": 80},
            {"episode_number": 4, "tmdb_rating": 70, "tmdb_votes": 12}, {"episode_number": 5, "imdb_rating": True}]},
        {"season_number": 5, "label": "S5", "episodes": [{"episode_number": 14, "imdb_rating": 100, "imdb_votes": 230000}]},
        {"season_number": True, "episodes": [{"episode_number": 1, "imdb_rating": 80}]}, "x", {"label": "<b>", "episodes": "x"}]}}
    assert mdblist.episode_matrix(d) == {"1": {"1": [9.1, 88039, 85, 584], "4": [None, None, 70, 12]},
                                         "5": {"14": [10.0, 230000, None, None]}}
    assert mdblist.episode_matrix({"episode_ratings": {"seasons": [], "total_rated_episodes": 62}}) == {}
    assert mdblist.episode_matrix(None) == {}


def test_episode_imdb_from_mdblist_when_the_key_gets_it(client, monkeypatch):
    secretbox.set_secret("mdblist_key", "k" * 30)
    asked = []
    monkeypatch.setattr(mdblist, "show_episodes", lambda imdb, k=None: asked.append(imdb) or {"1": {"1": [8.9, 4100, 81, 90]}})
    monkeypatch.setattr(mdblist, "batch", lambda prov, kind, ids, k=None: [])
    monkeypatch.setattr(mdblist, "_anilist_step", lambda at, stamp: 0)
    r = client.get("/api/item?key=211").json["ratings"]
    assert r["pending"]
    mdblist.refresh()
    assert asked == ["tt14452776"]
    r = client.get("/api/item?key=211").json["ratings"]
    assert r["src"]["imdb"] == {"v": 8.9, "n": 4100, "of": 10}
    assert r["src"]["tmdb"] == {"v": 81, "n": 90, "of": 100}   # from MDBList too: no TMDB request needed


def test_the_test_logs_plan_fields_but_no_personal_data(client, monkeypatch):
    class R(io.BytesIO):
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    answers = {"/imdb/movie/": dict(SAMPLE), "/user/": {"username": "someone", "email": "a@b.c", "is_supporter": True, "api_requests": 10000},
               "/imdb/show/": {"episode_ratings": {"seasons": [], "total_rated_episodes": 62, "overall_average": 9.1}}}
    monkeypatch.setattr(mdblist, "urlopen", lambda req, **kw: R(json.dumps(next(v for k, v in answers.items() if k in req.full_url)).encode()))
    key = "secret-test-key-0123456789"
    assert "accepted" in mdblist.test(key)
    logs = client.get("/api/logs").get_data(as_text=True)
    assert "is_supporter=True" in logs and "rated episodes 62" in logs
    assert key not in logs and "a@b.c" not in logs and "someone" not in logs
