"""0.9.8, security: the smaller points. Saves at the same moment, waits for other sites, ceilings, cookies, the first admin,
Silo, Library care."""
import ipaddress
import json
import os
import re
import time
from contextlib import closing
from datetime import datetime, timezone

import pytest

import app as appmod
from conftest import OWNER, OWNER_PW, ROOT, post
from reviewarr import (ai, aikeys, arr, auth, backups, care, comments, discover, feeds, images, logs, mal, manual, medialinks, netguard, notify,
                       omdb, playlog, reqlists, reqs, room, secretbox, settings, silo, siloserver, tmdb, util)
from reviewarr.db import change_prefs, db, get_prefs
from test_v0818_import import _guest
from test_v089_care import _request, world  # noqa: F401  (a fixture)
from test_v097_shared import _save

SRC = os.path.join(ROOT, "src")


def _read(*p):
    with open(os.path.join(SRC, *p), encoding="utf-8") as f:
        return f.read()


@pytest.fixture(autouse=True)
def _clean():
    def reset():
        netguard._lane.update(all=0, who={})
        netguard._pics.update(all=0, who={})
        netguard._own.update(at=0.0, name="", nets=[], ips=set())
        netguard.set_ticket(None)
        room._words.clear()
        care._asked_at.clear()
        medialinks._silo.clear()
        with closing(playlog.hdb()) as c:
            c.execute(playlog.LIVE_DDL)
            c.execute("DELETE FROM plays")
            c.commit()
    reset()
    yield
    reset()


# ---------------------------------------------------------------- preferences
def test_two_saves_at_the_same_moment_both_count(client):
    """The second save starts while the first is between its reading and its writing."""
    import threading
    started, go = threading.Event(), threading.Event()

    def slow(p):
        started.set()
        go.wait(0.5)
        p["a"] = 1
    t = threading.Thread(target=change_prefs, args=(OWNER, slow))
    t.start()
    started.wait(5)
    change_prefs(OWNER, lambda p: p.update(b=2))
    go.set()
    t.join(10)
    p = get_prefs(OWNER)
    assert p["a"] == 1 and p["b"] == 2


def test_nothing_writes_all_the_preferences_at_once():
    for name in os.listdir(os.path.join(SRC, "reviewarr")):
        if name.endswith(".py") and name != "db.py":
            assert "set_prefs(" not in _read("reviewarr", name), name


# ---------------------------------------------------------------- waiting for other sites
def _full(pictures=False, who="x"):
    (netguard._pics if pictures else netguard._lane).update(all=99, who={who: 99})


def test_a_page_that_needs_another_site_is_refused_when_every_place_is_taken(client, monkeypatch):
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(netguard, "vetted", lambda *a, **k: pytest.fail("it went out"))
    _full()
    r = client.get("/api/item?key=tmdb:movie:987654")
    assert r.status_code == 429 and r.headers["Retry-After"] == "1" and r.json["msg"] == auth.BUSY_MSG
    assert client.get("/api/auth/status").status_code == 200              # what is here answers all the same


def test_busy_is_never_taken_for_a_site_that_did_not_answer():
    assert not issubclass(netguard.Busy, Exception)
    _full()
    netguard.set_ticket(netguard.Ticket(lambda: "u"))
    with pytest.raises(netguard.Busy):
        try:
            netguard.open_url("https://example.com/")
        except Exception:  # noqa: BLE001
            pytest.fail("swallowed")


def test_one_request_takes_one_place_and_gives_it_back():
    netguard.set_ticket(netguard.Ticket(lambda: "u"))
    netguard.waits()
    netguard.waits()
    assert netguard._lane == {"all": 1, "who": {"u": 1}}
    netguard.set_ticket(None)
    assert netguard._lane == {"all": 0, "who": {}}


def test_pictures_have_places_of_their_own(client):
    for path, pic in (("/api/tmdb-img", True), ("/api/img/101", True), ("/api/headlines/img", True), ("/api/item", False), ("/api/img", False)):
        assert bool(appmod.PICTURES.fullmatch(path)) is pic, path
    _full()
    netguard.set_ticket(netguard.Ticket(lambda: "u", pictures=True))
    netguard.waits()
    assert netguard._pics["all"] == 1 and netguard.LANE_MAX + netguard.PICS_MAX < 12


def test_a_picture_never_waits_in_line_in_a_web_request():
    _full(pictures=True)
    netguard.set_ticket(netguard.Ticket(lambda: "u", pictures=True))
    t = time.monotonic()
    with pytest.raises(netguard.Busy):
        with images._slot():
            pass
    assert time.monotonic() - t < 1


