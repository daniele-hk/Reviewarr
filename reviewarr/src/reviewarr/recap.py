"""0.9.1 The year in review: one user's year told in a dozen pages, from what they
watched and wrote.

- A user only ever gets their own year: everything comes from the Diary's Book (diary.py), built for one person.
- It opens on 24 December and stays on Home until 7 January; then it is read from the Diary, with the years before.
  Admins may open the current year earlier (a preview).
- It is computed when it is opened, as things stood at the end of that year: nothing that came later counts.
- A page without enough data is None, and the browser skips it.
- The whole house (admins only) counts everybody together and names nobody."""
import json
import re
import time
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta

from . import diary
from .db import db, get_prefs, has_words
from .library import audience, genres_of, img_url, lib, plex_watched, plex_watched_at
from .recapwords import COMMON
from .util import safe_error, text

OPENS, CLOSES = (12, 24), (1, 7)
MIN_THINGS = 5           # titles watched or reviews written: less than this is not a year to tell
MAX_OUTSIDE = 10         # reviewed titles outside the library looked up for one recap
MIN_BEFORE = 10          # titles of the year before, to compare with it
WORKED, TOLD = 4, 3      # a Diary page made by hand: pieces arranged (an own picture or words count 3), and pieces with something to show
FORGOTTEN = 60           # days without a play: left halfway
MONTHS = diary.MONTHS
ROLE = {"war": "of War", "western": "of the Wild West", "horror": "of Horror", "music": "of Music", "scifi": "of Deep Space", "anime": "of Anime", "noir": "of Crime",
        "fantasy": "of Fantasy", "romance": "of Romance", "nature": "of True Stories", "comedy": "of Comedy", "adventure": "of Adventure", "tears": "of Drama"}
AUDIENCE = {"imdb": "IMDb audience", "tmdb": "TMDB audience", "tvdb": "TVDB audience", "mal": "MyAnimeList", "rt": "Rotten Tomatoes audience"}
# 0.9.1: the movie of the year is named after the genre watched most, not after its family of themes (a thriller is no crime)
OF_GENRE = {"Action": "of Action", "Action & Adventure": "of Action", "Action/Adventure": "of Action", "Thriller": "of Thrillers", "Suspense": "of Suspense",
            "Mystery": "of Mystery", "Crime": "of Crime", "Film-Noir": "of Film Noir", "History": "of History", "Animation": "of Animation", "Family": "of Family Nights",
            "Musical": "of Musicals"}
# 0.9.2: the place drawn on its poster (recapposter.js) when the theme alone does not tell it
SCENE = {"Action": "action", "Action & Adventure": "action", "Action/Adventure": "action", "Thriller": "thriller", "Suspense": "thriller", "Mystery": "mystery",
         "Crime": "crime", "Film-Noir": "crime", "History": "history", "Animation": "family", "Family": "family", "Kids": "family", "Drama": "drama"}
WHO = {"Night Owl": "owl", "Marathon Runner": "runner", "Early Bird": "bird", "Weekend Warrior": "warrior", "Evening Regular": "regular", "Wanderer": "wanderer"}
ROUND = sorted({int(m * 10 ** e) for e in range(1, 7) for m in (1, 1.5, 2, 2.5, 3, 4, 5, 7.5)})   # the round numbers
SITES = {"imdb": ("IMDb", 10), "tmdb": ("TMDB", 100), "lb": ("Letterboxd", 5), "meta": ("Metacritic", 100), "rt": ("RT critics", 100),
         "popcorn": ("RT audience", 100), "mal": ("MyAnimeList", 10), "trakt": ("Trakt", 100)}   # the scores beside yours, and out of how much
PLACE = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")


def this_year(today=None):
    """The year on Home today (24 December to 7 January), or None."""
    t = today or date.today()
    return t.year if (t.month, t.day) >= OPENS else t.year - 1 if (t.month, t.day) <= CLOSES else None


def opened(year, today=None):
    t = today or date.today()
    return year < t.year or this_year(t) == year


def years(book, admin=False):
    """The years there is something to tell about, the newest first."""
    tops, revs = defaultdict(set), Counter()
    for p in book.plays:
        tops[p["day"].year].add(p["top"])
    for r in book.all_reviews:
        revs[r["day"].year] += 1
    return [y for y in sorted(set(tops) | set(revs), reverse=True)
            if y <= book.today.year and (len(tops[y]) >= MIN_THINGS or revs[y] >= MIN_THINGS) and (admin or opened(y, book.today))]


def _n(n, word):
    return "%s %s%s" % (format(n, ","), word, "" if n == 1 else "s")


def _day(d):
    return "%d %s" % (d.day, MONTHS[d.month - 1])


def _naive(p):
    return p["dt"].replace(tzinfo=None)


def _clock(minutes):
    return "%d:%02d" % divmod(minutes, 60)


