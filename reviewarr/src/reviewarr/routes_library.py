"""0.9.5 Library › Select: one change on many titles picked in Movies, Shows or Anime. Every route works on the signed-in
user's own data (tags, NEW marks, follows, their linked servers); moving a title between sections and keeping it from
Library care are for admins. Keys that are not titles this user can see are ignored."""
import csv
import io
import time

from flask import Blueprint, Response, jsonify

from . import care, manual, notify, omdb, watchlists, watchmark
from . import notes as qnotes
from .auth import admin_required, outbound, owner, too_often
from .db import db, tag_map
from .library import brief, lib, new_keys, reviewed_map, set_kinds, status_of
from .logs import log
from .routes import TAGS_PER_ITEM, _cell, _tag_clean, _with_filter_data
from .util import json_body, now

bp = Blueprint("libpick", __name__)

BULK_MAX = 5000     # titles in one request
SERVER_MAX = 10     # titles in one request that reaches the media servers; the page sends the next ones after the answer
SERVER_TIME = 20    # seconds: past them the request answers with what it did, and the page goes on from there
LEVELS = ("movie", "show")


def _picked(b, limit=BULK_MAX):
    """The movies and shows of the request, in its order: library titles and the user's own added by hand."""
    keys = b.get("keys")
    if not isinstance(keys, list):
        return []
    who, out, seen = owner(), [], set()
    for k in keys[:limit]:
        if not isinstance(k, str) or k in seen:
            continue
        seen.add(k)
        i = lib["items"].get(k) or manual.get(who, k)
        if i and i["level"] in LEVELS:
            out.append(i)
    return out


def _none():
    return jsonify(ok=False, msg="Select some titles first"), 400


@bp.post("/api/library/bulk")
def library_bulk():
    """{keys, action}: "tags" {add, remove}, "seen" (the NEW marks go), "follow" {on}. Nothing leaves Reviewarr."""
    b = json_body()
    action, items, who = b.get("action"), _picked(b), owner()
    if action not in ("tags", "seen", "follow"):
        return jsonify(ok=False, msg="Unknown change"), 400
    if not items:
        return _none()
    return {"tags": _tags, "seen": _seen, "follow": _follow}[action](who, items, b)


def _tags(who, items, b):
    add, rem = b.get("add") or [], b.get("remove") or []
    if not isinstance(add, list) or not isinstance(rem, list):
        return jsonify(ok=False, msg="Invalid change"), 400
    try:
        add, rem = [_tag_clean(t) for t in add[:TAGS_PER_ITEM]], {_tag_clean(t).lower() for t in rem[:200]}
    except ValueError as e:
        return jsonify(ok=False, msg=str(e)), 400
    tm, changed, skipped = tag_map(who), 0, 0
    with db() as c:
        for i in items:
            old, new, have = tm.get(i["ref"], []), [], set()
            for t in [t for t in old if t.lower() not in rem] + add:
                if t.lower() not in have:
                    have.add(t.lower())
                    new.append(t)
            if len(new) > TAGS_PER_ITEM:
                skipped += 1
            elif new != old:
                c.execute("DELETE FROM tags WHERE owner = ? AND ref = ?", (who, i["ref"]))
                c.executemany("INSERT INTO tags (owner, ref, tag) VALUES (?,?,?)", [(who, i["ref"], t) for t in new])
                changed += 1
        c.commit()
    return jsonify(ok=True, changed=changed, skipped=skipped)


def _seen(who, items, _b):
    """A show is NEW also for a new season or episode: their marks go with it."""
    keys, tops, rows = {i["key"] for i in items}, set(), []
    for k in new_keys(who)[0]:
        top = k if k in keys else lib["items"][k].get("show_key")
        if top in keys:
            tops.add(top)
            rows.append((who, k, now()))
    with db() as c:
        c.executemany("INSERT OR REPLACE INTO seen (owner, key, at) VALUES (?,?,?)", rows)
        c.commit()
    return jsonify(ok=True, changed=len(tops), skipped=0)


def _follow(who, items, b):
    if not isinstance(b.get("on"), bool):
        return jsonify(ok=False, msg="on must be true or false"), 400
    on, mine = b["on"], notify.follows(who)
    ids = {(f["kind"], n, str(f[n])) for f in mine for n in ("tmdb", "imdb") if f[n]}
    changed, skipped, msg = 0, 0, ""
    for i in items:
        have = any((i["level"], n, str(i.get(n))) in ids for n in ("tmdb", "imdb") if i.get(n))
        if have == on:
            continue   # nothing to change: a title already followed keeps its date and its rules
        try:
            notify.set_follow(who, i["level"], i.get("tmdb"), i.get("imdb"), i["title"], i.get("year"), "", i["key"], on)
            changed += 1
        except ValueError as e:
            skipped, msg = skipped + 1, str(e)
    return jsonify(ok=True, changed=changed, skipped=skipped, why=msg)


