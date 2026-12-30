"""OMDb (0.8.19, optional): the awards of every movie and show, and a second source for what MDBList, the media servers
and TMDB did not give (IMDb, Rotten Tomatoes and Metacritic ratings, plot, genres, length, year, US rating).

A free key gives 1,000 requests a day and one request reads one title, so the library is read a little at a time in the
background: never-read titles first, newest releases before the others, then again after months. Pages only read what is
already known. Every field of an answer is checked before it is kept. Titles without an IMDb id are left out."""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from .netguard import NetError
from .room import Share
from .secretbox import get_secret
from .util import DATA, listing, mapping, now, read_json, safe_error, text, urlopen, write_json

API = "https://www.omdbapi.com/"
PATH = os.path.join(DATA, "omdb.json")
DAY_CAP = 950          # of the 1,000 a day of the free key: a few are left for Test
STEP = 40              # titles per step (the scheduler asks for one every 20 s)
WORKERS = 4
MAX_ENTRIES = 30000
AWARDS = ("Oscar won", "Oscar nominated", "Emmy won", "Emmy nominated")   # what the custom filter offers
SOURCES = {"Internet Movie Database": ("imdb", 10), "Rotten Tomatoes": ("tomatoes", 100), "Metacritic": ("metacritic", 100)}
SCALE = {"imdb": 10, "tomatoes": 100, "metacritic": 100}
SHORT = {"imdb": "imdb", "tomatoes": "rt", "metacritic": "meta"}   # the names of the library lists
state = {"items": {}, "last_run": None, "error": "", "until": 0.0, "day": "", "sent": 0}
lock = threading.Lock()
_loaded = {"done": False}


class Refused(Exception):
    """OMDb said no to the key itself (limit=False) or to today's number of requests (limit=True)."""
    def __init__(self, limit):
        super().__init__("limit" if limit else "key")
        self.limit = limit


def key():
    return get_secret("omdb_key")


def load():
    d = mapping(read_json(PATH, {}))
    until, sent = d.get("until"), d.get("sent")
    state.update(items={k: v for k, v in mapping(d.get("items")).items() if isinstance(v, dict)}, last_run=d.get("last_run"),
                 error=text(d.get("error"), 200), until=float(until) if isinstance(until, (int, float)) else 0.0,
                 day=text(d.get("day"), 10), sent=sent if isinstance(sent, int) and sent >= 0 else 0)
    _loaded["done"] = True


def _ensure():
    if not _loaded["done"]:
        load()


def _save():
    items = state["items"]
    if len(items) > MAX_ENTRIES:
        for old in sorted(items, key=lambda k: items[k].get("f") or "")[:len(items) - MAX_ENTRIES]:
            items.pop(old, None)
    write_json(PATH, {k: state[k] for k in ("items", "last_run", "error", "until", "day", "sent")})


# --------------------------------------------------------------------------
# reading answers (nothing is trusted: numbers in range, short strings)
# --------------------------------------------------------------------------
def _str(v, n):
    v = text(v, n).strip()
    return "" if v == "N/A" else v


def _int(v, hi=10 ** 9):
    m = re.match(r"\d{1,3}(?:,\d{3})+|\d{1,10}", v if isinstance(v, str) else "")
    n = int(m.group(0).replace(",", "")) if m else None
    return n if n is not None and n <= hi else None


def awards(s):
    """'Won 4 Oscars. 309 wins & 261 nominations total' -> {"t": the first part, "w": wins, "n": nominations, "a": [...]}.
    OMDb names only the main prize of a title: a Golden Globe behind an Oscar is only in the total."""
    s = _str(s, 300)
    if not s:
        return {}
    out = {}
    m = re.search(r"(\d{1,5}) wins?\b", s)
    if m:
        out["w"] = int(m.group(1))
    m = re.search(r"(\d{1,5}) nominations?\b", s)
    if m:
        out["n"] = int(m.group(1))
    m = re.match(r"(Won|Nominated for) (\d{1,4}) ([A-Za-z' ]{3,60})(?:\.|$)", s)
    if m:
        out["t"] = ("" if m.group(1) == "Won" else "Nominated for ") + "%d %s" % (int(m.group(2)), m.group(3).strip())
        for word in ("Oscar", "Emmy"):
            if re.search(r"\b%ss?\b" % word, m.group(3)):
                out["a"] = [word + " won", word + " nominated"] if m.group(1) == "Won" else [word + " nominated"]
    return out


