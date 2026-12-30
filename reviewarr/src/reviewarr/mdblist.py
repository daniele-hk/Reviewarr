"""MDBList (0.8.1): the ratings of IMDb, Rotten Tomatoes (critics and audience), Metacritic, Letterboxd, TMDB, Trakt and
MyAnimeList in one answer, plus MDBList's own score. AniList's average score for anime comes from AniList itself
(no key). Everything is refreshed in the background on a tiered schedule; pages only read what is already known.

One free key gives 1,000 requests a day; one request reads up to 200 titles, so even a large library needs a few
dozen requests a day at most. Answers are read with a size limit and every field is checked before it is kept."""
import json
import math
import os
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

from .room import Share
from .secretbox import get_secret
from .util import DATA, mapping, listing, now, read_json, safe_error, text, urlopen, write_json

API = "https://api.mdblist.com"
ANILIST = "https://graphql.anilist.co"
PATH = os.path.join(DATA, "mdblist.json")
BATCH = 200            # MDBList's limit per batch request
AL_BATCH = 50          # AniList's page size
MAX_ENTRIES = 60000
# source -> top of its scale (what the value is out of); the order is the order on the title page
SCALE = {"imdb": 10, "tomatoes": 100, "popcorn": 100, "metacritic": 100, "letterboxd": 5, "tmdb": 100, "trakt": 100,
         "myanimelist": 10}
state = {"items": {}, "last_run": None, "error": "", "until": 0.0, "left": None}
lock = threading.Lock()
_loaded = {"done": False}
_al_wait = {"until": 0.0}


def key():
    return get_secret("mdblist_key")


def load():
    data = read_json(PATH, {})
    data = data if isinstance(data, dict) else {}
    state.update(items=mapping(data.get("items")), last_run=data.get("last_run"), error=text(data.get("error"), 200),
                 until=float(data.get("until") or 0) if isinstance(data.get("until"), (int, float)) else 0.0)
    _loaded["done"] = True


def _ensure():
    if not _loaded["done"]:
        load()


def _save():
    items = state["items"]
    if len(items) > MAX_ENTRIES:
        for old in sorted(items, key=lambda k: items[k].get("f") or "")[:len(items) - MAX_ENTRIES]:
            items.pop(old, None)
    write_json(PATH, {"items": items, "last_run": state["last_run"], "error": state["error"], "until": state["until"]})


