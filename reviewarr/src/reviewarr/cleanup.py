"""0.7.2: Clean unused, Settings › System › Caches. Finds the cached pictures no title, person or headline uses
any more and removes them at once (the daily clean-up only removes them by age).

What "used" means, per cache:
- img (posters, backdrops, stills): the file of a title still in the library, for a source in the artwork order,
  or in the previous order while Undo is possible ("kept for Undo"); a media server's file is kept as a stand-in
  when no chosen source has one. An old Plex poster (the server got a new one) is unused.
- img/person and cast: the photos and casts of titles still in the library.
- news_img: the headlines still kept.
- tmdb_img, mal_img: the picture addresses found in the data Reviewarr keeps (TMDB details, MyAnimeList, lists...).
  A page that shows one not kept there downloads it again when it needs it.
- arr_img: by age only (the calendar is read live, nothing is kept to compare with).
Nothing outside the cache folder is touched; file names come from the disk, never from the browser.
"""
import hashlib
import json
import os
import re
import threading
import time

from .util import CACHE_DIR, DATA

TMP_AGE = 60            # a .tmp younger than this is a download under way
_lock = threading.Lock()
EXACT = ("img", "tmdb_img", "mal_img", "cast", "news_img")
TMDB_SIZES = ("w342", "w780", "w1280")
_TMDB_PATH = re.compile(r"(?<![\w.%-])/[A-Za-z0-9_\-]{6,}\.(?:jpg|jpeg|png|webp)")
_MAL_URL = re.compile(r"https://cdn\.myanimelist\.net/images/anime/\d+/\d+[lt]?\.(?:jpg|jpeg|webp|png)"
                      r"|https://s4\.anilist\.co/file/anilistcdn/media/anime/banner/[\w.-]+\.(?:jpg|jpeg|png|webp)")


class Busy(Exception):
    pass


def _files(d):
    """(path, name, size, mtime) of the files right under d."""
    out = []
    try:
        names = os.listdir(d)
    except OSError:
        return out
    for n in names:
        p = os.path.join(d, n)
        try:
            st = os.stat(p)
        except OSError:
            continue
        if os.path.isfile(p):
            out.append((p, n, st.st_size, st.st_mtime))
    return out


def _fresh_tmp(name, mtime):
    return name.endswith(".tmp") and time.time() - mtime < TMP_AGE


def _pieces(f, size=1024 * 1024, tail=1024):
    """A file in pieces. Each starts with the end of the one before: an address cut in two is whole in the next."""
    end = ""
    while True:
        new = f.read(size)
        if not new:
            return
        yield end + new
        end = (end + new)[-tail:]


def _corpus():
    """Every text Reviewarr keeps that may hold a TMDB or MyAnimeList picture address (read only), a piece at a time
    (0.9.6: the library, TMDB's answers and each server's copy were whole texts of 20 to 30 MB)."""
    from . import tmdb
    from .library import lib
    for i in list(lib["items"].values()):
        yield json.dumps(i)
    with tmdb._meta_lock:
        kept = list((tmdb._meta["data"] or {}).values())
    yield from kept
    skip = {os.path.join(CACHE_DIR, d) for d in ("img", "tmdb_img", "mal_img", "arr_img", "news_img")}
    skip.add(os.path.join(DATA, "backups"))
    for root, dirs, names in os.walk(DATA):
        dirs[:] = [d for d in dirs if os.path.join(root, d) not in skip]
        for n in names:
            if n.endswith(".json"):
                try:
                    with open(os.path.join(root, n), encoding="utf-8", errors="replace") as f:
                        yield from _pieces(f)
                except OSError:
                    continue
    from .db import db
    for table in ("news", "follows", "notices", "mal_match"):   # tables that may hold a picture address (no secrets)
        try:
            with db() as c:
                yield " ".join(str(r) for r in c.execute("SELECT * FROM %s" % table))  # nosec B608: fixed table names
        except Exception:  # noqa: BLE001   a table an older data folder lacks
            continue


