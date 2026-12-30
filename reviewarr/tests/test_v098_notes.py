"""0.9.8, security: the last small points. Odd data, accounts and invites, links, notifications, imports, photos, requests,
the files around the app (workflow, image, proxy examples)."""
import inspect
import io
import json
import os
import re
import sqlite3
import struct
import sys
import threading
import time
import zipfile
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

import app as appmod
from conftest import OWNER, OWNER_PW, ROOT, login, new_client, post
from reviewarr import (ai, aikeys, arr, auth, backups, care, db as dbmod, feeds, filedelete, history, images, importer, invites, leavers, logs, medialinks,
                       netguard, notify, omdb, playlog, plex, plexwl, reqs, reviewstack, routes, routes_me, secretbox, settings, shared, srvpeople, tautulli, tmdb, util)
from reviewarr.db import db
from test_v0818_import import _guest
from test_v089_care import _request, world  # noqa: F401  (a fixture)
from test_v097_shared import _ref, _save

REPO = os.path.dirname(ROOT)


def _read(*p):
    with open(os.path.join(REPO, *p), encoding="utf-8") as f:
        return f.read()


def _js(name):
    return _read("reviewarr", "src", "static", name)


def _last(n=20):
    with closing(logs._conn()) as c:
        return [r[0] for r in c.execute("SELECT msg FROM events ORDER BY id DESC LIMIT ?", (n,))]


# ---------------------------------------------------------------- odd data
def test_a_body_nested_too_deep_is_broken_json(client):
    r = client.post("/api/me/tags", data="[" * 100000 + "]" * 100000, content_type="application/json", headers={"X-CSRF-Token": client.csrf})
    assert r.status_code < 500
    with appmod.app.test_request_context("/", method="POST", data='{"a":' * 50000 + "1" + "}" * 50000, content_type="application/json"):
        assert (util.json_body() == {}) is True   # compared here: pytest cannot print one that deep
    for deep, empty in ((40, False), (300, True)):   # 300: every version of Python reads it
        with appmod.app.test_request_context("/", method="POST", data='{"a":' * deep + "1" + "}" * deep, content_type="application/json"):
            assert (len(util.json_body()) == 0) is empty


def test_only_plain_digits_are_numbers():
    assert util.whole("²") is None and util.whole("٣") is None and util.whole("12") == 12


def test_a_rating_and_tags_of_another_kind_are_refused(client):
    assert post(client, "/api/review-prompt", {"key": "101", "rating": {"a": 1}}).status_code == 400
    assert post(client, "/api/review-prompt", {"key": "101", "rating": 8}).json["ok"]
    path = next(r.rule for r in appmod.app.url_map.iter_rules() if r.endpoint.endswith("api_tags_set"))
    assert post(client, path, {"ref": _ref(), "tags": 5}).status_code == 400


def test_a_damaged_row_of_preferences_is_an_empty_one(client):
    _guest(client)
    for bad in ("5", "[]", '"x"', "null", '{"feeds": 5}', '{"feeds": {"custom": [1], "off": 3}}'):
        with db() as c:
            c.execute("INSERT OR REPLACE INTO prefs (owner, data) VALUES ('guest', ?)", (bad,))
            c.commit()
        assert isinstance(dbmod.get_prefs("guest"), dict)
        assert feeds._all_urls() and feeds.local_feeds() == {}
        assert client.get("/api/users").status_code == 200


# ---------------------------------------------------------------- the log
def test_a_line_of_the_log_stays_one_line(client):
    logs.log("app", "first\nsecond\u2028third \u202eevil", user="a\nb", ip="1")
    with closing(logs._conn()) as c:
        msg, who = c.execute("SELECT msg, user FROM events ORDER BY id DESC LIMIT 1").fetchone()
    assert msg == "first second third evil" and who == "a b"