# --------------------------------------------------------------------------
# reading answers (nothing is trusted: numbers in range, short strings)
# --------------------------------------------------------------------------
def _num(v, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    v = float(v)
    return v if math.isfinite(v) and 0 <= v <= hi else None


def _count(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        return None
    v = int(v)
    return v if 0 <= v <= 10 ** 10 else None


def parse(d):
    """One title of an MDBList answer -> {"score", "r": {source: [value, votes]}, "pop": IMDb popularity rank}."""
    d = mapping(d)
    out = {"r": {}}
    score = _num(d.get("score"), 100)
    if score is not None and score > 0:
        out["score"] = int(round(score))
    for r in listing(d.get("ratings"))[:30]:
        r = mapping(r)
        src = text(r.get("source"), 20).lower()
        if src not in SCALE or src in out["r"]:
            continue
        top = SCALE[src]
        v = _num(r.get("value"), top)
        if v is None:   # only the normalised 0-100 score: bring it back to the source's own scale
            s = _num(r.get("score"), 100)
            v = s * top / 100 if s is not None else None
        if not v:       # 0 means "no rating yet" on MDBList
            continue
        out["r"][src] = [round(v, 1) if top <= 10 else int(round(v)), _count(r.get("votes"))]
        if src == "imdb":
            pop = _count(r.get("popular"))
            if pop:
                out["pop"] = pop
    x = _facts(d)
    if x:
        out["x"] = x
    return out


def _names(v, n=4):
    """A list of short names from a string, a list of strings or a list of {"name": ...} (MDBList varies)."""
    if isinstance(v, str):
        v = [p.strip() for p in v.split(",")]
    out = []
    for x in listing(v)[:10]:
        x = text(mapping(x).get("name") if isinstance(x, dict) else x, 80).strip()
        if x and x not in out:
            out.append(x)
    return out[:n]


def _facts(d):
    """0.8.2 Details from the same answer: US certification, Common Sense age, countries, languages, companies."""
    x = {}
    cert = text(d.get("certification"), 12).strip()
    if cert:
        x["cert"] = cert
    for k in ("commonsense", "age_rating"):
        v = d.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and 2 <= v <= 18:
            x["cs"] = int(v)
            break
    for k, src in (("countries", "country"), ("languages", "language"), ("companies", "production_companies")):
        v = _names(d.get(src))
        if v:
            x[k] = v
    return x


# 0.8.3 the short names the library lists use for each source (filters, sorting, Audience rating)
LIST_NAMES = {"imdb": "imdb", "tomatoes": "rt", "popcorn": "popcorn", "metacritic": "meta", "letterboxd": "lb", "tmdb": "tmdb",
              "trakt": "trakt", "myanimelist": "mal"}


def filter_data(item):
    """0.8.3 What the library filters and sorting read for one movie or show, from the cache only (no request):
    {"r": {name: [value, votes]}, "mdb": score, "x": {cert, cs, countries, languages, companies}}; {} when none."""
    _ensure()
    ck, _ = ident(item) if item and item.get("level") in ("movie", "show") else (None, None)
    e = mapping(state["items"].get(ck)) if ck else {}
    out = {}
    r = {LIST_NAMES[s]: v for s, v in mapping(e.get("r")).items() if s in LIST_NAMES and isinstance(v, list) and len(v) == 2}
    if _is_anime(item):
        _with_anilist(out, item)
        if out.get("al"):
            r["al"] = [out.pop("al")["v"], None]
    if r:
        out["r"] = r
    if e.get("score"):
        out["mdb"] = e["score"]
    x = mapping(e.get("x"))
    if x:
        out["x"] = x
    return out


def facts_for(item):
    """The Details MDBList gave for a movie or show of the library ({} when none)."""
    _ensure()
    ck, _ = ident(item) if item and item.get("level") in ("movie", "show") else (None, None)
    return mapping(mapping(state["items"].get(ck)).get("x")) if ck else {}


def _digits(v):
    v = str(v) if isinstance(v, int) and not isinstance(v, bool) else text(v, 12)
    return v if v.isdigit() else ""


def _ids(d):
    """The IMDb id and TMDB id an answer is about (wherever MDBList puts them)."""
    d = mapping(d)
    ids = mapping(d.get("ids"))
    imdb = text(ids.get("imdb") or d.get("imdb_id") or d.get("imdbid"), 20)
    tm = _digits(ids.get("tmdb") or d.get("tmdb_id") or d.get("tmdbid"))
    return (imdb if imdb.startswith("tt") and imdb[2:].isdigit() else ""), tm


def _mal_id(d):
    d = mapping(d)
    return _digits(mapping(d.get("ids")).get("mal") or d.get("mal_id") or d.get("malid"))


def _answer(r):
    """The JSON of an answer, at most 8 MB (200 titles with all their ratings stay far below)."""
    return json.loads(r.read(8 * 1024 * 1024 + 1)[:8 * 1024 * 1024] or b"null")


def _note_limit(r):
    try:
        left = int(r.headers.get("X-RateLimit-Remaining"))
        reset = float(r.headers.get("X-RateLimit-Reset"))
    except (TypeError, ValueError, AttributeError):
        return
    state["left"] = left
    if left < 20:   # keep a few for the admin's tests; wait for the daily reset (00:00 UTC)
        state["until"] = min(reset, time.time() + 86400) if reset > time.time() else time.time() + 3600


def batch(provider, kind, ids, k=None):
    """POST /{provider}/{kind}/ with up to 200 ids -> list of title answers."""
    import urllib.parse
    url = "%s/%s/%s/?%s" % (API, provider, kind, urllib.parse.urlencode({"apikey": k or key()}))
    req = urllib.request.Request(url, data=json.dumps({"ids": ids[:BATCH]}).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "Reviewarr"})
    with urlopen(req, timeout=30, max_bytes=8 * 1024 * 1024) as r:
        _note_limit(r)
        d = _answer(r)
    if isinstance(d, dict):
        d = d.get("items") or d.get("results") or []
    return [x for x in listing(d) if isinstance(x, dict)][:BATCH]


def test(k):
    """For Settings › Integrations › Test: one well known title. The field names seen go to the log (never the key),
    so a change in MDBList's answers can be spotted."""
    from .logs import log
    import urllib.parse
    url = "%s/imdb/movie/tt0111161/?%s" % (API, urllib.parse.urlencode({"apikey": k}))
    with urlopen(urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Reviewarr"}), timeout=15,
                 max_bytes=2 * 1024 * 1024) as r:
        d = _answer(r)
    if not isinstance(d, dict) or not isinstance(d.get("ratings"), list):
        raise ValueError("not an MDBList answer")
    p = parse(d)
    seen = sorted({text(mapping(x).get("source"), 20) for x in d["ratings"]} - {""})
    keys = sorted({str(f)[:30] for x in d["ratings"] if isinstance(x, dict) for f in x})
    log("app", "MDBList test: fields %s; rating sources %s; rating fields %s" % (
        ", ".join(sorted(str(f)[:30] for f in d)[:40]), ", ".join(seen)[:300], ", ".join(keys)[:200]))
    # 0.8.1: how MDBList sees the account (supporter or not decides the episode ratings): only plan and limit
    # fields go to the log, never the name or the e-mail
    try:
        url = "%s/user/?%s" % (API, urllib.parse.urlencode({"apikey": k}))
        with urlopen(urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Reviewarr"}), timeout=15,
                     max_bytes=512 * 1024) as r:
            u = mapping(_answer(r))
        flags = ["%s=%s" % (str(f)[:30], str(v)[:20]) for f, v in sorted(u.items())
                 if any(w in str(f).lower() for w in ("supporter", "patron", "plan", "tier", "limit", "vip", "premium"))
                 and isinstance(v, (bool, int, float, str))]
        log("app", "MDBList test, account: %s" % (", ".join(flags)[:300] or "no plan fields (fields: %s)" % ", ".join(sorted(str(f)[:20] for f in u))[:200]))
    except Exception as e:  # noqa: BLE001
        log("app", "MDBList test, account: not available (%s)" % (getattr(e, "code", "") or e.__class__.__name__))
    try:
        raw = mapping(mapping(show_raw("tt0903747", k)).get("episode_ratings"))
        m = episode_matrix({"episode_ratings": raw})
        log("app", "MDBList test, episode ratings: %d seasons, %d episodes; answer fields %s; rated episodes %s" % (
            len(m), sum(len(v) for v in m.values()), ", ".join(sorted(str(f)[:30] for f in raw))[:150] or "none",
            str(raw.get("total_rated_episodes"))[:12]))
    except Exception as e:  # noqa: BLE001
        log("app", "MDBList test, episode ratings: not available (%s)" % (getattr(e, "code", "") or e.__class__.__name__))
    return "MDBList accepted the key (%d rating sources for a sample title)." % len(p["r"])


# --------------------------------------------------------------------------
# AniList (anime only, no key)
# --------------------------------------------------------------------------
def anilist_scores(mal_ids):
    """{mal id: [average score 0-100, users who have it in a list]} for up to 50 MAL ids."""
    q = "query ($ids: [Int]) { Page(perPage: 50) { media(idMal_in: $ids, type: ANIME) { idMal averageScore popularity } } }"
    req = urllib.request.Request(ANILIST, data=json.dumps({"query": q, "variables": {"ids": mal_ids[:AL_BATCH]}}).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "Reviewarr"})
    with urlopen(req, timeout=20, max_bytes=1024 * 1024) as r:
        d = _answer(r)
    media = listing(mapping(mapping(mapping(d).get("data")).get("Page")).get("media"))
    out = {}
    for m in media[:AL_BATCH]:
        m = mapping(m)
        mid = m.get("idMal")
        if isinstance(mid, int) and not isinstance(mid, bool) and mid > 0:
            s = _num(m.get("averageScore"), 100)
            out[mid] = [int(s) if s else None, _count(m.get("popularity"))]
    return out


