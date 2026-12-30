"""0.9.0 The Diary: what belongs to a day, its theme, the saved pages, the user's own stickers; always one's own."""
import io
import json
from datetime import date, datetime, timedelta

import pytest

from conftest import login, new_client, post

@pytest.fixture(autouse=True)
def _clean():
    """An empty viewing history and no pages, before and after each test."""
    from contextlib import closing
    from reviewarr import tautulli
    from reviewarr.db import db
    from reviewarr.tautulli import hdb

    def wipe():
        tautulli._count_cache["at"] = 0   # the number of plays is remembered for 30 seconds
        with closing(hdb()) as c:
            c.execute("DELETE FROM plays")
            c.commit()
        with db() as c:
            for t in ("diary_pages", "diary_stickers"):
                if c.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (t,)).fetchone():
                    c.execute("DELETE FROM " + t)
            c.commit()
    wipe()
    yield
    wipe()


PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 200


def _guest(client, name="guest", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


def _at(y, m, d, hh=21, mm=0):
    return int(datetime(y, m, d, hh, mm).astimezone().timestamp())


def _plays(*rows):
    """(key, started) or (key, started, grand_key) as plays of the server's own account."""
    from reviewarr.tautulli import hdb
    with hdb() as c:
        for n, r in enumerate(rows):
            c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, grand_key, title, started, watched, duration, dup, source) VALUES (?, 'plex:1', ?, ?, ?, '', ?, 1, 6000, 0, 'builtin')",
                      (9000 + n, "episode" if len(r) > 2 else "movie", r[0], r[2] if len(r) > 2 else "", r[1]))
        c.commit()


def _day(c, d):
    return c.get("/api/diary/day?d=" + d).json["days"][0]


def _page(**kw):
    return dict({"items": [{"k": "cover", "v": "polaroid", "x": 10, "y": 20, "r": 3, "z": 1, "ww": 200, "key": "101", "id": "c:101", "title": "Dune"}],
                 "salt": 0, "hand": 1, "seen": ["c:101"]}, **kw)


def test_days_run_from_the_first_to_today_and_long_gaps_are_one_page(client):
    _plays(("101", _at(2026, 3, 1)), ("102", _at(2026, 3, 3)), ("103", _at(2026, 3, 20)))
    days = {d: (q, t) for d, q, t in client.get("/api/diary/days").json["days"]}
    assert days["2026-03-01"][0] == 0 and days["2026-03-02"] == (1, "") and days["2026-03-03"][0] == 0
    assert days["2026-03-04"] == (16, "") and "2026-03-05" not in days
    assert date.today().isoformat() in days


def test_a_play_belongs_to_the_day_it_started_and_the_night_is_marked(client):
    _plays(("101", _at(2026, 3, 1, 23, 59)), ("102", _at(2026, 3, 2, 0, 10)))
    first, second = _day(client, "2026-03-01"), _day(client, "2026-03-02")
    assert [(p["key"], p["night"]) for p in first["pieces"]] == [("101", "")]
    assert [(p["key"], p["night"]) for p in second["pieces"]] == [("102", "00:10")]


def test_the_same_film_twice_is_one_cover(client):
    _plays(("101", _at(2026, 3, 1, 15)), ("101", _at(2026, 3, 1, 21)))
    p = _day(client, "2026-03-01")["pieces"]
    assert len(p) == 1 and p[0]["times"] == 2 and p[0]["img"].startswith("/api/img/101/poster")


def test_episodes_of_a_show_are_one_pile(client):
    _plays(("211", _at(2026, 3, 1, 20), "200"), ("212", _at(2026, 3, 1, 21), "200"))
    p = _day(client, "2026-03-01")["pieces"]
    assert [x["k"] for x in p] == ["eps"] and [e["l"] for e in p[0]["eps"]] == ["S1 E1", "S1 E2"]
    assert p[0]["eps"][0]["img"].startswith("/api/img/211/still")


def test_theme_needs_seventy_per_cent_of_the_day(client):
    from reviewarr.library import lib
    lib["items"]["101"]["genres"], lib["items"]["102"]["genres"], lib["items"]["103"]["genres"] = ["War", "Drama"], ["Comedy"], ["War"]
    _plays(("101", _at(2026, 3, 1)), ("101", _at(2026, 3, 2, 18)), ("102", _at(2026, 3, 2, 21)), ("101", _at(2026, 3, 3, 18)), ("103", _at(2026, 3, 3, 21)))
    days = {d: t for d, _q, t in client.get("/api/diary/days").json["days"]}
    assert days["2026-03-01"] == "war" and days["2026-03-02"] == "" and days["2026-03-03"] == "war"


