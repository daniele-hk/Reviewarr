"""Notifications, followed titles and Soon in theaters."""
import hashlib
import os
import re
import urllib.parse
from datetime import date, timedelta

from flask import Blueprint, Response, jsonify, request, send_file

from . import arr, notify, tmdb
from .auth import admin_required, is_admin, outbound, owner, tmdb_often, too_often
from .library import lib
from .logs import log
from .settings import load_settings, update_section
from .util import CACHE_DIR, json_body, mapping, safe_error, text, whole, write_file

bp = Blueprint("notify", __name__)
IMG_DIR = os.path.join(CACHE_DIR, "tmdb_img")


def body():
    return json_body()


def _int(v):
    return whole(v, 0, 0, 2 ** 53)   # floats and huge numbers gave 500s (audit 0.8.0)


# --------------------------------------------------------------------------
# Channels and rules
# --------------------------------------------------------------------------
@bp.get("/api/notify")
def notify_get():
    who = owner()
    return jsonify(channels=notify.channels(who), rules=notify.rules(who), kinds=[k for k in notify.KINDS if k != "apprise" or is_admin()],
                   days=notify.DAY_CHOICES, follows=notify.follows(who), tmdb=bool(tmdb.key()))


@bp.post("/api/notify/test")
@outbound
def notify_test():
    """Sends a test message: to a saved channel (id) or to the details in the form, without saving them."""
    who, b = owner(), body()
    if too_often("notify-test"):
        return jsonify(ok=False, msg="Too many tests in a minute. Wait a little."), 429
    title, text = "Reviewarr test", "If you can read this, Reviewarr can reach you here."
    if b.get("id"):
        ch = notify.channel_url(who, _int(b["id"]))
        if not ch or not ch["url"]:
            return jsonify(ok=False, msg="Channel not found"), 404
        ok, msg = notify.send(ch["url"], title, text, local_ok=is_admin())
        notify.mark_channel(ch["id"], ok, msg)
        return jsonify(ok=ok, msg=msg)
    try:
        url, _ = notify.build_url(b.get("kind"), b.get("fields") or {}, is_admin())
    except notify.ChannelError as e:
        return jsonify(ok=False, msg=str(e))
    ok, msg = notify.send(url, title, text, local_ok=is_admin())
    return jsonify(ok=ok, msg=msg)


@bp.post("/api/notify/channels")
@outbound   # looks up the name of the user's ntfy or mail server
def notify_channel_add():
    who, b = owner(), body()
    if too_often("notify-channel", 10, 60):
        return jsonify(ok=False, msg="Too many changes at once: wait a minute"), 429
    try:
        cid = notify.add_channel(who, text(b.get("kind"), 20), text(b.get("name"), 100), mapping(b.get("fields")), is_admin())
    except notify.ChannelError as e:
        return jsonify(ok=False, msg=str(e)), 400
    log("security", "Notification channel added (%s)" % text(b.get("kind"), 20))
    return jsonify(ok=True, id=cid, channels=notify.channels(who))


@bp.post("/api/notify/channels/delete")
def notify_channel_delete():
    who = owner()
    if not notify.delete_channel(who, _int(body().get("id"))):
        return jsonify(ok=False, msg="Channel not found"), 404
    log("security", "Notification channel removed")
    return jsonify(ok=True, channels=notify.channels(who))


@bp.post("/api/notify/channels/icon")
@outbound
def notify_channel_icon():
    """multipart with a file (Discord: the webhook picture) or JSON {id, url} (the icon address)."""
    who = owner()
    if too_often("notify-channel", 10, 60):
        return jsonify(ok=False, msg="Too many changes at once: wait a minute"), 429
    try:
        if request.files.get("file"):
            notify.upload_discord_icon(who, _int(request.form.get("id")), request.files["file"].read(1024 * 1024 + 1))
        else:
            b = body()
            notify.set_icon_url(who, _int(b.get("id")), str(b.get("url") or "").strip())
    except notify.ChannelError as e:
        return jsonify(ok=False, msg=str(e)), 400
    return jsonify(ok=True, channels=notify.channels(who))


