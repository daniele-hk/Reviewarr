"""What a full backup holds beside the database and the settings (0.9.8): the viewing history, what was corrected by hand
(Fix match, the kind of a title, the old names of the library keys), the photos, the pictures of the channels, the ratings
files and the admin's own artwork.

The file is locked with the master key (backups.py), so nobody without it can make one; all the same every name, size and
kind is checked before anything is written, and only names made here are ever written to.
Coming back, these only add what is missing: a play, a correction or a photo that is here today is never replaced. When
something fails, what was added is taken away again.
Never inside: the two secret keys, the event log, and what Reviewarr makes again by itself (library, covers, TMDB answers).
"""
import json
import os
import re
import shutil
import sqlite3
import zipfile
from contextlib import closing

from .db import db
from .logs import log
from .util import DATA, HISTORY_DB, change_json, describe, read_json, write_file

MB = 1024 * 1024
MAPS = ("kind_override.json", "kind_auto.json", "match_override.json")   # {library key: a choice}
ALIASES = "key-aliases.json"                                             # {"keys": {old: new}, "refs": {old: new}}
PHOTO = re.compile(r"avatars/[0-9a-f]{24}\.(?:jpg|png|webp)")
RATINGS = re.compile(r"ratingsync/[0-9a-f]{40}\.csv")
ICON = re.compile(r"channel_icons/([0-9]{1,12})\.(?:png|jpeg|gif)")
ART = re.compile(r"artwork/([^/\\:\x00-\x1f]{1,200})/([^/\\:\x00-\x1f]{1,200}\.(?:jpg|jpeg|png|webp))", re.I)
MOST_FILES, MOST_BYTES = 50000, 600 * MB   # of all of these together, the two databases apart (each has its own limit)


def limit_of(name):
    """The largest size of a file of a full backup, 0 when it has no place there."""
    if name == "history.db":
        return 2 * 1024 * MB
    if name in MAPS or name == ALIASES:
        return 30 * MB
    if PHOTO.fullmatch(name):
        return 3 * MB
    if RATINGS.fullmatch(name):
        return 11 * MB
    if ICON.fullmatch(name):
        return 10 * MB
    m = ART.fullmatch(name)
    return 10 * MB if m and not any(x.startswith(".") for x in m.groups()) else 0


# ---------------------------------------------------------------- making one
def _files():
    """[(path, name in the backup)] of the photos and ratings files of today's accounts, and the pictures of the channels."""
    from .notify import icon_file
    from .withdrawn import _files as of_name
    with db() as c:
        users = [r[0] for r in c.execute("SELECT username FROM users")]
        chans = [r[0] for r in c.execute("SELECT id FROM channels")]
    paths = [p for u in users for p in of_name(u)] + [icon_file(cid)[0] for cid in chans]
    for p in paths:
        if p and os.path.isfile(p) and not os.path.islink(p):
            yield p, "%s/%s" % (os.path.basename(os.path.dirname(p)), os.path.basename(p))


def _artwork():
    """[(path, name, size)] of the admin's own pictures (localart.py reads the same ones)."""
    from . import localart
    out = []
    try:
        folders = [d for d in os.scandir(localart.ROOT) if d.is_dir(follow_symlinks=False) and localart._plain(d)]
    except OSError:
        return out
    for d in folders:
        try:
            for f in os.scandir(d.path):
                name, st = "artwork/%s/%s" % (d.name, f.name), localart._plain(f)
                if st and f.is_file(follow_symlinks=False) and 0 < st.st_size <= localart.MAX_BYTES and limit_of(name):
                    out.append((f.path, name, st.st_size))
        except OSError:
            continue
    return out


def add(z, tmp, room):
    """Writes everything into the open zip z. room(): the bytes still free in a backup that can be restored. Returns what
    had to stay out: [] or ["artwork"] (the only one that can be larger than a backup can be)."""
    if os.path.exists(HISTORY_DB):
        copy = os.path.join(tmp, "history.db")
        with closing(sqlite3.connect(HISTORY_DB, timeout=30)) as c:
            c.execute("VACUUM INTO ?", (copy,))
        z.write(copy, "history.db")
        os.remove(copy)
    for name in MAPS + (ALIASES,):
        d = read_json(os.path.join(DATA, name), {})
        if isinstance(d, dict) and d:
            z.writestr(name, json.dumps(d))
    for path, name in _files():
        if limit_of(name) >= os.path.getsize(path):
            z.write(path, name)
    art = _artwork()
    if not art:
        return []
    if len(art) > MOST_FILES - 5000 or sum(size + 2 * len(name.encode()) + 200 for _p, name, size in art) > room():
        return ["artwork"]
    for path, name, _size in art:
        z.write(path, name, compress_type=zipfile.ZIP_STORED)   # pictures do not get smaller
    return []