def test_facts_never_look_into_the_future(client):
    _plays(("101", _at(2026, 1, 1)), ("102", _at(2026, 1, 21)), ("101", _at(2026, 2, 1)))
    facts = [(f["big"], f["text"]) for f in _day(client, "2026-01-21")["facts"]]
    assert ("20 days", "since your last film") in facts
    assert not any("rewatch" in t for _b, t in [(f["big"], f["text"]) for f in _day(client, "2026-01-01")["facts"]])
    assert any("rewatch" in f["text"] for f in _day(client, "2026-02-01")["facts"])


def test_a_review_is_on_the_day_it_was_written_cut_short(client):
    r = post(client, "/api/reviews", {"key": "101", "ref": client.get("/api/item?key=101").json["ref"], "title": "Sand", "body": "It is long. " * 60, "rating": 9})
    assert r.json["ok"], r.json
    d = _day(client, date.today().isoformat())
    kinds = {p["k"]: p for p in d["pieces"]}
    assert set(kinds) == {"card"}   # 0.9.5: not watched that day, so no cover: it looked like a second viewing
    c = kinds["card"]
    assert len(c["text"]) <= 151 and c["n"] == 9 and c["key"] == "101" and c["seen"] < date.today().isoformat()


def _written_on(day):
    """The reviews in the database become written on that day."""
    from reviewarr.db import db
    with db() as c:
        c.execute("UPDATE reviews SET created = ?", (day + "T12:00:00+00:00",))
        c.commit()


def test_a_review_card_tells_the_last_day_it_was_seen_before(client):
    _plays(("101", _at(2026, 2, 1)), ("101", _at(2026, 2, 20)), ("101", _at(2026, 3, 9)), ("102", _at(2026, 3, 2)))
    ref = client.get("/api/item?key=101").json["ref"]
    assert post(client, "/api/reviews", {"key": "101", "ref": ref, "title": "T", "body": "Good.", "rating": 8, "date": "2026-03-02"}).status_code == 200
    _written_on("2026-03-02")
    day = _day(client, "2026-03-02")
    card = next(p for p in day["pieces"] if p["k"] == "card" and p["key"] == "101")
    assert card["seen"] == "2026-02-20"   # never a later day
    assert not any(p.get("key") == "101" for p in day["pieces"] if p["k"] == "cover")


def test_a_saved_card_keeps_only_a_date_and_a_number(client):
    good = {"k": "card", "v": "till", "title": "T", "text": "Good.", "n": 8, "seen": "2026-02-20", "x": 1, "y": 1}
    items = [good, dict(good, seen="<b>x</b>", n=None), dict(good, seen=["2026-02-20"], n="9"), dict(good, v="<i>")]
    assert post(client, "/api/diary/page", {"day": "2026-03-02", "page": {"items": items, "f": 5, "hand": 1}}).json["ok"]
    got = _day(client, "2026-03-02")["page"]["items"]
    assert len(got) == 3 and got[0]["seen"] == "2026-02-20" and got[0]["n"] == 8
    assert "seen" not in got[1] and "n" not in got[1] and "seen" not in got[2] and got[2]["n"] == 0


def test_old_pages_with_the_cover_of_a_review_are_made_again_unless_arranged():
    from reviewarr import diary
    pieces = [{"id": "r:a", "k": "card"}]
    small, plain = {"id": "c:1", "k": "cover", "small": 1}, {"id": "c:1", "k": "cover"}
    for items, hand, again in (([small], 0, True), ([{"id": "r:a", "k": "review"}], 0, True), ([small], 1, False), ([plain, {"id": "r:a", "k": "card"}], 0, False)):
        page = {"items": items, "hand": hand}
        diary.old_reviews(page, pieces)
        assert bool(page.get("remake")) is again
    page = {"items": [small], "hand": 0}
    diary.old_reviews(page, [plain])
    assert not page.get("remake")


def test_save_and_read_a_page(client):
    _plays(("101", _at(2026, 3, 1)))
    assert post(client, "/api/diary/page", {"day": "2026-03-01", "page": _page(done=1, th="war")}).json["ok"]
    p = _day(client, "2026-03-01")["page"]
    d = _day(client, "2026-03-01")
    assert d["facts"] and d["pieces"]   # Make it again needs them on a page already kept too
    assert p["hand"] == 1 and p["done"] == 1 and p["th"] == "war" and p["items"][0]["x"] == 10 and p["items"][0]["img"].startswith("/api/img/101/")


