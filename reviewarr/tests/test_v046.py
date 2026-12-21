from conftest import post
from reviewarr import arr, colls, library, mal


def _entry(i, typ="TV", rel=()):
    return {"id": i, "title": "E%d" % i, "title_en": "", "type": typ, "start": "2020-01-01", "year": 2020, "episodes": 12, "minutes": 24,
            "score": 8.0, "votes": 1, "rank": 1, "status": "finished_airing", "picture": "", "related": [{"id": r, "rel": "sequel"} for r in rel]}


def test_season_follows_the_tv_sequels(client, monkeypatch):
    entries = {1: _entry(1, rel=[2]), 2: _entry(2, "Movie", rel=[3]), 3: _entry(3, rel=[4]), 4: _entry(4)}
    monkeypatch.setattr(mal, "get", lambda m, refresh=False: entries.get(int(m)))
    mal._ids.update(tvdb={}, imdb={}, at=10 ** 12)
    mal.set_match("300", 1, "table")
    season2 = dict(library.lib["items"]["301"], key="302", season=2)
    season3 = dict(season2, key="303", season=3)
    assert mal.match_one(season2) == (3, "sequel")       # the movie in between is skipped
    assert mal.match_one(season3) == (4, "sequel")
    mal._ids["at"] = 0


def test_not_found_list_and_retry(client):
    mal.set_match("300", 0, "none")
    mal.set_match("301", 5, "manual")
    nf = client.get("/api/mal/not-found").json["items"]
    assert [x["key"] for x in nf] == ["300"]
    assert post(client, "/api/mal/retry", {}).json["count"] == 1
    assert "300" not in mal.matches() and mal.matches()["301"]["source"] == "manual"


def test_sonarr_add_and_lookup(client, monkeypatch):
    sent = []
    monkeypatch.setattr(arr, "configured", lambda app: True)
    monkeypatch.setattr(arr, "_get", lambda app, path, **p: {
        "qualityprofile": [{"id": 3, "name": "HD"}], "rootfolder": [{"path": "/tv", "freeSpace": 1}], "series": [{"tvdbId": 1}],
        "languageprofile": [{"id": 1}], "series/lookup": [{"title": "Frieren", "year": 2023, "tvdbId": 424536, "network": "NTV"}],
        "movie": []}[path])
    monkeypatch.setattr(arr, "_post", lambda app, path, data: sent.append((app, data)) or data)
    arr._lists.clear()
    assert client.get("/api/sonarr/options").json["profiles"][0]["name"] == "HD"
    r = client.get("/api/sonarr/lookup?term=Frieren").json
    assert r["results"][0] == {"id": 424536, "title": "Frieren", "year": 2023, "overview": "", "network": "NTV", "have": False}
    r = post(client, "/api/sonarr/add", {"id": 424536, "profile": 3, "root": "/tv", "search": False, "anime": True})
    assert r.json["ok"], r.json
    app, data = sent[0]
    assert app == "sonarr" and data["seriesType"] == "anime" and data["languageProfileId"] == 1 and data["addOptions"]["searchForMissingEpisodes"] is False
    assert post(client, "/api/sonarr/add", {"id": 1, "profile": 3, "root": "/tv"}).json["msg"] == "This series is already in Sonarr"
    assert post(client, "/api/sonarr/add-settings", {"who": "all", "profile": 3}).json["who"] == "all"


def test_mal_pictures_only_from_mal(client):
    assert colls.mal_img("https://cdn.myanimelist.net/images/anime/1015/138006l.jpg").startswith("/api/mal-img?u=https%3A%2F%2Fcdn.myanimelist.net")
    assert colls.mal_img("https://evil.example/x.jpg") == ""
    assert client.get("/api/mal-img?u=https://evil.example/x.jpg").status_code == 404
