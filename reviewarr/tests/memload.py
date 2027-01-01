"""How much memory Reviewarr keeps with a large library: `python tests/memload.py [movies] [shows]` prints one JSON line.
A made-up library, viewing history and scans, and pages opened together like in a real house; no network."""
import datetime as dt
import json
import os
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(os.path.dirname(HERE), "src"), HERE]
os.environ.update(DATA_DIR=tempfile.mkdtemp(prefix="memload-"), DISABLE_SCHEDULER="1")
SIZES = [int(x) for x in sys.argv[1:] if x.isdigit()]
MOVIES, SHOWS = SIZES if len(SIZES) == 2 else (2500, 250)
LIMIT = next((int(x[8:]) for x in sys.argv if x.startswith("--limit=")), 0)   # MB at rest; over it the exit code is 1


def used(peak=False):
    """MB of this process: resident on Linux (what the app shows), committed on Windows. peak: the most it ever had."""
    if os.name != "nt":
        if peak:
            with open("/proc/self/status", encoding="ascii", errors="replace") as f:
                return round(next((int(x.split()[1]) for x in f if x.startswith("VmHWM")), 0) / 1024)
        from reviewarr.system import memory
        return round(memory() / 1048576)
    import ctypes
    import ctypes.wintypes as w

    class Info(ctypes.Structure):
        _fields_ = [("cb", w.DWORD), ("faults", w.DWORD)] + [(n, ctypes.c_size_t) for n in ("a", "b", "c", "d", "e", "f", "g", "h", "private")]
    p, get = Info(), ctypes.windll.psapi.GetProcessMemoryInfo
    p.cb, get.argtypes = ctypes.sizeof(p), [w.HANDLE, ctypes.c_void_p, w.DWORD]
    get(w.HANDLE(-1), ctypes.byref(p), p.cb)
    return round((p.h if peak else p.private) / 1048576)


out = []


def mark(name):
    out.append((name, used()))


mark("python")
import app as appmod  # noqa: E402
import fakelib  # noqa: E402
from reviewarr import jellyfin, library, plex, silo  # noqa: E402
from reviewarr.tautulli import hdb  # noqa: E402

mark("app")
GENRES = ["Drama", "Thriller", "Comedy", "Crime", "Action", "Horror", "Romance", "Family"]


def server():
    """What one server answers: every title new objects, as after reading its JSON or XML."""
    its, words = {}, "The story of a long evening, told by the people who were there and by one who was not. "
    for n in range(MOVIES):
        k = "9%06d" % n
        its[k] = fakelib._base(k, "movie", "Movie number %d" % n, year=1960 + n % 66, imdb="tt8%06d" % n, tmdb=str(500000 + n), watched=n % 3 == 0, genres=[GENRES[n % 8], GENRES[n % 5]],
                               summary=words * 4, actors=["Actor %d" % (n * j % 4000) for j in range(1, 13)], directors=["Director %d" % (n % 700)], countries=["United States"], thumb="/library/metadata/%s/thumb/17" % k)
    for s in range(SHOWS):
        show, title = "7%05d" % s, "Show number %d" % s
        its[show] = fakelib._base(show, "show", title, year=1990 + s % 36, imdb="tt9%06d" % s, tvdb=str(80000 + s), section="TV Shows", genres=[GENRES[s % 8]], summary=words * 4, countries=["United States"], eps_total=80, eps_seen=40, anime=False)
        for se in range(1, 5):
            season = "%s%d" % (show, se)
            its[season] = fakelib._base(season, "season", "Season %d" % se, section="TV Shows", show_key=show, season=se, show_title=title, eps_total=20, eps_seen=10)
            for e in range(1, 21):
                k = "%s%02d" % (season, e)
                its[k] = fakelib._base(k, "episode", "Episode %d of %s" % (e, title), section="TV Shows", show_key=show, season_key=season, season=se, episode=e, show_title=title, watched=e < 11,
                                       released="20%02d-%02d-%02d" % (10 + se, 1 + e % 12, e), watched_at="2024-05-%02dT20:00:00+00:00" % e, summary=words * 3)
    return json.loads(json.dumps(its)), "abc123"


def other(srv):
    """The same titles as Jellyfin or Silo give them: their own ids and fields, no Plex ones."""
    f_id, f_p, f_b = srv.fields
    sid = lambda k: "%032x" % int(k) if f_id == "jf" else "c-%s" % k  # noqa: E731
    its = {}
    for i in server()[0].values():
        for k in ("px", "thumb", "art"):
            i.pop(k, None)
        i.update({f_id: sid(i["key"]), f_p: True, f_b: False, "source": srv.source, "key": srv.prefix + sid(i["key"])})
        for k in ("show_key", "season_key"):
            if i[k]:
                i[k] = srv.prefix + sid(i[k])
        its[i["key"]] = i
    return its, f_id


client = appmod.app.test_client()
r = client.post("/api/users", json={"username": "owner", "password": "Memload-pass-1!"}, headers={"X-CSRF-Token": client.get("/api/auth/status").json.get("csrf", "")})
assert r.json["ok"], r.json
cookies = [(c.key, c.value) for c in client._cookies.values()]
fakelib.install(library)
plex.configured = lambda: True
plex.scan_items = lambda *a, **k: server()
for mod in (jellyfin, silo):   # a house with three servers, each read whole at every scan
    mod.configured = lambda: True
    mod.scan_items = lambda *a, _m=mod, **k: other(_m.SERVER)