# --------------------------------------------------------------------------
# what is due (0.9.7: every 6 hours for two weeks after the release; 0.9.1: every day for 90 days, every week up to a year, every month up to 3 years, then
# every 3 months). One request reads 200 titles, and the ones nearly due go with the ones due (AHEAD): even a library of
# 50,000 titles stays far below the 1,000 requests a day of the free key
# --------------------------------------------------------------------------
def _released(item):
    s = text(item.get("released"), 10)
    try:
        return date.fromisoformat(s)
    except ValueError:
        y = item.get("year")
        return date(int(y), 7, 1) if isinstance(y, int) and 1870 < y < 2200 else None


AHEAD = timedelta(hours=6)


def interval(item, ongoing=False, today=None):
    rel = _released(item)
    age = ((today or date.today()) - rel).days if rel else 10 ** 5
    if age < 0:
        gap = timedelta(days=7)      # not out yet: few ratings move
    elif age <= 14:   # the critics come in by the hour. A request reads 200 titles: a few more requests a day in all
        gap = timedelta(hours=6)
    elif age <= 90:
        gap = timedelta(days=1)
    elif age <= 365:
        gap = timedelta(days=7)
    elif age <= 3 * 365:
        gap = timedelta(days=30)
    else:
        gap = timedelta(days=90)
    return min(gap, timedelta(days=7)) if ongoing else gap


