"""0.8.18 Review import: Tools › Library sync › Reviews and the onboarding read the same files.

A file is an IMDb, Letterboxd (the whole .zip or its CSVs) or Trakt export, or any CSV: its columns are guessed from
their names (English first) and their values, and the user confirms them on the mapping screen. Every import starts
from the default options: nothing about a file or a mapping is remembered after it.

The upload is read in memory only and kept for its owner for an hour (one pending file per user); nothing is written
to disk and no name from the browser is ever used as a path. A .zip is read entry by entry with limits on the number of
entries, their sizes and their compression ratio; only its top-level .csv files are read. Text stays text: the browser
shows it with esc(). Matching runs in a background thread per user: the user's library and own titles first (IMDb or
TMDB id, then title and year), then TMDB (through netguard), which can add the title as one of the user's own.
"""
import csv
import html
import io
import re
import threading
import time
import zipfile
import zlib
from datetime import date, datetime, timezone

from .db import db, get_review
from .logs import log
from .util import plain_title

MAX_FILE = 20 * 1024 * 1024          # one upload
MAX_ROWS = 50000                     # rows of one file (or of every CSV of a zip together)
ZIP_ENTRIES = 200                    # entries of a zip, folders included
ZIP_TOTAL = 40 * 1024 * 1024         # uncompressed bytes of the entries read
ZIP_INDEX = 256 * 1024               # bytes of a zip's list of files, looked at before it is read
MAX_CELLS = 1500000                  # cells with something in them, of one file: each takes memory of its own
KEPT_ALL = 60 * 1024 * 1024          # bytes of the pending files of every user together
ZIP_RATIO = 100                      # uncompressed / compressed for one entry (a zip bomb is far above this)
KEEP_FOR = 3600                      # seconds a pending file stays in memory
MAX_PENDING = 8                      # pending files of every user together (memory)
BODY_MAX, TITLE_MAX = 50000, 300
FIRST_MAX = 60                       # a first sentence up to this many characters can become the review's title
LETTERBOXD = ("reviews.csv", "ratings.csv", "diary.csv", "watched.csv")

TARGETS = ("ignore", "title", "year", "imdb", "tmdb", "kind", "rating:5", "rating:10", "rating:100", "rtitle", "body",
           "date:ymd", "date:dmy", "date:mdy", "watched:ymd", "watched:dmy", "watched:mdy")
# names of columns, English first, then a few common ones of other languages (exact match after clean-up first,
# then "contains"); the most specific targets come first so "review title" is never taken for "title"
NAMES = (("rtitle", ("review title", "title of review", "title of the review", "titolo della recensione", "review headline", "headline", "titolo recensione", "titulo resena", "titre critique")),
         ("watched", ("watched date", "date watched", "watched at", "watched on", "watched", "last watched", "seen", "seen on",
                      "visto il", "visto", "data visione", "visionato", "gesehen", "vu le")),
         ("date", ("date rated", "rated at", "rated on", "review date", "reviewed at", "reviewed", "written", "created", "date",
                   "data", "fecha", "datum")),
         ("imdb", ("imdb id", "imdb", "const", "imdbid", "imdb tt")),
         ("tmdb", ("tmdb id", "tmdb", "tmdbid")),
         ("kind", ("title type", "media type", "type", "kind", "tipo")),
         ("rating", ("your rating", "my rating", "user rating", "rating", "score", "stars", "voto", "valutazione", "punteggio",
                     "puntuacion", "bewertung")),
         ("body", ("review text", "review", "text", "comment", "comments", "my review", "recensione", "commento", "testo",
                   "critique", "kritik", "resena")),
         ("year", ("release year", "year", "anno", "ano", "annee", "jahr")),
         ("title", ("title", "name", "film", "movie", "show", "series", "titolo", "nome", "titulo", "titre", "titel")))
KNOWN = {"imdb": "IMDb export", "letterboxd": "Letterboxd export", "trakt": "Trakt export", "csv": "Not a known export"}
IMDB_RE = re.compile(r"tt\d{5,12}")
MONTHS = {m: n for n, ms in enumerate((("jan", "january"), ("feb", "february"), ("mar", "march"), ("apr", "april"),
                                        ("may",), ("jun", "june"), ("jul", "july"), ("aug", "august"),
                                        ("sep", "sept", "september"), ("oct", "october"), ("nov", "november"),
                                        ("dec", "december")), 1) for m in ms}

_lock = threading.Lock()
_pending = {}     # owner (lower) -> {"at", "name", "kind", "tables": [(name, header, rows, mapping)], "generic": bool}
_jobs = {}        # owner (lower) -> {"state", "done", "total", "report", "cancel"}


class Refused(ValueError):
    """A file that cannot be read; its message is shown to the user as it is."""


# ---------------------------------------------------------------- reading a file
def _decode(raw):
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def _table(raw, name):
    """(header, rows) of one CSV: the delimiter is guessed (, ; tab |), every row as long as the header."""
    text = _decode(raw)
    first = text[:4096].split("\n", 1)[0]
    delim = max(",;\t|", key=first.count) if any(first.count(d) for d in ",;\t|") else ","
    try:
        rows, cells = [], 0
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delim)
        header = [h.strip().lstrip("﻿")[:100] for h in next(reader, [])][:60]
        for row in reader:
            if len(rows) >= MAX_ROWS:
                raise Refused("Too many rows (at most %s)" % format(MAX_ROWS, ","))
            kept = [c.strip() for c in row[:len(header)]]
            full = sum(1 for c in kept if c)
            cells += full
            if cells > MAX_CELLS:
                raise Refused("The file holds too much: split it in two")
            if full:
                rows.append(kept + [""] * (len(header) - len(row)))
    except csv.Error:
        raise Refused("%s is not a valid CSV file (a cell is too long or a quote is not closed)" % name[:60]) from None
    if not header or not any(header):
        raise Refused("%s has no header row" % name[:60])
    return header, rows


