"""0.9.8 a restore and what happened since the backup.

A backup is the past: it does not know what people took back, closed or protected after it was made. keep() carries that
over to the copy that is about to become the database. It looks only at the accounts that are the same person today: the
same name made at the same moment (on another installation nobody is, and everything comes back as it was).
swap_people() handles a name that today is another person's: what is kept outside the database under a name (the photo, the
ratings file, imported plays) is put aside with the account it belongs to, and comes back with it."""
import hashlib
import json
import os
import time

from . import secretbox
from .logs import log
from .util import describe


def _people(c):
    return {str(u).lower(): str(at or "") for u, at in c.execute("SELECT username, created FROM users").fetchall()}


def same_people(live, conn):
    there = _people(conn)
    return {n for n, at in _people(live).items() if there.get(n) == at}


def _obj(text):
    try:
        d = json.loads(text or "{}")
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def keep(live, conn, old_key=None):
    """live: the database in use; conn: the copy of the backup, brought to this version."""
    same = same_people(live, conn)
    _reviews(live, conn, same)
    ok = {(o.lower(), h, p) for o, h, p in live.execute("SELECT owner, host, port FROM ai_hosts WHERE state = 'allowed'")}
    for o, h, p in conn.execute("SELECT owner, host, port FROM ai_hosts WHERE state = 'allowed'").fetchall():
        if (o.lower(), h, p) not in ok:   # an AI server on the home network: an admin decides again
            conn.execute("UPDATE ai_hosts SET state = 'waiting', decided = '', decided_by = '' WHERE owner = ? AND host = ? AND port = ?", (o, h, p))
    _choices(live, conn, same)
    _codes(live, conn, same)
    _spared(live, conn)


def _reviews(live, conn, same):
    """A review made private since, or deleted, is not shared again."""
    now_ = {r[0]: r[1] for t in ("reviews", "review_older") for r in live.execute("SELECT sid, shared FROM %s WHERE sid != ''" % t)}  # nosec B608 (fixed names)
    for t in ("reviews", "review_older"):
        off = [(sid,) for sid, owner in conn.execute("SELECT sid, owner FROM %s WHERE shared != 0 AND sid != ''" % t).fetchall()  # nosec B608 (fixed names)
               if (sid in now_ and not now_[sid]) or (sid not in now_ and str(owner).lower() in same)]
        conn.executemany("UPDATE %s SET shared = 0 WHERE sid = ?" % t, off)  # nosec B608 (fixed names)


def _choices(live, conn, same):
    """Sharing switched off, a permission taken away, requests paused, a list suspended: they stay so."""
    from .reqs import PERMS, defaults
    prefs = {o.lower(): _obj(d) for o, d in live.execute("SELECT owner, data FROM prefs").fetchall()}
    for o, d in conn.execute("SELECT owner, data FROM prefs").fetchall():
        then, today = _obj(d), prefs.get(o.lower()) or {}
        off = [k for k in ("share_ratings", "share_new") if then.get(k) is True and today.get(k) is not True] if o.lower() in same else []
        if off:
            then.update({k: False for k in off})
            conn.execute("UPDATE prefs SET data = ? WHERE owner = ?", (json.dumps(then), o))
    std = defaults()
    here = {o.lower(): _obj(d) for o, d in live.execute("SELECT owner, data FROM user_discover").fetchall()}
    copy = {o.lower(): (o, _obj(d)) for o, d in conn.execute("SELECT owner, data FROM user_discover").fetchall()}
    names = {str(r[0]).lower(): r[0] for r in conn.execute("SELECT username FROM users").fetchall()}
    for low in same:
        today, (o, then) = here.get(low) or {}, copy.get(low) or (names[low], {})
        new = dict(then)
        # the permissions are the row's own "perms", or the defaults
        a, b = dict(std, **_perms(today)), dict(std, **_perms(then))
        strict = {k: (a[k] or b[k]) if k == "released_only" else (a[k] and b[k]) for k in PERMS}
        if strict != b:
            new["perms"] = strict
        if today.get("paused") and not then.get("paused"):
            new.update({k: v for k, v in today.items() if k.startswith("paused")})
        if new != then:
            conn.execute("INSERT INTO user_discover (owner, data) VALUES (?, ?) ON CONFLICT(owner) DO UPDATE SET data = excluded.data", (o, json.dumps(new)))
    for rid, owner, ref, at, by, why in live.execute("SELECT id, owner, ref, suspended, suspended_by, suspend_reason FROM request_lists WHERE suspended != ''").fetchall():
        if str(owner).lower() in same:
            conn.execute("UPDATE request_lists SET suspended = ?, suspended_by = ?, suspend_reason = ? WHERE id = ? AND owner = ? AND ref = ? AND suspended = ''",
                         (at, by, why, rid, owner, ref))


def _perms(row):
    p = row.get("perms") if isinstance(row.get("perms"), dict) else {}
    from .reqs import PERMS
    return {k: bool(v) for k, v in p.items() if k in PERMS}


