"""Stats › About you, the curiosities added in 0.9.9: directors, actors, countries, shows on hold, the words you wrote...
Each function returns [(group, icon, title, text)], only what the data can tell; group is the index in stats.GROUPS. The
text fits one line of a card. from_plays: the plays chosen on the page; from_reviews: the reader's reviews; own: what the
reader keeps (notes, tags, Diary, comments received), always read by owner."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from .db import db

WHEN, HOW, WHAT, REVIEW = range(4)
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _top(counter, least):
    """The first of the most frequent, by name when they are level (the same after a restart); None under `least`."""
    if not counter:
        return None
    name, n = min(counter.items(), key=lambda kv: (-kv[1], str(kv[0])))
    return (name, n) if n >= least else None


def from_plays(plays, items):
    """A play can be of a title that is in the library no more: items does not have it."""
    from .library import genres_of, status_of
    out, today = [], date.today()
    title = lambda k: (items.get(k) or {}).get("title") or ""  # noqa: E731
    seq = sorted(plays, key=lambda p: p["dt"])
    # ---- when you watch
    first_film = {}
    for p in seq:
        if p["kind"] == "movie":
            first_film.setdefault(p["dt"].year, p)
    new_year = [p for p in first_film.values() if (p["dt"].month, p["dt"].day) == (1, 1)]
    if new_year:
        out.append((WHEN, "🎆", "New Year's film", "%s, the first of %d" % (new_year[-1]["label"], new_year[-1]["dt"].year)))
    then = [p for p in seq if (p["dt"].year, p["dt"].month, p["dt"].day) == (today.year - 1, today.month, today.day)]
    if then:
        out.append((WHEN, "🔙", "A year ago today", "you watched %s" % then[-1]["label"]))
    horror = defaultdict(set)
    for p in seq:
        if p["kind"] == "movie" and p["dt"].month == 10 and p["top"] in items and "Horror" in (genres_of(items[p["top"]]) or []):
            horror[p["dt"].year].add(p["top"])
    spooky = [y for y, v in horror.items() if len(v) >= 2]
    if spooky:
        out.append((WHEN, "🎃", "%d horror films" % len(horror[max(spooky)]), "in October %d, your Halloween mood" % max(spooky)))
    months = Counter((p["dt"].year, p["dt"].month) for p in seq)
    if len(months) >= 3:
        (y, m), n = min(months.items(), key=lambda kv: (-kv[1], kv[0]))
        if n >= 10:
            out.append((WHEN, "📈", date(y, m, 1).strftime("%B %Y"), "your busiest month ever, %d plays" % n))
    if len(seq) >= 50:
        week = Counter(p["dt"].weekday() for p in seq)
        out.append((WHEN, "🥱", "Quiet %ss" % DAYS[min(range(7), key=lambda d: (week[d], d))], "the day you watch least"))
    # ---- how you watch: how far each show is, counted on the episodes of these plays
    there = defaultdict(set)
    for i in items.values():
        if i["level"] == "episode" and i.get("season") and i.get("show_key"):
            there[i["show_key"]].add(i["key"])
    seen, last = defaultdict(set), {}
    for p in seq:
        if p["kind"] == "show":
            seen[p["top"]].add(p["ep"])
            last[p["top"]] = p["dt"]
    open_shows = {k: len(there[k] - seen[k]) for k in seen
                  if k in items and there.get(k) and len(seen[k] & there[k]) >= 2 and there[k] - seen[k] and status_of(items[k]) != "watched"}
    still = [k for k in open_shows if last[k].date() < today - timedelta(days=90)]
    if len(still) >= 2:
        out.append((HOW, "⏸️", "%d shows on hold" % len(still), "started, and still for three months"))
    near = [(left, title(k)) for k, left in open_shows.items() if left <= 3 and len(seen[k] & there[k]) >= 5]
    if near:
        left, name = min(near)
        out.append((HOW, "🏁", "Almost there", "%s, %d episode%s left" % (name, left, "" if left == 1 else "s")))
    films = {}
    for p in seq:
        if p["kind"] == "movie":
            films.setdefault(p["top"], p["dt"].date())
    early = 0
    for k, day in films.items():
        try:
            early += 0 <= (day - date.fromisoformat(((items.get(k) or {}).get("released") or "")[:10])).days <= 7
        except ValueError:
            continue
    if early >= 2:
        out.append((HOW, "🍿", "%d in the first week" % early, "films you watched as soon as they came out"))
    # ---- what you watch
    directors, actors, countries = Counter(), Counter(), set()
    for k in {p["top"] for p in seq}:
        i = items.get(k) or {}
        directors.update(set(i.get("directors") or []))
        actors.update(set(i.get("actors") or []))
        countries.update(i.get("countries") or [])
    d, a = _top(directors, 3), _top(actors, 4)
    if d:
        out.append((WHAT, "🎬", d[0], "your most watched director, %d titles" % d[1]))
    if a:
        out.append((WHAT, "🎭", a[0], "the face you see most, %d titles" % a[1]))
    if len(countries) >= 5:
        out.append((WHAT, "🌍", "%d countries" % len(countries), "in what you watched"))
    long = _top(Counter({k: len(v) for k, v in seen.items() if title(k)}), 30)
    if long:
        out.append((WHAT, "🏔️", title(long[0]), "your longest show, %d episodes" % long[1]))
    return out


def from_reviews(reviews, items):
    out = []
    told = [r for r in reviews.values() if (r["body"] or "").strip()]
    words = sum(len(r["body"].split()) for r in told)
    if words >= 5000:
        out.append((REVIEW, "📖", "{:,} words".format(words), "in your reviews, as long as a novel" if words >= 50000 else "in all your reviews"))
    days = set()   # days, not reviews: many brought in together count once
    for r in told:
        try:
            days.add(datetime.fromisoformat(r["created"]).date())
        except (TypeError, ValueError):
            continue
    if len(days) >= 8:
        week = Counter(d.weekday() for d in days)
        out.append((REVIEW, "🗓️", "%s writer" % DAYS[min(range(7), key=lambda d: (-week[d], d))], "the day you review most"))
    by_ref = {i["ref"]: i for i in items.values() if i["level"] in ("movie", "show") and i.get("ref")}
    gems, marks = [], defaultdict(list)
    for r in reviews.values():
        i = by_ref.get(r["ref"])
        if not i or r["rating"] is None:
            continue
        mine, aud = float(r["rating"]), (i.get("aud") or {}).get("imdb")
        if aud and mine >= 8 and mine - float(aud) >= 1.5:
            gems.append((mine - float(aud), i["title"], mine, float(aud)))
        for n in set(i.get("directors") or []):
            marks[n].append(mine)
    if gems:
        _, name, mine, aud = max(gems)
        out.append((REVIEW, "💎", "Hidden gem", "%s: you %g, IMDb %.1f" % (name, mine, aud)))
    best = [(sum(v) / len(v), n) for n, v in marks.items() if len(v) >= 3]
    if best:
        avg, name = min(best, key=lambda x: (-x[0], x[1]))
        out.append((REVIEW, "🎬", name, "the director you rate highest, %.1f" % avg))
    return out


def own(who, waiting):
    """waiting: how many titles are in To review."""
    from . import shared
    out = []
    if waiting >= 10:
        out.append((HOW, "📚", "%d waiting" % waiting, "titles watched and not reviewed yet"))
    with db() as c:
        one = lambda sql, *a: c.execute(sql, a).fetchone()  # noqa: E731
        got = one("SELECT COUNT(*) FROM review_comments k JOIN users u ON u.username = k.owner WHERE k.owner != ? AND k.body != '' AND k.sid IN "
                  "(SELECT sid FROM reviews WHERE owner = ? AND shared = 1 AND sid != '' UNION "
                  "SELECT sid FROM review_older WHERE owner = ? AND shared = 1 AND sid != '')", who, who, who)[0] if shared.on() else 0
        notes = one("SELECT COUNT(*) FROM notes WHERE owner = ?", who)[0]
        pages = one("SELECT COUNT(*) FROM diary_pages WHERE owner = ?", who)[0]
        tag = one("SELECT tag, COUNT(*) AS n FROM tags WHERE owner = ? GROUP BY tag ORDER BY n DESC, tag LIMIT 1", who)
    if got:
        out.append((REVIEW, "💬", "%d comment%s" % (got, "" if got == 1 else "s"), "on the reviews you shared"))
    if notes >= 3:
        out.append((REVIEW, "📝", "%d quick notes" % notes, "kept while you watched"))
    if pages >= 2:
        out.append((REVIEW, "📔", "%d Diary pages" % pages, "arranged by you"))
    if tag and tag[1] >= 3:
        out.append((REVIEW, "🏷️", tag[0], "the tag you use most, %d titles" % tag[1]))
    return out
