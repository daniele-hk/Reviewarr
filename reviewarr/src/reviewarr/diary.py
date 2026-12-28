"""0.9.0 The Diary: one page per day with what was watched and reviewed,
composed in the browser like a hand-made collage and kept as it is once the day is over.

This module tells what belongs to a day and keeps the pages. Every page is the signed-in user's own (owner()), an
admin's too: nobody reads or writes another person's diary.

- A play belongs to the day it STARTED, in the server's time zone; from midnight to 5 it carries its hour (night).
- The theme of a day is a genre that fills at least THEME_SHARE of the time watched, else none.
- Days without anything are pages too, but a long quiet stretch is one page (QUIET_RUN).
- A page is a list of pieces with their place (diary_pages.data). It comes from the browser, so clean_page() rebuilds
  it field by field: unknown kinds and fields are dropped, numbers are clamped, texts are cut. The browser escapes every
  text again when it shows them."""
import json
import math
import re
import secrets
import threading
import time
from bisect import bisect_left
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import date, datetime, timedelta

from .db import db, has_words, review_rows
from . import room
from .library import any_item, by_ref, external_item, genres_of, img_url, lib
from .util import listing, mapping, now, text

DDL_PAGES = """CREATE TABLE IF NOT EXISTS diary_pages (owner TEXT NOT NULL COLLATE NOCASE, day TEXT NOT NULL,
               data TEXT NOT NULL, updated TEXT NOT NULL, PRIMARY KEY (owner, day))"""
DDL_STICKERS = """CREATE TABLE IF NOT EXISTS diary_stickers (id TEXT PRIMARY KEY, owner TEXT NOT NULL COLLATE NOCASE,
                  mime TEXT NOT NULL, data BLOB NOT NULL, created TEXT NOT NULL)"""

THEME_SHARE = 0.7
QUIET_RUN = 4            # this many empty days in a row, or more, are one page
NIGHT_END = 5            # a play started before this hour is a night one
MAX_PAGE = 48 * 1024     # one saved page (a full one is about 2 KB)
MAX_PIECES = 120
MAX_STICKERS = 60        # per user
MAX_STICKER = 100 * 1024
MAX_WORDS = 60           # of the user's own, for the Words of Arrange
WORD_LEN = 24
MAX_REVIEWED = 8         # cards of a day for titles only reviewed on it (an import can date hundreds the same day)
PATIENCE = 3.0           # seconds one request waits, in all, for what TMDB / MAL tell of titles outside the library
ASK_AGAIN = 600          # seconds an answer (or none) is remembered
OUTSIDE = ("tmdb:", "mal:")
MAX_DAYS = 40            # days asked for in one request (a month of small pages)
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
STICKER_ID = re.compile(r"[A-Za-z0-9_-]{16}")

# The themes by genre, the more telling first: a war drama is a war page, not a drama one.
THEMES = (("war", {"War", "History", "War & Politics"}), ("western", {"Western"}), ("horror", {"Horror"}),
          ("music", {"Music", "Musical"}), ("scifi", {"Science Fiction", "Sci-Fi & Fantasy", "Sci-Fi"}),
          ("anime", {"Animation", "Anime"}), ("noir", {"Crime", "Mystery", "Thriller", "Film-Noir", "Suspense"}),
          ("fantasy", {"Fantasy"}), ("romance", {"Romance"}), ("nature", {"Documentary"}), ("comedy", {"Comedy"}),
          ("adventure", {"Action", "Adventure", "Action & Adventure", "Action/Adventure"}), ("tears", {"Drama"}))


def parse_day(v):
    """The date of a 'YYYY-MM-DD' no later than today, or None."""
    v = text(v, 10)
    if not DAY.fullmatch(v):
        return None
    try:
        d = date.fromisoformat(v)
    except ValueError:
        return None
    return d if date(1900, 1, 1) <= d <= date.today() else None


# ---------------------------------------------------------------- whose plays, and the day of each thing
def whose(me=None):
    """The history ids of the signed-in user (of me, outside a request), never "everybody": a diary is one person's. An admin who linked nothing
    gets the person chosen in Settings, or the whole history when only one person is in it."""
    from .auth import current_user
    from .history import ids_of
    from .settings import load_settings
    from .tautulli import NOBODY, hdb, history_source, plays_count
    me = me or current_user()
    if not me:
        return NOBODY
    ids = ids_of(me)
    if me["role"] == "admin" and not ids:
        chosen = str(load_settings()[history_source() or "tautulli"]["user_id"] or "")
        if chosen:
            return chosen
        if plays_count():
            from contextlib import closing
            with closing(hdb()) as c:
                if len(c.execute("SELECT DISTINCT user_id FROM plays WHERE dup = 0 LIMIT 2").fetchall()) == 1:
                    return ""
    return "|".join(ids[:20]) or NOBODY


def _local(iso):
    """A saved UTC time as a local datetime (None when it is not one)."""
    try:
        d = datetime.fromisoformat(str(iso or ""))
    except ValueError:
        return None
    return d.astimezone() if d.tzinfo else d


