"""0.9.8, security: one user can not slow the app for the others. Places for outgoing waits, ceilings on files, numbers
and texts, nothing locked while another service answers."""
import inspect
import io
import json
import re
import sqlite3
import struct
import threading
import time
import zipfile
from contextlib import closing
from datetime import date

import pytest

import app as appmod
from conftest import OWNER, post
from reviewarr import (arr, auth, external, extras, feeds, importer, invites, jellyfin, mal, medialinks, netguard, omdb, playlog, plex,
                       ratesync, room, silo, tautulli, tmdb, tracearr, trailers, util)
from reviewarr.settings import load_settings, update_section
from test_v0818_import import IT, _guest, _send
from test_v097_shared import _ref, _save


@pytest.fixture(autouse=True)
def _clean():
    def reset():
        netguard._lane.update(all=0, who={})
        netguard._pics.update(all=0, who={})
        netguard.set_ticket(None)
        auth._uses.clear()
        room._words.clear()
        external._al_seen.clear()
    reset()
    yield
    reset()


def _full():
    netguard._lane.update(all=99, who={"x": 99})


# ---------------------------------------------------------------- places
@pytest.mark.parametrize("ask, lock", [
    (lambda: mal._get("https://api.jikan.moe/v4/anime/1"), lambda: mal._net), (lambda: mal.anilist("q"), lambda: mal._al["lock"]),
    (lambda: mal._by_anilist("A title", 2020, "tv"), lambda: mal._al["lock"]), (lambda: mal.aired(987651), lambda: mal._al["lock"]),
    (lambda: trailers._anilist(1), lambda: mal._al["lock"]), (lambda: extras._sparql("q"), lambda: extras._wd_lock),
    (lambda: silo._pace(), lambda: silo._pace_lock)])
def test_the_place_is_taken_before_standing_in_line(ask, lock):
    """The line is held by another request: who comes after is refused at once instead of waiting with a thread."""
    out = []

    def run():
        netguard.set_ticket(netguard.Ticket(lambda: "u"))
        try:
            ask()
        except netguard.Busy:
            out.append("refused")
        finally:
            netguard.set_ticket(None)
    _full()
    with lock():
        t = threading.Thread(target=run, daemon=True)
        t.start()
        t.join(3)
        assert out == ["refused"]


def test_a_group_of_movies_and_the_calendar_take_a_place(monkeypatch):
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(tmdb, "tmdb_get", lambda *a, **k: pytest.fail("it went out"))
    _full()
    netguard.set_ticket(netguard.Ticket(lambda: "u"))
    with pytest.raises(netguard.Busy):
        tmdb.prefetch([987001, 987002])
    monkeypatch.setattr(arr, "configured", lambda app: app == "sonarr")
    monkeypatch.setattr(arr, "_ask", lambda *a: [])
    with pytest.raises(netguard.Busy):
        arr.events(date(2031, 1, 5), date(2031, 1, 6))
    netguard._lane.update(all=0, who={})
    assert arr.events(date(2031, 1, 5), date(2031, 1, 6)) == []
    netguard.set_ticket(None)
    _full()
    netguard.set_ticket(netguard.Ticket(lambda: "u"))
    assert arr.events(date(2031, 1, 5), date(2031, 1, 6)) == []             # already there: nobody is asked


def test_every_route_that_changes_something_waits_in_a_place_or_is_known_not_to_wait(client):
    with open(__file__.replace("test_v098_waits.py", "routes_without_a_wait.txt"), encoding="utf-8") as f:
        known = {x.strip() for x in f if x.strip() and not x.startswith("#")}
    rules = {r.rule: r for r in appmod.app.url_map.iter_rules() if r.methods & {"POST", "PUT", "DELETE", "PATCH"}}
    assert known <= set(rules), known - set(rules)
    _full()
    for rule, r in rules.items():
        if rule not in known:
            path = re.sub(r"<any\((\w+)[^>]*>", r"\1", rule)
            path = re.sub(r"<[^>]+>", "1", path)
            assert post(client, path, {}).status_code == 429, rule


