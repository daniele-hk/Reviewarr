"""Artwork from a local folder (0.8.4): the admin's own posters, backdrops, season posters and episode
images in /data/artwork, one subfolder per title, named like Kometa / Plex asset folders.

Only this folder is ever read: no symlinks or junctions, no path that resolves outside it, no subfolder deeper than
the title's own, only JPEG / PNG / WebP files (checked by their first bytes, not their name) up to MAX_BYTES. A file is
copied into the artwork cache when first shown, checked again at that moment, and served from there like the others.
The folder is read again after every library scan and with Rescan in Settings; nothing here makes a request."""
import hashlib
import os
import re
import stat
import threading
import time
import unicodedata

from .util import CACHE_DIR, DATA

ROOT = os.path.join(DATA, "artwork")
MAX_BYTES = 10 * 1024 * 1024
MAX_FOLDERS = 20000
MAX_FILES = 2000            # in one title folder
MAX_UNMATCHED = 200         # listed in Settings
LARGE_BYTES = 1024 * 1024   # used, but slower to load: listed in Settings so a smaller file can replace it
EXTS = (".jpg", ".jpeg", ".png", ".webp")

_lock = threading.Lock()
_idx = {"built": False, "map": {}, "folders": 0, "matched": 0, "images": 0, "unmatched": [], "large": [], "at": 0.0,
        "sig": "", "missing": False}

POSTER = {"poster", "folder", "cover"}
BACKDROP = {"background", "fanart", "backdrop", "art"}
_SEASON = re.compile(r"season[ _.-]?0*(\d{1,3})(?:[ _.-]?poster)?", re.I)
_EPISODE = re.compile(r"s0*(\d{1,3})[ _.-]?e0*(\d{1,4})", re.I)
_IMDB = re.compile(r"\b(tt\d{7,10})\b", re.I)
_TMDB = re.compile(r"\btmdb(?:id)?[ _=-]?(\d{1,9})\b", re.I)
_TVDB = re.compile(r"\btvdb(?:id)?[ _=-]?(\d{1,9})\b", re.I)
_YEAR = re.compile(r"\((\d{4})\)")


def norm(t):
    """A title for matching: accents, case and punctuation do not count (Shōgun = Shogun, "Spider-Man" = "spider man")."""
    t = unicodedata.normalize("NFKD", str(t or ""))
    t = "".join(c for c in t if not unicodedata.combining(c)).lower().replace("&", " and ")
    return re.sub(r"[^0-9a-z]+", " ", t).strip()


def parse_folder(name):
    """{imdb, tmdb, tvdb, year, title} from a folder name: "Dune (2021)", "tt1160419", "Dune (2021) {tmdb-438631}"..."""
    imdb, tmdb, tvdb = _IMDB.search(name), _TMDB.search(name), _TVDB.search(name)
    rest = name
    for m in (imdb, tmdb, tvdb):
        if m:
            rest = rest.replace(m.group(0), " ")
    rest = re.sub(r"[\[{(]\s*[\]})]", " ", rest)          # brackets left empty by the ids
    year = _YEAR.search(rest)
    if year:
        rest = rest[:year.start()] + " " + rest[year.end():]
    return {"imdb": imdb.group(1).lower() if imdb else "", "tmdb": tmdb.group(1) if tmdb else "",
            "tvdb": tvdb.group(1) if tvdb else "", "year": int(year.group(1)) if year else None, "title": norm(rest)}


def file_kind(stem):
    """('poster'|'backdrop', None, None), ('season', n, None), ('episode', season, episode) or None."""
    s = stem.strip().lower()
    if s in POSTER:
        return "poster", None, None
    if s in BACKDROP:
        return "backdrop", None, None
    if s == "specials":
        return "season", 0, None
    m = _SEASON.fullmatch(s)
    if m:
        return "season", int(m.group(1)), None
    m = _EPISODE.fullmatch(s)
    if m:
        return "episode", int(m.group(1)), int(m.group(2))
    return None


def _inside(path, root):
    """The real path of `path` is inside `root` (symlinks and junctions resolved)."""
    try:
        real = os.path.realpath(path)
    except (OSError, ValueError):
        return False
    return os.path.normcase(real).startswith(os.path.normcase(root) + os.sep)


def _plain(entry):
    """A real file or folder (no symlink, no junction): None for anything else."""
    try:
        if entry.is_symlink():
            return None
        st = entry.stat(follow_symlinks=False)
    except OSError:
        return None
    if getattr(os.path, "isjunction", None) and os.path.isjunction(entry.path):
        return None
    return st