def test_a_page_is_rebuilt_field_by_field(client):
    bad = [{"k": "cover", "v": "polaroid", "x": 1e99, "y": "5", "r": True, "key": "../../etc", "img": "https://evil.example/x.png", "onclick": "x", "title": ["a"]},
           {"k": "script", "v": "a"}, {"k": "fact", "v": "a b\"><"}, "x", None, {"k": "own", "v": "short"}, {"k": "eps", "v": "pile", "eps": [{"key": "<b>"}]},
           {"k": "text", "v": "hand", "text": "t" * 900, "c": "red;background:url(//evil)", "bg": "x y"}]
    assert post(client, "/api/diary/page", {"day": "2026-03-01", "page": _page(items=bad, th="<b>")}).json["ok"]
    p = _day(client, "2026-03-01")["page"]
    assert [i["k"] for i in p["items"]] == ["cover", "text"] and "th" not in p
    c, t = p["items"]
    assert c["x"] == 1100 and c["y"] == 0 and c["r"] == 0 and not {"key", "img", "onclick", "title"} & set(c)
    assert len(t["text"]) == 400 and "c" not in t and "bg" not in t


@pytest.mark.parametrize("body", [{}, {"day": "2026-03-01"}, {"day": "2026-02-30", "page": {"items": []}}, {"day": "2999-01-01", "page": {"items": []}},
                                  {"day": ["x"], "page": {"items": []}}, {"day": "2026-03-01", "page": {"items": [{}] * 121}}, {"day": "2026-03-01", "page": []},
                                  {"day": "2026-03-01", "page": {"items": [{"k": "text", "v": "hand", "text": "é" * 400, "title": "é" * 200, "id": "é" * 400}] * 30}}])
def test_bad_pages_are_refused(client, body):
    assert post(client, "/api/diary/page", body).status_code == 400


@pytest.mark.parametrize("q", ["", "?d=x", "?d=2026-03-01&d=2026-13-01", "?d=2999-01-01", "?d=0001-01-01"])
def test_bad_days_are_refused(client, q):
    assert client.get("/api/diary/day" + q).status_code == 400


def _up(c, data, name="a.png"):
    return c.post("/api/diary/stickers", data={"file": (io.BytesIO(data), name)}, headers={"X-CSRF-Token": c.csrf})


def test_stickers_only_small_pictures(client, monkeypatch):
    sid = _up(client, PNG).json["id"]
    r = client.get("/api/diary/sticker/" + sid)
    assert r.status_code == 200 and r.mimetype == "image/png" and r.data == PNG and r.headers["X-Content-Type-Options"] == "nosniff"
    assert _up(client, b"<svg onload=alert(1)>", "a.svg").status_code == 400
    assert _up(client, b"GIF89a" + b"0" * 50).status_code == 400
    assert _up(client, PNG + b"0" * 100 * 1024).status_code == 400
    assert client.post("/api/diary/stickers", headers={"X-CSRF-Token": client.csrf}).status_code == 400
    monkeypatch.setattr("reviewarr.diary.MAX_STICKERS", 2)
    assert _up(client, PNG).json["ok"] and _up(client, PNG).status_code == 400
    assert post(client, "/api/diary/stickers/delete", {"id": sid}).json["ok"]
    assert client.get("/api/diary/sticker/" + sid).status_code == 404
    for bad in (None, 5, ["x"], "nope", "../../../../etc1"):
        assert post(client, "/api/diary/stickers/delete", {"id": bad}).status_code == 404


def test_anonymous_refused(client):
    sid = _up(client, PNG).json["id"]
    a = new_client(client)
    for path in ("/api/diary/days", "/api/diary/day?d=2026-03-01", "/api/diary/stickers", "/api/diary/sticker/" + sid):
        assert a.get(path).status_code == 401
    assert post(a, "/api/diary/page", {"day": "2026-03-01", "page": _page()}).status_code == 401
    assert post(a, "/api/diary/stickers/delete", {"id": sid}).status_code == 401
    assert _up(a, PNG).status_code == 401


def test_csrf_required(client):
    assert client.post("/api/diary/page", json={"day": "2026-03-01", "page": _page()}).status_code in (400, 403)
    assert client.post("/api/diary/stickers", data={"file": (io.BytesIO(PNG), "a.png")}).status_code in (400, 403)