def due(entry, item, at, ongoing=False):
    if not entry or not entry.get("f"):
        return True
    try:
        gap = interval(item, ongoing, at.date())
        if entry.get("nf") or not (entry.get("r") or entry.get("score") or entry.get("al") or entry.get("e") is not None):   # MDBList did not know it: asked again after a week, not at its next turn months later
            gap = min(gap, timedelta(days=7))
        return at - datetime.fromisoformat(entry["f"]) >= gap
    except (TypeError, ValueError):
        return True


def _is_anime(item):
    from .library import lib
    show = lib["items"].get(item.get("show_key") or "") if item.get("level") in ("season", "episode") else None
    return bool(item.get("anime") or (show or {}).get("anime"))


def ident(item):
    """The cache key and the (provider, kind, id) to ask MDBList with. An anime season is its own MyAnimeList entry."""
    if item.get("level") == "season":
        from . import mal
        mid = mal.mal_of(item) if _is_anime(item) else None
        return ("mal:%s" % mid, ("mal", "show", str(mid))) if mid else (None, None)
    kind = "movie" if item["level"] == "movie" else "show"
    if item.get("imdb"):
        return "imdb:" + item["imdb"], ("imdb", kind, item["imdb"])
    if item.get("tmdb"):
        return "tmdb:%s:%s" % (kind, item["tmdb"]), ("tmdb", kind, str(item["tmdb"]))
    return None, None


def _ongoing(item):
    from .tmdb import ONGOING, tmdb_cache
    return item["level"] == "show" and (tmdb_cache["shows"].get(item.get("imdb")) or {}).get("status") in ONGOING


# 0.8.7: titles outside the library whose page was opened (Discover): asked first, at the next step, when they are due
_outside = Share(1000)   # requests a day of the free key
_asked = {}   # cache key -> (request, MAL id or 0, when it was asked)
_asked_lock = threading.Lock()


def ask(item):
    """Queue the ratings of a page from outside the library; True when they are on their way."""
    if not key() or not item or item.get("level") not in ("movie", "show"):
        return False
    ck, req = ident(item)
    if not ck:
        return False
    from . import mal
    e = state["items"].get(ck)
    if e and not due(e, item, datetime.now(timezone.utc)):   # read lately: nothing to ask, nothing to count
        return False
    with _asked_lock:
        if ck not in _asked and (len(_asked) >= 50 or not _outside.take()):
            return False
        _asked.setdefault(ck, (req, int(mal.mal_of(item) or 0) if _is_anime(item) else 0,
                               datetime.now(timezone.utc).isoformat(timespec="seconds")))
    _kick()
    return True