def _magic_ok(head):
    return head[:3] == b"\xff\xd8\xff" or head[:8] == b"\x89PNG\r\n\x1a\n" or (head[:4] == b"RIFF" and head[8:12] == b"WEBP")


def _matcher(items):
    """Look-ups of the movies and shows of the library by id, by title and year, by title."""
    by = {"imdb": {}, "tmdb": {}, "tvdb": {}, "ty": {}, "t": {}}
    for i in items.values():
        if i.get("level") not in ("movie", "show"):
            continue
        for k in ("imdb", "tmdb", "tvdb"):
            v = str(i.get(k) or "").lower()
            if v:
                by[k].setdefault(v, []).append(i)
        t = norm(i.get("title"))
        if t:
            by["t"].setdefault(t, []).append(i)
            if i.get("year"):
                by["ty"].setdefault((t, int(i["year"])), []).append(i)
    return by


def _same_title(cands):
    """The candidates are one title (the same movie in two libraries, on Plex and Jellyfin...): all of them get it."""
    ids = {(c["level"], str(c.get("imdb") or c.get("tmdb") or c.get("tvdb") or norm(c.get("title")) + str(c.get("year")))) for c in cands}
    return len(ids) == 1


def match(info, by):
    """(items, reason): the library titles a folder is for, or [] and why not."""
    for k in ("imdb", "tmdb", "tvdb"):
        if info[k]:
            cands = by[k].get(info[k], [])
            if len(cands) > 1 and not _same_title(cands):   # a TMDB id shared by a movie and a show: the name decides
                narrowed = [c for c in cands if (not info["title"] or norm(c.get("title")) == info["title"]) and
                            (info["year"] is None or c.get("year") == info["year"])]
                cands = narrowed or cands
            if cands and _same_title(cands):
                return cands, ""
            if cands:
                return [], "%d titles with this id: add the title and year" % len(cands)
            return [], "no title with this id"
    if not info["title"]:
        return [], "no title in the folder name"
    if info["year"] is not None:
        cands = by["ty"].get((info["title"], info["year"]), [])
        if not cands:
            return [], "no title with this name and year"
    else:
        cands = by["t"].get(info["title"], [])
        if not cands:
            return [], "no title with this name"
    if _same_title(cands):
        return cands, ""
    return [], "%d titles: add the year or the id" % len({(c["level"], c.get("year")) for c in cands}) if info["year"] is None \
        else "%d titles: add the id" % len(cands)


