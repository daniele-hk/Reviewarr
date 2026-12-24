"""0.9.1 The year in review: what each page tells, when it opens, and that it is always one's own."""
from contextlib import closing
from datetime import date, datetime, timedelta

import pytest

import fakelib
from conftest import login, new_client, post

Y = 2025


@pytest.fixture(autouse=True)
def _clean():
    from reviewarr import recap, tautulli
    from reviewarr.db import db

    def wipe():
        tautulli._count_cache["at"] = 0
        recap._teaser.clear()
        with closing(tautulli.hdb()) as c:
            c.execute("DELETE FROM plays")
            c.commit()
        with db() as c:
            c.execute("DELETE FROM diary_pages")
            c.commit()
    wipe()
    yield
    wipe()


def _guest(client, name="guest", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


_row = [50000]


def _play(key, when, show="", secs=6000, watched=1, percent=100, user="plex:1"):
    from reviewarr.tautulli import hdb
    _row[0] += 1
    with closing(hdb()) as c:
        c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, grand_key, title, show_title, started, watched, percent, duration, dup, source) "
                  "VALUES (?, ?, ?, ?, ?, 'T', 'S', ?, ?, ?, ?, 0, 'builtin')",
                  (_row[0], user, "episode" if show else "movie", key, show, int(when.astimezone().timestamp()), watched, percent, secs))
        c.commit()


def _review(ref, key, rating, when, body="", label="", owner="owner"):
    from reviewarr.db import db
    with db() as c:
        c.execute("INSERT INTO reviews (owner, ref, level, label, plex_key, title, body, rating, created, updated) VALUES (?,?,?,?,?,'',?,?,?,?)",
                  (owner, ref, "movie", label, key, body, rating, when, when))
        c.commit()


def _movie(key, title, genres, **kw):
    from reviewarr.library import lib
    kw.setdefault("aud", {"imdb": 7.0})
    kw.setdefault("minutes", 110)
    lib["items"][key] = dict(fakelib._base(key, "movie", title, year=2020, imdb="tt9%06d" % int(key), genres=genres, anime=False, **kw))
    return lib["items"][key]


def _library(monkeypatch):
    """Twelve movies and a show of ten episodes, beside the fake library."""
    from reviewarr import library
    for n in range(12):
        _movie(str(800 + n), "Film %d" % n, ["Crime"] if n < 7 else ["Comedy"], actors=["Ana Star"] if n < 4 else ["Other %d" % n], directors=["Dir One"] if n < 2 else [])
    items = library.lib["items"]
    items["900"] = fakelib._base("900", "show", "Half Show", year=2024, section="TV Shows", genres=["Drama"], anime=False, eps_total=10, eps_seen=0, minutes=40)
    items["9001"] = fakelib._base("9001", "season", "Season 1", section="TV Shows", show_key="900", season=1, show_title="Half Show", eps_total=10, eps_seen=0)
    for e in range(1, 11):
        items["91%02d" % e] = fakelib._base("91%02d" % e, "episode", "Episode %d" % e, section="TV Shows", show_key="900", season_key="9001", season=1, episode=e, show_title="Half Show",
                                            released="2024-01-%02d" % e)
    library.finalize(items)


def _year(monkeypatch):
    _library(monkeypatch)
    for n in range(12):
        _play(str(800 + n), datetime(Y, n + 1, 3, 23, 30))
        _play(str(800 + (n + 1) % 12), datetime(Y, n + 1, 20, 21, 0), secs=7200)
    for e in range(1, 9):   # eight of ten episodes in one day of March, then nothing more
        _play("91%02d" % e, datetime(Y, 3, 15, 10 + e), show="900", secs=2400)


def _get(c, y=Y):
    return c.get("/api/recap?year=%s" % y)


# ------------------------------------------------------------------ who may ask
def test_anonymous_users_get_nothing(client):
    a = new_client(client)
    assert a.get("/api/recap?year=2025").status_code == 401
    assert a.get("/api/recap/house?year=2025").status_code == 401


