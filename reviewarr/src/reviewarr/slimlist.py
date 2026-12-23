"""0.9.5 The Library list, lighter: a title is sent without the values that are empty or that the page can write again by
itself (static/library.js, libUnpack), and a page that already holds the same list gets a word instead of the list.
Asked with ?slim=1; without it /api/library answers as always."""
import hashlib
import json

BASE = {"added": "", "air": "", "anime": False, "aud": None, "aud_src": None, "episode": None, "eps_seen": None, "eps_total": None,
        "f": {}, "genres": [], "minutes": None, "my_rating": None, "new": False, "next_air": "", "reviewed": False, "season": None,
        "show_title": "", "status": "unwatched", "tags": [], "watched": False, "watched_at": ""}


def _same(a, b):
    return type(a) is type(b) and a == b   # 0 and False are not the same thing


def _written(d):
    """What the page writes when a value is not there."""
    label = "%s (%s)" % (d.get("title"), d.get("year")) if d.get("year") else d.get("title")
    aud = d.get("aud")
    return {"label": label, "short": d.get("label"), "released": str(d["year"]) if d.get("year") else "", "aud_txt": "" if aud is None else str(aud),
            "poster": "/api/img/%s/poster?v=0" % d.get("key")}


def _base(level):
    return dict(BASE, level=level, eps_seen=0 if level == "movie" else None)


def pack(d, level):
    rule = dict(_base(level), **_written(d))
    return {k: v for k, v in d.items() if k not in rule or not _same(v, rule[k])}


def answer(items, cat, have=""):
    """The list, or {"same": true} when the page's copy (have: the mark of the list it holds) is still the right one."""
    level = "show" if cat == "show" else "movie"
    out = [pack(d, level) for d in items]
    mark = hashlib.sha256(json.dumps(out, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:24]
    if have == mark:
        return {"same": True, "mark": mark}
    return {"items": out, "base": _base(level), "mark": mark}
