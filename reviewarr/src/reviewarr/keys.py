"""0.8.13: library keys that belong to the title, not to a media server.

A movie is 'mv-<id>' and a show 'tv-<id>', where <id> is the title's IMDb id, else 'tvdb<n>' (shows), else
'tmdb<n>', else the id of the first server that has it ('px<Plex ratingKey>', 'jf<id>', 'em<id>', 'si<content id>').
A season is '<show key>~s<n>', an episode '<show key>~s<n>e<m>'. '~' never appears inside an id, so two keys never
meet. A key once given stays with its title: the previous library is asked first, so a title that later gains an
IMDb id, or moves from one media server to another, keeps its reviews, notes, lists, plays and pictures.

Libraries written before 0.8.13 used the Plex ratingKey (or 'jf<id>', 'em<id>', 'si_<id>') as the key; migrate()
moves them once to the new keys everywhere they are kept, after a backup, and remembers the old keys as aliases so
old links (notifications, bookmarks) still open the right page."""
import json
import os
import re
import shutil
import sqlite3
from contextlib import closing

from .util import CACHE_DIR, DATA, DB_PATH, HISTORY_DB, LIB_PATH, local_now, now, read_choices, read_json, write_json

VERSION = 2                                   # lib["keys"] once the library uses these keys
DB_VERSION = 814                              # PRAGMA user_version of reviews.db / history.db once moved (814: news posters)
ALIAS_PATH = os.path.join(DATA, "key-aliases.json")
KEY = re.compile(r"[A-Za-z0-9._~-]{1,240}")   # what a library key may hold (it names cache files)
SERVER_FIELDS = ("px", "jf", "em", "si")      # each media server's own id on a title
IMDB = re.compile(r"tt\d{1,12}")
_alias = {"at": None, "data": {"keys": {}, "refs": {}}}


def _clean(v):
    return re.sub(r"[^A-Za-z0-9._-]", "", str(v or ""))[:180]


def title_key(i, order=SERVER_FIELDS):
    """The key a movie or show gets from its own ids. order: the server ids to fall back on (the primary first)."""
    p = "mv-" if i["level"] == "movie" else "tv-"
    imdb = str(i.get("imdb") or "")
    if IMDB.fullmatch(imdb):
        return p + imdb
    if i["level"] == "show" and str(i.get("tvdb") or "").isdigit():
        return p + "tvdb" + str(i["tvdb"])
    if str(i.get("tmdb") or "").isdigit():
        return p + "tmdb" + str(i["tmdb"])
    for f in order:
        v = _clean(i.get(f))
        if v:
            return p + f + v
    return p + "x" + _clean(i.get("key"))


