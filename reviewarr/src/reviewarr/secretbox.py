"""Encrypted storage for API keys and tokens.

Keys are encrypted with AES-256-GCM. The master key comes from the REVIEWARR_MASTER_KEY variable when set
(recommended: then a copy of the data folder alone cannot reveal anything), otherwise from data/master.key.
Values are write-only for the web UI: no route ever returns them."""
import base64
import contextlib
import hashlib
import os
import secrets as pysecrets
import threading

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .db import db
from .util import DATA, MASTER_PATH, now, register_own, register_secret

# name -> container variable used as a fallback (so existing templates keep working)
SECRET_ENV = {
    "plex_token": "PLEX_TOKEN", "jellyfin_key": "JELLYFIN_API_KEY", "emby_key": "EMBY_API_KEY", "silo_key": "SILO_API_KEY", "tautulli_key": "TAUTULLI_API_KEY", "tracearr_key": "TRACEARR_API_KEY", "tmdb_key": "TMDB_API_KEY",
    "anthropic_key": "ANTHROPIC_API_KEY", "openai_key": "OPENAI_API_KEY", "gemini_key": "GEMINI_API_KEY",
    "compatible_key": "COMPATIBLE_API_KEY", "omdb_key": "OMDB_API_KEY", "mdblist_key": "MDBLIST_API_KEY",
    "radarr_key": "RADARR_API_KEY", "sonarr_key": "SONARR_API_KEY", "mal_client_id": "MAL_CLIENT_ID",
    "trakt_client_id": "TRAKT_CLIENT_ID",
}
_cache = {}


def _derive(raw):
    """The base key from the configured master key (also what full backups carry). Values are not encrypted with it
    directly: each use gets its own sub-key through HKDF (see subkey)."""
    return hashlib.sha256(b"reviewarr-master-v1:" + raw).digest()