class _Index(io.BytesIO):
    """A zip whose list of files is not read when it is too long: Python reads all of it before anybody can count them."""
    most = ZIP_INDEX

    def read(self, n=-1):
        if self.most and (n is None or n < 0 or n > self.most):
            raise Refused("The .zip holds too many files (at most %d)" % ZIP_ENTRIES)
        return super().read(n)


def _zip(raw):
    """The top-level .csv files of a zip, read in memory with limits: {name: bytes}."""
    try:
        f = _Index(raw)
        z = zipfile.ZipFile(f)
        infos, f.most = z.infolist(), 0
    except Refused:
        raise
    except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError):
        raise Refused("Not a valid .zip file") from None
    if len(infos) > ZIP_ENTRIES:
        raise Refused("The .zip holds too many files (at most %d)" % ZIP_ENTRIES)
    out, total = {}, 0
    for i in infos:
        name = i.filename
        if i.is_dir() or "/" in name.strip("/") or "\\" in name or not name.lower().endswith(".csv"):
            continue   # folders, files in folders (Letterboxd's deleted/, lists/...) and anything not a CSV
        if i.flag_bits & 0x1:
            raise Refused("The .zip is protected by a password")
        if i.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):   # what every export uses; Python opens the others whole, whatever size they say
            raise Refused("Not a valid .zip file")
        if i.file_size > MAX_FILE or i.file_size > max(i.compress_size, 1) * ZIP_RATIO:
            raise Refused("A file in the .zip is too large")
        total += i.file_size
        if total > ZIP_TOTAL:
            raise Refused("The files in the .zip are too large together")
        try:
            with z.open(i) as f:
                data = f.read(i.file_size + 1)   # never more than the entry says it holds
        except (zipfile.BadZipFile, OSError, ValueError, RuntimeError, NotImplementedError, EOFError, zlib.error):
            raise Refused("Not a valid .zip file") from None
        if len(data) > i.file_size:
            raise Refused("A file in the .zip is too large")
        out[name.lower()] = data
    return out


def ratings_csv_of_zip(raw):
    """0.8.18: the ratings.csv of a Letterboxd zip for Library sync › Ratings, or None."""
    return _zip(raw).get("ratings.csv")


def _known(header):
    cols = {c.strip().lower() for c in header}
    if {"const", "your rating"} <= cols or {"const", "title type"} <= cols:
        return "imdb"
    if "letterboxd uri" in cols and "name" in cols:
        return "letterboxd"
    if ("imdb_id" in cols or "imdb" in cols) and any(c in cols for c in ("rating", "my_rating", "user_rating", "your_rating", "rated_at")):
        return "trakt"
    return ""


def _fixed(kind, header):
    """The mapping of a known export: {column index: target}."""
    want = {"imdb": {"const": "imdb", "your rating": "rating:10", "date rated": "date:ymd", "title": "title", "year": "year",
                     "title type": "kind"},
            "letterboxd": {"name": "title", "year": "year", "rating": "rating:5", "review": "body", "date": "date:ymd",
                           "watched date": "watched:ymd"},
            "trakt": {"imdb_id": "imdb", "imdb": "imdb", "tmdb_id": "tmdb", "tmdb": "tmdb", "rating": "rating:10",
                      "my_rating": "rating:10", "user_rating": "rating:10", "your_rating": "rating:10", "rated_at": "date:ymd",
                      "title": "title", "year": "year", "type": "kind", "watched_at": "watched:ymd", "last_watched_at": "watched:ymd"}}[kind]
    out, used = {}, set()
    for n, h in enumerate(header):
        t = want.get(h.strip().lower())
        if t and t.split(":")[0] not in used:
            out[n] = t
            used.add(t.split(":")[0])
    return out


_reading = threading.BoundedSemaphore(2)


def read(owner, raw, filename):
    """Reads an upload and keeps it for its owner; returns what the screen needs (see describe)."""
    if not _reading.acquire(blocking=False):   # each file being read takes memory: two at a time
        raise Refused("Other files are being read right now: try again in a moment")
    try:
        return _read(owner, raw, filename)
    finally:
        _reading.release()


