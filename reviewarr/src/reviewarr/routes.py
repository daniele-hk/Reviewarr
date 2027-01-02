"""API used by every signed-in user: library, title pages, reviews, drafts, assistant, stats."""
import csv
import io
import json
import re
import threading
import zipfile

from flask import Blueprint, Response, jsonify, redirect, request, send_file

import os
import time
import urllib.error
import urllib.parse
from datetime import date, datetime, timedelta, timezone

from . import ai, arr, diary, emby, images, jellyfin, netguard, plex, room, silo
from . import notes as qnotes, shared
from .library import is_plex, media_configured, personal, plex_eps_seen, plex_watched, plex_watched_at  # viewing data of the Plex account: admins only
from .auth import admin_required, is_admin, outbound, outbound_slot, owner, tmdb_often, too_often
from .logs import log
from .db import REVIEW_COLS, db, get_review, review_rows, tag_map
from .library import any_item, kind_overrides, marks
from .library import (brief, children, crumbs_of, find, genres_of, img_url, is_told, lib, links_of, new_keys, own_backdrop, reviewed_map,
                      scan_age, scan_state, stale, start_scan, status_of)
from .settings import load_settings
from .tautulli import NOBODY, best_watched_at, item_plays, last_plays, tautulli_user, tautulli_users
from .tmdb import ONGOING, tmdb_cache, upcoming
from .util import CACHE_DIR, json_body, lock, now, read_json, safe_error, text, write_json

bp = Blueprint("main", __name__)
TAG_MAX, TAGS_PER_ITEM = 30, 20


def body():
    return json_body()


# --------------------------------------------------------------------------
# State and scanning
# --------------------------------------------------------------------------
@bp.get("/api/state")
def api_state():
    counts = {}
    for i in lib["items"].values():
        counts[i["level"]] = counts.get(i["level"], 0) + 1
    from .activity import _scan_copy
    from . import played
    scan_copy = _scan_copy()   # 0.8.14: never waits for the library lock (a scan holds it for seconds)
    adm = is_admin()
    if not adm and str(scan_copy.get("msg") or "").startswith("Scan complete"):
        # "· N newly watched, N rating changes" counts the admin's Plex account: only the total for others (audit 0.7.0)
        scan_copy["msg"] = scan_copy["msg"].split(" · ")[0]
    bg, ai_waiting = "", 0
    try:   # 0.8.7: requests waiting for an answer (the count on Discover), for admins and users who manage requests
        from . import reqs
        rp = reqs.perms(owner(), admin=adm)
        req_waiting, may_issue = reqs.counts(owner(), rp)["badge"], bool(rp["admin"] or rp.get("issues"))   # 0.8.8: ⚑ Report a problem
    except Exception:  # noqa: BLE001
        req_waiting, may_issue = 0, False
    if adm:   # 0.6.9: the dot next to the version (Background activity), admins only
        from . import activity, aikeys
        bg = activity.brief()
        ai_waiting = aikeys.waiting_count()   # 0.7.4: home AI servers waiting for an admin (the count on Settings)
    return jsonify(user=owner(), scan=scan_copy, scanned_at=lib["scanned_at"], seen_at=played.changed(owner(), adm), scan_age=scan_age(), counts=counts, stale=stale(),
                   plex=media_configured(), admin=adm, art=images.job_state(), bg=bg, ai_waiting=ai_waiting, req_waiting=req_waiting, may_issue=may_issue,
                   # 0.7.2: which media servers are set up (names only, never their address): Preferences › Title page button
                   servers=[n for n, m in (("plex", plex), ("jellyfin", jellyfin), ("emby", emby), ("silo", silo)) if m.configured()],
                   # 0.8.10: admins get "On your servers" on title pages; 0.8.16: who watched it from Tautulli too
                   srvhist=(adm and _hist_name()) or "",
                   srvinfo=adm and (bool(_hist_name()) or _arr_any()),
                   nowplaying=adm and _owns_server())


def _arr_any():
    from . import arr
    return arr.configured("radarr") or arr.configured("sonarr")


def _owns_server():
    """0.8.16: Media hub › Now playing is in the menu of the admins who own or run a media server."""
    from .nowplaying import owned_servers
    me = owner()
    return bool(me and owned_servers(me))


def _hist_name():
    """0.8.16: the viewing history that knows who watched a title ("Tracearr", "Tautulli"), or ""."""
    from .tracearr import source
    return {"tracearr": "Tracearr", "tautulli": "Tautulli"}.get(source(), "")


@bp.post("/api/scan")
@admin_required
def api_scan():
    """Admins only: the library is shared, and scheduled scans and Tautulli keep it up to date for everybody."""
    if not media_configured():
        return jsonify(ok=False, msg="Set up a media server first (Settings › Integrations)"), 400
    inc = bool(body().get("include_episodes", load_settings()["schedule"]["include_episodes"]))
    if not start_scan(inc, "manual"):
        return jsonify(ok=False, msg="A scan is already running"), 409
    return jsonify(ok=True)


# --------------------------------------------------------------------------
# Queue, home, library, search
# --------------------------------------------------------------------------
def queue_items(who, reviewed=None):
    """Fully watched movies and shows without a review (a rating alone is not one), most recently watched first."""
    reviewed = reviewed if reviewed is not None else reviewed_map(who)
    out = [i for i in lib["items"].values() if i["level"] in ("movie", "show") and status_of(i) == "watched" and not is_told(reviewed, i["ref"])]
    airing = _airing_shows({i["key"] for i in out if i["level"] == "show"})
    out = [i for i in out if i["key"] not in airing]
    from . import manual   # 0.8.3: the user's titles added by hand, watched and not reviewed
    mine = [i for i in manual.tops(who) if status_of(i) == "watched" and not is_told(reviewed, i["ref"])]
    # 0.9.1: watched elsewhere before the file arrived: still to review, though the servers say unwatched
    have = {i["key"] for i in out}
    for k, at in manual.kept(who):
        i = lib["items"].get(k)
        if i and i["level"] == "movie" and k not in have and not is_told(reviewed, i["ref"]):
            mine.append(dict(i, watched_at=at))
    lp = last_plays(tautulli_user())
    # the shared library items are never written: another user's request reads them at the same time (audit 0.8.0)
    out = [dict(i, _w=best_watched_at(i, lp)) for i in out] + [dict(i, _w=i.get("watched_at") or "") for i in mine]
    out.sort(key=lambda i: (i["_w"], i["label"].lower()), reverse=True)
    return out


def _airing_shows(keys):
    """0.8.15: the shows (of keys) whose latest season is still airing for TMDB: every episode out is watched, but
    the season is not over, so it is not asked to review yet. Without TMDB data a show is never held back."""
    if not keys:
        return set()
    from .tmdb import season_airing
    last = {}
    for i in lib["items"].values():
        if i["level"] == "season" and i.get("show_key") in keys and isinstance(i.get("season"), int) and i["season"] > 0:
            if i["season"] > (last.get(i["show_key"]) or {}).get("season", 0):
                last[i["show_key"]] = i
    out = set()
    for k, s in last.items():
        try:
            if season_airing(s):
                out.add(k)
        except Exception:  # noqa: BLE001  never hides the queue
            continue
    return out


def _draft_of(who, ref):
    with db() as c:
        d = c.execute("SELECT title, body, notes, rating, updated, shared, spoilers FROM drafts WHERE owner = ? AND ref = ?", (who, ref)).fetchone()
    return dict(zip(("title", "body", "notes", "rating", "updated", "shared", "spoilers"), d)) if d else None


def _start(*texts):
    """The first words of a draft, on one line: its text, else its title, else the notes (0.9.7, Home › Continue writing)."""
    return next((s for s in (" ".join((t or "")[:600].split())[:160] for t in texts) if s), "")


def draft_rows(who):
    with db() as c:
        rows = c.execute("SELECT ref, item_key, label, level, title, body, notes, rating, updated FROM drafts WHERE owner = ? "
                         "ORDER BY updated DESC", (who,)).fetchall()
    out = []
    for ref, key, label, level, title, text, notes, rating, updated in rows:
        if not (title or text or notes):
            continue   # 0.9.6: only a rating: nothing to go on writing, it is in To review › Rated
        i = find(key, ref, listed=True)
        out.append({"ref": ref, "key": i["key"] if i else key, "label": i["label"] if i else label, "level": level,
                    "title": title or "", "chars": len(text or ""), "start": _start(text, title, notes), "has_notes": bool(notes), "rating": rating,
                    "updated": updated, "poster": img_url(i) if i else "", "of": ""})
    with db() as c:   # 0.9.6: a second review, or changes to an earlier one
        more = c.execute("SELECT d.ref, d.target, d.title, d.body, d.notes, d.rating, d.updated, r.plex_key, r.label, r.level FROM draft_more d "
                         "JOIN reviews r ON r.owner = d.owner AND r.ref = d.ref WHERE d.owner = ? AND (d.title != '' OR d.body != '' OR d.notes != '')", (who,)).fetchall()
    for ref, target, title, text, notes, rating, updated, key, label, level in more:
        i = find(key, ref, listed=True)
        out.append({"ref": ref, "key": i["key"] if i else key, "label": i["label"] if i else label, "level": level, "title": title, "chars": len(text), "start": _start(text, title, notes),
                    "has_notes": bool(notes), "rating": rating, "updated": updated, "poster": img_url(i) if i else "", "of": "again" if target == "again" else "older"})
    return sorted(out, key=lambda d: d["updated"] or "", reverse=True)


def arrivals(limit="", most=None):
    """0.9.9: [(when, movie or show)] that reached the library, the last arrived first; a show also when one of its seasons
    or episodes did. Opened, watched or not: they stay. limit: only what arrived from then on; most: only the first ones."""
    items = lib["items"]
    return [(at, items[k]) for at, k in marks()[1][:most] if at >= limit and k in items]


@bp.get("/api/new")
def api_new():
    """0.8.7: Home › Recently added › See all: every movie and show that reached the library in the last NEW_DAYS days;
    the ones this user has not opened yet carry their NEW mark (brief's "new")."""
    from .library import NEW_DAYS
    who = owner()
    reviews = reviewed_map(who)
    _, rolled = new_keys(who)
    tm = tag_map(who)
    limit = (datetime.now(timezone.utc) - timedelta(days=NEW_DAYS)).isoformat(timespec="seconds")
    last = arrivals(limit)
    return jsonify(items=[dict(brief(i, rolled, tm, reviews), arrived=at) for at, i in last[:600]], total=len(last), days=NEW_DAYS)


@bp.get("/api/home")
def api_home():
    who = owner()
    reviews = reviewed_map(who)
    _, rolled = new_keys(who)
    tm = tag_map(who)
    q = queue_items(who, reviews)
    lp_user = tautulli_user()
    lp = last_plays(lp_user)
    recent = []
    for r in sorted((r for r in reviews.values() if r["told"]), key=lambda r: r["updated"] or "", reverse=True)[:7]:   # the featured one + 6
        i = find(r["plex_key"], r["ref"], listed=True)
        recent.append({"ref": r["ref"], "key": i["key"] if i else "", "label": r["label"], "title": r["title"], "rating": r["rating"],
                       "updated": r["updated"], "poster": img_url(i) if i else "", "level": r["level"],
                       "excerpt": diary.excerpt(r["body"], 240), "backdrop": img_url(i, "backdrop") if i else ""})
    from .recap import home_box
    from .stats import month_summary
    try:   # 0.9.9: Home never waits for Radarr, Sonarr or TMDB (after an update nothing is kept yet): the page asks coming alone
        with netguard.kept_only() as k:
            coming, later = home_coming(who), k.stale
    except netguard.Busy:
        coming, later = [], True
    return jsonify(queue=[dict(brief(i, rolled, tm, reviews), watched_at=best_watched_at(i, lp)) for i in q[:30]], queue_n=len(q), start="" if q else start_hint(who),
                   drafts=draft_rows(who)[:30], recent=recent, coming=coming, coming_later=later, calendar_sources=calendar_sources(),
                   new=[brief(i, rolled, tm, reviews) for _at, i in arrivals(most=40)], reviews_n=sum(r["told"] for r in reviews.values()), scanned_at=lib["scanned_at"], library_n=len(lib["items"]),
                   month=month_summary(who, lp_user, list(reviews.values())), recap=home_box(who))


def home_coming(who):
    today = date.today()
    return mark_followed(calendar_events(today, today + timedelta(days=13), user_regions(who)), who)[:40]


@bp.get("/api/home/coming")
def api_home_coming():
    """Coming up of Home, when /api/home had nothing kept to show or only an old copy."""
    return jsonify(ok=True, coming=home_coming(owner()))


