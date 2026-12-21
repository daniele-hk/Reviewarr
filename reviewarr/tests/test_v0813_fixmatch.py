"""0.8.13 Fix match: an admin matches a title the servers gave without ids to an
IMDb, TMDB or MyAnimeList entry; the match is kept across scans, the kind can change (a "series" that is a movie),
reviews follow the title, "Back to the server's details" undoes it."""
import copy

from conftest import login, new_client, post
from reviewarr import fixmatch, library, mal, tmdb
from reviewarr.db import db

ULTRA = "tv-jfultra"


def _guest(client, name="guest", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


def _ultraman():
    """A Jellyfin "series" with no ids and one watched episode."""
    base = {"source": "jellyfin", "imdb": "", "tmdb": "", "tvdb": "", "jf": "ultra", "section": "Shows", "added": "2025-01-01T10:00:00+00:00",
            "watched_at": "", "released": "", "year": "", "show_key": "", "season_key": "", "season": None, "episode": None, "show_title": ""}
    show = dict(base, key=ULTRA, level="show", title="Ultraman Rising", eps_total=1, eps_seen=1, genres=[], anime=False)
    season = dict(base, key=ULTRA + "~s1", level="season", title="Season 1", show_key=ULTRA, season=1, show_title="Ultraman Rising",
                  jf="ultras1", eps_total=1, eps_seen=1, watched=True)
    ep = dict(base, key=ULTRA + "~s1e1", level="episode", title="Ultraman Rising", show_key=ULTRA, season_key=ULTRA + "~s1", season=1,
              episode=1, show_title="Ultraman Rising", jf="ultrae1", watched=True, watched_at="2025-03-01T20:00:00+00:00")
    return {i["key"]: i for i in (show, season, ep)}


def _install():
    items = dict(library.lib["items"])
    items.update(_ultraman())
    library.finalize(items)
    library.lib["items"] = items
    return items


def _fake_tmdb(monkeypatch):
    calls = []
    monkeypatch.setattr(tmdb, "key", lambda: "k")

    def get(path, **kw):
        calls.append(path)
        if path == "/find/tt9471678":
            return {"movie_results": [{"id": 760099}], "tv_results": []}
        return {}
    monkeypatch.setattr(tmdb, "tmdb_get", get)
    monkeypatch.setattr(tmdb, "movie_info", lambda tid: {"title": "Ultraman: Rising", "year": 2024, "imdb": "tt9471678",
                                                         "genres": ["Animation", "Family"], "lang": "en"} if int(tid) == 760099 else {})
    monkeypatch.setattr(tmdb, "tv_info", lambda tid: {})
    return calls


def test_parse_reads_links_and_ids():
    assert fixmatch.parse("https://www.imdb.com/title/tt9471678/?ref_=x") == ("imdb", "tt9471678")
    assert fixmatch.parse("https://www.themoviedb.org/movie/760099-ultraman-rising") == ("tmdb", "movie", 760099)
    assert fixmatch.parse("https://www.themoviedb.org/tv/1399") == ("tmdb", "tv", 1399)
    assert fixmatch.parse("https://myanimelist.net/anime/52991/Sousou_no_Frieren") == ("mal", 52991)
    assert fixmatch.parse("mal:52991") == ("mal", 52991)
    assert fixmatch.parse("760099") == ("tmdb", None, 760099)
    assert fixmatch.parse("javascript:alert(1)") is None and fixmatch.parse("") is None


def test_only_admins_fix_a_match(client):
    _install()
    anon = new_client(client)
    assert anon.get("/api/match/lookup?key=%s&q=tt9471678" % ULTRA).status_code == 401
    assert post(anon, "/api/match/fix", {"key": ULTRA, "q": "tt9471678"}).status_code == 401
    g = _guest(client)
    assert g.get("/api/match/lookup?key=%s&q=tt9471678" % ULTRA).status_code == 403
    assert post(g, "/api/match/fix", {"key": ULTRA, "q": "tt9471678"}).status_code == 403
    assert post(g, "/api/match/fix", {"key": ULTRA, "reset": True}).status_code == 403
    assert fixmatch.overrides() == {}
    r = g.get("/api/item?key=" + ULTRA).json   # the page tells a user nothing to click
    assert r["fix"]["hand"] is None


def test_a_series_becomes_the_movie_it_is_and_stays_so_across_scans(client, monkeypatch):
    _install()
    _fake_tmdb(monkeypatch)
    old_ref = library.lib["items"][ULTRA]["ref"]
    with db() as c:
        c.execute("INSERT INTO reviews (owner, ref, level, label, imdb, plex_key, title, body, rating, created, updated) "
                  "VALUES ('owner', ?, 'show', 'Ultraman Rising', '', ?, '', 'Fun', 8, '2025', '2025')", (old_ref, ULTRA))
        c.commit()
    assert client.get("/api/item?key=" + ULTRA).json["fix"] == {"hand": None, "unmatched": True}
    r = client.get("/api/match/lookup?key=%s&q=%s" % (ULTRA, "https://www.imdb.com/title/tt9471678/")).json
    assert r["ok"] and r["found"]["kind"] == "movie" and r["found"]["tmdb"] == "760099" and r["found"]["anime"] is False
    assert library.lib["items"][ULTRA]["level"] == "show"   # a lookup changes nothing
    r = post(client, "/api/match/fix", {"key": ULTRA, "q": "tt9471678", "kind": "movie", "anime": False}).json
    assert r["ok"]
    i = library.lib["items"][ULTRA]
    assert (i["level"], i["imdb"], i["tmdb"], i["title"], i["year"], i["ref"]) == ("movie", "tt9471678", "760099", "Ultraman: Rising", 2024, "tt9471678")
    assert i["watched"] and i["watched_at"].startswith("2025-03-01")   # the watched episode makes the movie watched
    assert ULTRA + "~s1e1" not in library.lib["items"] and ULTRA + "~s1" not in library.lib["items"]
    page = client.get("/api/item?key=" + ULTRA).json
    assert page["review"] and page["review"]["body"] == "Fun"   # the review followed the title
    assert page["fix"]["hand"]["imdb"] == "tt9471678"
    # the next scan gives the server's "series" again: the match is applied after the keys are given
    fresh = copy.deepcopy(_ultraman())
    fixmatch.apply(fresh)
    assert fresh[ULTRA]["level"] == "movie" and fresh[ULTRA]["imdb"] == "tt9471678" and ULTRA + "~s1e1" not in fresh
    # back to the server's details: the series, its episode and the review where they were
    assert post(client, "/api/match/fix", {"key": ULTRA, "reset": True}).json["ok"]
    i = library.lib["items"][ULTRA]
    assert (i["level"], i["imdb"], i["title"]) == ("show", "", "Ultraman Rising") and ULTRA + "~s1e1" in library.lib["items"]
    assert client.get("/api/item?key=" + ULTRA).json["review"]["body"] == "Fun"
    assert fixmatch.overrides() == {}
    assert post(client, "/api/match/fix", {"key": ULTRA, "reset": True}).status_code == 404


def test_a_scan_keeps_the_match(client, monkeypatch):
    """Through the real scan: Jellyfin gives the same id-less series again."""
    _install()
    _fake_tmdb(monkeypatch)
    assert post(client, "/api/match/fix", {"key": ULTRA, "q": "tt9471678"}).json["ok"]
    monkeypatch.setattr(library, "_plan", lambda fresh: [("jellyfin", "read")])
    from reviewarr import jellyfin
    shaped = {k.replace(ULTRA, "jfultra"): dict(v, key=v["key"].replace(ULTRA, "jfultra"), show_key=v["show_key"].replace(ULTRA, "jfultra"),
                                                season_key=v["season_key"].replace(ULTRA, "jfultra")) for k, v in _ultraman().items()}
    monkeypatch.setattr(jellyfin, "scan_items", lambda eps, sub: (copy.deepcopy(shaped), "jfsrv"))
    library.scan(trigger="test")
    assert library.scan_state["status"] == "done", library.scan_state["msg"]
    i = next(x for x in library.lib["items"].values() if x.get("jf") == "ultra")
    assert i["level"] == "movie" and i["imdb"] == "tt9471678"


def test_a_myanimelist_entry_fixes_the_anime_match(client, monkeypatch):
    _install()
    monkeypatch.setattr(tmdb, "key", lambda: "")
    monkeypatch.setattr(mal, "get", lambda mid, refresh=False: {"id": mid, "title": "Sousou no Frieren", "title_en": "Frieren", "type": "TV",
                                                                "year": 2023, "genres": ["Fantasy"]} if mid == 52991 else None)
    monkeypatch.setattr(mal, "load_ids", lambda download=True: {"imdb": {"tt22248376": 52991}, "mal2tvdb": {52991: 424536}})
    r = post(client, "/api/match/fix", {"key": ULTRA, "q": "https://myanimelist.net/anime/52991"}).json
    assert r["ok"]
    i = library.lib["items"][ULTRA]
    assert i["level"] == "show" and i["imdb"] == "tt22248376" and i["tvdb"] == "424536" and i["anime"] is True
    assert mal.matches()[ULTRA] == {"mal": 52991, "source": "manual"}
    assert post(client, "/api/match/fix", {"key": ULTRA, "q": "https://myanimelist.net/anime/1"}).status_code == 404


def test_bad_input_and_unknown_titles_are_refused(client, monkeypatch):
    _install()
    _fake_tmdb(monkeypatch)
    assert client.get("/api/match/lookup?key=nope&q=tt9471678").status_code == 404
    assert post(client, "/api/match/fix", {"key": ULTRA + "~s1e1", "q": "tt9471678"}).status_code == 404   # an episode
    r = client.get("/api/match/lookup?key=%s&q=%s" % (ULTRA, "hello"))
    assert r.status_code == 404 and "Paste" in r.json["msg"]
    assert post(client, "/api/match/fix", {"key": ULTRA, "q": "tt0000001"}).status_code == 404
    assert fixmatch.overrides() == {}