def test_the_house_is_for_admins(client):
    g = _guest(client)
    assert g.get("/api/recap/house?year=2025").status_code == 403


def test_a_user_never_gets_somebody_elses_year(client, monkeypatch):
    _year(monkeypatch)
    _review("imdb:tt9000800", "800", 9, "2025-04-18T10:00:00+00:00", "The secret words of the owner, told in one good sentence.", "Film 0")
    g = _guest(client)
    for q in ("year=2025", "year=2025&user=owner", "year=2025&owner=owner", "year=2025&who=owner", "year=2025&user=all"):
        r = g.get("/api/recap?" + q)
        assert r.status_code == 404 and "secret" not in r.text and "Film" not in r.text
    assert g.get("/api/home").json["recap"] is None
    assert g.get("/api/diary/days").json["recaps"] == []


@pytest.mark.parametrize("bad", ["", "abc", "1", "99999", "-5", "2025.5", "20 25", "2025'--"])
def test_odd_years_are_refused(client, bad):
    assert client.get("/api/recap", query_string={"year": bad}).status_code == 400
    assert client.get("/api/recap/house", query_string={"year": bad}).status_code == 400


def test_too_many_requests_are_stopped(client):
    assert [_get(client).status_code for _ in range(62)][-1] == 429


# ------------------------------------------------------------------ when it opens
def test_the_window():
    from reviewarr import recap
    assert recap.this_year(date(2026, 12, 23)) is None and recap.this_year(date(2026, 12, 24)) == 2026 and recap.this_year(date(2026, 12, 31)) == 2026
    assert recap.this_year(date(2027, 1, 7)) == 2026 and recap.this_year(date(2027, 1, 8)) is None
    assert recap.opened(2026, date(2027, 6, 1)) and not recap.opened(2026, date(2026, 12, 23)) and recap.opened(2026, date(2026, 12, 24))


def test_the_current_year_before_its_time_only_for_admins(client, monkeypatch):
    from reviewarr import recap
    monkeypatch.setattr(recap, "this_year", lambda today=None: None)
    y = date.today().year
    for n in range(6):
        _review("imdb:tt%d" % n, "", 8, "%d-01-01T10:00:00+00:00" % y, "Some words here", "Title %d" % n, "guest")
        _review("imdb:tt%d" % n, "", 8, "%d-01-01T10:00:00+00:00" % y, "Some words here", "Title %d" % n)
    r = _get(client, y)
    assert r.status_code == 200 and r.json["early"] is True
    assert _get(_guest(client), y).status_code == 404


def test_too_little_is_not_a_year(client):
    assert _get(client, 2019).status_code == 404   # (the fake library has watched dates in 2025)


