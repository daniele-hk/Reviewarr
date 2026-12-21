"""0.8.13 (hardening), secretbox:
- rekey() deletes data/master.key only when no stored value is left that only that file can read (before, a value
  whose move failed was lost for good);
- restoring a full backup made with another master key keeps two-factor authentication on when its secret cannot be
  read (before, it was switched off silently and the account kept only the password)."""
import json
import os
import sqlite3
import time
from contextlib import closing

import pytest

from conftest import OWNER
from reviewarr import auth, logs, secretbox
from reviewarr.db import db
from reviewarr.util import MASTER_PATH

EXTERNAL = "an-external-master-key-of-32-chars-or-more"


@pytest.fixture()
def external_key():
    secretbox.clear_cache()
    secretbox.master_key()   # data/master.key exists (made on first use)
    yield
    os.environ.pop("REVIEWARR_MASTER_KEY", None)
    secretbox.clear_cache()


def _security_log():
    with closing(logs._conn()) as c:
        return [r[0] for r in c.execute("SELECT msg FROM events WHERE cat = 'security'")]


class _Flaky:
    """db() whose connection refuses the UPDATE of one stored key, like a database locked for a moment."""
    def __init__(self, real, name):
        self.real, self.name = real, name

    def __enter__(self):
        self.c = self.real().__enter__()
        outer = self

        class C:
            def execute(self, sql, args=()):
                if sql.startswith("UPDATE secrets") and args and args[-1] == outer.name:
                    raise sqlite3.OperationalError("database is locked")
                return outer.c.execute(sql, args)

            def commit(self):
                return outer.c.commit()
        return C()

    def __exit__(self, *e):
        return self.c.__exit__(*e)


def test_rekey_keeps_the_old_key_while_a_value_needs_it(client, external_key, monkeypatch):
    secretbox.set_secret("tmdb_key", "tmdb-value-1")
    secretbox.set_secret("omdb_key", "omdb-value-2")
    os.environ["REVIEWARR_MASTER_KEY"] = EXTERNAL
    secretbox.clear_cache()
    real = secretbox.db
    monkeypatch.setattr(secretbox, "db", lambda: _Flaky(real, "omdb_key"))
    assert secretbox.rekey() == 1
    monkeypatch.setattr(secretbox, "db", real)
    assert os.path.exists(MASTER_PATH)   # omdb_key can only be read with it: kept
    assert any("could not be moved to the new master key" in m for m in _security_log())
    # the next start moves it, then the file goes
    assert secretbox.rekey() == 1
    secretbox.clear_cache()
    assert not os.path.exists(MASTER_PATH)
    assert secretbox.get_secret("tmdb_key") == "tmdb-value-1" and secretbox.get_secret("omdb_key") == "omdb-value-2"
    assert secretbox.rekey() == 0


def test_a_value_no_key_can_read_does_not_keep_the_file(client, external_key):
    secretbox.set_secret("tmdb_key", "tmdb-value-1")
    with db() as c:   # encrypted with a key nobody has: the old file would not help it
        c.execute("INSERT INTO secrets (name, value, updated) VALUES ('lost', ?, '')",
                  (secretbox.encrypt("x", secretbox._derive(b"a-key-nobody-has")),))
        c.commit()
    old = secretbox.master_key()
    os.environ["REVIEWARR_MASTER_KEY"] = EXTERNAL
    secretbox.clear_cache()
    new = secretbox.master_key()
    assert secretbox.only_old(old, new) == 1   # tmdb_key only, not the unreadable one
    assert secretbox.rekey() == 1
    assert secretbox.only_old(old, new) == 0 and not os.path.exists(MASTER_PATH)


def _restore_db(rows):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE secrets (name TEXT, value TEXT)")
    conn.execute("CREATE TABLE users (username TEXT, mfa_secret TEXT, mfa_enabled INTEGER)")
    conn.execute("CREATE TABLE channels (id INTEGER, secret TEXT)")
    conn.executemany("INSERT INTO users VALUES (?, ?, ?)", rows)
    return conn


def test_restore_keeps_2fa_on_when_its_secret_cannot_be_read(client):
    old, new, other = (secretbox._derive(k) for k in (b"old-installation", b"this-installation", b"a-third-key"))
    conn = _restore_db([("admin", secretbox.encrypt("JBSWY3DPEHPK3PXP", other), 1),
                        ("bob", secretbox.encrypt("KRSXG5CTMVRXEZLU", old), 1)])
    secretbox.reencrypt_db(conn, old, new)
    rows = dict((u, (s, e)) for u, s, e in conn.execute("SELECT username, mfa_secret, mfa_enabled FROM users"))
    assert rows["admin"][1] == 1 and rows["admin"][0]            # still on, secret kept (fail-closed)
    assert rows["bob"][1] == 1 and secretbox.decrypt(rows["bob"][0], new) == "KRSXG5CTMVRXEZLU"   # moved as before
    assert any("Two-factor authentication of admin" in m and "stays on" in m for m in _security_log())


def test_an_unreadable_2fa_secret_lets_only_recovery_codes_in(client):
    """What the user meets after such a restore: no TOTP code works, a recovery code does (Help › Locked out)."""
    codes, hashes = auth.new_recovery_codes()
    real_secret = "JBSWY3DPEHPK3PXP"
    with db() as c:
        c.execute("UPDATE users SET mfa_enabled = 1, mfa_secret = ?, mfa_last = 0, recovery = ? WHERE username = ?",
                  (secretbox.encrypt(real_secret, secretbox._derive(b"a-third-key")), json.dumps(hashes), OWNER))
        c.commit()
    u = auth.get_user(OWNER)
    step = int(time.time() // 30)
    assert not auth.verify_second_factor(u, auth.totp_at(real_secret, step))
    assert not auth.verify_second_factor(u, "")
    assert auth.verify_second_factor(auth.get_user(OWNER), codes[0])
