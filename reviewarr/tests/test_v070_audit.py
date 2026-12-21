"""0.7.0 security audit: one test per fix (each fails without it)."""
import io
import ipaddress
import json
import sqlite3
import threading
import time
import xml.etree.ElementTree as ET
from contextlib import closing

import app as appmod
from conftest import OWNER, OWNER_PW, login, new_client, post
from reviewarr import auth, library, logs, netguard


def _guest(client, name="guest", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


# ------------------------------------------------------------------ B1: the admin's Plex ratings
def test_users_never_see_the_admins_plex_ratings(client):
    for n, k in enumerate(("101", "102", "103", "104", "105")):
        library.lib["items"][k]["rating"] = 3 + n
    try:
        g = _guest(client)
        p = g.get("/api/person?name=Someone").json
        assert p["found"] and all(t["score"] is None for t in p["titles"]) and p["avg"] is None and p["best"] is None
        s = json.dumps(g.get("/api/stats").json)
        assert "Perfect Days" not in s or '"score"' not in s
        # the admin still sees their own
        a = client.get("/api/person?name=Someone").json
        assert a["avg"] == 5.0
    finally:
        for k in ("101", "102", "103", "104", "105"):
            library.lib["items"][k]["rating"] = None


# ------------------------------------------------------------------ C2: IPv4 inside IPv6
def test_ipv4_hidden_in_ipv6_is_checked():
    for a in ("64:ff9b::a9fe:a9fe", "64:ff9b::7f00:1", "64:ff9b::c0a8:101", "::7f00:1", "::a00:1", "64:ff9b:1::808:808",
              "2002:c0a8:101::1", "2002:808:808::1", "::ffff:10.0.0.1"):
        assert not netguard.is_public(ipaddress.ip_address(a)), a
    for a in ("64:ff9b::808:808", "2606:4700::1111", "::ffff:8.8.8.8", "8.8.8.8"):
        assert netguard.is_public(ipaddress.ip_address(a)), a


# ------------------------------------------------------------------ A1: anonymous errors, event log
def test_odd_bodies_and_headers_give_no_server_error(client):
    a = new_client(client)
    r = a.post("/api/auth/login", json={"username": "x", "password": "y"}, headers={"X-CSRF-Token": "é" * 10})
    assert r.status_code == 403
    for body in ([1, 2], {"username": 5, "password": ["x"]}, "text", 7):
        r = a.post("/api/auth/login", json=body, headers={"X-CSRF-Token": a.csrf})
        assert r.status_code in (400, 401, 429), (body, r.status_code)
    assert post(a, "/api/auth/mfa", {"code": 123456}).status_code == 401
    assert post(client, "/api/reviews/bulk", [1, 2]).status_code < 500


def test_server_errors_cannot_flood_the_event_log(client, monkeypatch):
    def boom():
        raise RuntimeError("on purpose")
    monkeypatch.setitem(appmod.app.view_functions, "main.api_state", boom)
    before = len(logs.query(q="Server error: RuntimeError", limit=500))
    for _ in range(12):
        assert client.get("/api/state").status_code == 500
    assert len(logs.query(q="Server error: RuntimeError", limit=500)) - before == 5


def test_each_log_category_keeps_its_own_rows():
    path = logs._conn().execute("PRAGMA database_list").fetchone()[2]
    with closing(sqlite3.connect(path)) as c:
        c.execute("DELETE FROM events")
        c.executemany("INSERT INTO events (at, cat, level, msg, user, ip) VALUES (?,?,?,?,?,?)",
                      [("2099-01-01T00:00:00+00:00", "security", "warn", "kept %d" % i, "", "") for i in range(5)])
        c.executemany("INSERT INTO events (at, cat, level, msg, user, ip) VALUES (?,?,?,?,?,?)",
                      [("2099-01-01T00:00:00+00:00", "app", "error", "noise", "", "")] * 50010)
        c.commit()
    logs._count[0] = 0
    logs.log("app", "one more", "error")
    with closing(sqlite3.connect(path)) as c:
        assert c.execute("SELECT COUNT(*) FROM events WHERE cat = 'security'").fetchone()[0] == 5
        assert c.execute("SELECT COUNT(*) FROM events WHERE cat = 'app'").fetchone()[0] <= 50000
        c.execute("DELETE FROM events")
        c.commit()


# ------------------------------------------------------------------ A2: attempts sent in parallel
def test_parallel_wrong_passwords_are_still_limited(client):
    codes, start = [], threading.Barrier(12)

    def one():
        o = new_client(client)
        start.wait()
        codes.append(post(o, "/api/auth/login", {"username": OWNER, "password": "wrong-password!"}).status_code)
    ts = [threading.Thread(target=one) for _ in range(12)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert codes.count(401) <= auth.PAIR_MAX and codes.count(429) >= 12 - auth.PAIR_MAX, codes
    auth._att.clear()


def test_a_good_password_gives_its_attempt_back(client):
    for _ in range(auth.PAIR_MAX + 2):
        o = new_client(client)
        assert login(o, OWNER, OWNER_PW).json["ok"]


# ------------------------------------------------------------------ A3 / A6: two-factor
def _with_mfa(client):
    secret = post(client, "/api/mfa/setup", {"password": OWNER_PW}).json["secret"]
    en = post(client, "/api/mfa/enable", {"code": auth.totp_at(secret, int(time.time() // 30))}).json
    client.csrf = client.get("/api/auth/status").json["csrf"]
    return secret, en["recovery"]


def test_second_factor_works_once_even_in_parallel(client):
    secret, rec = _with_mfa(client)
    time.sleep(0)   # the step used to enable is spent; take the next one
    u = auth.get_user(OWNER)
    step = int(time.time() // 30) + 1
    code = auth.totp_at(secret, step)
    real = auth.totp_check
    auth.totp_check = lambda s, c, last=0, at=None: step if c == code and (last or 0) < step else 0
    try:
        assert auth.verify_second_factor(u, code)
        assert not auth.verify_second_factor(u, code)    # same stale row, as a parallel request would hold
    finally:
        auth.totp_check = real
    u = auth.get_user(OWNER)
    assert auth.verify_second_factor(u, rec[0])
    assert not auth.verify_second_factor(u, rec[0])      # stale copy still lists it: refused


def test_password_change_drops_waiting_two_factor_tickets(client):
    _with_mfa(client)
    o = new_client(client)
    assert login(o, OWNER, OWNER_PW).json["mfa"]
    assert auth._pending
    with appmod.app.test_request_context("/"):
        auth.end_sessions(OWNER)
    assert not auth._pending
    assert post(o, "/api/auth/mfa", {"code": "000000"}).json.get("restart")


# ------------------------------------------------------------------ A4: bodies without Content-Length
def test_chunked_bodies_have_the_same_limit(client):
    # without Content-Length (chunked) the body used to be read up to 60 MB; now it stops at the route's own limit
    big = json.dumps({"username": "x" * (400 * 1024), "password": "y"}).encode()
    from werkzeug.test import EnvironBuilder
    env = EnvironBuilder(path="/api/auth/login", method="POST", input_stream=io.BytesIO(big), content_type="application/json",
                         headers={"Transfer-Encoding": "chunked"}, environ_overrides={"wsgi.input_terminated": True}).get_environ()
    from flask import request
    with appmod.app.request_context(env):
        appmod._guard()
        assert request.content_length is None and request.max_content_length == appmod.SMALL_BODY
        assert len(request.get_data()) <= appmod.SMALL_BODY


# ------------------------------------------------------------------ A5: IPv6 addresses count as their /64
def test_ipv6_addresses_count_as_their_network():
    with appmod.app.test_request_context("/", environ_base={"REMOTE_ADDR": "2001:db8:1:2::1"}):
        a = auth._counter_ip()
    with appmod.app.test_request_context("/", environ_base={"REMOTE_ADDR": "2001:db8:1:2:ffff::9"}):
        b = auth._counter_ip()
    assert a == b == "2001:db8:1:2::/64"


# ------------------------------------------------------------------ A7: nobody can lock the owner out of setup
def test_wrong_setup_codes_from_many_addresses_do_not_block_the_owner(anon):
    auth.STARTED = time.time() - 10 ** 6   # the window is over: the code is needed
    with auth.db() as c:
        c.execute("INSERT INTO reviews (owner, ref, title) VALUES ('', 'x', 'x')")
        c.commit()
    code = auth.setup_code()
    for i in range(220):
        anon.post("/api/users", json={"username": "evil", "password": "Passw0rd!x", "setup_code": "AAAA-BBBB-CCCC-DDDD"},
                  headers={"X-CSRF-Token": anon.csrf}, environ_base={"REMOTE_ADDR": "203.0.%d.%d" % (i // 200, i % 200 + 1)})
    r = post(anon, "/api/users", {"username": "owner2", "password": "Passw0rd!x", "setup_code": code})
    assert r.json["ok"], r.json


# ------------------------------------------------------------------ A8: a planted device cookie is not adopted
def test_sign_in_always_gives_a_new_device_cookie(client):
    o = new_client(client)
    o.set_cookie("reviewarr_device", "planted-by-someone-else")
    login(o, OWNER, OWNER_PW)
    tok = o.get_cookie("reviewarr_device").value
    assert tok and tok != "planted-by-someone-else"
    with auth.db() as c:
        assert not c.execute("SELECT 1 FROM devices WHERE hash = ?", (auth._dev_hash("planted-by-someone-else"),)).fetchone()


# ------------------------------------------------------------------ A9: optional host names
def test_allowed_hosts_when_set(client, monkeypatch):
    monkeypatch.setattr(appmod, "ALLOWED_HOSTS", {"reviewarr.lan"})
    assert client.get("/api/auth/status", headers={"Host": "rebind.example"}).status_code == 400
    assert client.get("/api/auth/status", headers={"Host": "reviewarr.lan:8099"}).status_code == 200


# ------------------------------------------------------------------ C1: keys stay on their site
def test_keys_do_not_follow_a_redirect_to_another_site():
    import urllib.request
    r = netguard._opener(None)
    red = next(h for h in r.handlers if isinstance(h, urllib.request.HTTPRedirectHandler))
    req = urllib.request.Request("https://radarr.example/api", headers={"X-Api-Key": "SECRET", "User-Agent": "Reviewarr"})
    req.add_unredirected_header("Authorization", "Bearer SECRET")
    other = red.redirect_request(req, None, 302, "Found", {}, "https://sso.example/login")
    assert "SECRET" not in json.dumps(other.header_items()) and other.get_header("User-agent") == "Reviewarr"
    same = red.redirect_request(req, None, 302, "Found", {}, "https://radarr.example/api/v3")
    assert same.get_header("X-api-key") == "SECRET"
    down = red.redirect_request(req, None, 302, "Found", {}, "http://radarr.example/api")
    assert "SECRET" not in json.dumps(down.header_items())


# ------------------------------------------------------------------ C5: a slow answer has a total deadline
def test_slow_answers_stop():
    class Drip:
        def read1(self, n):
            time.sleep(0.02)
            return b"x"
    with __import__("pytest").raises(netguard.NetError):
        netguard.Limited(Drip(), 10 ** 6, total=0.2).read()


# ------------------------------------------------------------------ C6: internal addresses
def test_users_do_not_get_internal_plex_or_sonarr_addresses(client, monkeypatch):
    from reviewarr import arr, settings
    s = settings.load_settings()
    s["integrations"].update(plex_url="http://192.168.1.5:32400", plex_web_url="")
    settings.save_settings(s)
    library.lib["machine"] = "abc"
    monkeypatch.setattr(arr, "configured", lambda app: True)
    g = _guest(client)
    j = json.dumps(g.get("/api/item?key=101").json)
    assert "192.168.1.5" not in j and "https://app.plex.tv/desktop/#!/server/abc/" in j
    assert "192.168.1.5" in json.dumps(client.get("/api/item?key=101").json)
    with appmod.app.test_request_context("/"):
        from flask import g as fg
        fg.rv_user = auth.get_user("guest")
        assert arr.web_link("sonarr", tvdb=1) is None


# ------------------------------------------------------------------ D1 / D7: regexes on external text
def test_crafted_feed_text_is_fast():
    from reviewarr import feeds
    t = time.time()
    feeds._txt("<" * 2_000_000, 400)
    feeds._image(ET.Element("item"), "<img " * 400_000)
    assert time.time() - t < 2
    assert feeds._txt("<p>Hello <b>world</b></p>", 50) == "Hello world"


# ------------------------------------------------------------------ D3 / D4: backups
def test_restored_database_with_triggers_is_refused(client, tmp_path):
    from reviewarr import backups
    from reviewarr.util import DB_PATH
    p = str(tmp_path / "x.db")
    with closing(sqlite3.connect(DB_PATH)) as a, closing(sqlite3.connect(p)) as b:
        a.backup(b)
        b.execute("CREATE TRIGGER t AFTER INSERT ON reviews BEGIN DELETE FROM reviews; END")
        b.commit()
    with __import__("pytest").raises(sqlite3.DatabaseError):
        backups._restore_db_from(p)


def test_backup_links_are_ignored(client, tmp_path, monkeypatch):
    import os
    from reviewarr import backups
    monkeypatch.setattr(backups, "_dirs", lambda: [str(tmp_path)])
    target = tmp_path / "secret.txt"
    target.write_text("master key")
    link = tmp_path / "reviews-2026-01-01.db"
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError):
        __import__("pytest").skip("no symbolic links here")
    assert backups.backup_path(link.name) is None and not backups.backup_files()


# ------------------------------------------------------------------ D5: formulas in the CSV export
def test_csv_export_neutralises_formulas(client):
    ref = library.lib["items"]["101"]["ref"]
    post(client, "/api/reviews", {"ref": ref, "key": "101", "title": "=HYPERLINK(\"http://x\")", "body": "@SUM(1)", "rating": 7})
    text = post(client, "/api/reviews/export", {"refs": [ref], "format": "csv"}).get_data(as_text=True)
    assert "'=HYPERLINK" in text and "'@SUM" in text and ",=HYPERLINK" not in text


# ------------------------------------------------------------------ D8: odd input
def test_impossible_cron_is_refused_not_a_crash(client):
    from reviewarr.routes_admin import check_cron
    assert check_cron("0 0 31 2 *")


def test_ratings_sync_ignores_odd_ids(client):
    r = post(client, "/api/tools/apply", {"ids": [[1], {"a": 1}, "x"]})
    assert r.status_code < 500


# ------------------------------------------------------------------ B2: scan summary
def test_scan_summary_hides_the_admins_activity(client):
    library.scan_state["msg"] = "Scan complete: 10 items · 3 newly watched, 2 rating changes"
    try:
        g = _guest(client)
        assert g.get("/api/state").json["scan"]["msg"] == "Scan complete: 10 items"
        assert "newly watched" in client.get("/api/state").json["scan"]["msg"]
    finally:
        library.scan_state["msg"] = ""


# ------------------------------------------------------------------ version only after sign-in
def test_version_is_not_shown_to_strangers(client):
    a = new_client(client)
    for path in ("/api/auth/status", "/api/version"):
        j = a.get(path).json
        assert a.get(path).status_code == 200 and not j.get("version") and not j.get("commit") and not j.get("channel")
    assert client.get("/api/auth/status").json["version"] and client.get("/api/version").json["version"]
