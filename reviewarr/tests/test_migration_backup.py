import io
import json
import os
import sqlite3
from contextlib import closing

from conftest import OWNER_PW, TMP, post
from reviewarr import ai, backups, secretbox
from reviewarr.db import db, init_db


def test_upgrade_old_database(tmp_path):
    """A reviews.db written by the old imdb-plex-sync app is upgraded in place, nothing is lost."""
    path = str(tmp_path / "old.db")
    with closing(sqlite3.connect(path)) as c:
        c.execute("CREATE TABLE users (username TEXT PRIMARY KEY COLLATE NOCASE, pw TEXT NOT NULL, created TEXT NOT NULL)")
        c.execute("""CREATE TABLE reviews (owner TEXT NOT NULL DEFAULT '' COLLATE NOCASE, ref TEXT NOT NULL, level TEXT, label TEXT, imdb TEXT,
                     plex_key TEXT, title TEXT, body TEXT, rating REAL, created TEXT, updated TEXT, genres TEXT DEFAULT '', PRIMARY KEY (owner, ref))""")
        c.execute("CREATE TABLE seen (owner TEXT COLLATE NOCASE, key TEXT, at TEXT, PRIMARY KEY (owner, key))")
        c.execute("CREATE TABLE tags (owner TEXT COLLATE NOCASE, ref TEXT, tag TEXT COLLATE NOCASE, PRIMARY KEY (owner, ref, tag))")
        c.execute("INSERT INTO users VALUES ('morgan', 'hash', '2025-01-01')")
        c.execute("INSERT INTO reviews VALUES ('morgan','tt1','movie','Old (2020)','tt1','5','Title','Body',8,'2025-01-01','2025-01-01','Drama')")
        c.commit()
    init_db(path)
    init_db(path)   # running twice is harmless
    with closing(sqlite3.connect(path)) as c:
        assert c.execute("SELECT role, epoch, mfa_enabled FROM users").fetchone() == ("admin", 0, 0)
        assert c.execute("SELECT title, rating FROM reviews").fetchone() == ("Title", 8)
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"drafts", "prefs", "secrets"} <= tables


def test_master_key_added_later(client):
    secretbox.set_secret("tmdb_key", "stored-with-file-key")
    os.environ["REVIEWARR_MASTER_KEY"] = "added-later-master-key-long-enough-32"
    try:
        secretbox.clear_cache()
        assert secretbox.rekey() == 1
        assert secretbox.get_secret("tmdb_key") == "stored-with-file-key"
        assert secretbox.rekey() == 0
    finally:
        os.environ.pop("REVIEWARR_MASTER_KEY", None)
        secretbox.clear_cache()


def test_legacy_assistant_settings(client):
    ai.migrate_legacy("", {"language": "English", "project_url": "https://claude.ai/project/xyz", "style": "My old rules."})
    p = ai.ai_prefs("")
    assert p["link"] == "https://claude.ai/project/xyz" and p["instructions"] == "My old rules."
    assert p["min_chars"] == 800 and p["max_chars"] == 2000


def test_local_backup_and_restore(client):
    from reviewarr import library
    ref = library.lib["items"]["102"]["ref"]
    post(client, "/api/reviews", {"ref": ref, "key": "102", "title": "Keep me", "body": "B", "rating": 8})
    name = post(client, "/api/backups/run").json["name"]
    post(client, "/api/reviews/delete", {"ref": ref})
    assert client.get("/api/reviews").json["reviews"] == []
    r = post(client, "/api/backups/restore", {"name": name, "password": OWNER_PW}).json
    assert r["ok"] and "prerestore" in r["saved_as"]
    assert client.get("/api/reviews").json["reviews"][0]["title"] == "Keep me"
    assert post(client, "/api/backups/restore", {"name": "../../etc/passwd", "password": OWNER_PW}).status_code == 404