def test_each_user_has_their_own_diary(client):
    _plays(("101", _at(2026, 3, 1)))
    post(client, "/api/diary/page", {"day": "2026-03-01", "page": _page()})
    sid = _up(client, PNG).json["id"]
    g = _guest(client)
    d = _day(g, "2026-03-01")
    assert d["page"] is None and d["pieces"] == []                        # neither the page nor the plays
    assert g.get("/api/diary/day?d=2026-03-01&user=all&owner=owner").json["days"][0]["pieces"] == []
    assert g.get("/api/diary/stickers").json["stickers"] == []
    assert g.get("/api/diary/sticker/" + sid).status_code == 404
    assert post(g, "/api/diary/stickers/delete", {"id": sid}).status_code == 404
    post(g, "/api/diary/page", {"day": "2026-03-01", "page": _page(items=[])})
    assert len(_day(client, "2026-03-01")["page"]["items"]) == 1          # the guest wrote their own page, not this one
    post(g, "/api/diary/page", {"day": "2026-03-02", "page": _page()})
    assert _day(client, "2026-03-02")["page"] is None                     # an admin does not see it either


def test_an_admin_never_gets_everybodys_plays(client, monkeypatch):
    from reviewarr import history
    from reviewarr.tautulli import hdb
    monkeypatch.setattr(history, "ids_of", lambda u: [])
    with hdb() as c:
        for n, uid in enumerate(("jellyfin:a", "jellyfin:b")):
            c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, started, watched, duration, dup, source) VALUES (?,?,'movie','101',?,1,60,0,'builtin')", (n + 1, uid, _at(2026, 3, 1)))
        c.commit()
    assert _day(client, "2026-03-01")["pieces"] == []
    assert _day(client, "2026-03-01") == client.get("/api/diary/day?d=2026-03-01&user=all").json["days"][0]


def test_a_deleted_user_leaves_nothing(client):
    from reviewarr import auth
    from reviewarr.db import db
    assert {"diary_pages", "diary_stickers"} <= set(auth.USER_TABLES)
    g = _guest(client)
    post(g, "/api/diary/page", {"day": "2026-03-01", "page": _page()})
    _up(g, PNG)
    from conftest import OWNER_PW
    assert post(client, "/api/users/delete", {"username": "guest", "password": OWNER_PW}).json["ok"]
    with db() as c:
        assert c.execute("SELECT (SELECT COUNT(*) FROM diary_pages WHERE owner = 'guest') + (SELECT COUNT(*) FROM diary_stickers WHERE owner = 'guest')").fetchone()[0] == 0


def test_a_damaged_page_is_not_served(client):
    from reviewarr.db import db
    with db() as c:
        c.execute("INSERT INTO diary_pages VALUES ('owner', '2026-03-01', '{broken', 'x')")
        c.execute("INSERT INTO diary_pages VALUES ('owner', '2026-03-02', ?, 'x')", (json.dumps({"items": [{"k": "cover", "v": "polaroid", "key": "\"><b>"}]}),))
        c.commit()
    assert _day(client, "2026-03-01")["page"] is None
    assert "key" not in _day(client, "2026-03-02")["page"]["items"][0]


def test_a_big_history_stays_quick(client):
    import time
    from reviewarr import diary
    _plays(*[(str(101 + n % 5), _at(2024, 1, 1) + n * 3600) for n in range(15000)])
    t = time.time()
    r = client.get("/api/diary/day?" + "&".join("d=" + (date(2025, 8, 1) + timedelta(days=n)).isoformat() for n in range(31)))
    assert r.status_code == 200 and len(r.json["days"]) == 31 and time.time() - t < 12
    assert diary.excerpt("a" * 400).endswith("…")


# ---------------------------------------------------------------- 0.9.0 second round: real keys, sittings of one view
def _sittings(*rows):
    """(key, started, seconds, more columns) as finished movies of one account, then the copies and sittings marked."""
    from reviewarr import playlog
    from reviewarr.tautulli import hdb
    with hdb() as c:
        for n, (key, at, secs, more) in enumerate(rows):
            d = dict({"row_id": 9500 + n, "user_id": "plex:1", "media_type": "movie", "rating_key": key, "grand_key": "", "title": "T" + key, "show_title": "",
                      "started": at, "stopped": at + secs, "watched": 1, "percent": 100, "duration": secs, "dup": 0, "source": "builtin", "server_type": "plex", "player": "TV"}, **more)
            c.execute("INSERT INTO plays (%s) VALUES (%s)" % (",".join(d), ",".join("?" * len(d))), list(d.values()))
        playlog.mark_dups(c)
        c.commit()
        return [r[0] for r in c.execute("SELECT part FROM plays WHERE dup = 0 ORDER BY started, row_id")]


