"""0.9.8: a restore that fails, and one that is undone, leave the things of today where they were, outside the database too."""
import io
import os
import sqlite3
import threading
import warnings
import zipfile
from contextlib import closing

import pytest

from conftest import OWNER, OWNER_PW, post
from test_v098_choices import PNG, _ids, _import, full  # noqa: F401
from reviewarr import backups, fullbackup, notify, ratesync, routes_me, secretbox, settings, tautulli
from reviewarr.db import db
from reviewarr.util import DB_PATH


@pytest.fixture(autouse=True)
def _keep():
    was = settings.load_settings()
    yield
    settings.save_settings(was)


def _boom(*_a):
    raise OSError(28, "No space left on device")


def _made(when):
    with db() as c:
        c.execute("UPDATE users SET created = ? WHERE username = 'mario'", (when,))
        c.commit()


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def _play(rid, who, server="plex"):
    with closing(tautulli.hdb()) as c:
        c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, started, watched, source, server_type) VALUES (?, ?, 'movie', ?, ?, 1, 'builtin', ?)",
                  (rid, who, "k%d" % rid, 1764000000 + rid * 90000, server))
        c.commit()


def _whose():
    with closing(tautulli.hdb()) as c:
        return dict(c.execute("SELECT row_id, user_id FROM plays"))


def _mario(client):
    """The backup has another mario: today's has a photo, a ratings file and plays."""
    post(client, "/api/users", {"username": "mario", "password": "Passw0rd!y"})
    _made("2025-01-01T00:00:00+00:00")
    blob = backups.export_full()
    _made("2026-06-01T00:00:00+00:00")
    files = [routes_me._avatar_base("mario") + ".png", ratesync.path_of("mario")]
    for f in files:
        _write(f, PNG)
    _play(77, "rv:mario")
    return blob, files


def test_a_restore_that_fails_gives_back_the_things_of_todays_account(client, full, monkeypatch):  # noqa: F811
    blob, files = _mario(client)
    monkeypatch.setattr(fullbackup, "put_in", _boom)
    assert _import(client, blob).status_code == 400
    assert all(os.path.exists(f) for f in files) and _whose() == {77: "rv:mario"}


def test_things_that_cannot_all_be_moved_stay(client, full, monkeypatch):  # noqa: F811
    blob, files = _mario(client)
    from reviewarr import playlog
    monkeypatch.setattr(playlog, "mark_dups", _boom)
    monkeypatch.setattr(fullbackup, "put_in", lambda *a: None)
    assert _import(client, blob).json["ok"]
    assert all(os.path.exists(f) for f in files) and _whose() == {77: "rv:mario"}


def _channel():
    with db() as c:
        cid = c.execute("INSERT INTO channels (owner, name, kind, secret) VALUES (?, 'y', 'discord', ?)",
                        (OWNER, secretbox.encrypt("discord://1/b/", name=secretbox.for_channel(OWNER)))).lastrowid
        c.commit()
    path = os.path.join(notify.ICON_DIR, "%d.png" % cid)
    _write(path, PNG)
    return path


def test_the_picture_of_a_newer_channel_goes_only_when_the_restore_is_done(client, full, monkeypatch):  # noqa: F811
    blob = backups.export_full()
    icon = _channel()
    with monkeypatch.context() as m:
        m.setattr(fullbackup, "put_in", _boom)
        assert not _import(client, blob).json["ok"] and os.path.exists(icon)
    assert _import(client, blob).json["ok"] and not os.path.exists(icon)


def _here():
    return settings.integ("plex_url"), secretbox.get_secret("plex_token")


def _two_servers():
    settings.update_section("integrations", plex_url="http://192.168.1.50:32400")
    secretbox.set_secret("plex_token", "token-of-the-backup")
    blob = backups.export_full()
    settings.update_section("integrations", plex_url="http://192.168.1.10:32400")
    secretbox.set_secret("plex_token", "token-of-today")
    return blob


def test_undoing_a_full_restore_brings_back_the_addresses_with_the_keys(client, full):  # noqa: F811
    blob = _two_servers()
    saved = _import(client, blob).json["saved_as"]
    assert _here() == ("http://192.168.1.50:32400", "token-of-the-backup")
    s = post(client, "/api/backups/check", {"name": saved}).json["summary"]
    assert s["settings"] and [x["then"] for x in s["integrations"] if x["key"] == "plex_url"] == ["192.168.1.10:32400"]
    again = post(client, "/api/backups/restore", {"name": saved, "password": OWNER_PW}).json
    assert again["ok"] and _here() == ("http://192.168.1.10:32400", "token-of-today")
    assert post(client, "/api/backups/restore", {"name": again["saved_as"], "password": OWNER_PW}).json["ok"]   # and the undo too
    assert _here() == ("http://192.168.1.50:32400", "token-of-the-backup")


def test_an_undo_that_fails_changes_nothing(client, full, monkeypatch):  # noqa: F811
    saved = _import(client, _two_servers()).json["saved_as"]
    was, real = _here(), backups._take_settings
    monkeypatch.setattr(backups, "_take_settings", _boom)
    assert not post(client, "/api/backups/restore", {"name": saved, "password": OWNER_PW}).json["ok"]
    monkeypatch.setattr(backups, "_take_settings", real)
    assert _here() == was