# ---------------------------------------------------------------- titles from outside the library
@pytest.fixture
def movies(monkeypatch):
    asked = []

    def info(tid):
        ck = "movie:%s" % tid
        hit = tmdb._meta_get(ck, 86400)
        if hit:
            return hit["info"]
        netguard.waits()
        asked.append(int(tid))
        d = {"title": "Movie %s" % tid, "year": 2020, "imdb": ""}
        tmdb._meta_put(ck, {"info": d})
        return d
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(tmdb, "movie_info", info)
    yield asked
    for k in [k for k in tmdb._meta_load() if k.startswith("movie:9870")]:
        tmdb._meta_load().pop(k)


def _old(tid):
    with tmdb._meta_lock:
        d = json.loads(tmdb._meta_load()["movie:%s" % tid])
        tmdb._meta_load()["movie:%s" % tid] = json.dumps(dict(d, at=time.time() - 5 * 86400))


@pytest.mark.parametrize("call", [lambda c, k: c.get("/api/item?key=" + k), lambda c, k: c.get("/api/item?ref=" + k),
                                  lambda c, k: post(c, "/api/notes", {"key": k, "ref": k, "text": "x"}), lambda c, k: post(c, "/api/drafts", {"key": k, "ref": k, "body": "x"}),
                                  lambda c, k: post(c, "/api/tags", {"ref": k, "tags": ["a"]}), lambda c, k: post(c, "/api/review-prompt", {"key": k})])
def test_every_way_to_a_title_outside_has_the_same_limit(client, movies, call):
    auth._uses[("item-ext", OWNER.lower())] = [time.time()] * 60
    r = call(client, "tmdb:movie:987010")
    assert r.status_code == 429 and "wait a minute" in r.json["msg"] and "Retry-After" not in r.headers and not movies
    auth._uses.clear()
    assert client.get("/api/item?key=tmdb:movie:987010").json["found"]
    auth._uses[("item-ext", OWNER.lower())] = [time.time()] * 60
    assert call(client, "tmdb:movie:987010").status_code == 200             # read a moment ago: it costs nothing


def test_who_is_writing_is_never_stopped_by_an_old_copy(client, movies):
    client.get("/api/item?key=tmdb:movie:987020")
    _old(987020)
    _full()
    r = post(client, "/api/drafts", {"key": "tmdb:movie:987020", "ref": "tmdb:movie:987020", "body": "Kept"})
    assert r.status_code == 200 and movies == [987020]
    r = post(client, "/api/drafts", {"key": "tmdb:movie:987021", "ref": "tmdb:movie:987021", "body": "New"})
    assert r.status_code == 429                                             # a title never read, and no place to ask


def test_a_list_never_asks_for_its_titles_one_after_the_other(client, movies, monkeypatch):
    from reviewarr import diary
    later = []
    monkeypatch.setattr(diary, "_ask", later.append)
    for n in range(987030, 987033):
        key = "tmdb:movie:%d" % n
        assert client.get("/api/item?key=" + key).json["found"]
        assert post(client, "/api/reviews", {"ref": key, "key": key, "title": "T%d" % n, "body": "Words %d" % n, "rating": 7}).json["ok"]
    with tmdb._meta_lock:
        tmdb._meta_load().pop("movie:987030")
    _old(987031)
    del movies[:]
    rows = {r["ref"]: r for r in client.get("/api/reviews").json["reviews"]}
    assert not movies and later == ["tmdb:movie:987030"]
    assert rows["tmdb:movie:987031"]["key"] == "tmdb:movie:987031" and rows["tmdb:movie:987030"]["label"] == "Movie 987030 (2020)"
    assert client.get("/api/home").status_code == 200 and client.get("/api/search?q=words").status_code == 200 and not movies


def test_what_is_kept_never_marks_a_title_as_unknown(monkeypatch):
    """Not asked is not "it does not exist": nothing is remembered as missing."""
    monkeypatch.setattr(mal, "enabled", lambda: True)
    monkeypatch.setitem(mal.state, "error", "")   # another test may have left one
    with netguard.kept_only():
        with pytest.raises(netguard.Busy):
            external.item("mal:987654")
    assert 987654 not in external._al_seen and not mal.state["error"]