def _manual_plays(who):
    """The titles added by hand that carry a watched date (a date only, so never a night)."""
    from . import manual
    out = []
    for k, i in manual.items(who).items():
        at = i.get("watched_at") or ""
        if i["level"] not in ("movie", "episode") or not DAY.match(at):
            continue
        try:
            d = datetime.fromisoformat(at[:10])
        except ValueError:
            continue
        movie = i["level"] == "movie"
        out.append({"dt": d, "kind": "movie" if movie else "show", "top": k if movie else i.get("show_key") or k, "ep": k,
                    "secs": int(i.get("minutes") or 0) * 60, "label": i["title"] if movie else i.get("show_title") or i["title"], "device": "", "dateonly": True})
    from .library import lib   # 0.9.1: a title added by hand that reached the library keeps its date there
    for k, at in manual.kept(who):
        i = lib["items"].get(k)
        if not i or i["level"] not in ("movie", "episode") or not DAY.match(at or ""):
            continue
        try:
            d = datetime.fromisoformat(at[:10])
        except ValueError:
            continue
        movie = i["level"] == "movie"
        out.append({"dt": d, "kind": "movie" if movie else "show", "top": k if movie else i.get("show_key") or k, "ep": k,
                    "secs": int(i.get("minutes") or 0) * 60, "label": i["title"] if movie else i.get("show_title") or i["title"], "device": "", "dateonly": True})
    return out


def with_elsewhere(plays, who):
    """The plays of the servers and the views made elsewhere (0.9.1: each is a view of its own, unless the same thing has a
    play on that very day: then it is that one)."""
    have = {(p["ep"] or p["top"], p["dt"].date()) for p in plays}
    return plays + [p for p in _manual_plays(who) if (p["ep"], p["dt"].date()) not in have]


def own_plays(plays, who, uid):
    """For Stats: the same, only when uid is the signed-in user's own history (or everybody's), never in another person's.
    A day without an hour counts at noon; "dateonly" leaves it out of the hours."""
    if uid and set(uid.split("|")) != set(whose().split("|")):
        return plays
    return [dict(p, dt=p["dt"].replace(hour=12).astimezone()) if p.get("dateonly") else p for p in with_elsewhere(plays, who)]


def _all_reviews(who):
    """Every review of the user with its own date, the earlier ones of a title too."""
    out = [{k: r[k] for k in ("ref", "title", "label", "body", "rating", "created", "plex_key")} for r in review_rows(who)]
    by_ref = {r["ref"]: r for r in out}
    with db() as c:
        for ref, title, body, rating, created in c.execute("SELECT ref, title, body, rating, created FROM review_older WHERE owner = ?", (who,)):
            cur = by_ref.get(ref) or {}
            out.append({"ref": ref, "title": title, "body": body, "rating": rating, "created": created, "label": cur.get("label") or "", "plex_key": cur.get("plex_key") or ""})
    return out


# 0.9.5: titles outside the library are asked to TMDB / MAL here, never by the page itself: one slow site kept a page
# waiting for minutes (dozens of titles, one after the other)
_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="diary-outside")
_asked, _ask_lock = {}, threading.Lock()   # key -> (when, the answer to come)


def _quiet_item(key):
    try:
        return external_item(key)
    except Exception:  # noqa: BLE001  an unreachable site: the page does without
        return None


def _ask(key):
    """The answer to come about a title outside the library, asked once however many pages want it; None when the user
    asked for too many in a minute."""
    from .auth import too_often
    t = time.time()
    with _ask_lock:
        hit = _asked.get(key)
        if hit and (t - hit[0] < ASK_AGAIN or not hit[1].done()):
            return hit[1]
    if too_often("diary-ext", 60, 60):
        return None
    with _ask_lock:
        if len(_asked) >= 500:
            for k in [k for k, v in _asked.items() if v[1].done()]:
                del _asked[k]
        f = _pool.submit(_quiet_item, key)
        _asked[key] = (t, f)
    return f