def test_a_copy_changed_by_others_brings_no_settings(client, full):  # noqa: F811
    saved = _import(client, _two_servers()).json["saved_as"]
    os.remove(backups.backup_path(saved) + backups.SIG_EXT)
    s = post(client, "/api/backups/check", {"name": saved}).json["summary"]
    assert not s.get("settings")
    r = post(client, "/api/backups/restore", {"name": saved, "password": OWNER_PW, "unsigned_ok": True, "fingerprint": s["fingerprint"]})
    assert r.json["ok"] and settings.integ("plex_url") == "http://192.168.1.50:32400"


def test_the_settings_kept_go_with_their_copy(client, full):  # noqa: F811
    saved = _import(client, _two_servers()).json["saved_as"]
    assert os.path.exists(backups._undo_path(saved))
    backups.prune_backups(9)
    assert os.path.exists(backups._undo_path(saved))
    os.remove(backups.backup_path(saved))
    backups.prune_backups(9)
    assert not os.path.exists(backups._undo_path(saved))


@pytest.mark.parametrize("fails", [True, False])
def test_the_plays_of_todays_silo_return(client, full, monkeypatch, fails):  # noqa: F811
    settings.update_section("integrations", silo_url="http://192.168.1.50:8080")
    settings.update_section("siloserver", at="")
    _play(5, "silo:1", "silo")
    blob = backups.export_full()
    with closing(tautulli.hdb()) as c:
        c.execute("DELETE FROM plays")
        c.commit()
    settings.update_section("integrations", silo_url="http://192.168.1.10:8080")
    settings.update_section("siloserver", at="")
    _play(6, "silo:1", "silo")
    if fails:
        monkeypatch.setattr(fullbackup, "put_in", _boom)
        assert not _import(client, blob).json["ok"]
    else:
        r = _import(client, blob).json
        now_ = _whose()
        assert r["ok"] and now_[5] == "silo:1" and 6 not in now_ and len(now_) == 2
        assert post(client, "/api/backups/restore", {"name": r["saved_as"], "password": OWNER_PW}).json["ok"]
    got = _whose()
    assert got[6] == "silo:1" and list(got.values()).count("silo:1") == 1


# ---------------------------------------------------------------- what a full backup may hold
def _again(blob, change):
    """The same backup with other files inside, locked again."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    lock, m = AESGCM(backups._backup_key(secretbox.master_key())), backups.MAGIC2
    old, out = zipfile.ZipFile(io.BytesIO(lock.decrypt(blob[len(m):len(m) + 12], blob[len(m) + 12:], m))), io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for i in old.infolist():
            z.writestr(i.filename, change(i.filename, old.read(i.filename)))
        change(z, None)
    return m + b"0" * 12 + lock.encrypt(b"0" * 12, out.getvalue(), m)


def test_a_history_that_runs_its_own_sql_is_refused(client, full, tmp_path):  # noqa: F811
    full.fill()

    def trigger(name, data):
        if name != "history.db":
            return data
        p = str(tmp_path / "h.db")
        _write(p, data)
        with closing(sqlite3.connect(p)) as c:
            c.execute("CREATE TRIGGER t AFTER INSERT ON plays BEGIN DELETE FROM plays; END")
            c.commit()
        with open(p, "rb") as f:
            return f.read()
    blob = _again(backups.export_full(), trigger)
    post(client, "/api/users", {"username": "later", "password": "Passw0rd!y"})
    r = _import(client, blob)
    assert not r.json["ok"] and _ids() == [1, 2]
    with db() as c:
        assert c.execute("SELECT 1 FROM users WHERE username = 'later'").fetchone()


def test_two_files_of_the_same_name_are_refused(client, full):  # noqa: F811
    def twice(name, data):
        if data is None:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                name.writestr("kind_override.json", b"{}")
        return data
    full.fill()
    r = _import(client, _again(backups.export_full(), twice))
    assert not r.json["ok"] and "not a Reviewarr full backup" in r.json["msg"]


def test_a_large_database_that_can_be_exported_can_be_restored(client, full, monkeypatch):  # noqa: F811
    monkeypatch.setattr(fullbackup, "MOST_BYTES", os.path.getsize(DB_PATH) - 1000)
    assert _import(client, backups.export_full()).json["ok"]


def test_a_job_of_the_background_cannot_write_while_the_database_is_changed(client, monkeypatch):
    name, real, said = backups.make_backup("manual"), backups.ready, []

    def job():
        try:
            with closing(sqlite3.connect(DB_PATH, timeout=0.2)) as c:
                c.execute("INSERT INTO notes (owner, ref, body, updated, created) VALUES (?, 'x', 'lost', '', '')", (OWNER,))
                c.commit()
            said.append("written")
        except sqlite3.OperationalError as e:
            said.append(str(e))

    def during(path):
        t = threading.Thread(target=job)
        t.start()
        t.join()
        return real(path)
    monkeypatch.setattr(backups, "ready", during)
    assert post(client, "/api/backups/restore", {"name": name, "password": OWNER_PW}).json["ok"]
    assert said == ["database is locked"]