@pytest.mark.parametrize("second, counts", [
    ((0, 4.0, 1500, {}), False),              # resumed two hours later: the last part only
    ((1, 0, 1500, {}), False),                # ... or the next day
    ((30, 0, 900, {}), False),                # the credits again, a month later
    ((0, 9.0, 7200, {"est": 1}), False),      # Plex's own line, written when a long pause ended
    ((1, 0, 7200, {}), True),                 # the whole film again the day after
    ((200, 0, 7200, {}), True),               # and months later
])
def test_a_film_resumed_is_one_view_and_a_film_seen_again_is_two(client, second, counts):
    from reviewarr.library import lib
    key = next(k for k, i in lib["items"].items() if i["level"] == "movie" and k == "101")
    was, lib["items"][key]["minutes"] = lib["items"][key].get("minutes"), 120
    try:
        days, hours, secs, more = second
        t0 = _at(2026, 3, 2, 12)
        assert _sittings((key, t0, 6600, {}), (key, t0 + int(days * 86400 + hours * 3600), secs, more)) == [0, 0 if counts else 1]
        assert client.get("/api/item?key=" + key).json["plays"]["count"] == (2 if counts else 1)
        cover = next(p for p in _day(client, "2026-03-02")["pieces"] if p["k"] == "cover")
        assert cover["times"] == 1
        if days in (1, 30):
            later = (datetime(2026, 3, 2) + timedelta(days=days)).date().isoformat()
            assert any(p["k"] == "cover" for p in _day(client, later)["pieces"]) == counts
    finally:
        lib["items"][key]["minutes"] = was


def test_three_sittings_all_marked_watched_are_one_view(client):
    """A server may call every sitting finished: 30 + 35 + 60 minutes are one film; another person's play is theirs."""
    t = _at(2026, 3, 2, 12)
    from reviewarr.library import lib
    was, lib["items"]["101"]["minutes"] = lib["items"]["101"].get("minutes"), 120
    try:
        assert _sittings(("101", t, 1800, {}), ("101", t + 4 * 3600, 2100, {}), ("101", t + 86400, 3600, {}), ("101", t + 90000, 7200, {"user_id": "plex:77"})) == [0, 1, 1, 0]
    finally:
        lib["items"]["101"]["minutes"] = was


def test_episodes_with_todays_keys_survive_the_saving(client):
    """The keys of 0.8.13 hold a '~': the pages lost every show when they were saved."""
    from reviewarr import keys
    from reviewarr.diary import KEY
    ep = keys.child_key("tv-tt14452776", {"level": "episode", "season": 1, "episode": 2})
    assert KEY.fullmatch(ep) and KEY.fullmatch("tmdb:tv:123") and not KEY.fullmatch("../x")
    piece = {"k": "eps", "v": "pile", "x": 1, "y": 1, "key": "tv-tt14452776", "id": "e:tv-tt14452776", "eps": [{"key": ep, "l": "S1 E2"}]}
    assert post(client, "/api/diary/page", {"day": "2026-03-02", "page": {"items": [piece], "f": 2}}).json["ok"]
    assert _day(client, "2026-03-02")["page"]["items"][0]["eps"][0]["key"] == ep


def test_a_page_of_the_first_days_is_made_again_or_gets_its_shows_back(client):
    _plays(("211", _at(2026, 3, 2), "200"), ("101", _at(2026, 3, 2, 18)))
    day = _day(client, "2026-03-02")
    show = next(p["id"] for p in day["pieces"] if p["k"] == "eps")
    old = _page(seen=["c:101", show])
    old["items"][0]["times"] = 2
    post(client, "/api/diary/page", {"day": "2026-03-02", "page": dict(old, hand=0)})
    assert _day(client, "2026-03-02")["page"]["remake"] == 1
    post(client, "/api/diary/page", {"day": "2026-03-02", "page": old})
    page = _day(client, "2026-03-02")["page"]
    assert "remake" not in page and page["seen"] == ["c:101"] and page["items"][0]["times"] == 1
    post(client, "/api/diary/page", {"day": "2026-03-02", "page": dict(old, f=4)})   # a page of today: what was taken away stays away
    assert _day(client, "2026-03-02")["page"]["seen"] == ["c:101", show]


def test_a_rating_and_a_review_tell_their_cover(client):
    """Each rating is laid on its own cover: it carries the id of that piece, a show's pile of episodes included."""
    _plays(("101", _at(2026, 3, 1)), ("211", _at(2026, 3, 1, 22), "200"))
    for key in ("101", "211", "102"):   # the film, an episode of the show, a film only reviewed that day
        ref = client.get("/api/item?key=" + key).json["ref"]
        assert post(client, "/api/reviews", {"key": key, "ref": ref, "title": "T", "body": "Good.", "rating": 8, "date": "2026-03-01"}).status_code == 200
    _written_on("2026-03-01")
    day = _day(client, "2026-03-01")
    ids = {p["id"] for p in day["pieces"] if p["k"] in ("cover", "eps")}
    of = [p["of"] for p in day["pieces"] if p["k"] in ("rating", "review")]
    cards = [p["key"] for p in day["pieces"] if p["k"] == "card"]
    assert len(of) == 4 and set(of) <= ids and {o.split(":")[1] for o in of} == {"101", "200"}
    assert "102" in cards and not {"101", "211"} & set(cards)


