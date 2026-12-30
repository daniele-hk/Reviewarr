"""Daily database backups, and full encrypted backups protected by a passphrase (portable to a new install)."""
import base64
import contextlib
import glob
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import stat
import threading
import tempfile
import time
import zipfile
from contextlib import closing
from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from . import fullbackup, secretbox, withdrawn
from .db import init_db
from .settings import effective, load_settings, save_settings, update_section
from .util import BACKUP_DIR, DATA, DB_PATH, SETTINGS_PATH, local_now, lock, now, read_json, write_json

BACKUP_RE = re.compile(r"^reviews-\d{8}-\d{6}(-[a-z]+)?\.db$")
MAGIC = b"REVIEWARR-BACKUP-1\n"
MIN_PASSPHRASE = 10
TMP_PREFIX = ".backup-"   # working copies, in the data folder: /tmp of the container is small, and memory


def sweep_tmp():
    """At the start: what a backup or a restore left when the container was stopped in the middle (whole copies of the
    database). Only by their exact names, never through a link."""
    for d, pattern, folder in [(DATA, r"\.backup-[a-z0-9_]{8}", True)] + [(x, r"\.new-[a-z0-9_]{8}\.tmp", False) for x in _dirs()]:
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for n in names:
            p = os.path.join(d, n)
            if not re.fullmatch(pattern, n) or os.path.islink(p) or os.path.isdir(p) != folder:
                continue
            try:
                shutil.rmtree(p) if folder else os.remove(p)
            except OSError:
                pass


def pruned(keep):
    """How many backups of the folder in use would go with this number to keep."""
    return max(0, len([f for f in backup_files() if not f["old_place"]]) - keep)


# --------------------------------------------------------------------------
# Where the daily backups go (0.6.7): a folder mapped in the Docker / Unraid template and named by the container
# variable REVIEWARR_BACKUP_DIR, never a path typed in the page. Without it, or when it cannot be used, data/backups.
# --------------------------------------------------------------------------
ENV_DIR = "REVIEWARR_BACKUP_DIR"


def backup_dir():
    """(folder, problem): the folder in use, and why the configured one is not used ('' when all is well)."""
    want = os.environ.get(ENV_DIR, "").strip()
    if not want:
        return BACKUP_DIR, ""
    path = os.path.realpath(want)
    if want == "/backups" and not os.path.exists(path):
        return BACKUP_DIR, ""   # the template's default with its Backup folder left empty: nothing to say
    if not os.path.isabs(want) or not os.path.isdir(path):
        return BACKUP_DIR, "The backup folder set in the container (%s) does not exist: backups stay in the data folder." % want
    if not os.access(path, os.W_OK | os.X_OK):
        return BACKUP_DIR, ("Reviewarr cannot write to the backup folder set in the container (%s): backups stay in the data folder. "
                            "Give the folder to user 99, group 100 (nobody:users)." % want)
    if os.path.exists("/.dockerenv") and not os.path.ismount(path) and not path.startswith(os.path.realpath(DATA) + os.sep):
        return BACKUP_DIR, ("The backup folder set in the container (%s) is not mapped from the server, so its files would be lost "
                            "at the next update: backups stay in the data folder. Map it in the template (Path)." % want)
    return path, ""


def _dirs():
    """The folder in use first, then data/backups (backups made there before the folder changed stay listed)."""
    d, _ = backup_dir()
    return [d] if d == BACKUP_DIR else [d, BACKUP_DIR]