@bp.get("/api/notify/channels/<int:cid>/icon")
def notify_channel_icon_get(cid):
    if not any(c["id"] == cid for c in notify.channels(owner())):   # only the owner sees it
        return Response(status=404)
    p, mime = notify.icon_file(cid)
    if not p:
        return Response(status=404)
    resp = send_file(p, mimetype=mime, max_age=0)
    resp.headers["Cache-Control"] = "private, no-cache"
    return resp


@bp.post("/api/notify/channels/enable")
def notify_channel_enable():
    who, b = owner(), body()
    if not notify.set_channel_enabled(who, _int(b.get("id")), bool(b.get("on"))):
        return jsonify(ok=False, msg="Channel not found"), 404
    return jsonify(ok=True, channels=notify.channels(who))


@bp.post("/api/notify/rules")
def notify_rules():
    who = owner()
    ids = {c["id"] for c in notify.channels(who)}
    return jsonify(ok=True, rules=notify.save_rules(who, body().get("rules"), ids))


# --------------------------------------------------------------------------
# In-app notices (the bell)
# --------------------------------------------------------------------------
@bp.get("/api/notices")
def notices_get():
    items, unread = notify.notices(owner(), 40 if request.args.get("count") is None else 0)   # 0.8.16: the unread ones and the last 40 read
    return jsonify(items=items, unread=unread)


@bp.post("/api/notices/read")
def notices_read():
    notify.mark_read(owner(), _int(body().get("id")) or None)
    return jsonify(ok=True)


@bp.post("/api/notices/keep")
def notices_keep():
    """Season finished, review already written › Keep as it is (only the user's own notice of that kind)."""
    if not notify.keep_season_review(owner(), _int(body().get("id"))):
        return jsonify(ok=False, msg="Notice not found"), 404
    return jsonify(ok=True)


# --------------------------------------------------------------------------
# Follow
# --------------------------------------------------------------------------
@bp.post("/api/follow")
def follow_set():
    who, b = owner(), body()
    k = text(b.get("kind"))
    kind = "show" if k in ("show", "episode", "tv") else "person" if k == "person" else "movie"
    tmdb_id = b.get("tmdb") if isinstance(b.get("tmdb"), (str, int)) and not isinstance(b.get("tmdb"), bool) else ""
    imdb, title, year, poster = text(b.get("imdb"), 20), text(b.get("title"), 300), whole(b.get("year"), None, 1800, 3000), text(b.get("poster"), 200)
    from .library import find
    item = find(str(b.get("key") or "")) if b.get("key") else None   # library item, or a movie only in Radarr (tmdb:movie:<id>)
    if item and item["level"] in ("movie", "show"):   # trust the library over the page
        kind, tmdb_id, imdb, title, year = item["level"], item.get("tmdb") or tmdb_id, item.get("imdb") or imdb, item["title"], item.get("year")
    try:
        if item and item.get("external") and not poster:
            poster = item.get("poster_path") or ""
        notify.set_follow(who, kind, tmdb_id, imdb, title, year, poster, item["key"] if item and not item.get("external") else "", bool(b.get("on", True)))
    except ValueError as e:
        return jsonify(ok=False, msg=str(e)), 400
    return jsonify(ok=True, on=bool(b.get("on", True)))


def follows_ahead(mine):
    """0.8.19: what the Following page needs and the cache does not have is asked together (dates, people, next episodes,
    Radarr's list); one after another they took 5 seconds."""
    from . import arr
    movies = [f["tmdb"] for f in mine if f["kind"] == "movie" and f["tmdb"]]
    jobs = tmdb.dates_ahead(movies)
    jobs += [(tmdb.movie_info, f["tmdb"]) for f in mine if f["kind"] == "movie" and f["tmdb"] and not f["imdb"]]
    people = [f["tmdb"] for f in mine if f["kind"] == "person"]
    jobs += [(tmdb.person_upcoming, p) for p in people]
    jobs += [(notify.show_next, f) for f in mine if f["kind"] == "show"]
    if people and arr.configured("radarr"):
        jobs.append((lambda _: arr.radarr_tmdb_ids(), None))
    tmdb.ahead(jobs)