def subkey(base, purpose):
    """HKDF-SHA256 sub-key of the base key for one purpose ('secrets', 'cookie'...): a leak of one never reveals another."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=b"reviewarr-hkdf-v2", info=purpose.encode()).derive(base)


MIN_ENV_KEY = 32


class MasterKeyError(RuntimeError):
    pass


def master_source():
    """'file' (REVIEWARR_MASTER_KEY_FILE, safest), 'env' (REVIEWARR_MASTER_KEY) or 'data' (data/master.key)."""
    if os.environ.get("REVIEWARR_MASTER_KEY_FILE", "").strip():
        return "file"
    if os.environ.get("REVIEWARR_MASTER_KEY", "").strip():
        return "env"
    return "data"


def master_text():
    """The master key as text, "" when it is not text: written down with other characters it would open nothing."""
    try:
        t = raw_master().decode("utf-8")
    except UnicodeDecodeError:
        return ""
    return t if t.isprintable() else ""


def raw_master():
    """The master key as configured (bytes). Never generates one when an external source is configured but unreadable."""
    src = master_source()
    if src == "file":
        path = os.environ["REVIEWARR_MASTER_KEY_FILE"].strip()
        try:
            with open(path, "rb") as f:
                raw = f.read().strip()
        except OSError:
            raw = b""
        if len(raw) < 16:
            raise MasterKeyError("The master key file is missing, unreadable or too short")
        return raw
    if src == "env":
        raw = os.environ["REVIEWARR_MASTER_KEY"].strip().encode()
        if len(raw) < MIN_ENV_KEY:
            raise MasterKeyError("REVIEWARR_MASTER_KEY must be at least %d characters" % MIN_ENV_KEY)
        return raw
    try:
        with open(MASTER_PATH, "rb") as f:
            raw = f.read().strip()
        if raw:
            return raw
    except FileNotFoundError:
        pass
    except OSError:   # it is there but cannot be read now: another key in its place would lose every stored value
        raise MasterKeyError("data/master.key cannot be read: check the permissions of the data folder") from None
    raw = base64.b64encode(pysecrets.token_bytes(32))
    os.makedirs(DATA, exist_ok=True)
    fd = os.open(MASTER_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(raw)
    return raw


def master_key():
    return _derive(raw_master())


def master_ok():
    try:
        raw_master()
        return True
    except MasterKeyError:
        return False


BOUND = "v2:n:"   # 0.9.8: a value that opens only under the name it was stored with (the plain "v2:" opened in any row)


def for_secret(name):
    return "secrets:" + str(name)


def for_mfa(username):
    return "mfa:" + str(username).lower()


def for_channel(owner):
    return "channel:" + str(owner).lower()


def _aad(name):
    return b"reviewarr:" + name.encode()


def encrypt(plain, key=None, name=""):
    """AES-256-GCM with the 'secrets' HKDF sub-key ("v2:"). key is the base key (default: the current one). name: the
    row it belongs to (for_secret, for_mfa, for_channel): copied to another row, as in a changed backup, it does not open."""
    nonce = pysecrets.token_bytes(12)
    ct = AESGCM(subkey(key or master_key(), "secrets")).encrypt(nonce, plain.encode(), _aad(name) if name else b"reviewarr")
    return (BOUND if name else "v2:") + base64.b64encode(nonce + ct).decode()


def decrypt(token, key=None, name=""):
    """Reads what encrypt() writes, and the older values: "v2:" without a name, "v1:" (encrypted with the base key
    itself, before 0.6.0)."""
    if not token or token[:3] not in ("v1:", "v2:"):
        raise ValueError("unknown format")
    base, bound = key or master_key(), token.startswith(BOUND)
    blob = base64.b64decode(token[len(BOUND) if bound else 3:])
    k = subkey(base, "secrets") if token.startswith("v2:") else base
    return AESGCM(k).decrypt(blob[:12], blob[12:], _aad(name) if bound else b"reviewarr").decode()


def upgrade_v1(conn=None):
    """Ties the values written before 0.9.8 to their row (and moves those before 0.6.0 to the HKDF sub-key). Returns
    how many. conn: another database (a backup about to be restored)."""
    if not master_ok():
        return 0
    if conn is not None:
        return _upgrade(conn)
    with db() as c:
        n = _upgrade(c)
        c.commit()
    clear_cache()
    return n


def _upgrade(c):
    n = 0
    for table, keycol, valcol, (k, val), name in _stored_rows(c):
        if not val or val.startswith(BOUND):
            continue
        try:
            c.execute("UPDATE %s SET %s = ? WHERE %s = ?" % (table, valcol, keycol), (encrypt(decrypt(val), name=name), k))  # nosec B608 (fixed names)
            n += 1
        except Exception:  # noqa: BLE001  unreadable with this key: left as it is
            pass
    return n


def lost_in(conn, key=None):
    """How many keys (and two-factor secrets) of a database cannot be opened with this master key: made before it changed."""
    n = 0
    for _t, _k, _v, (_name, val), name in _stored_rows(conn):
        try:
            if val:
                decrypt(val, key, name=name) if key else decrypt(val, name=name)
        except Exception:  # noqa: BLE001
            n += 1
    return n


def drop_loose(conn, key=None):
    """A database made since 0.9.8 holds only values tied to their row. One that has them and also loose ones was
    changed by hand: the loose ones are emptied (a restored key could otherwise be somebody else's, moved there).
    2FA stays on, as when it cannot be read. Returns how many. key: the master key of the backup. A value it does not open
    is only an old key nobody can read any more (0.9.8): it is no use to anybody, and no sign of a change."""
    rows = [r for r in _stored_rows(conn) if r[3][1]]
    if not any(r[3][1].startswith(BOUND) for r in rows):
        return 0   # an older backup

    def opens(val, name):
        try:
            return decrypt(val, key, name) is not None
        except Exception:  # noqa: BLE001
            return False
    loose = [r for r in rows if not r[3][1].startswith(BOUND) and opens(r[3][1], r[4])]
    for table, keycol, valcol, (k, _val), _name in loose:
        conn.execute("UPDATE %s SET %s = ? WHERE %s = ?" % (table, valcol, keycol), ("v2:refused", k))  # nosec B608 (fixed names)
    return len(loose)


_change = {"n": 0}
_change_lock = threading.Lock()


def set_secret(name, value):
    value = (value or "").strip()
    with db() as c:
        if value:
            c.execute("INSERT INTO secrets (name, value, updated) VALUES (?,?,?) ON CONFLICT(name) DO UPDATE SET "
                      "value = excluded.value, updated = excluded.updated", (name, encrypt(value, name=for_secret(name)), now()))
        else:
            c.execute("DELETE FROM secrets WHERE name = ?", (name,))
        c.commit()
    with _change_lock:
        _change["n"] += 1
        _cache.pop(name, None)
    _mask(name, value)


def _mask(name, value):
    """Never in a log line: a user's own AI key in what their requests write, the others everywhere (util.register_own)."""
    (register_own if name.startswith("aikey:") else register_secret)(value)


def _stored(name):
    if _held["by"]:   # 0.9.8: a full backup is coming back: nobody else gets a key, and none is remembered
        return "" if _held["by"] != threading.get_ident() else _read(name)
    if name in _cache:
        if name.startswith("aikey:"):
            register_own(_cache[name])
        return _cache[name]
    seen = _change["n"]
    val = _read(name)
    with _change_lock:
        if seen == _change["n"]:   # else a key was changed or removed meanwhile: what was read may be the old one
            _cache[name] = val
    return val


def _read(name):
    with db() as c:
        r = c.execute("SELECT value FROM secrets WHERE name = ?", (name,)).fetchone()
    val = ""
    if r:
        try:
            val = decrypt(r[0], name=for_secret(name))
        except Exception:  # noqa: BLE001  wrong master key, or a value moved here from another row: behave as if not set
            val = ""
    _mask(name, val)
    return val


_held = {"by": 0}


@contextlib.contextmanager
def held():
    """While a full backup comes back, its keys are there before its addresses: for everybody else no key is set, so none
    is sent to the address of another server."""
    _held["by"] = threading.get_ident()
    clear_cache()
    try:
        yield
    finally:
        _held["by"] = 0
        clear_cache()


def get_secret(name):
    """Stored value, else the container variable, else ''."""
    val = _stored(name)
    if val:
        return val
    env = os.environ.get(SECRET_ENV.get(name, ""), "").strip() if name in SECRET_ENV else ""
    register_secret(env)
    return env


def secret_source(name):
    """'app' (set in Settings), 'env' (container variable) or '' (not configured). Never the value."""
    if _stored(name):
        return "app"
    if name in SECRET_ENV and os.environ.get(SECRET_ENV[name], "").strip():
        return "env"
    return ""


def clear_cache():
    with _change_lock:
        _change["n"] += 1   # 0.9.8: a read that began before does not put the old value back
        _cache.clear()


def _move_key(val, old_key, new_key, name):
    """A loose value (before 0.9.8) stays loose: upgrade_v1 ties it afterwards."""
    return encrypt(decrypt(val, old_key, name), new_key, name if val.startswith(BOUND) else "")


def reencrypt_db(conn, old_key, new_key):
    """Used when restoring a backup that was made with another master key."""
    rows = conn.execute("SELECT name, value FROM secrets").fetchall()
    for name, val in rows:
        try:
            conn.execute("UPDATE secrets SET value = ? WHERE name = ?", (_move_key(val, old_key, new_key, for_secret(name)), name))
        except Exception:  # noqa: BLE001
            conn.execute("DELETE FROM secrets WHERE name = ?", (name,))
    stuck = []
    for r in conn.execute("SELECT username, mfa_secret FROM users WHERE mfa_secret != ''").fetchall():
        try:
            conn.execute("UPDATE users SET mfa_secret = ? WHERE username = ?", (_move_key(r[1], old_key, new_key, for_mfa(r[0])), r[0]))
        except Exception:  # noqa: BLE001
            # 0.8.13 (hardening): it stays on (fail-closed). Before, it was switched off and the account kept only the
            # password, silently. The user signs in with a recovery code, or an admin resets it (Help › Locked out).
            stuck.append(str(r[0])[:64])
    if stuck:
        from .logs import log
        log("security", "Two-factor authentication of %s could not be read with the backup's master key: it stays on. "
            "Sign in with a recovery code, or have it reset (Settings › Users, or --reset-2fa)" % ", ".join(stuck[:20]), "warn",
            user="", ip="")
    try:
        rows = conn.execute("SELECT id, secret, owner FROM channels").fetchall()
    except Exception:  # noqa: BLE001  a backup made before notifications existed
        rows = []
    for cid, val, who in rows:
        try:
            conn.execute("UPDATE channels SET secret = ? WHERE id = ?", (_move_key(val, old_key, new_key, for_channel(who)), cid))
        except Exception:  # noqa: BLE001  unreadable: the channel has to be added again
            conn.execute("DELETE FROM channels WHERE id = ?", (cid,))


def _file_key():
    try:
        with open(MASTER_PATH, "rb") as f:
            raw = f.read().strip()
        return _derive(raw) if raw else None
    except OSError:
        return None


def _stored_rows(c):
    """[(table, key column, value column, (key, value), the name the value is tied to)]"""
    rows = [("secrets", "name", "value", r, for_secret(r[0])) for r in c.execute("SELECT name, value FROM secrets").fetchall()]
    rows += [("users", "username", "mfa_secret", r, for_mfa(r[0])) for r in c.execute("SELECT username, mfa_secret FROM users WHERE mfa_secret != ''").fetchall()]
    rows += [("channels", "id", "secret", r[:2], for_channel(r[2])) for r in c.execute("SELECT id, secret, owner FROM channels").fetchall()]
    return rows


def _readable(val, key, name):
    try:
        decrypt(val, key, name)
        return True
    except Exception:  # noqa: BLE001
        return False


def unreadable():
    """How many stored values the current master key cannot open: all of them when there is no key. More than 0 usually
    means the container was reinstalled without its master key file (a new key is then made in the data folder)."""
    with db() as c:
        vals = [(val, name) for *_x, (_k, val), name in _stored_rows(c) if val and val[:3] in ("v1:", "v2:")]
    if not vals:
        return 0
    try:
        key = master_key()
    except MasterKeyError:
        return len(vals)
    return sum(1 for val, name in vals if not _readable(val, key, name))


def only_old(old, new):
    """How many stored values can still be read only with the old key (data/master.key)."""
    with db() as c:
        return sum(1 for *_x, (_k, val), name in _stored_rows(c) if not _readable(val, new, name) and _readable(val, old, name))


def rekey():
    """An external master key (file or variable) added after keys were stored with data/master.key:
    move everything to the new key, then delete data/master.key so the data folder alone reveals nothing.
    0.8.13 (hardening): the file is deleted only when no value is left that only it can read (checked again after the
    move); otherwise it is kept and the move is tried again at the next start."""
    if master_source() == "data" or not master_ok():
        return 0
    if master_source() == "file":
        try:
            if os.path.samefile(os.environ["REVIEWARR_MASTER_KEY_FILE"].strip(), MASTER_PATH):
                return 0   # the configured file IS data/master.key: it stays
        except OSError:
            pass
    old, new = _file_key(), master_key()
    if not old:
        return 0
    if old == new:
        try:
            os.remove(MASTER_PATH)
        except OSError:
            pass
        return 0
    moved = 0
    with db() as c:
        for table, keycol, valcol, (k, val), name in _stored_rows(c):
            if _readable(val, new, name):
                continue
            try:
                c.execute("UPDATE %s SET %s = ? WHERE %s = ?" % (table, valcol, keycol), (encrypt(decrypt(val, old, name), new, name), k))  # nosec B608
                moved += 1
            except Exception:  # noqa: BLE001  unreadable with both keys, or not written: counted below
                pass
        c.commit()
    clear_cache()
    left = only_old(old, new)
    if left:
        from .logs import log
        log("security", "%d stored keys could not be moved to the new master key: data/master.key is kept until they are "
            "(tried again at the next start)" % left, "warn", user="", ip="")
        return moved
    try:
        os.remove(MASTER_PATH)
    except OSError:
        pass
    return moved


def register_all():
    """Load every secret once so the redaction filter knows them."""
    try:
        if master_source() == "file" and len(raw_master()) < MIN_ENV_KEY:   # one made before stays good
            from .logs import log
            log("security", "The master key file is short: %d characters or more are safer (Settings > Security can change it)" % MIN_ENV_KEY, "warn", user="", ip="")
    except MasterKeyError:
        pass
    for name in SECRET_ENV:
        get_secret(name)
    with db() as c:   # 0.7.3 / 0.7.4: the users' own Plex / Jellyfin links and AI keys
        names = [r[0] for r in c.execute("SELECT name FROM secrets")]
    for name in names:
        _stored(name)
