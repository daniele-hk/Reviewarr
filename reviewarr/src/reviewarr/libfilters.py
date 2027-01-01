"""0.8.3 Custom filters of the library: saved in the user's preferences, checked here before they are stored.
Only known fields and operators, values in their range, a few pieces and groups: anything else is refused."""
import re

from .util import mapping, listing, text

MAX_FILTERS = 20
MAX_PIECES = 30
MAX_DEPTH = 3          # the filter, a group, a group inside it
SECTIONS = ("movie", "show", "anime")
# field: (kind, lowest, highest). Numbers are on each source's own scale.
NUM = {"imdb": (0, 10), "imdb_votes": (0, 10 ** 8), "mdb": (0, 100), "meta": (0, 100), "rt": (0, 100), "popcorn": (0, 100),
       "lb": (0, 5), "tmdb": (0, 100), "trakt": (0, 100), "mal": (0, 10), "al": (0, 100), "my": (0, 10), "aud": (0, 100),
       "year": (1870, 2200), "runtime": (0, 2000), "cs": (0, 18), "notes": (0, 1000), "wins": (0, 10000)}
LISTS = ("genres", "country", "language", "company", "tags", "posted", "cert", "awards")
TEXTS = ("title",)
ENUMS = {"status": ("watched", "progress", "unwatched")}
BOOLS = ("reviewed", "new", "manual")
DATES = ("released", "added", "watched")
WHOLE = ("year", "my", "runtime", "cs", "wins", "notes")   # 0.9.9: the numbers that can be asked exactly ("eq")
UNITS = ("day", "month", "year")
OPS = {"num": ("eq", "gte", "lte", "between", "has", "none"), "list": ("any", "all", "none"), "text": ("has", "hasnt"),
       "enum": ("is", "isnt"), "bool": ("yes", "no"), "date": ("last", "older", "after", "before", "between")}   # last, older: counted back from today
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
ID_RE = re.compile(r"f[0-9a-f]{6,12}")
AUD_SOURCES = ("auto", "imdb", "mdb", "popcorn", "lb", "tmdb", "trakt", "mal", "al")
# the sources each section can use for "Audience rating" (Letterboxd has no series; MyAnimeList and AniList: anime only)
AUD_BY_SECTION = {"movie": ("auto", "imdb", "mdb", "popcorn", "lb", "tmdb", "trakt"),
                  "show": ("auto", "imdb", "mdb", "popcorn", "tmdb", "trakt"),
                  "anime": AUD_SOURCES}


def aud_sources(v):
    """The stored choice as {section: source}; a single source saved before (one for all) or anything odd: Automatic."""
    v = mapping(v)
    return {s: v.get(s) if isinstance(v.get(s), str) and v.get(s) in AUD_BY_SECTION[s] else "auto" for s in SECTIONS}


def clean_aud(v):
    """{section: source} from the page, or ValueError (an unknown section or source)."""
    v = mapping(v)
    if not v or any(k not in SECTIONS for k in v) or any(not isinstance(x, str) or x not in AUD_BY_SECTION[k] for k, x in v.items()):
        raise ValueError("source")
    return dict(aud_sources(None), **v)


def kind_of(field):
    if field in NUM:
        return "num"
    if field in LISTS:
        return "list"
    if field in TEXTS:
        return "text"
    if field in ENUMS:
        return "enum"
    if field in BOOLS:
        return "bool"
    if field in DATES:
        return "date"
    return None


def _num(v, field):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        raise ValueError("value")
    lo, hi = NUM[field]
    if not lo <= v <= hi:
        raise ValueError("range")
    return round(float(v), 2)


def _piece(p, count):
    p = mapping(p)
    f, o = text(p.get("f")), text(p.get("o"))
    k = kind_of(f)
    if not k or o not in OPS[k] or (o == "eq" and f not in WHOLE):
        raise ValueError("field")
    count[0] += 1
    out = {"f": f, "o": o}
    if k == "num":
        if o in ("eq", "gte", "lte"):
            out["v"] = _num(p.get("v"), f)
        elif o == "between":
            a, b = _num(p.get("v"), f), _num(p.get("v2"), f)
            out["v"], out["v2"] = min(a, b), max(a, b)
    elif k == "list":
        vals = [text(x, 60).strip() for x in listing(p.get("v"))[:12]]
        vals = [v for v in vals if v]
        if not vals:
            raise ValueError("value")
        out["v"] = vals
    elif k == "text":
        v = text(p.get("v"), 80).strip()
        if not v:
            raise ValueError("value")
        out["v"] = v
    elif k == "enum":
        v = text(p.get("v"))
        if v not in ENUMS[f]:
            raise ValueError("value")
        out["v"] = v
    elif k == "date" and o in ("last", "older"):
        n, unit = p.get("v"), text(p.get("u"))
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 1000 or unit not in UNITS:
            raise ValueError("date")
        out["v"], out["u"] = n, unit
    elif k == "date":
        a = text(p.get("v"), 10)
        if not DATE_RE.fullmatch(a):
            raise ValueError("date")
        out["v"] = a
        if o == "between":
            b = text(p.get("v2"), 10)
            if not DATE_RE.fullmatch(b):
                raise ValueError("date")
            out["v"], out["v2"] = min(a, b), max(a, b)
    return out


def _group(g, depth, count):
    g = mapping(g)
    if depth > MAX_DEPTH:
        raise ValueError("depth")
    op = text(g.get("op"))
    if op not in ("and", "or"):
        raise ValueError("op")
    items, raw = [], listing(g.get("items"))
    if len(raw) > MAX_PIECES:
        raise ValueError("pieces")
    for x in raw:
        x = mapping(x)
        items.append(_group(x, depth + 1, count) if "items" in x else _piece(x, count))
        if count[0] > MAX_PIECES:
            raise ValueError("pieces")
    if not items:
        raise ValueError("empty")
    return {"op": op, "items": items}


def clean_one(f):
    """One filter as stored, or ValueError."""
    f = mapping(f)
    fid = text(f.get("id"))
    if not ID_RE.fullmatch(fid):
        raise ValueError("id")
    name = text(f.get("name"), 40).strip()
    if not name:
        raise ValueError("name")
    show = [s for s in SECTIONS if s in listing(f.get("show"))]
    return {"id": fid, "name": name, "show": show, "root": _group(f.get("root"), 1, [0])}


def clean(filters):
    """The whole list (at most MAX_FILTERS, ids unique), or ValueError."""
    out, seen = [], set()
    items = listing(filters)
    if len(items) > MAX_FILTERS:
        raise ValueError("too many")
    for f in items:
        c = clean_one(f)
        if c["id"] in seen:
            raise ValueError("id")
        seen.add(c["id"])
        out.append(c)
    return out
