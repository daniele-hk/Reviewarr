"""0.8.13 Fix match (admins): a title the media servers gave without ids, or with the wrong ones, matched by
hand to an IMDb, TMDB or MyAnimeList entry. Kept in the data folder (match_override.json) under the title's stable
library key and applied after every scan (library.scan, after the keys are given), so it survives scans. The kind can
change (show <-> movie: a movie a server lists as a series loses its seasons and episodes, watched if any was).
"Back to the server's details" puts back what the server said (kept with the override as "was")."""
import os
import re

from .util import LIB_PATH, now, read_choices, read_json, write_json

PATH = os.path.join(os.path.dirname(LIB_PATH), "match_override.json")
SERVER_FIELDS = ("px", "jf", "em", "si")
KINDS = ("movie", "show")
IMDB = re.compile(r"\b(tt\d{5,12})\b")
TMDB_URL = re.compile(r"themoviedb\.org/(movie|tv)/(\d{1,9})")
MAL_URL = re.compile(r"myanimelist\.net/anime/(\d{1,9})")
PREFIXED = re.compile(r"(tmdb|mal)\s*[:#]?\s*(?:(movie|tv)\s*[/:]?\s*)?(\d{1,9})", re.I)
BARE = re.compile(r"(\d{1,9})")
WAS = ("title", "year", "imdb", "tmdb", "tvdb", "level", "genres", "eps_total", "eps_seen", "watched", "watched_at")


class NotFound(Exception):
    pass


def overrides():
    d = read_json(PATH, {})
    return d if isinstance(d, dict) else {}


def _write(d):
    write_json(PATH, d)


def parse(q):
    """('imdb', 'tt…') | ('tmdb', 'movie'|'tv'|None, id) | ('mal', id) | None, from a pasted link or id."""
    q = str(q or "").strip()[:300]
    m = IMDB.search(q)
    if m:
        return ("imdb", m.group(1))
    m = TMDB_URL.search(q)
    if m:
        return ("tmdb", m.group(1), int(m.group(2)))
    m = MAL_URL.search(q)
    if m:
        return ("mal", int(m.group(1)))
    m = PREFIXED.fullmatch(q)
    if m:
        return ("mal", int(m.group(3))) if m.group(1).lower() == "mal" else ("tmdb", (m.group(2) or "").lower() or None, int(m.group(3)))
    m = BARE.fullmatch(q)
    if m and int(m.group(1)) > 0:
        return ("tmdb", None, int(m.group(1)))
    return None


def _anime_guess(lang, genres):
    return lang == "ja" and "Animation" in (genres or [])


def _mal_of_imdb(imdb):
    if not imdb:
        return 0
    try:
        from . import mal
        return int(mal.load_ids(download=False)["imdb"].get(imdb) or 0)
    except Exception:  # noqa: BLE001
        return 0


def _from_tmdb(kind, tid):
    from . import tmdb
    if kind == "movie":
        d = tmdb.movie_info(tid)
        if not d or not d.get("title"):
            return None
        return {"kind": "movie", "title": d["title"], "year": d.get("year"), "tmdb": str(tid), "imdb": d.get("imdb") or "",
                "tvdb": "", "genres": d.get("genres") or [], "lang": d.get("lang") or ""}
    d = tmdb.tv_info(tid)
    if not d or not d.get("name"):
        return None
    first = str(d.get("first") or "")
    return {"kind": "show", "title": d["name"], "year": int(first[:4]) if first[:4].isdigit() else None, "tmdb": str(tid),
            "imdb": tmdb.tv_imdb(tid), "tvdb": tmdb.tv_tvdb(tid), "genres": d.get("genres") or [], "lang": d.get("lang") or ""}


