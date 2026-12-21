"""News › Overview: lists that change with time, picked from your own library.

- A theme for each day of the week (Monday "Easy comeback", Tuesday "Highly rated, still waiting", …): the titles of a
  theme change every week and do not come back until the whole pool has been shown (at least a month when the pool allows).
- Anniversaries: titles released this week, 5, 10, 20… years ago (round numbers first).
- Something different: every day a new handful from the genres you watch least, without a real theme.
The choice is random but stable: the same for the whole day (or week), whatever page loads it.
"""
import hashlib
import random

from .library import personal, plex_eps_seen, plex_watched, plex_watched_at  # viewing data of the Plex account: admins only
from collections import Counter
from datetime import date, timedelta

N = 12   # titles per list

THEMES = [
    ("Easy comeback", "Monday: short, light titles you have not watched yet, to ease back into the week."),
    ("Highly rated, still waiting", "Tuesday: titles in your library with a high audience rating that you never started."),
    ("Midweek thrills", "Wednesday: thrillers, mysteries, crime and horror waiting for you."),
    ("Throwback Thursday", "Thursday: older titles of your library, from 25 or more years ago."),
    ("Big night", "Friday: long, important movies for when there is time."),
    ("Animation night", "Saturday: animated movies and anime you have not watched yet."),
    ("Worth a rewatch", "Sunday: favourites you rated highly and have not seen for over a year."),
]
LIGHT = {"Comedy", "Animation", "Family", "Romance", "Music", "Musical"}
THRILL = {"Thriller", "Mystery", "Crime", "Horror", "Suspense"}


def _rng(*parts):
    return random.Random(int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:16], 16))  # nosec B311 (not security)


def rotate(pool, key, period):
    """The slice of `pool` for this period: a shuffled order cut in pieces of N, one piece per period, a new order once all
    pieces were shown. Nothing comes back before the whole pool has been shown."""
    pool = sorted(pool, key=lambda i: i["key"])
    if len(pool) <= N:
        return pool
    pieces = (len(pool) + N - 1) // N
    cycle, step = divmod(period, pieces)
    order = pool[:]
    _rng(key, cycle).shuffle(order)
    return order[step * N:(step + 1) * N]


def _tops(lib):
    return [i for i in lib["items"].values() if i["level"] in ("movie", "show")]


def theme_pool(day, items, rv, today):
    from .library import audience, genres_of, status_of
    unwatched = [i for i in items if status_of(i) == "unwatched"]
    g = lambda i: set(genres_of(i))  # noqa: E731
    aud = lambda i: audience(i)[1] or 0  # noqa: E731
    if day == 0:
        return [i for i in unwatched if i["level"] == "movie" and (i.get("minutes") or 999) <= 105 and g(i) & LIGHT]
    if day == 1:
        return [i for i in unwatched if aud(i) >= 7.5]
    if day == 2:
        return [i for i in unwatched if g(i) & THRILL]
    if day == 3:
        old = [i for i in items if i.get("year") and int(i["year"]) <= today.year - 25]
        return [i for i in old if status_of(i) == "unwatched"] or old
    if day == 4:
        return [i for i in unwatched if i["level"] == "movie" and ((i.get("minutes") or 0) >= 140 or aud(i) >= 8)]
    if day == 5:
        return [i for i in unwatched if i.get("anime") or "Animation" in g(i) or "Anime" in g(i)]
    limit = (today - timedelta(days=365)).isoformat()
    fav = [i for i in items if i["ref"] in rv and (rv[i["ref"]]["rating"] or 0) >= 9 and (plex_watched_at(i) or "9999")[:10] < limit]
    return fav or [i for i in items if status_of(i) == "watched" and aud(i) >= 8 and (plex_watched_at(i) or "9999")[:10] < limit]


# --------------------------------------------------------------------------
# Seasonal lists: each shows from a little before its day until the day itself
# --------------------------------------------------------------------------
def _nth(year, month, weekday, n):
    """The nth weekday (0 = Monday) of a month; n = -1 for the last one."""
    if n > 0:
        d = date(year, month, 1)
        return d + timedelta(days=(weekday - d.weekday()) % 7 + 7 * (n - 1))
    d = date(year, month + 1, 1) - timedelta(days=1) if month < 12 else date(year, 12, 31)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _easter(y):
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month = (h + m - 7 * n + 114) // 31
    return date(y, month, (h + m - 7 * n + 114) % 31 + 1)