# ------------------------------------------------------------------ the pages
def test_a_whole_year(client, monkeypatch):
    _year(monkeypatch)
    bodies = "A slow burning story told with great patience. The slowness burning again."
    for n, (rate, aud) in enumerate(((10, 7.0), (9, 8.0), (8, 5.0), (3, 7.5), (7, 7.0))):
        from reviewarr.library import lib
        lib["items"][str(800 + n)]["aud"] = {"imdb": aud}
        _review(lib["items"][str(800 + n)]["ref"], str(800 + n), rate, "2025-0%d-18T10:00:00+00:00" % (n + 2), bodies, "Film %d" % n)
    r = _get(client).json
    p = r["pages"]
    assert r["year"] == Y and r["years"] == [Y] and not r["early"]
    assert p["opening"] == {"hours": 49, "movies": 12, "shows": 1, "episodes": 8, "reviews": 5, "before": 0, "daily": "8 min", "mix": 75}
    assert p["top"]["title"] == "Half Show" and p["top"]["line"] == "8 episodes and 5 hours, on 15 March." and len(p["top"]["picks"]) == 4
    assert [m["title"] for m in p["months"]] == ["Film %d" % n for n in range(12)] and p["months"][0]["day"] == 3 and p["months"][0]["what"] == "Movie"
    rec = {x[2]: x for x in p["records"]}
    assert rec["The longest marathon"][0] == "8" and rec["The latest ending"][0] == "1:10"
    assert p["film"]["name"].startswith("The Night Owl") or p["film"]["name"].startswith("The Marathon Runner")
    assert p["film"]["theme"] == "noir" and p["genre"][0] == "Crime"
    assert p["face"]["actors"]["name"] == "Ana Star" and p["face"]["actors"]["n"] == 4 and p["face"]["directors"]["name"] == "Dir One"
    assert p["words"]["n"] == 5 * len(bodies.split()) and p["words"]["quotes"][0]["title"] == "Film 0" and p["words"]["word"]["w"] == "burning"
    a = p["against"]
    assert [(x["title"], x["mine"], x["aud"]) for x in a["up"]] == [("Film 0", 10, 7), ("Film 2", 8, 5), ("Film 1", 9, 8)] and [x["title"] for x in a["down"]] == ["Film 3"]
    j = p["jury"]
    assert j["votes"] == [0, 0, 1, 0, 0, 0, 1, 1, 1, 1] and (j["n"], j["avg"], j["per"], j["most"]) == (5, 7.4, 1, 10) and j["others"] == [["IMDb", .5]]
    assert j["line"] == "Kinder than IMDb."
    assert [(a["award"], a["title"]) for a in p["awards"]] == [("Best movie", "Film 0"), ("The surprise", "Film 2"), ("The letdown", "Film 3")]
    assert p["round"] is None and (p["ends"]["n"], p["ends"]["done"]) == (0, [])
    h = p["ends"]["halfway"]
    assert [x["title"] for x in h] == ["Half Show"] and h[0]["pct"] == 80 and h[0]["line"] == "2 episodes from the end, since 15 March"
    assert p["compare"] is None
    assert len(p["pages"]["days"]) == 3 and len({x["why"] for x in p["pages"]["days"]}) == 3


def test_the_round_numbers_are_the_biggest_passed_this_year(client, monkeypatch):
    from reviewarr import recap
    _library(monkeypatch)
    monkeypatch.setattr(recap, "ROUND", [2, 5, 10, 50, 100])
    real = recap.Year.crossed
    monkeypatch.setattr(recap.Year, "crossed", lambda self, steps, least: real(self, steps, 2))
    for n in range(3):
        _play(str(800 + n), datetime(Y - 1, 12, n + 1, 21))
    for n in range(3, 9):
        _play(str(800 + n), datetime(Y, n, 1, 21), secs=7200)
        _play(str(800 + n), datetime(Y, n, 20, 21), secs=7200)   # seen again: the same movie
    for n in range(3):
        _review("imdb:tt%d" % n, str(800 + n), 8, "2025-0%d-18T10:00:00+00:00" % (n + 2), "four words are here", "Film %d" % n)
    _play("809", datetime(Y + 1, 1, 5, 21))
    r = {x["what"]: (x["n"], x["title"], x["day"]) for x in _get(client).json["pages"]["round"]}
    assert r["movie ever"] == (5, "Film 4", "1 April") and r["movie of the year"] == (5, "Film 7", "1 July")
    assert r["hour of the year"] == (10, "Film 5", "1 May") and r["day of watching"] == (10, "Film 7", "20 July")
    assert r["review ever"] == (2, "Film 1", "18 March") and r["word in your reviews"] == (10, "Film 2", "18 April")
    assert "episode ever" not in r