def _read(owner, raw, filename):
    if len(raw) > MAX_FILE:
        raise Refused("The file is too large (at most 20 MB)")
    name = re.sub(r"[\x00-\x1f\x7f]", "", (filename or "").replace("\\", "/").rsplit("/", 1)[-1])[:100] or "file"
    tables, size = [], len(raw)
    if raw[:4] == b"PK\x03\x04":
        files = _zip(raw)
        size, rows_n = sum(len(d) for d in files.values()), 0
        for fn in LETTERBOXD:   # a Letterboxd export: its files in a fixed order; any other zip: its CSVs
            if fn in files:
                h, rows = _table(files[fn], fn)
                tables.append((fn, h, rows))
        if not tables:
            for fn, data in sorted(files.items())[:20]:
                h, rows = _table(data, fn)
                if _known(h):
                    tables.append((fn, h, rows))
        if not tables:
            raise Refused("No ratings or reviews found in the .zip (a Letterboxd export, or CSV files of IMDb or Trakt)")
        for t in tables:
            rows_n += len(t[2])
        if rows_n > MAX_ROWS:
            raise Refused("Too many rows (at most %s)" % format(MAX_ROWS, ","))
        if sum(1 for t in tables for r in t[2] for c in r if c) > MAX_CELLS:
            raise Refused("The file holds too much: split it in two")
    else:
        tables.append((name, *_table(raw, name)))
    kinds = {_known(h) for _n, h, _r in tables}
    kind = kinds.pop() if len(kinds) == 1 else "csv"
    if kind == "":
        kind = "csv"
    if kind == "csv" and len(tables) > 1:
        raise Refused("This .zip mixes different files: load them one at a time")
    entry = {"at": time.time(), "size": size, "name": name, "kind": kind,
             "tables": [(n, h, r, _fixed(kind, h) if kind != "csv" else guess(h, r)[0]) for n, h, r in tables]}
    if kind == "csv":
        entry["sure"] = guess(tables[0][1], tables[0][2])[1]
    with _lock:
        _pending.pop(owner.lower(), None)
        _clean(size)
        _pending[owner.lower()] = entry
    return describe(owner)


def _clean(more=0):
    """The old ones go, and the oldest when there are too many, or too large with one more of that size."""
    t = time.time()
    for k in [k for k, v in _pending.items() if t - v["at"] > KEEP_FOR]:
        _pending.pop(k, None)
    while len(_pending) >= MAX_PENDING or (_pending and more and sum(v.get("size", 0) for v in _pending.values()) + more > KEPT_ALL):
        _pending.pop(min(_pending, key=lambda k: _pending[k]["at"]), None)


def sweep():
    """From the scheduler loop: a file nobody went on with does not stay in memory until the next one comes."""
    with _lock:
        _clean()


def pending(owner):
    with _lock:
        e = _pending.get(owner.lower())
        if e and time.time() - e["at"] > KEEP_FOR:
            _pending.pop(owner.lower(), None)
            return None
        return e


def drop(owner):
    with _lock:
        _pending.pop(owner.lower(), None)


# ---------------------------------------------------------------- guessing the columns of any CSV
def _clean_name(h):
    s = re.sub(r"[_\-./]+", " ", h.strip().lower())
    s = s.translate(str.maketrans("áàéèíìóòúùñç", "aaeeiioouunc"))
    return re.sub(r"\s+", " ", s).strip()


def _by_name(h):
    s = _clean_name(h)
    for t, names in NAMES:
        if s in names:
            return t
    for t, names in NAMES:
        if any(len(n) > 3 and re.search(r"\b%s\b" % re.escape(n), s) for n in names):
            return t
    return None


def _num(v):
    try:
        x = float(v.replace(",", ".")) if v.count(",") == 1 and "." not in v else float(v)
    except (ValueError, AttributeError):
        return None
    return x if x == x and abs(x) != float("inf") else None


def date_order(values):
    """'ymd', 'dmy' or 'mdy' for numeric dates, and whether it is sure."""
    first = second = False
    for v in values:
        m = re.match(r"\s*(\d{1,4})[/.\-](\d{1,2})[/.\-](\d{2,4})", v)
        if not m:
            continue
        if len(m.group(1)) == 4:
            return "ymd", True
        a, b = int(m.group(1)), int(m.group(2))
        first |= a > 12
        second |= b > 12
    if first and not second:
        return "dmy", True
    if second and not first:
        return "mdy", True
    return "dmy", False


def parse_date(v, order="ymd"):
    """'YYYY-MM-DD' or '' for a date in a common shape (ISO with or without time, numeric with / . -, English months)."""
    v = (v or "").strip()
    if not v:
        return ""
    m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[T ]|$)", v) or re.match(r"(\d{4})[/.](\d{1,2})[/.](\d{1,2})$", v)
    if m:
        y, mo, d = (int(x) for x in m.groups())
    else:
        m = re.match(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})(?:[T ,]|$)", v)
        if m:
            a, b, y = (int(x) for x in m.groups())
            d, mo = (b, a) if order == "mdy" else (a, b)
        else:
            m = re.match(r"(\d{1,2})\s+([A-Za-z]{3,9})\.?,?\s+(\d{4})$", v) or re.match(r"([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})$", v)
            if not m:
                return ""
            g = m.groups()
            if re.fullmatch(r"[0-9]+", g[0]):
                d, mo, y = int(g[0]), MONTHS.get(g[1].lower()), int(g[2])
            else:
                mo, d, y = MONTHS.get(g[0].lower()), int(g[1]), int(g[2])
            if not mo:
                return ""
        if y < 100:
            y += 2000 if y < 70 else 1900
    try:
        out = date(y, mo, d)
    except (ValueError, TypeError):
        return ""
    return out.isoformat() if 1870 <= out.year <= 2100 else ""


def _profile(values):
    """What the values of a column look like: 'imdb', 'year', 'number', 'date', 'long', 'text' or '' (empty)."""
    vs = [v for v in values if v][:200]
    if not vs:
        return "", {}
    if all(IMDB_RE.fullmatch(v) or re.search(r"/title/tt\d{5,12}", v) for v in vs):
        return "imdb", {}
    nums = [_num(v) for v in vs]
    if all(n is not None for n in nums):
        if all(n == int(n) and 1870 <= n <= 2100 for n in nums):
            return "year", {}
        if all(0 <= n <= 100 for n in nums):
            top = max(nums)
            return "number", {"scale": 5 if top <= 5 else 10 if top <= 10 else 100, "half": any(n != int(n) for n in nums)}
        return "id", {}
    if all(parse_date(v, "dmy") or parse_date(v, "mdy") for v in vs):
        order, sure = date_order(vs)
        return "date", {"order": order, "sure": sure}
    if sum(len(v) for v in vs) / len(vs) > 60 or any("\n" in v for v in vs):
        return "long", {}
    return "text", {}