# (id, title, line, the day, how many days before it shows, how many after, genres, words in title or plot)
SEASONS = [
    ("valentine", "Valentine's Day", "Love stories for the 14th of February.", lambda y: date(y, 2, 14), 13, 0, {"Romance"}, r"\blove\b|valentine"),
    ("easter", "Easter", "For the Easter holidays.", _easter, 7, 1, set(), r"\beaster\b|\bbunny\b|resurrection|\bjesus\b"),
    ("earth", "Earth Day", "The planet on screen, for the 22nd of April.", lambda y: date(y, 4, 22), 4, 0, {"Documentary"}, r"\bplanet\b|\bnature\b|\bocean|\bclimate\b|wildlife"),
    ("starwars", "May the 4th be with you", "Star Wars Day.", lambda y: date(y, 5, 4), 6, 0, set(), r"star wars|\bjedi\b|skywalker|mandalorian|\bandor\b|\bsith\b"),
    ("mother", "Mother's Day", "Mothers on screen, for the second Sunday of May.", lambda y: _nth(y, 5, 6, 2), 7, 0, set(), r"\bmother|\bmom\b|\bmum\b|\bmaternal"),
    ("pride", "Pride Month", "June is Pride Month.", lambda y: date(y, 6, 30), 29, 0, set(), r"\bgay\b|\blesbian|\bqueer\b|transgender|\blgbt"),
    ("father", "Father's Day", "Fathers on screen, for the third Sunday of June.", lambda y: _nth(y, 6, 6, 3), 7, 0, set(), r"\bfather|\bdad\b|\bpaternal"),
    ("summer", "Summer nights", "Beaches, road trips and summer camps.", lambda y: date(y, 8, 31), 71, 0, set(), r"\bsummer\b|\bbeach|\bvacation|road trip|summer camp|\bisland\b"),
    ("school", "Back to school", "Classrooms, campuses and teachers.", lambda y: date(y, 9, 15), 21, 0, set(), r"\bschool\b|\bcollege\b|\bteacher|\bstudents?\b|\bcampus\b"),
    ("halloween", "Halloween", "Horror for the spooky season.", lambda y: date(y, 10, 31), 30, 0, {"Horror"}, r"halloween|\bwitch|\bhaunted|\bghosts?\b|\bzombie|\bvampire"),
    ("thanksgiving", "Thanksgiving", "Family gatherings for the fourth Thursday of November.", lambda y: _nth(y, 11, 3, 4), 10, 0, set(), r"thanksgiving|family reunion"),
    ("christmas", "Christmas", "For the holidays.", lambda y: date(y, 12, 25), 24, 1, set(), r"christmas|\bxmas\b|\bsanta\b|grinch|nativity|north pole|\breindeer|scrooge|\bsnowman\b"),
    ("newyear", "New Year's Eve", "To see the year out.", lambda y: date(y, 12, 31), 4, 1, set(), r"new year"),
]


def seasons_now(today):
    """The seasonal lists to show today (the closest day first)."""
    import re
    out = []
    for sid, title, line, day_fn, before, after, genres, words in SEASONS:
        for y in (today.year - 1, today.year, today.year + 1):
            day = day_fn(y)
            if day - timedelta(days=before) <= today <= day + timedelta(days=after):
                left = (day - today).days
                when = "today" if left == 0 else "tomorrow" if left == 1 else "in %d days" % left if left > 0 else ""
                out.append({"id": sid, "title": title + (" · " + when if when else ""), "sub": line, "day": day,
                            "genres": genres, "rx": re.compile(words, re.I)})
    # Friday the 13th, whenever it comes
    for k in range(0, 3):
        d = today + timedelta(days=k)
        if d.day == 13 and d.weekday() == 4:
            out.append({"id": "friday13", "title": "Friday the 13th" + (" · today" if k == 0 else " · in %d days" % k), "sub": "Bad luck, good scares.",
                        "day": d, "genres": {"Horror"}, "rx": re.compile(r"\bcursed?\b|\bslasher\b|friday the 13th", re.I)})
    out.sort(key=lambda s: s["day"])
    return out


def _season_match(s, i):
    from .library import genres_of
    if s["genres"] & set(genres_of(i)):
        return True
    return bool(s["rx"].search("%s %s" % (i.get("title") or "", i.get("summary") or "")))


def _week(d):
    return (d - date(2024, 1, 1)).days // 7