def lookup(q, hint="movie"):
    """What a pasted link or id names: {kind, title, year, tmdb, imdb, tvdb, mal, anime, genres, source}. Raises
    NotFound with a message for the page."""
    from . import tmdb
    p = parse(q)
    if not p:
        raise NotFound("Paste an IMDb, TMDB or MyAnimeList link, or the id (tt…, a number, mal:123).")
    if p[0] in ("imdb", "tmdb") and not tmdb.key():
        raise NotFound("TMDB is not set up (Settings › Integrations): it gives the title's details.")
    found = None
    if p[0] == "imdb":
        r = tmdb.tmdb_get("/find/" + p[1], external_source="imdb_id")
        mv, tv = r.get("movie_results") or [], r.get("tv_results") or []
        order = [("movie", mv), ("tv", tv)] if hint == "movie" or not tv else [("tv", tv), ("movie", mv)]
        for kind, rows in order:
            if rows and str(rows[0].get("id", "")).isdigit():
                found = _from_tmdb(kind, int(rows[0]["id"]))
                if found:
                    found["imdb"] = found["imdb"] or p[1]
                    break
        if not found:
            raise NotFound("TMDB does not know %s." % p[1])
    elif p[0] == "tmdb":
        kinds = [p[1]] if p[1] else (["movie", "tv"] if hint == "movie" else ["tv", "movie"])
        for kind in kinds:
            try:
                found = _from_tmdb(kind, p[2])
            except Exception:  # noqa: BLE001  a 404 for one kind: the other one
                found = None
            if found:
                break
        if not found:
            raise NotFound("TMDB has no %s %d." % ({"movie": "movie", "tv": "show"}.get(p[1], "title"), p[2]))
    if found:
        found["mal"] = _mal_of_imdb(found["imdb"])
        found["anime"] = bool(found["mal"]) or _anime_guess(found.get("lang"), found["genres"])
        found["source"] = p[0]
        return found
    from . import mal
    d = mal.get(p[1])
    if not d or not d.get("title"):
        raise NotFound("MyAnimeList has no entry %d." % p[1])
    kind = "movie" if d.get("type") == "Movie" else "show"
    ids = {}
    try:
        ids = mal.load_ids(download=False)
    except Exception:  # noqa: BLE001
        pass
    imdb = next((k for k, v in (ids.get("imdb") or {}).items() if v == p[1]), "")
    tvdb = str((ids.get("mal2tvdb") or {}).get(p[1]) or "") if kind == "show" else ""
    tid = ""
    try:
        if tmdb.key():
            if kind == "show" and tvdb:
                tid = tmdb.tv_from_tvdb(tvdb)
            elif imdb:
                rows = tmdb.tmdb_get("/find/" + imdb, external_source="imdb_id").get("movie_results" if kind == "movie" else "tv_results") or []
                tid = str(rows[0]["id"]) if rows and str(rows[0].get("id", "")).isdigit() else ""
            elif kind == "movie":
                hit = tmdb.movie_search(d.get("title_en") or d["title"], d.get("year"))
                tid = str(hit[0][0]) if hit else ""
            if kind == "show" and tid and not imdb:
                imdb = tmdb.tv_imdb(tid)
    except Exception:  # noqa: BLE001  the MyAnimeList match alone is still useful
        tid = tid or ""
    return {"kind": kind, "title": d.get("title_en") or d["title"], "year": d.get("year"), "tmdb": str(tid or ""),
            "imdb": imdb, "tvdb": tvdb, "mal": p[1], "anime": True, "genres": d.get("genres") or [], "source": "mal"}


# ---------------------------------------------------------------- applying the overrides to the library
def _snapshot(items, key):
    i = items[key]
    kids = [dict(c) for c in items.values() if c.get("show_key") == key] if i["level"] == "show" else []
    return {n: i.get(n) for n in WAS}, kids


def _apply_one(items, key, rec, snapshot=True):
    i = items[key]
    if snapshot:
        rec["was"], rec["kids"] = _snapshot(items, key)
    for n in ("imdb", "tmdb"):
        i[n] = rec.get(n) or ""
    i["tvdb"] = rec.get("tvdb") or "" if rec["level"] == "show" else ""
    if rec.get("title"):
        i["title"] = rec["title"]
    if rec.get("year"):
        i["year"] = rec["year"]
    if rec.get("genres") and not i.get("genres"):
        i["genres"] = list(rec["genres"])
    if i["level"] == "show" and rec["level"] == "movie":   # a movie a server lists as a series: its episodes go
        kids = [c for c in items.values() if c.get("show_key") == key]
        eps = [c for c in kids if c["level"] == "episode"]
        i["watched"] = bool(i.get("watched") or any(c.get("watched") for c in eps))
        i["watched_at"] = max([i.get("watched_at") or ""] + [c.get("watched_at") or "" for c in eps])
        for c in kids:
            items.pop(c["key"], None)
        for n in ("eps_total", "eps_seen"):
            i.pop(n, None)
        i["level"] = "movie"
    elif i["level"] == "movie" and rec["level"] == "show":
        i.update(level="show", eps_total=0, eps_seen=0, watched=bool(i.get("watched")))
    i["fixed"] = rec.get("imdb") or ("tmdb %s" % rec["tmdb"] if rec.get("tmdb") else "mal %s" % rec.get("mal"))