class Book:
    """Everything of one user laid out by day. Built once per request."""

    def __init__(self, who, uid=None):
        from .stats import collect_plays
        self.who, self.today = who, date.today()
        self.uid = whose() if uid is None else uid
        plays, self.source = collect_plays(self.uid)
        self.plays = sorted((dict(p, day=p["dt"].date()) for p in with_elsewhere(plays, who)), key=lambda p: p["dt"].replace(tzinfo=None))
        # a sitting that only went on with a view counted on another day is not something watched again that day
        own = {(p["ep"] or p["top"], p["day"]) for p in self.plays if not p.get("part")}
        self.plays = [p for p in self.plays if not p.get("part") or (p["ep"] or p["top"], p["day"]) in own]
        self._days = [p["day"] for p in self.plays]
        self.by_day = defaultdict(list)
        for p in self.plays:
            self.by_day[p["day"]].append(p)
        self.reviews = defaultdict(list)
        self.all_reviews = []
        for r in _all_reviews(who):
            at = _local(r["created"])
            if at:
                r["day"] = at.date()
                self.all_reviews.append(r)
                self.reviews[r["day"]].append(r)
        self._items, self._themes, self._outside, self.patience = {}, {}, None, PATIENCE

    def item(self, key):
        if key not in self._items:
            i = any_item(key) or self.arrived(key)
            if i is None and str(key or "").startswith(OUTSIDE):   # reviewed from a page outside the library: TMDB / MAL tell it
                f, t = _ask(key), time.monotonic()
                if f:
                    wait([f], timeout=max(0, self.patience))
                    self.patience -= time.monotonic() - t
                    i = f.result() if f.done() else None
            self._items[key] = i
        return self._items[key]

    def arrived(self, key):
        """The library's title of a tmdb: / mal: key, when it is there (nobody is asked), or None."""
        p = str(key or "").split(":")
        if p[0] not in ("tmdb", "mal") or len(p) < 2:
            return None
        if self._outside is None:
            self._outside = m = {}
            for i in lib["items"].values():
                if i["level"] in ("movie", "show") and i.get("tmdb"):
                    m.setdefault(("movie" if i["level"] == "movie" else "tv", str(i["tmdb"]), ""), i)
            shows = {i["key"]: t for (kind, t, _s), i in m.items() if kind == "tv"}
            for i in lib["items"].values():
                if i.get("show_key") in shows and i.get("season") is not None:
                    part = "s%s" % i["season"] + ("e%s" % i["episode"] if i["level"] == "episode" else "")
                    m.setdefault(("tv", shows[i["show_key"]], part), i)
            from .mal import matches
            for k, x in matches().items():
                if x.get("mal") and k in lib["items"]:
                    m.setdefault(("mal", str(x["mal"]), ""), lib["items"][k])
        return self._outside.get(("mal", p[1], "") if p[0] == "mal" else (p[1], p[2] if len(p) > 2 else "", p[3] if len(p) > 3 else ""))

    def reviewed(self, r, outside=True):
        """The title of a review: by its key, else by its ref like everywhere else (a title that came into the library
        or changed key after the review)."""
        from . import manual
        from .keys import alias_ref
        key, ref = r["plex_key"] or "", r["ref"] or ""
        i = any_item(key) or by_ref().get(ref) or by_ref().get(alias_ref(ref)) or manual.by_ref(self.who, ref) or self.arrived(key) or self.arrived(ref)
        if i is None and outside:
            i = self.item(key if key.startswith(OUTSIDE) else ref)
        return i

    def themes_of(self, key):
        """The themes a title can give to its day, the more telling first."""
        if key not in self._themes:
            i = self.item(key)
            g = set(genres_of(i) or []) if i else set()
            t = [n for n, names in THEMES if names & g]
            if i and i.get("anime") and "anime" not in t:
                t.insert(0, "anime")
            elif i and i.get("anime"):
                t.remove("anime")
                t.insert(0, "anime")
            self._themes[key] = t
        return self._themes[key]

    def minutes(self, p):
        """How long a play counts for the theme: its own length, else the title's, else a usual one."""
        i = self.item(p["ep"]) or self.item(p["top"]) or {}
        return max(1, (p["secs"] or 0) / 60 or i.get("minutes") or (110 if p["kind"] == "movie" else 40))

    def theme(self, d):
        """The theme shared by at least THEME_SHARE of what was watched that day, or ''."""
        plays = self.by_day.get(d) or []
        total, share = 0.0, Counter()
        for p in plays:
            m = self.minutes(p)
            total += m
            for t in self.themes_of(p["top"]):
                share[t] += m
        ok = [t for t, _names in THEMES if total and share[t] / total >= THEME_SHARE - 1e-9]
        first = self.themes_of(plays[0]["top"])[:1] if plays else []
        return first[0] if first and first[0] in ok else (ok[0] if ok else "")

    def days(self):
        """[[day, quiet, theme]] from the first day with something to today. quiet: 0 for a day with something, else
        how many empty days the page stands for."""
        used = sorted(d for d in set(self.by_day) | set(self.reviews) if d <= self.today)
        out, prev = [], None
        for d in used + ([self.today] if not used or used[-1] != self.today else []):
            if prev is not None:
                gap = (d - prev).days - 1
                if gap >= QUIET_RUN:
                    out.append([(prev + timedelta(days=1)).isoformat(), gap, ""])
                else:
                    out += [[(prev + timedelta(days=n)).isoformat(), 1, ""] for n in range(1, gap + 1)]
            full = d in self.by_day or d in self.reviews
            out.append([d.isoformat(), 0 if full else 1, self.theme(d)])
            prev = d
        return out

    # ------------------------------------------------------------ one day
    def title_of(self, key, label=""):
        i = self.item(key)
        return (i.get("title") or label) if i else label

    plays, _seen = (), None

    def seen_before(self, top, d):
        """The last day before this one a title was watched, or ''."""
        if not top:
            return ""
        if self._seen is None:
            self._seen = defaultdict(set)
            for p in self.plays:
                self._seen[p["top"]].add(p["day"])
        return max((x.isoformat() for x in self._seen.get(top, ()) if x < d), default="")

    def pieces(self, d):
        """What the page of a day must show: covers, episodes, reviews, ratings and, on a full day, the receipt. Each
        has an id, so a piece already on the page is known when the day goes on."""
        plays, out, seen_rating = self.by_day.get(d) or [], [], set()
        movies, shows = {}, {}
        for p in plays:
            night = "" if p.get("dateonly") or p["dt"].hour >= NIGHT_END else p["dt"].strftime("%H:%M")
            box = movies if p["kind"] == "movie" else shows
            e = box.setdefault(p["top"], {"label": p["label"], "n": 0, "night": "", "eps": []})
            e["n"] += 0 if p.get("part") else 1
            e["night"] = e["night"] or night
            if p["ep"] not in e["eps"]:
                e["eps"].append(p["ep"])
        for key, e in movies.items():
            out.append({"id": "c:" + key, "k": "cover", "key": key, "title": self.title_of(key, e["label"]), "night": e["night"], "times": min(e["n"], 99)})
        for key, e in shows.items():
            eps = []
            for ek in e["eps"]:
                i = self.item(ek) or {}
                if i.get("level") == "episode" and i.get("episode") is not None:
                    eps.append({"key": ek, "l": ("S%s E%s" % (i["season"], i["episode"])) if i.get("season") else "E%s" % i["episode"]})
            title = self.title_of(key, e["label"])
            if eps:
                out.append({"id": "e:" + key, "k": "eps", "key": key, "title": title, "eps": eps[-40:], "night": e["night"], "times": 1})
            else:   # episodes the library does not know: the show's own cover
                out.append({"id": "c:" + key, "k": "cover", "key": key, "title": title, "night": e["night"], "times": min(len(e["eps"]), 99)})
        names, added, told = {}, 0, set()
        for x in out:
            names.setdefault(_plain(x["title"]), x["id"])
        for r in self.reviews.get(d) or []:
            i = self.reviewed(r, False)   # 0.9.5: a review knows its title already: a page waits for no other site
            out_key = next((k for k in (r["plex_key"], r["ref"]) if not i and str(k or "").startswith(OUTSIDE)), "")
            if ((i or {}).get("key") or r["ref"]) in told:   # the same title reviewed twice on one day: the newest, which comes first
                continue
            told.add((i or {}).get("key") or r["ref"])
            title = (i or {}).get("label") or r["label"] or ""
            rid = "%s|%s" % (r["ref"], r["created"])
            top = (i or {}).get("show_key") or (i or {}).get("key") or out_key
            of = next((x["id"] for x in out if x["k"] in ("cover", "eps") and x["key"] == top), "") if top else names.get(_plain(title), "")   # the cover it belongs to
            body = excerpt(r["body"])
            if not of and added < MAX_REVIEWED and (body or r["rating"] is not None):
                # 0.9.5: not watched that day, so no cover (it looked like a second viewing): one card says it all
                added += 1
                card = {"id": "r:" + rid, "k": "card", "key": (i or {}).get("key") or out_key, "title": title, "text": body, "seen": self.seen_before(top, d)}
                if r["rating"] is not None:
                    card["n"] = round(float(r["rating"]), 1)
                out.append(card)
                continue
            if body:
                out.append({"id": "r:" + rid, "k": "review", "key": (i or {}).get("key") or "", "title": title, "head": text(r["title"], 80) or title, "text": body, "of": of})
            if r["rating"] is not None:
                seen_rating.add(r["ref"])
                out.append({"id": "n:" + rid, "k": "rating", "n": round(float(r["rating"]), 1), "title": title, "of": of, "what": _what(i)})
        secs = [(self.title_of(k, e["label"]), sum(p["secs"] for p in plays if p["top"] == k), len(e["eps"]) if k in shows else 0) for k, e in list(movies.items()) + list(shows.items())]
        if len(secs) >= 3 and all(s for _t, s, _n in secs):
            rows = [[((t if len(t) <= 24 else t[:23].rstrip() + "…") + (" x%d" % n if n > 1 else "")), _hm(s)] for t, s, n in secs[:6]]
            out.append({"id": "receipt", "k": "receipt", "rows": rows + [["TOTAL", _hm(sum(s for _t, s, _n in secs))]]})
        return out[:60]

    def facts(self, d, quiet=0):
        return Facts(self, d, quiet).run()