def test_filmographies_and_lists_have_a_limit_for_each_user(client, monkeypatch):
    g = _guest(client)
    monkeypatch.setattr(extras, "person_full", lambda n: None)
    auth._uses[("tmdb-look", "guest")] = [time.time()] * 120
    assert g.get("/api/person/filmography?name=x").status_code == 429
    auth._uses[("dsc-list", "guest")] = [time.time()] * 240
    assert g.get("/api/discover/list?kind=movie&src=popular").status_code == 429
    assert g.get("/api/discover/more?what=collections").status_code == 429


# ---------------------------------------------------------------- pages and bodies
def test_a_page_says_only_encodings_of_web_pages(client, monkeypatch):
    said = []

    class Raw(bytes):
        def decode(self, cs="utf-8", errors="strict"):
            said.append(cs)
            return bytes(self).decode("utf-8" if cs == "punycode" else cs, errors)

    class Page:
        def __init__(self, cs):
            from email.message import Message
            self.headers = Message()
            self.headers["Content-Type"] = "text/html; charset=" + cs

        def read(self, n):
            return Raw(b"<article><p>" + "Città e parole. ".encode() * 20 + b"</p></article>")

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(feeds, "item", lambda g, f: {"title": "T", "link": "https://example.com/a", "at": "", "summary": "", "image": "", "feed": "https://example.com/f"})
    monkeypatch.setattr(feeds, "_local_host", lambda f: None)
    for cs in ("punycode", "unicode_escape", "utf-7", "idna", "Shift_JIS", "UTF-8", "windows-1252"):
        monkeypatch.setattr(feeds.netguard, "open_url", lambda *a, **k: Page(cs))
        feeds._read_cache.clear()
        assert feeds.read("g", "f")["blocks"], cs
    assert said == ["utf-8"] * 4 + ["shift-jis", "utf-8", "windows-1252"]


def test_closing_tags_count_too():
    p = feeds._Article()
    with pytest.raises(feeds._Enough):
        p.feed("<div>" * 150 + "</p>" * (feeds._Article.MAX_TAGS + 10))


@pytest.mark.parametrize("path", ["/", "/static/app.js", "/nothing/here"])
def test_outside_the_api_a_body_is_refused_without_reading_it(anon, monkeypatch, path):
    monkeypatch.setattr(appmod.intake, "big_body", lambda *a: pytest.fail("it was read"))
    assert anon.open(path, method="POST", data=b"x" * 300000).status_code == 413
    assert anon.open(path, method="GET", data=b"x").status_code == 413
    r = anon.open(path, method="POST", input_stream=io.BytesIO(b"x" * 300000), headers={"Transfer-Encoding": "chunked"})
    assert r.status_code == 413
    assert anon.get("/").status_code == 200


# ---------------------------------------------------------------- files
def test_a_very_wide_ratings_file_is_refused(client):
    wide = "Const,Your Rating," + ",".join("c%d" % n for n in range(500)) + "\ntt1234567,8\n"
    assert ratesync.check(wide.encode())[1] == "Too many columns (at most 100)"
    assert ratesync.parse(io.StringIO(wide), "imdb") == []                   # one kept from before
    ok = "Const,Your Rating,Title,Year,Extra\n\ntt1234567,8,A title,2020,x\ntt1234568,9\n"
    rows = ratesync.parse(io.StringIO(ok), "imdb")
    assert [(r["imdb"], r["imdb_rating"]) for r in rows] == [("tt1234567", 8), ("tt1234568", 9)]


def test_the_first_sentence_is_looked_for_at_the_beginning_only():
    f = importer.first_sentence
    assert f("Great film. The rest of it.") == ("Great film", "The rest of it.") and f("  A title\n\nThen the text") == ("A title", "Then the text")
    assert f("Only one sentence.") is None and f("Wait... what a film") == ("Wait", "what a film")
    long = "ab" + "." * 49000 + " end"
    t = time.perf_counter()
    for _ in range(300):
        assert f(long) is None
    assert time.perf_counter() - t < 1
    assert f("Good. " + "x" * 40000) == ("Good", "x" * 40000)


def test_the_counts_of_a_file_are_made_once(client, monkeypatch):
    n = []
    real = importer.counts
    monkeypatch.setattr(importer, "counts", lambda recs: n.append(1) or real(recs))
    assert _send(client, IT, "my.csv").json["ok"]
    for _ in range(3):
        importer.describe(OWNER)
    assert len(n) == 1


