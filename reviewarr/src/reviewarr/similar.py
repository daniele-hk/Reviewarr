"""More like this (0.8.4): titles of the library that look like the one on the page.

Candidates come from MDBList recommendations and TMDB recommendations + similar titles (movies and shows), or from
MyAnimeList recommendations for anime (TMDB when MyAnimeList has none in the library). Only titles of the library are
kept (the server's and the viewer's own titles added by hand), and only those sharing at least one genre with the
title on the page; not watched first. The outside answers are used only as ids (nothing of theirs is shown) and kept
for a few days. 0.8.5: they add to a local score of every library title (likeness.py: genres, TMDB keywords, people,
studio, collection, country, year), so a good match of the library shows up even when no source names it."""
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import netguard
from .util import CACHE_DIR, read_json, write_json

CACHE_PATH = os.path.join(CACHE_DIR, "similar.json")
MAX_AGE = 5 * 86400          # a title's candidates are asked again after five days
FAIL_AGE = 6 * 3600          # a source that failed is asked again after six hours
MAX_ENTRIES = 4000
LIMIT = 30
API_WEIGHT = 2.5          # 0.8.5: each outside source naming a title adds this much to its local score
MIN_LOCAL = 3.0           # a title only the local score finds needs this much (about a rare keyword and a genre, or a director)
FILL = 12                 # fewer than this: the next closest titles fill in, so the row is never empty for want of strictness
_TT = re.compile(r"tt\d{5,10}")
_lock = threading.Lock()
_cache = {"data": None}


# ---------------------------------------------------------------- cache of the candidates' ids
def _load():
    if _cache["data"] is None:
        d = read_json(CACHE_PATH, {})
        _cache["data"] = d if isinstance(d, dict) else {}
    return _cache["data"]


def _get(k):
    with _lock:
        v = _load().get(k)
    if isinstance(v, dict) and time.time() - v.get("at", 0) < (MAX_AGE if v.get("ok") else FAIL_AGE):
        return v.get("ids") or []
    return None


def _put(k, ids, ok=True):
    with _lock:
        d = _load()
        d[k] = {"at": time.time(), "ok": ok, "ids": ids[:120]}
        if len(d) > MAX_ENTRIES:
            for old in sorted(d, key=lambda x: d[x].get("at", 0))[:len(d) - MAX_ENTRIES]:
                d.pop(old, None)
        write_json(CACHE_PATH, d)


def _cached(k, fetch):
    hit = _get(k)
    if hit is not None:
        return hit
    try:
        ids = fetch()
    except Exception:  # noqa: BLE001
        _put(k, [], ok=False)
        return []
    _put(k, ids)
    return ids


# ---------------------------------------------------------------- the sources: lists of ("tmdb"|"imdb"|"mal", id, kind)
def _int(v):
    try:
        n = int(v)
    except (TypeError, ValueError):
        return 0
    return n if 0 < n < 10 ** 9 else 0


def _mdb_ids(r, kind):
    """The ids of one MDBList recommendation (its shape is loose: read every usual field)."""
    ids = r.get("ids") if isinstance(r.get("ids"), dict) else {}
    t = str(r.get("mediatype") or r.get("type") or kind).lower()
    k = "show" if t in ("show", "tv", "series") else "movie" if t == "movie" else kind
    out = []
    tid = _int(ids.get("tmdb") or r.get("tmdb_id") or r.get("tmdbid") or (r.get("id") if not ids else 0))
    if tid:
        out.append(["tmdb", str(tid), k])
    imdb = str(ids.get("imdb") or r.get("imdb_id") or r.get("imdbid") or "")
    if _TT.fullmatch(imdb):
        out.append(["imdb", imdb, k])
    return out


def _answer(future):
    """A source that failed outside its own cache guard counts as an empty list (as before: a bonus, never an error)."""
    try:
        return future.result()
    except Exception:  # noqa: BLE001
        return []


def _from_mdblist(kind, tmdb_id):
    from . import mdblist
    if not mdblist.key():
        return []

    def fetch():
        import json
        import urllib.parse
        import urllib.request
        from .util import urlopen
        url = "%s/tmdb/%s/%d/?%s" % (mdblist.API, kind, tmdb_id, urllib.parse.urlencode({"apikey": mdblist.key(), "append_to_response": "recommendations"}))
        with urlopen(urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Reviewarr"}), timeout=20,
                     max_bytes=2 * 1024 * 1024) as r:
            mdblist._note_limit(r)
            d = json.loads(r.read() or b"{}")
        recs = d.get("recommendations") if isinstance(d, dict) else None
        out = []
        for x in recs if isinstance(recs, list) else []:
            if isinstance(x, dict):
                out.extend(_mdb_ids(x, kind))
        return out
    return _cached("mdb:%s:%d" % (kind, tmdb_id), fetch)


def _from_tmdb(kind, tmdb_id, what):
    from . import tmdb
    if not tmdb.key():
        return []
    path = "/%s/%d/%s" % ("tv" if kind == "show" else "movie", tmdb_id, what)

    def fetch():
        d = tmdb.tmdb_get(path)
        return [["tmdb", str(_int(x.get("id"))), kind] for x in (d.get("results") or [])[:40] if isinstance(x, dict) and _int(x.get("id"))]
    return _cached("tmdb:%s:%s:%d" % (what, kind, tmdb_id), fetch)