def test_a_line_that_cannot_be_kept_is_printed(client, monkeypatch, capsys):
    monkeypatch.setattr(logs, "_conn", lambda: (_ for _ in ()).throw(sqlite3.OperationalError("disk full")))
    logs.log("security", "something happened")
    assert "something happened" in capsys.readouterr().err


def test_a_name_that_does_not_exist_is_not_written(client):
    c = new_client(client)
    for name in ("My-Passw0rd-by-mistake", OWNER):
        for _ in range(6):
            c.post("/api/auth/login", json={"username": name, "password": "wrong"}, headers={"X-CSRF-Token": c.csrf})
    text = " ".join(_last(60)).lower()
    assert "my-passw0rd-by-mistake" not in text and OWNER.lower() in text


# ---------------------------------------------------------------- sessions, addresses, the first admin
def test_a_file_of_the_page_never_carries_the_session(client):
    r = client.get("/static/app.js")
    assert r.status_code == 200 and not r.headers.getlist("Set-Cookie")
    r.close()


@pytest.mark.parametrize("sent,seen", [("9.9.9.9, 203.0.113.7:51000", "203.0.113.7"), ("9.9.9.9, junk", "10.0.0.2"), ("9.9.9.9, junk, 203.0.113.7", "203.0.113.7"),
                                       ("9.9.9.9, junk, 10.0.0.2", "10.0.0.2"), ("9.9.9.9, [2001:db8::7]:443", "2001:db8::7"), ("203.0.113.7", "203.0.113.7")])
def test_the_visitor_is_the_last_address_that_can_be_read(monkeypatch, sent, seen):
    import ipaddress
    monkeypatch.setattr(auth, "trusted_proxies", lambda: [ipaddress.ip_network("10.0.0.2/32")], raising=False)
    monkeypatch.setenv("TRUSTED_PROXIES", "10.0.0.2")
    with appmod.app.test_request_context("/", environ_base={"REMOTE_ADDR": "10.0.0.2"}, headers={"X-Forwarded-For": sent}):
        assert auth.client_ip() == seen


def test_setting_the_clock_back_does_not_open_the_first_start_again(monkeypatch):
    monkeypatch.setattr(auth, "STARTED", time.time() + 3600)
    monkeypatch.setattr(auth, "BOOT", time.monotonic() - 16 * 60)
    assert auth.setup_left() == 0


def test_an_invited_admin_is_not_yet_somebody_who_can_sign_in(client):
    post(client, "/api/users", {"username": "second", "role": "admin", "invite": True, "password": ""})
    u = auth.get_user("second")
    if not u:   # an invite needs no password: made by hand here
        with db() as c:
            c.execute("INSERT INTO users (username, pw, created, role, temp_until) VALUES ('second','x',?, 'admin', 'invite')", (util.now(),))
            c.commit()
    for path, body in (("/api/users/role", {"role": "user"}), ("/api/users/delete", {})):
        assert post(client, path, dict(body, username=OWNER, password=OWNER_PW)).status_code == 400
    with db() as c:   # nor one whose temporary password is over
        c.execute("UPDATE users SET must_change = 1, temp_until = '2020-01-01T00:00:00+00:00' WHERE username = 'second'")
        c.commit()
    assert post(client, "/api/users/role", {"username": OWNER, "role": "user", "password": OWNER_PW}).status_code == 400
    with db() as c:
        c.execute("UPDATE users SET must_change = 0, temp_until = '' WHERE username = 'second'")
        c.commit()
    assert post(client, "/api/users/role", {"username": OWNER, "role": "user", "password": OWNER_PW}).json["ok"]