def backup_files():
    rows = []
    for i, d in enumerate(_dirs()):
        try:
            names = [n for n in os.listdir(d) if BACKUP_RE.match(n)]
        except OSError:
            continue
        for n in names:
            if any(r["name"] == n for r in rows):
                continue
            try:
                st = os.lstat(os.path.join(d, n))   # a link is never a backup (it could point at master.key): audit 0.7.0
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            rows.append({"name": n, "size": st.st_size, "old_place": i > 0, "_ns": st.st_mtime_ns,
                         "signed": os.path.isfile(os.path.join(d, n) + SIG_EXT),   # claimed; checked in full at restore
                         "at": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds")})
    rows.sort(key=lambda r: (r["_ns"], r["name"]), reverse=True)
    for r in rows:
        del r["_ns"]
    return rows


def record(what, ok, msg=""):
    """The outcome of the last backup or restore, shown in Settings › Backups (a tick, or the reason it failed)."""
    with lock:
        update_section("backup", result={"what": what, "ok": bool(ok), "at": now(), "msg": str(msg or "")[:300]})


def _fits(section, key, v):
    """A setting from a restored backup is taken only when it has the kind of value Reviewarr itself writes there:
    a wrong one (a word where a number goes, an address that is not http/https) would break the app later (audit 0.8.0)."""
    from .settings import DEFAULTS, INTERVALS, valid_url
    default = DEFAULTS.get(section, {}).get(key)
    if section == "schedule" and key == "mode":
        return v in list(INTERVALS) + ["cron"]
    if section == "schedule" and key == "cron":
        from .routes_admin import check_cron
        return isinstance(v, str) and len(v) <= 200 and not check_cron(v)
    if isinstance(default, bool):
        return isinstance(v, bool)
    if isinstance(default, int):
        return isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 100000
    if isinstance(default, str):
        return isinstance(v, str) and len(v) <= 300 and v.isprintable() and (not key.endswith("_url") or valid_url(v))
    if isinstance(default, list):
        return isinstance(v, list) and len(v) <= 20 and all(isinstance(x, str) and len(x) <= 40 for x in v)
    if default is None:   # dates written by the app, with their time zone: another one stopped the backups in silence
        try:
            return v is None or (isinstance(v, str) and len(v) <= 40 and datetime.fromisoformat(v).tzinfo is not None)
        except ValueError:
            return False
    return False


_making = threading.Lock()   # one backup at a time: two at once could pick the same name (audit 0.8.0)


def make_backup(tag=""):
    with _making:
        return _make_backup(tag)


def _make_backup(tag):
    folder, _ = backup_dir()
    os.makedirs(folder, exist_ok=True)
    stamp = local_now().strftime("%Y%m%d-%H%M%S")
    name = "reviews-%s%s.db" % (stamp, "-" + tag if tag else "")
    n = 1
    while os.path.exists(os.path.join(folder, name)):
        n += 1
        name = "reviews-%s-%s.db" % (stamp, (tag or "auto") + "x" * (n - 1))
    # 0.9.8: made and signed in the data folder, then moved: in the backup folder (which others may write to) the file
    # could be swapped before it was signed, and a copy that failed stayed there as an empty backup
    with tempfile.TemporaryDirectory(dir=DATA, prefix=TMP_PREFIX) as tmp:
        made = os.path.join(tmp, name)
        with closing(sqlite3.connect(DB_PATH)) as src, closing(sqlite3.connect(made)) as dst:
            src.backup(dst)
        os.chmod(made, 0o600)
        signed = _sign(made)
        if signed:
            _move(made + SIG_EXT, os.path.join(folder, name) + SIG_EXT)
        _move(made, os.path.join(folder, name))
    with lock:
        update_section("backup", last=now())
        if tag != "prerestore":   # the one being restored may be the oldest
            prune_backups(load_settings()["backup"]["keep"])
    from .logs import log
    log("app", "Backup created: %s" % name)
    return name


def _move(src, dest):
    """src to dest, on another disk too. Written beside it under a new name and swapped in, so a link prepared at that
    name is replaced and never written through."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(dest), prefix=".new-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as out, open(src, "rb") as f:
            shutil.copyfileobj(f, out, 1024 * 1024)
        os.chmod(tmp, 0o600)
        os.replace(tmp, dest)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def run_backup(tag):
    """make_backup with its outcome recorded and logged: (name, '') or ('', a plain reason for the page)."""
    from .logs import log
    from .util import describe
    what = "daily" if tag == "auto" else "manual"
    try:
        name = make_backup(tag)
    except (OSError, sqlite3.Error) as e:
        log("app", "Backup failed: %s" % describe(e), "error")
        if getattr(e, "errno", None) == 28:
            reason = "No space left on the disk."
        elif isinstance(e, PermissionError):
            reason = "The backup folder cannot be written (permissions)."
        elif isinstance(e, sqlite3.Error):
            reason = "The database could not be copied (the log has the details)."
        else:
            reason = "The backup file could not be written (the log has the details)."
        record(what, False, reason)
        return "", reason
    record(what, True, name)
    return name, ""


def prune_backups(keep):
    folder, _ = backup_dir()   # only the folder in use: backups left in another place are never deleted
    names = [f["name"] for f in backup_files() if not f["old_place"]]
    for n in names[max(1, int(keep)):]:
        for p in (os.path.join(folder, n), os.path.join(folder, n) + SIG_EXT):
            try:
                os.remove(p)
            except OSError:
                pass
    for f in glob.glob(os.path.join(glob.escape(folder), "before-keys-*")):   # the copies of the move to today's keys: three months
        if re.fullmatch(r"before-keys-\d{8}-\d{6}", os.path.basename(f)) and os.path.isdir(f) and not os.path.islink(f) and time.time() - os.path.getmtime(f) > 90 * 86400:
            shutil.rmtree(f, ignore_errors=True)
    _sweep_undo()
    try:   # signatures whose backup is gone (deleted by hand)
        for n in os.listdir(folder):
            if n.endswith(SIG_EXT) and BACKUP_RE.match(n[:-len(SIG_EXT)]) and not os.path.exists(os.path.join(folder, n[:-len(SIG_EXT)])):
                os.remove(os.path.join(folder, n))
    except OSError:
        pass


def backup_tick(at=None):
    at = at or datetime.now(timezone.utc)
    bk = load_settings()["backup"]
    if not bk["enabled"]:
        return None
    try:
        last = datetime.fromisoformat(bk["last"]) if bk.get("last") else None
    except ValueError:
        last = None
    if last and at - last < timedelta(hours=24):
        return None
    name, _ = run_backup("auto")
    if not name:   # failed: tried again in an hour, not at every tick of the scheduler
        update_section("backup", last=(at - timedelta(hours=23)).isoformat(timespec="seconds"))
    return name or None


def backup_path(name):
    if not isinstance(name, str) or not BACKUP_RE.match(name):
        return None
    for d in _dirs():
        path = os.path.join(d, name)
        if os.path.isfile(path) and not os.path.islink(path):
            return path
    return None


# --------------------------------------------------------------------------
# Signed daily backups (0.8.13, hardening): next to each backup, a .sig file with an HMAC of its bytes made with a key
# derived from the master key. Whoever can only write into the backup folder (a share, another container) cannot make
# one, so a database planted or changed there is recognised before it replaces the live one. Backups without a valid
# signature (made before 0.8.13, copied in by hand, changed since, or after the master key changed) can still be
# restored, but only after the admin saw what they hold and confirmed it.
# --------------------------------------------------------------------------
SIG_EXT = ".sig"


class Unsigned(Exception):
    """A daily backup this installation did not sign; .summary tells what it holds."""

    def __init__(self, summary):
        super().__init__("This backup is not signed by this Reviewarr")
        self.summary = summary


def _sig_key():
    return hashlib.sha256(b"reviewarr-daily-backup-sig-v1:" + secretbox.master_key()).digest()


def _mac(path, key):
    h = hmac.new(key, digestmod=hashlib.sha256)
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _mac2(path, key, name, at):
    """0.9.8: the signature covers the name and the time as well, so an old backup under a newer name is noticed."""
    return hmac.new(key, ("v2\n%s\n%s\n%s" % (name, at, _mac(path, key))).encode(), hashlib.sha256).hexdigest()


def _sign(path):
    """Writes path.sig; without a readable master key the backup stays unsigned (it is still made)."""
    try:
        at = now()
        mac = _mac2(path, _sig_key(), os.path.basename(path), at)
        with open(path + SIG_EXT, "w", encoding="ascii") as f:
            f.write("v2 %s %s" % (at, mac))
        os.chmod(path + SIG_EXT, 0o600)
        return True
    except (OSError, secretbox.MasterKeyError):
        return False


def _signed(path, sig_path, name=None):
    """True when sig_path holds this installation's signature of the file at path. name: the backup's own, when path is
    a copy of it."""
    return _signature(path, sig_path, name)[0]


def _signature(path, sig_path, name=None):
    """(signed, when it was made; "" for a signature from before 0.9.8, which does not say it)."""
    try:
        st = os.lstat(sig_path)
        if not stat.S_ISREG(st.st_mode) or st.st_size > 200:   # a link is never a signature
            return False, ""
        with open(sig_path, encoding="ascii") as f:
            want = f.read().strip()
        if want.startswith("v2 "):
            _v, at, mac = want.split(" ")
            good = hmac.compare_digest(mac, _mac2(path, _sig_key(), name or os.path.basename(path), at))
            return good, at if good else ""
        return hmac.compare_digest(want, _mac(path, _sig_key())), ""
    except (OSError, ValueError, TypeError, secretbox.MasterKeyError):
        return False, ""


# how SQLite writes down what it made; everything else (a trigger, a view, a virtual table) is not from Reviewarr
_OBJECTS = {"table": re.compile(r"CREATE TABLE\s"), "index": re.compile(r"CREATE (UNIQUE )?INDEX\s")}


def _check_db(path):
    """A database file is only ever used after these checks."""
    with closing(sqlite3.connect(path)) as probe:
        if probe.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("integrity check failed")
        # Reviewarr makes only tables and indexes: a file with anything else was made to run its own SQL later (audit
        # 0.7.0). SQLite reads the type in any case and runs the text whatever the type says: both are checked (0.9.8)
        for kind, sql in probe.execute("SELECT type, sql FROM sqlite_master"):
            if kind not in _OBJECTS or not (_OBJECTS[kind].match(sql) if isinstance(sql, str) else sql is None and kind == "index"):
                raise sqlite3.DatabaseError("unexpected objects in the database")


def _shape(c, table):
    """(columns, primary key, unique columns) of a table: what the app counts on."""
    rows = c.execute("PRAGMA table_info(%s)" % table).fetchall()
    uniq = set()
    for i in c.execute("PRAGMA index_list(%s)" % table).fetchall():
        if i[2] and i[3] != "pk":
            uniq.add(tuple(sorted(str(r[2]).lower() for r in c.execute("PRAGMA index_info(%s)" % json.dumps(i[1])))))
    return {str(r[1]).lower() for r in rows}, tuple(sorted(str(r[1]).lower() for r in rows if r[5])), uniq


def _same_shape(path):
    """0.9.8: the tables of a backup, brought to this version, are the ones Reviewarr makes: every column, the same keys.
    One without them would break each save later."""
    with tempfile.TemporaryDirectory(dir=DATA, prefix=TMP_PREFIX) as tmp:
        empty = os.path.join(tmp, "empty.db")
        init_db(empty)
        with closing(sqlite3.connect(path)) as c, closing(sqlite3.connect(empty)) as want:
            for (t,) in want.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall():
                cols, pk, uniq = _shape(want, t)
                has, has_pk, has_uniq = _shape(c, t)
                if not cols <= has or pk != has_pk or not uniq <= has_uniq:
                    raise sqlite3.DatabaseError("the table %s is not as Reviewarr makes it" % t)


def _plain(name, secret, key=None):
    try:
        return secretbox.decrypt(secret, key, secretbox.for_mfa(name))
    except Exception:  # noqa: BLE001
        return None


def ready(path):
    """Brings a private copy of a backup to this version, as the restore does (an old database without any admin gets
    one here), and leaves out what must not come back: sessions, known devices, invites, planned deletions."""
    init_db(path)
    with closing(sqlite3.connect(path)) as c:
        have = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        for table in ("sessions", "devices", "invites"):
            if table in have:
                c.execute("DELETE FROM %s" % table)  # nosec B608 (fixed names)
        # Library care: the dates of the past go, the choices of an admin ("Don't delete" first of all) stay
        c.execute("DELETE FROM care_plan WHERE mode = 'keep'")
        c.execute("UPDATE care_plan SET due = '', notified = '', why = '', held = '', postponed_by = ''")
        c.commit()
    _same_shape(path)


def summary(path, key=None):
    """What a database file holds, for the admin to check before it replaces the current one: its accounts (the admins
    first), the admins this installation does not have, those whose password or 2FA is not today's, and the number of
    reviews. Names only, never passwords. The file must be ready() first: what is shown is what the restore brings."""
    from .auth import get_user, users_list
    out = {"lost_keys": 0, "users": [], "users_total": 0, "admins": 0, "new_admins": [], "changed_admins": [], "changed_users": [], "other_people": [], "back": [], "reviews": 0}
    with closing(sqlite3.connect(path)) as c:
        out["lost_keys"] = secretbox.lost_in(c, key)
        rows = c.execute("SELECT username, role FROM users ORDER BY role = 'admin' DESC, username LIMIT 50").fetchall()
        out["users"] = [{"username": str(u)[:64], "role": "admin" if r == "admin" else "user"} for u, r in rows]
        out["users_total"] = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        out["admins"] = c.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0]
        out["reviews"] = c.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
        rows = c.execute("SELECT username, pw, mfa_enabled, mfa_secret, role FROM users ORDER BY role != 'admin', username LIMIT 2000").fetchall()
        with closing(sqlite3.connect(DB_PATH)) as live:   # 0.9.8: the same name, another account today
            out["other_people"] = [n[:64] for n, _then, _now in withdrawn.others(live, c)][:50]
        names = [str(r[0])[:64] for r in c.execute("SELECT username FROM users WHERE role != 'admin' ORDER BY username LIMIT 2000")]
    admins_there = [str(r[0])[:64] for r in rows if r[4] == "admin"]
    for name, pw, on, secret, role in rows:
        me = get_user(name)
        if me and (me["pw"] != pw or bool(me["mfa_enabled"]) != bool(on) or (on and _plain(name, secret, key) != _plain(name, me["mfa_secret"]))):
            out["changed_admins" if role == "admin" else "changed_users"].append(str(name)[:64])
    out["changed_admins"], out["changed_users"] = out["changed_admins"][:20], out["changed_users"][:50]
    here = {u["username"].lower() for u in users_list()}
    out["back"] = [n for n in names if n.lower() not in here][:50]   # 0.9.8: accounts deleted since (or of another installation)
    admins_here = {u["username"].lower() for u in users_list() if u.get("role") == "admin"}
    out["new_admins"] = [u for u in admins_there if u.lower() not in admins_here][:20]
    return out


def _fingerprint(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def check_local(name):
    """(signed, summary) of a daily backup, read from a private copy. The summary carries the file's fingerprint: an
    unsigned backup is restored only if it is still the file the admin saw (restore_local `expect`)."""
    path = backup_path(name)
    if not path:
        raise FileNotFoundError("Backup not found")
    with tempfile.TemporaryDirectory(dir=DATA, prefix=TMP_PREFIX) as tmp:
        copy, signed, at = _private_copy(path, tmp)
        undo = _undo_of(name).get("settings") if signed else None
        extra = {"settings": True, "integrations": _integration_changes(undo), "left": _take_settings(load_settings(), undo)} if undo else {}
        return signed, dict(_look(copy, at), undated=signed and not at, **extra)   # 0.9.8: signed before the name and the date were part of it


def _look(copy, at=""):
    _check_db(copy)
    fp = _fingerprint(copy)   # of the file as it is, before it is brought to this version
    ready(copy)
    return dict(summary(copy), fingerprint=fp, made=at)


def _private_copy(path, tmp):
    """(copy, signed, when it was made): the backup and its signature copied first, then the copy checked and used, so the file cannot
    be swapped between the check and the restore."""
    copy, sig = os.path.join(tmp, "backup.db"), os.path.join(tmp, "backup.sig")
    shutil.copyfile(path, copy)
    try:
        if stat.S_ISREG(os.lstat(path + SIG_EXT).st_mode):
            shutil.copyfile(path + SIG_EXT, sig)
    except OSError:
        pass
    return (copy, *_signature(copy, sig, os.path.basename(path)))


_one = threading.Lock()
_restoring = {"by": 0}


class Busy(ValueError):
    """Another restore is going on."""


class HalfDone(Exception):
    """The database is the one of the backup, the settings are not, and it could not be undone here."""

    def __init__(self, saved):
        super().__init__("The accounts and reviews are the ones of the backup, the settings are not. Restore %s from the list to go back" % saved)


@contextlib.contextmanager
def restoring():
    """0.9.8: one restore at a time; while it lasts the page saves nothing (app._guard asks busy())."""
    if not _one.acquire(blocking=False):
        raise Busy("Another restore is going on: wait for it to end")
    _restoring["by"] = threading.get_ident()
    try:
        yield
    finally:
        _restoring["by"] = 0
        _one.release()


def busy():
    """A restore is replacing the database, and not in this request."""
    return bool(_restoring["by"]) and _restoring["by"] != threading.get_ident()


def _restore_db_from(path, old_key=None):
    """Copy a database file over the live one (after checking it and saving the current state). 0.9.8: nothing is written to
    the live one between its safety copy and the swap: who saves in that moment waits."""
    _check_db(path)
    with closing(sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)) as still:
        still.execute("BEGIN IMMEDIATE")
        saved, pairs = _prepare(path, old_key)
        with closing(sqlite3.connect(path)) as src:
            still.execute("ROLLBACK")
            src.backup(still)
    try:   # 0.8.13: a backup made before the move to server-neutral keys gets the new keys
        from .keys import catch_up_db
        catch_up_db()
    except Exception as e:  # noqa: BLE001  the old keys still open their pages through the aliases
        from .logs import log
        log("app", "Restored database: old library keys not moved (%s)" % type(e).__name__, "warn")
    secretbox.clear_cache()
    from .leavers import after_restore
    after_restore()
    withdrawn.swap_people(pairs)
    return saved, pairs


def _settled():
    """The restore got to its end: only now the pictures of the channels that are gone are deleted."""
    from .notify import sweep_icons
    try:
        sweep_icons()
    except OSError as e:
        from .logs import log
        log("app", "After the restore: %s" % type(e).__name__, "warn")


# What a full backup changes beside the database (0.9.8): the settings of before, and the plays of Silo it put aside. Kept in
# the data folder under the name of the safety copy, so restoring that copy undoes everything: today's keys never stay with
# the addresses of the backup.
UNDO_DIR = os.path.join(DATA, "before-restore")


def _undo_path(name):
    return os.path.join(UNDO_DIR, name + ".json")


def _undo_of(name):
    """{"settings", "silo"} kept with a safety copy, {} for any other backup."""
    d = read_json(_undo_path(name), {}) if BACKUP_RE.match(name) else {}
    return d if isinstance(d, dict) and isinstance(d.get("settings"), dict) else {}


def _sweep_undo():
    """What was kept with a safety copy goes with it."""
    try:
        names = os.listdir(UNDO_DIR)
    except OSError:
        return
    here = {f["name"] for f in backup_files()}
    for n in names:
        if n.endswith(".json") and n[:-5] not in here:
            try:
                os.remove(os.path.join(UNDO_DIR, n))
            except OSError:
                pass


def _bring(path, data, old_key=None, more=None, silo_back=(), left=None):
    """The database at path and, with data, the settings that go with it. All or nothing: when it raises, everything is as
    it was. more: called last (what else a full backup holds). silo_back: siloserver.give_back(). left: see import_full."""
    if data is None and old_key is None:   # a daily backup: the database only
        saved, _pairs = _restore_db_from(path)
        _settled()
        return saved
    from . import siloserver
    with secretbox.held():
        before = load_settings()
        saved, pairs = _restore_db_from(path, old_key=old_key)
        if data is not None:
            today, aside = load_settings(), []
            try:
                write_json(_undo_path(saved), {"settings": before}, private=True)
                silo_was = siloserver._before()
                cur = load_settings()   # the backup made just now wrote its date there
                names = _take_settings(cur, data)
                save_settings(cur)
                aside = siloserver.restored(silo_was)
                siloserver.give_back(silo_back)
                if aside:
                    write_json(_undo_path(saved), {"settings": before, "silo": aside}, private=True)
                if more:
                    more()
            except Exception as e:   # 0.9.8: never the database of the backup with the settings of today
                try:
                    _put_back(saved, pairs)
                    save_settings(today)
                    siloserver.give_back(aside)
                except Exception:  # noqa: BLE001
                    raise HalfDone(saved) from e
                raise
            if left is not None:
                left += names
    _settled()
    return saved


def _put_back(saved, pairs=()):
    """The safety copy becomes the database again, and what was put aside for the accounts of the backup returns: the
    restore did not get to its end."""
    path = backup_path(saved)
    with closing(sqlite3.connect(path)) as src, closing(sqlite3.connect(DB_PATH, timeout=15)) as dst:
        src.backup(dst)
    secretbox.clear_cache()
    from .leavers import after_restore
    after_restore()
    withdrawn.swap_people([(name, today, then) for name, then, today in pairs])


def _prepare(path, old_key):
    """The safety copy of today, then the backup made ready: (name of the copy, accounts whose name is another person's)."""
    saved = make_backup("prerestore")
    with closing(sqlite3.connect(DB_PATH)) as live:   # the session of whoever restores (the backup's sessions must not come back)
        try:
            from flask import has_request_context, session
            from .auth import _sid_hash
            mine = live.execute("SELECT * FROM sessions WHERE sid = ?", (_sid_hash(session.get("sid") or ""),)).fetchone() \
                if has_request_context() else None
        except sqlite3.Error:
            mine = None
    # everything is done on the private copy: when something fails the live database has not been touched
    ready(path)
    with closing(sqlite3.connect(path)) as conn:
        loose = secretbox.drop_loose(conn, old_key)
        if old_key is not None:
            secretbox.reencrypt_db(conn, old_key, secretbox.master_key())
        secretbox.upgrade_v1(conn)
        with closing(sqlite3.connect(DB_PATH)) as live:
            withdrawn.keep(live, conn)
            pairs = withdrawn.others(live, conn)
        if mine:
            conn.execute("INSERT INTO sessions VALUES (%s)" % ",".join("?" * len(mine)), mine)  # nosec B608 (placeholders only)
            conn.execute("UPDATE sessions SET born = COALESCE((SELECT created FROM users u WHERE u.username = sessions.username), '')")   # of the account in the backup
        conn.commit()
    if loose:
        from .logs import log
        log("security", "The restored backup had %d stored keys out of their place: it was changed by hand. They were left out" % loose, "warn")
    return saved, pairs


def restore_local(name, allow_unsigned=False, expect="", left=None):
    """Restores a daily backup. One without this installation's signature raises Unsigned (with what it holds) unless
    the admin confirmed it after seeing that (allow_unsigned) and it is still that same file (expect: its fingerprint
    from check_local). The safety copy of a full restore brings its settings back too (left: see import_full)."""
    path = backup_path(name)
    if not path:
        raise FileNotFoundError("Backup not found")
    with restoring(), tempfile.TemporaryDirectory(dir=DATA, prefix=TMP_PREFIX) as tmp:
        copy, signed, _at = _private_copy(path, tmp)
        if not signed:
            fp = _fingerprint(copy)
            if not (allow_unsigned and isinstance(expect, str) and hmac.compare_digest(expect.encode(), fp.encode())):
                raise Unsigned(_look(copy))
        undo = _undo_of(name) if signed else {}
        return _bring(copy, undo.get("settings"), silo_back=undo.get("silo") or (), left=left), signed


# --------------------------------------------------------------------------
# Full backup (format 2): database + settings, encrypted with a key derived from the master key.
# The master key is NOT inside: the file is useless to whoever downloads it without the key,
# and restoring it on another installation needs the master key you saved.
# Format 1 (0.2.0, passphrase + key inside) is refused since 0.7.0: it could be forged without the master key.
# --------------------------------------------------------------------------
MAGIC2 = b"REVIEWARR-BACKUP-2\n"


def _kdf(passphrase, salt):
    return Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=1).derive(passphrase.encode())


def _backup_key(master):
    return hashlib.sha256(b"reviewarr-full-backup-v2:" + master).digest()


IMPORT_MAX = 150 * 1024 * 1024   # (deploy/nginx has it too) the largest full backup the page can restore


def export_full(left=None):
    """The file, encrypted. left: a list that gets what was too large to go in (fullbackup.add)."""
    buf, out = io.BytesIO(), []
    with tempfile.TemporaryDirectory(dir=DATA, prefix=TMP_PREFIX) as tmp:
        copy = os.path.join(tmp, "reviews.db")
        with closing(sqlite3.connect(DB_PATH)) as src, closing(sqlite3.connect(copy)) as dst:
            src.backup(dst)
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(copy, "reviews.db")
            z.writestr("settings.json", json.dumps(read_json(SETTINGS_PATH, {})))
            out = fullbackup.add(z, tmp, lambda: IMPORT_MAX - buf.tell() - 1024 * 1024)
            z.writestr("meta.json", json.dumps({"app": "reviewarr", "format": 2, "at": now(), "left_out": out}))
    if left is not None:
        left += out
    nonce = secrets.token_bytes(12)
    ct = AESGCM(_backup_key(secretbox.master_key())).encrypt(nonce, buf.getvalue(), MAGIC2)
    return MAGIC2 + nonce + ct


MEMBER_MAX = {"reviews.db": 2 * 1024 ** 3, "settings.json": 5 * 1024 ** 2, "meta.json": 64 * 1024, "master.key": 4096}


def _check_members(z):
    """Only the files a full backup has, each with a size limit and a sane compression ratio (no zip bombs)."""
    infos = z.infolist()
    fullbackup.check(infos)
    for i in infos:
        limit = MEMBER_MAX.get(i.filename) or fullbackup.limit_of(i.filename)
        if not limit or i.file_size > limit or (i.compress_size and i.file_size / i.compress_size > 200):
            raise ValueError("This is not a Reviewarr full backup")


def _hostport(url):
    import urllib.parse
    try:
        return (urllib.parse.urlsplit(url).netloc.rpartition("@")[2] if isinstance(url, str) and url else "")[:100]
    except ValueError:
        return "?"


def _integration_changes(data):
    """The integration addresses a backup's settings would change: [{key, now, then}] (host and port only)."""
    cur, out = load_settings().get("integrations", {}), []
    for k, v in sorted(((data or {}).get("integrations") or {}).items()):
        if not (isinstance(k, str) and k.endswith("_url") and isinstance(v, str) and k in cur and _fits("integrations", k, v)) \
                or v == cur.get(k):   # only what the restore would really apply
            continue
        out.append({"key": k[:40], "now": _hostport(effective(k, cur.get(k))) or "(none)", "then": _hostport(effective(k, v)) or "(none)"})   # the container's variables too
    for section, label in (("schedule", "Library scan"), ("images", "Artwork")):   # 0.9.8: these change too
        have = load_settings()[section]
        for k, v in sorted(_section(data or {}, section).items()):
            if k in have and v != have[k] and _fits(section, k, v):
                out.append({"key": "%s: %s" % (label, k.replace("_", " ")), "now": _short(have[k]), "then": _short(v)})
    return out[:40]


def _short(v):
    return ("on" if v else "off") if isinstance(v, bool) else (", ".join(str(x) for x in v) if isinstance(v, list) else str(v if v is not None else ""))[:60] or "(none)"


# 0.9.8 the other settings of a full backup. What limits people comes back, and never loosens what is set here now; what
# depends on the server, or deletes files, is not taken: the window and the answer name it, to be set again by hand
NOT_TAKEN = (("care", "Library care", ("rules", "hour", "ask_first", "guard", "guard_pct", "preview_only")), ("filedelete", "Delete from title pages", ("on",)),
             ("share", "Addresses for invite links", ("address", "home")), ("watch", "Source of the viewing history", ("source",)),
             ("discover_rows", "Discover rows", ("order", "hidden", "custom")),
             ("radarr_add", "Radarr: who adds, quality and folder", ("who", "profile", "root")), ("sonarr_add", "Sonarr: who adds, quality and folder", ("who", "profile", "root")),
             ("requests", "Quality of anime requests", ("anime_profile", "anime_root")))
LIMITS = (("people", "Users can share reviews and ratings", ("reviews",)), ("security", "Sign out after inactivity", ("idle_days",)),
          ("requests", "What new users may request", ("defaults",)), ("ai_api", "Shared AI keys and their monthly limit", ("share", "month_limit")),
          ("history", "Recording of the viewing history", ("record",)), ("updates", "Check for new versions", ("check",)))


def _section(data, name):
    return data.get(name) if isinstance(data.get(name), dict) else {}


def _less(a, b):
    """The stricter of two limits where 0 means none."""
    return min(a, b) if a and b else a or b


def _take_settings(cur, data):
    """Puts the settings of a full backup into cur (a copy of the ones in use). Returns the names of what stays different."""
    from .reqs import DEFAULT_PERMS, PERMS
    from .routes_security import IDLE_CHOICES
    for section in ("integrations", "schedule", "images"):
        cur[section].update({k: v for k, v in _section(data, section).items() if k in cur[section] and _fits(section, k, v)})
    then = _section(data, "backup")   # 0.9.8: never switched off, never fewer copies: the one that undoes this is among them
    cur["backup"]["enabled"] = bool(cur["backup"].get("enabled")) or then.get("enabled") is True
    if _fits("backup", "keep", then.get("keep")):
        cur["backup"]["keep"] = max(int(cur["backup"].get("keep") or 0), min(then["keep"], 365))
    for section, names in (("tautulli", ("user_id", "scan_on_new")), ("tracearr", ("user_id", "scan_on_new", "alerts_notify", "new_notify"))):
        cur[section].update({k: v for k, v in _section(data, section).items() if k in names and _fits(section, k, v)})
    if _section(data, "logs").get("verbose") is True:
        cur["logs"]["verbose"] = True
    for section, key in (("people", "reviews"), ("ai_api", "share"), ("history", "record"), ("updates", "check")):   # switched off there or here: off
        if _section(data, section).get(key) is False:
            cur[section][key] = False
    days, limit = _section(data, "security").get("idle_days"), _section(data, "ai_api").get("month_limit")
    if _fits("security", "idle_days", days) and days in IDLE_CHOICES:
        cur["security"]["idle_days"] = _less(cur["security"].get("idle_days") or 0, days)
    if _fits("ai_api", "month_limit", limit):
        cur["ai_api"]["month_limit"] = _less(cur["ai_api"].get("month_limit") or 0, limit)
    then = _section(_section(data, "requests"), "defaults")
    if then:
        have = dict(DEFAULT_PERMS, **{k: v for k, v in (cur["requests"].get("defaults") or {}).items() if k in PERMS})
        # "released_only" is a limit when it is on, the others when they are off
        cur["requests"]["defaults"] = {k: (bool(have[k]) or then.get(k) is True) if k == "released_only" else bool(have[k]) and then.get(k) is not False for k in PERMS}
    for name, v in _section(data, "paused").items():
        if name in cur["paused"] and isinstance(v, dict) and all(isinstance(v.get(k), str) and len(v[k]) <= 80 for k in ("at", "by")):
            cur["paused"][name] = {"at": v["at"], "by": v["by"]}
    left = []
    for section, label, names in NOT_TAKEN + LIMITS:
        then, have = _section(data, section), cur.get(section) or {}
        if section == "requests" and names == ("defaults",) and isinstance(then.get("defaults"), dict):
            then = {"defaults": dict(DEFAULT_PERMS, **{k: v for k, v in then["defaults"].items() if k in PERMS})}
            have = {"defaults": dict(DEFAULT_PERMS, **(have.get("defaults") or {}))}
        if any(k in then and then[k] != have.get(k) for k in names):
            left.append(label)
    return left


def import_full(blob, master_text="", passphrase="", preview=False, left=None):
    """Restore a full backup. master_text: the master key of the installation that made it, when it is not this one.
    passphrase: only for files made by 0.2.0. preview: only open it and return what it holds (changes nothing). left: a
    list that gets the settings of the backup that were not taken."""
    if blob.startswith(MAGIC2):
        nonce, ct = blob[len(MAGIC2):len(MAGIC2) + 12], blob[len(MAGIC2) + 12:]
        keys = [secretbox.master_key()]
        if (master_text or "").strip():
            keys.insert(0, secretbox._derive(master_text.strip().encode()))
        plain = old_key = None
        for k in keys:
            try:
                plain = AESGCM(_backup_key(k)).decrypt(nonce, ct, MAGIC2)
                old_key = k
                break
            except Exception:  # noqa: BLE001
                continue
        if plain is None:
            raise ValueError("This backup was made with another master key. Enter that master key to restore it.")
    elif blob.startswith(MAGIC):
        # 0.2.0 files carry their own key and a passphrase chosen by whoever made them: anyone could forge one without
        # this installation's master key (audit 0.7.0), so they are no longer restored
        raise ValueError("Backups made by version 0.2.0 can no longer be restored: restore it with 0.6.x, then make a new "
                         "full backup there")
    else:
        raise ValueError("This is not a Reviewarr full backup")
    with contextlib.nullcontext() if preview else restoring(), tempfile.TemporaryDirectory(dir=DATA, prefix=TMP_PREFIX) as tmp, zipfile.ZipFile(io.BytesIO(plain)) as z:
        _check_members(z)
        names = set(z.namelist())
        if "reviews.db" not in names:
            raise ValueError("The backup is incomplete")
        path = os.path.join(tmp, "reviews.db")
        with z.open("reviews.db") as src, open(path, "wb") as f:   # streamed, never the whole file in memory
            shutil.copyfileobj(src, f, 1024 * 1024)
        if preview:
            _check_db(path)
            ready(path)
            try:
                data = json.loads(z.read("settings.json")) if "settings.json" in names else {}
            except ValueError:
                data = {}
            try:
                made = json.loads(z.read("meta.json")).get("at") if "meta.json" in names else None
            except (ValueError, AttributeError):
                made = None
            return dict(summary(path, old_key), more=fullbackup.look(z, tmp), other_key=old_key != secretbox.master_key(),
                        integrations=_integration_changes(data if isinstance(data, dict) else {}),
                        left=_take_settings(load_settings(), data if isinstance(data, dict) else {}),
                        made=str(made)[:40] if made else None)
        data = None
        if "settings.json" in names:   # read before anything is touched
            try:
                data = json.loads(z.read("settings.json"))
            except (ValueError, RecursionError):
                raise ValueError("The settings in this backup cannot be read") from None
            if not isinstance(data, dict):
                raise ValueError("The settings in this backup cannot be read")
        return _bring(path, data, old_key, more=lambda: fullbackup.put_in(z, tmp), left=left)