def answers():
    """What a house in use has kept from TMDB, MDBList and OMDb: about 24,000 TMDB answers (17 MB) and the ratings of every title."""
    from reviewarr import mdblist, omdb, tmdb
    now, lands, words = time.time(), [a + b for a in "ABCDEFGH" for b in "KLMNRST"], "A made-up plot of the usual length, told in a few lines. "
    pic = lambda n: "/%027d.jpg" % n  # noqa: E731
    meta, titles = {}, 3800
    for n in range(titles):
        t = 500000 + n
        meta["rel:%d" % t] = {"dates": {c: {"3": "2019-%02d-11" % (1 + n % 12), "4": "2019-%02d-21" % (1 + j % 12)} for j, c in enumerate(lands[:20 + n % 36])}}
        meta["kw:movie:%d" % t] = {"k": ["keyword %d" % (n * j % 3000) for j in range(1, 16)]}
        meta["art:movie:%d:" % t] = {"poster": pic(n), "backdrop": pic(n + titles)}
        meta["trailer:movie:%d" % t] = {"y": "abcdefg%04d" % n, "v": [["abcdefg%04d" % (n + j), "Trailer %d" % j, "Trailer"] for j in range(3)], "src": "tmdb"}
        meta["mcoll:%d" % t] = {"c": {"id": n, "name": "Collection %d" % n} if n % 4 == 0 else {}}
        meta["cty:movie:%d" % t] = {"c": ["United States of America", "France"]}
        if n % 3 == 0:
            meta["movie:%d" % t] = {"info": {"tmdb": t, "title": "Movie number %d" % n, "overview": words * 6, "genres": ["Drama", "Crime"], "v": 4, "at": now, "poster": pic(n),
                                             "people": [{"name": "Person %d" % (n * j), "role": "Actor", "photo": pic(n * j)} for j in range(1, 14)]}}
    for v in meta.values():
        v["at"] = now
    ratings = {src: [71, 1000 + j] for j, src in enumerate(mdblist.SCALE)}
    stamp = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    mdb = {"tmdb:movie:%d" % (500000 + n): {"r": ratings, "score": 70, "pop": n + 1, "f": stamp, "x": {"cert": "R", "countries": ["us"], "languages": ["en"], "companies": ["Studio %d" % n]}} for n in range(titles)}
    om = {"tt8%06d" % n: {"t": "Won 1 Oscar.", "w": 3, "n": 9, "plot": words * 5, "genres": ["Drama"], "minutes": 100, "year": 2019, "f": stamp, "r": {"imdb": [7.1, 1000]}} for n in range(titles)}
    for path, data in ((tmdb._META_PATH, meta), (mdblist.PATH, {"items": mdb}), (omdb.PATH, {"items": om})):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
    return tmdb, mdblist, omdb


def scan():
    library.scan_state["status"] = "idle"
    library.scan(True, "memload")
    assert library.scan_state["status"] == "done", library.scan_state


kept = answers()
scan()
mark("first scan")
kept[0].cached_lang("movie", 500000)
mark("TMDB answers")
for m in kept[1:]:
    m._ensure()
mark("ratings")
keys = [k for k, i in library.lib["items"].items() if i["level"] in ("movie", "episode")]
with closing(hdb()) as c:
    t0 = int(time.time()) - 86400 * 700
    for n in range(12000):
        i = library.lib["items"][keys[n * 7 % len(keys)]]
        c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, grand_key, title, show_title, started, watched, percent, duration, dup, source) VALUES (?, 'plex:1', ?, ?, ?, ?, ?, ?, 1, 100, 3000, 0, 'builtin')",
                  (n + 1, i["level"], i["key"], i["show_key"], i["title"], i["show_title"], t0 + n * 5000))
    c.commit()

today = dt.date.today()
from reviewarr import recap  # noqa: E402

shown = recap.this_year(today) or today.year - 1   # the last year in review that is open (the current one opens on 24 December)
PAGES = ["/api/state", "/api/home", "/api/library?cat=movie", "/api/library?cat=show", "/api/stats", "/api/stats?year=%d" % today.year, "/api/reviews", "/api/calendar", "/api/queue",
         "/api/diary/days", "/api/diary/day?d=%s" % today, "/api/recap?year=%d" % shown, "/api/system"]
bad = set()


def visit(path):
    appmod._hits.clear()
    c = appmod.app.test_client()
    for k, v in cookies:
        c.set_cookie(k, v)
    code = c.get(path).status_code
    if code != 200:
        bad.add("%s %s" % (code, path))


def pictures(n):
    """An artwork refresh: pictures of a few MB read whole, checked, dropped."""
    return len(b"".join(os.urandom(65536) for _ in range(8 + n % 40)))


def busy(rounds):
    with ThreadPoolExecutor(12) as pool:
        for _ in range(rounds):
            list(pool.map(visit, PAGES * 2))
            list(pool.map(pictures, range(120)))


if "--pages" in sys.argv:
    for p in PAGES:
        visit(p)
        mark(p)
busy(3)
mark("pages")
for _ in range(3):
    scan()
    busy(1)
mark("scans and pages")
from reviewarr import cleanup  # noqa: E402

t = time.time()
cleanup.preview()   # opening Settings > System counts the unused pictures
count_ms = round(1000 * (time.time() - t))
mark("System page")
from reviewarr.util import give_back  # noqa: E402

t = time.time()
give_back()   # what the background loop does every five minutes
tidy = round(1000 * (time.time() - t))
mark("at rest")
print(json.dumps({"titles": len(library.lib["items"]), "bad": sorted(bad), "tidy_ms": tidy, "count_ms": count_ms, "peak": used(True), "mb": out}))
sys.exit(1 if bad or (LIMIT and out[-1][1] > LIMIT) else 0)
