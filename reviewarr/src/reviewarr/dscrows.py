"""0.8.17 Discover rows: the admin orders the rows of the Discover page, hides
some for everyone and adds rows of their own from a saved filter of the full lists. Two new rows: Collections (the
movie collections of the library still missing a part; Franchises for anime) and People (TMDB's people of the week).

Stored in settings "discover_rows": order {kind: [row ids]}, hidden [row ids], custom [{id, title, kind, q}].
Only ids and short checked texts are kept; a custom row's filters go through dsclist.clean like any list request."""
import re
import time
from urllib.parse import parse_qs

from . import discover, dsclist, tmdb
from .settings import load_settings, save_settings, lock

MAX_CUSTOM = 12
_ID = re.compile(r"[a-z0-9:_-]{1,40}")
PEOPLE_TTL = 6 * 3600


def config():
    c = load_settings().get("discover_rows") or {}
    order = c.get("order") if isinstance(c.get("order"), dict) else {}
    return {"order": {k: [i for i in v if isinstance(i, str) and _ID.fullmatch(i)][:80] for k, v in order.items()
                      if k in discover.KINDS and isinstance(v, list)},
            "hidden": [i for i in c.get("hidden") or [] if isinstance(i, str) and _ID.fullmatch(i)][:80],
            "custom": [r for r in c.get("custom") or [] if isinstance(r, dict) and _ID.fullmatch(str(r.get("id") or ""))][:MAX_CUSTOM]}


def _title(t):
    return re.sub(r"\s+", " ", str(t or "")).strip()[:60]


def save(body):
    """Checks and stores what the admin sent: {kind, order, hidden, custom}. Returns the stored config."""
    cur = config()
    kind = body.get("kind") if body.get("kind") in discover.KINDS else None
    if kind and isinstance(body.get("order"), list):
        cur["order"][kind] = [i for i in body["order"] if isinstance(i, str) and _ID.fullmatch(i)][:80]
    if isinstance(body.get("hidden"), list):
        cur["hidden"] = sorted({i for i in body["hidden"] if isinstance(i, str) and _ID.fullmatch(i)})[:80]
    if isinstance(body.get("custom"), list):
        out = []
        for r in body["custom"][:MAX_CUSTOM]:
            if not isinstance(r, dict) or r.get("kind") not in ("movie", "show", "anime"):
                continue
            f = dsclist.clean({k: v[0] for k, v in parse_qs(str(r.get("q") or "")[:600]).items()}, r["kind"])
            f.pop("src", None)
            rid = str(r.get("id") or "")
            if not _ID.fullmatch(rid) or not rid.startswith("c:"):
                rid = "c:%x" % int(time.time() * 1000 + len(out))
            out.append({"id": rid, "title": _title(r.get("title")) or "My row", "kind": r["kind"],
                        "q": dsclist.as_query(dict(f, src="discover"))[:600]})
        cur["custom"] = out
    if body.get("reset"):
        cur = {"order": {}, "hidden": [], "custom": cur["custom"] if body.get("keep_custom") else []}
    with lock:
        s = load_settings()
        s["discover_rows"] = cur
        save_settings(s)
    return cur


def _people():
    res = tmdb.tmdb_get("/trending/person/week", language="en-US").get("results") or []
    out = []
    for p in res:
        if not isinstance(p, dict) or not isinstance(p.get("id"), int) or not p.get("name") or p.get("adult"):
            continue
        path = p.get("profile_path") or ""
        out.append({"name": str(p["name"])[:80], "role": {"Acting": "Actor", "Directing": "Director", "Writing": "Writer"}.get(p.get("known_for_department"), str(p.get("known_for_department") or "")[:30]),
                    "photo": "/api/tmdb-img?p=" + path if discover._POSTER.fullmatch(path) else ""})
    return out[:20]


def _custom_items(r, region, wregion):
    f = dsclist.clean({k: v[0] for k, v in parse_qs(r["q"]).items()}, r["kind"])
    items, _, _ = dsclist.grid(r["kind"], f, 1, region, wregion)
    return items