@bp.get("/api/follows")
def follows_get():
    """Everything the user follows, with what comes next for each title (Following page)."""
    who = owner()
    from .library import by_imdb_index, img_url
    from .routes import user_regions
    from .tmdb import ONGOING, release_dates, tmdb_cache
    regions = user_regions(who)
    today = date.today()
    by_imdb = by_imdb_index()
    by_tmdb = {str(i.get("tmdb")): i for i in lib["items"].values() if i["level"] in ("movie", "show") and i.get("tmdb")}
    out = []
    mine = notify.follows(who)
    follows_ahead(mine)
    for f in mine:
        item = lib["items"].get(f["key"] or "") or by_tmdb.get(f["tmdb"] or "-") or by_imdb.get(f["imdb"] or "-")
        if item and item["level"] != f["kind"]:
            item = None
        d = dict(f, muted_now=notify.is_muted(f), anime=bool(item and item.get("anime")), next="", what="", status="", imdb=f["imdb"],
                 link="", poster_url="")
        if item:
            d["link"], d["poster_url"] = "#/title/" + item["key"], img_url(item)
        elif f["kind"] == "movie" and f["tmdb"]:
            d["link"] = "#/title/tmdb:movie:" + f["tmdb"]
        if not d["poster_url"] and f["poster"]:
            d["poster_url"] = "/api/tmdb-img?p=" + f["poster"]
        if f["kind"] == "person":
            ms = tmdb.person_upcoming(f["tmdb"])
            dated = [m for m in ms if m["date"]]
            if dated:
                d["next"], d["what"] = dated[0]["date"], dated[0]["title"]
            d["status"] = ("%d new movie%s expected" % (len(ms), "" if len(ms) == 1 else "s")) if ms else "No new movie announced"
            # each coming movie with its cover, whether it is in Radarr already and whether you follow it
            from . import arr
            in_radarr = arr.radarr_tmdb_ids() if arr.configured("radarr") else set()
            fmovies = {x["tmdb"] for x in notify.follows(who) if x["kind"] == "movie"}
            d["movies"] = [dict(m, poster_url="/api/tmdb-img?p=" + m["poster"] if m.get("poster") else "", in_radarr=int(m["tmdb"]) in in_radarr,
                                followed=str(m["tmdb"]) in fmovies) for m in ms[:4]]
            d["can_add"] = can_add("radarr")
            d["link"] = "#/person/" + urllib.parse.quote(f["title"])
            if f["poster"]:
                d["poster_url"] = "/api/tmdb-img?p=" + f["poster"]
        elif f["kind"] == "show":
            n = notify.show_next(f)
            st = (tmdb_cache["shows"].get(f["imdb"]) or {}).get("status") or n.get("status") or ""
            d["status"] = "Returning" if st in ONGOING else ("Ended" if st else "")
            if n.get("date"):
                d["next"], d["what"] = n["date"], notify._ep_label(n)
            if not d["link"] and f["tmdb"]:
                d["link"] = "https://www.themoviedb.org/tv/%s" % f["tmdb"]
        elif f["tmdb"]:
            cin, dig = notify.movie_dates(f["tmdb"], regions)
            phys = min([v["5"] for v in release_dates(f["tmdb"]).values() if v.get("5")] or [""])
            steps = [(cin, "In cinemas"), (dig, "Digital release"), (date.fromisoformat(phys) if phys else None, "Physical release")]
            d["steps"] = [dict(s, past=bool(s["date"] and s["date"] < today.isoformat()), on=s["key"] in f["steps"])
                          for s in notify.step_status(f["tmdb"], regions)]
            ahead = sorted((s for s in steps if s[0] and s[0] >= today), key=lambda s: s[0])
            if ahead:
                d["next"], d["what"] = ahead[0][0].isoformat(), ahead[0][1]
            else:
                d["status"] = "Out everywhere" if any(s[0] for s in steps) else ""
            if not d["imdb"]:
                d["imdb"] = tmdb.movie_info(f["tmdb"]).get("imdb") or ""
        out.append(d)
    return jsonify(items=out, today=today.isoformat())


@bp.get("/api/person/follow")
def person_follow_get():
    p = {} if tmdb_often() else tmdb.person_search(request.args.get("name", ""))
    if not p:
        return jsonify(can=False, on=False)
    return jsonify(can=True, on=notify.is_followed(owner(), "person", p["id"], ""), id=p["id"])