def build(items, root=None):
    """Read the folder: {"map": {(item key, kind): file}, counts, unmatched: [{name, why}]}. Pure (no global state)."""
    root = os.path.realpath(root or ROOT)
    out = {"map": {}, "folders": 0, "matched": 0, "images": 0, "unmatched": [], "large": [], "missing": not os.path.isdir(root)}
    if out["missing"]:
        return out
    by = _matcher(items)
    seasons, episodes = {}, {}
    for i in items.values():
        if i.get("level") == "season" and i.get("show_key"):
            seasons[(i["show_key"], i.get("season"))] = i["key"]
        elif i.get("level") == "episode" and i.get("show_key"):
            episodes[(i["show_key"], i.get("season"), i.get("episode"))] = i["key"]
    bad = out["unmatched"]

    def miss(name, why):
        if len(bad) < MAX_UNMATCHED:
            bad.append({"name": name[:200], "why": why})

    try:
        folders = sorted(os.scandir(root), key=lambda e: e.name.lower())
    except OSError:
        return out
    for d in folders[:MAX_FOLDERS]:
        st = _plain(d)
        if st is None or d.name.startswith(".") or not stat.S_ISDIR(st.st_mode) or not _inside(d.path, root):
            continue
        out["folders"] += 1
        targets, why = match(parse_folder(d.name), by)
        if not targets:
            miss(d.name, why)
            continue
        used = 0
        try:
            files = sorted(os.scandir(d.path), key=lambda e: e.name.lower())[:MAX_FILES]
        except OSError:
            continue
        for f in files:
            st = _plain(f)
            if st is None or not stat.S_ISREG(st.st_mode) or f.name.startswith("."):
                continue
            stem, ext = os.path.splitext(f.name)
            if ext.lower() not in EXTS:
                continue
            label = d.name + "/" + f.name
            if st.st_size > MAX_BYTES:
                miss(label, "larger than %d MB" % (MAX_BYTES // 1048576))
                continue
            if not _inside(f.path, root):
                continue
            kind = file_kind(stem)
            if not kind:
                miss(label, "file name not recognised")
                continue
            hits = []
            for t in targets:
                if kind[0] in ("poster", "backdrop"):
                    hits.append((t["key"], kind[0]))
                elif t["level"] != "show":
                    hits = None
                    break
                elif kind[0] == "season" and seasons.get((t["key"], kind[1])):
                    hits.append((seasons[(t["key"], kind[1])], "poster"))
                elif kind[0] == "episode" and episodes.get((t["key"], kind[1], kind[2])):
                    hits.append((episodes[(t["key"], kind[1], kind[2])], "still"))
            if hits is None:
                miss(label, "a movie has no seasons or episodes")
                continue
            if not hits:
                if kind[0] == "season":
                    miss(label, "the show has no season %d" % kind[1])
                elif kind[0] == "episode":
                    miss(label, "the show has no episode S%02dE%02d" % (kind[1], kind[2]))
                continue
            for h in hits:
                if h not in out["map"]:
                    out["map"][h] = f.path
            used += 1
            out["images"] += 1
            if st.st_size > LARGE_BYTES and len(out["large"]) < MAX_UNMATCHED:
                out["large"].append({"name": label[:200], "mb": round(st.st_size / 1048576, 1)})
        if used:
            out["matched"] += 1
    return out


def _signature(m):
    h = hashlib.sha256()
    for k in sorted(m):
        try:
            st = os.stat(m[k], follow_symlinks=False)
            h.update(("%s|%s|%s|%d|%d\n" % (k[0], k[1], m[k], st.st_size, int(st.st_mtime))).encode("utf-8", "replace"))
        except OSError:
            pass
    return h.hexdigest()


def rescan():
    """Read the folder again (after a scan, from Settings). A change gives every image a new address (epoch)."""
    from .library import lib
    try:
        os.makedirs(ROOT, exist_ok=True)   # the folder is there for the admin to fill
    except OSError:
        pass
    res = build(lib["items"])
    sig = _signature(res["map"])
    with _lock:
        changed = _idx["built"] and sig != _idx["sig"]
        _idx.update(res, built=True, sig=sig, at=time.time())
    if changed:
        from . import images
        images.bump_epoch()
    return status()


def _ensure():
    if not _idx["built"]:
        rescan()


def status():
    """What Settings shows: counts, the folders and files not used and why, when it was read."""
    with _lock:
        return {"folder": ROOT, "folders": _idx["folders"], "matched": _idx["matched"], "images": _idx["images"],
                "unmatched": list(_idx["unmatched"]), "large": list(_idx["large"]), "at": _idx["at"], "missing": _idx["missing"],
                "max_mb": MAX_BYTES // 1048576}


def count():
    _ensure()
    return _idx["images"]


def _source(item, kind):
    """The local file for an item, like the media servers do it: an episode's poster is its season's, a season or
    an episode shows its show's backdrop."""
    m = _idx["map"]
    lv = item.get("level")
    if kind == "poster":
        if lv == "episode":
            return m.get((item.get("season_key") or "", "poster")) or m.get((item.get("show_key") or "", "poster"))
        return m.get((item["key"], "poster"))
    if kind == "backdrop":
        return m.get((item["key"], "backdrop")) or (m.get((item.get("show_key") or "", "backdrop")) if lv in ("season", "episode") else None)
    if kind == "still" and lv == "episode":
        return m.get((item["key"], "still"))
    return None


def _target(item, kind):
    """(local file, its cache file) for an item, or None: the file must still be a plain file inside the folder."""
    _ensure()
    path = _source(item, kind)
    if not path:
        return None
    try:
        st = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_BYTES or not _inside(path, os.path.realpath(ROOT)):
        return None
    tag = hashlib.sha256(("%s|%d|%d" % (path, st.st_size, int(st.st_mtime))).encode("utf-8", "replace")).hexdigest()[:12]
    return path, os.path.join(CACHE_DIR, "img", kind, "%s-local-%s.jpg" % (item["key"], tag))


def cache_name(item, kind):
    """The name of the item's cached local image (cleanup.py keeps it), or None."""
    t = _target(item, kind)
    return os.path.basename(t[1]) if t else None


def get(item, kind):
    """The cached copy of the item's local image, made now when missing; None when there is none (or it is no longer
    a plain image file inside the folder)."""
    t = _target(item, kind)
    if not t:
        return None
    path, f = t
    if os.path.exists(f):
        try:
            os.utime(f, None)
        except OSError:
            pass
        return f
    try:
        with open(path, "rb") as fh:
            data = fh.read(MAX_BYTES + 1)
    except OSError:
        return None
    if len(data) > MAX_BYTES or not _magic_ok(data[:12]):
        return None
    from .util import write_file
    write_file(f, data)
    return f
