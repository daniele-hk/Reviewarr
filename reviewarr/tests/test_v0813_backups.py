"""0.8.13 (hardening): daily backups are signed with a key derived from the master key. A database planted or changed
in the backup folder is shown to the admin (accounts, admins that do not exist today) and restored only after an
explicit confirmation of that same file. A full backup is previewed before the password is asked."""
import io
import os
import shutil
import sqlite3
from contextlib import closing

from conftest import OWNER, OWNER_PW, login, new_client, post
from reviewarr import auth, backups


def _user(client, name="guest"):
    post(client, "/api/users", {"username": name, "password": "Passw0rd!x", "role": "user"})
    u = new_client(client)
    login(u, name, "Passw0rd!x")
    return u


def _plant(name, admin="intruder"):
    """What an attacker who can only write into the backup folder does: a copy of a real backup with an extra admin,
    saved under a backup name and without a valid signature."""
    folder, _ = backups.backup_dir()
    src = os.path.join(folder, name)
    planted = "reviews-20990101-000000.db"
    dest = os.path.join(folder, planted)
    shutil.copyfile(src, dest)
    with closing(sqlite3.connect(dest)) as c:
        cols = [r[1] for r in c.execute("PRAGMA table_info(users)")]
        row = dict(zip(cols, c.execute("SELECT * FROM users WHERE username = ?", (OWNER,)).fetchone()))
        row.update(username=admin, role="admin")
        c.execute("INSERT INTO users (%s) VALUES (%s)" % (", ".join(row), ", ".join("?" * len(row))), list(row.values()))
        c.commit()
    return planted, dest


def _admin(client, name):
    assert post(client, "/api/users", {"username": name, "password": "Passw0rd!x", "role": "user"}).json["ok"]
    assert post(client, "/api/users/role", {"username": name, "role": "admin", "password": OWNER_PW}).json["ok"]


def _admins():
    return {u["username"] for u in auth.users_list() if u.get("role") == "admin"}


def test_backups_are_signed_and_signature_is_checked(client):
    name = post(client, "/api/backups/run").json["name"]
    path = backups.backup_path(name)
    assert os.path.isfile(path + backups.SIG_EXT)
    assert backups._signed(path, path + backups.SIG_EXT)
    row = next(f for f in client.get("/api/backups").json["backups"] if f["name"] == name)
    assert row["signed"] is True
    r = post(client, "/api/backups/check", {"name": name}).json
    assert r["ok"] and r["signed"] and r["summary"]["new_admins"] == [] and r["summary"]["users_total"] == 1
    # a signed backup restores as before, with no extra confirmation
    r = post(client, "/api/backups/restore", {"name": name, "password": OWNER_PW}).json
    assert r["ok"], r


def test_planted_backup_needs_confirmation_of_that_file(client):
    name = post(client, "/api/backups/run").json["name"]
    planted, dest = _plant(name)
    shutil.copyfile(backups.backup_path(name) + backups.SIG_EXT, dest + backups.SIG_EXT)   # someone else's signature
    c = post(client, "/api/backups/check", {"name": planted}).json
    assert c["ok"] and c["signed"] is False and "intruder" in c["summary"]["new_admins"] and c["msg"]
    assert next(f for f in client.get("/api/backups").json["backups"] if f["name"] == planted)["signed"] is True  # claimed only
    # the password alone is not enough: 409 with what it holds, and nothing changes
    r = post(client, "/api/backups/restore", {"name": planted, "password": OWNER_PW})
    assert r.status_code == 409 and r.json["unsigned"] and "intruder" in r.json["summary"]["new_admins"]
    assert "intruder" not in _admins()
    # unsigned_ok without the fingerprint of the file the admin saw is refused too
    r = post(client, "/api/backups/restore", {"name": planted, "password": OWNER_PW, "unsigned_ok": True})
    assert r.status_code == 409 and "intruder" not in _admins()
    r = post(client, "/api/backups/restore", {"name": planted, "password": OWNER_PW, "unsigned_ok": "true",
                                              "fingerprint": c["summary"]["fingerprint"]})
    assert r.status_code == 409 and "intruder" not in _admins()   # only a real true counts
    # the file changed after the admin looked at it: refused
    with closing(sqlite3.connect(dest)) as db:
        db.execute("UPDATE users SET username = 'intruder2' WHERE username = 'intruder'")
        db.commit()
    r = post(client, "/api/backups/restore", {"name": planted, "password": OWNER_PW, "unsigned_ok": True,
                                              "fingerprint": c["summary"]["fingerprint"]})
    assert r.status_code == 409 and not ({"intruder", "intruder2"} & _admins())
    # seen and confirmed: restored
    c = post(client, "/api/backups/check", {"name": planted}).json
    r = post(client, "/api/backups/restore", {"name": planted, "password": OWNER_PW, "unsigned_ok": True,
                                              "fingerprint": c["summary"]["fingerprint"]}).json
    assert r["ok"], r
    assert "intruder2" in _admins()