def guess(header, rows):
    """({column index: target}, {column index: sure}) for any CSV."""
    cols = [[r[n] for r in rows[:200]] for n in range(len(header))]
    plan, sure, used = {}, {}, set()
    looks = [_profile(c) for c in cols]

    def put(n, target, ok):
        base = target.split(":")[0]
        if n in plan or base in used:
            return
        plan[n], sure[n] = target, ok
        used.add(base)
    fits = {"title": ("text", "long", ""), "rtitle": ("text", ""), "body": ("long", "text", ""), "kind": ("text", ""),
            "year": ("year", ""), "imdb": ("imdb", ""), "tmdb": ("id", "number", "year", ""), "rating": ("number", ""),
            "date": ("date", ""), "watched": ("date", "")}
    for n, h in enumerate(header):            # 1. names that the values agree with: sure
        t = _by_name(h)
        look, info = looks[n]
        if not t or look not in fits[t]:
            continue
        if t == "rating":
            scale = 10 if "your rating" in _clean_name(h) or "my rating" in _clean_name(h) else info.get("scale", 10)
            put(n, "rating:%d" % scale, look == "number" and (scale != 5 or info.get("half") or "star" in _clean_name(h)))
        elif t in ("date", "watched"):
            put(n, "%s:%s" % (t, info.get("order", "ymd")), look == "date" and info.get("sure", False))
        else:
            put(n, t, look != "")
    for n in range(len(header)):              # 2. values alone: a guess (an IMDb id is always sure)
        look, info = looks[n]
        if look == "imdb":
            put(n, "imdb", True)
        elif look == "year":
            put(n, "year", False)
        elif look == "number":
            put(n, "rating:%d" % info["scale"], False)
        elif look == "date":
            put(n, ("watched:%s" if "watched" not in used else "date:%s") % info["order"], False)
        elif look == "long":
            put(n, "body", False)
        elif look == "text" and "title" not in used:
            put(n, "title", False)
    return plan, sure


# ---------------------------------------------------------------- from rows to records
norm_title = plain_title


def clean_markup(s):
    """Letterboxd keeps reviews as a little HTML: plain text with its paragraphs."""
    s = re.sub(r"(?i)<br\s{0,9}/?>|</p\s{0,9}>|</blockquote\s{0,9}>", "\n", (s or "")[:BODY_MAX * 2])
    s = re.sub(r"<[^<>]{0,2000}>", "", s)   # a tag never runs into the next "<": quadratic time on a cell full of them
    s = re.sub(r"&#[xX]?[0-9a-fA-F]{8,}", "&#", s)   # no letter has a number that long, and Python stops at the longest ones
    s = html.unescape(s).replace("\r\n", "\n").replace("\r", "\n")
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def first_sentence(body):
    """(title, rest) when the body starts with a short sentence followed by more text, else None."""
    body = (body or "").lstrip()
    head = body[:FIRST_MAX * 4]   # only its beginning: a text full of full stops was read again from each of its characters
    m = re.match(r"([^\n]{2,%d}?)([.!?…]+)(?:\s+%s)" % (FIRST_MAX, "" if len(head) < len(body) else "|$"), head)
    line = re.match(r"([^\n]{2,%d})\n+" % FIRST_MAX, head)
    if line and (not m or len(line.group(0)) <= len(m.group(0))):
        title, rest = line.group(1).strip().rstrip(".:"), body[line.end():].strip()
    elif m:
        title, rest = m.group(1).strip(), body[m.end():].strip()
    else:
        return None
    if not rest or not title:
        return None
    return title, rest


def _rating(v, scale):
    n = _num(v or "")
    if n is None or n <= 0:
        return None
    r = n * 2 if scale == 5 else n / 10 if scale == 100 else n
    r = int(r + .5)   # 0.9.7: whole numbers, as in the app (75 of 100 becomes 8)
    return r if 1 <= r <= 10 else None


def _kind(v):
    s = (v or "").strip().lower().replace("_", "").replace(" ", "")
    if s in ("tvseries", "tvminiseries", "show", "shows", "series", "tv", "tvshow", "serie", "anime"):
        return "show"
    if s in ("tvepisode", "episode", "episodes"):
        return "episode"
    if s in ("season", "seasons"):
        return "skip"
    if s in ("movie", "movies", "film", "tvmovie", "video", "short", "tvspecial", "documentary"):
        return "movie"
    return ""


def records(entry, plan=None):
    """The file's titles (see _records), kept with the file: the same columns are not worked out again at every look."""
    want = tuple(sorted((plan or {}).items())) if plan is not None and entry["kind"] == "csv" else None
    with entry.setdefault("busy", threading.Lock()):   # several looks at once: one works, the others get its result
        if entry.get("recs", (0,))[0] != (want,):
            entry["recs"] = ((want,), _records(entry, plan))
        return entry["recs"][1]