def renew(item, show=None):
    """0.9.7 Refresh on a title page: read now, before everything else that is due. An anime season has its own entry, an
    episode its show's ratings and its own. True = read, False = no answer (or today's requests are over), None = nothing
    to ask here."""
    if not key():
        return None
    from . import mal
    _ensure()
    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    want = {}
    for i in (item, show):
        ck, req = ident(i) if i and i.get("level") in ("movie", "show", "season") else (None, None)
        if ck:
            want[ck] = (req, int(mal.mal_of(i) or 0) if _is_anime(i) else 0, at)
    if item.get("level") == "episode":
        ck, tid, sn = _season_ref(item)
        imdb = _show_imdb(item)
        if imdb:
            _queue(("epm", "epm:" + imdb, imdb, None))
        if ck:
            _queue(("tv", ck, tid, sn))
    if not want:
        return None
    with _asked_lock:
        if len(_asked) >= 50:
            return False
        _asked.update(want)
    for _, m, _ in want.values():
        if m and state["items"].get("al:%s" % m):
            state["items"]["al:%s" % m]["f"] = ""   # AniList's score too
    waiting = lambda: any((state["items"].get(ck) or {}).get("f", "") < at for ck in want)  # noqa: E731
    end = time.time() + 25
    while waiting() and time.time() < end and time.time() >= state["until"]:
        if not refresh(batches=len(want)):
            time.sleep(0.3)   # the background step is reading: this title goes in the next one
    return not waiting()


def _kick():
    """One refresh step now, in the background (not at the next 20 s step of the scheduler)."""
    threading.Thread(target=refresh, kwargs={"batches": 1}, daemon=True).start()


def _asked_todo():
    with _asked_lock:
        got = list(_asked.items())
    out = []
    for ck, v in got:
        e = state["items"].get(ck)
        if not e or not e.get("f") or e["f"] < (v[2] if len(v) > 2 else ""):   # not read since the page asked
            out.append((ck, v[0]))
        else:
            with _asked_lock:
                _asked.pop(ck, None)
    return out


def todo(at=None, force=False):
    """[(cache key, request)] of the library titles due, most recent releases first (0.8.7: the pages from outside
    the library that are waiting go before them)."""
    from .library import lib
    from .manual import everyone
    _ensure()
    at = at or datetime.now(timezone.utc)
    out = []
    mine = len(lib["items"])
    for n, i in enumerate(list(lib["items"].values()) + everyone()):   # 0.9.1: the titles added by hand too (they were never read again)
        if i["level"] not in ("movie", "show") and not (i["level"] == "season" and _is_anime(i)):
            continue
        ck, req = ident(i)
        if ck and (force or due(state["items"].get(ck), i, at, _ongoing(i))):
            out.append((n < mine, str(_released(i) or ""), ck, req))   # 0.9.8: the library first
    out.sort(key=lambda x: x[:3], reverse=True)
    first = _asked_todo()
    seen = {ck for ck, _ in first}
    rest = []
    for _, _, ck, req in out:
        if ck not in seen:
            seen.add(ck)
            rest.append((ck, req))
    return first + rest


def _anime_todo(at):
    from .library import lib
    from . import mal
    out = []
    for i in list(lib["items"].values()):
        if i["level"] not in ("movie", "show", "season") or not _is_anime(i):
            continue
        mid = mal.mal_of(i)
        if mid and due(state["items"].get("al:%s" % mid), i, at):
            out.append(int(mid))
    with _asked_lock:   # 0.8.7: anime pages from outside the library
        out += [m for m in (v[1] for v in _asked.values()) if m and not (state["items"].get("al:%s" % m) or {}).get("f")]
    return sorted(set(out))