def test_full_backup_roundtrip_with_other_master_key(client):
    from reviewarr import library
    post(client, "/api/settings/integrations", {"secrets": {"tmdb_key": "tmdb-secret-key-1"}, "values": {"tautulli_url": "http://tt:8181"}})
    ref = library.lib["items"]["105"]["ref"]
    post(client, "/api/reviews", {"ref": ref, "key": "105", "title": "Portable", "body": "B", "rating": 9})
    blob = post(client, "/api/backups/export", {"password": OWNER_PW}).data
    assert blob.startswith(backups.MAGIC2) and b"Portable" not in blob and b"tmdb-secret-key-1" not in blob
    old_master = open(os.path.join(TMP, "master.key")).read().strip()
    assert old_master.encode() not in blob

    # same installation: restores without anything else
    assert client.post("/api/backups/import", data={"file": (io.BytesIO(blob), "b.rvbk"), "password": OWNER_PW}, headers={"X-CSRF-Token": client.csrf}).json["ok"]

    # simulate a brand new install: other master key, empty database
    os.environ["REVIEWARR_MASTER_KEY"] = "a-completely-different-master-key"
    try:
        secretbox.clear_cache()
        with db() as c:
            c.execute("DELETE FROM reviews"); c.execute("DELETE FROM secrets"); c.commit()
        os.remove(os.path.join(TMP, "settings.json"))
        bad = client.post("/api/backups/import", data={"file": (io.BytesIO(blob), "b.rvbk"), "password": OWNER_PW}, headers={"X-CSRF-Token": client.csrf})
        assert bad.status_code == 400 and "master key" in bad.json["msg"]
        bad = client.post("/api/backups/import", data={"file": (io.BytesIO(blob), "b.rvbk"), "password": OWNER_PW, "master_key": "not-the-key-at-all"},
                          headers={"X-CSRF-Token": client.csrf})
        assert bad.status_code == 400
        ok = client.post("/api/backups/import", data={"file": (io.BytesIO(blob), "b.rvbk"), "password": OWNER_PW, "master_key": old_master},
                         headers={"X-CSRF-Token": client.csrf})
        assert ok.json["ok"], ok.json
        assert client.get("/api/reviews").json["reviews"][0]["title"] == "Portable"
        assert secretbox.get_secret("tmdb_key") == "tmdb-secret-key-1"   # re-encrypted with the new key
        assert client.get("/api/settings").json["tautulli"]["url"] == "http://tt:8181"
    finally:
        os.environ.pop("REVIEWARR_MASTER_KEY", None)
        secretbox.clear_cache()


def _v1_blob(passphrase):
    """A full backup as version 0.2.0 wrote it (passphrase, master key inside)."""
    import base64
    import json
    import secrets as s
    import sqlite3 as sq
    import tempfile
    import zipfile
    from contextlib import closing as cl
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from reviewarr.util import DB_PATH
    buf = io.BytesIO()
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, "reviews.db")
        with cl(sq.connect(DB_PATH)) as a, cl(sq.connect(p)) as b:
            a.backup(b)
        with zipfile.ZipFile(buf, "w") as z:
            z.write(p, "reviews.db")
            z.writestr("master.key", base64.b64encode(secretbox.master_key()).decode())
            z.writestr("settings.json", json.dumps({}))
    salt, nonce = s.token_bytes(16), s.token_bytes(12)
    return backups.MAGIC + salt + nonce + AESGCM(backups._kdf(passphrase, salt)).encrypt(nonce, buf.getvalue(), backups.MAGIC)


def test_old_full_backup_is_refused(client):
    # 0.7.0 audit: a 0.2.0 file carries its own key and a passphrase its maker chose, so anyone could forge one
    # (an admin account, settings) without this installation's master key: it is no longer restored
    from reviewarr import library
    ref = library.lib["items"]["102"]["ref"]
    post(client, "/api/reviews", {"ref": ref, "key": "102", "title": "Still here", "body": "B", "rating": 7})
    blob = _v1_blob("old passphrase 123")
    send = lambda **f: client.post("/api/backups/import", data=dict(file=(io.BytesIO(blob), "old.rvbk"), password=OWNER_PW, **f), headers={"X-CSRF-Token": client.csrf})
    for pp in ("", "old passphrase 123"):
        r = send(passphrase=pp)
        assert r.status_code == 400 and "0.2.0" in r.json["msg"] and "no longer" in r.json["msg"]
    assert client.get("/api/reviews").json["reviews"][0]["title"] == "Still here"


def test_backups_need_password_again(anon):
    client = anon
    assert post(client, "/api/users", {"username": "morgan", "password": "supersecret1!"}).json["ok"]
    client.csrf = client.get("/api/auth/status").json["csrf"]
    name = post(client, "/api/backups/run").json["name"]
    for path, extra in (("/api/backups/export", {}), ("/api/backups/download", {"name": name}), ("/api/backups/restore", {"name": name})):
        r = post(client, path, extra)
        assert r.status_code == 403 and r.json["reauth"], path
        r = post(client, path, dict(extra, password="wrong-password1!"))
        assert r.status_code == 403, path
    from reviewarr import auth
    auth._att.clear()
    assert post(client, "/api/backups/export", {"password": "supersecret1!"}).data.startswith(backups.MAGIC2)
    r = post(client, "/api/backups/download", {"name": name, "password": "supersecret1!"})
    assert r.status_code == 200
    r.close()
    blob = post(client, "/api/backups/export", {"password": "supersecret1!"}).data
    r = client.post("/api/backups/import", data={"file": (io.BytesIO(blob), "b.rvbk")}, headers={"X-CSRF-Token": client.csrf})
    assert r.status_code == 403
    auth._att.clear()
