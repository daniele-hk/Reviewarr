"""0.9.9: less work for the same pages."""
import time
from datetime import datetime, timedelta, timezone

from conftest import OWNER, ROOT, login, new_client, post

from reviewarr import images, library, stats


def _static(name):
    return (__import__("pathlib").Path(ROOT) / "src" / "static" / name).read_text(encoding="utf-8")


def _write(c, key, body, title="T"):
    ref = library.lib["items"][key]["ref"]
    assert post(c, "/api/reviews", {"ref": ref, "key": key, "title": title, "body": body, "rating": 7}).json["ok"]
    return ref


def test_my_reviews_gets_the_start_and_finds_the_rest(client):
    a = _write(client, "101", "Start. " + "x " * 2000 + "The LIGHTHOUSE at the end.")
    b = _write(client, "102", "Short words.")
    full = {r["ref"]: r["body"] for r in client.get("/api/reviews").json["reviews"]}
    short = {r["ref"]: r["body"] for r in client.get("/api/reviews?short=1").json["reviews"]}
    assert full[a].endswith("at the end.") and len(short[a]) == 700 and full[a].startswith(short[a])
    assert short[b] == full[b] == "Short words."
    assert client.get("/api/reviews?find=lighthouse").json == {"refs": [a]}
    assert client.get("/api/reviews?find=%25").json == {"refs": []}   # words, not a pattern


def test_the_search_in_the_texts_is_only_in_your_own(client):
    _write(client, "101", "A secret lighthouse.")
    assert new_client(client).get("/api/reviews?find=lighthouse").status_code == 401
    assert new_client(client).get("/api/reviews?short=1").status_code == 401
    assert post(client, "/api/users", {"username": "guest", "password": "Guest-word-123!"}).json["ok"]
    g = new_client(client)
    login(g, "guest", "Guest-word-123!")
    assert g.get("/api/reviews?find=lighthouse").json == {"refs": []}
    assert g.get("/api/reviews?short=1").json["reviews"] == []


def test_the_lists_of_new_titles_follow_the_library(client, monkeypatch):
    first = library.marks()
    assert library.marks() is first   # read once
    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    items = {k: dict(i) for k, i in library.lib["items"].items()}
    items["101"].update(new_at=at, added=at)
    items["777"] = dict(items["101"], key="777", external=True)
    monkeypatch.setitem(library.lib, "items", items)   # what a scan does
    assert "101" in library.new_keys(OWNER)[0]
    assert library.marks()[1][0] == (at, "101") and "777" not in [k for _at, k in library.marks()[1]]
    post(client, "/api/seen", {"key": "101"})
    assert "101" not in library.new_keys(OWNER)[0]   # what the user opened is asked every time


def test_a_scan_does_not_keep_the_library_of_before(client, monkeypatch):
    kept = []
    monkeypatch.setattr(library, "give_back", lambda: kept.append(library._marks["hit"][0] is library.lib["items"]))
    monkeypatch.setattr(library, "_scan", lambda *a: None)
    library.scan()
    assert kept == [True]


def test_this_month_reads_only_the_plays_it_counts(client, monkeypatch):
    now = datetime.now(timezone.utc)
    row = {"media_type": "movie", "rating_key": "101", "grand_key": "", "show_title": "", "title": "Dune", "duration": 3600, "part": 0}
    every = [dict(row, started=now.timestamp() - 60), dict(row, rating_key="102", started=(now - timedelta(days=400)).timestamp())]
    asked = []

    def rows(uid="", since=0):
        asked.append(since)
        return [r for r in every if r["started"] >= since]
    monkeypatch.setattr(stats, "plays_count", lambda: 2)
    monkeypatch.setattr(stats, "plays_rows", rows)
    monkeypatch.setattr(stats, "_plays_stamp", lambda: (time.time(),))
    m = stats.month_summary(OWNER)
    assert len(asked) == 1 and 28 < (now.timestamp() - asked[0]) / 86400 < 64
    everything = stats.collect_plays("")[0]
    assert len(everything) == 2   # Stats still gets them all: the part was not kept as the whole
    monkeypatch.setattr(stats, "collect_plays", lambda uid="", since=0: (everything, "tautulli"))
    assert stats.month_summary(OWNER) == m and m["cur"]["hours"] + m["prev"]["hours"] >= 1


def test_covers_say_when_more_are_coming(client, monkeypatch):
    assert client.get("/api/art/recent?since=0").json["busy"] is False
    monkeypatch.setattr(images, "_queued", {("101", "poster")})
    assert client.get("/api/art/recent?since=0").json["busy"] is True
    assert new_client(client).get("/api/art/recent?since=0").status_code == 401
    js = _static("app.js")
    assert "!artWanted && !poll.art && Date.now() - artAsked < 60000" in js and "if (r.busy || !artSince) artWanted = true" in js
    assert '"/api/reviews?short=1"' in _static("myreviews.js") and "/api/reviews?find=" in _static("myreviews.js")