def test_an_invite_belongs_to_an_account_that_is_there_and_opens_once(client, monkeypatch):
    monkeypatch.setattr(auth, "end_sessions", lambda *a, **kw: None)   # it needs a web request
    assert not invites.create("nobody-here", OWNER)
    _guest(client)
    token = invites.create("guest", OWNER)
    first = threading.Barrier(2)
    real, out = invites.who, []

    def who(t):   # both tabs have looked before one of them saves
        n = real(t)
        first.wait(5)
        return n
    invites.who = who
    try:
        ts = [threading.Thread(target=lambda p=p: out.append(invites.accept(token, p)[0])) for p in ("First-pass-1!", "Second-pass-1!")]
        [t.start() for t in ts]
        [t.join() for t in ts]
    finally:
        invites.who = real
    assert sorted(out) == [False, True]


def test_a_password_set_another_way_and_its_invite_go_together(client):
    _guest(client)
    token = invites.create("guest", OWNER)
    assert post(client, "/api/users/set-password", {"username": "guest", "password": OWNER_PW}).json["ok"]
    assert not invites.who(token)
    assert "DELETE FROM invites" in inspect.getsource(auth._new_password)


def test_a_new_account_does_not_get_the_invite_of_an_old_one(client):
    with db() as c:
        invites._ensure(c)
        c.execute("INSERT INTO invites (hash, username, created, expires, by) VALUES ('h','ghost','',?, 'x')", (time.time() + 999,))
        c.commit()
    leavers.start_clean("ghost")
    with db() as c:
        assert not c.execute("SELECT 1 FROM invites WHERE username = 'ghost'").fetchone()


def test_a_comment_needs_an_account_that_is_there(client):
    from reviewarr import comments
    assert "WHERE EXISTS (SELECT 1 FROM users" in inspect.getsource(comments.add)


# ---------------------------------------------------------------- keys and backups
def test_an_old_key_is_never_remembered_after_a_change(client, monkeypatch):
    secretbox.set_secret("radarr_key", "old-value-1234")
    secretbox.clear_cache()
    real = secretbox.decrypt

    def slow(v, *a, **kw):
        out = real(v, *a, **kw)
        if out == "old-value-1234":   # changed while this one was being read
            secretbox.set_secret("radarr_key", "new-value-1234")
        return out
    monkeypatch.setattr(secretbox, "decrypt", slow)
    secretbox.get_secret("radarr_key")
    monkeypatch.setattr(secretbox, "decrypt", real)
    assert secretbox.get_secret("radarr_key") == "new-value-1234"


def test_no_key_is_given_while_a_full_backup_comes_back(client):
    secretbox.set_secret("radarr_key", "value-12345678")
    out = []
    with secretbox.held():
        t = threading.Thread(target=lambda: out.append(secretbox.get_secret("radarr_key")))
        t.start()
        t.join()
        assert out == [""] and secretbox.get_secret("radarr_key") == "value-12345678"
    assert secretbox.get_secret("radarr_key") == "value-12345678"


def test_a_backup_says_how_many_keys_cannot_be_read(client, tmp_path):
    secretbox.set_secret("radarr_key", "value-12345678")
    with db() as c, closing(sqlite3.connect(str(tmp_path / "x.db"))) as out:
        c.backup(out)
    p = str(tmp_path / "x.db")
    assert backups.summary(p)["lost_keys"] == 0
    with closing(sqlite3.connect(p)) as c:
        c.execute("UPDATE secrets SET value = 'v2:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA' WHERE name = 'radarr_key'")
        c.commit()
    assert backups.summary(p)["lost_keys"] == 1


@pytest.mark.parametrize("v,ok", [(None, True), ("2026-12-28T04:00:00+01:00", True), ("2026-12-28T04:00:00", False), ("soon", False), (5, False)])
def test_a_date_of_the_settings_needs_its_time_zone(v, ok):
    k = next(k for k, d in settings.DEFAULTS["schedule"].items() if d is None)
    assert backups._fits("schedule", k, v) is ok