def _img_used():
    """(used names per kind folder, names kept only for Undo per kind folder, person photo names)."""
    from . import images
    from .library import lib
    from .settings import load_settings
    cur = images.sources()
    prev = [s for s in (load_settings()["images"].get("prev_sources") or []) if s in images.SOURCES]
    base = os.path.join(CACHE_DIR, "img")
    on_disk = {k: {n for _, n, _, _ in _files(os.path.join(base, k))} for k in images.SIZES}
    used = {k: set() for k in images.SIZES}
    undo = {k: set() for k in images.SIZES}
    for item in lib["items"].values():
        for kind in images.SIZES:
            names = images.names_for(item, kind, local="local" in cur)
            mine = {names[s] for s in cur if s in names}
            used[kind] |= mine
            if not mine & on_disk[kind]:   # nothing from the chosen sources yet: the media servers stand in
                used[kind] |= {names[s] for s in ("plex", "jellyfin", "emby", "silo") if s in names}
            undo[kind] |= {names[s] for s in prev if s in names} - used[kind]
    person = set()
    for _, n, _, _ in _files(os.path.join(CACHE_DIR, "cast")):
        key = n[:-5] if n.endswith(".json") else ""
        if key not in lib["items"]:
            continue
        try:
            with open(os.path.join(CACHE_DIR, "cast", n), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        for group in ("cast", "crew"):
            for p in data.get(group) or []:
                u = p.get("thumb") if isinstance(p, dict) else ""
                if isinstance(u, str) and u:
                    person.add(hashlib.sha256(u.encode()).hexdigest()[:20] + ".jpg")
    return used, undo, person


def _news_used():
    from .db import db
    stems = set()
    with db() as c:
        for feed, guid in c.execute("SELECT feed, guid FROM feed_items"):
            stems.add("%s-%s" % (feed, guid))
            stems.add(str(guid))   # a picture saved by 0.6.1 or earlier, by guid only
    return stems


def ready():
    """Raises Busy while the artwork refresh runs (files are arriving) or before the library is read (everything
    would look unused)."""
    from . import images
    from .library import lib
    if images.art_job["status"] == "running":
        raise Busy("Wait for the artwork refresh to end")
    if not lib["items"]:
        raise Busy("Scan the library first")


def scan():
    """Per cache: the unused files (path, size) and how many are kept for Undo. Raises Busy (ready)."""
    from . import images
    from .library import lib
    ready()
    out = {d: {"files": [], "undo": 0} for d in EXACT}
    used, undo, person = _img_used()
    base = os.path.join(CACHE_DIR, "img")
    for kind in images.SIZES:
        for p, n, size, mt in _files(os.path.join(base, kind)):
            if n in used[kind] or _fresh_tmp(n, mt):
                continue
            if n in undo[kind]:
                out["img"]["undo"] += 1
                continue
            out["img"]["files"].append((p, size))
    for p, n, size, mt in _files(os.path.join(base, "person")):
        if n not in person and not _fresh_tmp(n, mt):
            out["img"]["files"].append((p, size))
    for p, n, size, mt in _files(os.path.join(CACHE_DIR, "cast")):
        if n.endswith(".json") and n[:-5] not in lib["items"]:
            out["cast"]["files"].append((p, size))
    stems = _news_used()
    for p, n, size, mt in _files(os.path.join(CACHE_DIR, "news_img")):
        if n.rsplit(".", 1)[0] not in stems and not _fresh_tmp(n, mt):
            out["news_img"]["files"].append((p, size))
    paths, urls = set(), set()
    for text in _corpus():
        paths.update(_TMDB_PATH.findall(text))
        urls.update(_MAL_URL.findall(text))
    tmdb_names = {hashlib.sha256((s + p).encode()).hexdigest() + ".img" for p in paths for s in TMDB_SIZES}
    mal_names = {hashlib.sha256(u.encode()).hexdigest() + ".img" for u in urls}
    for d, keep in (("tmdb_img", tmdb_names), ("mal_img", mal_names)):
        for p, n, size, mt in _files(os.path.join(CACHE_DIR, d)):
            if n not in keep and not _fresh_tmp(n, mt):
                out[d]["files"].append((p, size))
    return out


def _summary(found):
    rows = {d: {"files": len(v["files"]), "bytes": sum(s for _, s in v["files"]), "undo": v["undo"]} for d, v in found.items()}
    by_src = {"plex": 0, "jellyfin": 0, "emby": 0, "silo": 0, "tmdb": 0, "people": 0}   # the posters row, in the preview
    for p, _ in found["img"]["files"]:
        n = os.path.basename(p)
        k = "people" if os.path.basename(os.path.dirname(p)) == "person" else "jellyfin" if "-jellyfin-" in n else "emby" if "-emby-" in n else "silo" if "-silo-" in n else "tmdb" if n.endswith("-tmdb.jpg") else "plex"
        by_src[k] += 1
    return {"caches": rows, "img_sources": by_src, "files": sum(r["files"] for r in rows.values()), "bytes": sum(r["bytes"] for r in rows.values()),
            "undo": rows["img"]["undo"], "by_age": ["arr_img"]}


_counted = {"of": None, "at": 0.0, "v": None}
COUNT_KEPT = 600


def _state():
    """Changes with the library, the artwork order and the files of the picture folders."""
    from . import images
    from .library import lib
    from .settings import load_settings
    out = [lib["scanned_at"], len(lib["items"]), images.sources(), load_settings()["images"].get("prev_sources")]
    for d in ["cast"] + [os.path.join("img", k) for k in (*images.SIZES, "person")] + list(EXACT):
        try:
            out.append(os.stat(os.path.join(CACHE_DIR, d)).st_mtime_ns)
        except OSError:
            out.append(0)
    return json.dumps(out)


def preview():
    """What clean() would remove. 0.9.6: the same answer for ten minutes while nothing changed (every visit of
    Settings › System read the whole library and the servers' copies again, six seconds with 32,000 titles)."""
    with _lock:
        ready()
        of = _state()
        if _counted["v"] is None or _counted["of"] != of or not 0 <= time.time() - _counted["at"] < COUNT_KEPT:
            _counted.update(v=_summary(scan()), of=of, at=time.time())
        return _counted["v"]


def clean():
    """Removes the unused files found by scan(); returns what was removed."""
    with _lock:
        found = scan()
        root = os.path.realpath(CACHE_DIR)
        removed = {d: {"files": [], "undo": v["undo"]} for d, v in found.items()}
        for d, v in found.items():
            for p, size in v["files"]:
                if not os.path.realpath(p).startswith(root + os.sep):   # never outside the cache folder
                    continue
                try:
                    os.remove(p)
                    removed[d]["files"].append((p, size))
                except OSError:
                    continue
        from . import images
        images._missing.clear()
        return _summary(removed)