def parse(d):
    """One OMDb answer -> what is kept of it."""
    d = mapping(d)
    out = awards(d.get("Awards"))
    r = {}
    for x in listing(d.get("Ratings"))[:10]:
        src, top = SOURCES.get(text(mapping(x).get("Source"), 40), ("", 0))
        m = re.fullmatch(r"(\d{1,3}(?:\.\d)?)(?:/10|/100|%)", text(mapping(x).get("Value"), 12))
        if src and m and 0 < float(m.group(1)) <= top:
            r[src] = [float(m.group(1)) if top == 10 else int(float(m.group(1))), None]
    if "imdb" in r:
        r["imdb"][1] = _int(d.get("imdbVotes"))
    if r:
        out["r"] = r
    plot = _str(d.get("Plot"), 1200)
    genres = [g.strip() for g in _str(d.get("Genre"), 200).split(",") if g.strip()][:6]
    minutes = re.fullmatch(r"(\d{1,4}) min", _str(d.get("Runtime"), 12))
    year = re.match(r"(?:18|19|20)\d\d", _str(d.get("Year"), 12))
    cert = _str(d.get("Rated"), 12)
    for k, v in (("plot", plot), ("genres", genres), ("minutes", int(minutes.group(1)) if minutes else 0),
                 ("year", int(year.group(0)) if year else 0), ("cert", "" if cert.lower() in ("not rated", "unrated") else cert)):
        if v:
            out[k] = v
    return out


def fetch(imdb, k):
    """The raw answer for one IMDb id; {} when OMDb does not know the title."""
    if not re.fullmatch(r"tt\d{5,12}", imdb or ""):
        return {}
    url = API + "?" + urllib.parse.urlencode({"i": imdb, "apikey": k})   # the key can only go in the address
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Reviewarr"})
    try:
        with urlopen(req, timeout=15, max_bytes=256 * 1024) as r:
            d = mapping(json.loads(r.read(256 * 1024).decode("utf-8")))
    except urllib.error.HTTPError as e:
        if e.code != 401:
            raise
        try:
            msg = e.read(2000).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            msg = ""
        raise Refused("limit" in msg.lower()) from None
    if d.get("Response") == "True" and d.get("imdbID") == imdb:
        return d
    if "limit" in text(d.get("Error"), 200).lower():
        raise Refused(True)
    return {}


def test(k):
    """For Settings › Integrations › Test: one well known title."""
    try:
        d = fetch("tt6751668", k)
    except Refused as e:
        if e.limit:
            return "OMDb knows the key, but today's requests are used up."
        raise urllib.error.HTTPError(API, 401, "refused", None, None) from None
    p = parse(d)
    if not p.get("r"):
        raise ValueError("not an OMDb answer")
    return "OMDb accepted the key (%s)." % (p.get("t") or "a sample title was read")


# --------------------------------------------------------------------------
# the background reading
# --------------------------------------------------------------------------
def interval(item, entry, today):
    """Awards and ratings of a new title still move; an old one is read again once a year."""
    if entry.get("nf"):
        return timedelta(days=30)
    from .mdblist import _released
    rel = _released(item)
    age = (today - rel).days if rel else 10 ** 5
    if 0 <= age <= 90:   # 0.9.1: a new title's ratings move fast (one request reads one title: not every day)
        return timedelta(days=7)
    return timedelta(days=30 if age < 365 else 90 if age < 3 * 365 else 365)


# 0.9.1: a page from outside the library (Discover, Ctrl+K, Soon in theaters) asks for its own title when it opens,
# never the whole of TMDB: first in the queue, then kept a week like the others
_asked = {}   # IMDb id -> when it was asked
_asked_lock = threading.Lock()
ASKED_MAX = 50
_outside = Share(DAY_CAP)
ASKED_AGAIN = timedelta(days=7)