def test_the_cover_of_a_rating_survives_the_saving_and_is_only_text(client):
    good = {"k": "rating", "v": "seal", "n": 8, "x": 1, "y": 1, "of": "c:101"}
    assert post(client, "/api/diary/page", {"day": "2026-03-02", "page": {"items": [good, dict(good, of={"a": 1}), dict(good, of="x" * 900)], "f": 3}}).json["ok"]
    items = _day(client, "2026-03-02")["page"]["items"]
    assert items[0]["of"] == "c:101" and "of" not in items[1] and len(items[2]["of"]) == 400


def test_arranged_pages_of_the_second_build_stay_and_untouched_ones_are_made_again(client):
    for hand in (0, 1):
        post(client, "/api/diary/page", {"day": "2026-03-02", "page": dict(_page(hand=hand), f=2)})
        page = _day(client, "2026-03-02")["page"]
        assert ("remake" in page) == (not hand) and page["seen"] == ["c:101"]


def test_one_evening_written_by_two_apps_or_two_servers_is_one_view(client):
    """Tracearr keeps a long film paused in the middle as one play, Reviewarr as two sittings (the second is hours from
    Tracearr's start, so it is no copy): their minutes were added up and the film got a x2."""
    from reviewarr.library import lib
    was, lib["items"]["101"]["minutes"] = lib["items"]["101"].get("minutes"), 120
    t = _at(2026, 3, 2, 12)
    tr = {"source": "tracearr", "stopped": 0}
    try:
        assert _sittings(("101", t, 7000, tr), ("101", t + 4 * 3600, 4600, {})) == [0, 1]
        _wipe_plays()
        assert _sittings(("101", t, 7000, {"server_type": "silo"}), ("101", t + 86400, 7000, {})) == [0, 1]   # the other server's copy
        _wipe_plays()
        assert _sittings(("101", t, 7000, {}), ("101", t + 3600, 7000, {"server_type": "plex", "started": t + 3600})) == [0, 1]   # both going on at once
        _wipe_plays()   # seen again two days later, written by both apps: two views, no more
        assert _sittings(("101", t, 7000, tr), ("101", t + 60, 7000, {}), ("101", t + 2 * 86400, 7000, tr), ("101", t + 2 * 86400 + 60, 7000, {})) == [0, 0]
        _wipe_plays()   # a play cannot last longer than it was open
        assert _sittings(("101", t, 7000, {}), ("101", t + 5 * 3600, 7000, {"stopped": t + 5 * 3600 + 1800})) == [0, 1]
    finally:
        lib["items"]["101"]["minutes"] = was


def _wipe_plays():
    from reviewarr.tautulli import hdb
    with hdb() as c:
        c.execute("DELETE FROM plays")
        c.commit()


def test_a_saved_page_shows_the_count_of_today(client):
    """A x2 kept on a page goes away when the second play turns out to be the same view."""
    _plays(("101", _at(2026, 3, 2)))
    page = _page(f=4, done=1)
    page["items"][0]["times"] = 2
    post(client, "/api/diary/page", {"day": "2026-03-02", "page": page})
    assert _day(client, "2026-03-02")["page"]["items"][0]["times"] == 1


def test_a_review_finds_its_title_like_the_rest_of_the_app(client):
    """A review whose key is not in the library any more (written before the title came, or imported) goes by its ref,
    else by its name: it had no cover, and its rating belonged to nothing."""
    from reviewarr.db import db
    _plays(("101", _at(2026, 3, 1)))
    ref = client.get("/api/item?key=102").json["ref"]
    label = client.get("/api/item?key=101").json["label"]
    day = "2026-03-01T12:00:00+00:00"
    with db() as c:
        me = c.execute("SELECT username FROM users LIMIT 1").fetchone()[0]
        c.execute("DELETE FROM reviews")
        for r, lb, key in ((ref, "Old name", "gone-1"), ("lost-ref", label, "gone-2"), ("lost-too", "Never Seen (1999)", "")):
            c.execute("INSERT INTO reviews (owner, ref, level, label, imdb, plex_key, title, body, rating, created, updated, genres, posted) VALUES (?,?,'movie',?,'',?,'','Good.',7,?,?,'','')", (me, r, lb, key, day, day))
        c.commit()
    try:
        p = _day(client, "2026-03-01")["pieces"]
        assert {x["id"] for x in p if x["k"] == "cover"} == {"c:101"}
        of = {x["id"].split("|")[0]: (x.get("of"), x["title"]) for x in p if x["k"] == "rating"}
        assert list(of) == ["n:lost-ref"] and of["n:lost-ref"][0] == "c:101"
        cards = {x["id"].split("|")[0]: (x["key"], x["title"], x["n"]) for x in p if x["k"] == "card"}
        assert cards["r:" + ref][0] == "102" and cards["r:lost-too"] == ("", "Never Seen (1999)", 7)
    finally:
        with db() as c:
            c.execute("DELETE FROM reviews")
            c.commit()