def test_a_round_number_says_which_episode_it_was(client, monkeypatch):
    from reviewarr import recap
    _library(monkeypatch)
    monkeypatch.setattr(recap, "ROUND", [2, 5])
    real = recap.Year.crossed
    monkeypatch.setattr(recap.Year, "crossed", lambda self, steps, least: real(self, steps, 2))
    for e in range(1, 7):
        _play("91%02d" % e, datetime(Y, 3, e, 21), show="900")
        _play(str(800 + e), datetime(Y, 4, e, 21))
    r = {x["what"]: (x["n"], x["title"], x["ep"], x["ep_title"], x["day"]) for x in _get(client).json["pages"]["round"]}
    assert r["episode ever"] == r["episode of one show"] == (5, "Half Show", "S1 E5", "Episode 5", "5 March") and "episode of the year" not in r


def test_the_scores_of_the_other_sites_are_read_on_one_scale(client, monkeypatch):
    from reviewarr import mdblist, recap
    monkeypatch.setattr(mdblist, "filter_data", lambda i: {"r": {"lb": [4, 10], "meta": [60, None], "rt": [0, 1], "popcorn": ["x", 1], "odd": [9, 1]}})
    i = _movie("860", "Sites", ["Drama"], aud={"imdb": 7, "rt": 80})
    assert recap.Year.sites(i) == {"Letterboxd": 8, "Metacritic": 6, "IMDb": 7, "RT audience": 8}


def test_what_comes_later_does_not_change_a_year(client, monkeypatch):
    _year(monkeypatch)
    before = _get(client).json["pages"]
    for e in (9, 10):
        _play("91%02d" % e, datetime(Y + 1, 2, 1, 20 + e - 9), show="900")
    _play("801", datetime(Y + 1, 2, 3, 21))
    assert _get(client).json["pages"] == before


def test_a_month_keeps_its_first_title(client, monkeypatch):
    _year(monkeypatch)
    _play("805", datetime(Y, 12, 1, 9))
    first = _get(client).json["pages"]["months"][11]
    _play("806", datetime(Y, 12, 28, 9))
    assert first["title"] == "Film 5" and _get(client).json["pages"]["months"][11] == first


def test_up_to_date_is_not_left_halfway(client, monkeypatch):
    from reviewarr.library import lib
    _year(monkeypatch)
    for e in (9, 10):   # the last two came out after the last play: nothing was left behind
        lib["items"]["91%02d" % e]["released"] = "2025-10-01"
    assert _get(client).json["pages"]["ends"] is None


def test_a_movie_stopped_in_the_middle(client, monkeypatch):
    _year(monkeypatch)
    _movie("850", "Paused Film", ["Drama"], minutes=120)
    _movie("851", "Seen Later", ["Drama"], minutes=120)
    _movie("852", "Barely Begun", ["Drama"], minutes=120)
    _play("850", datetime(Y, 5, 5, 21), watched=0, percent=40)
    _play("851", datetime(Y, 5, 6, 21), watched=0, percent=40)
    _play("851", datetime(Y, 5, 7, 21))
    _play("852", datetime(Y, 5, 8, 21), watched=0, percent=3)
    h = {x["title"]: x for x in _get(client).json["pages"]["ends"]["halfway"]}
    assert set(h) == {"Half Show", "Paused Film"} and h["Paused Film"]["line"] == "A movie paused at 0:48, since 5 May"


def test_beside_the_year_before(client, monkeypatch):
    _year(monkeypatch)
    for n in range(12):
        _play(str(800 + n), datetime(Y - 1, n + 1, 8, 20, 0))
    _movie("860", "Old Comedy", ["Comedy", "Drama"])
    _movie("861", "Older Comedy", ["Comedy", "Drama"])
    _movie("862", "Third Comedy", ["Comedy", "Drama"])
    for k in ("860", "861", "862"):
        _play(k, datetime(Y - 1, 2, 2, 20))
    c = _get(client).json["pages"]["compare"]
    assert [(g["name"], g["move"]) for g in c["genres"]] == [("Crime", 1), ("Comedy", -1), ("Drama", 0)] and c["moved"]
    assert c["rows"][0] == ["Movies", "15", "12"] and c["line"].startswith("Crime climbed from second to first")
    assert [g["hours"] for g in c["genres"]] == [26, 18, 5]   # 0.9.2: what tells apart two genres with as many titles


