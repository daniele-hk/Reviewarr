"""Encrypted storage for API keys and tokens.

Keys are encrypted with AES-256-GCM. The master key comes from the REVIEWARR_MASTER_KEY variable when set
(recommended: then a copy of the data folder alone cannot reveal anything), otherwise from data/master.key.
Values are write-only for the web UI: no route ever returns them."""
import base64
import hashlib
import os
import secrets as pysecrets

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .db import db
from .util import DATA, MASTER_PATH, now, register_secret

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
    except OSError:
        pass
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


def encrypt(plain, key=None):
    """AES-256-GCM with the 'secrets' HKDF sub-key ("v2:"). key is the base key (default: the current one)."""
    nonce = pysecrets.token_bytes(12)
    ct = AESGCM(subkey(key or master_key(), "secrets")).encrypt(nonce, plain.encode(), b"reviewarr")
    return "v2:" + base64.b64encode(nonce + ct).decode()


def decrypt(token, key=None):
    """Reads "v2:" and the older "v1:" (encrypted with the base key itself, before 0.6.0)."""
    if not token or token[:3] not in ("v1:", "v2:"):
        raise ValueError("unknown format")
    base = key or master_key()
    blob = base64.b64decode(token[3:])
    k = subkey(base, "secrets") if token.startswith("v2:") else base
    return AESGCM(k).decrypt(blob[:12], blob[12:], b"reviewarr").decode()


def upgrade_v1():
    """Re-encrypts the values written before 0.6.0 with the HKDF sub-key. Returns how many."""
    if not master_ok():
        return 0
    n = 0
    with db() as c:
        rows = [("secrets", "name", "value", r) for r in c.execute("SELECT name, value FROM secrets WHERE value LIKE 'v1:%'").fetchall()]
        rows += [("users", "username", "mfa_secret", r) for r in c.execute("SELECT username, mfa_secret FROM users WHERE mfa_secret LIKE 'v1:%'").fetchall()]
        rows += [("channels", "id", "secret", r) for r in c.execute("SELECT id, secret FROM channels WHERE secret LIKE 'v1:%'").fetchall()]
        for table, keycol, valcol, (k, val) in rows:
            try:
                c.execute("UPDATE %s SET %s = ? WHERE %s = ?" % (table, valcol, keycol), (encrypt(decrypt(val)), k))  # nosec B608 (fixed names)
                n += 1
            except Exception:  # noqa: BLE001  unreadable with this key: left as it is
                pass
        c.commit()
    clear_cache()
    return n


def set_secret(name, value):
    value = (value or "").strip()
    with db() as c:
        if value:
            c.execute("INSERT INTO secrets (name, value, updated) VALUES (?,?,?) ON CONFLICT(name) DO UPDATE SET "
                      "value = excluded.value, updated = excluded.updated", (name, encrypt(value), now()))
        else:
            c.execute("DELETE FROM secrets WHERE name = ?", (name,))
        c.commit()
    _cache.pop(name, None)
    register_secret(value)


def _stored(name):
    if name in _cache:
        return _cache[name]
    with db() as c:
        r = c.execute("SELECT value FROM secrets WHERE name = ?", (name,)).fetchone()
    val = ""
    if r:
        try:
            val = decrypt(r[0])
        except Exception:  # noqa: BLE001  wrong master key: behave as if not set
            val = ""
    _cache[name] = val
    register_secret(val)
    return val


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
    _cache.clear()


def reencrypt_db(conn, old_key, new_key):
    """Used when restoring a backup that was made with another master key."""
    rows = conn.execute("SELECT name, value FROM secrets").fetchall()
    for name, val in rows:
        try:
            plain = decrypt(val, old_key)
            conn.execute("UPDATE secrets SET value = ? WHERE name = ?", (encrypt(plain, new_key), name))
        except Exception:  # noqa: BLE001
            conn.execute("DELETE FROM secrets WHERE name = ?", (name,))
    stuck = []
    for r in conn.execute("SELECT username, mfa_secret FROM users WHERE mfa_secret != ''").fetchall():
        try:
            conn.execute("UPDATE users SET mfa_secret = ? WHERE username = ?", (encrypt(decrypt(r[1], old_key), new_key), r[0]))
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
        rows = conn.execute("SELECT id, secret FROM channels").fetchall()
    except Exception:  # noqa: BLE001  a backup made before notifications existed
        rows = []
    for cid, val in rows:
        try:
            conn.execute("UPDATE channels SET secret = ? WHERE id = ?", (encrypt(decrypt(val, old_key), new_key), cid))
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
    rows = [("secrets", "name", "value", r) for r in c.execute("SELECT name, value FROM secrets").fetchall()]
    rows += [("users", "username", "mfa_secret", r) for r in c.execute("SELECT username, mfa_secret FROM users WHERE mfa_secret != ''").fetchall()]
    rows += [("channels", "id", "secret", r) for r in c.execute("SELECT id, secret FROM channels").fetchall()]
    return rows


def _readable(val, key):
    try:
        decrypt(val, key)
        return True
    except Exception:  # noqa: BLE001
        return False


def unreadable():
    """How many stored values the current master key cannot open: all of them when there is no key. More than 0 usually
    means the container was reinstalled without its master key file (a new key is then made in the data folder)."""
    with db() as c:
        vals = [val for *_x, (_k, val) in _stored_rows(c) if val and val[:3] in ("v1:", "v2:")]
    if not vals:
        return 0
    try:
        key = master_key()
    except MasterKeyError:
        return len(vals)
    return sum(1 for val in vals if not _readable(val, key))


def only_old(old, new):
    """How many stored values can still be read only with the old key (data/master.key)."""
    with db() as c:
        return sum(1 for *_x, (_k, val) in _stored_rows(c) if not _readable(val, new) and _readable(val, old))


def rekey():
    """An external master key (file or variable) added after keys were stored with data/master.key:
    move everything to the new key, then delete data/master.key so the data folder alone reveals nothing.
    0.8.13 (hardening): the file is deleted only when no value is left that only it can read (checked again after the
    move); otherwise it is kept and the move is tried again at the next start."""
    if master_source() == "data" or not master_ok():
        return 0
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
        for table, keycol, valcol, (k, val) in _stored_rows(c):
            if _readable(val, new):
                continue
            try:
                c.execute("UPDATE %s SET %s = ? WHERE %s = ?" % (table, valcol, keycol), (encrypt(decrypt(val, old), new), k))  # nosec B608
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
    for name in SECRET_ENV:
        get_secret(name)
    with db() as c:   # 0.7.3 / 0.7.4: the users' own Plex / Jellyfin links and AI keys
        names = [r[0] for r in c.execute("SELECT name FROM secrets WHERE name LIKE 'link:%' OR name LIKE 'aikey:%'")]
    for name in names:
        _stored(name)
