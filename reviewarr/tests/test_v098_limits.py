"""0.9.8, security: slow and oversized requests, slow answers, files made to take all the time, backups."""
import base64
import http.server
import io
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import zipfile
from contextlib import closing

import pytest

import app as appmod
from conftest import OWNER, OWNER_PW, ROOT, TMP, login, new_client, post
from reviewarr import ai, auth, backups, feeds, importer, intake, netguard, notify, playlog, plex, tautulli, updates
from reviewarr.db import db


def _quick(fn, seconds=3):
    t = time.perf_counter()
    out = fn()
    assert time.perf_counter() - t < seconds
    return out


# ---------------------------------------------------------------- slow connections
def test_a_request_is_ready_only_when_it_is_whole():
    head = b"POST /x HTTP/1.1\r\nHost: a\r\nContent-Length: 5\r\n\r\n"
    assert intake.verdict(b"G") == intake.verdict(head) == intake.verdict(head + b"1234") == intake.WAIT
    assert intake.verdict(head + b"12345") == intake.verdict(b"GET / HTTP/1.1\r\nHost: a\r\n\r\n") == intake.READY
    assert intake.verdict(b"x" * intake.HEAD_MAX) == intake.DROP
    big = head.replace(b": 5\r", b": %d\r" % (intake.WHOLE + 1))
    assert intake.verdict(big) == intake.READY   # an upload is received by the app, with a time limit


def test_the_room_lets_whole_requests_in_and_closes_the_slow_ones(monkeypatch):
    monkeypatch.setattr(intake, "WAIT_MAX", .6)
    ready, gone = [], []
    room = intake.Room(ready.append, gone.append)
    (a, a2), (b, b2) = socket.socketpair(), socket.socketpair()
    a2.sendall(b"G")
    b2.sendall(b"G")
    room.add(a, "a")
    room.add(b, "b")
    b2.sendall(b"ET / HTTP/1.1\r\n\r\n")
    end = time.time() + 5
    while time.time() < end and not (ready and gone):
        time.sleep(.02)
    assert ready == ["b"] and gone == ["a"]
    for s in (a, a2, b, b2):
        s.close()


def test_the_watch_cuts_what_takes_too_long():
    w, (a, b) = intake.Watch(every=.05), socket.socketpair()
    w.put(a, .1)
    b.settimeout(3)
    assert b.recv(1) == b""
    a.close()
    b.close()