def test_a_page_made_by_hand_comes_first(client, monkeypatch):
    _year(monkeypatch)
    page = {"f": 5, "items": [{"k": "text", "v": "caveat", "text": "My own words %d" % n, "x": 1, "y": 1, "u": 1} for n in range(3)], "hand": 1, "done": 1, "seen": []}
    assert post(client, "/api/diary/page", {"day": "2025-06-20", "page": page}).json["ok"]
    days = _get(client).json["pages"]["pages"]["days"]
    assert days[0] == {"day": "2025-06-20", "why": "The one you made yours"}


def test_a_quote_is_a_whole_sentence():
    from reviewarr.recap import quote
    assert quote("Short. **This is a sentence of the right length for a quote.** More.") == "This is a sentence of the right length for a quote."
    assert quote("No.") == "" and quote("x" * 500) == "" and quote(None) == ""


# ------------------------------------------------------------------ Home, the notification, the house
def test_home_and_one_notification(client, monkeypatch):
    from reviewarr import notify, recap
    from reviewarr.library import viewing_as
    _year(monkeypatch)
    assert client.get("/api/home").json["recap"] is None or recap.this_year()
    recap._teaser.clear()
    monkeypatch.setattr(recap, "this_year", lambda today=None: Y)
    assert client.get("/api/home").json["recap"] == {"year": Y, "line": "49 hours, 12 movies, 1 show"}
    _guest(client)
    with viewing_as("owner"):
        assert recap.tell("owner") == 1 and recap.tell("owner") == 0
    with viewing_as("guest"):
        assert recap.tell("guest") == 0
    n = [x for x in notify.notices("owner")[0] if x["kind"] == "recap"]
    assert len(n) == 1 and n[0]["link"] == "#/recap/2025" and n[0]["title"] == "Your 2025 is ready"


def test_the_notification_can_be_turned_off(client, monkeypatch):
    from reviewarr import notify, recap
    from reviewarr.library import viewing_as
    _year(monkeypatch)
    monkeypatch.setattr(recap, "this_year", lambda today=None: Y)
    assert post(client, "/api/notify/rules", {"rules": {"recap": {"on": False}}}).json["rules"]["recap"]["on"] is False
    with viewing_as("owner"):
        assert recap.tell("owner") == 0
    assert [x for x in notify.notices("owner")[0] if x["kind"] == "recap"] == []


def test_home_works_when_the_recap_does_not(client, monkeypatch):
    from reviewarr import diary, recap
    monkeypatch.setattr(recap, "this_year", lambda today=None: Y)
    monkeypatch.setattr(diary, "Book", lambda *a: 1 / 0)
    r = client.get("/api/home")
    assert r.status_code == 200 and r.json["recap"] is None


def test_the_house_names_nobody(client, monkeypatch):
    _year(monkeypatch)
    _play("800", datetime(Y, 6, 6, 20), user="somebody-else")
    r = client.get("/api/recap/house?year=2025")
    charts = {c["name"]: c["rows"] for c in r.json["charts"]}                  # a chart for each section
    best = charts["Movies"]
    assert list(charts) == ["Movies", "Shows"] and [x["title"] for x in charts["Shows"]] == ["Half Show"] and len(best) == 5
    assert best[0]["title"] == "Film 0" and best[0]["people"] == 2 and set(best[0]) == {"title", "img", "people", "hours"}
    assert dict(map(tuple, r.json["rows"]))["of shows"] == "5 h"
    assert dict(map(tuple, r.json["rows"]))["Hours watched"] == "51"
    assert "somebody-else" not in r.text and "owner" not in r.text and "plex:1" not in r.text


def test_days_are_dates(client, monkeypatch):
    _year(monkeypatch)
    for x in _get(client).json["pages"]["pages"]["days"]:
        assert date.fromisoformat(x["day"]) + timedelta(0)