# ---------------------------------------------------------------- opening one
def check(infos):
    """The files beside the database and the settings: known names, once each, not too many nor too large together."""
    names = [i.filename for i in infos]
    if len(names) != len(set(names)) or len(names) > MOST_FILES or sum(i.file_size for i in infos if i.filename not in ("reviews.db", "history.db")) > MOST_BYTES:
        raise ValueError("This is not a Reviewarr full backup")


def _history(z, tmp):
    """The path of the history of the backup, taken out and checked like every database, None without one."""
    from .backups import _check_db
    if "history.db" not in z.namelist():
        return None
    path = os.path.join(tmp, "history.db")
    with z.open("history.db") as src, open(path, "wb") as f:
        shutil.copyfileobj(src, f, MB)
    _check_db(path)
    with closing(sqlite3.connect(path)) as c:
        if not {"row_id", "user_id", "rating_key", "started", "source"} <= {r[1] for r in c.execute("PRAGMA table_info(plays)")}:
            return None
    return path


def _map(z, name):
    try:
        d = json.loads(z.read(name)) if name in z.namelist() else {}
    except (ValueError, RecursionError):
        raise ValueError("The backup cannot be read") from None
    return d if isinstance(d, dict) else {}


def look(z, tmp):
    """What the window shows before a restore: {plays, corrections, photos, artwork}."""
    names, path, plays = z.namelist(), _history(z, tmp), 0
    if path:
        with closing(sqlite3.connect(path)) as c:
            plays = c.execute("SELECT COUNT(*) FROM plays").fetchone()[0]
        os.remove(path)
    return {"plays": plays, "corrections": sum(len(_map(z, n)) for n in ("kind_override.json", "match_override.json")),
            "photos": sum(1 for n in names if PHOTO.fullmatch(n)), "artwork": sum(1 for n in names if ART.fullmatch(n))}


# ---------------------------------------------------------------- coming back
def put_in(z, tmp):
    """After the database and the settings of the backup are in place. All or nothing: when it raises, nothing is left."""
    path = _history(z, tmp)
    maps = {n: {str(k): v for k, v in _map(z, n).items()} for n in MAPS}
    alias = _map(z, ALIASES)
    undo = []
    try:
        _photos(z, undo)
        for name, d in maps.items():
            if d:
                _add_map(os.path.join(DATA, name), d, undo)
        _add_aliases(alias, undo)
        if path:
            _add_plays(path)
    except BaseException:
        for back in reversed(undo):
            try:
                back()
            except Exception as e:  # noqa: BLE001  the others go on
                log("app", "After a restore that failed: %s" % describe(e), "warn")
        raise
    _add_artwork(z)


def _new_file(path, data, undo):
    write_file(path, data)
    undo.append(lambda: os.remove(path))


def _picture(data):
    from .localart import _magic_ok
    return _magic_ok(data[:12]) or data[:4] == b"GIF8"


def _photos(z, undo):
    from . import notify, ratesync
    from .routes_me import _avatar_path
    from .withdrawn import _files as of_name
    names = set(z.namelist())
    with db() as c:
        users = [r[0] for r in c.execute("SELECT username FROM users")]
        chans = [r[0] for r in c.execute("SELECT id FROM channels")]
    for who in users:
        photo = _avatar_path(who)
        for p in of_name(who):
            name = "%s/%s" % (os.path.basename(os.path.dirname(p)), os.path.basename(p))
            if name not in names or os.path.exists(p) or (photo and PHOTO.fullmatch(name)):
                continue
            data = z.read(name)
            if RATINGS.fullmatch(name) or _picture(data):
                _new_file(p, data, undo)
        ratesync._cache.pop(who.lower(), None)
    for cid in chans:
        for ext in ("png", "jpeg", "gif"):
            name = "channel_icons/%d.%s" % (cid, ext)
            if name in names and not notify.icon_file(cid)[0]:
                data = z.read(name)
                if _picture(data):
                    _new_file(os.path.join(notify.ICON_DIR, "%d.%s" % (cid, ext)), data, undo)