def test_the_copies_of_the_old_keys_go_after_three_months(client):
    folder = backups.backup_dir()[0]
    old, new, other = (os.path.join(folder, n) for n in ("before-keys-20250101-000000", "before-keys-20261201-000000", "before-keys-mine"))
    for p in (old, new, other):
        os.makedirs(p, exist_ok=True)
    for p in (old, other):
        os.utime(p, (time.time() - 100 * 86400,) * 2)
    backups.prune_backups(5)
    assert not os.path.exists(old) and os.path.isdir(new) and os.path.isdir(other)
    os.rmdir(new)
    os.rmdir(other)


def test_the_key_of_the_watchlist_goes_even_when_it_cannot_be_read(client, monkeypatch):
    name = plexwl._secret(OWNER)
    with db() as c:
        c.execute("INSERT OR REPLACE INTO secrets (name, value) VALUES (?, 'v2:broken')", (name,))
        c.commit()
    secretbox.clear_cache()
    plexwl.drop_key(OWNER)
    with db() as c:
        assert not c.execute("SELECT 1 FROM secrets WHERE name = ?", (name,)).fetchone()


# ---------------------------------------------------------------- network and ids
def test_an_address_that_is_none_is_refused_with_a_reason():
    for bad in ("http://example.com:99999/x", "http://[::1/x", "http://example.com:port/"):
        with pytest.raises(netguard.NetError):
            netguard.check_url(bad)


def test_addresses_that_carry_another_one_are_never_local():
    import ipaddress
    for ip in ("2002:c0a8:0101::1", "2001:0:4136:e378:8000:63bf:3fff:fdd2", "64:ff9b:1::1"):
        assert netguard.is_link_local(ipaddress.ip_address(ip)), ip
    assert not netguard.is_link_local(ipaddress.ip_address("192.168.1.10")) and not netguard.is_link_local(ipaddress.ip_address("fd00::1"))


def test_an_id_of_a_server_is_only_an_id():
    it = {"Guid": [{"id": "imdb://tt1/../x"}, {"id": "tmdb://12?x=1"}, {"id": "tvdb://9"}]}
    assert (plex.imdb_of(it), plex.tmdb_of(it), plex.tvdb_of(it)) == (plex.imdb_of({}), plex.tmdb_of({}), "9")


# ---------------------------------------------------------------- notifications
def test_a_channel_cannot_name_a_file_of_the_server(client):
    r = post(client, "/api/notify/test", {"kind": "apprise", "fields": {"url": "json://example.com/x?template=/data/settings.json"}})
    assert not r.json["ok"] and "file" in r.json["msg"]
    assert notify.send("json://example.com/x?attach=/etc/passwd", "T", "B")[0] is False


def test_the_line_of_another_channel_is_not_shown(client):
    import logging
    a, b = notify._Said(), notify._Said()
    log = logging.getLogger("rv-test-said")
    log.addHandler(a)
    log.addHandler(b)
    tok = notify._saying.set(a)
    log.warning("mine")
    notify._saying.reset(tok)
    log.warning("of nobody")
    assert a.lines == ["mine"] and b.lines == []


def test_a_notice_that_is_lost_leaves_a_line(client, monkeypatch):
    real = notify.db

    class Bad:
        def __init__(self, c):
            self.c = c

        def execute(self, q, *a):
            if q.lstrip().startswith("INSERT") and "notices" in q:
                raise sqlite3.OperationalError("database is locked")
            return self.c.execute(q, *a)

        def __getattr__(self, n):
            return getattr(self.c, n)

    from contextlib import contextmanager

    @contextmanager
    def bad():
        with real() as c:
            yield Bad(c)
    monkeypatch.setattr(notify, "db", bad)
    assert not notify.add_notice(OWNER, "request", "T", "B", "", "k-1", [])
    assert any("was not kept" in m for m in _last(5))