def test_a_zip_with_too_many_files_is_refused_before_its_list_is_read(monkeypatch):
    made = []
    real = zipfile.ZipInfo.__init__
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n in range(6000):
            z.writestr("f%05d.txt" % n, b"")
    monkeypatch.setattr(zipfile.ZipInfo, "__init__", lambda self, *a, **k: made.append(1) or real(self, *a, **k))
    with pytest.raises(importer.Refused, match="too many files"):
        importer._zip(buf.getvalue())
    assert not made


def test_a_file_with_too_much_in_it_is_refused(client, monkeypatch):
    monkeypatch.setattr(importer, "MAX_CELLS", 10)
    r = _send(client, IT, "my.csv")
    assert r.status_code == 400 and "too much" in r.json["msg"]


def test_the_files_waiting_have_a_ceiling_together(client, monkeypatch):
    importer._pending.clear()
    for n in range(3):
        importer.read("u%d" % n, IT.encode(), "a.csv")
    assert set(importer._pending) == {"u0", "u1", "u2"}
    monkeypatch.setattr(importer, "KEPT_ALL", len(IT.encode()) * 2 + 10)
    importer.read("u3", IT.encode(), "a.csv")
    assert set(importer._pending) == {"u2", "u3"}
    importer._pending.clear()


def test_a_sticker_has_the_limits_of_a_photo(client):
    def png(side):
        return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", side, side) + b"\x08\x06\0\0\0" + b"\0" * 40

    def send(data):
        return client.post("/api/diary/stickers", data={"file": (io.BytesIO(data), "a.png")}, headers={"X-CSRF-Token": client.csrf})
    assert send(png(256)).status_code == 200
    r = send(png(20000))
    assert r.status_code == 400 and "pixels" in r.json["msg"]


def test_the_picture_of_a_channel_has_a_limit(client):
    auth._uses[("notify-channel", OWNER.lower())] = [time.time()] * 10
    assert post(client, "/api/notify/channels/icon", {"id": 1, "url": ""}).status_code == 429


def test_a_rating_that_is_no_number_never_counts_a_draft(client, monkeypatch):
    from reviewarr import aikeys
    monkeypatch.setattr(aikeys, "count_draft", lambda *a: pytest.fail("counted"))
    r = post(client, "/api/review-draft", {"key": "101", "rating": "many"})
    assert r.status_code == 400 and r.json["msg"] == "Invalid rating"


def test_the_ceiling_of_the_words_counts_everything(client, monkeypatch):
    assert _save(client, "Some words").status_code == 200
    room._words.clear()
    before = room.words(OWNER)
    r = post(client, "/api/drafts", {"key": "101", "ref": _ref("101"), "again": True, "body": "y" * 5000})
    assert r.status_code == 200
    room._words.clear()
    assert room.words(OWNER) >= before + 5000
    monkeypatch.setattr(room, "MAX_WORDS", 10)
    room._words.clear()
    r = post(client, "/api/reviews", {"ref": _ref("102"), "key": "102", "title": "Only a title", "body": ""})
    assert r.status_code == 400 and r.json["msg"] == room.FULL


# ---------------------------------------------------------------- other services
def test_an_unreadable_answer_of_omdb_waits_its_turn(monkeypatch):
    monkeypatch.setattr(omdb, "key", lambda: "k")
    monkeypatch.setattr(omdb, "fetch", lambda i, k: (_ for _ in ()).throw(ValueError("odd")))
    omdb._ensure()
    monkeypatch.setitem(omdb.state, "until", 0)
    monkeypatch.setitem(omdb.state, "items", {})
    with omdb._asked_lock:
        omdb._asked.clear()
        omdb._asked["tt9870001"] = time.time()
    monkeypatch.setattr(omdb, "todo", lambda at=None: sorted(omdb._asked))
    omdb.refresh()
    assert not omdb._asked and omdb.state["items"]["tt9870001"]["f"]