@bp.post("/api/library/bulk/servers")
@outbound
def library_bulk_servers():
    """{keys, action, on}: "watched" or "watchlist" on the servers this user linked, always with their own link. A few
    titles at a time: done = how many of the keys were dealt with, the page sends the others next."""
    b = json_body()
    action, on, keys, who = b.get("action"), b.get("on"), b.get("keys"), owner()
    if action not in ("watched", "watchlist") or not isinstance(on, bool):
        return jsonify(ok=False, msg="Unknown change"), 400
    if not isinstance(keys, list) or not keys:
        return _none()
    if too_often("library-bulk", 60, 60):
        return jsonify(ok=False, msg="Too many changes: try again in a minute."), 429
    t0, done, changed, same, skipped, why = time.monotonic(), 0, 0, 0, 0, []
    for k in keys[:SERVER_MAX]:
        if done and time.monotonic() - t0 > SERVER_TIME:
            break
        done += 1
        got = _picked({"keys": [k]})
        if not got:
            skipped += 1
            continue
        i = got[0]
        if action == "watched":
            if i.get("manual"):
                skipped += 1
                why.append("titles added by hand are marked on their own page")
                continue
            if status_of(i) == ("watched" if on else "unwatched"):
                same += 1   # marked again it would count as one more viewing on the server
                continue
            res = watchmark.mark(who, i, on)
        else:
            res = watchlists.set_on(who, i, on)
        if any(r["ok"] for r in res):
            changed += 1
        elif not res and action == "watchlist" and not on:
            same += 1
        else:
            skipped += 1
        why += ["%s: %s" % (r["name"], r["msg"]) for r in res if not r["ok"] and r["msg"]]
        if not res and (action == "watched" or on):
            why.append("not on a server you linked" if action == "watched" else "none of the servers you linked keeps a watchlist")
    if changed:
        what = ("watched" if on else "unwatched") if action == "watched" else "added to the watchlist" if on else "taken off the watchlist"
        log("app", "%s changed %d titles at once: %s" % (who, changed, what))
    return jsonify(ok=True, done=done, changed=changed, same=same, skipped=skipped, why=list(dict.fromkeys(why))[:3])


@bp.post("/api/library/bulk/admin")
@admin_required
@outbound
def library_bulk_admin():
    """{keys, action}: "kind" {anime} moves the titles to Anime or back to Movies / Shows, "spare" keeps them from
    Library care (which only looks after what came through Reviewarr: the others are never deleted anyway)."""
    b = json_body()
    action, who = b.get("action"), owner()
    items = [i for i in _picked(b) if not i.get("manual")]
    if action not in ("kind", "spare") or (action == "kind" and not isinstance(b.get("anime"), bool)):
        return jsonify(ok=False, msg="Unknown change"), 400
    if not items:
        return _none()
    if action == "kind":
        set_kinds([i["key"] for i in items], b["anime"])
        log("app", "%s moved %d titles to %s" % (who, len(items), "Anime" if b["anime"] else "Movies / Shows"))
        return jsonify(ok=True, changed=len(items), skipped=0)
    n = care.spare_keys(who, {i["key"] for i in items})
    if n is None:
        return jsonify(ok=False, msg="Radarr or Sonarr cannot be read now: try again later"), 502
    return jsonify(ok=True, changed=n, skipped=len(items) - n)


RATINGS = (("imdb", "IMDb"), ("rt", "Rotten Tomatoes"), ("popcorn", "Popcornmeter"), ("meta", "Metascore"), ("lb", "Letterboxd"),
           ("tmdb", "TMDB"), ("trakt", "Trakt"), ("mal", "MyAnimeList"), ("al", "AniList"))


@bp.post("/api/library/export")
def library_export():
    """The list of the picked titles as a CSV file: what the library shows about each, no files and no addresses."""
    items, who = _picked(json_body()), owner()
    if not items:
        return _none()
    tm, rv, nn, om = tag_map(who), reviewed_map(who), qnotes.counts(who), omdb.entries()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Title", "Year", "Type", "Status", "Last watched", "My rating"] + [n for _, n in RATINGS] + ["Genres", "Tags", "IMDb id", "TMDB id"])
    for i in items:
        d = _with_filter_data(brief(i, frozenset(), tm, rv), i, rv, nn, om)
        r = d["f"].get("r") or {}
        row = [d["title"], d["year"], "anime " + d["level"] if d["anime"] else d["level"], {"progress": "in progress"}.get(d["status"], d["status"]),
               (d["watched_at"] or "")[:10], d["my_rating"]] + [(r.get(k) or [None])[0] for k, _ in RATINGS]
        w.writerow([_cell(v) for v in row + [", ".join(d["genres"]), ", ".join(d["tags"]), i.get("imdb") or "", i.get("tmdb") or ""]])
    return Response("\ufeff" + buf.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=reviewarr-titles.csv"})