def _records(entry, plan=None):
    """The file's titles, one record each (several rows of one title are merged: the newest review and rating win)."""
    out, index = [], {}
    tables = entry["tables"]
    for t_n, (fname, header, rows, fixed) in enumerate(tables):
        mp = plan if (plan is not None and entry["kind"] == "csv") else fixed
        cols = {}
        for n, t in mp.items():
            if isinstance(n, int) and 0 <= n < len(header) and t in TARGETS and t != "ignore":
                cols.setdefault(t.split(":")[0], (n, t.split(":")[1] if ":" in t else ""))
        lb = entry["kind"] == "letterboxd"
        for row in rows:
            def g(k):
                c = cols.get(k)
                return row[c[0]] if c and c[0] < len(row) else ""
            title = g("title")[:TITLE_MAX]
            imdb_m = IMDB_RE.search(g("imdb"))
            imdb = imdb_m.group(0) if imdb_m else ""
            tm = g("tmdb")
            tmdb = int(tm) if re.fullmatch(r"[0-9]{1,9}", tm) and int(tm) else None
            if not title and not imdb and not tmdb:
                continue
            kind = "movie" if lb else _kind(g("kind"))
            if kind == "skip":
                continue
            y = re.match(r"\d{4}", g("year"))
            year = int(y.group(0)) if y and 1870 <= int(y.group(0)) <= 2100 else None
            rating = _rating(g("rating"), int(cols["rating"][1])) if "rating" in cols else None
            body = g("body")
            body = (clean_markup(body) if lb else body.replace("\r\n", "\n").strip())[:BODY_MAX]
            rtitle = g("rtitle")[:TITLE_MAX]
            day = parse_date(g("date"), cols["date"][1]) if "date" in cols else ""
            seen = parse_date(g("watched"), cols["watched"][1]) if "watched" in cols else ""
            if lb and fname == "watched.csv":   # Letterboxd's watched.csv: its Date is the day it was logged as watched
                seen, day = seen or day, ""
            key = imdb or ("tmdb:%s:%s" % (kind, tmdb) if tmdb else "t:%s:%s:%s" % (norm_title(title)[:120] or "=" + title.strip()[:120], year or "", kind))
            rec = index.get(key)
            if rec is None:
                rec = {"id": "r%d" % len(out), "title": title, "year": year, "imdb": imdb, "tmdb": tmdb, "kind": kind,
                       "rating": None, "rdate": "", "rtitle": "", "body": "", "date": "", "watched": "", "dupes": 0}
                index[key] = rec
                out.append(rec)
            rec["title"] = rec["title"] or title
            rec["year"] = rec["year"] or year
            if rating is not None and day >= rec["rdate"]:
                rec["rating"], rec["rdate"] = rating, day
            if body or rtitle:
                if rec["body"] or rec["rtitle"]:
                    rec["dupes"] += 1
                if not (rec["body"] or rec["rtitle"]) or day >= rec["date"]:
                    rec["body"], rec["rtitle"], rec["date"] = body, rtitle, day
            if seen and seen > rec["watched"]:
                rec["watched"] = seen
    return out


def counted(entry, recs):
    """counts(recs), kept with the file like its records."""
    if entry.get("counts", (None,))[0] is not recs:
        entry["counts"] = (recs, counts(recs))
    return dict(entry["counts"][1])


def counts(recs):
    return {"titles": len(recs), "ratings": sum(1 for r in recs if r["rating"] is not None),
            "reviews": sum(1 for r in recs if r["body"] or r["rtitle"]), "watched": sum(1 for r in recs if r["watched"]),
            "review_ratings": sum(1 for r in recs if (r["body"] or r["rtitle"]) and r["rating"] is not None),
            "untitled": sum(1 for r in recs if r["body"] and not r["rtitle"]),
            "first": sum(1 for r in recs if r["body"] and not r["rtitle"] and first_sentence(r["body"]))}


def shaped(rec, opts):
    """The review a record becomes with these options: (title, body, rating, day) or None when nothing comes in."""
    title, body = (rec["rtitle"], rec["body"]) if opts.get("reviews") else ("", "")
    edit = (opts.get("edits") or {}).get(rec["id"]) if opts.get("reviews") else None
    if edit is not None:
        title, body = edit_title(rec, edit)
    elif body and not title and opts.get("first"):
        fs = first_sentence(body)
        if fs:
            title, body = fs
    # 0.8.19: reviews without Ratings can still bring the rating that belongs to each review
    rating = rec["rating"] if opts.get("ratings") or (opts.get("review_ratings") and (title or body)) else None
    if not title and not body and rating is None:
        return None
    day = (rec["date"] if (title or body) else "") or rec["rdate"] or rec["date"]
    return title, body, rating, day


def edit_title(rec, edit):
    """0.8.19: the review's title written by the user in the list, whatever the program took.
    The text stays whole, unless it starts with that title (the first sentence made into a title): then the title is
    taken off its start, as the automatic one is."""
    body = rec["body"]
    if edit and not rec["rtitle"] and body:
        # the title written on one line matches the text's start across its line breaks and double spaces
        m = re.match(r"\s*" + r"\s+".join(re.escape(w) for w in edit.split()), body, re.IGNORECASE)
        if m:
            rest = body[m.end():].lstrip(" \t\n.!?…:;,-–—").strip()
            if rest:
                body = rest
    return edit, body


def edits_of(v):
    """{record id: review title} from the browser: known ids only (r + a number), one line, at most TITLE_MAX."""
    out = {}
    if isinstance(v, dict):
        for k, t in list(v.items())[:50000]:
            if isinstance(k, str) and re.fullmatch(r"r\d{1,9}", k) and isinstance(t, str):
                out[k] = " ".join(t.split())[:TITLE_MAX]
    return out