# ---------------------------------------------------------------- feeds, links, plays
def test_a_feed_somebody_else_reads_is_not_told(client, monkeypatch):
    url = "https://feeds.example.com/theirs"
    monkeypatch.setattr(feeds, "check_url", lambda u, **kw: u)
    monkeypatch.setitem(feeds._state["feeds"], url, {"ok": True, "at": "2026-12-28T00:00:00", "error": ""})
    g = _guest(client)
    j = post(g, "/api/me/feeds", {"custom": [{"name": "X", "url": url}]}).json
    f = next(x for x in j["items"] if x["url"] == url)
    assert not f["ok"] and not f["checked"]


def test_plays_that_tautulli_did_not_write_are_not_replaced(client):
    src = inspect.getsource(tautulli)
    assert re.search(r"ON CONFLICT.*?WHERE COALESCE\(plays\.source", src, re.S)


def test_the_history_taken_away_takes_the_links_that_came_with_it(client):
    _guest(client)
    with db() as c:
        c.execute("INSERT OR REPLACE INTO history_accounts (account, username) VALUES ('plex:77', 'guest')")
        c.execute("UPDATE users SET tautulli_user = '77' WHERE username = 'guest'")
        c.commit()
    history.remove_account("guest", "plex:77", OWNER)
    assert auth.get_user("guest")["tautulli_user"] == ""


# ---------------------------------------------------------------- photos and files
def _png(w, h):
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", w, h) + b"\x08\x06\x00\x00\x00" + b"\x00" * 60


def _up(c, data, name="a.png"):
    return c.post("/api/me/avatar", data={"file": (io.BytesIO(data), name)}, headers={"X-CSRF-Token": c.csrf})


def test_a_photo_has_a_size_and_replaces_the_one_before(client):
    assert _up(client, _png(30000, 30000)).status_code == 400
    base = routes_me._avatar_base(OWNER)
    os.makedirs(os.path.dirname(base), exist_ok=True)
    for ext in ("jpg", "webp"):
        with open(base + "." + ext, "wb") as f:
            f.write(b"old")
    assert _up(client, _png(300, 300)).json["ok"]
    assert [e for e in ("jpg", "png", "webp") if os.path.exists(base + "." + e)] == ["png"]
    r = client.get("/api/avatar/" + OWNER)
    assert r.headers["Cache-Control"].startswith("private")
    r.close()
    assert [_up(client, _png(300, 300)).status_code for _ in range(25)][-1] == 429


def test_the_size_of_every_kind_of_photo_is_read():
    jpg = b"\xff\xd8\xff\xe0\x00\x10" + b"\x00" * 14 + b"\xff\xc0\x00\x11\x08" + struct.pack(">HH", 200, 300) + b"\x00" * 20
    vp8x = b"RIFF\x00\x00\x00\x00WEBPVP8X\x0a\x00\x00\x00\x00\x00\x00\x00" + (299).to_bytes(3, "little") + (199).to_bytes(3, "little") + b"\x00" * 9
    assert routes_me.picture_size(jpg) == routes_me.picture_size(vp8x) == (300, 200)
    assert routes_me.picture_size(b"\xff\xd8\xff") is None


def test_the_picture_cache_has_a_ceiling(client, monkeypatch):
    folder = os.path.join(images.CACHE_DIR, "img", "zz")
    os.makedirs(folder, exist_ok=True)
    images.clean_cache(everything=True)
    for n in range(4):
        p = os.path.join(folder, "%d.jpg" % n)
        with open(p, "wb") as f:
            f.write(b"x" * 1000)
        os.utime(p, (time.time() - 1000 + n,) * 2)
    monkeypatch.setattr(images, "MAX_CACHE", 2500)
    images.clean_cache()
    assert sorted(os.listdir(folder)) == ["2.jpg", "3.jpg"]


def test_a_formula_behind_a_separator_stays_text():
    assert routes._cell("x;=1+1") == "x;'=1+1" and routes._cell('a\t "@SUM') .count("'") == 1
    assert routes._cell("a; b") == "a; b" and routes._cell("=1") == "'=1" and routes._cell(5) == 5