def test_what_changes_something_is_refused_before_it_starts(client):
    _full()
    posts = [r for r in appmod.app.url_map.iter_rules() if "POST" in r.methods and r.rule.startswith(("/api/me/media/", "/api/requests"))]
    seen = [r.rule for r in posts if "<" not in r.rule and post(client, r.rule, {}).status_code == 429]
    assert "/api/requests" in seen and "/api/me/media/jellyfin" in seen


def test_the_review_is_saved_also_when_the_servers_must_wait(client):
    _full()
    r = _save(client, push_rating=True, rating=8)
    assert r.json["ok"] and r.json["review"]["rating"] == 8


def test_a_refused_picture_is_asked_again():
    page = _read("static", "index.html")
    assert page.index("imgretry.js") < page.index("app.js")
    assert "429" in _read("static", "imgretry.js") and "Retry-After" in _read("static", "app.js")


# ---------------------------------------------------------------- lists by country, lists kept in memory
def test_the_countries_are_the_ones_of_the_page(client):
    js = re.search(r"const COUNTRIES = (\{.*?\}|\[.*?\]);", _read("static", "app.js"), re.S).group(1)
    assert set(re.findall(r"\b([A-Z]{2})\b", js)) == set(tmdb.COUNTRIES)
    assert post(client, "/api/me/prefs", {"regions": {"cinema": "ZZ"}}).status_code == 400


def test_lists_in_theaters_and_rows_have_a_ceiling(client, monkeypatch):
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(tmdb, "_build_theaters", lambda region: None)
    monkeypatch.setattr(tmdb, "_theaters", {})
    for r in sorted(tmdb.COUNTRIES):
        tmdb.theaters(r)
        tmdb._theaters[r].update(building=False, at=time.time())
    tmdb.theaters("ZZ")
    assert len(tmdb._theaters) <= tmdb.THEATERS_KEPT + 1 and "ZZ" not in tmdb._theaters
    assert discover.MAX_ROWS == 300


def test_the_anime_pages_kept_have_a_ceiling(monkeypatch):
    monkeypatch.setattr(mal, "matches", lambda: {"5": {"mal": 1}})
    monkeypatch.setattr(mal, "franchises", lambda: {"by_id": {"2": 1}})
    data = {str(n): {"at": n, "d": {}} for n in range(1, mal.MAX_OUTSIDE + 12)}
    mal._trim(data)
    assert "1" in data and "2" in data and "3" not in data and str(mal.MAX_OUTSIDE + 11) in data and len(data) <= mal.MAX_OUTSIDE