def ask(item):
    """Queue the OMDb ratings of a page from outside the library; True when they are on their way."""
    imdb = (item or {}).get("imdb") or ""
    if not key() or not item or not item.get("external") or item.get("level") not in ("movie", "show") \
            or not re.fullmatch(r"tt\d{5,12}", imdb):
        return False
    _ensure()
    e = state["items"].get(imdb)
    if e and e.get("f"):
        try:
            if datetime.now(timezone.utc) - datetime.fromisoformat(e["f"]) < ASKED_AGAIN:
                return False
        except (TypeError, ValueError):
            pass
    if time.time() < state["until"] or not left():
        return False
    with _asked_lock:
        if imdb not in _asked and (len(_asked) >= ASKED_MAX or not _outside.take()):
            return False
        _asked.setdefault(imdb, time.time())
    if not lock.locked():
        threading.Thread(target=refresh, daemon=True, name="omdb").start()
    return True


def renew(item):
    """0.9.7 Refresh on a title page: this title read now. True = read, False = no answer (or today's requests are over),
    None = nothing to ask."""
    imdb = (item or {}).get("imdb") or ""
    if not key() or item.get("level") not in ("movie", "show") or not re.fullmatch(r"tt\d{5,12}", imdb):
        return None
    _ensure()
    return refresh(only=imdb) == 1


def todo(at=None):
    """IMDb ids due now: the pages from outside the library just opened, then the library's: never read first (newest
    release first), then the oldest copies."""
    from .library import lib
    from .manual import everyone
    from .mdblist import _released
    _ensure()
    at = at or datetime.now(timezone.utc)
    with _asked_lock:
        asked = sorted(_asked, key=_asked.get)
    new, again, seen = [], [], set(asked)
    mine = len(lib["items"])
    for n, i in enumerate(list(lib["items"].values()) + everyone()):   # the library first, then what the users added by hand
        imdb = i.get("imdb") or ""
        if i["level"] not in ("movie", "show") or imdb in seen or not re.fullmatch(r"tt\d{5,12}", imdb):
            continue
        seen.add(imdb)
        e = state["items"].get(imdb)
        if not e or not e.get("f"):
            new.append((n < mine, str(_released(i) or ""), imdb))
            continue
        try:
            if at - datetime.fromisoformat(e["f"]) >= interval(i, e, at.date()):
                again.append((e["f"], imdb))
        except (TypeError, ValueError):
            again.append(("", imdb))
    return asked + [x for _, _, x in sorted(new, reverse=True)] + [x for _, x in sorted(again)]


def left(at=None):
    """Requests still allowed today (UTC days, as OMDb's)."""
    day = (at or datetime.now(timezone.utc)).date().isoformat()
    if state["day"] != day:
        state.update(day=day, sent=0)
    return max(0, DAY_CAP - state["sent"])


ODD_MAX = 5   # unreadable answers in one step after which it is the service, not the title


def refresh(only=""):
    """One step: at most STEP titles, or the one title asked for (it waits for a step already running). Returns how many
    were read."""
    k = key()
    if not k or not (lock.acquire(timeout=15) if only else lock.acquire(blocking=False)):
        return 0
    done = 0
    try:
        _ensure()
        at = datetime.now(timezone.utc)
        if time.time() < state["until"]:
            return 0
        ids = ([only] if only else todo(at))[:min(STEP, left(at))]
        if not ids:
            return 0
        stamp, problem = at.isoformat(timespec="seconds"), []

        odd = []

        def one(imdb):
            if problem:   # the first refusal stops the step
                return None
            state["sent"] += 1
            try:
                return imdb, fetch(imdb, k)
            except Exception as e:  # noqa: BLE001
                its_own = (isinstance(e, ValueError) and not isinstance(e, NetError)) or (getattr(e, "code", 0) or 0) >= 500
                if its_own and not isinstance(e, Refused):
                    odd.append(imdb)   # an answer that cannot be read: of this title, unless many are
                    if len(odd) < ODD_MAX:
                        return None
                problem.append(e)
                return None
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            got = [x for x in pool.map(one, ids) if x]
        for imdb, d in got:
            state["items"][imdb] = dict(parse(d), f=stamp) if d else {"nf": 1, "f": stamp}
            with _asked_lock:
                _asked.pop(imdb, None)
            done += 1
        for imdb in odd if len(odd) < ODD_MAX else ():   # it waits its turn again; what was known of it stays
            state["items"][imdb] = dict(state["items"].get(imdb) or {"nf": 1}, f=stamp)
            with _asked_lock:   # that date counts for a page just opened too: it was asked again every 20 seconds
                _asked.pop(imdb, None)
        before, state["error"] = state["error"], ""
        if problem:
            e = problem[0]
            if isinstance(e, Refused):
                state["error"] = "" if e.limit else "OMDb refused the key"   # the limit of the day is no fault: it goes on later
                state["until"] = time.time() + (3 if e.limit else 12) * 3600
            else:
                state["error"] = safe_error(e, "Could not reach OMDb: ")
                state["until"] = time.time() + 900
            if state["error"] and state["error"] != before:
                from .logs import log
                log("app", state["error"], "warn", user="", ip="")
        state["last_run"] = now()
        _save()
    finally:
        lock.release()
    return done