def calendar_sources():
    from .tmdb import key as tmdb_key
    return {"radarr": arr.configured("radarr"), "sonarr": arr.configured("sonarr"), "tmdb": bool(tmdb_key())}


def user_regions(who):
    from .db import get_prefs
    from .tmdb import COUNTRIES
    r = get_prefs(who).get("regions") or {}
    return {k: r.get(k) if r.get(k) in COUNTRIES else "" for k in ("cinema", "digital")}


def calendar_events(start, end, regions=None):
    """Radarr and Sonarr releases, plus next episodes from TMDB for shows you follow when Sonarr is not connected."""
    ev = arr.events(start, end, regions)
    if not arr.configured("sonarr"):
        for i in lib["items"].values():
            e = tmdb_cache["shows"].get(i.get("imdb")) if i["level"] == "show" and i.get("imdb") else None
            if not e or e.get("status") not in ONGOING or status_of(i) == "unwatched" or not e.get("next"):
                continue
            try:
                d = date.fromisoformat(e["next"])
            except ValueError:
                continue
            if start <= d <= end:
                ep = e.get("next_ep") or {}
                sub = "S%02dE%02d" % (ep.get("season") or 0, ep.get("episode") or 0) + (" · " + ep["name"] if ep.get("name") else "")
                ev.append({"date": d.isoformat(), "kind": "episode", "title": i["title"], "sub": sub, "source": "tmdb", "key": i["key"],
                           "have": False, "imdb": i["imdb"]})
    for e in ev:
        item = lib["items"].get(e.get("key") or "")
        e["poster"] = img_url(item) if item else e.get("arr_poster") or ""   # not in the library yet: Radarr / Sonarr's poster
        if item and not e.get("overview"):
            e["overview"] = arr.plot(item.get("summary"))
        if item and not e.get("trailer") and isinstance(item.get("trailer"), dict) and e["kind"] == "movie":
            e["trailer"] = arr.youtube_id(item["trailer"].get("key"))   # a show's own trailer is only the last resort (trailers.py)
        if item and item.get("anime"):
            e["anime"] = True
        # "up to date / N behind": only for shows you are watching now (an episode in the last 30 days)
        if item and e["kind"] == "episode" and item["level"] == "show" and item.get("eps_total"):
            recent = (date.today() - timedelta(days=30)).isoformat()
            if (plex_watched_at(item))[:10] >= recent:
                e["behind"] = max(0, int(item["eps_total"]) - int(plex_eps_seen(item)))
        if not item and e["kind"] == "movie" and e.get("source") == "radarr" and str(e.get("tmdb") or "").isdigit():
            e["key"] = "tmdb:movie:%s" % e["tmdb"]   # in Radarr: its page opens from TMDB data until it reaches the library
    ev.sort(key=lambda e: (e["date"], e["kind"] != "episode", e["title"].lower()))
    return ev


def title_trailer(item, show, links):
    """0.6.8: a Trailer button on every title page (movie, show, season, episode), from the same cache as the calendar
    (a season gets its own trailer, anime AniList's first), shown with the other buttons at once. Never looked up inside
    the request: the library is looked up ahead in the background (trailers.warm_tick); a title not there yet is queued."""
    from . import trailers
    from .auth import owner
    from .library import add_trailer
    if any(lk["id"] == "trailer" for lk in links):
        return
    reg = user_regions(owner())
    try:
        key, alt = trailers.for_title(item, show, reg.get("digital") or reg.get("cinema") or "")
    except Exception:  # noqa: BLE001  a trailer is a bonus: never break the page
        return
    add_trailer(links, key, alt)


def calendar_trailers(events, day=""):
    """0.6.7: a trailer for every release, read from the cache; what is missing is looked up in the background, only for
    the day the Day view shows (day=''): no lookups, the lookup ids are just dropped)."""
    from . import trailers
    from .auth import owner
    reg = user_regions(owner())
    pending = trailers.attach(events, day, reg.get("digital") or reg.get("cinema") or "") if day else 0
    for e in events:   # the lookup ids stay on the server
        for k in ("tvdb", "tmdb_tv", "episode"):
            e.pop(k, None)
    return pending


def mark_followed(events, who):
    """Adds followed = True/False to calendar entries (shows by IMDb id or library key, movies by TMDB id)."""
    from .notify import follows
    fl = follows(who)
    movies = {f["tmdb"] for f in fl if f["kind"] == "movie" and f["tmdb"]}
    shows = {f["imdb"] for f in fl if f["kind"] == "show" and f["imdb"]} | {f["key"] for f in fl if f["kind"] == "show" and f["key"]}
    show_tmdb = {f["tmdb"] for f in fl if f["kind"] == "show" and f["tmdb"]}
    for e in events:
        if e["kind"] == "movie":
            e["followed"] = str(e.get("tmdb") or "") in movies
        else:
            item = lib["items"].get(e.get("key") or "")
            e["followed"] = bool((e.get("imdb") and e["imdb"] in shows) or (item and (item["key"] in shows or str(item.get("tmdb") or "-") in show_tmdb)))
    return events


@bp.get("/api/calendar")
def api_calendar():
    try:
        start = date.fromisoformat(request.args.get("start") or date.today().isoformat())
        days = min(max(int(request.args.get("days") or 42), 1), 62)
        end = start + timedelta(days=days - 1)
        start - timedelta(days=366), end + timedelta(days=366)   # the first and the last year there are: nothing around them
    except (ValueError, OverflowError):
        return jsonify(ok=False, msg="Invalid date"), 400
    events = mark_followed(calendar_events(start, end, user_regions(owner())), owner())
    want = request.args.get("trailers") or ""   # the day on screen in the Day view (YYYY-MM-DD)
    pending = calendar_trailers(events, want if re.fullmatch(r"\d{4}-\d{2}-\d{2}", want) else "")
    return jsonify(events=events, trailers_pending=pending,
                   sources=calendar_sources(), regions=user_regions(owner()),
                   errors={k: v for k, v in arr.errors.items()})


@bp.get("/api/library")
def api_library():
    cat = request.args.get("cat", "movie")
    who = owner()

    def wanted(i):
        if cat == "anime":
            return i["level"] in ("movie", "show") and bool(i.get("anime"))
        return i["level"] == cat and not i.get("anime")
    _, rolled = new_keys(who)
    tm = tag_map(who)
    rv = reviewed_map(who)
    nn = qnotes.counts(who)
    from . import manual   # 0.8.3: the user's own titles added by hand, in their section
    from . import omdb
    om = omdb.entries()
    out = [_with_filter_data(brief(i, rolled, tm, rv), i, rv, nn, om) for i in list(lib["items"].values()) + manual.tops(who, cat) if wanted(i)]
    out.sort(key=lambda x: x["label"].lower())
    if request.args.get("slim") == "1":   # 0.9.5: what the page asks; "have" is only compared
        from . import slimlist
        return jsonify(slimlist.answer(out, cat, request.args.get("have", "")))
    return jsonify(items=out)


@bp.post("/api/library/plots")
def api_library_plots():
    """0.9.6 the start of the plots, for the rows of the Library list: only the titles on the page, read when the list is open."""
    keys = json_body().get("keys")
    if not isinstance(keys, list) or len(keys) > 400 or not all(isinstance(k, str) and len(k) <= 80 for k in keys):
        return jsonify(ok=False, msg="Titles expected"), 400
    from . import arr, manual
    own = {i["key"]: i for i in manual.tops(owner())}
    found = ((k, lib["items"].get(k) or own.get(k)) for k in keys)
    return jsonify(ok=True, plots={k: arr.plot(i.get("summary"), 420) for k, i in found if i})


def _with_filter_data(d, i, rv, nn, om=None):
    """0.8.3 the library's custom filters and rating sorts: every rating from the MDBList cache (the media server's IMDb
    when MDBList has none), the Details facts, where the user posted the review and the number of quick notes."""
    from . import mdblist
    f = mdblist.filter_data(i)
    imdb = (i.get("aud") or {}).get("imdb")
    if isinstance(imdb, (int, float)) and not isinstance(imdb, bool) and 0 < imdb <= 10 and "imdb" not in f.get("r", {}):
        f.setdefault("r", {})["imdb"] = [round(float(imdb), 1), None]
    if om:   # 0.8.19: the awards, and the ratings still missing
        from . import omdb
        f = omdb.fill(f, i, om)
    r = rv.get(i["ref"])
    if r and r.get("posted"):
        f["posted"] = r["posted"]
    if nn.get(i["ref"]):
        f["notes"] = nn[i["ref"]]
    if i.get("manual"):
        f["manual"] = True
    d["f"] = f
    return d


@bp.get("/api/queue")
def api_queue():
    who = owner()
    if request.args.get("count"):   # 0.9.6: only the number, for the badge of the menu
        return jsonify(n=len(queue_items(who)))
    _, rolled = new_keys(who)
    tm = tag_map(who)
    rv = reviewed_map(who)
    nn = qnotes.counts(who)
    with db() as c:   # 0.9.6 "rated": a rating without a review, saved or still in a draft
        half = {r[0] for r in c.execute("SELECT ref FROM drafts WHERE owner = ? AND rating IS NOT NULL", (who,))}
    half |= {ref for ref, r in rv.items() if r["rating"] is not None}
    out = [dict(brief(i, rolled, tm, rv), watched_at=i["_w"], notes=nn.get(i["ref"], 0), rated=i["ref"] in half) for i in queue_items(who, rv)]
    return jsonify(items=out, start="" if out else start_hint(who))


def start_hint(who):
    """0.9.6: why nothing this user watched shows, for the pages that would be empty: "server" (none is set up), "scan" (the
    library was never read), "link" (their account is not linked), "watch" (nothing watched yet); "" when something is."""
    from . import manual
    if any(status_of(i) == "watched" for i in list(lib["items"].values()) + manual.tops(who)) or manual.kept(who):
        return ""
    if not media_configured():
        return "server"
    if not lib["items"]:
        return "scan"
    return "watch" if personal() else "link"


def _people_named(q):
    """0.9.9: up to three directors and actors of the library whose name has these words; first the names that start with
    them (or a part of the name does), then who has more titles here. Nothing is asked outside: the names come with the titles."""
    found = {}
    for i in list(lib["items"].values()):
        if i["level"] not in ("movie", "show"):
            continue
        mine = set()   # somebody who directs and plays in the same title: one title
        for role, names in (("Director", i.get("directors")), ("Actor", i.get("actors"))):
            for name in names or []:
                low = name.lower()
                if q in low:
                    p = found.setdefault(low, {"name": name, "roles": {}, "count": 0})
                    p["roles"][role] = p["roles"].get(role, 0) + 1
                    if low not in mine:
                        mine.add(low)
                        p["count"] += 1
    rows = sorted(found.values(), key=lambda p: (not (" " + p["name"].lower()).count(" " + q), -p["count"], p["name"]))[:3]
    return [{"name": p["name"], "role": max(p["roles"], key=p["roles"].get), "count": p["count"],
             "img": "/api/person-img?name=" + urllib.parse.quote(p["name"][:120], safe="")} for p in rows]


@bp.get("/api/search")
def api_search():
    q = (request.args.get("q") or "").strip().lower()
    if len(q) < 2:
        return jsonify(titles=[], reviews=[], people=[])
    who = owner()
    rv = reviewed_map(who)
    hits = []
    from . import manual
    for i in list(lib["items"].values()) + manual.tops(who):
        if i["level"] not in ("movie", "show"):
            continue
        t = i["title"].lower()
        if q in t or q in i["label"].lower():
            hits.append((0 if t.startswith(q) else 1, len(t), i))
    hits.sort(key=lambda h: (h[0], h[1]))
    nn = qnotes.counts(who)
    titles = [dict(brief(h[2], reviewed=rv), notes=nn.get(h[2]["ref"], 0)) for h in hits[:10]]
    reviews = []
    for r in (x for x in rv.values() if x["told"]):
        if q in (r["title"] or "").lower() or q in (r["label"] or "").lower() or q in (r["body"] or "").lower():
            i = find(r["plex_key"], r["ref"], listed=True)
            reviews.append({"ref": r["ref"], "key": i["key"] if i else "", "label": r["label"], "title": r["title"], "rating": r["rating"],
                            "poster": img_url(i) if i else ""})
            if len(reviews) >= 6:
                break
    return jsonify(titles=titles, reviews=reviews, people=_people_named(q) if len(q) > 2 else [])