def test_the_emails_of_an_import_leave_the_links_free(client, monkeypatch):
    pid = "11111111-2222-4333-8444-555555555555"
    monkeypatch.setattr(tracearr, "tr_get", lambda p, *a, **k: {"email": "a@example.com"})

    def send(admin, addr, name, link):
        free = []
        t = threading.Thread(target=lambda: free.append(medialinks.CLAIM.acquire(timeout=1)) or (free[0] and medialinks.CLAIM.release()))
        t.start()
        t.join()
        assert free == [True]
        return True, ""
    monkeypatch.setattr(invites, "send", send)
    r = invites.import_people(OWNER, [{"id": pid, "username": "marta"}], True, "https://r.example.com")
    assert r[0]["ok"] and r[0]["mailed"] and r[0]["mail"].startswith("Sent to") and "@example.com" not in r[0]["mail"].split("@")[0]


def test_numbers_without_an_end_are_no_numbers():
    inf = json.loads("1e999")
    for f in (plex._num, jellyfin._num, playlog._num):
        assert f(inf) is None and f(-inf) is None and f(float("nan")) is None and f(12) == 12 and f(1.5) == 1.5
    assert plex._int(inf) == 0 and jellyfin._int(inf) == 0 and tautulli._int(inf) == 0 and tautulli._int("nan") == 0 and tautulli._int("x") == 0
    assert tracearr._int(10 ** 30) is None and tracearr._int(5) == 5


def test_a_scan_never_goes_on_for_ever(monkeypatch):
    monkeypatch.setattr(util, "SCAN_MAX", plex.PAGE * 3)
    asked = []
    monkeypatch.setattr(plex, "server_info", lambda **k: {"machineIdentifier": "m"})
    monkeypatch.setattr(plex, "same_server", lambda m: None)
    monkeypatch.setattr(plex, "sections", lambda: [{"key": "1", "type": "movie", "title": "M"}])
    monkeypatch.setattr(plex, "section_total", lambda *a: 1)

    def page(sec, t, start):
        asked.append(start)
        assert len(asked) < 50, "it goes on for ever"
        return [{"ratingKey": str(start + n), "title": "x", "year": json.loads("1e999")} for n in range(plex.PAGE)]
    monkeypatch.setattr(plex, "section_items", page)
    with pytest.raises(ValueError, match="without an end"):
        plex.scan_items(False, lambda *a: None)
    for mod in (jellyfin, silo):
        assert inspect.getsource(mod).count("scan_on(") == (2 if mod is jellyfin else 1)


def test_one_odd_play_does_not_stop_the_others(client):
    with closing(tautulli.hdb()) as c:
        c.execute(playlog.LIVE_DDL)
        c.execute("DELETE FROM live_plays")
        c.execute("DELETE FROM plays")
        good = {"first": 1000, "last": 9000, "pos_max": 7000, "runtime": 7200, "play": {"sid": "a", "raw_key": "101"}}
        for k, d in (("plex|odd|1", dict(good, runtime=json.loads("1e999"), first=json.loads("-1e999"))), ("plex|a|101", good)):
            c.execute("INSERT INTO live_plays (k, data) VALUES (?, ?)", (k, json.dumps(d)))
        c.commit()
        live = {k: json.loads(v) for k, v in c.execute("SELECT k, data FROM live_plays ORDER BY k DESC")}
        assert playlog._finish(c, live, "plex|odd|1", {}) is False
        assert "plex|odd|1" not in live


def _history(n, inside=None):
    rows = [{"row_id": n - i, "user_id": 7, "media_type": "movie", "rating_key": "1", "title": "T", "started": 1700000000 + n - i, "watched_status": 1} for i in range(n)]

    def get(cmd, start=0, length=None, **kw):
        if cmd != "get_history":
            return []
        if inside and start:
            inside(start)
        return {"data": rows[start:start + tautulli.PAGE], "recordsFiltered": n}
    return get


@pytest.fixture
def tt(monkeypatch):
    monkeypatch.setattr(tautulli, "history_source", lambda: "tautulli")
    monkeypatch.setattr(tautulli, "PAGE", 5)
    tautulli.clear_plays()
    before = dict(load_settings()["tautulli"])
    yield
    tautulli.clear_plays()
    update_section("tautulli", **before)


def test_the_history_stays_open_to_the_others_while_tautulli_answers(client, tt, monkeypatch):
    seen = []

    def inside(start):
        with closing(sqlite3.connect(util.HISTORY_DB, timeout=0.2)) as c:
            c.execute("BEGIN IMMEDIATE")                                    # nobody holds it
            seen.append(c.execute("SELECT COUNT(*) FROM plays").fetchone()[0])
            c.rollback()
    monkeypatch.setattr(tautulli, "tautulli_get", _history(12, inside))
    assert tautulli.tautulli_sync(True)["new"] == 12
    assert seen == [5, 10] and load_settings()["tautulli"]["rev"] == tautulli.REV