# ------------------------------------------------------------------ second look
def test_two_genres_with_as_many_titles_have_one_order_everywhere(client, monkeypatch):
    """112 dramas and 112 action movies, "Drama was your first genre" and then "1. Action"."""
    from reviewarr import library
    _year(monkeypatch)
    for n in range(12):                                                        # as many of each: the longer ones win
        library.lib["items"][str(800 + n)]["genres"] = ["Action"] if n % 2 else ["Drama"]
        library.lib["items"]["900"]["genres"] = ["Romance"]
        _play(str(800 + n), datetime(Y - 1, n + 1, 8, 20, 0))
    _play("801", datetime(Y, 12, 1, 12), secs=90000)
    p = _get(client).json["pages"]
    assert p["genre"] == ["Action", 6] and ["Action", "was your first genre, with 6 titles"] in p["film"]["facts"]
    assert p["film"]["name"].endswith(" of Action")


def test_a_thriller_is_not_a_crime(client, monkeypatch):
    from reviewarr import library
    _year(monkeypatch)
    for n in range(12):
        library.lib["items"][str(800 + n)]["genres"] = ["Thriller", "Drama"] if n < 9 else ["Thriller"]
    f = _get(client).json["pages"]["film"]
    assert f["name"].endswith(" of Thrillers") and f["theme"] == "noir"        # its poster is still the city at night


def test_a_genre_that_was_not_there_is_new(client, monkeypatch):
    from reviewarr import library
    _year(monkeypatch)
    for n in range(12):
        library.lib["items"][str(800 + n)]["genres"] = [["Action", "Drama", "Comedy"][n % 3]]
        _play(str(800 + n), datetime(Y - 1, n + 1, 8, 20, 0))
    library.lib["items"]["900"]["genres"] = ["Western"]
    g = {x["name"]: x["move"] for x in _get(client).json["pages"]["compare"]["genres"]}
    assert g["Western"] is None and g["Action"] is not None


def test_the_face_is_a_large_photo(client, monkeypatch):
    from conftest import new_client
    from reviewarr import images, routes, tmdb
    url = "/api/person-img?s=large&name=Ana%20Star"
    monkeypatch.setattr(tmdb, "person_search", lambda n: {"name": "Ana Star", "photo": "/ana.jpg"})
    assert client.get(url).headers["Location"] == "/api/tmdb-img?p=/ana.jpg&s=w780"
    asked = []
    monkeypatch.setattr(tmdb, "person_search", lambda n: {"name": "Another Star", "photo": "/x.jpg"})   # never somebody else
    monkeypatch.setattr(routes, "_people_photos", lambda: {"ana star": "/library/ana"})
    monkeypatch.setattr(images, "get_person", lambda t, side=200: asked.append((t, side)))
    assert client.get(url).status_code == 404 and asked == [("/library/ana", 600)]
    assert new_client(client).get(url).status_code == 401


# ------------------------------------------------------------------ 0.9.2
def test_a_title_gone_from_the_servers_does_not_break_the_year(client, monkeypatch):
    """Still in the history, no longer in the library: the whole year answered with an error."""
    from reviewarr import recap
    _year(monkeypatch)
    left = []
    monkeypatch.setattr("reviewarr.logs.log", lambda *a, **k: left.append(a))
    for n in range(4):
        _play("gone%d" % n, datetime(Y, 5, 10 + n, 21, 0), secs=20000)
    r = _get(client)
    assert r.status_code == 200 and r.json["ok"]
    assert r.json["pages"]["film"] and r.json["pages"]["film"]["stars"]
    assert not [a for a in left if "left out" in str(a)]   # told in full, no page skipped
    assert recap.Year.PAGES[0] == "opening"


def test_one_page_that_fails_is_skipped(client, monkeypatch):
    from reviewarr import recap
    _year(monkeypatch)
    monkeypatch.setattr(recap.Year, "film", lambda self: 1 / 0)
    r = _get(client)
    assert r.status_code == 200 and r.json["pages"]["film"] is None and r.json["pages"]["opening"] and r.json["pages"]["top"]