# --------------------------------------------------------------------------
# Title page
# --------------------------------------------------------------------------
def _tmdb_fallback(item, show, has_summary, has_genres, has_minutes):
    """0.8.14 TMDB as the common fallback: the plot, genres, length and year of a title page
    when no server gave them (a Silo season, a Jellyfin title with little metadata). Only when something is missing,
    from TMDB's own caches (days); {} without TMDB, without an id, or when TMDB does not answer."""
    from . import tmdb
    lv = item.get("level")
    if (has_summary and has_genres and (has_minutes or lv in ("show", "season")) and (item.get("year") or lv in ("season", "episode")))             or item.get("external") or not tmdb.key():
        return {}
    top = item if lv in ("movie", "show") else show or {}
    tid = str(top.get("tmdb") or "")
    if not tid.isdigit():
        return {}
    try:
        if lv == "movie":
            d = tmdb.movie_info(int(tid)) or {}
            return {"summary": d.get("overview") or "", "genres": d.get("genres") or [], "minutes": d.get("minutes"), "year": d.get("year")}
        if lv == "episode":
            if item.get("season") is None or item.get("episode") is None:
                return {}
            e = next((x for x in tmdb.tv_season(int(tid), int(item["season"])) if x["n"] == item["episode"]), None) or {}
            return {"summary": e.get("summary") or "", "minutes": e.get("minutes")}
        d = tmdb.tv_info(int(tid)) or {}
        first = str(d.get("first") or "")
        return {"summary": d.get("overview") or "", "genres": d.get("genres") or [],
                "year": int(first[:4]) if lv == "show" and first[:4].isdigit() else None}
    except Exception:  # noqa: BLE001  the page shows what the servers gave
        return {}


def _takes_rating(server, item):
    from .ratesync import takes
    return takes(server, item)


def _silo_rater(who):
    if not silo.configured():
        return None
    from .medialinks import silo_rater
    return silo_rater(who)


def _push_rating(me, item, rating):
    """Your rating to the servers where you have an account (0.8.13: also called as soon as a rating is picked in the
    editor, before the review is saved): Plex and Silo the number, Jellyfin and Emby Like / Dislike. (pushed, msgs)."""
    pushed, msgs = False, []
    want = bool(rating is not None and item)
    key = _push_key(me) if want and is_plex(item) else None
    if key is not None:
        if not key and item.get("rating") is not None and abs(float(item["rating"]) - rating) < 0.01:
            pushed = True
            msgs.append("already set on Plex")
        else:
            try:
                plex.rate(item["px"], rating, token=key or None)
                if not key:
                    item["rating"] = rating   # the server account's rating, kept in the library
                else:
                    from .ratesync import remember
                    remember(me, "plex", item["px"], rating)   # 0.8.14: Ratings sync sees it at once
                pushed = True
                msgs.append("rating set on Plex")
            except Exception as e:  # noqa: BLE001
                msgs.append(safe_error(e, "Plex rating not saved: "))
                log("app", "%s: %s" % (item["label"], msgs[-1]), "warn")
    from .ratesync import takes as _takes   # 0.8.14: Silo rates whole movies and shows only
    silo_ok = bool(want and _takes("silo", item))
    rater = _silo_rater(me) if silo_ok else None
    if silo_ok and not rater and silo.SERVER.configured():   # 0.8.13: say why, never silently nothing
        msgs.append("Silo rating not saved: link Silo in Settings › My servers first")
    if rater:   # 0.8.13: and on Silo, with the profile's own key, when Silo lets it set ratings
        try:
            silo.SERVER.set_rating(rater[0], rater[1], item["si"], rating)
            pushed = True
            msgs.append("rating set on Silo")
        except urllib.error.HTTPError as e:
            why = silo.problem_of(e)   # Silo's own short reason (its problem "code"), when it gives one
            msgs.append("Silo rating not saved: " + ("your link cannot set ratings (link Silo again)" if e.code in (401, 403) else "HTTP %d" % e.code)
                        + silo.short_reason(why))
            log("app", "%s: %s%s" % (item["label"], msgs[-1], " - Silo says: " + why if why else ""), "warn")
        except Exception as e:  # noqa: BLE001
            msgs.append(safe_error(e, "Silo rating not saved: "))
            log("app", "%s: %s" % (item["label"], msgs[-1]), "warn")
    for server in (_thumb_links(me, item) if want else []):   # 0.8.13: Like / Dislike on Jellyfin and Emby
        from . import medialinks as _ml
        th = ai.ai_prefs(me)
        likes = True if rating >= th["like_from"] else (False if rating <= th["dislike_upto"] else None)
        nm = _ml.NAMES[server]
        try:
            token, uid = _ml.link_token(me, server)
            _ml.MB[server].set_like(uid, token, jellyfin.device_of(me), item["jf" if server == "jellyfin" else "em"], likes)
            from .ratesync import remember
            remember(me, server, item["jf" if server == "jellyfin" else "em"], None if likes is None else 1.0 if likes else 0.0)
            pushed = True
            msgs.append(("Like" if likes else "Dislike" if likes is False else "no thumb") + " set on " + nm)
        except jellyfin.NoThumbs as e:
            msgs.append(str(e))
        except Exception as e:  # noqa: BLE001
            msgs.append(safe_error(e, nm + " thumb not saved: "))
            log("app", "%s: %s" % (item["label"], msgs[-1]), "warn")
    return pushed, msgs


def _thumb_links(who, item):
    """0.8.13: the servers among Jellyfin and Emby where this user has a link and the title is."""
    from .medialinks import thumb_servers
    have = thumb_servers(who)
    return [s for s, f in (("jellyfin", "jf"), ("emby", "em")) if s in have and (item or {}).get(f)]


def _push_key(who):
    """Whose rating a review sets on Plex (0.7.3): the user's own Plex link (its key), else '' = the server account
    (admins only, as before), else None = no rating push for this user."""
    if not plex.configured():
        return None
    from .medialinks import plex_key_of
    own = plex_key_of(who)
    if own:
        return own
    return "" if is_admin() else None


@bp.get("/api/item")
def api_item():
    who = owner()
    item = find(request.args.get("key"), request.args.get("ref"))
    review = get_review(item["ref"] if item else request.args.get("ref"), who)
    if item is None and review is None:
        return jsonify(found=False), 404
    draft = _draft_of(who, item["ref"] if item else review["ref"])
    p = ai.ai_prefs(who)
    from . import reviewstack
    common = dict(found=True, review=review, reviews=reviewstack.stack(who, review["ref"], review) if review else [], draft=draft,
                  more_drafts=reviewstack.drafts(who, review["ref"]) if review else {}, notes=qnotes.for_ref(who, item["ref"] if item else review["ref"]), can_push=bool(item and ((is_plex(item) and _push_key(who) is not None) or (_takes_rating("silo", item) and _silo_rater(who)) or _thumb_links(who, item))), push_default=p["push_rating"])
    from .db import get_prefs
    if shared.on():   # 0.9.7: what the others shared on this title, and who reads this user's new reviews
        mine = get_prefs(who)
        common["people"] = {"new": mine.get("share_new"), "ratings": mine.get("share_ratings") is True, "others": shared.others(who), "reviews": shared.of_title(item["ref"] if item else review["ref"], who)}
        from . import comments
        common["people"]["talk"] = comments.counts(r["sid"] for r in common["reviews"] if r["shared"])   # under the user's own
    if item is None:
        from . import reviewlinks
        common["posted_sites"] = reviewlinks.posted_sites(get_prefs(who))   # a review kept after the title left the library
        imdb = review["imdb"]
        links = [{"id": "imdb", "label": "IMDb", "url": "https://www.imdb.com/title/%s/" % imdb}] if imdb and review["level"] in ("movie", "show", "episode") else []
        return jsonify(in_library=False, key=review["plex_key"], level=review["level"], label=review["label"], title=review["label"],
                       ref=review["ref"], links=links, genres=review["genres"], crumbs=None, tags=tag_map(who).get(review["ref"], []),
                       children=[], poster="", backdrop="", **common)
    from .library import siblings
    common["siblings"] = siblings(item)   # previous / next season or episode, for the arrows on the banner
    _, rolled = new_keys(who)
    tm = tag_map(who)
    rv = reviewed_map(who)
    from .library import parent_of
    show = parent_of(item)   # 0.8.6: the show of a season or episode from Discover too
    from .notify import is_followed
    top = item if item["level"] in ("movie", "show") else show
    if top:
        on = is_followed(who, top["level"], top.get("tmdb"), top.get("imdb"))
        common["follow"] = {"key": top["key"], "kind": top["level"], "title": top["title"], "tmdb": str(top.get("tmdb") or ""),
                            "imdb": top.get("imdb") or "", "on": on,
                            # only where something is still to come; an already followed title keeps its button to stop
                            "can": bool(top.get("tmdb") or top.get("imdb")) and (on or follow_useful(top, who))}
    from . import colls, mal, reviewlinks
    from .db import get_prefs
    mid = mal.mal_of(item)
    if mid:
        d = mal.cached(mid) or {}
        m = mal.matches().get(item["key"]) or {}
        common["mal"] = {"id": mid, "title": d.get("title") or "", "type": d.get("type") or "", "year": d.get("year"),
                         "score": d.get("score"), "votes": d.get("votes"), "rank": d.get("rank"), "match": m.get("source") or ""}
    elif (item.get("anime") or (show or {}).get("anime")) and item["level"] != "episode":
        common["mal"] = {"id": 0, "match": "none"} if item["level"] != "episode" else None
    if item["level"] in ("movie", "show") and not item.get("manual") and not item.get("external"):
        from . import fixmatch   # 0.8.13 Fix match: matched by hand, or without any id to match
        common["fix"] = {"hand": fixmatch.public(item["key"]), "unmatched": not item.get("imdb") and not item.get("tmdb") and not mid}
    from . import watchmark   # 0.8.13 Mark watched: the user's own linked servers that take the mark
    tg = watchmark.targets(who, item)
    common["mark"] = {"watched": status_of(item) == "watched", "targets": tg, "local": not watchmark.on_servers(who)} if tg else None
    from . import silowl   # 0.8.13: the page asks /api/silo/watchlist for the badge (no request to Silo here)
    common["silo_wl"] = silowl.can_check(who, item)
    from . import watchlists   # 0.8.14: the one watchlist button; its state is asked after the page shows
    common["watchlist"] = [{k: t[k] for k in ("server", "name", "ok", "why")} for t in watchlists.targets(who, item)]
    common["silo_rate"] = bool(item.get("si") and _silo_rater(who))   # the editor may ask for the user's Silo rating
    from . import mdblist
    common["ratings"] = mdblist.for_item(item)
    from . import omdb
    common["ratings_b"] = omdb.ratings(item)   # 0.8.19: shown only where MDBList and the servers have none
    if omdb.ask(item):   # 0.9.1: a page from outside the library asks OMDb too when it opens; the page looks again
        common["ratings"] = dict(common["ratings"] or {"src": {}, "mode": "all"}, pending=True)
    common["review_buttons"] = reviewlinks.for_item(get_prefs(who), item, show, mid)
    common["posted_sites"] = reviewlinks.posted_sites(get_prefs(who), item, show)
    g = colls.of_item(item)
    if g:
        common["group"] = {"kind": g[0], "id": g[1], "count": g[2]}
    kids = [dict(brief(k, rolled, tm, rv), links=links_of(k)) for k in children(item)]
    # seasons with a name of their own ("Entertainment District Arc"), on the show's list and on the season's page
    from .library import season_names
    sn = season_names(item if item["level"] == "show" else show) if item["level"] in ("show", "season") and (item if item["level"] == "show" else show) else {}
    for k in kids:
        if sn.get(k.get("season")):
            k["season_name"] = sn[k["season"]]
    if item["level"] == "season" and sn.get(item.get("season")):
        common["season_name"] = sn[item["season"]]
    minutes = item.get("minutes")
    if not minutes and item["level"] == "episode" and show:   # scanned before 0.5.10: the usual length of the show's episodes
        try:
            if mid or show.get("anime"):
                minutes = (mal.cached(mal.mal_of(lib["items"].get(item.get("season_key") or "") or show) or 0) or {}).get("minutes")
            elif show.get("tmdb"):
                from . import tmdb
                minutes = tmdb.tv_info(show["tmdb"]).get("runtime")
        except Exception:  # noqa: BLE001
            minutes = None
    links = links_of(item)
    title_trailer(item, show, links)
    from .library import rating_links
    common["rlinks"] = rating_links(item, show)   # 0.8.7: the rating icons lead to each site
    if item.get("manual"):   # 0.8.3: a title added by hand: its own watched mark, and whether TMDB gave its seasons yet
        common["manual"] = {"watched_at": item.get("watched_at") or "", "ready": bool(item.get("seasons_ready", True)),
                            "top": item["level"] in ("movie", "show")}
    if item.get("external"):   # 0.8.6 Discover buttons: Not interested, Blocklist (admins), Add to Radarr / Sonarr
        common["dsc"] = discover_state(who, item)
    from . import manual
    if item.get("external") and item["level"] in manual.KINDS:
        # 0.8.9: a title the user added (+ Add to my library, or by a request) opens their own page
        common["mine_key"] = manual.key_for(who, item["level"], item.get("tmdb"))
    if item.get("manual") and item["level"] in manual.KINDS and str(item.get("tmdb") or "").isdigit():
        from . import reqs   # 0.8.9: "Requested" on a title the user asked for and has as their own meanwhile
        r = reqs.active_for(item["level"], int(item["tmdb"]))
        common["req_chip"] = {"state": "dl" if r["state"] == "approved" and r["id"] in reqs._progress else r["state"]} if r else None
    summary = item.get("summary") or (show or {}).get("summary", "") if item["level"] != "episode" else item.get("summary", "")
    fb = _tmdb_fallback(item, show, bool(summary), bool(genres_of(item)), bool(minutes))   # 0.8.14: TMDB when the servers gave none
    if item["level"] in ("movie", "show"):   # 0.8.19: then OMDb, for what TMDB did not give either
        fb = {**omdb.fallback(item), **{k: v for k, v in fb.items() if v}}
    return jsonify(in_library=True, moved=item["key"] in kind_overrides(), external=bool(item.get("external")), discover=bool(item.get("discover")), key=item["key"], level=item["level"], label=item["label"], title=item["title"], ref=item["ref"],
                   year=item.get("year") or fb.get("year"), imdb=item.get("imdb"), links=links, genres=genres_of(item) or fb.get("genres") or [],
                   summary=summary or fb.get("summary", ""),
                   status=status_of(item), eps_total=item.get("eps_total"), eps_seen=plex_eps_seen(item),
                   minutes=minutes or fb.get("minutes"), directors=item.get("directors") or (show or {}).get("directors") or [],
                   released=item.get("released"), aud=item.get("aud") or {}, anime=bool(item.get("anime") or (show or {}).get("anime")),
                   season=item.get("season"), episode=item.get("episode"), show_title=item.get("show_title"),
                   crumbs=crumbs_of(item), tags=tm.get(item["ref"], []), plays=plays_of(who, item), children=kids,
                   poster=img_url(item), backdrop=img_url(item, "backdrop"), new=item["key"] in rolled, **common)


