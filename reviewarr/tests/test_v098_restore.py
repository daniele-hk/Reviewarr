"""0.9.8, security: a restore brings back the past, never what was protected, closed or taken back since; and it is all or nothing."""
import io
import json
import os
import sqlite3
import threading
from contextlib import closing

import pytest

from conftest import OWNER, OWNER_PW, new_client, post
from test_v086_external import _guest
from test_v098_leftovers import _backup, _ref, _restore, _save
from reviewarr import auth, backups, notify, reqs, routes_me, secretbox, settings, shared, tautulli
from reviewarr.db import change_prefs, db, get_prefs
from reviewarr.settings import update_section
from reviewarr.util import BACKUP_DIR, DATA, DB_PATH


def _check(client, name):
    r = post(client, "/api/backups/check", {"name": name})
    assert r.json["ok"], r.json
    return r.json["summary"]


def _import(client, blob, **kw):
    return client.post("/api/backups/import", data=dict({"file": (io.BytesIO(blob), "b.rvbk"), "password": OWNER_PW}, **kw), headers={"X-CSRF-Token": client.csrf})


def _sql(*statements):
    with db() as c:
        for s, *args in statements:
            c.execute(s, args)
        c.commit()


# ---------------------------------------------------------------- Library care
def _lines():
    for n in (1, 2, 3, 4):
        _sql(("INSERT INTO requests (id, kind, ext_id, title, item_key, app, arr_id, owner, at, state) VALUES (?, 'movie', ?, 'M', '', 'radarr', ?, ?, 'x', 'available')", n, 10 + n, 10 + n, OWNER))


@pytest.mark.parametrize("full", [False, True])
def test_dont_delete_outlives_a_restore(client, full):
    from reviewarr import care
    _lines()
    care._put_plan("r1", mode="spare", set_by=OWNER)
    care._put_plan("r2", mode="after", days=30, due="2026-01-01", notified="x", held="ask", postponed_by="guest")
    care._put_plan("r3", due="2026-01-01", notified="x", why="rule: Old")
    name = _backup()
    blob = backups.export_full() if full else None
    care._put_plan("r3", mode="spare")   # protected after the backup
    care._put_plan("r4", mode="spare")
    _sql(("UPDATE requests SET ext_id = 99 WHERE id = 4",))   # another title under that number
    if full:
        assert _import(client, blob).json["ok"]
    else:
        _restore(client, name)
    p = care.plans()
    assert p["r1"]["mode"] == "spare" and p["r3"]["mode"] == "spare" and "r4" not in p
    assert p["r2"]["mode"] == "after" and p["r2"]["days"] == 30 and not any(x[k] for x in p.values() for k in ("due", "notified", "held", "postponed_by"))


# ---------------------------------------------------------------- what people closed since
def test_what_people_closed_since_stays_closed(client):
    g = _guest(client)
    gone = _save(g, shared=True, spoilers="no").json["review"]["sid"]
    other = _save(client, "Mine.", shared=True, spoilers="no").json["review"]["sid"]
    change_prefs("guest", lambda p: p.update(share_ratings=True, share_new=True))
    reqs.set_user("guest", {"perms": dict({k: True for k in reqs.PERMS}, released_only=False)})
    _sql(("INSERT INTO request_lists (id, owner, provider, ref, added) VALUES (7, 'guest', 'mdblist', 'g/x', 'x')",))
    name = _backup()
    assert post(g, "/api/reviews/delete", {"ref": _ref()}).json["ok"]
    change_prefs("guest", lambda p: p.update(share_ratings=False, share_new=False))
    reqs.set_user("guest", {"perms": dict({k: False for k in reqs.PERMS}, released_only=True), "paused": "forever"})
    _sql(("UPDATE request_lists SET suspended = 'today', suspended_by = ?, suspend_reason = 'no' WHERE id = 7", OWNER))
    _restore(client, name)
    assert shared.one(gone) is None and shared.one(other)
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM reviews WHERE owner = 'guest'").fetchone()[0] == 1   # it is back, for its author only
        assert c.execute("SELECT suspended_by FROM request_lists WHERE id = 7").fetchone()[0] == OWNER
    assert not get_prefs("guest")["share_ratings"] and not get_prefs("guest")["share_new"]
    p = reqs.perms("guest")
    assert not any(p[k] for k in reqs.PERMS if k != "released_only") and p["released_only"] and p["paused"]


