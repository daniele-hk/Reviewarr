"""0.8.2: richer Details (rated, releases, country, language, production; episodes) and the date and time formats."""
from conftest import new_client, login, post
from reviewarr import extras, mdblist, tmdb


def _guest(client, name="guest", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


# ---------------------------------------------------------------- formats
def test_formats_saved_per_user_and_checked(client):
    assert client.get("/api/me/prefs").json["formats"] == {"time": "auto", "date": "auto"}
    assert post(client, "/api/me/prefs", {"formats": {"time": "24", "date": "dmy_num"}}).json["ok"]
    assert client.get("/api/me/prefs?device=mobile").json["formats"] == {"time": "24", "date": "dmy_num"}   # every device
    for bad in ({"time": "25"}, {"date": "<b>"}, {"time": ["24"]}, {"date": 1}):
        assert post(client, "/api/me/prefs", {"formats": bad}).status_code == 400
    g = _guest(client)
    assert g.get("/api/me/prefs").json["formats"] == {"time": "auto", "date": "auto"}   # another user keeps their own
    a = new_client(client)
    assert a.post("/api/me/prefs", json={"formats": {"time": "12"}}, headers={"X-CSRF-Token": a.csrf}).status_code == 401


# ---------------------------------------------------------------- MDBList facts
def test_mdblist_facts_are_read_defensively():
    x = mdblist._facts({"certification": "PG-13", "commonsense": 13, "country": "us", "language": "en",
                        "production_companies": [{"name": "Legendary"}, "Warner Bros.", {"x": 1}, 5]})
    assert x == {"cert": "PG-13", "cs": 13, "countries": ["us"], "languages": ["en"], "companies": ["Legendary", "Warner Bros."]}
    assert mdblist._facts({"certification": ["x"], "commonsense": True, "age_rating": 99, "country": {"a": 1}}) == {}
    assert len(mdblist._facts({"certification": "A" * 100})["cert"]) == 12


# ---------------------------------------------------------------- Details rows
def test_made_rows_prefer_mdblist_rating_and_tmdb_names(monkeypatch):
    monkeypatch.setattr(mdblist, "key", lambda: "k")
    monkeypatch.setattr(mdblist, "facts_for", lambda item: {"cert": "R", "cs": 16, "countries": ["us"]})
    t = {"cert_us": "PG-13", "countries": [{"iso": "US", "name": "United States of America"}], "languages": ["English"], "companies": ["A24"]}
    rows = dict((k, v) for k, v in extras.made_rows({"level": "movie"}, t))
    assert rows == {"Rated": {"cert": "R", "cs": 16}, "Country": "United States of America", "Language": "English", "Production": "A24"}
    monkeypatch.setattr(mdblist, "key", lambda: "")          # no MDBList key: TMDB alone
    rows = dict((k, v) for k, v in extras.made_rows({"level": "movie"}, t))
    assert rows["Rated"] == {"cert": "PG-13", "cs": None}
    assert all(k != "Rated" for k, _ in extras.made_rows({"level": "movie"}, t, has_rated=True))   # anime: MyAnimeList's own


def test_releases_in_the_users_countries_else_the_country_of_origin(monkeypatch):
    monkeypatch.setattr(tmdb, "release_dates", lambda tid: {"IT": {"3": "2024-02-28", "4": "2024-04-16"}, "US": {"3": "2024-03-01", "5": "2024-05-14"}})
    monkeypatch.setattr(tmdb, "movie_info", lambda tid: {"countries": [{"iso": "US", "name": "United States"}]})
    item = {"level": "movie", "tmdb": 693134}
    r = extras.releases_row(item, {"cinema": "IT", "digital": "IT"})
    assert r == ["Releases", {"rel": [["Cinema", "2024-02-28", "IT"], ["Digital", "2024-04-16", "IT"], ["Disc", "2024-05-14", "US"]]}]
    r = extras.releases_row(item, {"cinema": "", "digital": ""})
    assert r[1]["rel"] == [["Cinema", "2024-03-01", "US"], ["Disc", "2024-05-14", "US"]]
    assert extras.releases_row({"level": "show", "tmdb": 1}, {}) is None


def test_episode_rows(monkeypatch):
    monkeypatch.setattr(tmdb, "tv_info", lambda tid: {"networks": ["FX"], "status": "Returning Series", "rating_us": "TV-MA"})
    monkeypatch.setattr(mdblist, "key", lambda: "")
    rows = extras.episode_rows({"released": "2023-06-22"}, {"tmdb": 136315})
    assert rows == [["Aired", {"d": "2023-06-22"}], ["Network", "FX"], ["Rated", {"cert": "TV-MA", "cs": None}], ["Show status", "Still running"]]


def test_extra_route_episode_and_negative(client, monkeypatch):
    monkeypatch.setattr(tmdb, "tv_info", lambda tid: {"networks": ["FX"], "status": "Ended"})
    from reviewarr.library import lib
    ep = next(k for k, i in lib["items"].items() if i["level"] == "episode")
    r = client.get("/api/item/extra?key=" + ep).json
    assert r["facts"] == [] and isinstance(r["details"], list)
    a = new_client(client)
    assert a.get("/api/item/extra?key=" + ep).status_code == 401
    assert client.get("/api/item/extra?key=nope").json == {"details": [], "facts": []}