def test_a_damaged_zip_is_a_refusal():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("ratings.csv", "a,b\n" * 500)
    raw = bytearray(buf.getvalue())
    raw[45:60] = b"\xff" * 15
    with pytest.raises(importer.Refused):
        importer._zip(bytes(raw))


def test_an_import_does_not_replace_what_is_written_meanwhile():
    src = inspect.getsource(importer)
    assert src.index('c.execute("BEGIN IMMEDIATE")') < src.index('INSERT INTO reviews (owner, ref, level')


# ---------------------------------------------------------------- reviews, requests, Library care
def test_a_save_checked_on_an_older_review_moves_nothing(client, monkeypatch):
    _save(client)
    real = reviewstack.same_text

    def meanwhile(*a, **kw):   # another tab saves between the check and the write
        with db() as c:
            c.execute("UPDATE reviews SET body = 'other', updated = '2030-01-01T00:00:00+00:00' WHERE owner = ?", (OWNER,))
            c.commit()
        return real(*a, **kw)
    monkeypatch.setattr(reviewstack, "same_text", meanwhile)
    r = _save(client, "A second one.", again=True)
    assert r.status_code == 409
    assert len(reviewstack.stack(OWNER, _ref())) == 1


def test_the_drafts_change_place_with_their_reviews(client):
    _save(client, "The first.", written="2026-01-01")
    _save(client, "The second.", again=True, written="2026-02-01")
    old = next(r for r in reviewstack.stack(OWNER, _ref()) if r["id"])
    assert reviewstack.save_draft(OWNER, _ref(), str(old["id"]), "", "Draft of the first", "", None, "", util.now())
    with db() as c:
        c.execute("DELETE FROM drafts")
        c.execute("INSERT INTO drafts (owner, ref, title, body, notes, updated) VALUES (?,?,'','Draft of the second','',?)", (OWNER, _ref(), util.now()))
        c.execute("UPDATE review_older SET created = '2026-03-01T12:00:00+00:00' WHERE id = ?", (old["id"],))   # the first one is the newest now
        reviewstack.settle(c, OWNER, _ref())
        c.commit()
        front = c.execute("SELECT r.body, d.body FROM reviews r JOIN drafts d ON d.owner = r.owner AND d.ref = r.ref").fetchone()
        behind = c.execute("SELECT o.body, d.body FROM review_older o JOIN draft_more d ON d.target = CAST(o.id AS TEXT)").fetchone()
    assert tuple(front) == ("The first.", "Draft of the first") and tuple(behind) == ("The second.", "Draft of the second")


def test_ratings_read_from_an_account_no_longer_linked_are_dropped(client):
    from reviewarr import ratesync
    ratesync.keep_read(OWNER, "plex", {"9": 7.0}, ("77", "2026-01-01"))
    with db() as c:
        assert not c.execute("SELECT 1 FROM media_ratings WHERE owner = ? AND ext = '9'", (OWNER,)).fetchone()


def test_asking_without_end_whether_a_code_was_approved_is_stopped(client):
    for path in ("plex/check", "silo/check", "jellyfin/qc/check"):
        auth._uses.clear()
        assert [post(client, "/api/me/media/" + path, {}).status_code for _ in range(62)][-1] == 429


def test_no_spoilers_never_uncovers_an_earlier_one(client):
    _save(client)
    _save(client, "Another.", again=True)
    with db() as c:
        c.execute("UPDATE review_older SET spoilers = 'yes'")
        c.commit()
    shared.answer(OWNER, [_ref()], "no")
    with db() as c:
        assert [r[0] for r in c.execute("SELECT spoilers FROM review_older")] == ["yes"]