def test_a_reading_cut_short_starts_over(client, tt, monkeypatch):
    def inside(start):
        raise tautulli.TautulliError("down")
    monkeypatch.setattr(tautulli, "tautulli_get", _history(12, inside))
    with pytest.raises(tautulli.TautulliError):
        tautulli.tautulli_sync(True)
    assert load_settings()["tautulli"]["rev"] == 0
    monkeypatch.setattr(tautulli, "tautulli_get", _history(12))
    assert tautulli.tautulli_sync()["fetched"] == 12                        # not only the last two days


def test_an_odd_row_of_tautulli_is_only_that_row(client, tt, monkeypatch):
    rows = [{"row_id": 1, "user_id": 7, "media_type": "movie", "started": "soon", "duration": json.loads("1e999"), "watched_status": "x"}, "odd",
            {"row_id": 2, "user_id": 7, "media_type": "movie", "started": 1700000000, "watched_status": 1}]
    monkeypatch.setattr(tautulli, "tautulli_get", lambda cmd, **k: {"data": rows if not k.get("start") else [], "recordsFiltered": 3} if cmd == "get_history" else [])
    assert tautulli.tautulli_sync(True)["new_watched"] == 1


def test_tracearr_leaves_the_history_open_too(client, tt, monkeypatch):
    monkeypatch.setattr(tracearr, "source", lambda: "tracearr")
    seen = []

    def pages(path, params, **kw):
        if path != "/history" or params["media_type"] != "movie":
            return
        for n in range(1100):
            if n in (600, 1050):
                with closing(sqlite3.connect(util.HISTORY_DB, timeout=0.2)) as c:
                    c.execute("BEGIN IMMEDIATE")
                    seen.append(c.execute("SELECT COUNT(*) FROM plays").fetchone()[0])
            yield {"n": n}
    base = {k: "" for k in ("user", "title", "show_title", "year", "device", "platform", "server", "raw_key", "raw_parent", "raw_grand", "resolution")}
    monkeypatch.setattr(tracearr, "_pages", pages)
    monkeypatch.setattr(tracearr, "play_row", lambda r: dict(base, row_id=r["n"] + 1, user_id="u", media_type="movie", server_type="plex", started=1, duration=1, percent=1, watched=1, segments=1))
    monkeypatch.setattr(tracearr, "tr_get", lambda *a, **k: {})
    assert tracearr.sync(True)["new"] == 1100
    assert seen == [500, 1000]


# ---------------------------------------------------------------- notification services
def _service(answer):
    import http.server

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            answer(self)

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_the_answer_of_a_notification_service_has_a_limit(monkeypatch):
    import requests
    sent = []

    def endless(h):
        h.send_response(200)
        h.end_headers()
        try:
            for _ in range(200):
                h.wfile.write(b"x" * 1024 * 1024)
                sent.append(1)
        except OSError:
            pass
    srv = _service(endless)
    host = {"127.0.0.1": {srv.server_port}}
    try:
        with netguard.guarded(host):
            with pytest.raises(requests.RequestException):
                requests.post("http://127.0.0.1:%d/" % srv.server_port, data="x", timeout=5)
        assert len(sent) < 100
    finally:
        srv.shutdown()


def test_a_notification_service_that_never_ends_is_cut(monkeypatch):
    import requests
    monkeypatch.setattr(netguard, "SEND_TOTAL", 1)

    def slow(h):
        h.send_response(200)
        h.end_headers()
        try:
            for _ in range(80):
                h.wfile.write(b"x")
                h.wfile.flush()
                time.sleep(0.1)
        except OSError:
            pass
    srv = _service(slow)
    try:
        t = time.monotonic()
        with netguard.guarded({"127.0.0.1": {srv.server_port}}):
            try:
                requests.post("http://127.0.0.1:%d/" % srv.server_port, data="x", timeout=5)
            except requests.RequestException:
                pass
        assert time.monotonic() - t < 4
    finally:
        srv.shutdown()
