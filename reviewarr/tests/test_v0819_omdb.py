"""0.8.19 OMDb: awards, and the second source of ratings and facts."""
import io
import json
import time
import urllib.error
from datetime import datetime, timedelta, timezone

import pytest

from conftest import new_client, post
from reviewarr import activity, libfilters, library, omdb, secretbox

# the two real answers read on 2026-12-15 (shortened plots)
BB = {"Title": "Breaking Bad", "Year": "2008–2013", "Rated": "TV-MA", "Runtime": "49 min", "Genre": "Crime, Drama, Thriller", "Plot": "A chemistry teacher.",
      "Awards": "Won 16 Primetime Emmys. 172 wins & 269 nominations total", "Ratings": [{"Source": "Internet Movie Database", "Value": "9.5/10"},
      {"Source": "Rotten Tomatoes", "Value": "96%"}], "Metascore": "N/A", "imdbVotes": "2,701,947", "imdbID": "tt0903747", "Type": "series", "Response": "True"}
PA = {"Title": "Parasite", "Year": "2019", "Rated": "R", "Runtime": "132 min", "Genre": "Drama, Thriller", "Plot": "Greed.",
      "Awards": "Won 4 Oscars. 309 wins & 261 nominations total", "Ratings": [{"Source": "Internet Movie Database", "Value": "8.5/10"},
      {"Source": "Rotten Tomatoes", "Value": "99%"}, {"Source": "Metacritic", "Value": "97/100"}], "imdbVotes": "1,200,817",
      "imdbID": "tt6751668", "Type": "movie", "Response": "True"}


@pytest.fixture()
def om(client, monkeypatch):
    secretbox.set_secret("omdb_key", "abcd1234")
    monkeypatch.setattr(omdb, "write_json", lambda *a: None)
    monkeypatch.setitem(omdb._loaded, "done", True)
    omdb.state.update(items={}, last_run=None, error="", until=0.0, day="", sent=0)
    yield client
    omdb.state.update(items={}, last_run=None, error="", until=0.0, day="", sent=0)


def _movie():
    return next(i for i in library.lib["items"].values() if i["level"] == "movie" and i.get("imdb"))


def test_the_real_answers():
    b, p = omdb.parse(BB), omdb.parse(PA)
    assert (b["t"], b["w"], b["n"], b["a"]) == ("16 Primetime Emmys", 172, 269, ["Emmy won", "Emmy nominated"])
    assert b["r"] == {"imdb": [9.5, 2701947], "tomatoes": [96, None]} and b["year"] == 2008 and b["minutes"] == 49 and b["cert"] == "TV-MA"
    assert (p["t"], p["a"]) == ("4 Oscars", ["Oscar won", "Oscar nominated"]) and p["r"]["metacritic"] == [97, None]
    assert set(b["a"] + p["a"]) <= set(omdb.AWARDS)


def test_other_award_lines():
    assert omdb.awards("Nominated for 2 Oscars. 10 wins & 1 nomination total") == {"w": 10, "n": 1, "t": "Nominated for 2 Oscars", "a": ["Oscar nominated"]}
    assert omdb.awards("Won 1 Oscar. 1 win total") == {"w": 1, "t": "1 Oscar", "a": ["Oscar won", "Oscar nominated"]}
    assert omdb.awards("Won 1 BAFTA Film Award. 5 wins total") == {"w": 5, "t": "1 BAFTA Film Award"}
    assert omdb.awards("3 wins & 4 nominations") == {"w": 3, "n": 4}
    for odd in ("N/A", "", None, 5, ["Won 4 Oscars"], "<b>Won 4 Oscars</b>"):
        assert "a" not in omdb.awards(odd)


def test_an_odd_answer_keeps_nothing():
    assert omdb.parse(None) == {} == omdb.parse([1])
    odd = {"Ratings": [None, {"Source": "Internet Movie Database", "Value": "99/10"}, {"Source": "x", "Value": "5/10"}], "Runtime": "x", "Year": "n",
           "Genre": 5, "Plot": ["x"], "Rated": "Not Rated", "imdbVotes": {}}
    assert omdb.parse(odd) == {}


class _Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_fetch_checks_the_title_and_tells_the_limit_from_a_bad_key(monkeypatch):
    urls = []

    def says(d):
        monkeypatch.setattr(omdb, "urlopen", lambda req, **k: urls.append(req.full_url) or _Answer(json.dumps(d).encode()))
    says(PA)
    assert omdb.fetch("tt6751668", "k&1")["Title"] == "Parasite"
    assert urls == ["https://www.omdbapi.com/?i=tt6751668&apikey=k%261"]
    assert omdb.fetch("tt0000001", "k") == {}          # another title came back
    assert omdb.fetch("tt1&apikey=x", "k") == {} and len(urls) == 2   # never asked
    says({"Response": "False", "Error": "Error getting data."})
    assert omdb.fetch("tt6751668", "k") == {}
    for msg, limit in (("Request limit reached!", True), ("Invalid API key!", False)):
        def refuse(req, msg=msg, **k):
            raise urllib.error.HTTPError("u", 401, "no", None, io.BytesIO(json.dumps({"Response": "False", "Error": msg}).encode()))
        monkeypatch.setattr(omdb, "urlopen", refuse)
        with pytest.raises(omdb.Refused) as e:
            omdb.fetch("tt6751668", "k")
        assert e.value.limit is limit