class Year:
    """The pages of one year of one user."""

    def __init__(self, book, year):
        self.b, self.year = book, year
        self.first, self.last = date(year, 1, 1), min(date(year, 12, 31), book.today)
        self.plays = [p for p in book.plays if self.first <= p["day"] <= self.last]
        self.timed = [p for p in self.plays if not p.get("dateonly")] if book.source == "tautulli" else []
        self.reviews = [r for r in book.all_reviews if self.first <= r["day"] <= self.last]
        self.tops = self._group(self.plays)
        self.secs = {k: sum(p["secs"] for p in v) for k, v in self.tops.items()}
        self.scores = self._scores()
        self._eps = None

    @staticmethod
    def _group(plays):
        out = defaultdict(list)
        for p in plays:
            out[p["top"]].append(p)
        return out

    def thing(self, key, label=""):
        """What the page needs to show a title."""
        i = self.b.item(key) or {}
        return {"key": i.get("key") or "", "title": i.get("title") or label, "img": img_url(i) if i else ""}

    def of(self, key):
        return self.thing(key, self.tops[key][0]["label"])

    def _scores(self):
        """{movie or show: {score, item, review}} of the reviews written this year: the review of the whole show wins,
        else the average of its seasons. An episode alone does not make a show the best of the year."""
        whole, parts, ask = {}, defaultdict(list), MAX_OUTSIDE
        rated = [r for r in self.reviews if r["rating"] is not None]
        found = {}
        for r in sorted(rated, key=lambda r: -abs(float(r["rating"]) - 7)):   # the ones that can win something come first
            i = self.b.reviewed(r, False)
            if i is None and ask > 0:   # a title that is not in the library: TMDB tells it, for a few only
                i, ask = self.b.reviewed(r), ask - 1
            found[id(r)] = i
        for r in sorted(rated, key=lambda r: r["created"] or ""):
            i = found[id(r)]
            if not i or i["level"] == "episode":
                continue
            if i["level"] == "season":
                parts[i.get("show_key") or i["key"]].append((float(r["rating"]), r))
            else:
                whole[i["key"]] = (float(r["rating"]), r)
        out = {}
        for k in set(whole) | set(parts):
            i = self.b.item(k)
            if i:
                v = whole.get(k) or (sum(s for s, _r in parts[k]) / len(parts[k]), parts[k][-1][1])
                out[k] = {"score": round(v[0], 1), "item": i, "review": v[1]}
        return out

    # ---------------------------------------------------------------- how much
    def numbers(self, plays, reviews):
        g = self._group(plays)
        return {"hours": round(sum(p["secs"] for p in plays) / 3600), "movies": sum(v[0]["kind"] == "movie" for v in g.values()),
                "shows": sum(v[0]["kind"] != "movie" for v in g.values()), "episodes": len({p["ep"] for p in plays if p["kind"] == "show"}), "reviews": sum(has_words(r) for r in reviews)}

    def before(self):
        """The plays of the year before, when it was followed from its start and holds enough to compare with."""
        plays = [p for p in self.b.plays if p["day"].year == self.year - 1]
        if len({p["top"] for p in plays}) < MIN_BEFORE or self.b.plays[0]["day"] > date(self.year - 1, 4, 1):
            return []
        return plays

    def opening(self):
        n, old = self.numbers(self.plays, self.reviews), self.before()
        n["before"] = round(sum(p["secs"] for p in old) / 3600) if old else 0
        mins = round(sum(p["secs"] for p in self.plays) / 60 / ((self.last - self.first).days + 1))   # a day, on average, the days without anything included
        n["daily"] = "%dh %02dm" % divmod(mins, 60) if mins >= 60 else "%d min" % mins if mins else ""
        views = Counter(p["kind"] for p in self.plays if not p.get("part"))
        n["mix"] = round(100 * views["movie"] / sum(views.values())) if views["movie"] and views["show"] else None   # movies in a hundred plays
        return n

    def top(self):
        """The title that took the most time, with three others to guess among."""
        if len(self.tops) < 2:
            return None
        count = {k: len({p["ep"] for p in v}) if v[0]["kind"] == "show" else sum(not p.get("part") for p in v) for k, v in self.tops.items()}
        order = sorted(self.tops, key=lambda k: (-self.secs[k], -count[k], k))
        k = order[0]
        line = _n(count[k], "episode" if self.tops[k][0]["kind"] == "show" else "time")
        if self.secs[k] >= 5400:
            line += " and %s" % _n(round(self.secs[k] / 3600), "hour")
        a, z = self.tops[k][0]["day"], self.tops[k][-1]["day"]
        line += ", on %s." % _day(a) if a == z else ", from %s to %s." % (_day(a), _day(z))
        picks = [dict(self.of(x), place=PLACE[n]) for n, x in enumerate(order[:4])]
        return dict(self.of(k), line=line, picks=sorted(picks, key=lambda x: x["title"].lower()) if len(picks) == 4 else [])

    def months(self):
        """How each month began: its first play, so a month that began never changes."""
        out = []
        for m in range(1, 13):
            p = next((p for p in self.plays if p["day"].month == m and not p.get("part")), None)
            if p is None:
                out.append(None)
                continue
            i = self.b.item(p["ep"]) or {}
            what = "Movie" if p["kind"] == "movie" else "S%s E%s" % (i.get("season") or 0, i["episode"]) if i.get("episode") is not None else "Show"
            out.append(dict(self.of(p["top"]), day=p["day"].day, what=what))
        return out if sum(x is not None for x in out) >= 2 else None

    # ---------------------------------------------------------------- the records
    def latest(self):
        """(minutes after 18:00, when, play) of the latest ending between midnight and six."""
        late = []
        for p in self.timed:
            start = _naive(p)
            end = start + timedelta(seconds=p["secs"] or 0)
            if end.hour < 6 and (start.hour >= 18 or start.hour < 5) and end - start < timedelta(hours=12):
                late.append(((end.hour + 6) * 60 + end.minute, end, p))
        return max(late, key=lambda x: x[0]) if late else None

    def marathon(self):
        """(episodes, day, show) of the most episodes of one show in a day."""
        c = Counter((d, top) for d, top, _ep in {(p["day"], p["top"], p["ep"]) for p in self.plays if p["kind"] == "show"})
        if not c:
            return None
        (d, k), n = max(c.items(), key=lambda x: (x[1], -x[0][0].toordinal(), x[0][1]))
        return (n, d, k) if n >= 3 else None

    def gaps(self):
        """(days without anything, the day before, the day after), the longest first."""
        days = sorted({p["day"] for p in self.plays})
        return sorted((((b - a).days - 1, a, b) for a, b in zip(days, days[1:])), key=lambda x: -x[0])

    def streak(self):
        """(days, first, last) of the longest run of days with something on."""
        best, run, prev = (0, None, None), 0, None
        for d in sorted({p["day"] for p in self.plays}):
            run = run + 1 if prev and (d - prev).days == 1 else 1
            prev = d
            if run > best[0]:
                best = (run, d - timedelta(days=run - 1), d)
        return best

    def records(self):
        out, m, late, gaps, run = [], self.marathon(), self.latest(), self.gaps(), self.streak()
        if m:
            out.append([str(m[0]), "episodes", "The longest marathon", "%s, %s %s" % (self.of(m[2])["title"], m[1].strftime("%A"), _day(m[1]))])
        if run[0] >= 3:
            out.append([str(run[0]), "days", "The longest streak", "%s to %s, with something on screen every day" % (_day(run[1]), _day(run[2]))])
        if late:
            out.append([_clock(late[1].hour * 60 + late[1].minute), "at night", "The latest ending", "%s, on a %s" % (self.of(late[2]["top"])["title"], late[2]["day"].strftime("%A"))])
        if gaps and gaps[0][0] >= 4:
            n, a, z = gaps[0]
            out.append([str(n), "days", "The longest silence", "From %s to %s. We hope it was the sea" % (_day(a + timedelta(days=1)), _day(z - timedelta(days=1)))])
        films = [(int((self.b.item(k) or {}).get("minutes") or 0), k) for k, v in self.tops.items() if v[0]["kind"] == "movie"]
        if films and max(films)[0] >= 120:
            n, k = max(films)
            out.append([_clock(n), "hours", "The longest movie", self.of(k)["title"]])
        per = Counter(p["day"] for p in self.plays if not p.get("part"))
        if per and len(out) < 4:
            d, n = max(per.items(), key=lambda x: (x[1], -x[0].toordinal()))
            if n >= 3:
                out.append([str(n), "plays", "The busiest day", "%s %s" % (d.strftime("%A"), _day(d))])
        return out[:4] if len(out) >= 2 else None

    # ---------------------------------------------------------------- round numbers
    def crossed(self, steps, least):
        """The biggest round number (from least up) passed this year: (number, day, what it was). steps: [(day, amount, what)]
        in order of time."""
        best, total = None, 0
        for day, amount, what in steps:
            was, total = total, total + (amount or 0)
            if self.first <= day <= self.last:
                best = next(((n, day, what) for n in reversed(ROUND) if n >= least and was < n <= total), None) or best
        return best

    def round(self):
        """The round numbers of the year, each with the title that was on: ever (in the history Reviewarr knows) and this year."""
        ever = [p for p in self.b.plays if p["day"] <= self.last and not p.get("part")]

        def firsts(plays, kind, by):
            seen = set()
            return [(p["day"], 1, p) for p in plays if p["kind"] == kind and not (p[by] in seen or seen.add(p[by]))]
        mine = [p for p in self.plays if not p.get("part")]
        days = {}
        for p in self.plays:
            days.setdefault(p["day"], p)
        told = sorted((r for r in self.b.all_reviews if r["day"] <= self.last and has_words(r)), key=lambda r: r["created"] or "")
        shows = defaultdict(list)
        for p in ever:
            if p["kind"] == "show":
                shows[p["top"]].append(p)
        of_show = [(x, k) for k, v in shows.items() for x in [self.crossed(firsts(v, "show", "ep"), 50)] if x]
        found = [("movie ever", self.crossed(firsts(ever, "movie", "top"), 50)), ("episode ever", self.crossed(firsts(ever, "show", "ep"), 100)),
                 ("hour of the year", self.crossed([(p["day"], p["secs"] / 3600, p) for p in self.plays], 50)),
                 ("movie of the year", self.crossed(firsts(mine, "movie", "top"), 25)), ("episode of the year", self.crossed(firsts(mine, "show", "ep"), 50)),
                 ("review ever", self.crossed([(r["day"], 1, r) for r in told], 10)), ("show ever started", self.crossed(firsts(ever, "show", "top"), 10)),
                 ("day of watching", self.crossed([(d, 1, p) for d, p in sorted(days.items())], 50)),
                 ("word in your reviews", self.crossed([(r["day"], len((r["body"] or "").split()), r) for r in told], 1000))]
        if of_show:
            found.insert(6, ("episode of one show", max(of_show, key=lambda v: (v[0][0], v[0][1], v[1]))[0]))
        out = []
        for what, x in found:
            if not x or (what.endswith("of the year") and any((o["n"], o["day"], o["what"]) == (x[0], _day(x[1]), what.replace("of the year", "ever")) for o in out)):
                continue   # with a history as long as the year, "ever" already said it
            t, ep = x[2], {}
            if "top" not in t:   # a review
                i = self.b.reviewed(t, False)
                t = self.thing(i.get("show_key") or i["key"], self.name(t)) if i else {"key": "", "title": self.name(t), "img": ""}
            else:
                ep = (self.b.item(t["ep"]) or {}) if t["kind"] == "show" and what != "show ever started" else {}
                t = dict(self.thing(t["top"]), title=self.name_of(t["top"]))
            at = "S%s E%s" % (ep.get("season") or 0, ep["episode"]) if ep.get("episode") is not None else ""
            out.append(dict(t, n=x[0], what=what, day=_day(x[1]), ep=at, ep_title=ep.get("title") or "" if at else ""))
        return out if len(out) >= 3 else None

    def name_of(self, key):
        """A title's name, from the library or as the history calls it."""
        return (self.b.item(key) or {}).get("title") or next((p["label"] for p in self.b.plays if p["top"] == key), "") or ""

    # ---------------------------------------------------------------- the taste
    def kinds(self, key):
        """The genres of a title; none for one that nobody knows any more (gone from the servers, still in the history)."""
        i = self.b.item(key)
        return set(genres_of(i) or []) if i else set()

    def genres(self, tops):
        c = Counter()
        for k in tops:
            c.update(self.kinds(k))
        return c

    def ranked(self, tops):
        """[(genre, titles)], the most watched first; with the same number of titles the one with more hours (0.9.1: every
        page asks here, so two genres with as many titles are never told in two orders)."""
        secs = self.spent(tops)
        return sorted(self.genres(tops).items(), key=lambda x: (-x[1], -secs[x[0]], x[0]))

    def spent(self, tops):
        """{genre: seconds} of these titles."""
        secs = Counter()
        for k, v in tops.items():
            for g in self.kinds(k):
                secs[g] += sum(p["secs"] for p in v)
        return secs

    def episodes(self, show):
        """The episodes of a show in the library, in order, without the specials."""
        if self._eps is None:
            self._eps = defaultdict(list)
            for i in lib["items"].values():
                if i["level"] == "episode" and i.get("season") and i.get("episode") is not None:
                    self._eps[i.get("show_key")].append(i)
            for v in self._eps.values():
                v.sort(key=lambda i: (i["season"], i["episode"]))
        return self._eps.get(show) or []

    def finished(self, plays):
        """The shows whose last episode out by the end of that year was watched in these plays."""
        seen, out = {p["ep"] for p in plays if p["kind"] == "show"}, set()
        for k in {p["top"] for p in plays if p["kind"] == "show"}:
            eps = [e for e in self.episodes(k) if (e.get("released") or "")[:10] <= "%d-12-31" % plays[-1]["day"].year]
            if eps and eps[-1]["key"] in seen:
                out.add(k)
        return out

    def film(self):
        """If the year were a movie: who you are when you watch, and the genre you watch."""
        if len(self.tops) < MIN_THINGS:
            return None
        hours = [_naive(p).hour for p in self.timed]

        def share(f):
            return round(100 * sum(map(f, hours)) / len(hours)) if hours else 0
        late, early, eve = share(lambda h: h >= 22 or h < 5), share(lambda h: 5 <= h < 12), share(lambda h: 18 <= h < 22)
        weekend, m = round(100 * sum(p["day"].weekday() >= 5 for p in self.plays) / len(self.plays)), self.marathon()
        if late >= 30:
            who, fact = "Night Owl", ["%d%%" % late, "of what you watched started after 22:00"]
        elif m and m[0] >= 8:
            who, fact = "Marathon Runner", ["%d episodes" % m[0], "in one day, and still standing"]
        elif early >= 20:
            who, fact = "Early Bird", ["%d%%" % early, "of what you watched started before noon"]
        elif weekend >= 50:
            who, fact = "Weekend Warrior", ["%d%%" % weekend, "of your plays were on a Saturday or a Sunday"]
        elif eve >= 50:
            who, fact = "Evening Regular", ["%d%%" % eve, "of what you watched started between 18:00 and 22:00"]
        else:
            who, fact = "Wanderer", [_n(len({p["day"] for p in self.plays}), "day"), "with something on, at any hour"]
        facts, g = [fact], self.ranked(self.tops)
        name = g[0][0] if g else ""
        anime = sum(bool((self.b.item(k) or {}).get("anime")) for k in self.tops) * 2 > len(self.tops)
        theme = "anime" if anime else next((t for t, names in diary.THEMES if name in names), "")
        role = ROLE["anime"] if anime else OF_GENRE.get(name) or ROLE.get(theme) or ("of " + name if name else "")
        if g:
            facts.append([name, "was your first genre, with %s" % _n(g[0][1], "title")])
        shows, done = sum(v[0]["kind"] == "show" for v in self.tops.values()), len(self.finished(self.plays))
        if shows >= 3 and done:
            facts.append(["%d of the %d" % (done, shows), "shows you watched, you watched to the end"])
        stars = [self.of(k)["title"] for k in sorted(self.tops, key=lambda k: (name not in self.kinds(k), -self.secs[k], k))[:4]]
        place = "anime" if anime else SCENE.get(name) or (theme if theme not in ("", "noir", "tears") else "drama")
        return {"name": ("The %s %s" % (who, role)).strip(), "who": WHO[who], "place": place, "bib": m[0] if m else 0, "theme": theme, "facts": facts, "stars": stars}

    def compare(self):
        """This year beside the one before: the first genres with the places each won or lost, and four numbers."""
        old = self.before()
        if not old or len(self.tops) < MIN_BEFORE:
            return None

        before, now_ = {g: n for n, (g, _c) in enumerate(self.ranked(self._group(old)))}, self.ranked(self.tops)[:6]
        if sum(g in before for g, _c in now_) < 3:
            return None
        secs = self.spent(self.tops)
        genres = [{"name": g, "n": c, "hours": round(secs[g] / 3600), "move": before[g] - n if g in before else None} for n, (g, c) in enumerate(now_)]   # None: not there the year before
        big = max((x for x in genres if x["move"] is not None), key=lambda x: (abs(x["move"]), x["move"], x["n"]))
        was, is_ = self.numbers(old, []), self.numbers(self.plays, [])
        rows = [["Movies", format(was["movies"], ","), format(is_["movies"], ",")]]
        r0 = [float(r["rating"]) for r in self.b.all_reviews if r["day"].year == self.year - 1 and r["rating"] is not None]
        r1 = [float(r["rating"]) for r in self.reviews if r["rating"] is not None]
        if len(r0) >= 5 and len(r1) >= 5:
            x, y = round(sum(r0) / len(r0), 1), round(sum(r1) / len(r1), 1)
            rows.append(["Your average rating" + (", stricter" if y < x else ", kinder" if y > x else ""), "%g" % x, "%g" % y])
        told = [p for p in old if not p.get("dateonly")] if self.b.source == "tautulli" else []
        if len(told) >= 20 and len(self.timed) >= 20:
            rows.append(["You usually press play at", _usual(told), _usual(self.timed)])
        f0, f1 = len(self.finished(old)), len(self.finished(self.plays))
        if f0 or f1:
            rows.append(["Shows watched to the end", str(f0), str(f1)])
        rows.append(["Episodes", format(was["episodes"], ","), format(is_["episodes"], ",")])
        def place(n):
            return PLACE[n] if n < len(PLACE) else "place %d" % (n + 1)
        at = genres.index(big)
        line = "%s %s from %s to %s." % (big["name"], "climbed" if big["move"] > 0 else "slipped", place(at + big["move"]), place(at)) if big["move"] \
            else "The same order as the year before. You know what you like."
        return {"genres": genres, "moved": bool(big["move"]), "rows": rows[:4], "line": line}

    def face(self):
        """The actor and the director of the most titles."""
        out = {}
        for role in ("actors", "directors"):
            c = defaultdict(list)
            for k in self.tops:
                for name in dict.fromkeys((self.b.item(k) or {}).get(role) or []):
                    c[name].append(k)
            best = max(c, key=lambda n: (len(c[n]), sum(self.secs[k] for k in c[n]), n)) if c else None
            if best and len(c[best]) >= 2:
                out[role] = {"name": best, "n": len(c[best]), "titles": [self.of(k) for k in sorted(c[best], key=lambda k: (-self.secs[k], k))[:5]]}
        return out if out.get("actors") else None

    # ---------------------------------------------------------------- what was written
    def name(self, r):
        return re.sub(r"\s*\(\d{4}\)$", "", (self.b.reviewed(r, False) or {}).get("label") or r["label"] or "")

    def words(self):
        """What was written: how much, a few lines to quote, the word used the most."""
        told = sorted(((len((r["body"] or "").split()), n, r) for n, r in enumerate(self.reviews) if (r["body"] or "").strip()), key=lambda x: x[:2])
        if not told:
            return None
        quotes = []
        for r in sorted((r for _c, _i, r in told), key=lambda r: (-(r["rating"] or 0), r["created"])):
            q = quote(r["body"])
            if q:
                quotes.append({"text": q, "title": self.name(r), "day": _day(r["day"])})
        return {"n": sum(x[0] for x in told), "longest": [self.name(told[-1][2]), told[-1][0]], "shortest": [self.name(told[0][2]), told[0][0]] if len(told) > 1 else None,
                "quotes": quotes[:8], "word": word_of_year([r for _c, _i, r in told])}

    def jury(self):
        """The ratings given this year, and how far from the other sites on the same titles."""
        marks = [min(10, max(1, int(float(r["rating"]) + .5))) for r in self.reviews if r["rating"] is not None]
        if len(marks) < MIN_THINGS:
            return None
        c, real = Counter(marks), [float(r["rating"]) for r in self.reviews if r["rating"] is not None]
        votes = [c[n] for n in range(1, 11)]
        off = defaultdict(list)
        for v in self.scores.values():
            for site, score in self.sites(v["item"]).items():
                off[site].append(v["score"] - score)
        others = sorted(((s, round(sum(d) / len(d), 1)) for s, d in off.items() if len(d) >= MIN_THINGS), key=lambda x: (-len(off[x[0]]), x[0]))[:6]
        line = ""
        if others:
            up, down, near = max(others, key=lambda x: x[1]), min(others, key=lambda x: x[1]), min(others, key=lambda x: abs(x[1]))
            say = (["kinder than %s" % up[0]] if up[1] > 0 else []) + (["stricter than %s" % down[0]] if down[1] < 0 else [])
            line = ", ".join(say) + "." if say else "in tune with everybody."
            line = line[0].upper() + line[1:]
            if len(others) > 2 and near not in (up, down):
                line += " %s is the closest to you." % near[0]
        return {"votes": votes, "per": next(n for n in (1, 2, 5, 10, 20, 25, 50, 100, 250, 1000, 10 ** 6) if max(votes) <= 14 * n),
                "n": len(marks), "avg": round(sum(real) / len(real), 1), "most": max(range(1, 11), key=lambda n: (c[n], n)),
                "others": [[s, d] for s, d in others], "line": line}

    @staticmethod
    def sites(item):
        """{site: its score out of 10} of a title, from what is already saved (no request)."""
        from . import mdblist, omdb
        f = mdblist.filter_data(item)
        omdb.fill(f, item)
        out = {}
        for k, v in (f.get("r") or {}).items():
            if k in SITES and v and isinstance(v[0], (int, float)) and v[0] > 0:
                out[SITES[k][0]] = v[0] * 10 / SITES[k][1]
        aud = item.get("aud") or {}
        for k, name, of in (("imdb", "IMDb", 10), ("tmdb", "TMDB", 10), ("rt", "RT audience", 100)):
            if aud.get(k):
                out.setdefault(name, float(aud[k]) * 10 / of)
        return out

    def against(self):
        """The titles the user rated far above the audience, and far below it."""
        rows = []
        for k, v in self.scores.items():
            src, aud, _t = audience(v["item"])
            if src and aud and abs(v["score"] - aud) >= 1:
                rows.append((v["score"] - aud, k, v["score"], aud))
        up, down = sorted((r for r in rows if r[0] > 0), key=lambda r: (-r[0], r[1]))[:5], sorted((r for r in rows if r[0] < 0), key=lambda r: (r[0], r[1]))[:5]
        if len(up) + len(down) < 2:
            return None
        return {side: [dict(self.thing(k), mine=mine, aud=round(aud, 1)) for _d, k, mine, aud in r] for side, r in (("up", up), ("down", down))}

    def awards(self):
        """The best of each kind, the surprise and the letdown, by the ratings given this year. No title wins twice."""
        rows = []
        for k, v in self.scores.items():
            i = v["item"]
            kind = "anime" if i.get("anime") else "movie" if i["level"] == "movie" else "show"
            rows.append({"k": k, "s": v["score"], "a": audience(i)[1] or 0, "kind": kind, "day": v["review"]["day"]})
        rows.sort(key=lambda x: (-x["s"], -x["a"], x["k"]))
        out, taken = [], set()

        def give(award, kind, x, line):
            taken.add(x["k"])
            out.append(dict(self.thing(x["k"]), award=award, kind=kind, score=x["s"], line=line))
        for kind in ("movie", "show", "anime"):
            x = next((x for x in rows if x["kind"] == kind and x["s"] >= 7), None)
            if x:
                give("Best " + kind, kind, x, "Your %g of %s" % (x["s"], _day(x["day"])))
        good = [x for x in rows if x["k"] not in taken and x["a"] and x["s"] >= 7 and x["s"] - x["a"] >= .5]
        if good:
            x = max(good, key=lambda x: (x["s"] - x["a"], x["k"]))
            give("The surprise", "surprise", x, "You gave it %g, the audience %.1f" % (x["s"], x["a"]))
        bad = [x for x in rows if x["k"] not in taken and x["s"] <= 6]
        if bad:
            x = min(bad, key=lambda x: (x["s"], -x["a"], x["k"]))
            give("The letdown", "letdown", x, "Your %g of %s" % (x["s"], _day(x["day"])))
        return out if len(out) >= 2 else None

    # ---------------------------------------------------------------- to the end, and left halfway
    def ends(self):
        """The shows watched to their last episode this year, beside the things left halfway."""
        done = sorted(self.finished(self.plays), key=lambda k: (-self.secs[k], k)) if self.plays else []
        half = self.halfway() or []
        return {"n": len(done), "done": [self.of(k) for k in done[:24]], "halfway": half} if done or half else None

    def halfway(self):
        """Started, then not touched for FORGOTTEN days, as things stood at the end of the year: shows with episodes
        already out on the day of the last play, and movies stopped in the middle (with a viewing history)."""
        limit, out = self.last - timedelta(days=FORGOTTEN), []
        seen = {p["ep"] for p in self.b.plays if p["day"] <= self.last}
        for k, v in self.tops.items():
            z = v[-1]["day"]
            if v[0]["kind"] != "show" or z > limit:
                continue
            there = [e for e in self.episodes(k) if (e.get("released") or "")[:10] <= z.isoformat()]
            mine = sum(e["key"] in seen or (plex_watched(e) and (plex_watched_at(e) or "")[:10] <= self.last.isoformat()) for e in there)
            left = len(there) - mine
            if not mine or left < 1:
                continue
            e = self.b.item(v[-1]["ep"]) or {}
            at = "%s from the end" % _n(left, "episode") if left <= 3 or not e.get("season") else "Stopped after S%s E%s" % (e["season"], e.get("episode"))
            out.append((mine / len(there), self.paused(k, round(100 * mine / len(there)), "%s, since %s" % (at, _day(z)))))
        for key, pct, d in self.stopped_films(limit):
            i = self.b.item(key)
            if i and not plex_watched(i):
                mins = int((i.get("minutes") or 0) * pct / 100)
                out.append((pct / 100, self.paused(key, pct, "A movie paused at %s, since %s" % (_clock(mins) if mins else "%d%%" % pct, _day(d)))))
        out.sort(key=lambda x: (-x[0], x[1]["title"]))
        return [x for _f, x in out[:4]] or None

    def paused(self, key, pct, line):
        i = self.b.item(key)
        return dict(self.thing(key, self.tops[key][0]["label"] if key in self.tops else ""), back=img_url(i, "backdrop") if i else "", pct=pct, line=line)

    def stopped_films(self, limit):
        """(key, percent, day) of the movies of the year never watched to the end."""
        from .tautulli import hdb, plays_count, user_filter
        if self.b.source != "tautulli" or not plays_count():
            return []
        where, args = user_filter(self.b.uid)
        end = int(datetime.combine(self.last, datetime.max.time()).timestamp())
        sql = ("SELECT rating_key, MAX(percent), MAX(started) FROM plays WHERE media_type = 'movie' AND dup = 0 AND rating_key != '' "
               "AND started <= ?%s GROUP BY rating_key HAVING MAX(watched) = 0" % where)  # nosec B608 (placeholders only)
        with closing(hdb()) as c:
            rows = c.execute(sql, [end, *args]).fetchall()
        days = [(key, int(pct or 0), datetime.fromtimestamp(at).date()) for key, pct, at in rows]
        return [x for x in days if 10 <= x[1] < 85 and self.first <= x[2] <= limit]

    # ---------------------------------------------------------------- three pages of the Diary
    def by_hand(self):
        """The days whose page the user arranged, the most worked on first."""
        out = []
        with db() as c:
            rows = c.execute("SELECT day, data FROM diary_pages WHERE owner = ? AND day >= ? AND day <= ?", (self.b.who, self.first.isoformat(), self.last.isoformat())).fetchall()
        for d, data in rows:
            try:
                page, day = diary.clean_page(json.loads(data)), diary.parse_day(d)
            except ValueError:
                continue
            if page and day and page["hand"] and page["items"]:
                worked = sum(3 if i["k"] in ("own", "text") else i["u"] for i in page["items"])
                told = sum(i["k"] in ("cover", "eps", "review", "own", "text") for i in page["items"])
                if worked >= WORKED and told >= TOLD:   # 0.9.2: a piece moved by chance on an empty day is not a page made by hand
                    out.append((worked, day))
        return [d for _c, d in sorted(out, key=lambda x: (-x[0], x[1]))]

    def pages(self):
        """Three iconic pages, each for a different reason and, if possible, in a different month: one made by hand, one
        that holds a record, one for something rare."""
        hand, record, rare = [("The one you made yours", d) for d in self.by_hand()[:3]], [], []
        per = defaultdict(int)
        for p in self.plays:
            per[p["day"]] += self.b.minutes(p)
        if per:
            record.append(("The fullest day", max(per, key=lambda d: (per[d], -d.toordinal()))))
        late = self.latest()
        if late and late[0] >= 420:   # past one in the morning
            record.append(("The longest night", late[2]["day"]))
        long = [(len((r["body"] or "").split()), -r["day"].toordinal(), r["day"]) for r in self.reviews]
        if long and max(long)[0] >= 100:
            record.append(("The longest review", max(long)[2]))
        tens = sorted(r["day"] for r in self.reviews if r["rating"] is not None and float(r["rating"]) >= 10)
        if tens:
            rare.append(("Your only 10" if len(tens) == 1 else "A 10 out of 10", tens[0]))
        gaps = self.gaps()
        if gaps and gaps[0][0] >= 10:
            rare.append(("Back after %d days" % gaps[0][0], gaps[0][2]))
        for m, d, why in ((12, 25, "Christmas"), (12, 31, "The last night"), (10, 31, "Halloween"), (1, 1, "The first day")):
            if date(self.year, m, d) in self.b.by_day:
                rare.append((why, date(self.year, m, d)))
        rare += [("The end of a show", self.tops[k][-1]["day"]) for k in sorted(self.finished(self.plays), key=lambda k: (-len(self.episodes(k)), k))[:2]]
        out = []
        for other_month in (True, False):
            for g in (hand, record, rare, record, rare, hand):
                x = next((x for x in g if all(x[0] != o[0] and x[1] != o[1] and not (other_month and x[1].month == o[1].month) for o in out)), None)
                if x and len(out) < 3:
                    out.append(x)
        if len(out) < 3:
            return None
        n = len({p["day"] for p in self.plays} | {r["day"] for r in self.reviews})
        return {"days": [{"day": d.isoformat(), "why": w} for w, d in out], "line": "From your Diary: %s with something on them this year." % _n(n, "day")}

    PAGES = ("opening", "top", "months", "records", "round", "awards", "film", "compare", "face", "words", "jury", "against", "ends", "pages")

    def all(self):
        out = {"opening": self.opening()}
        for n in self.PAGES[1:]:
            try:
                out[n] = getattr(self, n)()
            except Exception as e:  # noqa: BLE001  one page that cannot be told is skipped, never the whole year
                from .logs import log
                log("app", "A page of the year in review was left out (%s): %s" % (n, safe_error(e)), "warn", user="", ip="")
                out[n] = None
        g = self.ranked(self.tops)
        return dict(out, genre=g[0] if g else None, titles=len(self.tops))