@pytest.mark.skipif(sys.platform == "win32", reason="gunicorn runs on Linux only (CI tries it)")
def test_twelve_silent_connections_do_not_stop_the_app(tmp_path):
    with closing(socket.socket()) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    p = subprocess.Popen([sys.executable, "-m", "gunicorn", "-k", "reviewarr.gworker.Worker", "-w", "1", "--threads", "12", "-b", "127.0.0.1:%d" % port, "app:app"],
                         cwd=os.path.join(ROOT, "src"), env=dict(os.environ, DATA_DIR=str(tmp_path), DISABLE_SCHEDULER="1"))
    held = []
    try:
        def ask():
            with closing(socket.create_connection(("127.0.0.1", port), timeout=5)) as c:
                c.sendall(b"GET /api/version HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
                return c.recv(20)
        for _ in range(80):
            try:
                if ask().startswith(b"HTTP/1.1 200"):
                    break
            except OSError:
                pass
            time.sleep(.25)
        for _ in range(40):
            c = socket.create_connection(("127.0.0.1", port), timeout=5)
            c.sendall(b"G")
            held.append(c)
        time.sleep(.5)
        assert _quick(ask, 4).startswith(b"HTTP/1.1 200")
    finally:
        [c.close() for c in held]
        p.terminate()
        p.wait(20)


def test_the_container_uses_the_worker_that_waits_outside_the_threads():
    assert '"reviewarr.gworker.Worker"' in open(os.path.join(ROOT, "src", "Dockerfile"), encoding="utf-8").read()


def test_large_bodies_have_a_place_each():
    with intake.big_body("a"), intake.big_body("a"), intake.big_body("a"):
        with pytest.raises(intake.Full):
            with intake.big_body("a"):
                pass
        with intake.big_body("b"), intake.big_body("b"):
            with pytest.raises(intake.Full):
                with intake.big_body("c"):
                    pass
    assert not intake._big


def test_small_bodies_only_before_signing_in(client):
    o = new_client(client)
    r = o.post("/api/auth/login", data=b'{"username": "%s"}' % (b"x" * 20000), headers={"X-CSRF-Token": o.csrf, "Content-Type": "application/json"})
    assert r.status_code == 413


def test_strangers_do_not_use_up_the_requests_of_who_is_signed_in(client):
    appmod._hits.clear()
    client.get("/api/version")
    client.get("/api/home")
    assert ("user", OWNER) in appmod._hits


def test_half_an_emoji_is_refused(client):
    r = client.post("/api/reviews", data=b'{"ref": "x", "key": "101", "title": "\\ud83d", "body": "b"}', headers={"X-CSRF-Token": client.csrf, "Content-Type": "application/json"})
    assert r.status_code == 400
    ok = client.post("/api/notes", data=b'{"key": "101", "text": "\\ud83d\\ude00"}', headers={"X-CSRF-Token": client.csrf, "Content-Type": "application/json"})
    assert ok.status_code != 400 or "emoji" not in str(ok.json)


# ---------------------------------------------------------------- texts and files made to take all the time
def test_long_runs_of_spaces_take_no_time():
    _quick(lambda: ai._unbreak_line("a" + " " * 200000 + "b"))
    _quick(lambda: ai._TITLE_RE.search("title:" + " " * 100000 + "\n" * 10))
    assert ai._unbreak_line("words \\") == "words" and ai._unbreak_line("8/") == "8/" and ai._unbreak_line("words /") == "words"


def test_a_page_of_open_tags_stops():
    p = feeds._Article()

    def read():
        with pytest.raises(feeds._Enough):
            p.feed("<div><p>x" * 100000)
    _quick(read, 10)
    assert len(p.stack) <= p.MAX_DEPTH


def test_headlines_of_the_future_do_not_stay_on_top():
    assert feeds._when("2999-01-01T00:00:00+00:00") < "2900" and feeds._when("2020-01-01T00:00:00+00:00").startswith("2020")


def test_only_plain_zip_files():
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w", zipfile.ZIP_BZIP2) as z:
        z.writestr("reviews.csv", "Name\n" * 100)
    with pytest.raises(importer.Refused):
        importer._zip(raw.getvalue())


def test_the_same_columns_are_worked_out_once(monkeypatch):
    n = []
    monkeypatch.setattr(importer, "_records", lambda e, plan=None: n.append(plan) or [])
    entry = {"kind": "csv"}
    importer.records(entry, {"a": 1})
    importer.records(entry, {"a": 1})
    importer.records(entry, {"a": 2})
    assert len(n) == 2


def test_the_import_window_has_a_limit(client):
    assert 429 in [client.get("/api/import/pending").status_code for _ in range(40)]


def test_searches_on_other_sites(client):
    post(client, "/api/users", {"username": "guest", "password": "Guest-word-123!", "role": "user"})
    g = new_client(client)
    login(g, "guest", "Guest-word-123!")
    assert g.get("/api/mal/search?q=frieren").status_code == 403 and new_client(client).get("/api/mal/search?q=frieren").status_code == 401


# ---------------------------------------------------------------- slow answers of other servers
class Drip(http.server.BaseHTTPRequestHandler):
    def do_GET(self):   # noqa: N802
        self.send_response(500 if self.path == "/error" else 200)
        self.send_header("Content-Length", "1000000")
        self.end_headers()
        try:
            for _ in range(100):
                self.wfile.write(b"x")
                self.wfile.flush()
                time.sleep(.1)
        except OSError:
            pass

    def log_message(self, *a):
        pass


@pytest.fixture()
def drip():
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Drip)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d" % s.server_port
    s.shutdown()
    s.server_close()


@pytest.mark.parametrize("path", ["/", "/error"])
def test_an_answer_a_byte_at_a_time_ends(drip, path):
    def ask():
        with pytest.raises(Exception) as e:   # noqa: PT011
            with netguard.open_url(drip + path, timeout=5, allow_local={("127.0.0.1", int(drip.rsplit(":", 1)[1]))}, total=1) as r:
                r.read()
        return e
    _quick(ask, 4)


def test_a_deadline_refuses_what_comes_after_it():
    d = netguard.Deadline(.05)
    time.sleep(.3)
    a, b = socket.socketpair()
    with pytest.raises(netguard.NetError):
        d.add(a)
    b.close()


# ---------------------------------------------------------------- odd data from the servers
def test_an_impossible_date_breaks_no_page(client):
    assert tautulli.iso_ts(10 ** 17).startswith("2100") and tautulli.iso_ts(-5).startswith("1970")