def refresh(batches=1, force=False):
    """One step of the background refresh (the scheduler calls it every 20 s): at most `batches` MDBList requests
    and one AniList request. Returns the number of titles updated."""
    if not lock.acquire(blocking=False):
        return 0
    done = 0
    try:
        _ensure()
        at = datetime.now(timezone.utc)
        stamp = at.isoformat(timespec="seconds")
        k = key()
        if k and time.time() >= state["until"]:
            jobs = todo(at, force)
            if jobs and not force:   # a request leaves anyway: the titles due in the next hours fill it up
                have = {ck for ck, _ in jobs}
                jobs += [j for j in todo(at + AHEAD) if j[0] not in have]
            groups = {}
            for ck, (prov, kind, i) in jobs:
                groups.setdefault((prov, kind), []).append((ck, i))
            sent = 0
            for (prov, kind), rows in groups.items():
                while rows and sent < batches:
                    part, rows = rows[:BATCH], rows[BATCH:]
                    sent += 1
                    try:
                        answers = batch(prov, kind, [i for _, i in part], k)
                    except urllib.error.HTTPError as e:
                        state["error"] = {401: "MDBList refused the key", 403: "MDBList refused the key",
                                          429: "MDBList daily limit reached"}.get(e.code, "MDBList error %s" % e.code)
                        if e.code == 429:
                            try:
                                wait = float(e.headers.get("Retry-After"))
                            except (TypeError, ValueError, AttributeError):
                                wait = 3600.0
                            state["until"] = time.time() + max(60.0, min(wait, 86400.0))
                        elif e.code in (401, 403):
                            state["until"] = time.time() + 6 * 3600
                        sent = batches
                        break
                    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as e:
                        state["error"] = safe_error(e, "Could not reach MDBList: ")
                        state["until"] = time.time() + 600   # try again in 10 minutes, not every 20 s
                        sent = batches
                        break
                    by = {}
                    for a in answers:
                        imdb, tm = _ids(a)
                        if prov == "imdb" and imdb:
                            by[imdb] = a
                        elif prov == "tmdb" and tm:
                            by[tm] = a
                        elif prov == "mal" and _mal_id(a):
                            by[_mal_id(a)] = a
                    for ck, i in part:   # a title MDBList does not know is asked again at its next turn, not every 20 s
                        old = state["items"].get(ck) or {}
                        e = parse(by[i]) if i in by else {"r": {}, "nf": 1}
                        if "al" in old:
                            e["al"] = old["al"]
                        state["items"][ck] = dict(e, f=stamp)
                        done += 1
                    state["error"] = ""
                if sent >= batches:
                    break
        done += _anilist_step(at, stamp)
        done += _episode_step(stamp)
        _season_stale(at)
        if done or state["error"]:
            state["last_run"] = now()
            _save()
            if state["error"]:
                from .logs import log
                log("app", state["error"], "warn", user="", ip="")
    finally:
        lock.release()
    return done


def _anilist_step(at, stamp):
    from . import mal
    if not mal.enabled() or time.time() < _al_wait["until"]:
        return 0
    ids = _anime_todo(at)[:AL_BATCH]
    if not ids:
        return 0
    try:
        got = anilist_scores(ids)
    except Exception:  # noqa: BLE001
        _al_wait["until"] = time.time() + 600   # AniList busy or unreachable: try again in 10 minutes
        return 0
    for mid in ids:
        state["items"]["al:%s" % mid] = {"al": got.get(mid) or [None, None], "f": stamp}
    return len(ids)


# --------------------------------------------------------------------------
# what pages show
# --------------------------------------------------------------------------
def _entry_out(e):
    if not e or not (e.get("r") or e.get("score")):
        return {}
    return {"score": e.get("score"), "pop": e.get("pop"), "at": e.get("f"),
            "src": {s: {"v": v[0], "n": v[1], "of": SCALE[s]} for s, v in mapping(e.get("r")).items()
                    if s in SCALE and isinstance(v, list) and len(v) == 2}}


def _with_anilist(out, item):
    from . import mal
    mid = mal.mal_of(item)
    a = mapping(state["items"].get("al:%s" % mid)).get("al") if mid else None
    if isinstance(a, list) and len(a) == 2 and a[0]:
        out["al"] = {"v": a[0], "n": a[1], "of": 100}
    return out


def for_item(item):
    """The ratings for a title page, or None.
    movie / show: {"score", "src": {source: {"v", "n", "of"}}, "pop", "at", "al"}, every source in its place (mode "all");
    season of a show: the show's ratings, with "whole": the show's title; anime season: its own MyAnimeList entry;
    episode: the sources that rate episodes (IMDb from the media server, TMDB); seasons and episodes show only what
    exists (mode "only")."""
    if not item or item.get("level") not in ("movie", "show", "season", "episode"):
        return None
    _ensure()
    from .library import lib
    lvl = item["level"]
    if lvl == "episode":
        return _episode_out(item)
    if lvl == "season" and not _is_anime(item):
        show = lib["items"].get(item.get("show_key") or "")
        out = for_item(show) if show else None
        return dict(out, whole=show.get("title") or "") if out else None
    ck, _ = ident(item)
    out = _entry_out(state["items"].get(ck) if ck else None)
    if _is_anime(item):
        _with_anilist(out, item)
    # 0.8.7: a page from Discover; 0.9.1: again when its ratings are old, and a title added by hand at once
    if (item.get("external") or item.get("manual")) and ck and due(state["items"].get(ck), item, datetime.now(timezone.utc)) and ask(item):
        return dict(out or {}, src=(out or {}).get("src") or {}, pending=True, mode="all")
    if out:
        out["mode"] = "only" if lvl == "season" else "all"
    return out or None