def _codes(live, conn, same):
    """Two-factor codes used since the backup do not work a second time."""
    now_ = {str(r[0]).lower(): r[1:] for r in live.execute("SELECT username, mfa_secret, mfa_last, recovery FROM users").fetchall()}

    def plain(name, v):
        try:
            return secretbox.decrypt(v, None, secretbox.for_mfa(name))
        except Exception:  # noqa: BLE001
            return None
    for name, secret, last, codes in conn.execute("SELECT username, mfa_secret, mfa_last, recovery FROM users WHERE mfa_enabled = 1").fetchall():
        low = str(name).lower()
        if low not in same or not secret or plain(name, secret) is None or plain(name, secret) != plain(name, now_[low][0]):
            continue
        try:
            left = [c for c in json.loads(codes or "[]") if c in json.loads(now_[low][2] or "[]")]
        except (ValueError, TypeError):
            continue
        conn.execute("UPDATE users SET mfa_last = ?, recovery = ? WHERE username = ?", (max(int(last or 0), int(now_[low][1] or 0)), json.dumps(left), name))


def _spared(live, conn):
    """Library care: "Don't delete" chosen since the backup, when the line is of the same title there."""
    for ref, by, at in live.execute("SELECT ref, set_by, set_at FROM care_plan WHERE mode = 'spare'").fetchall():
        table = {"r": "requests", "a": "care_added"}.get(ref[:1])
        if not table or not ref[1:].isdigit():
            continue
        sql = "SELECT app, kind, ext_id FROM %s WHERE id = ?" % table  # nosec B608 (fixed names)
        mine = live.execute(sql, (int(ref[1:]),)).fetchone()
        if mine and mine == conn.execute(sql, (int(ref[1:]),)).fetchone():
            conn.execute("INSERT INTO care_plan (ref, mode, set_by, set_at) VALUES (?, 'spare', ?, ?) ON CONFLICT(ref) DO UPDATE SET "
                         "mode = 'spare', days = 0, set_by = excluded.set_by, set_at = excluded.set_at", (ref, by, at))


# ---------------------------------------------------------------- a name that is another person's
def others(live, conn):
    """[(name, made then, made now)] of the accounts of the backup whose name belongs to another account today."""
    here = _people(live)
    return [(n, at, here[n]) for n, at in _people(conn).items() if n in here and here[n] != at]


def _tag(name, made):
    return hashlib.sha256(("%s|%s" % (name.lower(), made)).encode()).hexdigest()[:24]


def _files(name, tag=""):
    """(folder, start of the file name) of what is kept under a name; tag: put aside."""
    from . import ratesync, routes_me
    for path, exts in ((routes_me._avatar_base(name), (".jpg", ".png", ".webp")), (ratesync.path_of(name)[:-4], (".csv",))):
        for ext in exts:
            yield (os.path.join(os.path.dirname(path), "aside-" + tag) if tag else path) + ext


DDL_ASIDE = "CREATE TABLE IF NOT EXISTS plays_aside (tag TEXT NOT NULL, at INTEGER NOT NULL, data TEXT NOT NULL)"
ASIDE_DAYS = 90      # a restore can be undone as long as its things are aside


def sweep():
    """What has been aside for three months goes (leavers.tick, once a day)."""
    import glob
    from contextlib import closing
    from . import ratesync, routes_me
    from .tautulli import hdb
    old = time.time() - ASIDE_DAYS * 86400
    for d in (routes_me.AVATAR_DIR, ratesync.DIR):
        for f in glob.glob(os.path.join(glob.escape(d), "aside-*")):
            if os.path.getmtime(f) < old:
                os.remove(f)
    with closing(hdb()) as c:
        c.execute(DDL_ASIDE)
        c.execute("DELETE FROM plays_aside WHERE at < ?", (int(old),))
        c.commit()


def swap_people(pairs):
    """pairs from others(): today's things go aside with today's account, those of the account that is back return. A name
    whose things could not all be moved keeps them where they were. Turned round, (name, now, then), it undoes itself."""
    from contextlib import closing
    from .playlog import mark_dups
    from .tautulli import hdb, reset_counts
    at = time.time()
    for name, then, today in pairs:
        moved = []
        try:
            for src, dest in list(zip(_files(name), _files(name, _tag(name, today)))) + list(zip(_files(name, _tag(name, then)), _files(name))):
                if os.path.exists(src):
                    os.replace(src, dest)
                    moved.append((src, dest))
                    os.utime(dest)   # kept for ASIDE_DAYS from now
            with closing(hdb()) as c:
                me = "rv:" + name.lower()
                c.execute(DDL_ASIDE)
                cols = [r[1] for r in c.execute("PRAGMA table_info(plays)")]
                mine = c.execute("SELECT %s FROM plays WHERE user_id = ?" % ",".join(cols), (me,)).fetchall()  # nosec B608 (its own columns)
                c.executemany("INSERT INTO plays_aside (tag, at, data) VALUES (?, ?, ?)", [(_tag(name, today), int(at), json.dumps(dict(zip(cols, r)))) for r in mine])
                c.execute("DELETE FROM plays WHERE user_id = ?", (me,))
                for (d,) in c.execute("SELECT data FROM plays_aside WHERE tag = ?", (_tag(name, then),)).fetchall():
                    row = {k: v for k, v in _obj(d).items() if k in cols}
                    c.execute("INSERT OR IGNORE INTO plays (%s) VALUES (%s)" % (",".join(row), ",".join("?" * len(row))), list(row.values()))  # nosec B608 (its own columns)
                c.execute("DELETE FROM plays_aside WHERE tag = ?", (_tag(name, then),))
                mark_dups(c)
                c.commit()
            reset_counts()
        except Exception as e:  # noqa: BLE001  the restore itself is done
            log("app", "After the restore: the files of %s could not be put aside (%s)" % (name, describe(e)), "warn")
            for src, dest in reversed(moved):
                try:
                    os.replace(dest, src)
                except OSError:
                    pass