def test_a_big_import_does_not_fill_a_page_with_cards(client):
    from reviewarr import diary
    b = object.__new__(diary.Book)
    d = date(2026, 3, 1)
    b.by_day, b.who, b._items = {}, "x", {}
    b.reviews = {d: [{"ref": "r%d" % n, "title": "", "label": "T%d" % n, "body": "", "rating": 5, "created": "", "plex_key": "k%d" % n} for n in range(30)]}
    b.reviewed = lambda r, outside=True: {"key": r["plex_key"], "label": r["label"]}
    b.item = lambda k: None
    p = b.pieces(d)
    assert len([x for x in p if x["k"] == "card"]) == diary.MAX_REVIEWED and not any(x["k"] == "cover" for x in p)


def _book(reviews, items):
    from reviewarr import diary
    b = object.__new__(diary.Book)
    top = "s" if "s" in items else "a"   # watched that day too: the rating goes on its cover
    play = {"kind": "show" if top == "s" else "movie", "top": top, "ep": top + "1", "label": "T", "secs": 60, "dt": datetime(2026, 3, 1, 12)}
    b.by_day, b.who, b._items = {date(2026, 3, 1): [play]}, "x", {}
    b.reviews = {date(2026, 3, 1): reviews}
    b.reviewed = lambda r, outside=True: items.get(r["plex_key"])
    b.item = lambda k: None
    return [p for p in b.pieces(date(2026, 3, 1)) if p["k"] == "rating"]


def _review(key, rating, created, ref="r"):
    return {"ref": ref, "title": "", "label": "T", "body": "", "rating": rating, "created": created, "plex_key": key}


def test_ratings_of_a_show_and_of_its_season_tell_which_is_which():
    items = {"s": {"key": "s", "level": "show", "label": "T"}, "s2": {"key": "s2", "show_key": "s", "level": "season", "season": 2, "label": "T"},
             "e": {"key": "e", "show_key": "s", "level": "episode", "season": 2, "episode": 8, "label": "T"}}
    got = _book([_review(k, 8, "2026-03-01", k) for k in items], items)
    assert [p["what"] for p in got] == ["The whole show", "Season 2", "S2 E8"] and {p["of"] for p in got} == {"c:s"}


def test_one_title_reviewed_twice_on_a_day_has_one_rating_the_newest():
    items = {"a": {"key": "a", "level": "movie", "label": "T"}}
    got = _book([_review("a", 9, "2026-03-01T20"), _review("a", 6, "2026-03-01T10", "other-ref")], items)
    assert [p["n"] for p in got] == [9]


def test_what_a_rating_is_about_is_only_a_short_text(client):
    good = {"k": "rating", "v": "seal", "n": 8, "x": 1, "y": 1, "what": "Season 2"}
    assert post(client, "/api/diary/page", {"day": "2026-03-02", "page": {"items": [good, dict(good, what=["a"]), dict(good, what="x" * 900)], "f": 5}}).json["ok"]
    items = _day(client, "2026-03-02")["page"]["items"]
    assert items[0]["what"] == "Season 2" and "what" not in items[1] and len(items[2]["what"]) == 40


def test_own_words_are_cleaned_and_private(client):
    g, anon = _guest(client, "wordy"), new_client(client)
    assert anon.get("/api/diary/words").status_code == 401 and post(anon, "/api/diary/words", {"own": [], "off": []}).status_code in (401, 403)
    r = post(client, "/api/diary/words", {"own": ["  Che  bello\n! ", "x" * 90, "", 5, None, {"a": 1}, "Che bello !", "<b>hi</b>"], "off": ["Meh"]}).json
    assert r["own"] == ["Che bello !", "x" * 24, "<b>hi</b>"] and r["off"] == ["Meh"]
    assert client.get("/api/diary/words").json["own"] == r["own"]
    assert g.get("/api/diary/words").json["own"] == [] == g.get("/api/diary/words").json["off"]
    for bad in ({}, {"own": "a", "off": []}, {"own": ["a"] * 61, "off": []}):
        assert post(client, "/api/diary/words", bad).status_code == 400
    assert post(client, "/api/diary/words", {"own": [], "off": []}).json["off"] == []