# --------------------------------------------------------------------------
# episodes: TMDB's rating of every episode of a season (one TMDB request per season, asked when a page needs it)
# --------------------------------------------------------------------------
_ep_queue = []   # ("tv", cache key, show TMDB id, season) or ("epm", cache key, show IMDb id, None)
_ep_lock = threading.Lock()


def _queue(job):
    with _ep_lock:
        if job not in _ep_queue and len(_ep_queue) < 50:
            _ep_queue.append(job)


def _season_ref(item):
    """(cache key, show TMDB id, season number) of an episode."""
    from .library import lib
    from .tmdb import tmdb_cache
    show = lib["items"].get(item.get("show_key") or "") or {}
    tid = _digits(show.get("tmdb")) or _digits((tmdb_cache["shows"].get(show.get("imdb")) or {}).get("tmdb_id"))
    sn = item.get("season")
    if not tid or not isinstance(sn, int) or isinstance(sn, bool) or not 0 <= sn < 1000:
        return None, None, None
    return "tv:%s:%s" % (tid, sn), tid, sn


def _show_imdb(item):
    from .library import lib
    imdb = text((lib["items"].get(item.get("show_key") or "") or {}).get("imdb"), 20)
    return imdb if imdb.startswith("tt") and imdb[2:].isdigit() else ""


def _episode_out(item):
    """IMDb: MDBList's episode ratings (Supporter keys), else the media server's; TMDB: one request per season."""
    out = {"src": {}, "mode": "only"}
    pending = False
    sn, ep = item.get("season"), item.get("episode")
    a = item.get("aud") or {}
    if isinstance(a.get("imdb"), (int, float)) and not isinstance(a.get("imdb"), bool) and 0 < a["imdb"] <= 10:
        out["src"]["imdb"] = {"v": round(float(a["imdb"]), 1), "n": None, "of": 10}
    imdb = _show_imdb(item)
    if imdb and key():
        m = state["items"].get("epm:" + imdb)
        if m:
            v = mapping(mapping(m.get("m")).get(str(sn))).get(str(ep))
            if isinstance(v, list) and len(v) == 4:
                if v[0]:
                    out["src"]["imdb"] = {"v": v[0], "n": v[1], "of": 10}
                if v[2]:
                    out["src"]["tmdb"] = {"v": v[2], "n": v[3], "of": 100}
                out["at"] = m.get("f")
        else:
            _queue(("epm", "epm:" + imdb, imdb, None))
            pending = True
    ck, tid, sn2 = _season_ref(item)
    if ck and "tmdb" not in out["src"]:   # TMDB's own season request only when MDBList did not give it
        e = state["items"].get(ck)
        if e:
            out["at"] = out.get("at") or e.get("f")
            v = mapping(e.get("e")).get(str(ep))
            if isinstance(v, list) and len(v) == 2 and v[0]:
                out["src"]["tmdb"] = {"v": v[0], "n": v[1], "of": 100}
        else:
            from .tmdb import key as tmdb_key
            if tmdb_key():
                _queue(("tv", ck, tid, sn2))
                pending = True
    if pending:
        out["pending"] = True
    return out if out["src"] or pending else None


def season_episodes(tid, sn):
    """{episode number: [TMDB rating 0-100, votes]} of one season, and whether it aired lately."""
    from .tmdb import tmdb_get
    d = mapping(tmdb_get("/tv/%s/season/%s" % (tid, sn)))
    out, recent = {}, False
    lately = (date.today() - timedelta(days=60)).isoformat()
    for e in listing(d.get("episodes"))[:500]:
        e = mapping(e)
        n = e.get("episode_number")
        if not isinstance(n, int) or isinstance(n, bool) or not 0 <= n < 10000:
            continue
        if text(e.get("air_date"), 10) >= lately:
            recent = True
        v, c = _num(e.get("vote_average"), 10), _count(e.get("vote_count"))
        if v and c:
            out[str(n)] = [int(round(v * 10)), c]
    return out, recent


