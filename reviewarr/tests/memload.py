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


def used():
    """MB of this process: resident on Linux (what the app shows), committed on Windows."""
    if os.name != "nt":
        from reviewarr.system import memory
        return round(memory() / 1048576)
    import ctypes
    import ctypes.wintypes as w

    class Info(ctypes.Structure):
        _fields_ = [("cb", w.DWORD), ("faults", w.DWORD)] + [(n, ctypes.c_size_t) for n in ("a", "b", "c", "d", "e", "f", "g", "h", "private")]
    p, get = Info(), ctypes.windll.psapi.GetProcessMemoryInfo
    p.cb, get.argtypes = ctypes.sizeof(p), [w.HANDLE, ctypes.c_void_p, w.DWORD]
    get(w.HANDLE(-1), ctypes.byref(p), p.cb)
    return round(p.private / 1048576)


out = []


def mark(name):
    out.append((name, used()))


mark("python")
import app as appmod  # noqa: E402
import fakelib  # noqa: E402
from reviewarr import library, plex  # noqa: E402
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


client = appmod.app.test_client()
r = client.post("/api/users", json={"username": "owner", "password": "Memload-pass-1!"}, headers={"X-CSRF-Token": client.get("/api/auth/status").json.get("csrf", "")})
assert r.json["ok"], r.json
cookies = [(c.key, c.value) for c in client._cookies.values()]
fakelib.install(library)
plex.configured = lambda: True
plex.scan_items = lambda *a, **k: server()


def scan():
    library.scan_state["status"] = "idle"
    library.scan(True, "memload")
    assert library.scan_state["status"] == "done", library.scan_state


scan()
mark("first scan")
keys = [k for k, i in library.lib["items"].items() if i["level"] in ("movie", "episode")]
with closing(hdb()) as c:
    t0 = int(time.time()) - 86400 * 700
    for n in range(12000):
        i = library.lib["items"][keys[n * 7 % len(keys)]]
        c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, grand_key, title, show_title, started, watched, percent, duration, dup, source) VALUES (?, 'plex:1', ?, ?, ?, ?, ?, ?, 1, 100, 3000, 0, 'builtin')",
                  (n + 1, i["level"], i["key"], i["show_key"], i["title"], i["show_title"], t0 + n * 5000))
    c.commit()

today = dt.date.today()
PAGES = ["/api/state", "/api/home", "/api/library?cat=movie", "/api/library?cat=show", "/api/stats", "/api/stats?year=%d" % today.year, "/api/reviews", "/api/calendar", "/api/queue",
         "/api/diary/days", "/api/diary/day?d=%s" % today, "/api/recap?year=%d" % today.year, "/api/system"]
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
from reviewarr.util import give_back  # noqa: E402

t = time.time()
give_back()   # what the background loop does every five minutes
tidy = round(1000 * (time.time() - t))
mark("at rest")
print(json.dumps({"titles": len(library.lib["items"]), "bad": sorted(bad), "tidy_ms": tidy, "mb": out}))
sys.exit(1 if bad or (LIMIT and out[-1][1] > LIMIT) else 0)