def _what(i):
    """Which part of a show a rating is about, told when one cover has more than one."""
    i = i or {}
    if i.get("level") == "season":
        return "Season %s" % i["season"] if i.get("season") else "Specials"
    if i.get("level") == "episode":
        return "S%s E%s" % (i.get("season") or 0, i.get("episode") or 0)
    return "The whole show" if i.get("level") == "show" else ""


def _plain(title):
    return re.sub(r"\s*\(\d{4}\)$", "", str(title or "")).strip().lower()


def _hm(secs):
    return "%d:%02d" % (secs // 3600, secs % 3600 // 60)


def _human(secs):
    h, m = secs // 3600, secs % 3600 // 60
    return "%dh %02dm" % (h, m) if h else "%d minutes" % m


def excerpt(body, size=150):
    """The first sentences of a review that fit a clipping."""
    t = " ".join(re.sub(r"[*_#>`]+", " ", str(body or "")).split())
    if len(t) <= size:
        return t
    cut = t[:size]
    stop = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return cut[:stop + 1] if stop >= 50 else cut[:cut.rfind(" ") if " " in cut else size].rstrip(",;: ") + "…"


def _th(n):
    return "%d%s" % (n, "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th"))


MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
GENRE_WORD = {"war": "war", "western": "western", "horror": "horror", "scifi": "science fiction", "noir": "crime", "fantasy": "fantasy", "romance": "romantic",
              "comedy": "comedy", "nature": "documentary", "music": "music", "adventure": "action"}