def _add_map(path, d, undo):
    added = []

    def change(here):
        for k, v in d.items():
            if k not in here:
                here[k] = v
                added.append(k)
    change_json(path, change)
    undo.append(lambda: change_json(path, lambda here: [here.pop(k, None) for k in added]))


def _add_aliases(d, undo):
    """An old name leads where it leads today; one of the backup is taken when it is not known, nor is a name in use here."""
    from . import keys
    got = {kind: {str(a): b for a, b in (d.get(kind) if isinstance(d.get(kind), dict) else {}).items() if isinstance(b, str)} for kind in ("keys", "refs")}
    if not got["keys"] and not got["refs"]:
        return
    added = []

    def change(here):
        for kind, new in got.items():
            have = here.setdefault(kind, {})
            ends = set(have.values())
            for a, b in new.items():
                b = have.get(b, b)   # moved again since
                if a not in have and a not in ends and a != b:
                    have[a] = b
                    added.append((kind, a))
    change_json(keys.ALIAS_PATH, change)
    keys._alias["at"] = None

    def back():
        change_json(keys.ALIAS_PATH, lambda here: [here[kind].pop(a, None) for kind, a in added])
        keys._alias["at"] = None
    undo.append(back)


def _add_plays(path):
    """The plays that are not here. Those Reviewarr recorded always; those read from Tautulli or Tracearr only when they are
    of the source in use, or the source is not chosen yet: the two never mix."""
    from . import keys
    from .history import tell_apart
    from .playlog import _lock, mark_dups
    from .tautulli import hdb, reset_counts
    from .tracearr import source
    moved = keys.aliases()["keys"]
    if moved:
        keys.move_plays(moved, path=path)
    of = "SELECT DISTINCT COALESCE(source, '') FROM %s WHERE COALESCE(source, '') != 'builtin'"
    now = source()
    with _lock, closing(hdb()) as c:
        c.execute("ATTACH DATABASE ? AS old", (path,))
        there = {r[1] for r in c.execute("PRAGMA old.table_info(plays)")}
        cols = ",".join(r[1] for r in c.execute("PRAGMA main.table_info(plays)") if r[1] in there)
        here, then = ({r[0] for r in c.execute(of % t)} for t in ("main.plays", "old.plays"))  # nosec B608 (fixed names)
        others = (not now and not here) or then <= here | {now, ""}
        n = c.execute("INSERT OR IGNORE INTO main.plays (%s) SELECT %s FROM old.plays WHERE source = 'builtin' OR ?" % (cols, cols), (int(others),)).rowcount  # nosec B608 (its own columns)
        tell_apart(c)
        mark_dups(c)
        c.commit()
        c.execute("DETACH DATABASE old")
    reset_counts()
    log("app", "Full backup: %d plays added to the viewing history%s" % (n, "" if others else " (those of another source were left out)"))


def _add_artwork(z):
    """Last and apart: the folder may be mapped read-only, and a picture that does not come back undoes nothing."""
    from . import localart
    root, bad, n = os.path.realpath(localart.ROOT), 0, 0
    for name in z.namelist():
        m = ART.fullmatch(name)
        if not m:
            continue
        folder = os.path.join(root, m.group(1))
        path = os.path.join(folder, m.group(2))
        try:
            if os.path.lexists(path) or not localart._inside(path, root):
                continue
            data = z.read(name)
            if localart._magic_ok(data[:12]):
                os.makedirs(folder, exist_ok=True)
                write_file(path, data)
                n += 1
        except (OSError, ValueError):
            bad += 1
    if n or bad:
        log("app", "Full backup: %d artwork pictures put back%s" % (n, ", %d could not be written" % bad if bad else ""), "warn" if bad else "info")
        try:
            localart.rescan()
        except Exception as e:  # noqa: BLE001  the next scan reads the folder again
            log("app", "Artwork not read again: %s" % describe(e), "warn")