def test_on_another_installation_shared_reviews_stay_shared(client):
    sid = _save(client, shared=True, spoilers="no").json["review"]["sid"]
    name = _backup()
    _sql(("DELETE FROM reviews",), ("UPDATE users SET created = '2020-01-01T00:00:00+00:00'",), ("UPDATE sessions SET born = '2020-01-01T00:00:00+00:00'",))   # the same name, another account
    _restore(client, name)
    assert shared.one(sid)


def test_the_window_names_every_user_whose_sign_in_changes(client):
    _guest(client)
    name = _backup()
    assert _check(client, name)["changed_users"] == []
    _sql(("UPDATE users SET pw = pw || 'x' WHERE username = 'guest'",))
    s = _check(client, name)
    assert s["changed_users"] == ["guest"] and s["changed_admins"] == []


def test_a_code_used_since_does_not_work_again(client):
    secret = secretbox.encrypt("ABCDEFGH", name=secretbox.for_mfa(OWNER))
    _sql(("UPDATE users SET mfa_enabled = 1, mfa_secret = ?, mfa_last = 5, recovery = '[\"a\", \"b\"]'", secret))
    from reviewarr.withdrawn import keep
    copy = os.path.join(DATA, "copy.db")
    with closing(sqlite3.connect(DB_PATH)) as live, closing(sqlite3.connect(copy)) as conn:
        live.backup(conn)
        live.execute("UPDATE users SET mfa_last = 9, recovery = '[\"b\"]'")
        keep(live, conn)
        assert conn.execute("SELECT mfa_last, recovery FROM users").fetchone() == (9, '["b"]')
    os.remove(copy)


# ---------------------------------------------------------------- one name, two people
def test_a_name_used_again_does_not_mix_two_people(client):
    _guest(client)
    name = _backup()
    assert post(client, "/api/users/delete", {"username": "guest", "password": OWNER_PW}).json["ok"]
    _guest(client)
    _sql(("UPDATE users SET created = '2030-01-01T00:00:00+00:00' WHERE username = 'guest'",))
    os.makedirs(routes_me.AVATAR_DIR, exist_ok=True)
    with open(routes_me._avatar_base("guest") + ".png", "wb") as f:
        f.write(b"theirs")
    with closing(tautulli.hdb()) as c:
        c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, started, watched, source) VALUES (1, 'rv:guest', 'movie', '101', 1764000000, 1, 'builtin')")
        c.commit()

    def mine():
        with closing(tautulli.hdb()) as c:
            return routes_me._avatar_path("guest") is not None, c.execute("SELECT COUNT(*) FROM plays WHERE user_id = 'rv:guest'").fetchone()[0]
    assert _check(client, name)["other_people"] == ["guest"] and mine() == (True, 1)
    r = post(client, "/api/backups/restore", {"name": name, "password": OWNER_PW})
    client.csrf = client.get("/api/auth/status").json["csrf"]
    assert mine() == (False, 0)
    _restore(client, r.json["saved_as"])   # undone: today's person has their things again
    assert mine() == (True, 1)
    routes_me._remove_avatar("guest")


def test_a_new_channel_never_shows_the_picture_of_another(client, monkeypatch):
    monkeypatch.setattr(notify, "fetch_discord_avatar", lambda *a: None)
    fields = {"webhook": "https://discord.com/api/webhooks/123456789012345678/" + "a" * 60}
    name = _backup()
    cid = notify.add_channel(OWNER, "discord", "", fields, True)
    os.makedirs(notify.ICON_DIR, exist_ok=True)
    path = os.path.join(notify.ICON_DIR, "%d.png" % cid)
    with open(path, "wb") as f:
        f.write(b"x")
    _restore(client, name)
    assert not os.path.exists(path)
    with open(path, "wb") as f:   # left by an older restore
        f.write(b"x")
    assert notify.add_channel(OWNER, "discord", "", fields, True) == cid and not os.path.exists(path)