class Facts:
    """The curiosities of a day: [{big, text}], only true ones, told from that day's point of view (nothing that came
    later counts). The page picks a few and gives each its own style."""

    def __init__(self, book, d, quiet):
        self.b, self.d, self.quiet, self.out = book, d, quiet, []
        self.plays = book.by_day.get(d) or []
        self.before = book.plays[:bisect_left(book._days, d)]

    def add(self, txt, big=""):
        self.out.append({"big": str(big)[:16], "text": txt[:90]})

    def run(self):
        for part in (self.quiet_day, self.past, self.time, self.films, self.episodes, self.genres, self.titles, self.reviews, self.habits):
            part()
        seen, out = set(), []
        for f in self.out:
            k = (f["big"], f["text"])
            if k not in seen:
                seen.add(k)
                out.append(f)
        return out[:24]

    def quiet_day(self):
        if not self.quiet:
            return
        if self.quiet >= QUIET_RUN:
            self.add("with nothing on", "%d days" % self.quiet)
            self.add("The screen took a holiday")
        elif self.d == self.b.today:
            self.add("Nothing yet today")
        else:
            self.add("Nothing on that day")
        new = [i["title"] for i in lib["items"].values() if i["level"] in ("movie", "show") and str(i.get("added") or "")[:10] == self.d.isoformat()]
        if new:
            self.add("New in the library: " + new[0][:50])

    def past(self):
        for years in (1, 2, 5, 10):
            try:
                then = self.d.replace(year=self.d.year - years)
            except ValueError:
                return
            p = self.b.by_day.get(then)
            if p:
                self.add("%s: %s" % ("A year ago" if years == 1 else "%d years ago" % years, self.b.title_of(p[0]["top"], p[0]["label"])[:50]))
                return

    def time(self):
        secs = sum(p["secs"] for p in self.plays)
        if secs >= 1800:
            self.add("watched in one day", _human(secs))
            month = defaultdict(int)
            for p in self.before:
                if (p["dt"].year, p["dt"].month) == (self.d.year, self.d.month):
                    month[p["day"]] += p["secs"]
            if len(month) >= 5 and secs > max(month.values()):
                self.add("Your longest day of %s so far" % MONTHS[self.d.month - 1])
            ever = defaultdict(int)
            for p in self.before:
                ever[p["day"]] += p["secs"]
            if len(ever) >= 30 and secs > max(ever.values()):
                self.add("Your longest day ever")
        timed = [p for p in self.plays if not p.get("dateonly")]
        if timed and self.b.source == "tautulli":
            at = timed[0]["dt"]
            self.add("lights off", at.strftime("%H:%M"))
            if at.hour < NIGHT_END and not any(p["dt"].hour < NIGHT_END for p in self.before if (self.d - p["day"]).days < 60):
                self.add("First time up this late in months")
            if 5 <= at.hour < 10:
                self.add("An early bird: first play before ten")

    def films(self):
        films = [p for p in self.plays if p["kind"] == "movie"]
        if not films:
            return
        old = [p for p in self.before if p["kind"] == "movie"]
        if old:
            gap = (self.d - old[-1]["day"]).days
            if gap >= 7:
                self.add("since your last film", "%d days" % gap)
            elif gap == 1 and len({p["day"] for p in old if (self.d - p["day"]).days <= 2}) == 2:
                self.add("A film three days in a row")
        else:
            self.add("The first film of this diary")
        year = len({(p["top"], p["day"]) for p in old if p["dt"].year == self.d.year}) + 1
        if year >= 3:
            self.add("film of %d" % self.d.year, _th(year))
        elif year == 1 and old:
            self.add("First film of %d" % self.d.year)
        tops = list(dict.fromkeys(p["top"] for p in films))
        if len(tops) == 2:
            self.add("A double feature")
        elif len(tops) >= 3:
            self.add("films in one day", str(len(tops)))

    def episodes(self):
        eps = [p for p in self.plays if p["kind"] == "show"]
        if not eps:
            return
        n = len({p["ep"] for p in eps})
        if n >= 3:
            self.add("episodes in a day", str(n))
            self.add("“Just one more”")
        seen_before = {p["ep"] for p in self.before if p["kind"] == "show"}
        for top in list(dict.fromkeys(p["top"] for p in eps))[:3]:
            name = self.b.title_of(top, eps[0]["label"])[:40]
            mine = {p["ep"] for p in eps if p["top"] == top}
            if not any(p["top"] == top for p in self.before):
                self.add("A new show begins: " + name)
            for sk in {(self.b.item(e) or {}).get("season_key") for e in mine} - {None, ""}:
                s = self.b.item(sk) or {}
                total = s.get("eps_total") or 0
                kids = [i["key"] for i in _season(sk)]
                if total and len(kids) >= total and not set(kids) <= seen_before and set(kids) <= seen_before | mine:
                    self.add("Season %s finished!" % s.get("season") if s.get("season") else "Season finished!")
                    started = [p["day"] for p in self.before if p["ep"] in kids]
                    if started and (self.d - started[0]).days >= 1:
                        self.add("for a whole season", "%d days" % ((self.d - started[0]).days + 1))
                elif total and 0 < total - len((seen_before | mine) & set(kids)) <= 2 and len(kids) >= total:
                    self.add("to go this season", "%d left" % (total - len((seen_before | mine) & set(kids))))

    def genres(self):
        names = {t for p in self.plays for t in self.b.themes_of(p["top"])[:1]}
        for t in [n for n, _g in THEMES if n in names and n in GENRE_WORD][:2]:
            old = [p for p in self.before if t in self.b.themes_of(p["top"])[:1]]
            this_year = len({p["top"] for p in old if p["dt"].year == self.d.year})
            w = GENRE_WORD[t]
            if old and (self.d - old[-1]["day"]).days >= 60:
                last = old[-1]["day"]
                self.add("Your first %s title since %s" % (w, MONTHS[last.month - 1] + ("" if last.year == self.d.year else " %d" % last.year)))
            elif this_year >= 3:
                self.add("%s titles this year" % w, str(this_year + 1))
            same = len({p["top"] for p in self.plays if t in self.b.themes_of(p["top"])[:1]})
            if same >= 2:
                self.add("%s titles in one day" % w, str(same))

    def titles(self):
        for top in list(dict.fromkeys(p["top"] for p in self.plays))[:4]:
            i = self.b.item(top)
            if not i:
                continue
            movie = i["level"] == "movie"
            n = len({p["day"] for p in self.before if p["top"] == top}) if movie else 0
            if n:
                self.add("A rewatch: the %s time" % _th(n + 1))
            year = int(i["year"]) if str(i.get("year") or "").isdigit() else 0
            if movie and year and self.d.year - year >= 30:
                self.add("the year it was made", str(year))
            rel = str(i.get("released") or "")[:10]
            if DAY.fullmatch(rel):
                try:
                    r = date.fromisoformat(rel)
                except ValueError:
                    r = None
                if r and movie and (r.month, r.day) == (self.d.month, self.d.day) and self.d.year > r.year:
                    self.add("It came out %d years ago today" % (self.d.year - r.year))
                elif r and movie and 0 <= (self.d - r).days <= 10:
                    self.add("Out for %d days only" % max(1, (self.d - r).days))
            mins = i.get("minutes") or 0
            if movie and mins >= 170:
                self.add("The long one: %s" % _human(int(mins) * 60))
            elif movie and 0 < mins <= 85:
                self.add("Short and sweet: %d minutes" % mins)
            for who in (i.get("directors") or [])[:1]:
                k = len({p["top"] for p in self.before if movie and p["top"] != top and who in ((self.b.item(p["top"]) or {}).get("directors") or [])})
                if k:
                    self.add("film by %s" % who[:40], _th(k + 1))

    def reviews(self):
        mine = self.b.reviews.get(self.d) or []
        if not mine:
            return
        old = [r for r in self.b.all_reviews if r["day"] < self.d]
        told = [r for r in mine if has_words(r)]   # 0.9.6: a rating alone counts for "best rating", not as a review
        year = len([r for r in old if r["day"].year == self.d.year and has_words(r)]) + len(told)
        if not told:
            pass
        elif year >= 5:
            self.add("reviews this year", str(year))
        elif not any(has_words(r) for r in old):
            self.add("The first review of this diary")
        words = sum(len(str(r["body"] or "").split()) for r in mine)
        if words >= 80:
            self.add("words written", str(words))
        best = max((r["rating"] for r in mine if r["rating"] is not None), default=None)
        if best is not None and len(old) >= 5:
            higher = [r["day"] for r in old if r["rating"] is not None and r["rating"] >= best]
            if not higher:
                self.add("Your best rating ever")
            elif (self.d - max(higher)).days >= 45:
                self.add("Your best rating since %s" % MONTHS[max(higher).month - 1])
        if told and not self.plays:
            self.add("Nothing watched, %s written" % ("one review" if len(told) == 1 else "%d reviews" % len(told)))

    def habits(self):
        if not self.plays:
            return
        n, d = 1, self.d - timedelta(days=1)
        while self.b.by_day.get(d):
            n, d = n + 1, d - timedelta(days=1)
        if n >= 3:
            self.add("in a row with something on", "%d days" % n)
        dev = next((p["device"] for p in self.plays if p.get("device")), "")
        if dev:
            self.add("Watched on " + dev[:40])
        week = [self.b.by_day.get(self.d - timedelta(days=7 * k)) for k in (1, 2)]
        if all(week) and n < 7:
            self.add("Another %s in front of the screen" % self.d.strftime("%A"))