def plays_of(who, item):
    """The plays of a title page: the servers' ones and (0.9.1) the view made elsewhere, with its day in "elsewhere"
    (the server itself is never marked: the two stay apart, but both count)."""
    from . import manual
    from .diary import _local
    p = item_plays(item)
    day = manual.seen_elsewhere(who, item)
    if not day:
        return p
    at = day + "T12:00:00"
    if not p:
        return {"count": 1, "first": at, "last": at, "episodes": 1, "hours": round((item.get("minutes") or 0) / 60, 1), "elsewhere": day}
    days = {str(_local(p[k]).date()): k for k in ("last", "first") if _local(p[k])}
    if day in days:   # the same view, seen by the server too
        return dict(p, elsewhere=day)
    return dict(p, count=p["count"] + 1, first=at if day < min(days) else p["first"], last=at if day > max(days) else p["last"], elsewhere=day)


def discover_state(who, item):
    """The Discover part of a title page outside the library, or None (a season or episode)."""
    from . import dschide, tmdb
    from .routes_notify import can_add
    st = dschide.state(who, item)
    if not st:
        return None
    admin = is_admin()
    if not admin:
        st.pop("blocked", None)
    st["can_block"] = admin
    movie = item["level"] == "movie"
    app = "radarr" if movie else "sonarr"
    st["arr"] = None
    if can_add(app):
        tid = str(item.get("tmdb") or "")
        if movie:
            ext = int(tid) if tid.isdigit() else None
        else:
            tvdb = str(item.get("tvdb") or "") or (tmdb.tv_tvdb(tid) if tid.isdigit() else "")
            ext = int(tvdb) if tvdb.isdigit() else None
        # without a known id, Radarr / Sonarr's own search by title (the same dialog as the Calendar)
        st["arr"] = {"app": app, "id": ext, "term": item.get("title") or "", "anime": bool(item.get("anime"))}
    try:   # 0.8.7: Request, Requested, Approved, Downloading, In Radarr / Sonarr
        from . import reqs
        st["req"] = reqs.state_for(who, item, reqs.perms(who, admin=admin))
    except Exception:  # noqa: BLE001
        st["req"] = None
    if st["req"] and st["req"].get("state") and st["arr"]:
        st["arr"] = None   # requested or already in Radarr / Sonarr: no Add
    return st


def follow_useful(item, who):
    """Following makes sense only when something is still to come: a movie with a cinema, digital or physical
    release ahead (in the user's countries), or a show that is still running."""
    today = date.today()
    if item["level"] == "show":
        e = tmdb_cache["shows"].get(item.get("imdb")) or {}
        if e.get("status"):
            return e["status"] in ONGOING
        from .tmdb import show_next
        n = show_next(item.get("tmdb"), item.get("imdb"))
        return bool(n.get("date")) or n.get("status") in ONGOING
    rel = (item.get("released") or "")[:10]
    if rel and rel >= today.isoformat():
        return True
    if item.get("tmdb"):
        from .notify import movie_dates
        from .tmdb import release_dates
        cin, dig = movie_dates(item["tmdb"], user_regions(who))
        phys = [v.get("5") for v in release_dates(item["tmdb"]).values() if v.get("5")]
        return any(d and d >= today for d in (cin, dig)) or any(p >= today.isoformat() for p in phys)
    return False


@bp.get("/api/art/recent")
def api_art_recent():
    busy = images.busy()   # 0.9.9: more covers on their way, so the page asks again soon. Read before the list: none is missed
    try:
        since = float(request.args.get("since") or 0)
    except ValueError:
        since = 0.0
    return jsonify(now=time.time(), items=[{"key": k, "kind": kind} for k, kind in images.recent(since)], busy=busy, epoch=images.epoch())


@bp.get("/api/img/<key>/<kind>")
def api_img(key, kind):
    from .keys import alias_key
    item = lib["items"].get(str(key)) or lib["items"].get(alias_key(key))
    if not item or kind not in images.SIZES:
        return Response(status=404)
    f, final = images.get_image(item, kind)
    if not f:
        resp = Response(status=404)
        resp.headers["Cache-Control"] = "private, max-age=60"
        return resp
    resp = send_file(f, mimetype=images.type_of(f), max_age=7 * 86400)
    # a stand-in (the preferred source is still downloading) must not stay in the browser for long
    resp.headers["Cache-Control"] = "private, max-age=%d" % (30 * 86400 if final else 90)
    return resp


CAST_DIR = os.path.join(CACHE_DIR, "cast")


def _cast_data(item):
    """The cast of a title from the first server that has it and is set up, in the order of Settings › Library
    (0.8.13: the primary server first; Plex no longer before the others)."""
    from .library import server_order
    mods = {"plex": None, "jellyfin": jellyfin.SERVER, "emby": emby.SERVER, "silo": silo.SERVER}
    field = {"plex": "px", "jellyfin": "jf", "emby": "em", "silo": "si"}
    pick = next(((n, item.get(field[n])) for n in server_order() if item.get(field[n]) and
                 (mods[n].configured() if mods[n] else plex.configured())), None)
    if item["level"] not in ("movie", "show", "season") or not pick:
        return None
    srv, jid = mods[pick[0]], str(pick[1])
    path = os.path.join(CAST_DIR, "%s.json" % item["key"])
    data = read_json(path, None)
    if data and time.time() - data.get("at", 0) < 30 * 86400 and data.get("server", "plex") == pick[0]:   # 0.8.13: from the server asked
        return data
    try:
        data = dict(srv.cast_of(jid) if srv else plex.cast_of(jid), at=time.time(), server=pick[0])
    except Exception as e:  # noqa: BLE001
        log("app", "Cast of %s not available: %s" % (item["label"], safe_error(e)), "warn")
        return None
    people = (data.get("cast") or []) + (data.get("crew") or [])
    if people and not any(c.get("thumb") for c in people):   # 0.8.13: a server with no photos (Silo): another one's
        for n in server_order():
            oid = item.get(field[n])
            if n == pick[0] or not oid or not (mods[n].configured() if mods[n] else plex.configured()):
                continue
            try:
                other = mods[n].cast_of(str(oid)) if mods[n] else plex.cast_of(str(oid))
            except Exception:  # noqa: BLE001
                continue
            photos = {c["name"].lower(): c["thumb"] for c in (other.get("cast") or []) + (other.get("crew") or [])
                      if c.get("thumb") and c.get("name")}
            if photos:
                for c in people:
                    c["thumb"] = photos.get(c["name"].lower(), "")
                break
    write_json(path, data)
    return data


def outside_item(key):
    """0.8.7: the record of a title page from outside the library (tmdb:movie / tmdb:tv / mal keys, the same ones the
    title page accepts), or None. Building one asks TMDB / MAL, so callers throttle first."""
    key = str(key or "")
    if not key.startswith(("tmdb:", "mal:")) or len(key) > 40:
        return None
    i = find(key)
    return i if i and i.get("external") else None


@bp.get("/api/cast")
def api_cast():
    key = str(request.args.get("key", ""))
    item = lib["items"].get(key)
    if not item and key.startswith(("tmdb:", "mal:")):   # 0.8.7: a page from Discover (TMDB; AniList for anime)
        if too_often("cast-ext", 60, 60):
            return jsonify(cast=[], directors=[], msg="Too many requests: wait a minute"), 429
        ext = outside_item(key)
        if not ext:
            return jsonify(cast=[], directors=[])
        from . import external
        return jsonify(**external.cast(ext))
    if not item and (mine := any_item(key)) and mine.get("manual"):   # 0.9.5: a title of the user's own added by hand: TMDB's cast
        if too_often("cast-ext", 60, 60):
            return jsonify(cast=[], directors=[], msg="Too many requests: wait a minute"), 429
        from . import external
        d = external.cast(any_item(mine["show_key"]) or mine if mine["level"] != "movie" else mine)
        for c in d["cast"]:
            c["img"] = c["img"] or "/api/person-img?name=" + urllib.parse.quote(c["name"][:120], safe="")
        return jsonify(**d)
    if not item:
        return jsonify(cast=[], directors=[])
    data = _cast_data(item) or {}
    cast = [{"name": c["name"], "role": c["role"], "img": "/api/cast-img/%s/%d" % (item["key"], n) if c.get("thumb") else ""}
            for n, c in enumerate(data.get("cast") or [])]
    if not cast or not all(c["img"] for c in cast):   # no server has the cast, or (0.9.0) some of its photos: TMDB's (cached 7 days)
        top = lib["items"].get(item.get("show_key") or "") or item
        tid = str(top.get("tmdb") or "")
        from . import tmdb
        if tid.isdigit() and tmdb.key():
            from . import external
            ext = external.cast({"tmdb": tid, "level": "movie" if top["level"] == "movie" else "show"})
            photos = {c["name"].lower(): c["img"] for c in ext["cast"] if c["img"]}
            if cast:
                for c in cast:
                    c["img"] = c["img"] or photos.get(c["name"].lower(), "")
            else:
                cast = ext["cast"]
                data = dict(data, directors=data.get("directors") or ext["directors"], writers=data.get("writers") or ext["writers"])
    for c in cast:   # 0.9.0: still without: the photo their own page shows (another title's, else TMDB's), asked when it comes into view
        c["img"] = c["img"] or "/api/person-img?name=" + urllib.parse.quote(c["name"][:120], safe="")
    return jsonify(cast=cast, directors=data.get("directors") or [], writers=data.get("writers") or [], studio=data.get("studio") or "")


@bp.get("/api/cast-img/<key>/<int:n>")
def api_cast_img(key, n):
    item = lib["items"].get(str(key))
    data = read_json(os.path.join(CAST_DIR, "%s.json" % key), None) if item else None
    cast = (data or {}).get("cast") or []
    if n < 0 or n >= len(cast):
        return Response(status=404)
    f = images.get_person(cast[n].get("thumb") or "")
    if not f:   # 0.9.0: the server has it no more: TMDB's
        return _tmdb_person_img(str(cast[n].get("name") or ""))
    resp = send_file(f, mimetype=images.type_of(f), max_age=30 * 86400)
    resp.headers["Cache-Control"] = "private, max-age=2592000"
    return resp


# --------------------------------------------------------------------------
# People: a page per director or actor, with their titles in your library
# --------------------------------------------------------------------------
_people = {"at": 0.0, "map": {}}


def _people_photos():
    """{lower name: photo path} from the cached cast of every title (rebuilt every few minutes)."""
    if time.time() - _people["at"] > 300:
        m = {}
        try:
            names = os.listdir(CAST_DIR)
        except OSError:
            names = []
        for fn in names:
            d = read_json(os.path.join(CAST_DIR, fn), None) or {}
            for c in (d.get("cast") or []) + (d.get("crew") or []):
                if c.get("thumb") and c.get("name"):
                    m.setdefault(c["name"].lower(), c["thumb"])
        _people.update(at=time.time(), map=m)
    return _people["map"]