# ---------------------------------------------------------------- feeds
def _items(feed, n):
    day = datetime.now(timezone.utc).date().isoformat()
    with db() as c:
        c.executemany("INSERT INTO feed_items (feed, guid, title, link, at, summary, seen, image) VALUES (?,?,?,?,?,'','','')",
                      [(feed, "%s-%d" % (feed, i), "Dune %d" % i, "https://x.example/%d" % i, "%sT%02d:%02d:00+00:00" % (day, i // 60 % 24, i % 60)) for i in range(n)])
        c.commit()


def test_a_feed_keeps_a_number_of_headlines_and_goes_with_its_last_reader(client, monkeypatch):
    monkeypatch.setattr(feeds, "MAX_KEPT", 5)
    url = "https://gone.example/rss"
    _items(feeds.fid(url), 9)
    feeds.store(url, [])
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM feed_items WHERE feed = ?", (feeds.fid(url),)).fetchone()[0] == 5
    feeds._sweep()
    with db() as c:
        assert not c.execute("SELECT 1 FROM feed_items WHERE feed = ?", (feeds.fid(url),)).fetchone()


def test_every_feed_has_its_turn(client, monkeypatch):
    urls = [f["url"] for f in feeds.DEFAULT_FEEDS]
    monkeypatch.setitem(feeds._state, "feeds", {u: {"at": "2026-12-%02d" % (20 - n)} for n, u in enumerate(urls[:5])})
    order = [u for u in feeds._all_urls() if u in urls[:5]]
    assert order == sorted(order, key=lambda u: feeds._state["feeds"][u]["at"])


def test_a_new_feed_alone_is_read_at_once(client, monkeypatch):
    read = []
    monkeypatch.setattr(feeds, "_read_feed", lambda url, local: read.append(url) or 1)
    feeds._wanted.add("https://new.example/rss")
    feeds._soon()
    assert read == ["https://new.example/rss"] and not feeds._wanted


def test_a_feed_gives_so_many_notices_a_day(client, monkeypatch):
    feed = feeds.fid("https://a.example/rss")
    _items(feed, 3)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with db() as c:
        for i in range(3):
            c.execute("INSERT INTO notices (owner, at, kind, title, body, link, dkey, pending) VALUES (?, ?, 'headlines', 't', '', '', ?, '[]')",
                      (OWNER, now, "headline:%s-%d" % (feed, i)))
        c.commit()
    assert feeds._told(OWNER) == {feed: 3}
    monkeypatch.setattr(feeds, "MAX_ALERTS", 5)
    monkeypatch.setattr(notify, "follows", lambda who: [1])
    monkeypatch.setattr(notify, "rules", lambda who: {"headlines": {"on": True, "app": True}})
    monkeypatch.setattr(feeds, "headlines", lambda who, **k: [
        {"id": "%s-n%d" % (f, i), "feed": f, "at": now, "title": "t", "source": "s", "link": "", "about": [{"name": "Dune", "followed": True}]} for f in (feed, "other") for i in range(9)])
    feeds.alert_all()
    with db() as c:
        n = [c.execute("SELECT COUNT(*) FROM notices WHERE dkey LIKE ?", ("headline:%s-n%%" % f,)).fetchone()[0] for f in (feed, "other")]
    assert n == [2, 5]


# ---------------------------------------------------------------- notices and comments
def test_many_comments_leave_as_one_message_and_hold_back_nothing(client, monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "send", lambda url, title, body, *a, **k: sent.append(title) or (True, ""))
    monkeypatch.setattr(comments, "readable", lambda dkey: True)
    ch = 7
    monkeypatch.setattr(notify, "channels", lambda who, secret=False: [{"id": 7, "name": "n", "enabled": True, "url": "ntfys://x.example/t"}])
    with db() as c:
        for i in range(40):
            c.execute("INSERT INTO notices (owner, at, kind, title, body, link, dkey, pending) VALUES (?, 'x', 'comment', 'guest wrote', '', '#/shared/9/c', ?, ?)",
                      (OWNER, "comment:%d" % i, json.dumps([ch])))
        c.execute("INSERT INTO notices (owner, at, kind, title, body, link, dkey, pending) VALUES (?, 'x', 'request', 'A request', '', '', 'req-new:1', ?)", (OWNER, json.dumps([ch])))
        c.commit()
    notify.deliver(OWNER, datetime(2026, 12, 28, 12))
    assert sent == ["guest wrote (and 39 more)", "A request"]


def test_nobody_takes_every_place_under_a_review(client, monkeypatch):
    monkeypatch.setattr(comments, "MAX_BY_ONE", 2)
    g = _guest(client)
    sid = _save(client, shared=True, spoilers="no").json["review"]["sid"]
    codes = [post(g, "/api/shared/%s/comments" % sid, {"text": "n%d" % i}).status_code for i in range(3)]
    assert codes[:2] == [200, 200] and codes[2] in (400, 409)


# ---------------------------------------------------------------- the log
def test_a_word_chosen_by_a_user_is_not_blacked_out_for_everybody():
    util.register_own("Interstellar")
    assert "Interstellar" in util.redact("Interstellar was added")
    with util.masking(["Interstellar"]):
        assert "Interstellar" not in util.redact("Interstellar was added")
    key = "sk1234567890abcdefghijKL"
    util.register_own(key)
    assert key not in util.redact("sent " + key)


def test_a_save_that_changes_nothing_leaves_no_line(client):
    g = _guest(client)
    body = {"provider": "openai", "key": "sk-0123456789abcdefghij", "model": "m"}
    before = len(logs.query(q="Own AI settings saved"))                         # other tests' lines stay in the log
    assert post(g, "/api/me/ai/key", body).json["ok"]
    n = len(logs.query(q="Own AI settings saved")) - before
    for _ in range(3):
        post(g, "/api/me/ai/key", {"provider": "openai", "model": "m"})
    assert n == 1 and len(logs.query(q="Own AI settings saved")) == before + 1


# ---------------------------------------------------------------- the assistant
def test_no_other_key_takes_the_place_of_the_one_removed(client):
    g = _guest(client)
    post(g, "/api/me/ai/key", {"provider": "openai", "key": "sk-0123456789abcdefghij", "model": "m"})
    change_prefs("guest", lambda p: p.update(ai={"api": "own:openai"}))
    assert aikeys.remove("guest", "openai") and get_prefs("guest")["ai"]["api"] == "ask"
    assert not aikeys.remove("guest", "openai")
    assert post(g, "/api/review-draft", {"key": "101"}).status_code == 409


def test_a_draft_already_billed_is_counted(monkeypatch):
    sent, fail = [], [None]

    def post_(url, payload, headers, **kw):
        sent.append(json.dumps(payload))
        raise fail[0]
    monkeypatch.setattr(ai, "_post", post_)
    monkeypatch.setattr(ai, "_creds", lambda choice, owner: (choice, "k", "m", "", None))
    for err, answered in ((netguard.NetError("The answer is too large"), True), (ValueError("odd"), True), (TimeoutError("late"), False), (netguard.NetError("no such host"), False)):
        fail[0] = err
        with pytest.raises(RuntimeError) as e:
            ai.draft_via_api("openai", "write")
        assert isinstance(e.value, ai.NotAnswered) is not answered, err
    with pytest.raises(RuntimeError):
        ai.draft_via_api("gemini", "write")
    assert '"max_completion_tokens"' in sent[0] and '"maxOutputTokens"' in sent[-1]


@pytest.mark.parametrize("url", ["http://10.0.0.5:1234/v1?", "http://10.0.0.5:1234/v1#", "http://10.0.0.5:1234/v1?a=b"])
def test_an_ai_address_that_would_lose_its_end_is_refused(client, url):
    g = _guest(client)
    assert post(g, "/api/me/ai/key", {"provider": "compatible", "url": url, "model": "m"}).status_code == 400


# ---------------------------------------------------------------- ceilings
def test_words_have_a_ceiling_for_each_user(client, monkeypatch):
    monkeypatch.setattr(room, "MAX_WORDS", 10)
    assert _save(client, "Twelve letters and more.").status_code == 200       # nothing kept yet
    room._words.clear()
    r = _save(client, "One more.")
    assert r.status_code == 400 and r.json["msg"] == room.FULL


def test_titles_by_hand_have_a_ceiling(client, monkeypatch):
    monkeypatch.setattr(manual, "MAX_TITLES", 0)
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    assert manual.add(OWNER, "movie", 5, "") == (None, manual.FULL)


def test_pages_outside_the_library_take_a_part_of_the_day():
    s = room.Share(8)
    assert [s.take() for _ in range(3)] == [True, True, False]                 # one user: a quarter
    s.who.clear()
    assert [s.take() for _ in range(3)] == [True, True, False]
    s.who.clear()
    assert not s.take()                                                        # all together: half
    s.day = "2020-01-01"
    assert s.take()
    assert omdb._outside.a_day == omdb.DAY_CAP


def test_one_account_never_fills_the_log(client, monkeypatch):
    monkeypatch.setattr(logs, "KEEP", 20)
    logs.log("security", "Somebody else's line", user="calm")
    for i in range(30):
        logs.log("security", "noise %d" % i, user="loud")
    monkeypatch.setattr(logs, "_count", [500])
    logs.log("security", "one more", user="loud")
    assert logs.query(q="Somebody else's line") and len(logs.query(q="noise")) == 9


# ---------------------------------------------------------------- requests
ANIME = {"external": True, "level": "show", "key": "mal:50", "tmdb": "700", "title": "An anime", "year": "2020", "anime": True}


def _ids(monkeypatch):
    monkeypatch.setattr(mal, "load_ids", lambda download=False: {"mal2tvdb": {50: 9, 51: 9, 60: 8}, "imdb": {}})


def test_a_title_blocked_under_one_number_is_blocked_under_all(client, monkeypatch):
    _ids(monkeypatch)
    same = reqs.same_title(ANIME, "anime", 50, "sonarr", 9)
    assert same == {("anime", 50), ("anime", 51), ("show", 700)}
    with db() as c:
        c.execute("INSERT INTO discover_blocklist (kind, ext_id, title, added) VALUES ('anime', 51, 'x', 'x')")
        c.commit()
    assert reqs._blocked_any("show", 700, same) and not reqs._blocked_any("show", 701, {("show", 701)})


def test_an_anime_asked_from_its_tmdb_page_needs_the_anime_permission():
    item = {"level": "show"}
    assert reqs.permission_of(item, {("show", 700), ("anime", 50)}) == "anime"
    assert reqs.permission_of(item, {("show", 700)}) == "show" and reqs.permission_of({"level": "movie"}, set()) == "movie"


def test_me_too_never_tells_of_requests_one_may_not_see(client, monkeypatch):
    g = _guest(client)
    rid = int(_request(OWNER, 11, "")[1:])
    p = dict(reqs.perms("guest"), see_others=False)
    for bad, page in ((rid, ""), (rid, "tmdb:movie:12"), (99999, "tmdb:movie:11")):
        with pytest.raises(reqs.Refused) as e:
            reqs.may_vote("guest", bad, p, page)
        assert e.value.args[0] == "Request not found"
    reqs.may_vote("guest", rid, p, "tmdb:movie:11")
    monkeypatch.setattr(reqs, "perms", lambda *a, **k: p)
    r = post(g, "/api/requests/%d/vote" % rid, {"on": True, "key": "tmdb:movie:12"})
    assert r.status_code == 404 and r.json["msg"] == "Request not found"


# ---------------------------------------------------------------- the anime table
def test_a_row_of_the_table_that_is_wrong_breaks_no_other():
    d = mal._read_ids({"1": {"mal_id": 5, "tvdb_id": [1, 2], "tvdb_season": "x"}, "2": {"mal_id": 6, "tvdb_id": "77", "tvdb_season": 1}, "3": "x", "4": {"mal_id": "z"}})
    assert d["mal2tvdb"] == {6: 77}
    assert mal._read_ids([1, 2])["tvdb"] == {}


def test_an_error_of_our_own_never_says_not_found(client, monkeypatch):
    monkeypatch.setattr(mal, "_broken", set())
    monkeypatch.setattr(mal, "enabled", lambda: True)
    monkeypatch.setattr(mal, "load_ids", lambda download=True: {"tvdb": {}, "imdb": {}, "mal2al": {}, "mal2tvdb": {}, "mal2season": {}})
    monkeypatch.setattr(mal, "anime_items", lambda: [{"key": "zz1", "title": "A", "level": "show"}])
    monkeypatch.setattr(mal, "match_one", lambda i: int([]))
    saved = []
    monkeypatch.setattr(mal, "set_match", lambda *a: saved.append(a))
    assert mal.pending()
    mal.tick(budget=2, force=True)
    assert not saved and mal._broken == {"zz1"} and not mal.pending()


# ---------------------------------------------------------------- Library care
def test_a_large_delete_made_of_small_ones_asks_the_password(client, world):  # noqa: F811
    for n in range(12):
        world["status"][20 + n] = {"id": 20 + n, "size": 1, "has_file": True, "added": "", "seasons": {}}
    refs = [_request(OWNER, 20 + n, "") for n in range(12)]
    codes = []
    for ref in refs:
        r = post(client, "/api/care/delete", {"refs": [ref]})
        codes.append(r.status_code)
        if r.status_code == 403:
            assert r.json["guard"]
            break
    assert codes[-1] == 403 and 1 < len(codes) < 12
    left = refs[len(codes) - 1:]
    assert post(client, "/api/care/delete", {"refs": left[:1], "password": OWNER_PW}).json["ok"]
    assert post(client, "/api/care/delete", {"refs": left[1:2]}).json["ok"]      # asked again only after as many


def test_a_delete_is_written_down_before_it_happens(client, world, monkeypatch):  # noqa: F811
    ref = _request(OWNER, 11, "101", title="Dune: Part Two")
    monkeypatch.setattr(arr, "radarr_delete", lambda *a, **k: (_ for _ in ()).throw(OSError("cut")))
    r = post(client, "/api/care/delete", {"refs": [ref]})
    assert r.status_code == 502 and "nothing was deleted" not in r.json["msg"]
    assert logs.query(q="about to delete Dune")


def test_files_that_went_although_sonarr_was_late(monkeypatch):
    left = [{"id": 1, "seasonNumber": 1}, {"id": 2, "seasonNumber": 2}]
    monkeypatch.setattr(arr, "_get", lambda app, path, **k: [dict(f) for f in left] if path == "episodefile" else {"seasons": [{"seasonNumber": 1}]})

    def send(app, how, path, *a, **k):
        if how == "DELETE":
            if gone:
                left.pop(0)
            raise TimeoutError("late")
    monkeypatch.setattr(arr, "_send", send)
    gone = True
    arr.sonarr_delete(5, [1])
    gone = False
    with pytest.raises(TimeoutError):
        arr.sonarr_delete(5, [2])


def test_a_rule_about_a_deleted_user_is_turned_off(client):
    _guest(client)
    rules = care.settings()["rules"] + [{"id": 9, "name": "Theirs", "builtin": "", "days": 0, "state": "on", "after": 14,
                                         "spec": {"items": [{"p": "watched"}, {"join": "and", "items": [{"p": "asked_by", "v": "guest"}]}]}}]
    care._save(rules=rules)
    post(client, "/api/users/delete", {"username": "guest", "password": OWNER_PW})
    assert next(r for r in care.settings()["rules"] if r["id"] == 9)["state"] == "off"


def test_the_picture_of_a_channel_goes_with_its_user(client):
    _guest(client)
    os.makedirs(notify.ICON_DIR, exist_ok=True)
    with db() as c:
        mine, theirs = [c.execute("INSERT INTO channels (owner, kind, name, secret, created) VALUES (?, 'ntfy', 'n', 's', 'x')", (w,)).lastrowid for w in (OWNER, "guest")]
        c.commit()
    for n in (mine, theirs):
        with open(os.path.join(notify.ICON_DIR, "%d.png" % n), "wb") as f:
            f.write(b"x")
    post(client, "/api/users/delete", {"username": "guest", "password": OWNER_PW})
    assert notify.icon_file(mine)[0] and not notify.icon_file(theirs)[0]
    notify.clear_icon(mine)


# ---------------------------------------------------------------- cookies, the first admin
def _names(r):
    return {c.split("=")[0]: c for c in r.headers.getlist("Set-Cookie")}


def test_over_https_the_cookies_belong_to_this_address_only(client, monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXIES", "127.0.0.1")
    c = client.application.test_client()
    https = {"X-Forwarded-Proto": "https"}
    t = c.get("/api/auth/status", headers=https).json["csrf"]
    r = c.post("/api/auth/login", json={"username": OWNER, "password": OWNER_PW}, headers=dict(https, **{"X-CSRF-Token": t}))
    got = _names(r)
    assert r.json["ok"] and all(n.startswith("__Host-") for n in got) and len(got) >= 1
    assert all("Secure" in v and "Path=/" in v and "Domain" not in v for v in got.values())
    assert c.get("/api/auth/status", headers=https).json["user"] == OWNER
    planted = client.application.test_client()                                 # another app on the same host planted the plain name
    planted.set_cookie("reviewarr_sid", client.get_cookie("reviewarr_sid").value)
    assert planted.get("/api/auth/status").json["user"] == OWNER
    assert planted.get("/api/auth/status", headers=https).json["user"] is None


def test_a_proxy_not_named_locks_nobody_out(client):
    assert client.get("/api/auth/status", headers={"X-Forwarded-Proto": "https"}).json["user"] == OWNER


def test_two_containers_on_one_host_have_their_own_cookies(client, monkeypatch):
    import reviewarr
    monkeypatch.setattr(reviewarr, "CHANNEL", "develop")
    c = client.application.test_client()
    assert set(_names(c.get("/api/auth/status"))) == {"reviewarr_sid_develop"}


@pytest.mark.parametrize("host,home", [("evil.example.com", False), ("evil.example.com:8099", False), ("192.168.1.10:8099", True), ("[fd00::1]:8099", True),
                                       ("tower:8099", True), ("tower.local:8099", True), ("localhost", True), ("tower.local.evil.com", False)])
def test_the_first_admin_without_a_code_only_at_home(anon, host, home):
    c = anon.application.test_client()
    url = "http://" + host
    s = c.get("/api/auth/status", base_url=url).json
    assert s["setup_open"] is home and s["code_only"] is not home
    r = c.post("/api/users", base_url=url, json={"username": OWNER, "password": OWNER_PW}, headers={"X-CSRF-Token": s["csrf"]})
    assert (r.status_code == 200) is home
    if not home:
        assert r.status_code == 403 and r.json["setup_closed"] and not auth.user_count()
        r = c.post("/api/users", base_url=url, json={"username": OWNER, "password": OWNER_PW, "setup_code": auth.setup_code()}, headers={"X-CSRF-Token": s["csrf"]})
        assert r.json["first"]


def test_a_name_the_container_was_told_is_home(anon, monkeypatch):
    monkeypatch.setenv("ALLOWED_HOSTS", "films.example.com")
    c = anon.application.test_client()
    assert c.get("/api/auth/status", base_url="http://films.example.com").json["setup_open"]


# ---------------------------------------------------------------- backups
def test_a_backup_too_big_to_restore_is_not_made_in_silence(client, monkeypatch):
    monkeypatch.setattr(backups, "IMPORT_MAX", 10)
    r = post(client, "/api/backups/export", {"password": OWNER_PW})
    assert r.status_code == 400 and "data folder" in r.json["msg"]


def test_only_an_admin_sends_a_large_backup(client):
    g = _guest(client)
    big = {"CONTENT_LENGTH": str(30 * 1024 * 1024)}
    assert g.post("/api/backups/import", headers={"X-CSRF-Token": g.csrf}, environ_overrides=big, data=b"x").status_code in (403, 413)


# ---------------------------------------------------------------- the addresses of the house
def test_an_address_of_this_house_is_not_the_internet(client, monkeypatch):
    settings.update_section("share", address="https://films.example.com")
    where = {"films.example.com": "8.8.4.4", "a.example": "8.8.4.4", "b.example": "2a01:e0a:1:2::9", "c.example": "8.8.8.8"}
    monkeypatch.setattr(netguard, "_addresses", lambda h: [(2, ipaddress.ip_address(where[h]))])
    monkeypatch.setattr(netguard, "_own_networks", lambda: [ipaddress.ip_network("2a01:e0a:1:2::/64")])
    for host in ("a.example", "b.example"):
        with pytest.raises(netguard.NetError):
            netguard.vetted(host, 443)
        assert netguard.vetted(host, 443, {(host, 443)})                       # chosen by an admin
    assert netguard.vetted("c.example", 443)
    netguard._own["at"] = 0.0
    where.update({"films.example.com": "104.21.5.5", "a.example": "104.21.5.5"})   # behind Cloudflare: not the house
    assert netguard.vetted("a.example", 443)


# ---------------------------------------------------------------- lists and Silo
@pytest.mark.parametrize("ref", ["../lists", "a/..", "./x", "https://mdblist.com/lists/../x"])
def test_a_list_name_made_of_dots_is_refused(ref):
    assert not reqlists.parse_ref("mdblist", ref)


PIN = {"id": "p2", "name": "Private", "primary": False, "pin": True}
OPEN = {"id": "p1", "name": "Main", "primary": True, "pin": False}


def _sign_in(monkeypatch, profiles, bound="", key="sa_K"):
    out = []
    srv = silo.SERVER
    monkeypatch.setattr(srv, "configured", lambda: True)
    monkeypatch.setattr(srv, "profiles", lambda account: [dict(p) for p in profiles])
    monkeypatch.setattr(srv, "logout", lambda token, device: out.append(token))
    monkeypatch.setattr(srv, "rating_scope", lambda *a, **k: False)
    monkeypatch.setattr(srv, "device_poll", lambda *a: ("approved", {"user_id": "11", "name": "guest", "admin": False, "token": "T", "profile_id": bound,
                                                                    "profile_token": "PT" if bound else ""}))

    def personal(*a, **k):
        if not key:
            raise RuntimeError("off")
        return key
    monkeypatch.setattr(srv, "personal_key", personal)
    monkeypatch.setattr(medialinks, "read_soon", lambda *a: None)
    monkeypatch.setattr(medialinks, "same_session", lambda p: True)
    medialinks._silo["guest"] = {"code": "c", "secret": "s", "until": time.time() + 99, "sid": "", "interval": 5, "at": siloserver.here()}
    return out


def test_a_silo_profile_with_a_pin_only_from_inside_it(client, monkeypatch):
    _guest(client)
    _sign_in(monkeypatch, [OPEN, PIN, dict(OPEN, id="p3", primary=False)])
    kind, profs = medialinks.check_silo("guest")
    assert kind == "choose" and [p["id"] for p in profs] == ["p1", "p3"]
    with pytest.raises(medialinks.LinkError):
        medialinks.choose_silo("guest", "p2")
    out = _sign_in(monkeypatch, [PIN])
    with pytest.raises(medialinks.LinkError, match="PIN"):
        medialinks.check_silo("guest")
    assert out == ["T"] and not medialinks._silo
    _sign_in(monkeypatch, [OPEN, PIN], bound="p2", key="")
    with pytest.raises(medialinks.LinkError, match="PIN"):                    # no key of its own: never read with the admin's
        medialinks.check_silo("guest")
    assert not medialinks.links_of("guest")
    _sign_in(monkeypatch, [OPEN, PIN], bound="p2")
    assert medialinks.check_silo("guest")[0] == "linked"


def _link(who="guest", account="11/p1", at="2026-01-01T00:00:00+00:00", secret="profile:p1"):
    secretbox.set_secret(medialinks._secret(who, "silo"), secret)
    with db() as c:
        c.execute("INSERT INTO media_links (owner, server, account, account_id, server_name, owned, linked) VALUES (?, 'silo', 'g', ?, 'Silo', 0, ?)", (who, account, at))
        c.commit()


def test_a_pin_set_later_stops_the_reading(client, monkeypatch):
    _guest(client)
    _sign_in(monkeypatch, [dict(PIN, id="p1")])
    monkeypatch.setattr(silo.SERVER, "watched", lambda *a: pytest.fail("read with the admin's key"))
    _link()
    ok, msg = medialinks.read("guest", "silo", force=True)
    assert not ok and "PIN" in msg


def test_long_account_ids_are_kept_whole(client, monkeypatch):
    _guest(client)
    _sign_in(monkeypatch, [])
    long = "11/" + "p" * 90
    medialinks._store_link("guest", "silo", "sa_K", "g", long, "Silo", False)
    assert medialinks.links_of("guest")[0]["account_id"] == long
    assert medialinks.taken_by("silo", long, OWNER) == "guest"


def _play(uid="silo:11/p1", rid=77):
    with closing(playlog.hdb()) as c:
        c.execute("INSERT INTO plays (row_id, user_id, source, title, started, imported, server) VALUES (?, ?, 'builtin', 'x', 5, '', 'silo')", (rid, uid))
        c.commit()


def _plays():
    with closing(playlog.hdb()) as c:
        return [r[0] for r in c.execute("SELECT user_id FROM plays")]


def _silo_url(client, url, **kw):
    return post(client, "/api/settings/integrations", dict({"values": {"silo_url": url}, "password": OWNER_PW}, **kw))


def test_another_silo_server_gives_nobody_the_history_of_somebody_else(client, monkeypatch):
    _guest(client)
    out = _sign_in(monkeypatch, [])
    assert _silo_url(client, "http://192.168.1.5:9000").json["ok"]
    _link()
    _play()
    r = _silo_url(client, "http://192.168.1.6:9000")
    assert r.status_code == 409 and r.json["need"] == "silo_same" and settings.load_settings()["integrations"]["silo_url"].endswith("5:9000")
    assert _silo_url(client, "http://192.168.1.6:9000", silo_same=True).json["ok"]    # it only moved
    assert medialinks.links_of("guest") and _plays() == ["silo:11/p1"]
    assert _silo_url(client, "").json["ok"]                                           # emptied and written again: still a change
    assert _silo_url(client, "http://192.168.1.7:9000").status_code == 409
    assert _silo_url(client, "http://192.168.1.7:9000", silo_same=False).json["ok"]
    assert not medialinks.links_of("guest") and out == []                             # the old key goes to nobody
    assert len(_plays()) == 1 and _plays()[0].startswith(siloserver.OLD)
    _link(at="2026-01-01T00:00:00+00:00")                                             # a database of before comes back
    siloserver.after_restore()
    assert not medialinks.links_of("guest")


def test_a_users_silo_change_needs_an_admin(client):
    g = _guest(client)
    assert _silo_url(g, "http://192.168.1.6:9000", silo_same=False).status_code == 403
    a = client.application.test_client()
    a.csrf = a.get("/api/auth/status").json["csrf"]
    assert _silo_url(a, "http://192.168.1.6:9000", silo_same=False).status_code == 401


def test_a_full_backup_of_another_silo_sets_the_plays_aside(client):
    settings.update_section("integrations", silo_url="http://192.168.1.5:9000")
    _play()
    was = siloserver._before()
    settings.update_section("integrations", silo_url="http://192.168.1.9:9000")
    siloserver.restored(was)
    assert _plays()[0].startswith(siloserver.OLD) and not siloserver.must_ask("http://192.168.1.9:9000")


# ---------------------------------------------------------------- the sign-in box
def test_the_sign_in_box_keeps_nothing_of_who_was_there():
    js = _read("static", "signin.js")
    box = js[js.index("function showLogin("):js.index('getElementById("loginform")')]
    assert 'user: "", role: ""' in box and 'page.innerHTML = ""' in box
    assert box.index('user: "", role: ""') < box.index("return;", box.index("restart &&")) < box.index('$("l-pass").value = ""')