_kids = {"of": None, "map": {}}


def _season(key):
    """The episodes of a season, from an index kept until the library changes."""
    items = lib["items"]
    if _kids["of"] != (id(items), len(items)):
        m = defaultdict(list)
        for i in items.values():
            if i["level"] == "episode":
                m[i.get("season_key")].append(i)
        _kids.update(of=(id(items), len(items)), map=m)
    return _kids["map"].get(key) or []


# ---------------------------------------------------------------- the saved pages
NAME = re.compile(r"[a-z][a-z0-9]{0,23}")
KEY = re.compile(r"[A-Za-z0-9:._~-]{1,240}")   # keys.KEY, and ':' of the titles outside the library
FORMAT = 5               # of a saved page. 1: the episodes were lost and sittings counted as views; 2 and 3: ratings far from their covers; 4: full pages with everything small
COLOR = re.compile(r"auto|#[0-9a-fA-F]{6}")
KINDS = ("cover", "eps", "review", "card", "rating", "receipt", "fact", "date", "sticker", "doodle", "word", "tape", "own", "text")
TEXTS = {"what": 40, "id": 400, "of": 400, "title": 200, "night": 5, "head": 80, "text": 400, "big": 16, "seed": 40}


def _num(v, lo, hi, default=0.0):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return default
    return round(min(hi, max(lo, float(v))), 2)