def test_a_play_with_an_impossible_date_is_not_kept(client, monkeypatch):
    rows = [{"type": "movie", "viewedAt": 10 ** 14, "historyKey": "/status/sessions/history/9", "ratingKey": "1", "accountID": 1, "title": "x"}]
    monkeypatch.setattr(plex, "_request", lambda *a, **k: {"Metadata": rows})
    kept = []
    monkeypatch.setattr(playlog, "store", lambda *a, **k: kept.append(a) or 1)
    with tautulli.hdb() as c:
        playlog.plex_history(c, {})
    assert not kept


# ---------------------------------------------------------------- backups
def _make(client):
    name = post(client, "/api/backups/run").json["name"]
    return name, backups.backup_path(name)


def test_a_backup_renamed_is_not_signed(client):
    name, path = _make(client)
    other = os.path.join(os.path.dirname(path), "reviews-20990101-000000.db")
    for ext in ("", backups.SIG_EXT):
        with open(path + ext, "rb") as f, open(other + ext, "wb") as o:
            o.write(f.read())
    assert backups._signature(path, path + backups.SIG_EXT)[0] and backups._signature(path, path + backups.SIG_EXT)[1]
    assert not backups._signature(other, other + backups.SIG_EXT)[0]


def test_nothing_half_made_stays_in_the_backup_folder(client, monkeypatch):
    before = set(os.listdir(os.path.join(TMP, "backups"))) if os.path.isdir(os.path.join(TMP, "backups")) else set()

    def broken(*a):
        raise OSError(28, "No space left")
    monkeypatch.setattr(backups, "_move", broken)
    with pytest.raises(OSError):
        backups._make_backup("")
    assert set(os.listdir(os.path.join(TMP, "backups"))) == before and not [f for f in os.listdir(TMP) if f.startswith(".backup-")]


@pytest.mark.parametrize("kind", ["TRIGGER", "Trigger", "view", "table"])
def test_objects_written_under_another_name_are_refused(client, tmp_path, kind):
    name, path = _make(client)
    p = str(tmp_path / "x.db")
    with open(path, "rb") as f, open(p, "wb") as o:
        o.write(f.read())
    with closing(sqlite3.connect(p)) as c:
        c.execute("PRAGMA writable_schema = ON")
        c.execute("INSERT INTO sqlite_master (type, name, tbl_name, rootpage, sql) VALUES (?, 'evil', 'users', 0, "
                  "'CREATE TRIGGER evil AFTER INSERT ON users BEGIN DELETE FROM reviews; END')", (kind,))
        c.commit()
    with pytest.raises(sqlite3.DatabaseError):
        backups._check_db(p)


def test_a_restore_brings_back_no_invite_no_session_and_says_which_admins_change(client):
    from reviewarr import invites
    assert post(client, "/api/users", {"username": "friend", "password": "Guest-word-123!", "role": "user"}).json["ok"]
    invites.create("friend", OWNER)
    name, _path = _make(client)
    with db() as c:
        c.execute("UPDATE users SET pw = pw || 'x' WHERE username = ?", (OWNER,))
        c.commit()
    s = post(client, "/api/backups/check", {"name": name}).json["summary"]
    assert s["changed_admins"] == [OWNER] and s["made"]
    with db() as c:
        c.execute("UPDATE users SET pw = substr(pw, 1, length(pw) - 1) WHERE username = ?", (OWNER,))
        c.execute("DELETE FROM invites")
        c.commit()
    assert post(client, "/api/backups/restore", {"name": name, "password": OWNER_PW}).json["ok"]
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM invites").fetchone()[0] == 0
        assert c.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] <= 1


def test_a_failed_restore_leaves_the_database_alone(client, monkeypatch):
    name, _path = _make(client)

    def broken(*a, **k):
        raise sqlite3.DatabaseError("no")
    monkeypatch.setattr(backups, "ready", broken)
    post(client, "/api/backups/restore", {"name": name, "password": OWNER_PW})
    assert auth.get_user(OWNER) and client.get("/api/auth/status").json["user"] == OWNER


# ---------------------------------------------------------------- versions with four numbers
def test_a_security_release_is_newer():
    assert updates.VER.fullmatch("0.9.8.1") and updates.VER.fullmatch("0.9.8") and not updates.VER.fullmatch("0.9.8.1.2")
    assert updates._ver("0.9.8.1") > updates._ver("0.9.8") > updates._ver("0.9.7") and updates._ver("0.9.9") > updates._ver("0.9.8.1")