# ---------------------------------------------------------------- 0.9.5: a page never waits for other sites
def _review_outside(c, key, label, day="2026-03-02"):
    from reviewarr.db import db
    with db() as d:
        d.execute("INSERT INTO reviews (owner, ref, level, label, imdb, plex_key, title, body, rating, created, updated, genres) VALUES ('owner',?,'movie',?,'',?,'T','Good words',7,?,?,'')",
                  (key, label, key, day + "T12:00:00+00:00", day + "T12:00:00+00:00"))
        d.commit()


def test_a_review_of_a_title_outside_the_library_asks_nobody(client, monkeypatch):
    from reviewarr import diary
    monkeypatch.setattr(diary, "external_item", lambda key: pytest.fail("asked " + key))
    for n in range(12):
        _review_outside(client, "tmdb:movie:%d" % (900 + n), "Far film %d (2001)" % n)
    _review_outside(client, "mal:77", "Far anime")
    cards = [p for p in _day(client, "2026-03-02")["pieces"] if p["k"] == "card"]
    assert len(cards) == diary.MAX_REVIEWED
    assert all(p["key"].startswith(("tmdb:movie:9", "mal:77")) and p["title"].startswith("Far ") and p["text"] == "Good words" for p in cards)


def test_a_title_that_arrived_in_the_library_is_known_without_asking(client, monkeypatch):
    from reviewarr import diary
    from reviewarr.library import lib
    monkeypatch.setitem(lib["items"]["101"], "tmdb", "693134")
    monkeypatch.setattr(diary, "external_item", lambda key: pytest.fail("asked " + key))
    _plays(("101", _at(2026, 3, 1)))
    _review_outside(client, "tmdb:movie:693134", "Dune")
    card = next(p for p in _day(client, "2026-03-02")["pieces"] if p["k"] == "card")
    assert card["key"] == "101" and card["seen"] == "2026-03-01"


def test_a_slow_site_costs_a_page_a_few_seconds_at_most(client, monkeypatch):
    import threading
    import time
    from reviewarr import diary
    go, asked = threading.Event(), []

    def slow(key):
        asked.append(key)
        go.wait(20)
        return {"key": key, "level": "movie", "title": "Far", "label": "Far", "external": True, "poster_path": "/p.jpg"}
    monkeypatch.setattr(diary, "external_item", slow)
    monkeypatch.setattr(diary, "PATIENCE", .3)
    diary._asked.clear()
    items = [{"k": "cover", "v": "polaroid", "x": 1, "y": 1, "r": 0, "z": 1, "ww": 99, "key": "tmdb:movie:%d" % n, "id": "c:%d" % n, "title": "Far"} for n in range(4)]
    assert post(client, "/api/diary/page", {"day": "2026-03-02", "page": _page(items=items)}).json["ok"]
    try:
        t = time.time()
        assert [i["img"] for i in _day(client, "2026-03-02")["page"]["items"]] == [""] * 4 and time.time() - t < 3
        go.set()
        diary.wait([f for _t, f in diary._asked.values()], timeout=10)
        assert all("/p.jpg" in i["img"] for i in _day(client, "2026-03-02")["page"]["items"]) and len(asked) == 4   # asked once each
    finally:
        go.set()
        diary._asked.clear()


def test_the_diary_is_prepared_in_the_background():
    import os
    d = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "static")
    js = {n: open(os.path.join(d, n + ".js"), encoding="utf-8").read() for n in ("app", "signin", "diary", "diarybook", "diarypage")}
    assert (js["app"] + js["signin"]).count("diaryAhead()") == 2 and "await DY.prepare()" in js["diary"] and "DY.prepare = async" in js["diarybook"]
    assert "async function flush() {\n  await null;" in js["diarypage"].replace("\r\n", "\n")


def test_the_page_can_be_enlarged_with_two_fingers():
    """0.9.5: diaryzoom.js, loaded before the book that uses it; every way of changing page starts from the whole page."""
    import os
    d = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "static")
    js = {n: open(os.path.join(d, n + ".js"), encoding="utf-8").read() for n in ("diary", "diarybook", "diaryzoom", "phoneback")}
    assert js["diary"].index('"diaryzoom"') < js["diary"].index('"diarybook"')
    assert js["diarybook"].count("DY.zoom.off()") == 2 and "busy || DY.arr" in js["diarybook"]   # redraw and flip; never in Arrange
    assert js["diaryzoom"].count("{ passive: false }") == 2 and ".dystage.dyzoom" in js["phoneback"]