def test_the_library_is_read_within_the_days_requests(om, monkeypatch):
    asked = []
    monkeypatch.setattr(omdb, "fetch", lambda imdb, k: asked.append(imdb) or (dict(PA, imdbID=imdb) if imdb.endswith("1") else {}))
    due = omdb.todo()
    assert due
    omdb.state.update(day=datetime.now(timezone.utc).date().isoformat(), sent=omdb.DAY_CAP - 1)
    assert omdb.refresh() == 1 and len(asked) == 1
    assert omdb.refresh() == 0 and len(asked) == 1      # today's are used up
    omdb.state["day"] = "2020-01-01"                    # another day
    omdb.refresh()
    assert sorted(asked) == sorted(due) and omdb.todo() == []
    late = datetime.now(timezone.utc) + timedelta(days=366)
    assert set(omdb.todo(late)) == set(due)


def test_a_refusal_stops_the_step_and_a_new_key_starts_again(om, monkeypatch):
    def no(imdb, k):
        raise omdb.Refused(False)
    monkeypatch.setattr(omdb, "fetch", no)
    assert omdb.refresh() == 0 and "refused" in omdb.state["error"] and omdb.state["until"] > time.time() + 3600
    assert omdb.refresh() == 0
    r = post(om, "/api/settings/integrations", {"secrets": {"omdb_key": "efgh5678"}})
    assert r.status_code == 200 and omdb.state["until"] == 0 and omdb.state["error"] == ""

    def limit(imdb, k):
        raise omdb.Refused(True)
    monkeypatch.setattr(omdb, "fetch", limit)
    omdb.refresh()
    assert omdb.state["error"] == "" and omdb.state["until"] > time.time() + 3600   # no fault: it goes on later


def test_lists_and_title_page(om, monkeypatch):
    i = _movie()
    omdb.state["items"][i["imdb"]] = dict(omdb.parse(PA), f="2026-12-15T00:00:00+00:00")
    row = next(x for x in om.get("/api/library?cat=" + ("anime" if i.get("anime") else "movie")).json["items"] if x["key"] == i["key"])
    assert row["f"]["aw"] == ["Oscar won", "Oscar nominated"] and row["f"]["wins"] == 309 and row["f"]["r"]["meta"] == [97, None]
    page = om.get("/api/item?key=" + i["key"]).json
    assert page["ratings_b"]["src"]["imdb"] == {"v": 8.5, "n": 1200817, "of": 10}
    monkeypatch.setitem(i, "summary", "")
    assert om.get("/api/item?key=" + i["key"]).json["summary"] == "Greed."
    assert omdb.awards_row(i) == "4 Oscars · 309 wins · 261 nominations"
    secretbox.set_secret("omdb_key", "")               # without the key nothing is shown
    assert om.get("/api/item?key=" + i["key"]).json["ratings_b"] is None and omdb.awards_row(i) == ""


def test_omdb_never_replaces_another_source():
    mine = {"cert": "PG"}
    f = omdb.fill({"r": {"imdb": [7.0, 5]}, "x": mine}, {"level": "movie", "imdb": "tt1"}, {"tt1": omdb.parse(PA)})
    assert f["r"]["imdb"] == [7.0, 5] and f["r"]["rt"] == [99, None] and f["x"]["cert"] == "PG"
    f = omdb.fill({"x": {"cs": 12}}, {"level": "movie", "imdb": "tt1"}, {"tt1": omdb.parse(PA)})
    assert f["x"] == {"cs": 12, "cert": "R"}


def test_the_new_filter_pieces():
    f = libfilters.clean_one({"id": "fabc123", "name": "Winners", "sections": ["movie"], "root": {"op": "and", "items": [
        {"f": "awards", "o": "any", "v": ["Oscar won"]}, {"f": "wins", "o": "gte", "v": 50}]}})
    assert [p["f"] for p in f["root"]["items"]] == ["awards", "wins"]


def test_the_key_stays_with_the_admins(om, monkeypatch):
    monkeypatch.setattr(omdb, "fetch", lambda imdb, k: PA)
    r = post(om, "/api/integrations/test", {"service": "omdb", "secrets": {"omdb_key": "abcd1234"}})
    assert r.json["ok"] and "4 Oscars" in r.json["msg"]
    s = om.get("/api/settings")
    assert "abcd1234" not in s.get_data(as_text=True) and s.json["omdb"]["key"] is True
    row = next(x for x in activity.table() if x["id"] == "omdb")
    assert row["state"] in ("queued", "resting", "running")
    a = new_client(om)
    assert post(a, "/api/integrations/test", {"service": "omdb"}).status_code == 401
    assert post(a, "/api/settings/integrations", {"secrets": {"omdb_key": "x" * 8}}).status_code == 401


def test_a_user_who_is_not_admin_cannot_touch_the_key(om):
    from test_v081_mdblist import _user
    g = _user(om)
    assert post(g, "/api/integrations/test", {"service": "omdb", "secrets": {"omdb_key": "abc"}}).status_code == 403
    assert post(g, "/api/settings/integrations", {"secrets": {"omdb_key": "x" * 8}}).status_code == 403


def test_the_icons_and_the_tailscale_files():
    import os
    import xml.etree.ElementTree as ET
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for n in ("mdblist", "omdb", "compatible"):
        svg = open(os.path.join(root, "src", "static", "icons", n + ".svg"), encoding="utf-8").read()
        ET.fromstring(svg)
        assert "<script" not in svg and "href" not in svg
    ts = os.path.join(root, "deploy", "tailscale")
    conf = {c.get("Target"): c for c in ET.parse(os.path.join(ts, "reviewarr-tailscale.xml")).getroot().iter("Config")}
    start = conf["RV_START"].text
    assert start == conf["RV_START"].get("Default") and "|" not in start   # Unraid would turn it into a menu
    assert start.replace("$", "$$") in open(os.path.join(ts, "docker-compose.yml"), encoding="utf-8").read()   # the same in both
    assert conf["RV_PUBLIC"].text == "no" and not conf["TS_AUTHKEY"].text    # private unless chosen, no key inside
