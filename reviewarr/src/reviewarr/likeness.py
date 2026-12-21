"""More like this, the local side (0.8.5): how alike two titles of the library are, from what Reviewarr already knows.

Each movie or show gets a profile: genres, TMDB keywords ("time travel", "heist"...), directors, the first actors,
studio, TMDB collection, countries, year. Two titles score by what they share, rarer traits counting more (a keyword
twenty titles have says less than one three titles have). The TMDB keywords are looked up in the background, six at a
time like the collections, and kept 90 days; they are only used to compare titles, never shown. No ratings of other
users are used. The outside recommendations (similar.py) add to this score, so both work together."""
import math
import threading
import time

from . import tmdb
from .tmdb import _meta_get, _meta_put

KW_AGE = 90 * 86400
KW_MAX = 30                      # keywords kept per title
FAIL_AGE = 6 * 3600
_failed = {}
_state = {"last": 0.0, "running": False, "done": 0, "total": 0, "error": ""}
_idf_cache = {"sig": None, "df": None, "n": 0}
_idf_lock = threading.Lock()

# weights of each shared trait (times its rarity for genres and keywords)
W_KEYWORD, W_GENRE, W_DIRECTOR, W_ACTOR, W_STUDIO, W_COLLECTION, W_COUNTRY = 1.0, 0.7, 3.0, 1.2, 0.8, 5.0, 0.3


# ---------------------------------------------------------------- TMDB keywords (cached)
def _kw_key(kind, tid):
    return "kw:%s:%s" % ("tv" if kind == "show" else "movie", int(tid))


def keywords_of(i):
    """The cached keywords of a library title (lower case), None when not looked up yet."""
    tid = _tid(i)
    if not tid:
        return set()
    hit = _meta_get(_kw_key(i["level"], tid), KW_AGE)
    return set(hit.get("k") or []) if hit else None


def _lookup(kind, tid):
    d = tmdb.tmdb_get("/%s/%d/keywords" % ("tv" if kind == "show" else "movie", tid))
    rows = d.get("keywords") if kind != "show" else d.get("results")
    names = []
    for x in rows if isinstance(rows, list) else []:
        n = str((x or {}).get("name") or "").strip().lower()[:60] if isinstance(x, dict) else ""
        if n and n not in names:
            names.append(n)
    _meta_put(_kw_key(kind, tid), {"k": names[:KW_MAX]})


def ensure_keywords(i):
    """The keywords of the title on the page, looked up now when missing (one request)."""
    got = keywords_of(i)
    k = _kw_key(i["level"], _tid(i)) if _tid(i) else ""
    if got is not None or not tmdb.key() or time.time() - _failed.get(k, 0) < FAIL_AGE:
        return got or set()
    try:
        _lookup(i["level"], _tid(i))
    except Exception:  # noqa: BLE001
        _failed[k] = time.time()   # TMDB unreachable: the page does not ask again for a few hours
        return set()
    return keywords_of(i) or set()


def _tid(i):
    try:
        n = int(i.get("tmdb") or 0)
    except (TypeError, ValueError):
        return 0
    return n if 0 < n < 10 ** 9 else 0


def todo():
    from .library import lib
    return [(i["level"], _tid(i)) for i in list(lib["items"].values())
            if i["level"] in ("movie", "show") and _tid(i) and keywords_of(i) is None]


def _run(jobs):
    import urllib.error
    from concurrent.futures import ThreadPoolExecutor
    from .util import safe_error
    _state.update(total=len(jobs), done=0, error="", stop=False)

    def one(job):
        if _state.get("stop"):
            return
        kind, tid = job
        try:
            _lookup(kind, tid)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                _meta_put(_kw_key(kind, tid), {"k": []})
            elif e.code in (401, 429):
                _state["stop"], _state["error"] = True, safe_error(e, "TMDB: ")
        except Exception as e:  # noqa: BLE001
            _state["stop"], _state["error"] = True, safe_error(e, "TMDB: ")
        _state["done"] += 1
    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(one, jobs))
        tmdb.flush_meta(force=True)
    finally:
        _state["running"] = False


