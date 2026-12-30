"""0.9.8, security: checks that no other test noticed when they were taken away. Each one here fails without its check."""
import json
import socket
import threading
import time
from contextlib import closing
from datetime import datetime

import pytest

from conftest import OWNER, OWNER_PW, login, new_client, post
from reviewarr import (auth, backups, care, importer, intake, invites, leavers, library, logs, medialinks, notify, plex, room, secretbox, settings, srvpeople)
from reviewarr.db import db, get_review
from test_v0818_import import _guest
from test_v097_shared import _ref, _save


def _admin2(client):
    assert post(client, "/api/users", {"username": "second", "password": "Guest-word-123!", "role": "admin", "admin_password": OWNER_PW}).json["ok"]
    g = new_client(client)
    login(g, "second", "Guest-word-123!")
    return g


def test_guard_twice(client, monkeypatch):
    g = _admin2(client)
    real, n = auth.guard, []

    def meanwhile():
        out = real()
        if not n:
            n.append(1)
            with db() as c:
                c.execute("UPDATE users SET role = 'user' WHERE username = 'second'")
                c.commit()
        return out
    monkeypatch.setattr(auth, "guard", meanwhile)
    r = post(g, "/api/users", {"username": "third", "password": "Guest-word-123!"})   # a normal user: no password asked
    assert r.status_code == 403 and not auth.get_user("third")


def test_reauth_recheck(client, monkeypatch):
    g = _admin2(client)
    real = auth.check_password_hash

    def slow(h, p):
        ok = real(h, p)
        with db() as c:
            c.execute("UPDATE users SET role = 'user' WHERE username = 'second'")
            c.commit()
        return ok
    monkeypatch.setattr(auth, "check_password_hash", slow)
    r = post(g, "/api/users", {"username": "third", "password": "Guest-word-123!", "role": "admin", "admin_password": "Guest-word-123!"})
    assert r.status_code == 403 and not auth.get_user("third")


def test_mfa_pending_pw(client, monkeypatch):
    _guest(client)
    with db() as c:
        c.execute("UPDATE users SET mfa_enabled = 1, mfa_secret = 'x' WHERE username = 'guest'")
        c.commit()
    monkeypatch.setattr(auth, "verify_second_factor", lambda u, code: True)
    o = new_client(client)
    r = post(o, "/api/auth/login", {"username": "guest", "password": "Passw0rd!x"})
    assert r.json.get("mfa"), r.json
    o.csrf = r.json["csrf"]
    with db() as c:
        c.execute("UPDATE users SET pw = 'another' WHERE username = 'guest'")
        c.commit()
    r = post(o, "/api/auth/mfa", {"code": "123456"})
    assert r.status_code == 401 and o.get("/api/auth/status").json["user"] is None


def test_invites_of_a_deleted_admin(client):
    _admin2(client)
    _guest(client, "friend")
    invites.create("friend", "second")
    assert post(client, "/api/users/delete", {"username": "second", "password": OWNER_PW}).json["ok"]
    with db() as c:
        assert not c.execute("SELECT 1 FROM invites").fetchone()


def test_device_failures(client):
    g = _guest(client)
    codes = []
    for n in range(14):
        g.delete_cookie(auth.DEVICE_COOKIE)
        g.get("/api/auth/status")                       # a new device cookie each time
        codes.append(post(g, "/api/users/password", {"current": "wrong-%d" % n, "new": "Another-word-456!"}).status_code)
    assert 429 in codes


def test_late_marks(client, monkeypatch):
    _guest(client)
    monkeypatch.setattr(medialinks, "read_soon", lambda *a: None)
    monkeypatch.setattr(plex, "configured", lambda: True)
    monkeypatch.setattr(plex, "server_info", lambda timeout=30: {"machineIdentifier": "ab" * 20})
    medialinks._store_link("guest", "plex", "USERKEY12345", "x", "7", "Plex", False)

    def items(token, ratings=None):
        with db() as c:
            c.execute("DELETE FROM media_links WHERE owner = 'guest'")
            c.commit()
        return [("101", True, "", 0)]
    monkeypatch.setattr(plex, "user_items", items)
    ok, _msg = medialinks.read("guest", "plex", force=True)
    with db() as c:
        assert not ok and not c.execute("SELECT 1 FROM media_watched").fetchone()


def test_import_meanwhile(client):
    _save(client, "Mine.")
    seen = get_review(_ref(), OWNER)
    with db() as c:
        c.execute("UPDATE reviews SET body = 'Written meanwhile.'")
        c.commit()
    assert importer._write(OWNER, library.find("101", _ref()), ("", "From the file.", 5, "2025-01-02"), seen, True) == "kept"
    assert get_review(_ref(), OWNER)["body"] == "Written meanwhile."