def _usual(plays):
    """The middle hour of these plays, the day counted from six in the morning, to the nearest ten minutes."""
    m = sorted((_naive(p).hour * 60 + _naive(p).minute - 360) % 1440 for p in plays)
    return _clock((round(m[len(m) // 2] / 10) * 10 + 360) % 1440)


def quote(body):
    """A sentence of a review that stands on its own: the first one of the right length, so not the ending."""
    t = " ".join(re.sub(r"[*_#>`]+", " ", text(body, 6000)).split())
    return next((s for s in re.split(r"(?<=[.!?…])\s+", t)[:12] if 35 <= len(s) <= 130 and s[0].isalnum() and "http" not in s), "")


def word_of_year(reviews):
    """{w, n, line}: the word found in the most reviews (at least three), never a common one nor one of the titles."""
    n, used, marks = Counter(), Counter(), defaultdict(list)
    names = set(re.findall(r"\w+", " ".join(r["label"] or "" for r in reviews).lower()))
    for r in reviews:
        words = [w for w in re.findall(r"[^\W\d_]{5,20}", text(r["body"], 20000).lower()) if w not in COMMON and w not in names]
        n.update(words)
        for w in set(words):
            used[w] += 1
            if r["rating"] is not None:
                marks[w].append(float(r["rating"]))
    w = max(used, key=lambda w: (used[w], n[w], w)) if used else ""
    if not w or used[w] < 3:
        return None
    avg = sum(marks[w]) / len(marks[w]) if marks[w] else 0
    return {"w": w, "n": n[w], "line": "It was almost always a compliment." if avg >= 7.5 else "It was rarely a compliment." if 0 < avg <= 5 else ""}


# ---------------------------------------------------------------- Home and the notification
_teaser = {}   # {user: (until, (year, today), answer)}: Home is opened often, a year changes slowly


def forget(who):
    """Deleted, or a new account with that name."""
    for k in [k for k in _teaser if k.lower() == who.lower()]:
        _teaser.pop(k, None)


def home_box(who):
    """The teaser for Home, or None once the user closed it for that year (0.9.6): the year stays in the Diary."""
    y = this_year()
    return teaser(who) if y and get_prefs(who).get("recap_closed") != y else None


def teaser(who, uid=None):
    """What Home shows between 24 December and 7 January: {year, line}, or None."""
    y = this_year()
    if not y:
        return None
    hit = _teaser.get(who)
    if hit and hit[0] > time.time() and hit[1] == (y, date.today()):
        return hit[2]
    out = None
    try:
        book = diary.Book(who, uid)
        if y in years(book):
            n = Year(book, y)
            x = n.numbers(n.plays, n.reviews)
            out = {"year": y, "line": ", ".join(_n(x[k], k[:-1]) for k in ("hours", "movies", "shows", "reviews") if x[k])}
    except Exception as e:  # noqa: BLE001  Home never fails because of its box
        from .logs import log
        log("app", "The year in review could not be read: %s" % safe_error(e), "warn", user="", ip="")
    if len(_teaser) > 200:
        _teaser.clear()
    _teaser[who] = (time.time() + 600, (y, date.today()), out)
    return out


def tell(who):
    """One notification when the year is ready. Called for each user by the notifications' own loop, inside viewing_as()."""
    from .auth import get_user
    from .notify import event
    y = this_year()
    me = get_user(who) if y and who else None
    if not me:
        return 0
    key = "recap:%d" % y
    with db() as c:
        if c.execute("SELECT 1 FROM notices WHERE owner = ? AND dkey = ?", (who, key)).fetchone():
            return 0
    t = teaser(who, diary.whose(me))
    return int(bool(t and event(who, "recap", "Your %d is ready" % y, "%s. On Home until 7 January, then in the Diary." % t["line"], "#/recap/%d" % y, key)))


# ---------------------------------------------------------------- the whole house (admins)
def house(year):
    """The year of everybody together: totals and the titles seen by the most people. Nobody is named, and a person
    with several accounts counts once."""
    from .auth import users_list
    from .history import ids_of
    from .tautulli import hdb
    person = {x: "u:" + u["username"].lower() for u in users_list() for x in ids_of(u)}
    with closing(hdb()) as c:
        rows = c.execute("SELECT user_id, media_type, rating_key, grand_key, title, show_title, started, COALESCE(real, duration) FROM plays WHERE watched = 1 AND dup = 0 AND started >= ? AND started < ?",
                         (int(datetime(year, 1, 1).timestamp()), int(datetime(year + 1, 1, 1).timestamp()))).fetchall()
        ever = {k for (k,) in c.execute("SELECT DISTINCT CASE WHEN media_type = 'movie' THEN rating_key ELSE grand_key END FROM plays WHERE dup = 0")}
    people, secs, names, days, sort = defaultdict(set), Counter(), {}, Counter(), {}
    items = lib["items"]
    for uid, kind, key, show, title, show_title, started, dur in rows:
        label = title if kind == "movie" else show_title or title
        top = (key if kind == "movie" else show) or ("name:" + label if label else "")
        if top:
            people[top].add(person.get(uid, uid))
            secs[top] += dur or 0
            names[top] = label
            sort[top] = "anime" if (items.get(top) or {}).get("anime") else "movies" if kind == "movie" else "shows"
            days[datetime.fromtimestamp(started).date()] += dur or 0
    charts, hours = [], []   # a chart each for movies, shows and anime, then the totals on a page of their own
    for which, title in (("movies", "Movies"), ("shows", "Shows"), ("anime", "Anime")):
        rows_ = []
        mine = [k for k in people if sort[k] == which]
        for k in sorted(mine, key=lambda k: (-len(people[k]), -secs[k], k))[:5]:
            i = items.get(k)
            rows_.append({"title": i["title"] if i else names[k] or "", "img": img_url(i) if i else "", "people": len(people[k]), "hours": round(secs[k] / 3600)})
        if rows_:
            charts.append({"name": title, "rows": rows_})
            hours.append(["of " + which, "%s h" % format(round(sum(secs[k] for k in mine) / 3600), ",")])
    added = [i for i in items.values() if i["level"] in ("movie", "show") and str(i.get("added") or "")[:4] == str(year)]
    with db() as c:
        reviews = c.execute("SELECT COUNT(*) FROM reviews WHERE created >= ? AND created < ? AND (title != '' OR body != '')", (str(year), str(year + 1))).fetchone()[0]
    out = [["Hours watched", format(round(sum(secs.values()) / 3600), ",")]] + (hours if len(hours) > 1 else []) if rows else []
    out += [[name, format(n, ",")] for name, n in (("Titles added", len(added)), ("Reviews written", reviews)) if n]
    if days and max(days.values()):
        out.append(["Busiest day", _day(max(days, key=lambda d: (days[d], d)))])
    still = sum(i["key"] not in ever and not i.get("watched") for i in added) if rows else 0
    if still:
        out.append(["Added and never opened", _n(still, "title")])
    return {"charts": charts, "rows": out}