def tick():
    """From the scheduler, every 20 s: the step runs in its own thread (40 titles take several seconds)."""
    if key() and not lock.locked() and time.time() >= state["until"]:
        threading.Thread(target=refresh, daemon=True, name="omdb").start()


def key_changed():
    """Another key was saved: what the old one was told no longer counts."""
    _ensure()
    state.update(until=0.0, error="", sent=0)


def run_now():
    """Background activity › Run now: what is waiting for a pause goes on at once (within today's requests)."""
    _ensure()
    state["until"] = 0.0
    threading.Thread(target=refresh, daemon=True, name="omdb").start()


def counts():
    """(titles read, titles OMDb does not know)."""
    _ensure()
    nf = sum(1 for e in list(state["items"].values()) if e.get("nf"))
    return len(state["items"]) - nf, nf


def status():
    n, nf = counts()
    return {"key": bool(key()), "cached": n, "unknown": nf, "last_run": state["last_run"], "error": state["error"]}


# --------------------------------------------------------------------------
# what pages and lists read (from the cache only; nothing without a key)
# --------------------------------------------------------------------------
def entry(item):
    if not item or item.get("level") not in ("movie", "show") or not key():
        return {}
    _ensure()
    return mapping(state["items"].get(item.get("imdb") or ""))


def awards_row(item):
    """'4 Oscars · 309 wins · 261 nominations', or ''."""
    e = entry(item)
    bits = [e["t"]] if e.get("t") else []
    for k, word in (("w", "win"), ("n", "nomination")):
        if e.get(k):
            bits.append("%s %s%s" % ("{:,}".format(e[k]), word, "" if e[k] == 1 else "s"))
    return " · ".join(bits)


def ratings(item):
    """{"src": {source: {"v", "n", "of"}}, "at"} for the title page, shown where MDBList and the server have none; or None."""
    e = entry(item)
    src = {s: {"v": v[0], "n": v[1], "of": SCALE[s]} for s, v in mapping(e.get("r")).items() if s in SCALE}
    return {"src": src, "at": e.get("f")} if src else None


def fallback(item):
    """Plot, genres, length and year for a title page where the servers and TMDB gave none."""
    e = entry(item)
    return {k: v for k, v in (("summary", e.get("plot")), ("genres", e.get("genres")), ("minutes", e.get("minutes")), ("year", e.get("year"))) if v}


def fill(f, item, entries=None):
    """The library lists: the awards pieces, and the ratings and US rating nobody else gave. f: mdblist.filter_data's."""
    e = entry(item) if entries is None else mapping(entries.get(item.get("imdb") or ""))
    if not e:
        return f
    if e.get("a"):
        f["aw"] = e["a"]
    if e.get("w"):
        f["wins"] = e["w"]
    for s, v in mapping(e.get("r")).items():
        if s in SHORT and SHORT[s] not in f.get("r", {}):
            f["r"] = dict(f.get("r") or {}, **{SHORT[s]: v})
    if e.get("cert") and not mapping(f.get("x")).get("cert"):
        f["x"] = dict(mapping(f.get("x")), cert=e["cert"])   # a copy: the original belongs to MDBList's cache
    return f


def entries():
    """Every title read, for a whole list (the key is looked at once, not per row)."""
    if not key():
        return {}
    _ensure()
    return state["items"]