def _small(n, hi):
    return n if isinstance(n, int) and not isinstance(n, bool) and 0 <= n < hi else None


def episode_matrix(d):
    """MDBList's episode_ratings of a show -> {season: {episode: [IMDb 0-10, IMDb votes, TMDB 0-100, TMDB votes]}}
    (empty for keys that only get the summary). MDBList gives every rating on a 0-100 scale (imdb_rating 91 = 9.1),
    confirmed by MDBList on 2026-11-25."""
    out = {}
    for s in listing(mapping(mapping(d).get("episode_ratings")).get("seasons"))[:100]:
        s = mapping(s)
        sn = _small(s.get("season_number"), 1000)
        lab = text(s.get("label"), 8)
        if sn is None and len(lab) > 1 and lab[0] == "S" and lab[1:].isdigit():   # "S1" when the number is missing
            sn = int(lab[1:])
        if sn is None:
            continue
        eps = {}
        for e in listing(s.get("episodes"))[:1000]:
            e = mapping(e)
            n = _small(e.get("episode_number"), 10000)
            im, tm = _num(e.get("imdb_rating"), 100), _num(e.get("tmdb_rating"), 100)
            if n is not None and (im or tm):
                eps[str(n)] = [round(im / 10, 1) if im else None, _count(e.get("imdb_votes")) if im else None,
                               int(round(tm)) if tm else None, _count(e.get("tmdb_votes")) if tm else None]
        if eps:
            out[str(sn)] = eps
    return out


def show_raw(imdb, k=None):
    """A show's MDBList answer with its episode_ratings."""
    import urllib.parse
    url = "%s/imdb/show/%s/?%s" % (API, imdb, urllib.parse.urlencode({"apikey": k or key(), "append_to_response": "episode_ratings"}))
    with urlopen(urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Reviewarr"}), timeout=20,
                 max_bytes=4 * 1024 * 1024) as r:
        _note_limit(r)
        return _answer(r)


def show_episodes(imdb, k=None):
    return episode_matrix(show_raw(imdb, k))


def _episode_step(stamp, limit=3):
    done = 0
    with _ep_lock:
        jobs, _ep_queue[:] = _ep_queue[:limit], _ep_queue[limit:]
    for kind, ck, ident_, sn in jobs:
        try:
            if kind == "tv":
                eps, recent = season_episodes(ident_, sn)
                state["items"][ck] = {"e": eps, "f": stamp, "recent": recent}
            elif time.time() >= state["until"]:
                state["items"][ck] = {"m": show_episodes(ident_), "f": stamp}
            else:
                continue
        except Exception:  # noqa: BLE001
            continue   # asked again the next time a page needs it
        done += 1
    return done


def _season_stale(at):
    """Episode ratings are dropped when old (2 weeks for a season that aired lately, 2 weeks for MDBList's episode
    ratings, 6 months otherwise): the next page that needs them asks again."""
    for ck, e in list(state["items"].items()):
        if ck.startswith(("tv:", "epm:")):
            try:
                age = at - datetime.fromisoformat(e.get("f") or "")
            except (TypeError, ValueError):
                age = timedelta(days=999)
            if age > timedelta(days=14 if e.get("recent") or ck.startswith("epm:") else 180):
                state["items"].pop(ck, None)


def run_now():
    """Settings › System › Run now: every title is read again (200 a request), episode ratings asked again."""
    _ensure()
    state["until"] = 0.0
    for ck, e in list(state["items"].items()):
        if ck.startswith(("tv:", "epm:")):
            state["items"].pop(ck, None)
        elif isinstance(e, dict):
            e["f"] = ""   # due again


def counts():
    """(titles with ratings, titles MDBList does not know)."""
    _ensure()
    rated = nf = 0
    for k, e in list(state["items"].items()):
        if k.startswith(("imdb:", "tmdb:", "mal:")):
            if e.get("r") or e.get("score"):
                rated += 1
            else:
                nf += 1
    return rated, nf


def status():
    _ensure()
    return {"key": bool(key()), "cached": counts()[0], "last_run": state["last_run"],
            "error": state["error"], "waiting_until": state["until"] if state["until"] > time.time() else None}