def test_a_page_touched_by_chance_is_not_one_made_by_hand(client, monkeypatch):
    _year(monkeypatch)
    cover = {"k": "cover", "v": "torn", "key": "800", "id": "c:800", "x": 1, "y": 1}
    items = [dict(cover, u=1), dict(cover, id="c:801", key="801"), {"k": "sticker", "v": "star", "x": 1, "y": 1}]
    assert post(client, "/api/diary/page", {"day": "2025-06-20", "page": {"f": 5, "items": items, "hand": 1, "done": 1, "seen": []}}).json["ok"]
    assert "The one you made yours" not in [d["why"] for d in _get(client).json["pages"]["pages"]["days"]]


# the hours: (days after, hours after, seconds, more columns) of the plays beside the first one, and the hours that count
@pytest.mark.parametrize("first, others, hours", [
    (7200, [], 2),
    (21600, [], 2),                                                              # the length of a play with its pauses in it
    (7200, [(0, 4, 7200, {"est": 1})], 2),                                       # a mark written hours later by Plex's own history
    (7200, [(0, .5, 7200, {"source": "tracearr"}), (1, 0, 7200, {"est": 1})], 2),   # the same evening by two recorders, and a mark
    (3600, [(0, 3, 3600, {})], 2),                                               # two halves of one evening
    (7200, [(40, 0, 7200, {})], 4),                                              # really seen twice
])
def test_the_hours_of_a_title_are_the_time_spent_on_it(client, monkeypatch, first, others, hours):
    from reviewarr import playlog
    from reviewarr.tautulli import hdb
    _library(monkeypatch)
    _movie("850", "Two Hours", ["Drama"], minutes=120)
    t0 = int(datetime(Y, 3, 2, 20).timestamp())
    with closing(hdb()) as c:
        for n, (days, h, secs, more) in enumerate([(0, 0, first, {})] + others):
            at = t0 + int(days * 86400 + h * 3600)
            d = dict({"row_id": 70000 + n, "user_id": "plex:1", "media_type": "movie", "rating_key": "850", "grand_key": "", "title": "Two Hours", "show_title": "", "started": at,
                      "stopped": at + secs, "watched": 1, "percent": 100, "duration": secs, "dup": 0, "source": "builtin", "server_type": "plex", "player": "TV"}, **more)
            c.execute("INSERT INTO plays (%s) VALUES (%s)" % (",".join(d), ",".join("?" * len(d))), list(d.values()))
        playlog.mark_dups(c)
        playlog.mark_dups(c)   # the same answer when it is worked out again
        c.commit()
    house = client.get("/api/recap/house?year=2025").json
    assert house["charts"][0]["rows"][0]["hours"] == hours and dict(map(tuple, house["rows"]))["Hours watched"] == str(hours)


@pytest.mark.parametrize("days, around, who, hours", [
    (3.1, False, "plex:1", 2),      # marked as watched three days later
    (40, True, "plex:1", 2),        # weeks later, while other plays were being recorded
    (40, False, "plex:1", 4),       # nothing was recorded around it: it may be a real rewatch
    (3.1, True, "plex:7", 4),       # somebody else's: a view of their own
])
def test_a_mark_written_by_plex_days_later_is_not_a_view(client, monkeypatch, days, around, who, hours):
    from reviewarr import playlog
    from reviewarr.tautulli import hdb
    _library(monkeypatch)
    _movie("850", "Two Hours", ["Drama"], minutes=120)
    t0 = int(datetime(Y, 3, 2, 20).timestamp())
    at = t0 + int(days * 86400)
    rows = [("plex:1", "850", t0, 0, "TV"), (who, "850", at, 1, "")] + ([("plex:1", "801", at - 86400, 0, "TV")] if around else [])
    with closing(hdb()) as c:
        for n, (user, key, start, est, player) in enumerate(rows):
            c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, title, started, stopped, watched, percent, duration, dup, source, server_type, player, est) "
                      "VALUES (?,?,'movie',?,?,?,?,1,100,7200,0,'builtin','plex',?,?)", (71000 + n, user, key, "T" + key, start, start + 7200, player, est))
        for _ in range(2):   # the same answer when it is worked out again
            playlog.mark_dups(c)
        c.commit()
    rows = client.get("/api/recap/house?year=2025").json["charts"][0]["rows"]
    assert [x["hours"] for x in rows if x["title"] == "Two Hours"] == [hours]
    assert client.get("/api/history?user=all&find=T850").json["total"] == (2 if hours == 4 else 1)