def test_link_is_never_a_signature(client, tmp_path):
    name = post(client, "/api/backups/run").json["name"]
    path = backups.backup_path(name)
    real = tmp_path / "real.sig"
    shutil.copyfile(path + backups.SIG_EXT, real)
    os.remove(path + backups.SIG_EXT)
    try:
        os.symlink(str(real), path + backups.SIG_EXT)
    except (OSError, NotImplementedError):
        import pytest
        pytest.skip("symlinks are not available here")
    assert not backups._signed(path, path + backups.SIG_EXT)
    assert post(client, "/api/backups/check", {"name": name}).json["signed"] is False


def test_check_is_admin_only_and_safe(client):
    anon = new_client(client)   # not the anon fixture: it would start a fresh installation
    name = post(client, "/api/backups/run").json["name"]
    assert post(anon, "/api/backups/check", {"name": name}).status_code == 401
    guest = _user(client)
    r = post(guest, "/api/backups/check", {"name": name})
    assert r.status_code == 403 and "summary" not in r.json
    assert post(client, "/api/backups/check", {"name": "../../etc/passwd"}).status_code == 404
    assert post(client, "/api/backups/check", {"name": "reviews-20990101-000001.db"}).status_code == 404
    # a damaged file is refused, not summarised
    folder, _ = backups.backup_dir()
    with open(os.path.join(folder, "reviews-20990101-000002.db"), "wb") as f:
        f.write(b"not a database at all" * 100)
    assert post(client, "/api/backups/check", {"name": "reviews-20990101-000002.db"}).status_code == 400


def test_planted_triggers_are_refused_at_check(client):
    name = post(client, "/api/backups/run").json["name"]
    planted, dest = _plant(name)
    with closing(sqlite3.connect(dest)) as c:
        c.execute("CREATE TRIGGER t AFTER INSERT ON reviews BEGIN DELETE FROM users; END")
        c.commit()
    assert post(client, "/api/backups/check", {"name": planted}).status_code == 400
    r = post(client, "/api/backups/restore", {"name": planted, "password": OWNER_PW, "unsigned_ok": True})
    assert r.status_code in (400, 409) and "intruder" not in _admins()


def test_pruning_removes_signatures(client):
    for _ in range(3):
        backups.make_backup()
    folder, _ = backups.backup_dir()
    orphan = os.path.join(folder, "reviews-20000101-000000.db" + backups.SIG_EXT)
    with open(orphan, "w") as f:
        f.write("x")
    backups.prune_backups(1)
    dbs = [n for n in os.listdir(folder) if n.endswith(".db")]
    sigs = [n for n in os.listdir(folder) if n.endswith(backups.SIG_EXT)]
    assert len(dbs) == 1 and sigs == [dbs[0] + backups.SIG_EXT]


def _import(c, blob, **f):
    return c.post("/api/backups/import", data=dict(file=(io.BytesIO(blob), "b.rvbk"), **f), headers={"X-CSRF-Token": c.csrf})


def test_full_import_preview_changes_nothing(client):
    post(client, "/api/settings/integrations", {"values": {"tautulli_url": "http://tt-old:8181"}})
    blob = post(client, "/api/backups/export", {"password": OWNER_PW}).data
    post(client, "/api/settings/integrations", {"values": {"tautulli_url": "http://tt-new:8181"}})
    _admin(client, "later")
    before = _admins()
    r = _import(client, blob, preview="1")   # no password: it only opens the file
    assert r.status_code == 200 and r.json["ok"], r.json
    p = r.json["preview"]
    assert p["users_total"] == 1 and p["other_key"] is False and p["made"]
    assert {"key": "tautulli_url", "now": "tt-new:8181", "then": "tt-old:8181"} in p["integrations"]
    assert "fingerprint" not in p
    assert _admins() == before   # nothing replaced
    assert client.get("/api/settings").json["tautulli"]["url"] == "http://tt-new:8181"
    res = client.get("/api/backups").json["config"].get("result") or {}
    assert res.get("what") != "import"   # a preview is not recorded as a restore
    # the real restore still needs the password
    assert _import(client, blob).status_code == 403


def test_full_import_preview_shows_admins_that_do_not_exist_today(client):
    _admin(client, "gone")
    blob = post(client, "/api/backups/export", {"password": OWNER_PW}).data
    from reviewarr.db import db
    with db() as c:   # the admin is removed after the backup was made
        c.execute("DELETE FROM users WHERE username = 'gone'")
        c.commit()
    p = _import(client, blob, preview="1").json["preview"]
    assert p["new_admins"] == ["gone"] and {"username": "gone", "role": "admin"} in p["users"]


def test_full_import_preview_admin_only_and_throttled(client):
    anon = new_client(client)
    blob = post(client, "/api/backups/export", {"password": OWNER_PW}).data
    assert _import(anon, blob, preview="1").status_code == 401
    guest = _user(client)
    r = _import(guest, blob, preview="1")
    assert r.status_code == 403 and "preview" not in r.json
    # a wrong master key in a preview counts like one in a restore: guessing is slowed down
    auth._att.clear()
    codes = [_import(client, backups.MAGIC2 + os.urandom(64), preview="1", master_key="guess-%d" % i).status_code
             for i in range(8)]
    assert 429 in codes, codes
    auth._att.clear()