@bp.post("/api/person/follow")
@outbound
def person_follow():
    """Follow a director or an actor: told when TMDB lists a new movie of theirs."""
    b = body()
    if tmdb_often():
        return jsonify(ok=False, msg="Too many pages at once: wait a minute"), 429
    p = tmdb.person_search(str(b.get("name") or ""))
    if not p:
        return jsonify(ok=False, msg="TMDB does not know this person (or TMDB is not connected)"), 404
    try:
        notify.set_follow(owner(), "person", p["id"], "", p["name"], None, p.get("photo") or "", "", bool(b.get("on", True)))
    except ValueError as e:
        return jsonify(ok=False, msg=str(e)), 400
    return jsonify(ok=True, on=bool(b.get("on", True)))


@bp.post("/api/follow/steps")
def follow_steps():
    """Which releases of a followed movie to be told about: cinema, digital, physical."""
    b = body()
    steps = b.get("steps") if isinstance(b.get("steps"), list) else []
    n, steps = notify.set_steps(owner(), str(b.get("fkey") or ""), steps)
    if not n:
        return jsonify(ok=False, msg="Not followed"), 404
    return jsonify(ok=True, steps=steps)


@bp.post("/api/follow/mute")
def follow_mute():
    b = body()
    days = _int(b.get("days"))
    if days not in (0, -1, 1, 7, 30):
        return jsonify(ok=False, msg="Unknown choice"), 400
    n, val = notify.set_muted(owner(), str(b.get("fkey") or ""), days)
    if not n:
        return jsonify(ok=False, msg="Not followed"), 404
    return jsonify(ok=True, muted=val)


# --------------------------------------------------------------------------
# Soon in theaters
# --------------------------------------------------------------------------
@bp.get("/api/theaters")
def theaters_get():
    who = owner()
    from .routes import user_regions
    region = user_regions(who).get("cinema", "")
    t = tmdb.theaters(region)
    plan_b = not t["enabled"] and arr.configured("radarr")
    if plan_b:   # 0.9.6: without TMDB, the movies Radarr knows (its own cinema dates)
        t = dict(t, items=arr.theaters(date.today(), date.today() + timedelta(days=92)), enabled=True, error=arr.errors.get("radarr") or "")
    followed = {f["tmdb"] for f in notify.follows(who) if f["kind"] == "movie" and f["tmdb"]}
    have = {str(i.get("tmdb")): i["key"] for i in lib["items"].values() if i["level"] == "movie" and i.get("tmdb")}
    today = date.today()
    items = []
    for m in t["items"]:
        try:
            days = (date.fromisoformat(m["date"]) - today).days
        except ValueError:
            continue
        if days < 0:
            continue
        items.append(dict(m, days=days, followed=str(m["tmdb"]) in followed, key=have.get(str(m["tmdb"]), "")))
    in_radarr = arr.radarr_tmdb_ids() if arr.configured("radarr") else set()
    for m in items:
        m["in_radarr"] = m["tmdb"] in in_radarr
    return jsonify(items=items, building=t["building"], error=t["error"], enabled=t["enabled"], source="radarr" if plan_b else "tmdb",
                   region=region, can_add=can_add())


# --------------------------------------------------------------------------
# Add to Radarr / Sonarr (only adds: never changes or deletes)
# --------------------------------------------------------------------------
ARR_NAMES = {"radarr": "Radarr", "sonarr": "Sonarr"}
WHAT = {"radarr": "movies", "sonarr": "series"}


def can_add(app="radarr"):
    """0.8.7: only admins add straight away (they own the Radarr / Sonarr keys); everyone else requests (reqs.py)."""
    return arr.configured(app) and is_admin()


def _refused(app):
    return jsonify(ok=False, msg="Adding %s to %s is not allowed for your account" % (WHAT[app], ARR_NAMES[app])), 403


@bp.get("/api/<any(radarr,sonarr):app>/options")
def arr_options(app):
    if not can_add(app):
        return _refused(app)
    try:
        profiles, roots = arr.radarr_options() if app == "radarr" else arr.options(app)
    except Exception as e:  # noqa: BLE001
        return jsonify(ok=False, msg=safe_error(e, ARR_NAMES[app] + ": ")), 502
    d = load_settings()[app + "_add"]
    return jsonify(ok=True, profiles=profiles, roots=roots, profile=d["profile"], root=d["root"], search=d["search"], who=d["who"])