def _person_titles(name):
    n = name.lower()
    out = []
    for i in lib["items"].values():
        if i["level"] not in ("movie", "show"):
            continue
        roles = [r for r, lst in (("Director", i.get("directors") or []), ("Actor", i.get("actors") or [])) if n in (x.lower() for x in lst)]
        if roles:
            out.append((i, roles))
    return out


def _tmdb_person_img(name, large=False):
    """A redirect to TMDB's photo of a person through Reviewarr's own proxy, or 404 (both kept an hour)."""
    from . import tmdb
    p = {} if not name or (not is_admin() and too_often("cast-read", 120, 60)) else tmdb.person_search(name[:120])
    path = str(p.get("photo") or "") if str(p.get("name") or "").lower() == name[:120].lower() else ""   # never somebody with another name
    resp = redirect("/api/tmdb-img?p=" + path + ("&s=w780" if large else "")) if tmdb._POSTER_PATH.fullmatch(path) else Response(status=404)
    resp.headers["Cache-Control"] = "private, max-age=3600"
    return resp


@bp.get("/api/person-img")
def api_person_img():
    name = (request.args.get("name") or "").strip()[:120]
    if not name:
        return Response(status=404)
    large = request.args.get("s") == "large"   # 0.9.1: the face of the year, half a screen tall: TMDB's large photo first
    if large:
        r = _tmdb_person_img(name, True)
        if r.status_code != 404:
            return r
    thumb = _people_photos().get(name.lower())
    # nobody fetched a cast with this person yet: read one of their titles from the server (a page shows many people
    # at once, so the limit is generous; it only stops a script making the server read casts without end: audit 0.7.0)
    if not thumb and (is_admin() or not too_often("cast-read", 120, 60)):
        for i, _ in _person_titles(name)[:2]:
            d = _cast_data(i) or {}
            for c in (d.get("cast") or []) + (d.get("crew") or []):   # only what was just read, not every cast again
                if c.get("thumb") and c.get("name"):
                    _people["map"].setdefault(c["name"].lower(), c["thumb"])
            thumb = _people["map"].get(name.lower())
            if thumb:
                break
    f = images.get_person(thumb, 600 if large else 200) if thumb else None
    if not f:
        return _tmdb_person_img(name)
    resp = send_file(f, mimetype=images.type_of(f), max_age=30 * 86400)
    resp.headers["Cache-Control"] = "private, max-age=2592000"
    return resp


@bp.get("/api/person")
def api_person():
    from .stats import score_fn
    name = (request.args.get("name") or "").strip()[:120]
    rows = _person_titles(name) if name else []
    if not rows:   # nobody in your library: the page still shows their filmography from TMDB
        from . import tmdb
        p = tmdb.person_search(name) if name and not tmdb_often() else {}
        if not p:
            return jsonify(found=False), 404
        return jsonify(found=True, name=p["name"], roles=[], titles=[], count=0, watched=0, reviewed=0, avg=None, best=None, best_key=None,
                       photo="/api/tmdb-img?p=" + p["photo"] if p.get("photo") else "")
    who = owner()
    rv = reviewed_map(who)
    score = score_fn(rv)
    _, rolled = new_keys(who)
    tm = tag_map(who)
    titles = []
    for i, roles in rows:
        b = brief(i, rolled, tm, rv)
        b["roles"] = roles
        b["score"] = score(i)
        titles.append(b)
    titles.sort(key=lambda t: (str(t.get("year") or ""), t["label"]), reverse=True)
    scored = [t["score"] for t in titles if t["score"] is not None]
    best = max((t for t in titles if t["score"] is not None), key=lambda t: t["score"], default=None)
    roles = sorted({r for t in titles for r in t["roles"]})
    exact = next((x for i, _ in rows for x in (i.get("directors") or []) + (i.get("actors") or []) if x.lower() == name.lower()), name)
    return jsonify(found=True, name=exact, roles=roles, titles=titles, count=len(titles),
                   watched=sum(1 for t in titles if t["status"] == "watched"), reviewed=sum(1 for t in titles if t.get("reviewed")),
                   avg=round(sum(scored) / len(scored), 1) if scored else None, best=best["title"] if best else None,
                   best_key=best["key"] if best else None, photo="/api/person-img?name=" + urllib.parse.quote(exact))


@bp.post("/api/title/refresh")
@outbound
def title_refresh():
    """0.9.7 ⋯ › Refresh ratings and info ({key}): the services are asked again for this title only."""
    from . import titlerefresh
    key = body().get("key")
    item = find(key[:200]) if isinstance(key, str) else None
    if not item:
        return jsonify(ok=False, msg="Title not found"), 404
    if too_often("title-refresh", 30, 3600):
        return jsonify(ok=False, msg="Too many refreshes in the last hour: try again later"), 429
    return jsonify(**titlerefresh.run(item))


@bp.get("/api/children")
def api_children():
    parent = lib["items"].get(str(request.args.get("key", "")))
    if parent is None:
        return jsonify(items=[])
    who = owner()
    _, rolled = new_keys(who)
    tm, rv = tag_map(who), reviewed_map(who)
    items = [brief(i, rolled, tm, rv) for i in children(parent)]
    if parent["level"] == "show":   # seasons with a name of their own ("Entertainment District Arc")
        from .library import season_names
        names = season_names(parent)
        for b in items:
            if names.get(b.get("season")):
                b["season_name"] = names[b["season"]]
    return jsonify(items=items)


# --------------------------------------------------------------------------
# NEW markers
# --------------------------------------------------------------------------
@bp.post("/api/watchmark")
@outbound
def watch_mark():
    """0.8.13 Mark watched / unwatched ({key, watched}) on every server the user linked that allows it, always with
    the user's own link: one user's mark never reaches another user's account."""
    from . import watchmark
    b = body()
    who = owner()
    item = lib["items"].get(str(b.get("key") or "")[:200])
    if not item or item["level"] not in watchmark.LEVELS:
        return jsonify(ok=False, msg="Title not found"), 404
    if not isinstance(b.get("watched"), bool):
        return jsonify(ok=False, msg="watched must be true or false"), 400
    if too_often("watchmark", 20, 60):
        return jsonify(ok=False, msg="Too many marks: try again in a minute."), 429
    res = watchmark.mark(who, item, b["watched"])
    if not res:
        return jsonify(ok=False, msg="Link one of your media servers in Settings › My servers first."), 400
    if any(r["ok"] for r in res):
        # 0.9.8: not which title: what somebody watches is not for the other admins
        log("app", "%s changed a watched mark on %s" % (who, ", ".join(r["name"] for r in res if r["ok"])))
    return jsonify(ok=True, results=res)


@bp.get("/api/silo/watchlist")
@outbound
def silo_watchlist_badge():
    """0.8.13: whether a title is on the signed-in user's own Silo watchlist (on: true / false / null when unknown)."""
    from . import silowl
    item = find(str(request.args.get("key") or "")[:200])
    if not item:
        return jsonify(ok=False, msg="Title not found"), 404
    if too_often("silo-watchlist", 60, 60):
        return jsonify(ok=True, on=None)
    return jsonify(ok=True, on=silowl.member(owner(), item))


@bp.get("/api/watchlist")
@outbound
def watchlist_get():
    """0.8.14: whether a title is on the signed-in user's own watchlists (Silo, Plex), and where."""
    from . import watchlists
    item = find(str(request.args.get("key") or "")[:200])
    if not item:
        return jsonify(ok=False, msg="Title not found"), 404
    if too_often("watchlist-read", 60, 60):
        return jsonify(ok=True, on=None, where=[], targets=[])
    st = watchlists.state(owner(), item)
    return jsonify(ok=True, on=st["on"], where=st["where"], targets=[{k: t.get(k) for k in ("server", "name", "ok", "why", "on")} for t in st["targets"]])


@bp.post("/api/watchlist")
@outbound
def watchlist_set():
    """0.8.14: {key, on}: adds the title to the user's own watchlists, or removes it from the ones it is on. Always
    with the user's own Silo key and plex.tv account: one user never changes another's list."""
    from . import watchlists
    b = body()
    item = find(str(b.get("key") or "")[:200])
    if not item:
        return jsonify(ok=False, msg="Title not found"), 404
    if not isinstance(b.get("on"), bool):
        return jsonify(ok=False, msg="on must be true or false"), 400
    if too_often("watchlist-set", 20, 60):
        return jsonify(ok=False, msg="Too many changes: try again in a minute."), 429
    res = watchlists.set_on(owner(), item, b["on"])
    if not res:
        return jsonify(ok=False, msg="None of the servers you linked keeps a watchlist."), 400
    return jsonify(ok=True, results=res)


@bp.post("/api/seen")
def seen_one():
    key = str(body().get("key", ""))
    item = lib["items"].get(key)
    if item and (item.get("new_at") or item.get("new_seen")):
        with db() as c:
            c.execute("INSERT OR REPLACE INTO seen (owner, key, at) VALUES (?,?,?)", (owner(), key, now()))
            c.commit()
    return jsonify(ok=True)


# --------------------------------------------------------------------------
# Reviews and drafts
# --------------------------------------------------------------------------
def parse_rating(v):
    if v in (None, ""):
        return None
    r = float(v)
    if not 1 <= r <= 10:
        raise ValueError("Rating must be between 1 and 10")
    return r


SHORT = 700   # more than the three lines of a card, or the two of a banner, can hold


@bp.get("/api/reviews")
def api_reviews():
    """All the user's reviews. 0.9.9: ?short=1 only the start of each text (what the page shows), ?find=words only the refs
    of the reviews whose texts have these words."""
    who = owner()
    rows = [r for r in review_rows(who) if r["told"]]   # 0.9.6: a rating alone stays in To review
    if "find" in request.args:
        q = request.args["find"][:200].lower()
        return jsonify(refs=[r["ref"] for r in rows if q in (r["body"] or "").lower()])
    if request.args.get("short") == "1":
        for r in rows:
            r["body"] = (r["body"] or "")[:SHORT]
    tm = tag_map(who)
    from . import reviewstack
    asked = shared.unanswered(who) if shared.on() else set()
    noted = qnotes.counts(who)   # 0.9.9: how many quick notes each title has
    many = reviewstack.counts(who)   # 0.8.19: My reviews keeps one row per title, with how many reviews it has
    for r in rows:
        r["tags"] = tm.get(r["ref"], [])
        r["count"] = many.get(r["ref"], 1)
        r["notes"] = noted.get(r["ref"], 0)
        r["covered"] = r["ref"] in asked   # 0.9.7: shared, and no word yet about spoilers
        i = find(r["plex_key"], r["ref"], listed=True)
        r["key"] = i["key"] if i else ""
        r["poster"] = img_url(i) if i else ""
        r.update(own_backdrop(i))
        r["anime"] = bool(i and (i.get("anime") or (lib["items"].get(i.get("show_key") or "") or {}).get("anime")))
    from . import reviewlinks
    from .db import get_prefs
    return jsonify(reviews=rows, people=shared.on(), sites=reviewlinks.posted_sites(get_prefs(who)))   # every site of the user, for Select › Posted on


