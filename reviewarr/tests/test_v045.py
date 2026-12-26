import urllib.error

from conftest import post
from reviewarr import colls, library, mal, tmdb


def test_long_titles_are_shortened_for_mal():
    q = mal.search_query("That Time I Got Reincarnated as a Slime: The Movie – Scarlet Bond (Special Edition)")
    assert len(q) <= 60 and not q.endswith(" ") and "–" not in q
    assert mal.search("ab") == []


def test_one_refused_title_does_not_stop_the_others(client, monkeypatch):
    seen = []

    def match(i):
        seen.append(i["key"])
        if i["key"] == "300":
            raise urllib.error.HTTPError("u", 400, "Bad Request (invalid q)", None, None)
        return 52991, "table"
    monkeypatch.setattr(mal, "recheck_long_shows", lambda: 0)   # it downloads the ID table: a slow network used up the time of the tick
    monkeypatch.setattr(mal, "match_one", match)
    monkeypatch.setattr(mal, "get", lambda m, refresh=False: {"id": m})
    mal._fr["data"] = {"by_id": {}, "groups": {}}
    mal.state.update(last=0, running=False)
    mal.tick(budget=10)
    m = mal.matches()
    assert m["300"]["mal"] == 0 and m["301"]["mal"] == 52991 and "HTTP 400" in mal.state["error"] and "Bad Request" not in mal.state["error"]   # 0.6.2: no exception text
    st = client.get("/api/mal/status").json
    assert st["total"] == 2 and st["todo"] == 0 and st["matched"] == 1 and st["missing"] == 1


def test_mal_network_down_stops_and_keeps_titles_to_match(client, monkeypatch):
    monkeypatch.setattr(mal, "recheck_long_shows", lambda: 0)   # it downloads the ID table: a slow network used up the time of the tick
    monkeypatch.setattr(mal, "match_one", lambda i: (_ for _ in ()).throw(urllib.error.URLError("Network is unreachable")))
    mal.state.update(last=0, running=False)
    mal.tick(budget=10)
    assert mal.matches() == {} and "unreachable" in mal.state["error"].lower() or "connect" in mal.state["error"].lower()


def test_a_movie_tmdb_does_not_know_is_skipped(client, monkeypatch):
    monkeypatch.setattr(tmdb, "key", lambda: "k" * 32)
    library.lib["items"]["101"]["tmdb"] = "1"
    library.lib["items"]["102"]["tmdb"] = "2"

    def fake(path, **params):
        if path == "/movie/1":
            raise urllib.error.HTTPError("u", 404, "Not Found", None, None)
        if path.startswith("/movie/"):
            return {"belongs_to_collection": None}
        return {}
    monkeypatch.setattr(tmdb, "tmdb_get", fake)
    colls._state["running"] = True
    colls._run(colls.todo())
    assert colls.todo() == [] and colls.collection_of("1") == {} and colls.collection_of("2") == {}


def test_stats_user_picker(client, monkeypatch):
    from reviewarr import routes, stats
    calls = []
    monkeypatch.setattr(stats, "dashboard", lambda who, period, uid: calls.append(uid) or {"user": uid})
    monkeypatch.setattr(routes, "tautulli_user", lambda arg=None: "" if arg == "all" else (arg or "7"))
    assert client.get("/api/stats").json["user"] == "7"
    assert client.get("/api/stats?user=all").json["user"] == "all"
    assert client.get("/api/stats?user=12").json["user"] == "12"
    assert calls == ["7", "", "12"]


def test_channel_counts_what_it_sent(client, monkeypatch):
    from reviewarr import notify
    cid = post(client, "/api/notify/channels", {"kind": "ntfy", "fields": {"topic": "abcdef"}}).json["id"]
    notify.mark_channel(cid, True, "Sent")
    notify.mark_channel(cid, True, "Sent")
    assert client.get("/api/notify").json["channels"][0]["sent"] == 2