@bp.get("/api/<any(radarr,sonarr):app>/lookup")
def arr_lookup(app):
    """For entries without a known id (an anime from MyAnimeList): Radarr / Sonarr's own search by title."""
    if not can_add(app):
        return _refused(app)
    try:
        return jsonify(ok=True, results=arr.lookup(app, request.args.get("term", "")))
    except Exception as e:  # noqa: BLE001
        return jsonify(ok=False, msg=safe_error(e, ARR_NAMES[app] + ": ")), 502


@bp.post("/api/<any(radarr,sonarr):app>/add")
@outbound
def arr_add(app):
    if not can_add(app):
        return _refused(app)
    b = body()
    try:
        if app == "radarr":
            title = arr.radarr_add(_int(b.get("tmdb") or b.get("id")), _int(b.get("profile")), str(b.get("root") or ""), bool(b.get("search", True)))
        else:
            title = arr.sonarr_add(_int(b.get("tvdb") or b.get("id")), _int(b.get("profile")), str(b.get("root") or ""),
                                   bool(b.get("search", True)), bool(b.get("anime")))
    except ValueError as e:
        return jsonify(ok=False, msg=str(e)), 400
    except Exception as e:  # noqa: BLE001
        return jsonify(ok=False, msg=safe_error(e, ARR_NAMES[app] + ": ")), 502
    log("app", "Added to %s: %s" % (ARR_NAMES[app], title))
    # 0.8.9: whatever goes through Reviewarr is looked after by Library care, this Add too
    from .care import note_added
    ext = _int(b.get("tmdb") or b.get("id")) if app == "radarr" else _int(b.get("tvdb") or b.get("id"))
    if ext:
        note_added(owner(), {"tmdb": str(ext) if app == "radarr" else "", "title": title, "year": ""},
                   "movie" if app == "radarr" else ("anime" if b.get("anime") else "show"), app, ext, "Add to " + ARR_NAMES[app])
    return jsonify(ok=True, title=title)


@bp.post("/api/<any(radarr,sonarr):app>/add-settings")
@admin_required
def arr_add_settings(app):
    b = body()
    cur = load_settings()[app + "_add"]
    new = {"who": b.get("who") if b.get("who") in ("admin", "all") else cur["who"],   # kept from before 0.8.7: only admins add (can_add)
           "profile": _int(b.get("profile", cur["profile"])), "root": str(b.get("root", cur["root"]))[:300],
           "search": bool(b.get("search", cur["search"]))}
    update_section(app + "_add", **new)
    log("app", "%s: what is added by default changed (profile %s, folder %s, search %s)" % (ARR_NAMES[app], new["profile"], new["root"], "on" if new["search"] else "off"))
    return jsonify(ok=True, **new)


@bp.get("/api/tmdb-img")
def tmdb_img():
    """TMDB posters for titles that are not in the library (the page may only load images from Reviewarr itself)."""
    path, size = request.args.get("p") or "", request.args.get("s") or "w342"
    if not re.fullmatch(r"/[A-Za-z0-9_\-]+\.(jpg|jpeg|png|webp)", path) or size not in ("w342", "w780", "w1280"):   # w1280: the wide banners of collections
        return Response(status=404)
    from .images import type_of
    os.makedirs(IMG_DIR, exist_ok=True)
    f = os.path.join(IMG_DIR, hashlib.sha256((size + path).encode()).hexdigest() + ".img")
    if not os.path.exists(f):
        if not tmdb.key():
            return Response(status=404)
        try:
            data = tmdb.fetch_image(path, size)
        except Exception:  # noqa: BLE001
            resp = Response(status=404)
            resp.headers["Cache-Control"] = "private, max-age=300"
            return resp
        try:
            write_file(f, data)
        except OSError:   # another request is saving the same picture (Windows refuses a swap over an open file)
            if not os.path.exists(f):
                return Response(status=404)
    resp = send_file(f, mimetype=type_of(f), max_age=30 * 86400)
    resp.headers["Cache-Control"] = "private, max-age=%d" % (30 * 86400)
    return resp