# ---------------------------------------------------------------- the settings of a full backup
def test_a_full_backup_never_stops_the_daily_ones(client):
    update_section("backup", enabled=False, keep=1)
    update_section("schedule", mode="off" if "off" in settings.INTERVALS else list(settings.INTERVALS)[0])
    blob = backups.export_full()
    update_section("backup", enabled=True, keep=30)
    update_section("schedule", mode="cron", cron="0 4 * * *")
    shown = _import(client, blob, preview="1").json["preview"]["integrations"]
    assert any(x["key"] == "Library scan: mode" and x["now"] == "cron" for x in shown)
    assert _import(client, blob).json["ok"]
    b = settings.load_settings()["backup"]
    assert b["enabled"] and b["keep"] == 30


# ---------------------------------------------------------------- all or nothing, one at a time
def test_nobody_saves_while_a_restore_works(client, monkeypatch):
    name = _backup()
    g = _guest(client)
    seen = {}
    real = backups.ready

    def during(path):
        real(path)

        def try_all():
            seen["note"] = post(g, "/api/me/share-new", {"on": True}).status_code
            seen["read"] = g.get("/api/auth/status").status_code
            seen["second"] = post(client2, "/api/backups/restore", {"name": name, "password": OWNER_PW}).status_code
            with closing(sqlite3.connect(DB_PATH, timeout=0.1)) as c, pytest.raises(sqlite3.OperationalError):
                c.execute("UPDATE users SET last_seen = 'x'")   # a job in the background waits for its turn
        t = threading.Thread(target=try_all)
        t.start()
        t.join()
    from conftest import login
    client2 = new_client(client)
    login(client2, OWNER, OWNER_PW)
    monkeypatch.setattr(backups, "ready", during)
    assert post(client, "/api/backups/restore", {"name": name, "password": OWNER_PW}).json["ok"]
    assert seen == {"note": 503, "read": 200, "second": 503} and not backups._restoring["by"]
    with backups.restoring(), pytest.raises(backups.Busy):
        with backups.restoring():
            pass