def _locate(items, key, rec):
    """The title an override belongs to: its key, else (keys given again by another order of servers, or the fixed
    copy joined the same title of another server: 0.8.14) the same server copy."""
    if key in items and items[key]["level"] in KINDS and _is_copy(items[key], rec):
        return key
    ids = rec.get("ids") or {}
    levels = {rec.get("from", rec["level"]), rec["level"]}
    for k, i in items.items():
        if i["level"] in levels and any(ids.get(f) and str(i.get(f) or "") == str(ids[f]) for f in SERVER_FIELDS):
            return k
    return key if key in items and items[key]["level"] in KINDS else None


def _is_copy(i, rec):
    """The title still holds the server copy the override was made on (or the override knows no server id)."""
    ids = rec.get("ids") or {}
    return not any(ids.get(f) for f in SERVER_FIELDS) or any(ids.get(f) and str(i.get(f) or "") == str(ids[f]) for f in SERVER_FIELDS)


def apply_raw(field, its):
    """0.8.14: before the servers are joined (library.scan), each override on its own server's copy (found by that
    server's id), so the fixed title joins the same title of the other servers by the fixed IMDb / TMDB id and keeps
    one key: a fixed copy left apart from the others could take the other's key at the next scan, or a "series" with
    no ids could be folded into the movie it is. Returns how many were applied."""
    d = overrides()
    n = 0
    for rec in d.values():
        if not isinstance(rec, dict) or rec.get("level") not in KINDS:
            continue
        v = str((rec.get("ids") or {}).get(field) or "")
        if not v:
            continue
        levels = {rec.get("from", rec["level"]), rec["level"]}
        hit = next((k for k, i in its.items() if i.get("level") in levels and str(i.get(field) or "") == v), None)
        if hit:
            _apply_one(its, hit, rec, snapshot=False)
            n += 1
    return n


def apply(items):
    """After every scan (library.scan) and at Save: each override on the title it belongs to."""
    d = overrides()
    if not d:
        return
    changed = False
    for key, rec in list(d.items()):
        if not isinstance(rec, dict) or rec.get("level") not in KINDS:
            continue
        k = _locate(items, key, rec)
        if not k:
            continue
        if k != key:   # the title has another key now: the override follows it
            d.pop(key)
            d[k] = rec
            changed = True
        if items[k].get("fixed"):   # 0.8.14: already applied on its server's copy before the servers were joined
            continue
        _apply_one(items, k, rec)
        changed = True
    if changed:
        _write(d)


def public(key):
    """What the title page shows of an override, or None."""
    rec = overrides().get(str(key or ""))
    if not isinstance(rec, dict):
        return None
    return {"imdb": rec.get("imdb") or "", "tmdb": rec.get("tmdb") or "", "mal": rec.get("mal") or 0,
            "kind": rec.get("level"), "title": rec.get("title") or "", "year": rec.get("year")}