def extra_rows(kind, who, have, region="", wregion=""):
    """The rows that come on top of discover.page: Collections, People and the admin's own rows."""
    from . import colls
    rows = []
    if kind in ("all", "movie") and tmdb.key():
        cs = [c for c in colls.movie_collections(who, by_hand=False) if not c.get("complete")]
        cs.sort(key=lambda c: (not c.get("upcoming"), -c.get("owned", 0)))
        rows.append({"id": "collections", "type": "piles", "title": "Collections", "note": "with a part you don't have yet", "more": "", "seeall": "#/discover/more/collections",
                     "items": [{"id": c["id"], "name": c["name"], "owned": c["owned"], "total": c["total"], "posters": c.get("posters") or [],
                                "next": c.get("next")} for c in cs[:20]]})
    if kind == "anime":
        fr = [f for f in colls.anime_franchises(who) if isinstance(f, dict) and f.get("owned", 0) < f.get("total", 0)]
        rows.append({"id": "franchises", "type": "piles", "title": "Franchises", "note": "with entries you don't have yet", "more": "", "seeall": "#/discover/more/franchises",
                     "items": [{"id": f["id"], "name": f["name"], "owned": f.get("owned", 0), "total": f.get("total", 0), "posters": f.get("posters") or [],
                                "next": f.get("next")} for f in fr[:20]]})
    if kind in ("all", "movie", "show") and tmdb.key():
        rows.append({"id": "people", "type": "people", "title": "People", "note": "popular this week", "more": "", "seeall": "#/discover/more/people",
                     "items": discover._cached("people", _people, PEOPLE_TTL) or []})
    for r in config()["custom"]:
        if kind not in ("all", r["kind"]) or (r["kind"] != "anime" and not tmdb.key()):
            continue
        items = discover._cached("custom:%s:%s:%s:%s" % (r["id"], r["q"], region, wregion), lambda r=r: _custom_items(r, region, wregion)) or []
        rows.append({"id": r["id"], "type": "posters", "title": r["title"], "note": "", "more": "", "list": r["kind"] + "/list/" + r["q"],
                     "custom": True, "items": [discover.decorate(i, have) for i in items][:40]})
    return [r for r in rows if r["items"]]


def arrange(kind, rows, editing=False):
    """The admin's order and hidden rows. Rows not in the saved order keep their place after the ones that are.
    editing (admins in Edit rows): hidden rows stay, marked."""
    c = config()
    order = c["order"].get(kind) or []
    pos = {rid: n for n, rid in enumerate(order)}
    rows = sorted(enumerate(rows), key=lambda x: (pos.get(x[1]["id"], len(order) + x[0])))
    out = []
    for _, r in rows:
        if r["id"] in c["hidden"]:
            if not editing:
                continue
            r = dict(r, hidden=True)
        out.append(r)
    return out


MORE = ("people", "collections", "franchises")


def _person(p):
    path = p.get("profile_path") or ""
    return {"name": str(p["name"])[:80], "role": {"Acting": "Actor", "Directing": "Director", "Writing": "Writer"}.get(p.get("known_for_department"), str(p.get("known_for_department") or "")[:30]),
            "photo": "/api/tmdb-img?p=" + path if discover._POSTER.fullmatch(path) else ""}


def more(what, who, q="", page=1):
    """0.8.17: the page behind See all › of Collections, People and Franchises, with a search.
    People and collections searched on TMDB (the words are only sent as a query value); without words, the people of
    the week (pages) and the library's collections; franchises: the library's anime franchises, filtered here."""
    from . import colls
    q = " ".join(str(q or "").split())[:80]
    if what == "franchises":
        fr = [f for f in colls.anime_franchises(who) if isinstance(f, dict) and (not q or q.lower() in str(f.get("name", "")).lower())]
        fr.sort(key=lambda f: (f.get("owned", 0) >= f.get("total", 0), str(f.get("name", ""))))
        return {"items": [{"id": f["id"], "name": f["name"], "owned": f.get("owned", 0), "total": f.get("total", 0), "posters": f.get("posters") or [], "next": f.get("next")} for f in fr], "pages": 1}
    if not tmdb.key():
        return {"items": [], "pages": 1, "tmdb": False}
    if what == "people":
        r = tmdb.tmdb_get("/search/person" if q else "/trending/person/week", language="en-US", include_adult="false", page=page, **({"query": q} if q else {}))
        items = [_person(p) for p in r.get("results") or [] if isinstance(p, dict) and p.get("name") and not p.get("adult")]
        return {"items": items, "pages": min(int(r.get("total_pages") or 1), 20)}
    if q:   # collections
        r = tmdb.tmdb_get("/search/collection", language="en-US", include_adult="false", query=q, page=page)
        items = []
        for c in r.get("results") or []:
            if not isinstance(c, dict) or not isinstance(c.get("id"), int) or not c.get("name"):
                continue
            path = c.get("poster_path") or ""
            items.append({"id": "m%d" % c["id"], "name": str(c["name"])[:100], "owned": None, "total": None,
                          "posters": ["/api/tmdb-img?p=" + path] if discover._POSTER.fullmatch(path) else [], "next": None})
        return {"items": items, "pages": min(int(r.get("total_pages") or 1), 20)}
    cs = colls.movie_collections(who)
    cs.sort(key=lambda c: (bool(c.get("complete")), not c.get("upcoming"), -c.get("owned", 0)))
    return {"items": [{"id": c["id"], "name": c["name"], "owned": c["owned"], "total": c["total"], "posters": c.get("posters") or [], "next": c.get("next")} for c in cs], "pages": 1}