@bp.post("/api/reviews")
def api_reviews_save():
    b = body()
    ref = text(b.get("ref")).strip()
    if not ref or len(ref) > 200:
        return jsonify(ok=False, msg="Missing media reference"), 400
    title, words = text(b.get("title")).strip()[:300], text(b.get("body")).strip()[:50000]
    try:
        rating = parse_rating(b.get("rating"))
    except (TypeError, ValueError) as e:
        return jsonify(ok=False, msg=str(e) if "between" in str(e) else "Invalid rating"), 400
    if not title and not words and rating is None:   # a rating alone is enough
        return jsonify(ok=False, msg="Pick a rating or write a review first"), 400
    if (title or words) and room.full(owner()):
        return jsonify(ok=False, msg=room.FULL), 400
    from . import reviewstack
    if reviewstack.twice(title, words):
        return jsonify(ok=False, need="title", msg="The title and the review are the same: change one, or leave the title empty"), 400
    try:   # 0.9.7: who can read it. Without words there is nothing to share, and nothing to ask about spoilers
        share = shared.choice(b)
    except ValueError:
        return jsonify(ok=False, msg="Say who can read it"), 400
    if share and share[0] and not shared.on():   # 0.9.8: "Only me" counts also while sharing is switched off
        share = None
    if not (title or words):
        share = (False, share[1] if share else "")
    if share and share[0] and not share[1]:
        return jsonify(ok=False, need="spoilers", msg="Say whether the review contains spoilers"), 400
    me = owner()
    old = get_review(ref, me)
    # 0.8.19 several reviews of one title: "again" writes a new one (the current one moves behind it), "older" edits an
    # earlier one by its id; neither: the current one, as before
    again = b.get("again") is True and old is not None
    rid = b.get("older")
    if rid is not None and (isinstance(rid, bool) or not isinstance(rid, int) or not 0 < rid < 2 ** 53):
        return jsonify(ok=False, msg="Invalid review"), 400
    if again and not title and not words:
        return jsonify(ok=False, msg="Write the new review first"), 400
    if not again:   # 0.9.9: never over newer words of another page or device without asking
        front = next((x for x in reviewstack.stack(me, ref, old) if x["id"] == (rid or 0)), None) if old else None
        if reviewstack.newer(front, b.get("seen"), title, words):
            return jsonify(ok=False, need="newer", msg=CHANGED_SINCE, newer=front, review=old, stack=reviewstack.stack(me, ref, old), more_drafts=reviewstack.drafts(me, ref)), 409
    if shared.taken_back(b, share, shared.shared_now(me, ref, "again" if again else str(rid or ""))):
        return jsonify(ok=False, need="share", msg="You made this review private from another page. Choose again who can read it, then save."), 409
    if shared.uncovers(b, share, shared.answer_now(me, ref, "again" if again else str(rid or ""))):
        return jsonify(ok=False, need="covered", msg="You marked this review as containing spoilers from another page. Check the answer, then save."), 409
    same = reviewstack.same_text(me, ref, words, skip=None if again else (rid or 0))
    if same:
        return jsonify(ok=False, same=same, msg="You already wrote this review of this title (%s): a title never has the same review twice" % (same["created"] or "")[:10]), 409
    item = find(b.get("key"), ref)
    if item and item["ref"] != ref:
        item = find(None, ref)
    if not item and not old:
        return jsonify(ok=False, msg="Title not found. Run a scan."), 404
    genres = genres_of(item) if item else old["genres"]
    # "Posted on": only the user's own review sites that fit this title; left as it was when not sent
    posted = old["posted"] if (old and not again) else []
    if "posted" in b:
        from . import reviewlinks
        from .db import get_prefs
        try:
            posted = reviewlinks.clean_posted(get_prefs(me), b.get("posted"), item, lib["items"].get((item or {}).get("show_key") or "") if item else None)
        except ValueError:
            return jsonify(ok=False, msg="Invalid sites"), 400
    level = item["level"] if item else old["level"]
    label = item["label"] if item else old["label"]
    imdb = (item.get("imdb") if item else old["imdb"]) or ""
    key = item["key"] if item else old["plex_key"]
    ts = now()
    # "written on": the original date of a review brought over from IMDb or Plex (never in the future)
    first = bool(old and not again and not old["told"] and (title or words))   # 0.9.6: the first words on a title that had only a rating
    blank = bool(old and not again and not (str(old["title"] or "") + str(old["body"] or "")).strip() and (title or words))   # 0.9.8: this row had no words, whatever an earlier review has
    created = old["created"] if (old and not again and not first) else ts
    w = str(b.get("written") or "")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", w):
        try:
            wd = date.fromisoformat(w)
        except ValueError:
            return jsonify(ok=False, msg="Invalid date"), 400
        if wd > date.today():
            return jsonify(ok=False, msg="The date cannot be in the future"), 400
        if again or rid or not old or old["created"][:10] != w:
            # 0.8.19: a new review dated today takes the time of the save (in front of one written earlier today)
            created = ts if ((again or first or not old) and wd == date.today()) else w + "T12:00:00+00:00"
    from . import comments
    with db() as c:
        c.execute("BEGIN IMMEDIATE")   # what is moved is read with nobody else writing, and only as it was when this save was checked
        front = c.execute("SELECT updated FROM reviews WHERE owner = ? AND ref = ?", (me, ref)).fetchone()
        if (front[0] if front else None) != (old["updated"] if old else None):
            return jsonify(ok=False, msg=CHANGED_SINCE), 409
        if rid:   # an earlier review: only its own words, rating and date change
            was = reviewstack.created_of(c, me, ref, rid)
            if was is None or not old:
                return jsonify(ok=False, msg="Review not found"), 404
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", w) or w == was[:10]:
                created = was
            if (title or words) and not reviewstack.has_words(c, me, ref, rid):   # 0.9.8: its words were erased: another review is written there
                shared.fresh(c, me, ref, rid)
                comments.sweep(c)
            reviewstack.edit_older(c, me, ref, rid, title, words, rating, created, ts)
            if "posted" in b:   # 0.9.9: its own marks, never the newest one's
                reviewstack.set_posted(c, me, ref, rid, posted)
            if share:
                shared.mark(c, me, ref, rid, *share)
            reviewstack.drop_draft(c, me, ref, rid)
            reviewstack.settle(c, me, ref)
            c.commit()
            return jsonify(ok=True, review=get_review(ref, me), stack=reviewstack.stack(me, ref), more_drafts=reviewstack.drafts(me, ref), pushed=False, push_msg="")
        if again:
            reviewstack.push_down(c, me, ref)
            shared.fresh(c, me, ref)
            reviewstack.drop_draft(c, me, ref, "again")
        elif blank:   # 0.9.8: the address, the comments and the spoiler answer were those of words that are gone
            shared.fresh(c, me, ref)
            comments.sweep(c)
        c.execute(
            """INSERT INTO reviews (owner, ref, level, label, imdb, plex_key, title, body, rating, created, updated, genres, posted)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(owner, ref) DO UPDATE SET level=excluded.level, label=excluded.label, imdb=excluded.imdb,
                 plex_key=excluded.plex_key, title=excluded.title, body=excluded.body,
                 rating=excluded.rating, created=excluded.created, updated=excluded.updated, genres=excluded.genres, posted=excluded.posted""",
            (me, ref, level, label, imdb, key, title, words, rating, created, ts, "|".join(genres), "|".join(posted)))
        if share:
            shared.mark(c, me, ref, 0, *share)
        c.execute("DELETE FROM drafts WHERE owner = ? AND ref = ?", (me, ref))
        reviewstack.settle(c, me, ref)
        c.commit()
    pushed, msgs = False, []
    if b.get("push_rating") and rating is not None and item:
        try:
            with outbound_slot():
                pushed, msgs = _push_rating(me, item, rating)
        except netguard.Busy:   # the review is saved: only the servers wait
            msgs = ["rating not sent to the servers, Reviewarr is busy: pick it again in a moment"]
    push_msg = " · ".join(msgs)
    from . import dsclist
    dsclist.forget(me)   # 0.8.7: For you follows the new rating
    return jsonify(ok=True, review=get_review(ref, me), stack=reviewstack.stack(me, ref), more_drafts=reviewstack.drafts(me, ref), pushed=pushed, push_msg=push_msg)


@bp.post("/api/reviews/rating-push")
@outbound
def api_rating_push():
    """0.8.13: a rating picked in the editor goes to your servers at once (the editor's switch on), before Save."""
    b = body()
    item = lib["items"].get(text(b.get("key"))[:200])
    rating = b.get("rating")
    if not item or isinstance(rating, bool) or not isinstance(rating, (int, float)) or not 1 <= rating <= 10:
        return jsonify(ok=False, msg="Invalid request"), 400
    if too_often("rating-push", 30, 60):
        return jsonify(ok=False, msg="Too many changes: wait a minute"), 429
    pushed, msgs = _push_rating(owner(), item, float(rating))
    return jsonify(ok=True, pushed=pushed, push_msg=" · ".join(msgs))


CHANGED_SINCE = "This review changed after the page was opened. Reload the page, then try again."


@bp.post("/api/reviews/delete")
def api_reviews_delete():
    """0.8.19: one review of the title (older: an earlier one's id; none: the one in front, whose place the newest
    earlier one takes)."""
    b = body()
    ref, rid = text(b.get("ref"))[:200], b.get("older") or 0
    if isinstance(rid, bool) or not isinstance(rid, int) or not 0 <= rid < 2 ** 53:
        return jsonify(ok=False, msg="Invalid review"), 400
    from . import dsclist, reviewstack
    if not reviewstack.seen_as(owner(), ref, rid, b.get("seen")):
        return jsonify(ok=False, msg=CHANGED_SINCE), 409
    left = reviewstack.delete(owner(), ref, rid)
    dsclist.forget(owner())   # 0.8.7: a rating less for For you
    if left is None and rid:
        return jsonify(ok=False, msg="Review not found"), 404
    return jsonify(ok=True, left=left or 0, review=get_review(ref, owner()), stack=reviewstack.stack(owner(), ref), more_drafts=reviewstack.drafts(owner(), ref),
                   draft=_draft_of(owner(), ref))


@bp.post("/api/reviews/posted")
def api_reviews_posted():
    """0.6.9 Posted on, for a review already saved: stored at once, the review's text and "edited" date stay as they are.
    0.9.9: older: the id of an earlier review of the title, which has its own marks."""
    from . import reviewstack
    b = body()
    me, rid = owner(), b.get("older") or 0
    if isinstance(rid, bool) or not isinstance(rid, int) or not 0 <= rid < 2 ** 53 or b.get("older") is False:
        return jsonify(ok=False, msg="Invalid review"), 400
    rv = get_review(str(b.get("ref") or "")[:200], me)
    if not rv:
        return jsonify(ok=False, msg="Review not found"), 404
    from . import reviewlinks
    from .db import get_prefs
    item = find(rv["plex_key"], rv["ref"])
    if item and item["ref"] != rv["ref"]:
        item = None
    try:
        posted = reviewlinks.clean_posted(get_prefs(me), b.get("posted"), item,
                                          lib["items"].get(item.get("show_key") or "") if item else None)
    except ValueError:
        return jsonify(ok=False, msg="Invalid sites"), 400
    with db() as c:
        done = reviewstack.set_posted(c, me, rv["ref"], rid, posted)
        c.commit()
    if not done:
        return jsonify(ok=False, msg="Review not found"), 404
    return jsonify(ok=True, posted=posted)


BULK_MAX = 2000


def _tag_clean(t):
    t = re.sub(r"\s+", " ", str(t)).strip()
    if not t or len(t) > TAG_MAX or re.search(r"[\x00-\x1f<>]", t):
        raise ValueError("A tag is 1 to %d characters, no special characters" % TAG_MAX)
    return t