def save(key, q, kind, anime, who):
    """Matches a library title by hand; returns the found details."""
    from . import keys, library
    from .util import lock
    i = library.lib["items"].get(str(key or ""))
    if not i or i["level"] not in KINDS or i.get("manual") or i.get("external"):
        raise LookupError("Title not found")
    found = lookup(q, i["level"])
    with lock:
        known = read_choices(PATH).get(i["key"]) or {}
    level = kind if kind in KINDS else found["kind"]
    rec = {"imdb": found["imdb"], "tmdb": found["tmdb"], "tvdb": found["tvdb"] if level == "show" else "", "mal": found["mal"],
           "level": level, "title": found["title"], "year": found["year"], "genres": found["genres"],
           "from": known.get("from") or i["level"], "ids": known.get("ids") or {f: i[f] for f in SERVER_FIELDS if i.get(f)},
           "by": who, "at": now()}
    with lock:
        before = _refs(library.lib["items"], i["key"])
        if known:   # matched again: from the server's details, not from the earlier match
            _restore(library.lib["items"], i["key"], known)
        d = read_choices(PATH)
        d[i["key"]] = rec
        _apply_one(library.lib["items"], i["key"], rec)
        _write(d)
        library.finalize(library.lib["items"])
        library.lib["items"] = dict(library.lib["items"])   # new identity: the ref and IMDb indexes are built again
        library.save_lib()
        after = _refs(library.lib["items"], i["key"])
        # 0.9.8: what is under the new address already is of the title that has it (the other server's copy, or one somebody
        # reviewed): Back to the server's details leaves it there. Matched again: the same for the match of before
        moved = {before[k]: r for k, r in after.items() if k in before}
        there = keys.rows_at(r for a, r in moved.items() if r != a)
        if moved.get(before[i["key"]]) == before[i["key"]]:   # the same address as before
            there = known.get("there") or {}
        rec["there"] = there
        _write(d)
    keys.move_refs(moved, stay=known.get("there"), taken=_others(library.lib["items"], i["key"]))
    _after(i["key"], anime if anime is not None else found["anime"], found["mal"], set_anime=True)
    if _twin(library.lib["items"], i["key"]):   # 0.8.14: another server's copy of the same title: a scan joins them
        try:
            from .settings import load_settings
            if library.media_configured():   # no server set up: nothing to scan
                library.start_scan(bool(load_settings()["schedule"]["include_episodes"]), "fix match")
        except Exception:  # noqa: BLE001  the next scan does it anyway
            pass
    return dict(found, kind=level)


def _refs(items, key):
    """{key: ref} of a title and of its seasons and episodes: what a review of each hangs on."""
    return {k: c["ref"] for k, c in items.items() if (k == key or c.get("show_key") == key) and c.get("ref")}


def _others(items, key):
    return {c["ref"] for k, c in items.items() if k != key and c.get("show_key") != key and c.get("ref")}


def _twin(items, key):
    """Another title of the library with the same level and IMDb or TMDB id as this one."""
    i = items.get(key) or {}
    ids = [(n, str(i.get(n))) for n in ("imdb", "tmdb") if i.get(n)]
    return any(k != key and c.get("level") == i.get("level") and any(str(c.get(n) or "") == v for n, v in ids)
               for k, c in items.items())


def _restore(items, key, rec):
    was = rec.get("was") or {}
    i = items.get(key)
    if not i:
        return
    for n in WAS:
        if n in was:
            if was[n] is None and n in ("eps_total", "eps_seen"):
                i.pop(n, None)
            else:
                i[n] = was[n]
    for c in rec.get("kids") or []:
        if isinstance(c, dict) and c.get("key") and c["key"] not in items:
            items[c["key"]] = c
    i.pop("fixed", None)


def reset(key):
    """Back to the server's details."""
    from . import keys, library, mal
    from .util import lock
    with lock:
        d = read_choices(PATH)
        rec = d.get(str(key or ""))
        if not isinstance(rec, dict):
            return False
        i = library.lib["items"].get(str(key))
        before = _refs(library.lib["items"], str(key))
        d.pop(str(key))
        _write(d)
        _restore(library.lib["items"], str(key), rec)
        library.finalize(library.lib["items"])
        library.lib["items"] = dict(library.lib["items"])
        library.save_lib()
        after = _refs(library.lib["items"], str(key))
        others = _others(library.lib["items"], str(key))
    keys.move_refs({before[k]: r for k, r in after.items() if k in before}, stay=rec.get("there"), taken=others)
    library.set_kind(str(key), None)
    if i and any(i.get(f) and not (rec.get("ids") or {}).get(f) for f in SERVER_FIELDS):
        # 0.8.14: the fixed copy had joined another server's copy of the title: a scan parts them again
        try:
            from .settings import load_settings
            if library.media_configured():   # no server set up: nothing to scan
                library.start_scan(bool(load_settings()["schedule"]["include_episodes"]), "fix match")
        except Exception:  # noqa: BLE001  the next scan does it anyway
            pass
    if rec.get("mal") and (mal.matches().get(str(key)) or {}).get("source") == "manual":
        mal.reset(str(key))
    return True


def _after(key, anime, mal_id, set_anime):
    from . import library, mal
    if set_anime:
        library.set_kind(key, bool(anime))
        library.save_lib()
    if mal_id:
        try:
            mal.set_match(key, mal_id, "manual")
        except Exception:  # noqa: BLE001
            pass
    try:   # a title added by hand that is this one now moves to the library
        from . import manual
        manual.absorb(library.lib["items"])
    except Exception:  # noqa: BLE001
        pass