def clean_piece(p):
    """One piece of a page rebuilt from what the browser sent, or None."""
    p = mapping(p)
    kind, style = text(p.get("k")), text(p.get("v"))
    if kind not in KINDS or not (STICKER_ID.fullmatch(style) if kind == "own" else NAME.fullmatch(style)):
        return None
    out = {"k": kind, "v": style, "x": _num(p.get("x"), -600, 1100), "y": _num(p.get("y"), -800, 1500), "r": _num(p.get("r"), -360, 360),
           "z": _num(p.get("z"), 0.2, 4, 1.0), "ww": _num(p.get("ww"), 0, 500), "p": int(_num(p.get("p"), 0, 3)), "u": 1 if p.get("u") else 0}
    for f, n in TEXTS.items():
        if text(p.get(f)):
            out[f] = text(p[f], n)
    if KEY.fullmatch(text(p.get("key"))):
        out["key"] = p["key"]
    if COLOR.fullmatch(text(p.get("c"))):
        out["c"] = p["c"]
    if NAME.fullmatch(text(p.get("bg"))):
        out["bg"] = p["bg"]
    if kind == "rating":
        out["n"] = _num(p.get("n"), 0, 10)
    if kind == "card":
        if p.get("n") is not None:
            out["n"] = _num(p["n"], 0, 10)
        if DAY.fullmatch(text(p.get("seen"))):
            out["seen"] = p["seen"]
    if kind in ("cover", "eps"):
        out["times"] = int(_num(p.get("times"), 1, 99, 1.0))
        if p.get("small"):
            out["small"] = 1
    if kind == "eps":
        out["eps"] = [{"key": e["key"], "l": text(e.get("l"), 12)} for e in map(mapping, listing(p.get("eps"))[:40]) if KEY.fullmatch(text(e.get("key")))]
        if not out["eps"]:
            return None
    if kind == "receipt":
        out["rows"] = [[text(r[0], 40), text(r[1], 12)] for r in listing(p.get("rows"))[:8] if isinstance(r, list) and len(r) == 2]
    return out


def clean_page(data):
    """A whole page rebuilt: {items, salt, pap, th, hand, done, seen, lk}; None when it is too big or not a page."""
    d = mapping(data)
    if not isinstance(d.get("items"), list) or len(d["items"]) > MAX_PIECES:
        return None
    out = {"f": int(_num(d.get("f"), 1, FORMAT, 1)), "items": [x for x in map(clean_piece, d["items"]) if x], "salt": int(_num(d.get("salt"), 0, 9999)), "pap": int(_num(d.get("pap"), 0, 9999)),
           "hand": 1 if d.get("hand") else 0, "done": 1 if d.get("done") else 0, "seen": [text(s, 400) for s in listing(d.get("seen"))[:200] if text(s)]}
    lk = listing(d.get("lk"))   # the look the page was kept with: [theme, drawing, tint, mirrored]
    if len(lk) == 4 and NAME.fullmatch(text(lk[0])) and NAME.fullmatch(text(lk[1])):
        out["lk"] = [lk[0], lk[1], int(_num(lk[2], -1, 3)), 1 if lk[3] else 0]
    if isinstance(d.get("th"), str) and (d["th"] == "" or NAME.fullmatch(d["th"])):
        out["th"] = d["th"]
    return out if len(json.dumps(out, ensure_ascii=False).encode()) <= MAX_PAGE else None


def save_page(who, day, page):
    """False when this user keeps too much already."""
    if room.full(who):
        return False
    with db() as c:
        c.execute("INSERT INTO diary_pages (owner, day, data, updated) VALUES (?,?,?,?) ON CONFLICT (owner, day) DO UPDATE SET data = excluded.data, updated = excluded.updated",
                  (who, day.isoformat(), json.dumps(page, ensure_ascii=False), now()))
        c.commit()
    return True


def saved_pages(who, days):
    """{day: page} of the pages kept; cleaned again on the way out (a restored backup is data from outside too)."""
    out = {}
    with db() as c:
        for d in days:
            r = c.execute("SELECT data FROM diary_pages WHERE owner = ? AND day = ?", (who, d.isoformat())).fetchone()
            if r:
                try:
                    page = clean_page(json.loads(r[0]))
                except ValueError:
                    page = None
                if page is not None:
                    out[d] = page
    return out


def add_pictures(book, pieces):
    """The address of each picture, made here from the piece's key: an address never comes from the browser."""
    for p in pieces:
        if p["k"] not in ("cover", "eps") or not p.get("key"):
            continue
        i = book.item(p["key"])
        p["img"] = img_url(i) if i else ""
        p["back"] = img_url(i, "backdrop") if i else ""
        for e in p.get("eps") or []:
            ei = book.item(e["key"])
            e["img"] = (img_url(ei) if ei.get("manual") else img_url(ei, "still")) if ei else ""
    return pieces