@pytest.mark.parametrize("path,body", [("/api/drafts", {"body": "text"}), ("/api/notes", {"body": "text"})])
def test_room_full(client, monkeypatch, path, body):
    _save(client, "Some words that are kept.")
    monkeypatch.setattr(room, "MAX_WORDS", 10)
    room._words.clear()
    r = post(client, path, dict({"ref": _ref(), "key": "101"}, **body))
    room._words.clear()
    assert r.status_code == 400 and r.json["msg"] == room.FULL


def test_plex_confirm_needs_the_password(client, monkeypatch):
    settings.update_section("integrations", plex_url="http://plex.example.com:32400")
    monkeypatch.setitem(library.lib, "machine", "")
    assert plex.same_server("ab" * 20) and not plex.same_server("cd" * 20)
    r = post(client, "/api/settings/integrations", {"values": {"plex_url": "http://plex.example.com:32400"}})
    settings_after = settings.load_settings()["plexserver"]
    settings.update_section("integrations", plex_url="")
    settings.update_section("plexserver", at="", id="", other="")
    assert r.status_code == 403 and settings_after["id"] == "ab" * 20


def test_https_downgrade_same_port(client, monkeypatch):
    _guest(client)
    settings.update_section("integrations", emby_url="https://emby.example.com:8920")
    monkeypatch.setattr(medialinks, "read_soon", lambda *a: None)
    medialinks._store_link("guest", "emby", "USERKEY12345", "x", "a" * 32, "Emby", False)
    r = post(client, "/api/settings/integrations", {"values": {"emby_url": "http://emby.example.com:8920"}, "secrets": {"emby_key": "0" * 32}})
    settings.update_section("integrations", emby_url="")
    assert r.status_code == 403


def test_fresh_older(client):
    _save(client, "First.", written="2024-03-12", shared=True, spoilers="no")
    r = _save(client, "Second.", again=True, shared=False).json
    rid = next(x["id"] for x in r["stack"] if x["id"])
    with db() as c:
        sid = c.execute("SELECT sid FROM review_older").fetchone()[0]
        c.execute("UPDATE review_older SET body = '', title = '', rating = 6")
        c.commit()
    r = _save(client, "Another text.", older=rid, shared=True, spoilers="no")
    with db() as c:
        new = c.execute("SELECT sid FROM review_older").fetchone()[0]
    assert sid and new and new != sid


def test_held_during_a_full_restore(client, monkeypatch):
    secretbox.set_secret("radarr_key", "value-12345678")
    blob = backups.export_full()
    seen = []
    real = backups._restore_db_from

    def slow(*a, **k):
        out = real(*a, **k)
        t = threading.Thread(target=lambda: seen.append(secretbox.get_secret("radarr_key")))
        t.start()
        t.join()
        return out
    monkeypatch.setattr(backups, "_restore_db_from", slow)
    backups.import_full(blob)
    assert seen == [""]


def test_apprise_does_not_follow_a_redirect(client):
    from test_v0813_apprise import _Server
    inner = _Server()
    outer = _Server(redirect="http://127.0.0.1:%d/second" % inner.port)
    try:
        # both written by the admin in the address, so that the network guard lets both through: only the redirect rule is left
        url = "json://127.0.0.1:%d/hook json://127.0.0.1:%d/other" % (outer.port, inner.port)
        ok, _m = notify.send(url, "T", "B", local_ok=True)
        assert ("POST", "/second") not in inner.hits and ("GET", "/second") not in inner.hits
    finally:
        inner.close()
        outer.close()


# ---------------------------------------------------------------- second part
def test_taking_the_2fa_away_signs_the_user_out(client):
    g = _guest(client)
    assert g.get("/api/library").status_code == 200
    with db() as c:
        c.execute("UPDATE users SET mfa_enabled = 1, mfa_secret = 'x' WHERE username = 'guest'")
        c.commit()
    assert post(client, "/api/users/reset-mfa", {"username": "guest", "password": OWNER_PW}).json["ok"]
    assert g.get("/api/library").status_code == 401


def test_plex_is_asked_only_for_its_own_pictures(monkeypatch):
    asked = []
    monkeypatch.setattr(plex, "_urlopen", lambda *a, **k: asked.append(a) or (_ for _ in ()).throw(OSError("asked")))
    settings.update_section("integrations", plex_url="http://192.168.1.5:32400")   # with an address, the refusal can only come from the check
    try:
        for bad in ("http://192.168.1.1/admin", "file:///etc/passwd", "https://evil.example/x.jpg"):
            with pytest.raises(ValueError):
                plex.fetch_image(bad, 100, 100)
    finally:
        settings.update_section("integrations", plex_url="")
    assert not asked


def test_the_detailed_log_never_writes_what_follows_the_question_mark(client, monkeypatch):
    import urllib.request
    from reviewarr import netguard, util
    monkeypatch.setattr(netguard, "open_url", lambda req, **k: (_ for _ in ()).throw(OSError("no")))
    assert post(client, "/api/logs/verbose", {"on": True}).json["verbose"] is True
    try:
        with pytest.raises(OSError):
            util.urlopen(urllib.request.Request("https://detail.example/api/x?title=Private+Words"), timeout=5)   # nothing redact() knows
    finally:
        post(client, "/api/logs/verbose", {"on": False})
    rows = [e["msg"] for e in logs.query("app", "", "detail.example", None, 20)]
    assert rows and not any("Private" in r for r in rows)


