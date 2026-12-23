"""Local demo: runs Reviewarr on http://127.0.0.1:8099 with a fake library (no Plex needed).
--day 2026-12-25: the whole app believes it is that day (the year in review opens on 25 December, the calendar moves...)."""
import datetime as _dt
import os
import shutil
import sys
import tempfile
import time

if "--day" in sys.argv:   # before the app is imported: its modules take date and datetime by name
    _real, _Date, _DateTime = time.time, _dt.date, _dt.datetime
    _shift = (_Date.fromisoformat(sys.argv[sys.argv.index("--day") + 1]) - _Date.today()).days * 86400

    class _Day(_DateTime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(_real() + _shift, tz)

        @classmethod
        def utcnow(cls):
            return cls.now(_dt.timezone.utc).replace(tzinfo=None)

    time.time = lambda: _real() + _shift   # date.today() asks it too
    _dt.datetime = _Day

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(tempfile.gettempdir(), "reviewarr-demo")
if "--keep" not in sys.argv:
    shutil.rmtree(DATA, ignore_errors=True)
os.environ.update(DATA_DIR=DATA, DISABLE_SCHEDULER="1", PLEX_URL="http://127.0.0.1:9", PLEX_TOKEN="demo-token-not-real")
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))
sys.path.insert(0, HERE)

import app as appmod  # noqa: E402
import fakelib  # noqa: E402
from reviewarr import library  # noqa: E402
from reviewarr.db import db  # noqa: E402
from reviewarr.util import now  # noqa: E402

items = fakelib.install(library)
extra = ["Aftersun", "The Holdovers", "Anatomy of a Fall", "Poor Things", "Challengers", "Furiosa", "The Substance", "Conclave",
         "Anora", "Nosferatu", "Flow", "The Brutalist", "Arrival", "Blade Runner 2049", "Sicario", "Prisoners", "Heat", "Zodiac"]
for n, t in enumerate(extra):
    k = str(500 + n)
    items[k] = fakelib._base(k, "movie", t, year=2015 + n % 10, imdb="tt70%05d" % n, watched=n % 3 != 0, genres=["Drama", "Thriller"][: 1 + n % 2],
                             anime=False, added="2025-%02d-01T10:00:00+00:00" % (1 + n % 12), watched_at="2025-%02d-10T20:00:00+00:00" % (1 + n % 12) if n % 3 else "",
                             summary="Demo summary for %s." % t, aud={"imdb": 6.5 + (n % 30) / 10})
    if n in (2, 5):
        items[k]["new_at"] = now()
# a show with three seasons for the replay: a week in 2021, a long break, then 2024 with a season change on the same day
items["700"] = fakelib._base("700", "show", "Demo Saga", year=2019, imdb="tt7000000", section="TV Shows", genres=["Drama"], anime=False,
                             eps_total=24, eps_seen=24, watched=True, watched_at="2024-03-09T22:00:00+00:00", summary="A demo show.")