def describe(owner):
    """The screen after an upload: kind, columns with their guesses and first values, counts, default options."""
    from . import tmdb
    e = pending(owner)
    if not e:
        return None
    recs = records(e)
    c = counted(e, recs)
    cols = []
    if e["kind"] == "csv":
        _n, header, rows, plan = e["tables"][0]
        sure = e.get("sure", {})
        for n, h in enumerate(header):
            cols.append({"n": n, "name": h, "values": [r[n][:80] for r in rows if r[n]][:3], "target": plan.get(n, "ignore"),
                         "sure": bool(sure.get(n))})
    has_tmdb = bool(tmdb.key())
    return {"name": e["name"], "kind": e["kind"], "label": KNOWN[e["kind"]], "files": [t[0] for t in e["tables"]],
            "rows": sum(len(t[2]) for t in e["tables"]), "columns": cols, "counts": c, "tmdb": has_tmdb,
            "options": {"titles": has_tmdb, "ratings": c["ratings"] > 0, "reviews": c["reviews"] > 0, "watched": False,
                        "review_ratings": c["review_ratings"] > 0,
                        "first": c["first"] > 0}}


# ---------------------------------------------------------------- matching with what the user already has
class Local:
    """The user's library and own titles, indexed once per run."""

    def __init__(self, owner):
        from . import manual
        from .library import lib
        self.by_imdb, self.by_tmdb, self.by_title = {}, {}, {}
        both = list(lib["items"].values()) + list(manual.items(owner).values())
        for i in both:
            lv = i.get("level")
            if lv not in ("movie", "show", "episode"):
                continue
            if i.get("imdb") and (lv != "episode" or i["imdb"] not in self.by_imdb):
                self.by_imdb.setdefault(i["imdb"], i)
            if lv == "episode":
                continue
            if str(i.get("tmdb") or "").isdigit():
                self.by_tmdb.setdefault((lv, int(i["tmdb"])), i)
            plain = norm_title(i.get("title"))
            if plain:
                self.by_title.setdefault(plain, []).append(i)

    def find(self, rec):
        if rec["imdb"] and rec["imdb"] in self.by_imdb:
            return self.by_imdb[rec["imdb"]]
        if rec["tmdb"]:
            for lv in ((rec["kind"],) if rec["kind"] in ("movie", "show") else ("movie", "show")):
                if (lv, rec["tmdb"]) in self.by_tmdb:
                    return self.by_tmdb[(lv, rec["tmdb"])]
        if rec["kind"] == "episode" or not rec["title"]:
            return None
        cands = [i for i in self.by_title.get(norm_title(rec["title"]), [])
                 if not rec["kind"] or i["level"] == rec["kind"]]
        if rec["year"]:
            exact = [i for i in cands if str(i.get("year") or "") == str(rec["year"])]
            if exact:
                return exact[0]
            near = [i for i in cands if not str(i.get("year") or "").isdigit() or abs(int(i["year"]) - rec["year"]) <= 1]
            return near[0] if len(near) == 1 else None
        return cands[0] if len(cands) == 1 else None


def plan_of(v):
    """A mapping from the browser: {column index: target}, only known targets."""
    out = {}
    if isinstance(v, dict):
        for k, t in list(v.items())[:60]:
            if re.fullmatch(r"[0-9]{1,4}", str(k)) and isinstance(t, str) and t in TARGETS:
                out[int(k)] = t
    return out


def opts_of(v):
    v = v if isinstance(v, dict) else {}
    return {k: v.get(k) is True for k in ("titles", "ratings", "reviews", "watched", "first", "review_ratings")}


def _excerpt(s, n=400):
    s = s or ""
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + "…"


def compare(owner, ref, s):
    """0.8.19: how the file's review meets the user's reviews of the title. ("text", None): a different
    review; ("already", review): the same text on the same day, nothing to do; ("date", review): the same text on another
    day, still one review, the user picks its date. Spaces and capitals do not make two texts different."""
    from . import reviewstack
    want = reviewstack.norm(s[1])
    if want:
        for e in reviewstack.stack(owner, ref):
            if reviewstack.norm(e["body"]) == want:
                return ("already" if not s[3] or s[3] == (e["created"] or "")[:10] else "date"), e
    return "text", None


def preview(owner, plan, opts):
    """What the import would do, matched with the user's library and own titles (no network): the rows, the reviews
    already there side by side, the first three rows as they would come in."""
    e = pending(owner)
    if not e:
        return None
    recs = records(e, plan)
    local = Local(owner)
    rows, conflicts = [], []
    for r in recs:
        s = shaped(r, opts)
        item = local.find(r)
        # 0.8.18: a row counts only for what really comes in with these options
        if item:
            status = "new" if s else "skip"
        elif opts["titles"] and r["kind"] != "episode":
            status = "title"       # looked up on TMDB, added as a title of the user's own
        else:
            status = "missing" if s else "skip"
        mine = get_review(item["ref"], owner) if (item and s) else None
        kind, same = compare(owner, item["ref"], s) if mine else ("text", None)
        if mine and kind == "already":
            status = "already"     # 0.8.19: the same review on the same day: never added again
        elif mine:
            status = "conflict"
            mine = same or mine    # the same text on another day: that review, to pick its date
            conflicts.append({"id": r["id"], "title": item.get("label") or item.get("title") or r["title"], "kind": kind,
                              "both": kind == "text" and bool(s[0] or s[1]),   # Keep both: only a really different review
                              "mine": {"title": mine["title"] or "", "body": _excerpt(mine["body"]), "rating": mine["rating"],
                                       "day": (mine["created"] or "")[:10], "more": len(mine["body"] or "") > 400},
                              "file": {"title": s[0], "body": _excerpt(s[1]), "rating": s[2], "day": s[3], "more": len(s[1] or "") > 400}})
        if status != "skip" and len(rows) < 2000:
            rows.append({"id": r["id"], "title": r["title"], "year": r["year"], "kind": r["kind"], "status": status,
                         "rating": s[2] if s else None, "rtitle": s[0] if s else "", "body": _excerpt(s[1], 140) if s else "",
                         "watched": r["watched"], "day": s[3] if s else "",
                         "review": bool(opts["reviews"] and (r["body"] or r["rtitle"]))})
    c = counted(e, recs)
    st = {}
    for x in rows:
        st[x["status"]] = st.get(x["status"], 0) + 1
    c.update(new=st.get("new", 0), add=st.get("title", 0), conflicts=len(conflicts), missing=st.get("missing", 0), same=st.get("already", 0),
             skip=len(recs) - sum(st.values()))
    sample = [x for x in rows if x["status"] != "missing"][:3]
    return {"counts": c, "rows": rows, "sample": sample, "conflicts": conflicts[:2000], "more": max(0, sum(st.values()) - len(rows))}