def tick(start_now=False):
    """Scheduler: looks up the keywords of the titles that have none yet (the first time a few minutes, then only new ones)."""
    if _state["running"] or not tmdb.key() or (not start_now and time.time() - _state["last"] < 300):
        return 0
    _state["last"] = time.time()
    jobs = todo()
    if not jobs:
        return 0
    _state["running"] = True
    threading.Thread(target=_run, args=(jobs,), daemon=True).start()
    return len(jobs)


def progress():
    return {"running": _state["running"], "done": _state.get("done", 0), "total": _state.get("total", 0), "error": _state.get("error", "")}


# ---------------------------------------------------------------- profiles and score
def _low(xs):
    return {str(x).strip().lower() for x in xs or [] if str(x).strip()}


def profile(i, kw=None):
    from .library import genres_of
    coll = None
    if i["level"] == "movie" and _tid(i):
        from .colls import collection_of
        coll = (collection_of(_tid(i)) or {}).get("id")
    year = str(i.get("year") or i.get("released") or "")[:4]
    return {"g": _low(genres_of(i)), "k": kw if kw is not None else (keywords_of(i) or set()),
            "d": _low(i.get("directors")), "a": _low((i.get("actors") or [])[:4]), "s": str(i.get("studio") or "").strip().lower(),
            "c": coll, "n": _low(i.get("countries")), "y": int(year) if year.isdigit() else None, "anime": bool(i.get("anime"))}


def _rarity(keys, profiles):
    """How many titles have each genre and keyword (recomputed only when the library changes)."""
    sig = (len(keys), sum(hash(k) for k in keys) & 0xFFFFFFFF, sum(len(p["k"]) for p in profiles))
    with _idf_lock:
        if _idf_cache["sig"] == sig:
            return _idf_cache["df"], _idf_cache["n"]
    df = {}
    for p in profiles:
        for g in p["g"]:
            df["g:" + g] = df.get("g:" + g, 0) + 1
        for k in p["k"]:
            df["k:" + k] = df.get("k:" + k, 0) + 1
    with _idf_lock:
        _idf_cache.update(sig=sig, df=df, n=len(profiles))
    return df, len(profiles)


def _idf(df, n, key):
    return math.log(1 + n / (1 + df.get(key, 0)))


def score(a, b, df, n):
    """How alike two profiles are, and the shared genres (a candidate needs at least one)."""
    common_g = a["g"] & b["g"]
    s = sum(_idf(df, n, "g:" + g) for g in common_g) * W_GENRE
    s += min(sum(_idf(df, n, "k:" + k) for k in a["k"] & b["k"]), 25.0) * W_KEYWORD
    s += len(a["d"] & b["d"]) * W_DIRECTOR + len(a["a"] & b["a"]) * W_ACTOR
    if a["s"] and a["s"] == b["s"]:
        s += W_STUDIO
    if a["c"] and a["c"] == b["c"]:
        s += W_COLLECTION
    if a["n"] & b["n"]:
        s += W_COUNTRY
    if a["y"] and b["y"]:
        gap = abs(a["y"] - b["y"])
        s += 0.6 if gap <= 5 else 0.3 if gap <= 12 else 0.0
    return s, len(common_g)


def rank(top, tops):
    """{library key: (score, genres in common)} of every title of `tops` against `top` (the caller keeps one section)."""
    me = profile(top, ensure_keywords(top))
    same = [t for t in tops if t["key"] != top["key"]]
    profiles = {t["key"]: profile(t) for t in same}   # the library items themselves are never changed
    df, n = _rarity(list(profiles) + [top["key"]], list(profiles.values()) + [me])
    out = {}
    for k, p in profiles.items():
        s, common = score(me, p, df, n)
        if common:
            out[k] = (s, common)
    return out