@bp.post("/api/reviews/bulk")
def api_reviews_bulk():
    """0.6.9 My reviews › Select: one change on many of the user's own reviews. Refs that are not the user's reviews
    are ignored. action "posted" (add / remove sites, only where they fit the title), "tags" (add / remove), "delete".
    0.9.7: "share" (shared true / false, with the spoiler answer) and "spoilers" (the answer alone)."""
    b = body()
    me = owner()
    refs, action = b.get("refs"), b.get("action")
    if not isinstance(refs, list) or not refs or action not in ("posted", "tags", "delete", "share", "spoilers"):
        return jsonify(ok=False, msg="Choose some reviews and a change"), 400
    want = {str(x) for x in refs[:BULK_MAX]}
    rows = [r for r in review_rows(me) if r["ref"] in want]
    add, rem = b.get("add") or [], b.get("remove") or []
    if not isinstance(add, list) or not isinstance(rem, list):
        return jsonify(ok=False, msg="Invalid change"), 400
    changed, skipped = 0, 0
    seen, stale = b.get("seen"), 0
    if isinstance(seen, dict) and (action in ("delete", "spoilers") or (action == "share" and b.get("shared") is True)):
        # 0.9.8: only the reviews the page showed: one written or changed since is left as it is ("Only me" always works)
        same = [r for r in rows if not isinstance(seen.get(r["ref"]), str) or seen[r["ref"]] == (r["updated"] or "")]
        rows, stale = same, len(rows) - len(same)
    if action == "delete":
        with db() as c:
            c.executemany("DELETE FROM reviews WHERE owner = ? AND ref = ?", [(me, r["ref"]) for r in rows])
            from . import reviewstack
            reviewstack.drop_titles(c, me, [r["ref"] for r in rows])   # 0.8.19: a title goes with all its reviews
            c.commit()
        log("app", "%s deleted %d reviews at once" % (me, len(rows)))
        return jsonify(ok=True, changed=len(rows), skipped=0, stale=stale)
    if action in ("share", "spoilers"):
        sh, sp = b.get("shared"), b.get("spoilers")
        if not shared.on() and not (action == "share" and sh is False):   # "Only me" always works
            return jsonify(ok=False, msg="Sharing reviews is switched off on this Reviewarr"), 403
        if action == "share" and not isinstance(sh, bool):
            return jsonify(ok=False, msg="Say who can read them"), 400
        if (action == "spoilers" or sh) and sp not in (shared.ANSWERS if action == "spoilers" else shared.ANSWERS + ("later",)):
            return jsonify(ok=False, need="spoilers", msg="Say whether they contain spoilers"), 400
        if action == "spoilers":
            shared.answer(me, [r["ref"] for r in rows], sp)
            return jsonify(ok=True, changed=len(rows), skipped=0, stale=stale)
        n, left = shared.bulk(me, rows, sh, sp)
        return jsonify(ok=True, changed=n, skipped=left, stale=stale)
    if action == "posted":
        from . import reviewlinks
        from .db import get_prefs
        p = get_prefs(me)
        add_s, rem_s = {str(x) for x in add[:40]}, {str(x) for x in rem[:40]}
        add_s &= {s["id"] for s in reviewlinks.posted_sites(p)}   # only real sites of the user
        updates = []
        for r in rows:
            item = find(r["plex_key"], r["ref"], listed=True)
            if item and item["ref"] != r["ref"]:
                item = None
            show = lib["items"].get(item.get("show_key") or "") if item else None
            fit = {s["id"] for s in reviewlinks.posted_sites(p, item, show)}
            new = reviewlinks.clean_posted(p, [x for x in r["posted"] if x not in rem_s] + sorted(add_s & fit), item, show)
            skipped += bool(add_s - fit)
            if new != r["posted"]:
                updates.append(("|".join(new), me, r["ref"]))
        with db() as c:
            c.executemany("UPDATE reviews SET posted = ? WHERE owner = ? AND ref = ?", updates)
            c.commit()
        return jsonify(ok=True, changed=len(updates), skipped=skipped)
    try:
        add_t, rem_t = [_tag_clean(t) for t in add[:TAGS_PER_ITEM]], {_tag_clean(t).lower() for t in rem[:200]}
    except ValueError as e:
        return jsonify(ok=False, msg=str(e)), 400
    tm = tag_map(me)
    with db() as c:
        for r in rows:
            old = tm.get(r["ref"], [])
            new, seen = [], set()
            for t in [t for t in old if t.lower() not in rem_t] + add_t:
                if t.lower() not in seen:
                    seen.add(t.lower())
                    new.append(t)
            if len(new) > TAGS_PER_ITEM:
                skipped += 1
                continue
            if new != old:
                c.execute("DELETE FROM tags WHERE owner = ? AND ref = ?", (me, r["ref"]))
                c.executemany("INSERT INTO tags (owner, ref, tag) VALUES (?,?,?)", [(me, r["ref"], t) for t in new])
                changed += 1
        c.commit()
    return jsonify(ok=True, changed=changed, skipped=skipped)


@bp.post("/api/drafts")
def api_drafts_save():
    b = body()
    ref = text(b.get("ref")).strip()
    item = find(text(b.get("key")), ref)
    if not ref or (not item and not get_review(ref, owner())):
        return jsonify(ok=False, msg="Title not found"), 404
    title, words, notes = text(b.get("title"), 300), text(b.get("body"), 50000), text(b.get("notes"), 5000)
    if (title or words or notes) and room.full(owner()):
        return jsonify(ok=False, msg=room.FULL), 400
    try:
        rating = parse_rating(b.get("rating"))
    except (TypeError, ValueError):
        rating = None
    who = owner()
    from . import reviewstack
    target = reviewstack.target_of(b)
    if target is None:
        return jsonify(ok=False, msg="Invalid review"), 400
    kept = reviewstack.drafts(who, ref).get(target) if target else _draft_of(who, ref)
    if reviewstack.newer(kept, b.get("seen"), title, words, notes):   # 0.9.9: a newer draft of another page or device
        return jsonify(ok=False, need="newer", msg="A newer draft was written on another page or device", draft=kept), 409
    at = now()
    share = shared.draft_choice(b)
    if shared.taken_back(b, share, shared.shared_now(who, ref, target)):
        share = (0, share[1])
    if target:   # 0.9.6: a second review, or an earlier one, is kept while it is written too
        w = text(b.get("written"), 10)
        if not reviewstack.save_draft(who, ref, target, title, words, notes, rating, w if re.fullmatch(r"\d{4}-\d{2}-\d{2}", w) else "", at, share):
            return jsonify(ok=False, msg="Review not found"), 404
        return jsonify(ok=True, at=at)
    with db() as c:
        if not (title.strip() or words.strip() or notes.strip()) and rating is None:   # 0.9.6: a rating picked and not saved is kept too (To review › Rated)
            c.execute("DELETE FROM drafts WHERE owner = ? AND ref = ?", (who, ref))
        else:
            c.execute("""INSERT INTO drafts (owner, ref, item_key, label, level, title, body, notes, rating, updated, shared, spoilers)
                         VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(owner, ref) DO UPDATE SET item_key=excluded.item_key,
                         label=excluded.label, level=excluded.level, title=excluded.title, body=excluded.body,
                         notes=excluded.notes, rating=excluded.rating, updated=excluded.updated,
                         shared=excluded.shared, spoilers=excluded.spoilers""",
                      (who, ref, item["key"] if item else "", item["label"] if item else "", item["level"] if item else "",
                       title, words, notes, rating, at) + tuple(share))
        c.commit()
    return jsonify(ok=True, at=at)


# 0.8.2 quick notes: private to the user (owner()), on a title of the library
def _note_id(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 < v < 2 ** 62 else None   # SQLite integers are 64-bit


@bp.post("/api/notes")
def api_notes_save():
    b = body()
    item = find(text(b.get("key")), text(b.get("ref")).strip())
    if not item:
        return jsonify(ok=False, msg="Title not found"), 404
    nid = None
    if b.get("id") is not None:
        nid = _note_id(b.get("id"))
        if nid is None:
            return jsonify(ok=False, msg="Note not found"), 404
    who = owner()
    if room.full(who):
        return jsonify(ok=False, msg=room.FULL), 400
    words = text(b.get("body"), qnotes.MAX_CHARS)
    other = qnotes.newer(who, item["ref"], nid, words, b.get("seen"))
    if other:   # 0.9.9: changed on another page or device: never written over
        return jsonify(ok=False, need="newer", msg="This note was changed on another page or device", note=other), 409
    note, err = qnotes.save(who, item, words, nid)
    if err:
        return jsonify(ok=False, msg=err), 404 if err == "Note not found" else 400
    return jsonify(ok=True, note=note, notes=qnotes.for_ref(who, item["ref"]))


@bp.post("/api/notes/delete")
def api_notes_delete():
    nid = _note_id(body().get("id"))
    if nid is None or not qnotes.delete(owner(), nid):
        return jsonify(ok=False, msg="Note not found"), 404
    return jsonify(ok=True)


# --------------------------------------------------------------------------
# 0.8.3 titles added by hand (manual.py): search TMDB, add, mark watched, remove. Each user only ever reads and writes
# their own; a key of someone else's title is not found.
# --------------------------------------------------------------------------
@bp.get("/api/similar")
def api_similar():
    """0.8.4 More like this: library titles like this one (the viewer's watched marks, ratings and own titles)."""
    who = owner()
    key = request.args.get("key") or ""
    item = any_item(key)
    if too_often("similar", 120, 60):
        return jsonify(ok=False, items=[], msg="Too many requests: wait a minute"), 429
    outside = []
    if item is None:   # 0.8.7: a page from Discover: the library titles like it, and TMDB's others as Discover posters
        item = outside_item(key)
        if item is None:
            return jsonify(ok=False, items=[]), 404
        from . import external
        try:
            outside = external.outside_like(item, who)
        except Exception as e:  # noqa: BLE001  a bonus row: never break the page
            log("discover", "More like this from TMDB not built (%s)" % type(e).__name__, "warn")
    from . import similar
    _, rolled = new_keys(who)
    tm, rv = tag_map(who), reviewed_map(who)
    return jsonify(ok=True, items=[brief(i, rolled, tm, rv) for i, _ in similar.candidates(item, who)], outside=outside)


@bp.get("/api/manual/search")
def api_manual_search():
    from . import tmdb
    q = (request.args.get("q") or "").strip()[:100]
    n = 3 if request.args.get("n") == "3" else 20
    if len(q) < 2:
        return jsonify(results=[])
    if not tmdb.key():
        return jsonify(results=[], need="tmdb", msg="TMDB is not set up (Settings › Integrations)")
    if too_often("tmdb-search", 60, 60):
        return jsonify(results=[], msg="Too many searches at once: try again in a minute"), 429
    from . import manual
    who = owner()
    have = {(i["level"], str(i.get("tmdb") or "")) for i in list(lib["items"].values()) + manual.tops(who) if i["level"] in ("movie", "show")}
    out = []
    for r in tmdb.multi_search(q)[:n]:
        r = dict(r, have=(r["kind"], str(r["tmdb"])) in have)
        r["poster"] = "/api/tmdb-img?p=" + r["poster"] if r.get("poster") else ""
        out.append(r)
    return jsonify(results=out)


@bp.post("/api/manual/add")
def api_manual_add():
    from . import manual
    b = body()
    kind, tid, at = text(b.get("kind")), b.get("tmdb"), text(b.get("watched"), 10)
    if kind not in manual.KINDS or isinstance(tid, bool) or not isinstance(tid, int) or not 0 < tid < 10 ** 9:
        return jsonify(ok=False, msg="Unknown title"), 400
    if too_often("manual-add", 20, 60) or too_often("manual-add-day", 300, 86400):
        return jsonify(ok=False, msg="Too many titles at once: try again later"), 429
    key, err = manual.add(owner(), kind, tid, at)
    if err:
        return jsonify(ok=False, msg=err), 409 if err in ("Already in your library", "You already added it") else 400
    return jsonify(ok=True, key=key)


@bp.post("/api/manual/watch")
def api_manual_watch():
    from . import manual
    b = body()
    try:
        done = manual.set_watched(owner(), text(b.get("key"), 240), text(b.get("watched"), 10))
    except ValueError:
        return jsonify(ok=False, msg="Unknown date"), 400
    if not done:
        return jsonify(ok=False, msg="Title not found"), 404
    return jsonify(ok=True)


@bp.post("/api/manual/remove")
def api_manual_remove():
    from . import manual
    if not manual.remove(owner(), text(body().get("key"), 40)):
        return jsonify(ok=False, msg="Title not found"), 404
    return jsonify(ok=True)


@bp.post("/api/notes/clear")
def api_notes_clear():
    """0.8.3 Erase all notes of one title (only the signed-in user's own)."""
    ref = text(body().get("ref")).strip()
    if not ref:
        return jsonify(ok=False, msg="Title not found"), 404
    return jsonify(ok=True, erased=qnotes.clear(owner(), ref))


@bp.post("/api/drafts/delete")
def api_drafts_delete():
    from . import reviewstack
    b = body()
    ref, target = text(b.get("ref")), reviewstack.target_of(b)
    if target is None:
        return jsonify(ok=False, msg="Invalid review"), 400
    with db() as c:
        if target:
            reviewstack.drop_draft(c, owner(), ref, target)
        else:
            c.execute("DELETE FROM drafts WHERE owner = ? AND ref = ?", (owner(), ref))
        c.commit()
    return jsonify(ok=True)


@bp.get("/api/drafts")
def api_drafts():
    return jsonify(drafts=draft_rows(owner()))


@bp.get("/api/reviews/export")
def api_reviews_export():
    return export_rows(_with_older(review_rows(owner()), owner()), request.args.get("format"))


def _with_older(rows, who):
    """0.8.19: an export holds every review, the earlier ones of a title too (each its own row, with its own date)."""
    from . import reviewstack
    out = []
    for r in rows:
        out.append(r)
        for o in reviewstack.older(who, r["ref"]):
            out.append(dict(r, title=o["title"], body=o["body"], rating=o["rating"], created=o["created"], updated=o["updated"], posted=o["posted"]))
    return out


@bp.post("/api/reviews/export")
def api_reviews_export_some():
    """0.6.9 My reviews › Select › Export: only the chosen reviews of the user (other refs are ignored)."""
    b = body()
    refs = b.get("refs")
    if not isinstance(refs, list) or not refs:
        return jsonify(ok=False, msg="Choose some reviews first"), 400
    want = {str(x) for x in refs[:BULK_MAX]}
    return export_rows(_with_older([r for r in review_rows(owner()) if r["ref"] in want], owner()), b.get("format"))


def _cell(v):
    """0.9.8: also behind ; or a tab, where a spreadsheet of another country starts a new cell.
    A spreadsheet must not run a cell as a formula: text starting with = + - @ (or a tab / return) gets a leading '
    (titles and genres come from Plex and TMDB; audit 0.7.0). 0.8.18: reviews can now come from any imported file, so
    also behind leading spaces or line breaks, the full-width signs some spreadsheets read as the same, and | (DDE)."""
    if not isinstance(v, str):
        return v
    v = _NEW_CELL.sub(r"\1'\2", v)
    return "'" + v if v.lstrip(" \t\r\n")[:1] in FORMULA_START else v


FORMULA_START = ("=", "+", "-", "@", "|", "\t", "\r", "＝", "＋", "－", "＠")
_NEW_CELL = re.compile(r"([;\t\r\n][ \t\r\n\"]*)([=+\-@|＝＋－＠])")   # a new line too: there another country's spreadsheet starts a row


def export_rows(rows, fmt):
    rows = [{k: r[k] for k in REVIEW_COLS} for r in rows]   # the columns of the table only
    if fmt == "md":
        return markdown_export(rows)
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=REVIEW_COLS)
        w.writeheader()
        w.writerows([{k: _cell(v) for k, v in dict(r, genres=", ".join(r["genres"]), posted=", ".join(r["posted"])).items()}
                     for r in rows])
        return Response(buf.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=reviews.csv"})
    return Response(json.dumps(rows, ensure_ascii=False, indent=2), mimetype="application/json",
                    headers={"Content-Disposition": "attachment; filename=reviews.json"})


def markdown_export(rows):
    tm = tag_map(owner())
    buf, names = io.BytesIO(), set()
    q = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for r in rows:
            base = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "", r["label"] or "").strip() or re.sub(r"[^A-Za-z0-9]+", "-", r["ref"])
            name, n = base + ".md", 1
            while name.lower() in names:
                n += 1
                name = "%s (%d).md" % (base, n)
            names.add(name.lower())
            imdb = "https://www.imdb.com/title/%s/" % r["imdb"] if r["imdb"] and r["level"] in ("movie", "show", "episode") else ""
            head = ["---", "title: " + q(r["title"] or r["label"]), "media: " + q(r["label"]), "type: " + (r["level"] or "")]
            if r["rating"] is not None:
                head.append("rating: %s" % ai.fmt_rating(r["rating"]))
            head += ["genres: " + q(r["genres"]), "tags: " + q(tm.get(r["ref"], []))]
            if imdb:
                head.append("imdb: " + q(imdb))
            if r["posted"]:
                head.append("posted: " + q(r["posted"]))
            head += ["created: " + q(r["created"]), "updated: " + q(r["updated"]), "---", ""]
            if r["title"]:
                head += ["# " + r["title"], ""]
            z.writestr(name, "\n".join(head) + (r["body"] or "") + "\n")
    return Response(buf.getvalue(), mimetype="application/zip", headers={"Content-Disposition": "attachment; filename=reviews-markdown.zip"})