def _num(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 100000 else None


def child_key(show_key, i, order=SERVER_FIELDS):
    """A season or episode under its show's key: by number, else by the server's id of the item."""
    s, e = _num(i.get("season")), _num(i.get("episode"))
    if i["level"] == "season" and s is not None:
        return "%s~s%d" % (show_key, s)
    if i["level"] == "episode" and s is not None and e is not None:
        return "%s~s%de%d" % (show_key, s, e)
    sid = next((_clean(i.get(f)) for f in order if _clean(i.get(f))), "") or _clean(i.get("key"))
    return "%s~x%s" % (show_key, sid)


def _sticky_index(prev, same_servers):
    """{(level, id name, value): key} of the previous library's movies and shows (server ids only for the servers that
    are still the same server)."""
    out = {}
    for k, i in (prev or {}).items():
        if i.get("level") not in ("movie", "show") or not str(k).startswith(("mv-", "tv-")):
            continue
        for name in ("imdb", "tvdb", "tmdb"):
            v = str(i.get(name) or "")
            if v and (name != "tvdb" or i["level"] == "show"):
                out.setdefault((i["level"], name, v), k)
        for f in same_servers:
            v = str(i.get(f) or "")
            if v:
                out.setdefault((i["level"], f, v), k)
    return out


def _sticky(i, index, taken, same_servers):
    names = [n for n in ("imdb", "tvdb", "tmdb") if n != "tvdb" or i["level"] == "show"] + list(same_servers)
    for n in names:
        v = str(i.get(n) or "")
        k = index.get((i["level"], n, v)) if v else None
        if k and k not in taken:
            return k
    return None


GROUPS = {"px": ("px", "thumb", "art", "rating", "pg"), "jf": ("jf", "jf_p", "jf_b"), "em": ("em", "em_p", "em_b"),
          "si": ("si", "si_p", "si_b")}


def copies(i, f):
    """Every id a title has on one media server (f: px, jf, em, si): two copies of it are one title of the library."""
    more = (i.get("also") or {}).get(f) if isinstance(i.get("also"), dict) else None
    return [str(x) for x in [i.get(f)] + (more if isinstance(more, list) else []) if x]


def fold(a, b):
    """b is the same title as a (two copies on one server, or a key met twice): a keeps both."""
    a["watched"] = bool(a.get("watched") or b.get("watched"))
    a["watched_at"] = max(a.get("watched_at") or "", b.get("watched_at") or "")
    for n in ("imdb", "tmdb", "tvdb"):
        if not a.get(n) and b.get(n):
            a[n] = b[n]
    for f, group in GROUPS.items():
        if not a.get(f) and b.get(f):
            for g in group:
                if g in b:
                    a[g] = b[g]
        ids = copies(a, f) + copies(b, f)   # 0.9.8: the ids of every copy, so a play of any of them is of this title
        more = [x for x in dict.fromkeys(ids) if x != str(a.get(f) or "")]
        if more:
            a["also"] = dict(a.get("also") or {}, **{f: more})
    for n in ("eps_total", "eps_seen"):
        if isinstance(b.get(n), int):
            a[n] = max(int(a.get(n) or 0), b[n])


def assign(items, prev=None, order=SERVER_FIELDS, same_servers=()):
    """The library with its stable keys: (new items {key: item}, {old key: new key}). items: the titles of every
    server merged, under the keys of the servers they came from."""
    index = _sticky_index(prev, same_servers)
    out, moved = {}, {}
    for i in items.values():
        if i["level"] not in ("movie", "show"):
            continue
        k = _sticky(i, index, out, same_servers) or title_key(i, order)
        moved[i["key"]] = k
        if k in out:
            fold(out[k], i)
        else:
            out[k] = dict(i, key=k)
    for lv in ("season", "episode"):
        for i in items.values():
            if i["level"] != lv:
                continue
            show = moved.get(i.get("show_key") or "")
            if not show:   # its show is not in the library: under a key of its own
                show = "tv-" + next((f + _clean(i.get(f)) for f in order if _clean(i.get(f))), "x" + _clean(i["key"]))
            k = child_key(show, i, order)
            moved[i["key"]] = k
            if k in out:
                fold(out[k], i)
                continue
            n = dict(i, key=k, show_key=show if i.get("show_key") else "")
            if lv == "episode":
                n["season_key"] = moved.get(i.get("season_key") or "", "")
                if not n["season_key"] and _num(i.get("season")) is not None and i.get("show_key"):
                    n["season_key"] = "%s~s%d" % (show, i["season"])
            out[k] = n
    for i in out.values():   # an episode whose season was not read: no season key pointing nowhere
        if i["level"] == "episode" and i.get("season_key") and i["season_key"] not in out:
            i["season_key"] = ""
    return out, moved


# ---------------------------------------------------------------- old keys still opening the right page
def aliases():
    try:
        at = os.path.getmtime(ALIAS_PATH)
    except OSError:
        return _alias["data"]
    if at != _alias["at"]:
        try:
            d = read_choices(ALIAS_PATH)
        except OSError:   # there, but not readable now: what was read before stays, and it is tried again
            return _alias["data"]
        _alias.update(at=at, data={"keys": d.get("keys") if isinstance(d.get("keys"), dict) else {},
                                   "refs": d.get("refs") if isinstance(d.get("refs"), dict) else {}})
    return _alias["data"]


def alias_key(key):
    return aliases()["keys"].get(str(key or ""), "")


def alias_ref(ref):
    return aliases()["refs"].get(str(ref or ""), "")


def _aliases_now():
    """The old addresses, before writing them again: raises when the file is there but cannot be read."""
    read_choices(ALIAS_PATH)
    return aliases()


def _add_aliases(keys, refs):
    d = _aliases_now()
    data = {"keys": dict(d["keys"]), "refs": dict(d["refs"])}
    data["keys"].update({k: v for k, v in keys.items() if k != v})
    data["refs"].update({k: v for k, v in refs.items() if k != v})
    for kind in ("keys", "refs"):   # an older alias that pointed at a key now moved again follows it
        m = data[kind]
        for k, v in list(m.items()):
            m[k] = m.get(v, v) if m.get(v, v) != k else v
    write_json(ALIAS_PATH, data)
    _alias["at"] = None


def move_refs(pairs, stay=None, taken=()):
    """0.8.13 Fix match: a title's ref changed (an IMDb id given by hand, or taken back): its reviews, drafts, notes and
    tags follow, and the old ref still opens it. Undoing a move drops the alias that pointed the other way. 0.9.8: pairs
    {old: new} of the title and of its seasons and episodes. stay: what rows_at() found under the old refs before the title
    came there: it is of another title and does not move. taken: old refs that are another title's: they never lead here."""
    pairs = {str(a): str(b) for a, b in pairs.items() if a and b and a != b}
    if not pairs:
        return
    d = _aliases_now()
    refs = dict(d["refs"])
    for new in pairs.values():
        refs.pop(new, None)
    for k, v in list(refs.items()):
        if v in pairs:
            refs[k] = pairs[v]
    refs.update({a: b for a, b in pairs.items() if a not in taken})
    refs = {a: b for a, b in refs.items() if a != b}
    write_json(ALIAS_PATH, {"keys": dict(d["keys"]), "refs": refs})
    _alias["at"] = None
    move_db({}, pairs, stay=stay)


# ---------------------------------------------------------------- moving the data kept under old keys
KEY_COLS = (("reviews", "plex_key", "key"), ("reviews", "ref", "ref"), ("review_older", "ref", "ref"), ("drafts", "item_key", "key"), ("drafts", "ref", "ref"), ("draft_more", "ref", "ref"),
            ("notes", "item_key", "key"), ("notes", "ref", "ref"), ("tags", "ref", "ref"), ("seen", "key", "key"),
            ("follows", "item_key", "key"), ("mal_match", "item_key", "key"), ("issues", "item_key", "key"),
            ("requests", "item_key", "key"), ("care_plan", "ref", "ref"), ("care_history", "ref", "ref"),
            ("news", "ref", "key"), ("news", "link", "link"), ("news", "poster", "img"), ("notices", "link", "link"))
# what tells a row of these tables from the others with the same ref (rows_at)
ROW_ID = {"reviews": ("owner",), "review_older": ("id",), "drafts": ("owner",), "draft_more": ("owner", "target"), "notes": ("id",),
          "tags": ("owner", "tag"), "care_plan": ("ref",), "care_history": ("id",)}
LINK = re.compile(r"#/title/([^/?#]+)(.*)", re.S)
IMG = re.compile(r"/api/img/([^/?#]+)(/.*)", re.S)   # a picture address kept in a row (Spotlight's Your shows)


def _new_value(kind, v, keys, refs):
    if not isinstance(v, str) or not v:
        return v
    if kind == "key":
        return keys.get(v, v)
    if kind == "ref":
        return refs.get(v, v)
    if kind == "img":
        m = IMG.fullmatch(v)
        return "/api/img/" + keys[m.group(1)] + m.group(2) if m and m.group(1) in keys else v
    m = LINK.fullmatch(v)
    if m and m.group(1) in keys:
        return "#/title/" + keys[m.group(1)] + m.group(2)
    return v


def _mark(row):
    return "|".join(str(x).lower() for x in row)


def rows_at(refs):
    """{table: [ref|row]} of everything kept under these refs, and the seasons kept as they are (prefs)."""
    out, refs = {}, sorted({str(r) for r in refs if r})
    with closing(sqlite3.connect(DB_PATH, timeout=30)) as c:
        for table, cols in ROW_ID.items():
            for r in refs:
                out.setdefault(table, []).extend(_mark((r,) + x) for x in c.execute("SELECT %s FROM %s WHERE ref = ?" % (", ".join(cols), table), (r,)))  # nosec B608 (fixed names)
        for owner, data in c.execute("SELECT owner, data FROM prefs"):
            out.setdefault("prefs", []).extend(_mark((x, owner)) for x in _kept_seasons(data) if x.rsplit("#", 1)[0] in refs)
    return {t: v for t, v in out.items() if v}


def _kept_seasons(data):
    try:
        keep = json.loads(data).get("season_keep")
    except (ValueError, AttributeError):
        return []
    return [x for x in keep if isinstance(x, str) and "#" in x] if isinstance(keep, list) else []


def move_db(keys, refs, path=None, stay=None):
    """Every key and ref of reviews.db moved to the new ones. A row whose new place is taken (the same title twice)
    stays where it was: the alias still finds it. stay: rows (rows_at) that do not move. Returns {table.column: rows moved}."""
    done, stay = {}, {t: set(v) for t, v in (stay or {}).items() if isinstance(v, list)}
    with closing(sqlite3.connect(path or DB_PATH, timeout=30)) as c:
        have = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        for table, col, kind in KEY_COLS:
            if table not in have:
                continue
            rows = c.execute("SELECT rowid, %s FROM %s" % (col, table)).fetchall()  # nosec B608 (fixed names)
            n = 0
            if kind == "ref" and stay.get(table):
                still = {r[0] for r in c.execute("SELECT rowid, ref, %s FROM %s" % (", ".join(ROW_ID[table]), table)) if _mark(r[1:]) in stay[table]}  # nosec B608
                rows = [r for r in rows if r[0] not in still]
            for rid, v in rows:
                nv = _new_value(kind, v, keys, refs)
                if nv != v:
                    n += c.execute("UPDATE OR IGNORE %s SET %s = ? WHERE rowid = ?" % (table, col), (nv, rid)).rowcount  # nosec B608
            done["%s.%s" % (table, col)] = n
        if "prefs" in have:   # "Keep as it is" of finished seasons: '<ref>#<season>'
            n = 0
            for owner, data in c.execute("SELECT owner, data FROM prefs").fetchall():
                try:
                    p = json.loads(data)
                except ValueError:
                    continue
                keep = p.get("season_keep") if isinstance(p, dict) else None
                if not isinstance(keep, list):
                    continue
                new = [refs.get(x.rsplit("#", 1)[0], x.rsplit("#", 1)[0]) + "#" + x.rsplit("#", 1)[1]
                       if isinstance(x, str) and "#" in x and _mark((x, owner)) not in stay.get("prefs", ()) else x for x in keep]
                if new != keep:
                    p["season_keep"] = new
                    c.execute("UPDATE prefs SET data = ? WHERE owner = ?", (json.dumps(p), owner))
                    n += 1
            done["prefs.season_keep"] = n
        c.execute("PRAGMA user_version = %d" % DB_VERSION)
        c.commit()
    from .mal import forget_matches   # 0.8.15: MAL matches are kept in memory
    forget_matches()
    return done


def move_plays(keys, path=None):
    """The plays of the viewing history under the new keys; a Tautulli play (Plex only) keeps its Plex id as raw so
    later scans map it again."""
    p = path or HISTORY_DB
    if not os.path.exists(p):
        return 0
    n = 0
    with closing(sqlite3.connect(p, timeout=30)) as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'plays'").fetchone():
            return 0
        cols = {r[1] for r in c.execute("PRAGMA table_info(plays)")}
        raw = {"server_type", "raw_key", "raw_parent", "raw_grand"} <= cols
        rows = c.execute("SELECT row_id, rating_key, parent_key, grand_key%s FROM plays" % (
            ", server_type, raw_key" if raw else "")).fetchall()  # nosec B608 (fixed names)
        for r in rows:
            rid, k, pk, gk = r[:4]
            new = (keys.get(k or "", k), keys.get(pk or "", pk), keys.get(gk or "", gk))
            if raw and not r[4] and not r[5]:   # Tautulli: the Plex ids, kept for the next scans
                c.execute("UPDATE plays SET server_type = 'plex', raw_key = ?, raw_parent = ?, raw_grand = ? WHERE row_id = ?",
                          (k or "", pk or "", gk or "", rid))
            if new != (k, pk, gk):
                c.execute("UPDATE plays SET rating_key = ?, parent_key = ?, grand_key = ? WHERE row_id = ?", new + (rid,))
                n += 1
        c.execute("PRAGMA user_version = %d" % DB_VERSION)
        c.commit()
    return n


def db_version(path=None):
    try:
        with closing(sqlite3.connect(path or DB_PATH, timeout=15)) as c:
            return c.execute("PRAGMA user_version").fetchone()[0]
    except sqlite3.Error:
        return 0


def _move_json(path, keys):
    d = read_json(path, None)
    if isinstance(d, dict) and any(k in keys for k in d):
        write_json(path, {keys.get(k, k): v for k, v in d.items()})


def _move_files(renames):
    n = 0
    for old, new in renames:
        try:
            if os.path.exists(old) and not os.path.exists(new):
                os.replace(old, new)
                n += 1
        except OSError:
            pass
    return n


def _picture_renames(items, keys):
    """(old file, new file) of every cached picture and cast list of the titles that change key."""
    from . import images
    out = []
    for i in items.values():
        new = keys.get(i["key"])
        if not new or new == i["key"]:
            continue
        for kind in images.SIZES:
            for name in images.names_for(i, kind).values():
                if name.startswith(i["key"] + "-"):
                    d = os.path.join(CACHE_DIR, "img", kind)
                    out.append((os.path.join(d, name), os.path.join(d, new + name[len(i["key"]):])))
        cast = os.path.join(CACHE_DIR, "cast")
        out.append((os.path.join(cast, i["key"] + ".json"), os.path.join(cast, new + ".json")))
    return out


def backup_before():
    """A copy of what the move changes: reviews.db (a normal signed backup) and, next to it, the library, the
    viewing history and the kind corrections. Returns the folder of the extra copies."""
    from .backups import backup_dir, make_backup
    make_backup("before-keys")
    folder = os.path.join(backup_dir()[0], "before-keys-" + local_now().strftime("%Y%m%d-%H%M%S"))
    os.makedirs(folder, exist_ok=True)
    for p in (LIB_PATH, HISTORY_DB, os.path.join(DATA, "kind_override.json"), os.path.join(DATA, "kind_auto.json")):
        if os.path.exists(p):
            shutil.copy2(p, os.path.join(folder, os.path.basename(p)))
    return folder


def follow(prev, new):
    """0.8.13 fix: a scan gave a title another key (another mix of servers read, an id a server added or lost): what
    was kept under its old key follows it, as at the first move (reviews, drafts, notes, follows, Spotlight rows,
    plays, kind choices, cached pictures), and the old key and ref still open it. A title is followed only when its
    old key is gone and exactly one title of the new library shares one of its ids. Returns how many keys moved."""
    prev, new = prev or {}, new or {}
    by_id = {}
    for k, i in new.items():
        if i.get("level") in ("movie", "show"):
            for n in ("imdb", "tmdb", "tvdb"):
                v = str(i.get(n) or "")
                if v and (n != "tvdb" or i["level"] == "show"):
                    by_id.setdefault((i["level"], n, v), set()).add(k)
    keys = {}
    for k, i in prev.items():
        if i.get("level") not in ("movie", "show") or k in new:
            continue
        hits = set()
        for n in ("imdb", "tmdb", "tvdb"):
            v = str(i.get(n) or "")
            if v and (n != "tvdb" or i["level"] == "show"):
                hits |= by_id.get((i["level"], n, v), set())
        if len(hits) == 1:
            keys[k] = hits.pop()
    if not keys:
        return 0
    for k, i in prev.items():   # their seasons and episodes: the same place under the new show key
        top, sep, rest = str(k).partition("~")
        if sep and top in keys and k not in new and keys[top] + "~" + rest in new:
            keys[k] = keys[top] + "~" + rest
    refs = {}
    for k, v in keys.items():
        a, b = (prev.get(k) or {}).get("ref"), (new.get(v) or {}).get("ref")
        if a and b and a != b:
            refs.setdefault(a, b)
    _add_aliases(keys, refs)
    move_db(keys, refs)
    move_plays(keys)
    for name in ("kind_override.json", "kind_auto.json", "match_override.json"):
        _move_json(os.path.join(DATA, name), keys)
    _move_files(_picture_renames(prev, keys))
    return len(keys)


def old_plex_ids(items):
    """A library written before 0.8.13: its Plex titles were keyed by their ratingKey; they now carry it as 'px'."""
    from .plex import KEY as PLEX_KEY
    for i in items.values():
        if i.get("source", "plex") == "plex" and not i.get("px") and PLEX_KEY.fullmatch(str(i.get("key") or "")):
            i["px"] = i["key"]


def migrate(lib):
    """Move a library written before 0.8.13 to the new keys (once). lib: library.lib. Returns a summary or None."""
    from . import library
    items = lib.get("items") or {}
    if lib.get("keys") == VERSION or not items:
        lib["keys"] = VERSION
        return None
    old_plex_ids(items)
    new, keys = assign(items, order=library.server_order_fields())
    library.finalize(new)
    refs = {}
    for k, i in items.items():
        n = new.get(keys.get(k, ""))
        if n and i.get("ref") and n.get("ref") and i["ref"] != n["ref"]:
            refs.setdefault(i["ref"], n["ref"])
    folder = backup_before()
    renames = _picture_renames(items, keys)
    _add_aliases(keys, refs)
    moved = move_db(keys, refs)
    plays = move_plays(keys)
    for name in ("kind_override.json", "kind_auto.json"):
        _move_json(os.path.join(DATA, name), keys)
    pics = _move_files(renames)
    lib.update(items=new, keys=VERSION)
    library.save_lib()
    library.apply_kind(new)
    out = {"titles": len(items), "keys": sum(1 for k, v in keys.items() if k != v), "refs": len(refs), "plays": plays,
           "files": pics, "rows": sum(moved.values()), "backup": os.path.basename(folder), "at": now()}
    library._log("Library keys moved to server-neutral keys: %(keys)d keys, %(refs)d refs, %(rows)d rows, %(plays)d plays, "
                 "%(files)d cached pictures (copies in backups/%(backup)s)" % out)
    return out


def catch_up_db(path=None):
    """A reviews.db that still holds old keys (restored from a backup made before the move): moved with the aliases."""
    if db_version(path) >= DB_VERSION:
        return None
    a = aliases()
    if not a["keys"] and not a["refs"]:
        return None
    return move_db(a["keys"], a["refs"], path)


def catch_up_plays():
    if not os.path.exists(HISTORY_DB) or db_version(HISTORY_DB) >= DB_VERSION:
        return 0
    return move_plays(aliases()["keys"])

