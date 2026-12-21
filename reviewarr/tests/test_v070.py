"""0.7.0: review site links checked in a real browser (Trakt, IMDb, AniList)."""
from conftest import post
from reviewarr import mal, reviewlinks


def _urls(item, show=None, mal_id=0):
    return {b["id"]: b["url"] for b in reviewlinks.for_item({}, item, show, mal_id)["buttons"]}


def test_trakt_by_level():
    show = {"key": "200", "level": "show", "title": "The Bear", "imdb": "tt14452776"}
    assert _urls({"level": "movie", "title": "Dune", "imdb": "tt15239678"})["trakt"] == "https://app.trakt.tv/movies/tt15239678"
    assert _urls(show)["trakt"] == "https://app.trakt.tv/shows/tt14452776"
    # a season or an episode opens its show (an episode's own IMDb id is not a Trakt show)
    assert _urls({"level": "season", "title": "Season 1", "imdb": ""}, show)["trakt"] == "https://app.trakt.tv/shows/tt14452776"
    assert _urls({"level": "episode", "title": "System", "imdb": "tt9110000"}, show)["trakt"] == "https://app.trakt.tv/shows/tt14452776"
    # no IMDb id on the show: no Trakt button rather than a broken one
    assert "trakt" not in _urls({"level": "episode", "title": "X", "imdb": "tt1"}, {"level": "show", "imdb": ""})


def test_imdb_goes_to_the_review_form():
    u = _urls({"level": "movie", "title": "Dune", "imdb": "tt15239678"})["imdb"]
    assert u == "https://www.imdb.com/contribute/review/tt15239678/add/"


def test_anilist_opens_the_review_editor(monkeypatch):
    monkeypatch.setattr(mal, "load_ids", lambda download=True: {"mal2al": {52991: 154587}})
    u = _urls({"level": "show", "title": "Frieren", "imdb": "tt22248376", "anime": True}, None, 52991)
    assert u["anilist"] == "https://anilist.co/review/editor/154587"


def test_title_page_buttons(client):
    b = {x["id"]: x["url"] for x in client.get("/api/item?key=101").json["review_buttons"]["buttons"]}
    assert b["trakt"] == "https://app.trakt.tv/movies/tt15239678" and b["imdb"].startswith("https://www.imdb.com/contribute/review/")
    b = {x["id"]: x["url"] for x in client.get("/api/item?key=200").json["review_buttons"]["buttons"]}
    assert b["trakt"] == "https://app.trakt.tv/shows/tt14452776"


def test_built_in_placeholders_stay_built_in(client):
    # {kind} and {show_imdb} are for the built-in Trakt link only: a custom site cannot use them
    for ph in ("{kind}", "{show_imdb}"):
        r = post(client, "/api/me/review-buttons", {"custom": [{"name": "X", "url": "https://x.org/%s" % ph, "sections": ["movie"]}]})
        assert r.status_code == 400
    assert "{kind}" not in client.get("/api/me/review-buttons").json["placeholders"]


def test_review_buttons_route_needs_sign_in(anon):
    assert anon.get("/api/me/review-buttons").status_code == 401


def test_plex_is_not_a_default_review_button(client):
    from reviewarr.db import get_prefs, set_prefs
    r = post(client, "/api/me/review-buttons", {"defaults": {"movie": "plex"}})
    assert r.json["ok"] and r.json["defaults"]["movie"] == "imdb"
    # a default stored before 0.7.0 is ignored
    p = get_prefs("owner")
    p.setdefault("review_buttons", {})["defaults"] = {"movie": "plex"}
    set_prefs("owner", p)
    assert client.get("/api/me/review-buttons").json["defaults"]["movie"] == "imdb"
    assert client.get("/api/item?key=101").json["review_buttons"]["buttons"][0]["id"] == "imdb"