def test_a_restore_that_fails_at_the_settings_changes_nothing(client, monkeypatch):
    blob = backups.export_full()
    _guest(client)
    real = backups.save_settings
    monkeypatch.setattr(backups, "save_settings", lambda s: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    monkeypatch.setattr(backups, "_put_back", lambda saved, put=backups._put_back: (put(saved), monkeypatch.setattr(backups, "save_settings", real)))
    r = _import(client, blob)
    assert r.status_code == 400 and "space" in r.json["msg"] and "Nothing was changed" in r.json["msg"]
    assert auth.get_user("guest")


def test_a_full_disk_is_said_when_a_full_backup_is_made(client, monkeypatch):
    monkeypatch.setattr(backups, "export_full", lambda *a: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    r = post(client, "/api/backups/export", {"password": OWNER_PW})
    assert r.status_code == 400 and "space" in r.json["msg"]
    assert settings.load_settings()["backup"]["result"]["ok"] is False


@pytest.mark.parametrize("sql", [
    ["DROP TABLE prefs", "CREATE TABLE prefs (owner TEXT, data TEXT NOT NULL)"],
    ["ALTER TABLE users RENAME TO u2", "CREATE TABLE users AS SELECT * FROM u2", "DROP TABLE u2"],
    ["DROP TABLE follows", "CREATE TABLE follows (owner TEXT, fkey TEXT, PRIMARY KEY (owner, fkey))"],
    ["DROP TABLE notices", "CREATE TABLE notices AS SELECT 1 AS id, '' AS owner, '' AS at, '' AS kind, '' AS title, '' AS body, '' AS link, '' AS dkey, 0 AS read, '' AS pending, '' AS sent_at, 1 AS app"]])
def test_a_database_with_other_tables_is_refused(client, tmp_path, sql):
    p = str(tmp_path / "x.db")
    with closing(sqlite3.connect(DB_PATH)) as a, closing(sqlite3.connect(p)) as b:
        a.backup(b)
        for s in sql:
            b.execute(s)
        b.commit()
    with pytest.raises(sqlite3.Error):
        backups._look(p)


# ---------------------------------------------------------------- signatures and unreadable keys
def test_an_old_signature_says_that_it_has_no_date(client):
    name = _backup()
    assert _check(client, name)["undated"] is False
    path = backups.backup_path(name)
    with open(path + backups.SIG_EXT, "w") as f:
        f.write(backups._mac(path, backups._sig_key()))
    assert _check(client, name)["undated"] is True


def test_an_old_key_nobody_can_read_is_not_a_changed_backup(client):
    secretbox.set_secret("radarr_key", "value-12345678")
    foreign = secretbox.encrypt("old", key=b"k" * 32)
    _sql(("INSERT INTO secrets (name, value) VALUES ('old_key', ?)", foreign))
    with db() as c:
        assert secretbox.drop_loose(c) == 0
        c.execute("INSERT INTO secrets (name, value) VALUES ('moved', ?)", (secretbox.encrypt("x"),))
        assert secretbox.drop_loose(c) == 1   # one that opens, out of its place: changed by hand


def test_keys_are_not_remembered_while_a_full_backup_comes_back(client):
    secretbox.set_secret("radarr_key", "value-12345678")
    out = []
    with secretbox.held():
        assert secretbox.get_secret("radarr_key") == "value-12345678"   # the restore itself reads it
        t = threading.Thread(target=lambda: out.append(secretbox.get_secret("radarr_key")))
        t.start()
        t.join()
    assert out == [""]


def test_a_read_begun_before_the_cache_was_emptied_is_not_remembered(client, monkeypatch):
    secretbox.set_secret("radarr_key", "value-12345678")
    secretbox.clear_cache()
    real = secretbox.decrypt
    monkeypatch.setattr(secretbox, "decrypt", lambda *a, **k: (secretbox.clear_cache(), real(*a, **k))[1])
    secretbox.get_secret("radarr_key")
    assert "radarr_key" not in secretbox._cache


# ---------------------------------------------------------------- the files of the backups
def test_what_an_interrupted_backup_left_goes_at_the_start(client):
    name = _backup()
    left, tmp = os.path.join(DATA, ".backup-abc12_x9"), os.path.join(BACKUP_DIR, ".new-abc12_x9.tmp")
    other = os.path.join(DATA, ".backup-of-mine")
    for d in (left, other):
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "reviews.db"), "w") as f:
            f.write("x")
    with open(tmp, "w") as f:
        f.write("x")
    backups.sweep_tmp()
    assert not os.path.exists(left) and not os.path.exists(tmp) and os.path.exists(other) and backups.backup_path(name)
    os.remove(os.path.join(other, "reviews.db"))
    os.rmdir(other)


def test_fewer_backups_to_keep_is_confirmed_with_the_password(client):
    for _ in range(3):
        _backup()
    for bad in (0, "", None, "3", True, 366):
        assert post(client, "/api/backups/config", {"enabled": True, "keep": bad}).status_code == 400, bad
    r = post(client, "/api/backups/config", {"enabled": True, "keep": 1})
    assert r.status_code == 403 and r.json["removes"] == 2 and len(backups.backup_files()) == 3
    assert post(client, "/api/backups/config", {"enabled": False, "keep": 14}).json["ok"]   # nothing goes: nothing asked
    assert post(client, "/api/backups/config", {"enabled": True, "keep": 1, "password": OWNER_PW}).json["ok"]
    assert len(backups.backup_files()) == 1
    assert json.dumps(settings.load_settings()["backup"]["keep"]) == "1"