def daily(who, today=None):
    from .library import audience, genres_of, img_url, lib, reviewed_map, status_of
    today = today or date.today()
    rv = reviewed_map(who)
    items = _tops(lib)
    if not items:
        return []

    def tile(i, note=""):
        src, val, _ = audience(i)
        mine = rv[i["ref"]]["rating"] if i["ref"] in rv else None
        return {"kind": "movie" if i["level"] == "movie" else "tv", "title": i["title"], "year": i.get("year"), "poster": img_url(i),
                # all from your library: no "in library" tag needed
                "link": "#/title/" + i["key"], "have": "", "note": note, "rate": mine if mine is not None else val,
                "rate_src": "me" if mine is not None else (src or ""), "minutes": i.get("minutes")}
    out = []
    # seasonal lists first: they come once a year, a little before the day
    for s in seasons_now(today):
        pool = [i for i in items if _season_match(s, i)]
        pool.sort(key=lambda i: (status_of(i) == "watched", -(audience(i)[1] or 0), i["title"]))
        pick = rotate(pool[:5 * N], "season:" + s["id"], _week(today)) if len(pool) > N else pool
        if pick:
            out.append({"id": "season-" + s["id"], "title": s["title"], "sub": s["sub"], "items": [tile(i) for i in pick], "seasonal": True})
    day = today.weekday()
    title, sub = THEMES[day]
    pick = rotate(theme_pool(day, items, rv, today), "theme%d" % day, _week(today))
    out.append({"id": "theme", "title": "%s · %s" % (today.strftime("%A"), title), "sub": sub, "items": [tile(i) for i in pick]})
    # finish what you started: shows half watched, the most recent first
    prog = sorted((i for i in items if i["level"] == "show" and status_of(i) == "progress"), key=lambda i: plex_watched_at(i), reverse=True)
    if prog:
        out.append({"id": "finish", "title": "Finish what you started", "sub": "Shows you began and left half way, the latest first.",
                    "items": [tile(i, "%d of %d episodes" % (plex_eps_seen(i), i.get("eps_total") or 0)) for i in prog[:N]]})
    # because you loved…: one of your favourites each week, and what is close to it in your library
    seeds = sorted((i for i in items if i["ref"] in rv and (rv[i["ref"]]["rating"] or 0) >= 9), key=lambda i: i["key"]) or \
        sorted((i for i in items if i["ref"] in rv and (rv[i["ref"]]["rating"] or 0) >= 8), key=lambda i: i["key"])
    if seeds:
        seed = seeds[_week(today) % len(seeds)]
        sg, sd, sa = set(genres_of(seed)), set(seed.get("directors") or []), set(seed.get("actors") or [])

        def near(i):
            g = len(sg & set(genres_of(i)))
            d = len(sd & set(i.get("directors") or []))
            a = len(sa & set(i.get("actors") or []))
            return 3 * d + a + 0.6 * g + (audience(i)[1] or 0) / 10 if (d or a or g >= 2) else 0
        cands = sorted(((near(i), i) for i in items if i is not seed and status_of(i) == "unwatched"), key=lambda x: (-x[0], x[1]["title"]))
        cands = [i for s_, i in cands if s_ > 0][:N]
        if cands:
            out.append({"id": "loved", "title": "Because you loved %s" % seed["title"], "sub": "Same director, cast or genres, waiting in your library.",
                        "items": [tile(i) for i in cands]})
    # anniversaries: released this week (Monday to Sunday) some years ago, round numbers first
    # anniversaries: released this week (Monday to Sunday) some years ago, round numbers first
    mon = today - timedelta(days=day)
    week = {(mon + timedelta(days=k)).strftime("%m-%d") for k in range(7)}
    ann = []
    for i in items:
        r = i.get("released") or ""
        if len(r) >= 10 and r[5:10] in week:
            age = today.year - int(r[:4])
            if age >= 5:
                ann.append((0 if age % 5 == 0 else 1, -age, i, age))
    ann.sort(key=lambda x: (x[0], x[1], x[2]["title"]))
    if ann:
        out.append({"id": "anniversaries", "title": "Anniversaries this week", "sub": "Released this week, some years ago.",
                    "items": [tile(i, "%d years ago" % age) for _, _, i, age in ann[:N]]})
    # your blind spot: a genre you have plenty of but rarely watch, its best titles (a different genre each week)
    seen = Counter(g for i in items if status_of(i) == "watched" for g in genres_of(i))
    have = Counter(g for i in items for g in genres_of(i))
    rare = sorted((g for g, n in have.items() if n >= 6 and g not in ("Anime",)), key=lambda g: (seen[g] / have[g], g))[:3]
    if rare:
        g = rare[_week(today) % len(rare)]
        best = sorted((i for i in items if g in genres_of(i) and status_of(i) == "unwatched" and (audience(i)[1] or 0) >= 7),
                      key=lambda i: (-(audience(i)[1] or 0), i["title"]))[:N]
        if best:
            out.append({"id": "blind", "title": "Your blind spot: %s" % g, "sub": "The best %s titles in your library: a genre you rarely watch." % g.lower(),
                        "items": [tile(i) for i in best]})
    # something different: the genres you watch least, a new handful every day
    unw = [i for i in items if status_of(i) == "unwatched" and genres_of(i)]
    score = lambda i: sum(1 / (1 + seen[g]) for g in genres_of(i)) / len(genres_of(i))  # noqa: E731
    pool = sorted(unw, key=lambda i: (-score(i), i["key"]))[:max(5 * N, 1)]
    out.append({"id": "different", "title": "Something different", "sub": "Off your usual path: a new handful every day.",
                "items": [tile(i) for i in rotate(pool, "different", (today - date(2024, 1, 1)).days)]})
    return [s for s in out if s["items"]]