def full(owner, plan, opts, rid):
    """0.8.18: the whole text of both reviews of one title already reviewed, for the side by side."""
    e = pending(owner)
    if not e:
        return None
    r = next((x for x in records(e, plan) if x["id"] == rid), None)
    if r is None:
        return None
    item, s = Local(owner).find(r), shaped(r, opts)
    mine = get_review(item["ref"], owner) if (item and s) else None
    if not mine:
        return None
    return {"mine": mine["body"] or "", "file": s[1] or ""}


# ---------------------------------------------------------------- the background run
def _tmdb_id(rec):
    """(kind, tmdb id) from TMDB for a record not in the library, or None. Through tmdb (netguard)."""
    from . import tmdb
    if rec["imdb"]:
        try:
            d = tmdb.tmdb_get("/find/" + rec["imdb"], external_source="imdb_id")
        except Exception:  # noqa: BLE001 (TMDB unreachable or no answer: not found)
            return None
        for field, kind in (("movie_results", "movie"), ("tv_results", "show")):
            hit = next((x for x in d.get(field) or [] if isinstance(x, dict) and isinstance(x.get("id"), int)), None)
            if hit and (not rec["kind"] or rec["kind"] == kind):
                return kind, hit["id"]
        return None
    if rec["tmdb"]:
        return (rec["kind"] or "movie"), rec["tmdb"]
    if rec["kind"] in ("", "movie"):
        for tid, title, year in tmdb.movie_search(rec["title"], rec["year"]) or tmdb.movie_search(rec["title"]):
            if not rec["year"] or not year or abs(year - rec["year"]) <= 1:
                if (norm_title(title) or title) == (norm_title(rec["title"]) or rec["title"]) or rec["year"]:
                    return "movie", tid
    if rec["kind"] in ("", "show"):
        for x in tmdb.multi_search(rec["title"]):
            if x["kind"] == "show" and (not rec["year"] or not x.get("year") or abs(x["year"] - rec["year"]) <= 1):
                return "show", x["tmdb"]
    return None


def _write(owner, item, s, mine, use_file):
    """Writes one review; returns 'new', 'updated' or 'kept'."""
    from .library import genres_of
    title, body, rating, day = s
    today = date.today().isoformat()
    day = day if day and day <= today else today
    created = day + "T12:00:00+00:00"
    ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if mine:
        if not use_file:
            return "kept"
        if not title and not body:            # a rating alone changes only the rating of the review
            title, body = mine["title"] or "", mine["body"] or ""
            created = mine["created"] or created
        rating = rating if rating is not None else mine["rating"]
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        there = c.execute("SELECT title, body, rating FROM reviews WHERE owner = ? AND ref = ?", (owner, item["ref"])).fetchone()
        if (tuple(there) if there else None) != ((mine["title"], mine["body"], mine["rating"]) if mine else None):
            return "kept"   # written by its author while this one was being prepared
        c.execute("""INSERT INTO reviews (owner, ref, level, label, imdb, plex_key, title, body, rating, created, updated, genres, posted)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                     ON CONFLICT(owner, ref) DO UPDATE SET title=excluded.title, body=excluded.body, rating=excluded.rating,
                       created=excluded.created, updated=excluded.updated,
                       shared=CASE WHEN excluded.body != COALESCE(reviews.body, '') OR excluded.title != COALESCE(reviews.title, '') THEN 0 ELSE shared END,
                       spoilers=CASE WHEN excluded.body != COALESCE(reviews.body, '') OR excluded.title != COALESCE(reviews.title, '') THEN '' ELSE spoilers END,
                       sid=CASE WHEN excluded.body != COALESCE(reviews.body, '') OR excluded.title != COALESCE(reviews.title, '') THEN '' ELSE sid END""",
                  # 0.9.7: another text is private again until its author shares it; 0.9.8: with an address of its own, and
                  # neither the comments nor the spoiler answer of the text it replaces
                  (owner, item["ref"], item["level"], item.get("label") or item.get("title") or "", item.get("imdb") or "",
                   item["key"], title, body, rating, created, ts, "|".join(genres_of(item)), ""))
        if mine and mine.get("sid"):
            from .comments import sweep
            sweep(c)
        from . import reviewstack
        reviewstack.settle(c, owner, item["ref"])   # an earlier review may be the newest one now
        c.commit()
    return "updated" if mine else "new"


def _day(day):
    today = date.today().isoformat()
    return (day if day and day <= today else today) + "T12:00:00+00:00"