for s, (year, start) in enumerate(((2019, "2021-02-%02d"), (2021, "2024-03-%02d"), (2023, "2024-03-%02d")), 1):
    sk = "70%d" % s
    items[sk] = fakelib._base(sk, "season", "Season %d" % s, section="TV Shows", show_key="700", season=s, show_title="Demo Saga",
                              eps_total=8, eps_seen=8, watched=True, released="%d-09-01" % year)
    for e in range(1, 9):
        day = (e if s == 1 else 1 + e // 3) if s != 3 else 3 + e // 4   # season 3 starts the same day season 2 ends
        items["7%d%02d" % (s, e)] = fakelib._base("7%d%02d" % (s, e), "episode", "Episode %d" % e, section="TV Shows", show_key="700",
                                                  season_key=sk, season=s, episode=e, show_title="Demo Saga", watched=True,
                                                  released="%d-%02d-01" % (year, 8 + e), watched_at=(start % day) + "T%d:%02d:00+00:00" % (20 + (s == 3), e * 5))
library.finalize(items)
library.save_lib()
with db() as c:
    for key, title, rating, body in (("102", "Small rituals, enormous feelings", 9, "I came out of \"Past Lives\" quieter than I went in. " * 12),
                                     ("200", "\"The Bear\" turns a kitchen into a pressure cooker", 8, "I expected a workplace comedy and found something else. " * 15)):
        i = items[key]
        c.execute("INSERT INTO reviews (owner, ref, level, label, imdb, plex_key, title, body, rating, created, updated, genres) VALUES ('',?,?,?,?,?,?,?,?,?,?,?)",
                  (i["ref"], i["level"], i["label"], i["imdb"], key, title, body.strip(), rating, now(), now(), "|".join(i.get("genres", []))))
    c.commit()

# 0.6.9 "Season finished, review already written": The Bear's first season ended after the show's review (bell notice)
from datetime import date, timedelta  # noqa: E402
from reviewarr import notify  # noqa: E402
from reviewarr.tmdb import tmdb_cache  # noqa: E402
with db() as c:
    c.execute("UPDATE reviews SET updated = '2026-01-10T10:00:00+00:00' WHERE ref = ?", (items["200"]["ref"],))
    c.commit()
tmdb_cache["shows"]["tt14452776"] = {"status": "Returning Series", "seasons": {"1": 2, "2": 2}, "next_ep": {}, "fetched": now(),
                                     "ends": {"1": {"date": (date.today() - timedelta(days=5)).isoformat(), "ep": 2}}}
notify.season_reviews_due("", date.today(), lambda rule, kind, title, body, link, dkey: notify.add_notice("", kind, title, body, link, dkey, []))

# 0.9.0 the Diary: three weeks of plays up to today, with themes, a pile of episodes, a night, the same film twice and quiet days
from contextlib import closing  # noqa: E402
from datetime import datetime  # noqa: E402
from reviewarr.tautulli import hdb  # noqa: E402


def _diary():
    for k, g in (("500", ["War", "Drama"]), ("501", ["War", "History"]), ("502", ["Horror"]), ("503", ["Western"]), ("504", ["Comedy"]), ("505", ["Science Fiction"]),
                 ("506", ["Crime", "Thriller"]), ("507", ["Romance", "Drama"]), ("508", ["Fantasy"]), ("509", ["Documentary"]), ("510", ["Music"])):
        items[k]["genres"] = g
    back = {0: [("503", 21)], 1: [("507", 15), ("507", 21)], 2: [("7101", 20), ("7102", 21), ("7103", 22)], 3: [("505", 0), ("512", 21)], 5: [("500", 15), ("501", 21)],
            6: [("502", 1)], 7: [("504", 11), ("505", 14), ("506", 16), ("508", 19), ("510", 21), ("7201", 22), ("7202", 22), ("7203", 23)], 8: [("509", 18)], 9: [("505", 21)],
            10: [("505", 21)], 11: [("505", 20)], 19: [("101", 21)], 20: [("%d" % (7300 + e), 12 + e) for e in range(1, 9)], 21: [("506", 21)]}
    n = 0
    with closing(hdb()) as c:
        for days, plays in back.items():
            for key, hour in plays:
                at = datetime.combine(date.today() - timedelta(days=days), datetime.min.time()).replace(hour=hour, minute=(n * 7) % 50)
                if at > datetime.now():
                    at = datetime.now().replace(hour=0, minute=1)
                i, n = items[key], n + 1
                ep = i["level"] == "episode"
                c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, grand_key, title, show_title, started, watched, duration, dup, source) VALUES (?, 'plex:1', ?, ?, ?, ?, ?, ?, 1, ?, 0, 'builtin')",
                          (n, "episode" if ep else "movie", key, i["show_key"] if ep else "", i["title"], i["show_title"], int(at.astimezone().timestamp()), 3000 if ep else 6900))
        c.commit()


_diary()