def test_who_may_not_request_cannot_say_me_too(client, world):  # noqa: F811
    rid = int(_request(OWNER, 11, "")[1:])
    with db() as c:
        c.execute("UPDATE requests SET state = 'pending' WHERE id = ?", (rid,))
        c.commit()
    g = _guest(client)
    real = reqs.perms
    try:
        reqs.perms = lambda who, admin=None: dict(real(who, admin), request=True, see_others=True, movie=True, paused=who == "guest")
        assert post(g, "/api/requests/%d/vote" % rid, {"on": True}).status_code == 403
        assert post(g, "/api/requests/%d/vote" % rid, {"on": False}).json["ok"]
        reqs.perms = lambda who, admin=None: dict(real(who, admin), request=True, see_others=True, movie=True, paused=False)
        assert post(g, "/api/requests/%d/vote" % rid, {"on": True}).json["ok"]
        row = reqs.listing("guest", "pending", reqs.perms("guest", False))[0]
        assert "reason" not in row and "source" not in row
    finally:
        reqs.perms = real
    assert "reason" in reqs.listing(OWNER, "pending", reqs.perms(OWNER, True))[0]


def test_nothing_is_deleted_when_the_looked_after_titles_cannot_be_read(client, world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(filedelete, "enabled", lambda: True)
    monkeypatch.setattr(filedelete, "find", lambda item: ("radarr", {"id": 1, "tmdbId": 11, "title": "M"}))
    monkeypatch.setattr(care, "entities", lambda: None)
    ok, msg = filedelete.delete({"key": "101", "level": "movie", "title": "M"}, OWNER)
    assert not ok and "nothing was deleted" in msg and world["deleted"] == []


def test_care_does_not_tell_a_note_from_a_review():
    src = inspect.getsource(care.Facts.protected)
    assert "a note\"" not in src and "being written" not in src and src.count("rated, reviewed or noted") == 1


# ---------------------------------------------------------------- the assistant
def test_the_notes_do_not_go_to_another_service_without_a_word(client, monkeypatch):
    monkeypatch.setattr(ai, "choices", lambda who: ["openai"])
    monkeypatch.setattr(aikeys, "status", lambda who: {"compatible": {"set": True}})
    sent = []
    monkeypatch.setattr(ai, "draft_via_api", lambda choice, prompt, owner=None: sent.append(choice) or ("T", "B"))
    r = post(client, "/api/review-draft", {"key": "101", "notes": "private"})
    assert r.status_code == 409 and r.json["service"] == "openai" and sent == []
    assert post(client, "/api/review-draft", {"key": "101", "notes": "private", "service": "openai"}).json["ok"] and sent == ["openai"]


# ---------------------------------------------------------------- pages that ask TMDB
def test_opening_pages_without_end_stops_asking_tmdb(client, monkeypatch):
    g = _guest(client)
    asked = []
    monkeypatch.setattr(tmdb, "movie_info", lambda t: asked.append(t) or {"imdb": "tt0000001"})
    for _ in range(130):
        r = g.get("/go/imdb?kind=movie&tmdb=11")
        assert r.status_code == 302
    assert len(asked) == 120 and "themoviedb.org" in r.headers["Location"]


def test_a_page_outside_the_api_follows_the_same_rules(client):
    g = _guest(client)
    with db() as c:
        c.execute("UPDATE users SET must_change = 1 WHERE username = 'guest'")
        c.commit()
    assert g.get("/go/imdb?kind=movie&tmdb=11").headers["Location"].endswith("/")


def test_one_odd_answer_of_omdb_does_not_stop_the_others():
    src = inspect.getsource(omdb)
    assert "ODD_MAX" in src and "odd.append(imdb)" in src


# ---------------------------------------------------------------- the pages
def test_the_state_says_whose_session_it_is(client):
    assert client.get("/api/state").json["user"] == OWNER
    app = _js("app.js")
    assert "s.user !== tabUser" in app and "new BroadcastChannel" in app
    assert "forgetDevice()" in _js("signin.js")


def test_late_answers_are_dropped():
    for f in ("library.js", "myreviews.js", "calendar.js", "sharedreviews.js"):
        assert "pageStill()" in _js(f) and "still()" in _js(f), f
    assert "if (T !== t) return;" in _js("sharedreviews.js") and "if (T !== t)" in _js("reviewon.js")


# ---------------------------------------------------------------- the files around the app
def test_every_route_that_asks_a_password_is_limited_by_the_nginx_example():
    nginx = _read("reviewarr", "deploy", "nginx", "reviewarr-locations.conf")
    limited = [re.compile(r if op == "~" else "^" + re.escape(r) + "$") for op, r, body in re.findall(r"location (~|=) (\S+) \{(.*?)\n\}", nginx, re.S)
               if "limit_req zone=" in body]

    def asks(fn, seen=()):   # also through a function of the same module (_confirm, _form, _locked...)
        src = inspect.getsource(fn)
        if "reauth_problem(" in src:
            return True
        names = {n for n in re.findall(r"\b(_\w+)\(", src) if n not in seen}
        near = [getattr(sys.modules[fn.__module__], n, None) for n in names]
        return any(inspect.isfunction(f) and f.__module__ == fn.__module__ and asks(f, (*seen, *names)) for f in near)
    asking = [r.rule for r in appmod.app.url_map.iter_rules() if "POST" in r.methods and asks(inspect.unwrap(appmod.app.view_functions[r.endpoint]))]
    assert {"/api/backups/import", "/api/integrations/test", "/api/care/rules"} <= set(asking)
    assert not [r for r in asking if not any(x.search(r) for x in limited)]


def test_every_route_that_waits_for_a_site_has_a_place_to_wait(client):
    """From the code, not from a list: a route the user calls that asks a site by hand must be @outbound or wait inside outbound_slot."""
    marked = [r.rule for r in appmod.app.url_map.iter_rules() if "@outbound" in inspect.getsource(inspect.unwrap(appmod.app.view_functions[r.endpoint]))]
    assert len(marked) >= 40
    from test_v0813_outbound import OUTBOUND
    assert {p.split("?")[0] for _m, p, _b in OUTBOUND} <= set(marked)


def test_the_workflow_publishes_what_it_tried():
    w = _read(".github", "workflows", "build.yml")
    assert "--require-hashes" in w and "concurrency:" in w and "sort -V | tail -n 1" in w
    assert w.index("try_install.sh reviewarr:pushed-amd64") < w.index("imagetools create --tag")
    assert re.search(r"image: tonistiigi/binfmt@sha256:[0-9a-f]{64}", w) and re.search(r"image=moby/buildkit@sha256:[0-9a-f]{64}", w)
    assert "value=latest" not in w


def test_the_image_takes_only_the_packages_that_were_checked():
    d, req = _read("reviewarr", "src", "Dockerfile"), _read("reviewarr", "src", "requirements.txt")
    assert "--require-hashes" in d and "PYTHONNOUSERSITE=1" in d
    blocks = re.split(r"\n(?=[a-zA-Z])", req)
    pins = [b for b in blocks if re.match(r"[A-Za-z0-9._-]+==", b)]
    assert len(pins) > 20 and all("--hash=sha256:" in b for b in pins)


def test_the_guides_give_the_same_advice():
    texts = [_read("reviewarr", "src", "static", "help.html"), _read("reviewarr", "reviewarr.xml"), _read("reviewarr", "deploy", "docker-compose.yml"), _read("reviewarr", "deploy", "SECURITY.md")]
    assert not any("172.18.0.0/16" in t for t in texts)
    assert "192.168.1.10,127.0.0.1" in texts[0]
    npm = _read("reviewarr", "deploy", "nginx", "README.md")
    assert "$forward_scheme://$server:$port" not in npm and "Access List" in npm


def test_files_are_made_for_the_app_alone():
    assert "os.umask(0o027)" in _read("reviewarr", "src", "app.py")