def test_the_poster_is_drawn_after_what_the_user_did(client, monkeypatch):
    """Who you are and the genre you watch choose the drawing: each name the server can give has one."""
    import os
    import re
    from reviewarr import diary, recap
    _year(monkeypatch)
    f = _get(client).json["pages"]["film"]
    assert f["who"] == recap.WHO[re.match(r"The (\w+ \w+) ", f["name"]).group(1)] and f["place"] == "crime" and f["bib"] == 8
    with open(os.path.join(os.path.dirname(recap.__file__), "..", "static", "recapposter.js"), encoding="utf-8") as fh:
        js = fh.read()
    drawn = set(re.findall(r"^  (\w+): (?:\[\"|\(c, a)", js, re.M))
    themes = {t for t, _names in diary.THEMES} - {"noir", "tears"}
    assert set(recap.WHO.values()) | set(recap.SCENE.values()) | themes | {"drama", "anime"} <= drawn


def test_the_box_can_be_taken_off_home(client, monkeypatch):
    """0.9.6: closed by its owner only, for that year only; the year itself stays in the Diary."""
    from reviewarr import recap
    from reviewarr.db import get_prefs
    _year(monkeypatch)
    _guest(client)
    monkeypatch.setattr(recap, "this_year", lambda today=None: Y)
    recap._teaser.clear()
    assert client.get("/api/home").json["recap"]["year"] == Y
    for bad in ("2026", True, None, 1.5, 1, 99999, [Y]):
        assert post(client, "/api/me/prefs", {"recap_closed": bad}).status_code == 400
    assert post(client, "/api/me/prefs", {"recap_closed": Y - 1}).json["ok"] and client.get("/api/home").json["recap"]
    assert post(client, "/api/me/prefs", {"recap_closed": Y}).json["ok"]
    assert client.get("/api/home").json["recap"] is None and "recap_closed" not in get_prefs("guest")
    assert Y in client.get("/api/recap?year=%d" % Y).json["years"]


def test_closing_the_box_needs_a_sign_in(anon):
    assert post(anon, "/api/me/prefs", {"recap_closed": 2026}).status_code == 401


def test_the_days_around_christmas(client, monkeypatch):
    """The whole round of the notifications on the days that matter: nothing on the 23rd, once on the 24th, gone on 8 January."""
    from datetime import date
    from reviewarr import notify, recap
    _year(monkeypatch)
    _guest(client)
    real = recap.this_year

    def seen(day):
        recap._teaser.clear()
        monkeypatch.setattr(recap, "this_year", lambda today=None: real(day))
        notify.tick(force=True)
        return client.get("/api/home").json["recap"], [len([x for x in notify.notices(w)[0] if x["kind"] == "recap"]) for w in ("owner", "guest")]
    assert seen(date(Y, 12, 23)) == (None, [0, 0])
    box, n = seen(date(Y, 12, 24))
    assert box["year"] == Y and n == [1, 0]   # the guest has no year to tell
    assert seen(date(Y, 12, 31))[1] == [1, 0]
    box, n = seen(date(Y + 1, 1, 7))
    assert box["year"] == Y and n == [1, 0]
    assert seen(date(Y + 1, 1, 8))[0] is None