def _recap():
    """0.9.1 the year in review: a play every few days since the start of last year, reviews, a show left halfway, a movie paused."""
    import random
    from reviewarr import recap
    recap.this_year = lambda today=None: date.today().year   # in the demo it is always the end of the year
    r, n = random.Random(91), 5000
    movies = [str(500 + x) for x in range(len(extra))] + ["101", "102", "103", "105"]
    cast = ["Rebecca Ferguson", "Ryan Gosling", "Jake Gyllenhaal", "Emma Stone", "Florence Pugh"]
    for x, k in enumerate(movies):
        items[k].update(minutes=95 + x * 5, actors=[cast[x % 5], cast[(x * 3 + 1) % 5]], directors=["Denis Villeneuve"] if x % 5 == 0 else ["Director %d" % x])
        if x % 3 == 0 or 16 < x < 18:
            items[k]["genres"] = ["Crime", "Thriller"]
    items["650"] = fakelib._base("650", "show", "Half a Story", year=2024, imdb="tt6500000", section="TV Shows", genres=["Crime", "Drama"], anime=False, eps_total=10, eps_seen=0, summary="Left halfway.")
    items["6501"] = fakelib._base("6501", "season", "Season 1", section="TV Shows", show_key="650", season=1, show_title="Half a Story", eps_total=10, eps_seen=0)
    for e in range(1, 11):
        items["66%02d" % e] = fakelib._base("66%02d" % e, "episode", "Episode %d" % e, section="TV Shows", show_key="650", season_key="6501", season=1, episode=e, show_title="Half a Story", released="2024-02-%02d" % e)
    library.finalize(items)
    today, rows = date.today(), []
    for y in (today.year - 1, today.year):
        d = date(y, 1, 1)
        while d < min(date(y, 12, 28), today - timedelta(days=30)):
            rows.append((r.choice(movies if y == today.year else movies[:14]), "", d, r.choice((14, 18, 20, 21, 22, 22, 23, 23)), 1, 100))
            d += timedelta(days=r.choice((1, 2, 3, 4, 5, 9)))
    rows += [("66%02d" % e, "650", date(today.year, 3, 15), 12 + e, 1, 100) for e in range(1, 9)] + [("516", "", date(today.year, 5, 5), 21, 0, 42)]
    with closing(hdb()) as c:
        for key, show, d, hour, watched, pct in rows:
            n += 1
            at = datetime.combine(d, datetime.min.time()).replace(hour=hour, minute=n * 7 % 60)
            c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, grand_key, title, show_title, started, watched, percent, duration, dup, source) VALUES (?, 'plex:1', ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'builtin')",
                      (n, "episode" if show else "movie", key, show, items[key]["title"], items[key]["show_title"], int(at.astimezone().timestamp()), watched, pct, 2600 if show else (items[key].get("minutes") or 100) * 60 * pct // 100))
        c.commit()
    said = ["I came out of it with sand in my shoes and no wish to go home.", "Nobody has ever made a lift look so frightening.", "A cat, some water, and I had to pause it twice.",
            "It takes its time and earns every minute of it.", "Two hours that felt like a very patient evening."]
    with db() as c:
        for x, k in enumerate(movies[:14]):
            i = items[k]
            at = "%d-%02d-14T20:00:00+00:00" % (today.year, 1 + x % 11)
            c.execute("INSERT OR IGNORE INTO reviews (owner, ref, level, label, imdb, plex_key, title, body, rating, created, updated, genres) VALUES ('',?,?,?,?,?,?,?,?,?,?,?)",
                      (i["ref"], "movie", i["label"], i["imdb"], k, "Title of the review %d" % x, said[x % 5] + " The patience of it stayed with me for days. " * (1 + x), (10, 9, 8, 3.5, 7, 6)[x % 6], at, at, "|".join(i["genres"])))
        c.commit()


_recap()

if __name__ == "__main__":
    appmod.app.run(host="127.0.0.1", port=int(os.environ.get("PORT") or 8099), debug=False, threaded=True)   # PORT: a second demo next to one already running