def repair(page, pieces):
    """A page kept by an earlier build of 0.9.0 (FORMAT). Untouched by hand, the browser makes it again (remake);
    arranged, it stays as it is and only gets back what the first one lost."""
    if not page["hand"]:
        page["remake"] = 1
        return
    if page["f"] >= 2:
        return
    now_ = {p["id"] for p in pieces}
    have = {i.get("id") for i in page["items"]}
    page["seen"] = [s for s in page["seen"] if not (s.startswith("e:") and s in now_ and s not in have)]


def old_reviews(page, pieces):
    """0.9.5: a page kept with the cover of a title only reviewed that day is made again with its card; one arranged by
    hand stays as it is."""
    cards = {p["id"] for p in pieces if p["k"] == "card"}
    if cards and not page["hand"] and any(i.get("small") or (i["k"] != "card" and i.get("id") in cards) for i in page["items"]):
        page["remake"] = 1


EMPTY = {"Nothing yet today", "Nothing on that day", "The screen took a holiday"}


def drop_empty(page, d, quiet, today):
    """0.9.1: a page opened before anything was watched was kept with "Nothing yet today" on it, and the words stayed
    beside what came later. They go when the day has something, or is over; what the user wrote is never touched."""
    def stale(i):
        return i["k"] == "fact" and (i.get("text") in EMPTY or (i.get("text") == "with nothing on" and i.get("big", "").endswith(" days")))
    if not quiet:
        page["items"] = [i for i in page["items"] if not stale(i)]
    elif d < today:
        for i in page["items"]:
            if i["k"] == "fact" and i.get("text") == "Nothing yet today":
                i["text"] = "Nothing on that day"


def day_view(book, d, quiet, page):
    pieces = add_pictures(book, book.pieces(d))
    if page:
        drop_empty(page, d, quiet, book.today)
        if page["f"] < FORMAT:
            repair(page, pieces)
        old_reviews(page, pieces)
        seen = {p["id"]: p["times"] for p in pieces if p["k"] == "cover"}
        for i in page["items"]:   # how many times is never a choice of the user: always today's count (a copy found later)
            if i["k"] == "cover" and i.get("id") in seen:
                i["times"] = seen[i["id"]]
        of, what = ({p["id"]: p[f] for p in pieces if p.get(f)} for f in ("of", "what"))
        for i in page["items"]:   # ... nor which cover a rating is about
            if i.get("id") in of:
                i["of"] = of[i["id"]]
            if i.get("id") in what:
                i["what"] = what[i["id"]]
        if not page.get("remake"):   # made again: its old pictures are of no use
            add_pictures(book, page["items"])
    return {"day": d.isoformat(), "quiet": quiet, "theme": book.theme(d), "pieces": pieces, "facts": book.facts(d, quiet), "page": page,
            "over": d < book.today, "late": (book.today - d).days <= 2}


# ---------------------------------------------------------------- the user's own words
def words(who):
    """{own, off}: the words the user made, and the ones of the Diary they took away. Kept in their preferences."""
    from .db import get_prefs
    w = mapping(get_prefs(who).get("diary_words"))
    return {"own": _words(w.get("own")), "off": _words(w.get("off")), "max": MAX_WORDS, "len": WORD_LEN}


def _words(v):
    out = []
    for x in listing(v)[:MAX_WORDS * 2]:
        w = " ".join("".join(c if c.isprintable() else " " for c in text(x, 200)).split())[:WORD_LEN].strip()
        if w and w not in out:
            out.append(w)
    return out[:MAX_WORDS]


def save_words(who, own, off):
    from .db import change_prefs
    change_prefs(who, lambda p: p.update(diary_words={"own": _words(own), "off": _words(off)}))
    return words(who)


# ---------------------------------------------------------------- the user's own stickers
def stickers(who):
    with db() as c:
        return [{"id": r[0], "kb": max(1, round(r[1] / 1024))} for r in
                c.execute("SELECT id, LENGTH(data) FROM diary_stickers WHERE owner = ? ORDER BY created, id", (who,))]


def add_sticker(who, data, mime):
    """(id, error). The count and the insert are one statement, so uploads sent together cannot pass the limit."""
    sid = secrets.token_urlsafe(12)
    with db() as c:
        n = c.execute("INSERT INTO diary_stickers (id, owner, mime, data, created) SELECT ?,?,?,?,? WHERE (SELECT COUNT(*) FROM diary_stickers WHERE owner = ?) < ?",
                      (sid, who, mime, data, now(), who, MAX_STICKERS)).rowcount
        c.commit()
    return (sid, None) if n else (None, "You have %d stickers already: remove one first" % MAX_STICKERS)


def get_sticker(who, sid):
    with db() as c:
        return c.execute("SELECT mime, data FROM diary_stickers WHERE id = ? AND owner = ?", (sid, who)).fetchone()


def delete_sticker(who, sid):
    with db() as c:
        n = c.execute("DELETE FROM diary_stickers WHERE id = ? AND owner = ?", (sid, who)).rowcount
        c.commit()
    return bool(n)