def _from_mal(mal_id):
    from . import mal
    if not mal.enabled():
        return []

    def fetch():
        out = []
        if mal.source() == "api":
            d = mal._api("/anime/%d" % mal_id, fields="recommendations")
            for x in d.get("recommendations") or []:
                n = _int(((x or {}).get("node") or {}).get("id"))
                if n:
                    out.append(["mal", str(n), ""])
        else:
            d = mal._jikan("/anime/%d/recommendations" % mal_id) or {}
            for x in d.get("data") or []:
                n = _int(((x or {}).get("entry") or {}).get("mal_id"))
                if n:
                    out.append(["mal", str(n), ""])
        return out[:60]
    return _cached("mal:%d" % mal_id, fetch)


# ---------------------------------------------------------------- the library side
def _top(item, items):
    """The movie or show a page is about (a season or an episode: its show, a title added by hand included)."""
    if item.get("level") in ("movie", "show"):
        return item
    from .library import any_item
    return items.get(item.get("show_key") or "") or any_item(item.get("show_key") or "") or item


def _index(tops):
    by = {}
    for i in tops:
        k = "show" if i["level"] == "show" else "movie"
        if i.get("tmdb"):
            by.setdefault(("tmdb", str(i["tmdb"]), k), []).append(i)
        if i.get("imdb"):
            by.setdefault(("imdb", str(i["imdb"]).lower(), k), []).append(i)
    return by


def _genres(i):
    from .library import genres_of
    return {str(g).strip().lower() for g in (genres_of(i) or []) if str(g).strip()}


def candidates(item, who):
    """The library titles to show for `item`, best first: [(library item, genres in common)]."""
    from . import manual
    from .library import lib, status_of
    items = lib["items"]
    top = _top(item, items)
    if top.get("level") not in ("movie", "show"):
        return []
    from .library import section_of
    sec = section_of(top)   # 0.8.5: movies under a movie, shows under a show, anime (movies and shows) under an anime
    tops = [i for i in list(items.values()) + (manual.tops(who) if who else []) if i["level"] in ("movie", "show") and section_of(i) == sec]
    lists = []
    if top.get("anime"):
        from . import mal
        mid = mal.mal_of(item) or mal.mal_of(top)
        if mid:
            by_mal = {}
            for k, m in mal.matches().items():
                if m.get("mal"):
                    by_mal.setdefault(str(m["mal"]), []).append(k)
            got = []
            for _, v, _ in _from_mal(int(mid)):
                for k in by_mal.get(v, []):
                    i = items.get(k)
                    if i and section_of(_top(i, items)) == sec:
                        got.append(_top(i, items))
            lists.append(got)
    if not any(lists):
        kind = "show" if top["level"] == "show" else "movie"
        tid = _int(top.get("tmdb"))
        if tid:
            by = _index(tops)
            # 0.8.18: the three sources asked together (one after another they added up to about 2 seconds)
            netguard.waits()
            with ThreadPoolExecutor(max_workers=3) as pool:
                asked = [pool.submit(_from_mdblist, kind, tid), pool.submit(_from_tmdb, kind, tid, "recommendations"),
                         pool.submit(_from_tmdb, kind, tid, "similar")]
            for src in [_answer(f) for f in asked]:
                got = []
                for p, v, k in src:
                    got.extend(by.get((p, v.lower() if p == "imdb" else v, k), []))
                lists.append(got)
    score = {}
    for n, got in enumerate(lists):
        seen = set()
        for pos, i in enumerate(got):
            if i["key"] == top["key"] or i["key"] in seen or (top.get("tmdb") and i.get("tmdb") == top.get("tmdb") and i["level"] == top["level"]):
                continue
            seen.add(i["key"])
            s = score.setdefault(i["key"], {"i": i, "src": set(), "pos": 10 ** 6})
            s["src"].add(n)
            s["pos"] = min(s["pos"], pos)
    # 0.8.5: the local score (likeness.py) of every title of the same kind, the outside sources add to it
    from . import likeness
    local = likeness.rank(top, tops)
    by_key = {i["key"]: i for i in tops}
    mine = _genres(top)
    out = []
    for k in set(score) | set(local):
        i = (score.get(k) or {}).get("i") or by_key.get(k)
        if not i:
            continue
        common = local[k][1] if k in local else (len(mine & _genres(i)) if mine else 0)
        if mine and not common:
            continue   # a drama must not lead to a war film
        src = score.get(k)
        total = (local[k][0] if k in local else 0.0) + (API_WEIGHT * len(src["src"]) + (1.0 if src["pos"] < 5 else 0.0) if src else 0.0)
        out.append((i, common, total, bool(src)))
    # good enough: named by a source or close enough here. Not watched first, before the cut: with enough good ones
    # not watched, no watched title is shown at all; when the good ones are too few, the next closest fill in
    out.sort(key=lambda x: (status_of(x[0]) == "watched", -x[2], x[0].get("title") or ""))
    good = [x for x in out if x[3] or x[2] >= MIN_LOCAL]
    if len(good) < FILL:
        good += [x for x in out if not (x[3] or x[2] >= MIN_LOCAL)][:FILL - len(good)]
        good.sort(key=lambda x: (status_of(x[0]) == "watched", -x[2], x[0].get("title") or ""))
    return [(i, c) for i, c, _, _ in good[:LIMIT]]