def _write_both(owner, item, s):
    """Keep both: the file's review joins the user's as one more review of the title, in its place by date."""
    from . import reviewstack
    title, body, rating, day = s
    ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with db() as c:
        reviewstack.add_older(c, owner, item["ref"], title, body, rating, _day(day), ts)
        c.commit()


def _redate(owner, item, same, s):
    """The same review with the file's date (the user's choice)."""
    from . import reviewstack
    with db() as c:
        reviewstack.set_date(c, owner, item["ref"], same["id"], _day(s[3]))
        c.commit()


def start(owner, plan, opts, policy, choices):
    """Starts the import in the background; False when one is already running for this user."""
    e = pending(owner)
    if not e:
        return False
    k = owner.lower()
    recs = records(e, plan)   # first: an odd file must not leave an import running for ever
    with _lock:
        if (_jobs.get(k) or {}).get("state") == "running":
            return False
        job = {"state": "running", "done": 0, "total": len(recs), "report": None, "cancel": False, "name": e["name"]}
        _jobs[k] = job
    threading.Thread(target=_run, args=(owner, job, recs, opts, policy, choices, e), daemon=True, name="import").start()
    return True


def forget_user(owner):
    """A deleted user: the file they loaded goes, an import still running stops writing."""
    j = _jobs.pop(owner.lower(), None)
    if j:
        j["cancel"] = True
    drop(owner)


def stop_all():
    """A backup was restored: the imports of the accounts of before end, and their files go."""
    with _lock:
        jobs = list(_jobs.values())
        _jobs.clear()
        _pending.clear()
    for j in jobs:
        j["cancel"] = True


def _run(owner, job, recs, opts, policy, choices, entry=None):
    from . import dsclist, manual, room, tmdb
    rep = {"new": 0, "updated": 0, "kept": 0, "same": 0, "both": 0, "dates": 0, "titles": 0, "watched": 0, "empty": 0, "dupes": 0, "not_found": [], "missing": 0, "full": ""}
    try:
        local = Local(owner)
        has_tmdb = bool(tmdb.key())
        for r in recs:
            if job["cancel"]:
                break
            job["done"] += 1
            rep["dupes"] += r["dupes"]
            s = shaped(r, opts)
            item = local.find(r)
            if item is None and opts["titles"] and has_tmdb and r["kind"] != "episode":
                hit = _tmdb_id(r)
                if hit:
                    kind, tid = hit
                    item = manual.in_library(kind, tid)
                    if item is None:
                        key = manual.key_for(owner, kind, tid)
                        if not key:
                            seen = r["watched"] if (opts["watched"] and kind == "movie") else ""
                            key, err = manual.add(owner, kind, tid, seen)
                            rep["full"] = rep["full"] or (err if err == manual.FULL else "")
                            if key:
                                rep["titles"] += 1
                                if seen:
                                    rep["watched"] += 1
                        item = manual.get(owner, key) if key else None
                        if item:   # the next rows of the same title find it
                            local.by_tmdb.setdefault((kind, tid), item)
                            if item.get("imdb"):
                                local.by_imdb.setdefault(item["imdb"], item)
            if item is None and not s and not opts["titles"]:
                rep["empty"] += 1      # nothing of it was asked for
                continue
            if item is None:
                rep["missing"] += 1
                if len(rep["not_found"]) < 300:
                    rep["not_found"].append({"title": r["title"] or r["imdb"], "year": r["year"]})
                continue
            if opts["watched"] and r["watched"] and item.get("manual") and item["level"] == "movie" and not item.get("watched_at"):
                if manual.set_watched(owner, item["key"], r["watched"]):
                    rep["watched"] += 1
            if not s:
                rep["empty"] += 1
                continue
            if job["cancel"]:   # stopped (or the user deleted) while the title was looked up
                break
            if room.full(owner):
                rep["full"] = room.FULL
                break
            mine = get_review(item["ref"], owner)
            pick = choices.get(r["id"], "mine") if policy == "each" else policy
            if mine:   # 0.8.19: the same review is never written twice; Keep both only for a different one
                kind, same = compare(owner, item["ref"], s)
                if kind == "already":
                    rep["same"] += 1
                    continue
                if kind == "date":
                    if pick == "file":
                        _redate(owner, item, same, s)
                        rep["dates"] += 1
                    else:
                        rep["kept"] += 1
                    continue
                if pick == "both" and (s[0] or s[1]):
                    _write_both(owner, item, s)
                    rep["both"] += 1
                    continue
            rep[_write(owner, item, s, mine, pick == "file")] += 1
        dsclist.forget(owner)
        job["state"] = "cancelled" if job["cancel"] else "done"
    except Exception as ex:  # noqa: BLE001 (the report says it stopped; the details go to the log only)
        log("app", "Review import stopped: %s" % type(ex).__name__, "error", user=owner)
        job["state"] = "error"
    job["report"] = rep
    with _lock:
        if entry is None or _pending.get(owner.lower()) is entry:   # a file loaded meanwhile is for the next import
            _pending.pop(owner.lower(), None)


def status(owner):
    j = _jobs.get(owner.lower())
    if not j:
        return {"state": "idle"}
    return {"state": j["state"], "done": j["done"], "total": j["total"], "name": j["name"], "report": j["report"]}


def cancel(owner):
    j = _jobs.get(owner.lower())
    if j and j["state"] == "running":
        j["cancel"] = True
    drop(owner)


def forget_job(owner):
    with _lock:
        j = _jobs.get(owner.lower())
        if j and j["state"] != "running":
            _jobs.pop(owner.lower(), None)