# --------------------------------------------------------------------------
# Tags
# --------------------------------------------------------------------------
@bp.get("/api/tags")
def api_tags():
    with db() as c:
        rows = c.execute("SELECT tag, COUNT(*) FROM tags WHERE owner = ? GROUP BY tag ORDER BY tag", (owner(),)).fetchall()
    return jsonify(tags=[{"tag": t, "count": n} for t, n in rows])


def _tags_change(who, ref, b):
    """0.9.9: {add, remove}: only what was clicked, so a tag added meanwhile on another device stays."""
    add, rem = b.get("add") or [], b.get("remove") or []
    if not isinstance(add, list) or not isinstance(rem, list):
        return jsonify(ok=False, msg="Tags expected"), 400
    try:
        add, rem = [_tag_clean(t) for t in add[:TAGS_PER_ITEM]], {str(t).strip().lower() for t in rem[:200]}
    except ValueError as e:
        return jsonify(ok=False, msg=str(e)), 400
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        new, have = [], set()
        for t in [r[0] for r in c.execute("SELECT tag FROM tags WHERE owner = ? AND ref = ? ORDER BY tag", (who, ref)) if r[0].lower() not in rem] + add:
            if t.lower() not in have:
                have.add(t.lower())
                new.append(t)
        if add and len(new) > TAGS_PER_ITEM:
            return jsonify(ok=False, msg="At most %d tags per title" % TAGS_PER_ITEM), 400
        c.execute("DELETE FROM tags WHERE owner = ? AND ref = ?", (who, ref))
        c.executemany("INSERT INTO tags (owner, ref, tag) VALUES (?,?,?)", [(who, ref, t) for t in new])
        c.commit()
    return jsonify(ok=True, tags=sorted(new, key=str.lower))


@bp.post("/api/tags")
def api_tags_set():
    b = body()
    ref = str(b.get("ref", ""))
    if not ref or not find(None, ref):
        return jsonify(ok=False, msg="Title not found"), 404
    if "add" in b or "remove" in b:
        return _tags_change(owner(), ref, b)
    clean, seen_l = [], set()
    if not isinstance(b.get("tags") or [], list):
        return jsonify(ok=False, msg="Tags expected"), 400
    for t in b.get("tags") or []:
        t = re.sub(r"\s+", " ", str(t)).strip()
        if not t or len(t) > TAG_MAX or re.search(r"[\x00-\x1f<>]", t):
            return jsonify(ok=False, msg="A tag is 1 to %d characters, no special characters" % TAG_MAX), 400
        if t.lower() not in seen_l:
            seen_l.add(t.lower())
            clean.append(t)
    if len(clean) > TAGS_PER_ITEM:
        return jsonify(ok=False, msg="At most %d tags per title" % TAGS_PER_ITEM), 400
    who = owner()
    with db() as c:
        c.execute("DELETE FROM tags WHERE owner = ? AND ref = ?", (who, ref))
        c.executemany("INSERT INTO tags (owner, ref, tag) VALUES (?,?,?)", [(who, ref, t) for t in clean])
        c.commit()
    return jsonify(ok=True, tags=sorted(clean, key=str.lower))


# --------------------------------------------------------------------------
# Review assistant
# --------------------------------------------------------------------------
@bp.get("/api/me/assistant")
def me_assistant():
    from . import aikeys
    who = owner()
    p = ai.ai_prefs(who)
    return jsonify(prefs=p, limits={"instructions": ai.INSTRUCTIONS_MAX, "notes": ai.NOTES_MAX}, web={k: v["name"] for k, v in ai.WEB.items()}, api=ai.api_available(), api_names=ai.API,
                   label=ai.button_label(p), own=aikeys.status(who), choices=ai.choices(who),
                   shared_left=ai.shared_left(who) if ai.api_available() else None)


@bp.post("/api/me/assistant")
def me_assistant_save():
    b, same = body(), lambda v: text(v).replace("\r\n", "\n").strip()
    if "instructions" in b and "seen" in b:   # 0.9.9: seen: the instructions the page was opened with; newer ones are never replaced without asking
        cur = ai.ai_prefs(owner())["instructions"]
        if same(cur) not in (same(b["seen"]), same(b["instructions"])):
            return jsonify(ok=False, need="newer", instructions=cur, msg="Your instructions were changed on another page or device"), 409
    p, err = ai.save_ai_prefs(owner(), b)
    if err:
        return jsonify(ok=False, msg=err), 400
    return jsonify(ok=True, prefs=p, label=ai.button_label(p))


def _with_quick_notes(b, who, item):
    """The impressions typed for the assistant, plus the user's quick notes on the title only when they ask (0.8.2:
    never by default)."""
    typed = text(b.get("notes"))
    if b.get("quick_notes") is not True:
        return typed
    extra = qnotes.for_ai(who, item["ref"], typed)
    lead = typed.strip() + "\n\n" if typed.strip() else ""
    return lead + ("My notes while watching:\n" + extra if extra else "")


@bp.post("/api/review-prompt")
def review_prompt():
    b = body()
    item = find(b.get("key"))
    if not item:
        return jsonify(ok=False, msg="Title not found. Run a scan."), 404
    who = owner()
    try:
        rating = parse_rating(b.get("rating"))
    except (TypeError, ValueError):
        return jsonify(ok=False, msg="Invalid rating"), 400
    long = ai.notes_problem(text(b.get("notes")))
    if long:
        return jsonify(ok=False, msg=long), 400
    prompt = ai.build_prompt(item, who, _with_quick_notes(b, who, item), rating)
    p = ai.ai_prefs(who)
    url, prefilled = ai.web_target(p, prompt)
    return jsonify(ok=True, prompt=prompt, url=url, prefilled=prefilled, label=ai.button_label(p))


_draft_lock = threading.Lock()


@bp.post("/api/review-draft")
@outbound
def review_draft():
    from . import aikeys
    who = owner()
    if not aikeys.may_draft(who):   # 0.7.4: per user, whatever the key
        return jsonify(ok=False, msg="Too many drafts in a minute. Try again shortly."), 429
    b = body()
    item = find(b.get("key"))
    if not item:
        return jsonify(ok=False, msg="Title not found. Run a scan."), 404
    try:   # before the draft is counted
        rating = parse_rating(b.get("rating"))
    except (TypeError, ValueError):
        return jsonify(ok=False, msg="Invalid rating"), 400
    long = ai.notes_problem(text(b.get("notes")))
    if long:
        return jsonify(ok=False, msg=long), 400
    p = ai.ai_prefs(who)
    if p["api"] == aikeys.ASK:
        return jsonify(ok=False, msg="You removed the key Generate here used. Choose another one in Settings › Review assistant."), 409
    choice = p["api"] or (ai.choices(who) or [""])[0]   # "First available": the user's own keys, then the shared ones
    if not p["api"] and choice and not choice.startswith("own:") and b.get("service") != choice and any(x["set"] for x in aikeys.status(who).values()):
        # 0.9.8: their own service is not ready: the notes do not go to another one without a word
        return jsonify(ok=False, service=choice, name=ai.API[choice], msg="Your own AI service is not ready: nothing was sent."), 409
    with _draft_lock:   # checked and counted together: drafts started at once cannot pass the limit (audit 0.8.0)
        left = ai.shared_left(who) if not choice.startswith("own:") else None
        if left and left[0] >= left[1]:   # 0.7.4: the monthly limit of the shared keys (admins never count)
            return jsonify(ok=False, msg=ai.limit_message(left[1])), 429
        aikeys.count_draft(who, choice)
    try:
        title, words = ai.draft_via_api(choice, ai.build_prompt(item, who, _with_quick_notes(b, who, item), rating), who)
    except ai.NotAnswered as e:
        aikeys.uncount_draft(who, choice)   # nothing written: it does not count
        return jsonify(ok=False, msg=str(e)), 502
    except RuntimeError as e:   # the provider answered, with nothing to use: it is billed all the same
        return jsonify(ok=False, msg=str(e)), 502
    return jsonify(ok=True, title=title, body=words)


@bp.post("/api/parse-draft")
def parse_draft_route():
    title, text = ai.parse_draft(body().get("text") or "")
    return jsonify(ok=bool(text), title=title, body=text)


# --------------------------------------------------------------------------
# Stats
# --------------------------------------------------------------------------
@bp.get("/api/history")
def api_history():
    """0.8.13 Settings › Viewing history: the plays counted in Stats, a page at a time. Whose: the same rule as Stats
    (each user their own; an admin anyone, or "all"). The filters only narrow the list."""
    from . import history
    a = request.args
    arg = (a.get("user") or "").strip()[:80] or None
    uid = tautulli_user(arg)
    if uid == NOBODY:
        return jsonify(rows=[], total=0, page=1, pages=1, people=[])
    try:
        page = int(a.get("page") or 1)
    except ValueError:
        page = 1
    d = history.rows(uid, a.get("server") or "", a.get("kind") or "", a.get("state") or "", page,
                     a.get("sort") or "date", a.get("dir") != "asc", a.get("find") or "")
    d["people"] = tautulli_users() if is_admin() else []
    d["user"] = "all" if not uid else (arg or "")
    return jsonify(d)


@bp.get("/api/stats")
def api_stats():
    from .stats import dashboard
    period = request.args.get("period") or ""
    if period != "all" and not re.fullmatch(r"(?:19|20)[0-9]{2}", period):   # a year there can be plays of
        period = ""
    # whose plays: your own; an admin may pick another Tautulli user or "all" (tautulli_user checks the role)
    uid = tautulli_user((request.args.get("user") or "").strip() or None)
    d = dashboard(owner(), period, uid)
    if not uid:
        d["user"] = "all"
    elif is_admin() and (request.args.get("user") or "").strip().startswith("u:"):   # 0.8.13
        d["user"] = request.args.get("user").strip()[:80]
    d["me"] = "u:" + owner()   # the picker shows yourself when nobody else was asked for
    d["start"] = "" if (d.get("kpis") or {}).get("titles") else start_hint(owner())
    return jsonify(d)


@bp.get("/api/upcoming")
def api_upcoming():
    return jsonify(upcoming())