def test_the_plans_of_a_backup_start_over(client, tmp_path):
    with db() as c:
        c.execute("INSERT INTO care_plan (ref, mode, due, notified, why, held) VALUES ('radarr:1', 'after', '2020-01-01', '2019-12-20', 'Old', 'guard')")
        c.execute("INSERT INTO care_plan (ref, mode, due) VALUES ('radarr:2', 'spare', '')")
        c.commit()
    name = backups.make_backup("manual")
    r = post(client, "/api/backups/restore", {"name": name, "password": OWNER_PW})
    assert r.json["ok"], r.json
    with db() as c:
        rows = {x[0]: x[1:] for x in c.execute("SELECT ref, mode, due, notified, why, held FROM care_plan")}
    assert rows["radarr:1"] == ("after", "", "", "", "") and rows["radarr:2"][0] == "spare"


def test_loose_keys_of_a_changed_backup_are_emptied(client, monkeypatch):
    secretbox.set_secret("radarr_key", "value-12345678")
    seen = []
    real = secretbox.drop_loose
    monkeypatch.setattr(secretbox, "drop_loose", lambda conn, key=None: seen.append(1) or real(conn, key))
    with db() as c:
        c.execute("INSERT INTO secrets (name, value) VALUES ('sonarr_key', ?)", (secretbox.encrypt("somebody-elses"),))
        c.commit()
    name = backups.make_backup("manual")
    r = post(client, "/api/backups/restore", {"name": name, "password": OWNER_PW})
    assert r.json["ok"] and seen, r.json
    assert secretbox.get_secret("sonarr_key") in ("", None) and secretbox.get_secret("radarr_key") == "value-12345678"


def test_every_new_account_starts_clean(client, monkeypatch):
    cleaned = []
    monkeypatch.setattr(leavers, "start_clean", lambda who: cleaned.append(who))
    srvpeople._new_user("fresh")
    r = invites.import_people(OWNER, [{"id": "11111111-2222-3333-4444-555555555555", "username": "newer"}], False, "")
    assert r[0]["ok"] and cleaned == ["fresh", "newer"]


def test_library_care_runs_at_the_hour_of_the_house(client, monkeypatch):
    """Late in the evening of a house west of Greenwich it is already tomorrow in the time of the log: still one run a day."""
    ran = []
    monkeypatch.setattr(care, "run", lambda *a, **k: ran.append(1))
    monkeypatch.setattr(care, "_save", lambda **k: None)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 28, 22, 5)
    monkeypatch.setattr(care, "datetime", Clock)
    monkeypatch.setattr(care, "_local_day", lambda at: {"done": "2026-12-28", "old": "2026-12-27"}[at])
    for last, n in (("done", 0), ("old", 1)):
        monkeypatch.setattr(care, "settings", lambda last=last: {"setup": True, "hour": 22, "last_run": last})
        care.tick()
        assert len(ran) == n


def test_only_a_few_large_bodies_are_received_at_once(client, monkeypatch):
    monkeypatch.setattr(intake, "BIG_EACH", 0)
    big = {"ref": _ref(), "key": "101", "body": "x" * (intake.WHOLE + 10)}
    assert post(client, "/api/drafts", big).status_code == 429
    assert post(client, "/api/drafts", dict(big, body="short")).status_code == 200


def _mail(answers):
    """A made-up mail server on this computer: answers = what it says to each connection, slowly or not."""
    s = socket.create_server(("127.0.0.1", 0))

    def serve():
        try:
            conn, _ = s.accept()
            with conn:
                answers(conn)
        except OSError:
            pass
    threading.Thread(target=serve, daemon=True).start()
    return s


def _send(monkeypatch, s):
    from reviewarr import netguard
    monkeypatch.setattr(netguard, "connect", lambda h, p, timeout, allow=None: socket.create_connection(("127.0.0.1", s.getsockname()[1]), timeout=timeout))
    cfg = {"host": "mail.example.com", "port": 25, "sec": "none", "from": "a@example.com", "to": "b@example.com"}
    return notify._send_email("email://" + json.dumps(cfg), "T", "B", True)


def test_a_slow_mail_server_is_left_after_a_while(client, monkeypatch):
    def drip(conn):   # one letter now and then: no single wait is ever too long
        for _ in range(80):
            conn.sendall(b"2")
            time.sleep(0.1)
    monkeypatch.setattr(notify, "MAIL_TOTAL", 1)
    with closing(_mail(drip)) as s:
        t = time.monotonic()
        ok, _msg = _send(monkeypatch, s)
        assert not ok and time.monotonic() - t < 5
