"""MyAnimeList, collections / franchises and review buttons."""
import re
from datetime import date
import threading
from urllib.parse import quote

from flask import Blueprint, jsonify, request

from . import colls, mal, netguard, reviewlinks
from .auth import admin_required, is_admin, outbound, outbound_slot, owner, tmdb_often, too_often
from .db import change_prefs, get_prefs
from .library import lib
from .logs import log
from .util import json_body, write_file

bp = Blueprint("media", __name__)


def body():
    return json_body()


# --------------------------------------------------------------------------
# MyAnimeList
# --------------------------------------------------------------------------
@bp.get("/api/mal/status")
def mal_status():
    return jsonify(mal.stats())


@bp.post("/api/mal/run")
@admin_required
def mal_run():
    """Checks that MyAnimeList answers (so a problem shows at once), then matches in the background: what is new, and the
    not found again (your own matches stay). With all=true every automatic match is made again."""
    if mal.state["running"]:
        return jsonify(ok=True, running=True)
    t = mal.test()
    if not t["ok"]:
        return jsonify(ok=False, msg=t["msg"]), 502
    n = mal.rematch_all() if body().get("all") else mal.retry_not_found()
    if body().get("all"):
        log("app", "MyAnimeList: every automatic match is made again (%d)" % n)
    threading.Thread(target=mal.tick, kwargs={"force": True}, daemon=True).start()
    return jsonify(ok=True, source=mal.source(), count=n)


@bp.get("/api/mal/not-found")
def mal_not_found():
    return jsonify(items=mal.not_found())


@bp.post("/api/item/kind")
@admin_required
def item_kind():
    """Moves a movie or show between Movies / Shows and Anime (kept across scans); anime null = back to automatic."""
    from .library import set_kind
    b = body()
    i = lib["items"].get(str(b.get("key") or ""))
    if not i or i["level"] not in ("movie", "show"):
        return jsonify(ok=False, msg="Title not found"), 404
    a = b.get("anime")
    set_kind(i["key"], None if a is None else bool(a))
    log("app", "%s moved to %s" % (i["label"], "automatic" if a is None else "Anime" if a else ("Movies" if i["level"] == "movie" else "Shows")))
    return jsonify(ok=True, anime=bool(i.get("anime")))


@bp.get("/api/mal/manual")
@admin_required
def mal_manual():
    return jsonify(items=mal.manual_list())


@bp.post("/api/mal/retry")
@admin_required
def mal_retry():
    n = mal.retry_not_found()
    if n and not mal.state["running"]:
        threading.Thread(target=mal.tick, kwargs={"force": True}, daemon=True).start()
    return jsonify(ok=True, count=n)


@bp.get("/api/mal/search")
@admin_required   # only Fix match uses it; each search waits its turn at MyAnimeList
@outbound
def mal_search():
    try:
        return jsonify(ok=True, results=[{k: r[k] for k in ("id", "title", "title_en", "type", "year", "score")} for r in mal.search(request.args.get("q", ""))])
    except Exception as e:  # noqa: BLE001
        from .util import safe_error
        return jsonify(ok=False, msg=safe_error(e, "MyAnimeList: ")), 502


@bp.post("/api/mal/match")
@admin_required
def mal_match():
    """A match changed by hand: it is shared by every user (it describes the library, not a review)."""
    b = body()
    i = lib["items"].get(str(b.get("key") or ""))
    if not i or i["level"] == "episode":
        return jsonify(ok=False, msg="Title not found"), 404
    if b.get("reset"):   # back to automatic: matched again in the next round
        mal.reset(i["key"])
        if not mal.state["running"]:
            threading.Thread(target=mal.tick, kwargs={"force": True}, daemon=True).start()
        log("app", "MyAnimeList match back to automatic: %s" % i["label"])
        return jsonify(ok=True)
    try:
        mid = int(b.get("mal") or 0)
    except (TypeError, ValueError):
        mid = 0
    if mid < 0 or mid > 10 ** 8:
        return jsonify(ok=False, msg="Invalid MyAnimeList id"), 400
    if mid and not mal.get(mid):
        return jsonify(ok=False, msg="MyAnimeList does not know that entry"), 404
    mal.set_match(i["key"], mid, "manual")
    if mid and not mal.franchise_of(mid):
        threading.Thread(target=mal.build_franchise, args=(mid,), daemon=True).start()
    mal.flush(force=True)
    log("app", "MyAnimeList match changed by hand: %s → %s" % (i["label"], mid or "none"))
    return jsonify(ok=True)


# --------------------------------------------------------------------------
# 0.8.13 Fix match (admins): a title matched by hand to IMDb, TMDB or MyAnimeList, kept across scans
# --------------------------------------------------------------------------
def _fix_item(key):
    i = lib["items"].get(str(key or "")[:200])
    return i if i and i["level"] in ("movie", "show") and not i.get("manual") and not i.get("external") else None


@bp.get("/api/match/lookup")
@admin_required
@outbound
def match_lookup():
    """What a pasted IMDb / TMDB / MyAnimeList link or id names, before Save (nothing is changed)."""
    from . import fixmatch
    i = _fix_item(request.args.get("key"))
    if not i:
        return jsonify(ok=False, msg="Title not found"), 404
    if too_often("match-lookup", 20, 60):
        return jsonify(ok=False, msg="Too many lookups: try again in a minute."), 429
    try:
        f = fixmatch.lookup(request.args.get("q", ""), i["level"])
    except fixmatch.NotFound as e:
        return jsonify(ok=False, msg=str(e)), 404
    except Exception as e:  # noqa: BLE001
        from .util import safe_error
        return jsonify(ok=False, msg=safe_error(e, "Lookup: ")), 502
    return jsonify(ok=True, found={k: f.get(k) for k in ("kind", "title", "year", "tmdb", "imdb", "tvdb", "mal", "anime", "genres")})


@bp.post("/api/match/fix")
@admin_required
@outbound
def match_fix():
    """Save a match by hand ({key, q, kind, anime}), or {key, reset: true}: back to the server's details. The server
    looks the link up again (the page's copy of the details is never trusted)."""
    from . import fixmatch
    b = body()
    i = _fix_item(b.get("key"))
    if not i:
        return jsonify(ok=False, msg="Title not found"), 404
    label = i["label"]
    if b.get("reset"):
        if not fixmatch.reset(i["key"]):
            return jsonify(ok=False, msg="This title was not matched by hand"), 404
        log("app", "Match back to the server's details: %s" % label)
        _fixed_art(i["key"])
        return jsonify(ok=True)
    if too_often("match-lookup", 20, 60):
        return jsonify(ok=False, msg="Too many lookups: try again in a minute."), 429
    kind = b.get("kind") if b.get("kind") in ("movie", "show") else None
    anime = b.get("anime") if isinstance(b.get("anime"), bool) else None
    try:
        f = fixmatch.save(i["key"], str(b.get("q") or ""), kind, anime, owner())
    except fixmatch.NotFound as e:
        return jsonify(ok=False, msg=str(e)), 404
    except LookupError:
        return jsonify(ok=False, msg="Title not found"), 404
    except Exception as e:  # noqa: BLE001
        from .util import safe_error
        return jsonify(ok=False, msg=safe_error(e, "Fix match: ")), 502
    log("app", "Match fixed by hand: %s → %s" % (label, f.get("imdb") or ("TMDB %s" % f["tmdb"] if f.get("tmdb") else "MAL %s" % f.get("mal"))))
    _fixed_art(i["key"])
    return jsonify(ok=True, key=i["key"])


def _fixed_art(key):
    """After Fix match: pictures and cast of the title are read again with its new ids."""
    import os
    from . import images
    from .routes import CAST_DIR
    images.forget(key)
    try:
        os.remove(os.path.join(CAST_DIR, "%s.json" % key))
    except OSError:
        pass


# --------------------------------------------------------------------------
# Collections (movies, TMDB) and franchises (anime, MAL)
# --------------------------------------------------------------------------
@bp.get("/api/collections")
def collections_list():
    who = owner()
    if request.args.get("cat") == "anime":
        return jsonify(items=colls.anime_franchises(who), kind="Franchise", stats=mal.stats())
    from . import tmdb
    if is_admin() or not too_often("collections-start", 3, 300):   # a GET: bounded per user (audit 0.7.0)
        colls.tick(start_now=True)   # opening the page starts the lookup of movies not looked up yet
    return jsonify(items=colls.movie_collections(who), kind="Collection", tmdb=bool(tmdb.key()), progress=colls.progress(),
                   left=len(colls.todo()) if tmdb.key() else 0)


@bp.get("/api/collection")
def collection_page():
    cid = request.args.get("id") or ""
    m = re.fullmatch(r"([mas])(\d{1,10})", cid)
    if not m:
        return jsonify(found=False), 404
    if tmdb_often():
        return jsonify(found=False, msg="Too many pages at once: wait a minute"), 429
    who = owner()
    page = colls.movie_collection_page(m.group(2), who) if m.group(1) == "m" else colls.anime_franchise_page(m.group(2), who) if m.group(1) == "a" \
        else colls.show_timeline_page(m.group(2), who)
    if not page:
        return jsonify(found=False), 404
    from .notify import follows
    followed = {f["tmdb"] for f in follows(who) if f["kind"] == "movie" and f["tmdb"]}
    from .routes_notify import can_add
    for p in page["parts"]:
        if p.get("tmdb"):
            p["followed"] = str(p["tmdb"]) in followed
    return jsonify(found=True, can_add=can_add("radarr"), can_add_arr={"radarr": can_add("radarr"), "sonarr": can_add("sonarr")}, **page)


@bp.get("/api/collection/replay")
def collection_replay():
    """The plays of a timeline page for "Replay your journey" (yours: the Tautulli user set in Settings)."""
    cid = request.args.get("id") or ""
    m = re.fullmatch(r"([mas])(\d{1,10})", cid)
    if not m or tmdb_often():
        return jsonify(plays=[], total=0)
    who = owner()
    page = colls.movie_collection_page(m.group(2), who) if m.group(1) == "m" else colls.anime_franchise_page(m.group(2), who) if m.group(1) == "a" \
        else colls.show_timeline_page(m.group(2), who)
    return jsonify(colls.replay_data(page) if page else {"plays": [], "total": 0})


@bp.get("/api/collection/faces")
def collection_faces():
    """'Faces of the saga' (movie collections), loaded after the page: the first time it reads each movie from TMDB."""
    cid = request.args.get("id") or ""
    if tmdb_often():
        return jsonify(items=[])
    m = re.fullmatch(r"m(\d{1,10})", cid)
    if m:
        return jsonify(items=colls.faces(m.group(1)))
    s = re.fullmatch(r"s(\d{1,10})", cid)   # a TV show: its main cast over all seasons
    show = lib["items"].get(s.group(1)) if s else None
    from . import tmdb
    return jsonify(items=tmdb.tv_cast(show.get("tmdb")) if show and show["level"] == "show" and show.get("tmdb") else [])


@bp.post("/api/franchise/exclude")
@admin_required
def franchise_exclude():
    """Takes an entry out of a franchise (MyAnimeList sometimes links unrelated titles), or puts it back. Shared by every user."""
    b = body()
    try:
        fid, mid = int(str(b.get("fid") or "").lstrip("a")), int(b.get("mal") or 0)
    except (TypeError, ValueError):
        return jsonify(ok=False, msg="Invalid entry"), 400
    if str(fid) not in mal.franchises()["groups"] or mid not in mal.franchises()["groups"][str(fid)]["ids"]:
        return jsonify(ok=False, msg="Not part of this franchise"), 404
    mal.exclude(fid, mid, bool(b.get("on", True)))
    log("app", "Franchise %s: MyAnimeList %s %s" % (fid, mid, "removed" if b.get("on", True) else "put back"))
    return jsonify(ok=True)


@bp.get("/api/news")
def news_get():
    """The News page: your shows (renewed, cancelled, ended, new dates), out this week, trending, anime season."""
    from . import news
    from .notify import follows
    from .routes import user_regions
    who = owner()
    part = request.args.get("part") or "mine"
    if part == "mine":
        from . import tmdb
        return jsonify(items=news.rows(), tmdb=bool(tmdb.key()))
    if part == "daily":
        from . import lists
        return jsonify(sections=lists.daily(who))
    if part == "servers":   # 0.8.17: Most watched on the servers, for everyone, counts only (never who)
        from . import serverstats
        from .library import find, img_url
        mw = serverstats.most_watched(7)
        items = []
        for x in mw["items"]:
            it = find(x["key"], listed=True)
            if it:
                items.append({"title": x["title"], "link": "#/title/" + quote(x["key"], safe=""), "poster": img_url(it),
                              "note": "%d %s · %d %s" % (x["people"], "person" if x["people"] == 1 else "people", x["views"], "view" if x["views"] == 1 else "views"),
                              "have": "library"})
        return jsonify(items=items, people=mw["people"])
    if part == "week":
        d = news.this_week(user_regions(who).get("cinema", ""))
    elif part == "trending":
        d = news.trending()
    elif part == "anime":
        d = news.anime_season()
    elif part in news.AWARDS:
        d = news.awards(part)
    else:
        return jsonify(items=[]), 404
    d = dict(d, items=[dict(m) for m in d.get("items") or []])
    followed = {f["tmdb"] for f in follows(who) if f["kind"] == "movie"}
    have = _have_maps()
    for m in d["items"]:
        if m.get("tmdb") and m.get("kind", "movie") == "movie":
            m["followed"] = str(m["tmdb"]) in followed
        m["have"] = _have(m, have)
    return jsonify(d)


def _have_maps():
    """What you have, to mark covers: library (by TMDB, IMDb and MyAnimeList id), Radarr (TMDB), Sonarr (TVDB)."""
    from . import arr
    lt, li = {}, {}
    for i in lib["items"].values():
        if i["level"] in ("movie", "show"):
            if i.get("tmdb"):
                lt[("movie" if i["level"] == "movie" else "tv", str(i["tmdb"]))] = i
            if i.get("imdb"):
                li[i["imdb"]] = i
    lm = {m["mal"]: k for k, m in mal.matches().items() if m.get("mal")}
    return {"tmdb": lt, "imdb": li, "mal": lm, "radarr": arr.radarr_tmdb_ids() if arr.configured("radarr") else set()}


def _have(m, h):
    kind = "tv" if m.get("kind") in ("tv", "TV", "ONA", "OVA", "Special") else "movie"
    if (m.get("tmdb") and (kind, str(m["tmdb"])) in h["tmdb"]) or (m.get("imdb") and m["imdb"] in h["imdb"]) or (m.get("mal") and m["mal"] in h["mal"]):
        return "library"
    if kind == "movie" and m.get("tmdb"):
        try:
            if int(m["tmdb"]) in h["radarr"]:
                return "radarr"
        except (TypeError, ValueError):
            pass
    return ""


@bp.get("/api/headlines")
def headlines_get():
    from . import feeds
    who = owner()
    lang = request.args.get("lang") or ""
    items, older = feeds.page(who, lang=lang if re.fullmatch(r"[a-z]{2}", lang) else "", mine=request.args.get("mine") == "1",
                              before=request.args.get("before") or "")
    return jsonify(items=items, next=older,
                   feeds=[{k: f[k] for k in ("id", "name", "lang", "on", "ok", "error", "topic")} for f in feeds.user_feeds(who)])


@bp.get("/api/me/feeds")
def my_feeds():
    from . import feeds
    return jsonify(items=[{k: f[k] for k in ("id", "name", "url", "lang", "on", "builtin", "ok", "error", "checked", "topic")} for f in feeds.user_feeds(owner())])


@bp.post("/api/me/feeds")
@outbound   # looks up the name of every new address
def my_feeds_set():
    from . import feeds
    if too_often("feeds-save", 20, 60):
        return jsonify(ok=False, msg="Too many changes at once: wait a minute"), 429
    try:
        rows = feeds.save_user_feeds(owner(), body(), is_admin())
    except feeds.FeedError as e:
        return jsonify(ok=False, msg=str(e)), 400
    return jsonify(ok=True, items=[{k: f[k] for k in ("id", "name", "url", "lang", "on", "builtin", "ok", "error", "checked", "topic")} for f in rows])


@bp.post("/api/feeds/test")
@outbound
def feeds_test():
    """The feed checker: is the address a working feed, what is it called, its language, the latest headlines."""
    from . import feeds
    from .auth import too_often
    if too_often("feed-test"):
        return jsonify(ok=False, msg="Too many checks in a minute. Wait a little."), 429
    return jsonify(feeds.test(str(body().get("url") or ""), is_admin()))


@bp.get("/api/system")
@admin_required
def system_report():
    from . import system
    return jsonify(system.developer_report() if system.MEASURING else system.report())


@bp.get("/api/system/updates")
@admin_required
def system_updates():
    """0.9.0: the version that runs, what is newer on GitHub (as of the last check) and the notes of both."""
    from . import updates
    return jsonify(updates.view())


@bp.post("/api/system/updates/check")
@admin_required
@outbound
def system_updates_check():
    from . import updates
    if too_often("updates", 5, 600):
        return jsonify(ok=False, msg="Too many checks. Wait a few minutes."), 429
    err = updates.check()
    return jsonify(ok=False, msg=err) if err else jsonify(updates.view())


@bp.post("/api/system/updates/auto")
@admin_required
def system_updates_auto():
    from .settings import update_section
    on = body().get("on") is True
    update_section("updates", check=on)
    log("app", "Daily check for updates turned %s" % ("on" if on else "off"))
    return jsonify(ok=True, on=on)


@bp.get("/api/hub/servers")
@admin_required
@outbound
def hub_servers():
    """0.8.14 Media hub › Servers (admins): one server's activity over 7, 30 or 90 days, a year or all time (0)."""
    from . import serverstats
    srv = serverstats.available()
    if not srv:
        return jsonify(ok=True, servers=[], stats=None)
    names = [x["server"] for x in srv] + (["all"] if len(srv) > 1 else [])   # 0.8.14: All, with more than one server
    which = str(request.args.get("server") or "")
    which = which if which in names else ("all" if "all" in names else names[0])
    try:
        days = int(request.args.get("days") or 7)
    except ValueError:
        days = 7
    days = days if days in serverstats.DAYS else 7
    fresh = request.args.get("fresh") == "1" and not too_often("hub-servers", 6, 60)
    return jsonify(ok=True, servers=srv, stats=serverstats.stats(which, days, fresh=fresh))


@bp.get("/api/hub/nowplaying")
@admin_required
def hub_nowplaying():
    """0.8.16 Media hub › Now playing: the streams of the servers this admin owns or runs, and only
    those (nowplaying.py). Read from what the viewing history already looked at: no request to the servers."""
    from . import nowplaying
    res = nowplaying.streams(owner())
    if res is None:
        return jsonify(ok=False, msg="Only who owns or runs a media server sees what it plays"), 403
    return jsonify(ok=True, **res)


@bp.get("/api/system/report")
@admin_required
def system_full_report():
    """0.8.14 (only with the developer measurements on, local only): the performance report as a file to download. Nothing personal in it:
    no user names, titles, addresses of the home network, query strings or keys (system.full_report)."""
    import json as _json
    import time as _time
    from flask import Response
    from . import system
    if not system.MEASURING:
        return jsonify(ok=False, msg="Measuring is off"), 404
    name = "reviewarr-report-%s.json" % _time.strftime("%Y%m%d-%H%M")
    return Response(_json.dumps(system.full_report(), indent=1, default=str), mimetype="application/json",
                    headers={"Content-Disposition": 'attachment; filename="%s"' % name, "Cache-Control": "no-store"})


@bp.post("/api/system/timings/reset")
@admin_required
def system_timings_reset():
    """0.8.14: the measures start again (to compare before and after an update)."""
    from . import system
    if not system.MEASURING:
        return jsonify(ok=False, msg="Measuring is off"), 404
    system.reset()
    log("app", "Performance measures started again")
    return jsonify(ok=True)


@bp.post("/api/system/clear")
@admin_required
def system_clear():
    """Empties one picture cache (they come back as pages need them)."""
    from . import system
    which = str(body().get("cache") or "")
    if which not in {d for d, _, _ in system.CACHES}:
        return jsonify(ok=False, msg="Unknown cache"), 400
    r = system.prune(only=which, everything=True)
    log("app", "Cache cleared by hand: %s (%d files)" % (which, r["files"]))
    return jsonify(ok=True, **r)


@bp.post("/api/system/clean")
@admin_required
def system_clean():
    """0.7.2: Clean unused. Without remove: only counts what would go (the preview); with remove: removes it."""
    from . import cleanup
    try:
        if body().get("remove") is True:
            r = cleanup.clean()
            log("app", "Unused pictures removed: %d files, %d MB" % (r["files"], r["bytes"] // 1048576))
        else:
            r = cleanup.preview()
    except cleanup.Busy as e:
        return jsonify(ok=False, msg=str(e)), 409
    return jsonify(ok=True, **r)


@bp.post("/api/headlines/refresh")
@outbound
def headlines_refresh():
    """Reads the feeds now (they are also read every 30 minutes); at most once every two minutes."""
    import time
    from . import feeds
    if time.time() - feeds._state["at"] < 120:
        return jsonify(ok=True, fresh=True)
    n = feeds.tick(force=True)
    return jsonify(ok=True, feeds=n)


@bp.get("/api/headlines/read")
@outbound
def headlines_read():
    """A headline read inside the app (picture, lede, first paragraphs as plain text)."""
    from . import feeds
    gid = request.args.get("id") or ""
    feed = feeds.visible(owner(), gid) if re.fullmatch(r"[0-9a-f]{24}", gid) else None   # only headlines of your own feeds
    if not feed:
        return jsonify(ok=False, msg="Not found"), 404
    r = feeds.read(gid, feed)
    return jsonify(dict(r, ok=True)) if r else (jsonify(ok=False, msg="Not found"), 404)


@bp.get("/api/headlines/img")
def headlines_img():
    """The picture stored with a headline (the browser only sends the headline id, never an address)."""
    from flask import Response
    from . import feeds
    gid = request.args.get("id") or ""
    feed = feeds.visible(owner(), gid) if re.fullmatch(r"[0-9a-f]{24}", gid) else None
    if not feed:
        return Response(status=404)
    got = feeds.cached_image(gid, feed, fetch=False)   # disk cache, pictures fetched ahead of time: no waiting
    if not got:
        try:
            with outbound_slot():   # downloading it now waits for the site: one of the few places (0.8.13)
                got = feeds.cached_image(gid, feed)   # failures remembered
        except netguard.Busy:
            resp = Response(status=404)
            resp.headers["Cache-Control"] = "no-store"   # asked again later, when there is room
            return resp
    if not got:
        resp = Response(status=404)
        resp.headers["Cache-Control"] = "private, max-age=600"
        return resp
    resp = Response(got[0], mimetype=got[1])
    resp.headers["Cache-Control"] = "private, max-age=%d" % (3 * 86400)
    return resp


def _manual_show(i):
    """The show of a season or an episode added by hand (the user's own), or None."""
    from .library import any_item
    return any_item(i.get("show_key")) if i.get("manual") else None


@bp.get("/api/item/extra")
def item_extra():
    """Writers, stars, awards, budget and gross, and 'Did you know' facts (loaded after the page, cached)."""
    from . import extras
    key = str(request.args.get("key") or "")
    page = i = lib["items"].get(key)
    if i is None and key.startswith(("tmdb:", "mal:")):   # 0.8.7: a page from Discover (TMDB, MyAnimeList / AniList)
        if too_often("extra-ext", 60, 60):
            return jsonify(details=[], facts=[], msg="Too many requests: wait a minute"), 429
        from .routes import outside_item
        page = i = outside_item(key)
        if i and i["level"] == "season":   # an anime season from MAL: its own entry, the show's TMDB facts
            page = i
    if i is None:   # 0.9.1: a title added by hand (only the user's own): its Details stayed empty
        from .library import any_item
        page = i = any_item(key)
        if i and i.get("manual") and too_often("extra-ext", 60, 60):
            return jsonify(details=[], facts=[], msg="Too many requests: wait a minute"), 429
    if i and i["level"] == "episode":   # 0.8.2: when it aired, network, rating, show status
        try:
            rows = extras.episode_rows(i, lib["items"].get(i.get("show_key") or "") or _manual_show(i))
        except Exception:  # noqa: BLE001  details are a bonus: never break the page
            rows = []
        return jsonify(details=rows, facts=[])
    if i and i["level"] == "season":
        i = lib["items"].get(i.get("show_key") or "") or _manual_show(i) or (dict(i, level="show") if i.get("external") else None)
    if not i or i["level"] not in ("movie", "show"):
        return jsonify(details=[], facts=[])
    out = extras.item_extra(i, page)
    if i["level"] == "movie":
        from .routes import user_regions
        try:
            r = extras.releases_row(i, user_regions(owner()))
        except Exception:  # noqa: BLE001
            r = None
        if r:
            out = dict(out, details=[r] + list(out.get("details") or []))
    return jsonify(out)


@bp.get("/api/discover")
def discover_get():
    """0.8.6 Discover: the rows of the page (every signed-in user; public data only, the region is the user's own)."""
    from . import discover
    from .routes import user_regions
    kind = request.args.get("kind") or "all"
    if kind not in discover.KINDS:
        return jsonify(ok=False, msg="Unknown section"), 400
    from . import dschide
    who = owner()
    j = discover.page(kind, user_regions(who).get("cinema", ""))
    # 0.8.6: what the user is not interested in, and the admin's blocklist (for everyone), leave the rows
    mine = dschide.hidden_ids(who)
    rows = j.get("rows") or []
    if kind in ("all", "movie", "show") and j.get("tmdb"):   # 0.8.6 For you: this user's own row, after the first one
        fy = _for_you_row(who, kind)
        if fy:
            rows = rows[:1] + [fy] + rows[1:]
    # 0.8.17: Collections, People and the admin's own rows, then the admin's order; hidden rows go,
    # except for an admin in Edit rows (marked, to show them again)
    from . import dscrows
    reg = user_regions(who)
    try:
        rows = rows + dscrows.extra_rows(kind, who, discover._have(), reg.get("cinema", ""), reg.get("digital") or reg.get("cinema") or "")
    except Exception as e:  # noqa: BLE001  extra rows never break the page
        log("discover", "Discover extra rows not read (%s)" % type(e).__name__, "warning")
    editing = request.args.get("edit") == "1" and is_admin()
    rows = dscrows.arrange(kind, rows, editing)
    blocked = dschide.blocked_ids()
    j = dict(j, rows=dschide.filter_rows(rows, mine | blocked), hidden_n=len(mine))
    if is_admin():   # 0.8.7: the Blocklist button of the page says how many (admins only: the list is theirs)
        j["blocked_n"] = len(blocked)
        cfg = dscrows.config()
        j["rows_custom"], j["rows_hidden"] = cfg["custom"], cfg["hidden"]
    return jsonify(j)


@bp.get("/api/discover/more")
def discover_more():
    """0.8.17 See all › of Collections, People and Franchises (every signed-in user), with a search."""
    from . import dscrows
    what = request.args.get("what") or ""
    if what not in dscrows.MORE:
        return jsonify(ok=False, msg="Unknown list"), 400
    q = request.args.get("q") or ""
    if q and too_often("dsc-search", 60, 60):
        return jsonify(ok=False, msg="Too many searches at once: try again in a minute"), 429
    if too_often("dsc-list", 240, 60):   # far more than a person scrolls
        return jsonify(ok=False, msg="Too many pages at once: wait a minute"), 429
    try:
        page = min(max(int(request.args.get("page") or 1), 1), 20)
    except ValueError:
        page = 1
    try:
        return jsonify(ok=True, what=what, q=q, page=page, **dscrows.more(what, owner(), q, page))
    except Exception as e:  # noqa: BLE001
        log("discover", "Discover more not read (%s)" % type(e).__name__, "warning")
        return jsonify(ok=False, msg="TMDB did not answer. Try again in a moment."), 502


@bp.post("/api/discover/rows")
@admin_required
def discover_rows_save():
    """0.8.17 Edit rows (admins): the order of one section's rows, the hidden rows, the admin's own rows."""
    from . import discover, dscrows
    b = json_body()
    cur = dscrows.save(b)
    with discover._lock:   # the admin's own rows are read again (the other rows keep their cache)
        for k in [k for k in discover._cache if isinstance(k, str) and k.startswith("custom:")]:
            del discover._cache[k]
    log("discover", "Discover rows changed by %s" % owner(), "info")
    return jsonify(ok=True, rows=cur)


def _for_you_row(who, kind):
    from . import discover, dsclist
    try:
        items = [i for i in dsclist.for_you(who) if kind == "all" or i["kind"] == kind]
    except Exception:  # noqa: BLE001  a bonus row never breaks the page
        return None
    if not items:
        return None
    have = discover._have()
    items = [x for x in (discover.decorate(i, have) for i in items) if x["mark"] != "lib"][:20]
    return {"id": "foryou", "type": "posters", "title": "For you", "note": "from the titles you rated highest", "more": "foryou",
            "items": items} if items else None


@bp.get("/api/discover/list")
def discover_list():
    """0.8.6 the grid behind "See all ›" and the cards: one page (TMDB 20, AniList 40), sorted and filtered."""
    from . import discover, dschide, dsclist, tmdb
    from .routes import user_regions
    who = owner()
    kind = request.args.get("kind") or ""
    if kind not in dsclist.LIST_KINDS:
        return jsonify(ok=False, msg="Unknown section"), 400
    f = dsclist.clean(request.args, kind)
    if kind == "all" and f["src"] not in ("trending", "foryou", "search"):
        return jsonify(ok=False, msg="Unknown list"), 400
    if f["src"] == "search" and too_often("dsc-search", 60, 60):   # 0.8.8: words from Ctrl+K, a new TMDB / AniList query each
        return jsonify(ok=False, msg="Too many searches at once: try again in a minute"), 429
    if too_often("dsc-list", 240, 60):
        return jsonify(ok=False, msg="Too many pages at once: wait a minute"), 429
    try:
        page = int(request.args.get("page") or 1)
    except ValueError:
        page = 1
    page = min(max(page, 1), 500)
    reg = user_regions(who)
    try:
        if f["src"] == "foryou":
            items = [i for i in dsclist.for_you(who) if kind == "all" or i["kind"] == kind]
            pages, total = 1, len(items)
        else:
            items, pages, total = dsclist.grid(kind, f, page, reg.get("cinema", ""), reg.get("digital") or reg.get("cinema") or "")
    except Exception as e:  # noqa: BLE001
        log("discover", "Discover list not read (%s)" % type(e).__name__, "warning")
        return jsonify(ok=False, msg="TMDB or AniList did not answer. Try again in a moment."), 502
    have = discover._have()
    mine, blocked = dschide.hidden_ids(who), dschide.blocked_ids()
    row = dschide.filter_rows([{"type": "posters", "items": [discover.decorate(i, have) for i in items]}], mine | blocked)[0]
    extra = {"blocked_n": len(blocked)} if is_admin() else {}
    return jsonify(ok=True, kind=kind, hidden_n=len(mine), **extra, title=dsclist.title_of(kind, f), filters=f, query=dsclist.as_query(f), items=row["items"],
                   page=min(page, pages), pages=pages, total=total, tmdb=bool(tmdb.key()), region=reg.get("digital") or reg.get("cinema") or "",
                   genres=discover._genres(kind) if kind in ("movie", "show") and tmdb.key() else
                   [{"id": g, "name": g} for g in discover.AL_GENRES] if kind == "anime" else [])


@bp.get("/api/discover/keywords")
def discover_keywords():
    from . import dsclist
    if too_often("dsc-keywords", 40, 60):
        return jsonify(ok=False, msg="Too many searches: wait a moment"), 429
    try:
        return jsonify(ok=True, items=dsclist.keywords(request.args.get("q") or ""))
    except Exception:  # noqa: BLE001
        return jsonify(ok=False, msg="TMDB did not answer"), 502


@bp.get("/api/discover/sets")
def discover_sets():
    from . import dsclist
    return jsonify(ok=True, sets=dsclist.sets_of(get_prefs(owner())))


@bp.post("/api/discover/sets")
def discover_sets_save():
    """Saves the grid's current filters under a name (only the user's own prefs)."""
    from . import dsclist
    b = json_body()
    who = owner()
    args = b.get("filters") if isinstance(b.get("filters"), dict) else {}
    args, sets = {k: str(v)[:200] for k, v in list(args.items())[:30] if isinstance(k, str)}, None

    def change(p):
        nonlocal sets
        sets = dsclist.save_set(p, b.get("name"), b.get("kind"), args)
        if sets is None:
            return False
        p["dsc_sets"] = sets
        return True
    try:
        change_prefs(who, change)
    except ValueError:
        return jsonify(ok=False, msg="Give the filter a name"), 400
    if sets is None:
        return jsonify(ok=False, msg="You can keep %d filters: delete one first" % dsclist.MAX_SETS), 400
    return jsonify(ok=True, sets=sets)


@bp.post("/api/discover/sets/delete")
def discover_sets_delete():
    from . import dsclist
    b = json_body()
    who = owner()
    name = str(b.get("name") or "").strip().lower()
    p = change_prefs(who, lambda p: p.update(dsc_sets=[s for s in dsclist.sets_of(p) if s.get("name", "").lower() != name]))
    return jsonify(ok=True, sets=p["dsc_sets"])


def _dsc_target(b):
    """(kind, id, item): the title of a title page (by its key: the item gives kind, id, title, year), or (kind, id)
    given by a list (only to take a title out). None when it is not a title outside the library."""
    from . import dschide
    from .library import find
    key = str(b.get("key") or "")[:40]
    if key:
        item = find(key)
        k = dschide.ident(item)
        return (k[0], k[1], item) if k else None
    kind, ext_id = b.get("kind"), b.get("id")
    if b.get("on") is False and dschide.valid(kind, ext_id):
        return (kind, ext_id, None)
    return None


def _dsc_list(who):
    from . import dschide
    try:
        page = int(request.args.get("page") or 1)
    except ValueError:
        page = 1
    return jsonify(ok=True, **dschide.listing(who, request.args.get("q") or "", request.args.get("kind") or "",
                                              request.args.get("sort") or "new", min(max(page, 1), 10 ** 6)))


@bp.post("/api/discover/hide")
def discover_hide():
    """Not interested (on) / Show again (off): only the signed-in user's own list."""
    from . import dschide
    b = json_body()
    t = _dsc_target(b)
    if not t:
        return jsonify(ok=False, msg="Title not found"), 404
    on = b.get("on") is not False
    if on and t[2] is None:
        return jsonify(ok=False, msg="Title not found"), 404
    if not dschide.set_hidden(owner(), t[0], t[1], t[2] if on else None):
        return jsonify(ok=False, msg="Your Not interested list is full"), 400
    return jsonify(ok=True, hidden=on)


@bp.get("/api/discover/hidden")
def discover_hidden():
    return _dsc_list(owner())


@bp.post("/api/discover/block")
@admin_required
def discover_block():
    """The blocklist (admin): the title leaves Discover for every user."""
    from . import dschide
    b = json_body()
    t = _dsc_target(b)
    if not t:
        return jsonify(ok=False, msg="Title not found"), 404
    on = b.get("on") is not False
    if on and t[2] is None:
        return jsonify(ok=False, msg="Title not found"), 404
    if not dschide.set_blocked(owner(), t[0], t[1], t[2] if on else None):
        return jsonify(ok=False, msg="The blocklist is full"), 400
    log("app", "Discover blocklist: %s %s:%d" % ("added" if on else "removed", t[0], t[1]))
    return jsonify(ok=True, blocked=on)


@bp.get("/api/discover/blocklist")
@admin_required
def discover_blocklist():
    return _dsc_list(None)


@bp.get("/api/discover/watch")
def discover_watch():
    """Where to watch a title outside the library, in the user's country (digital, else cinema): TMDB / JustWatch."""
    from . import tmdb
    from .library import find
    from .routes import user_regions
    item = find(str(request.args.get("key") or "")[:40])
    if not item or not item.get("external") or not str(item.get("tmdb") or "").isdigit():
        return jsonify(ok=False, msg="Title not found"), 404
    if tmdb_often():
        return jsonify(ok=False, msg="Too many pages at once: wait a minute"), 429
    reg = user_regions(owner())
    region = reg.get("digital") or reg.get("cinema") or ""
    kind = "movie" if item["level"] == "movie" else "show"
    # 0.8.7: "In theaters from …" in the cinema country of the user. 0.9.1: also while it is on in cinemas ("now"):
    # from the day it opened until it comes out on digital there (or about four months, when TMDB has no such day)
    cinema, cinema_day, cinema_state = reg.get("cinema") or "", "", ""
    if kind == "movie" and cinema:   # 0.8.19: both answers are asked together
        tmdb.ahead(tmdb.dates_ahead([item["tmdb"]]) + [(lambda t: tmdb.watch_providers(kind, t, region), item["tmdb"])])
    if kind == "movie" and re.fullmatch(r"[A-Z]{2}", cinema):
        per = tmdb.release_dates(item["tmdb"]).get(cinema) or {}
        cinema_day, cinema_state = cinema_window(per, date.today())
    w = tmdb.watch_providers(kind, item["tmdb"], region)
    return jsonify(ok=True, region=region, cinema=cinema if cinema_day else "", cinema_day=cinema_day, cinema_state=cinema_state, **w)


CINEMA_RUN = 120   # days a movie is taken to stay in cinemas when TMDB has no digital release for that country


def cinema_window(per, today):
    """(day it opens in cinemas, "soon" | "now") for one country's release dates ({"3": "2026-12-17", "4": ...}), or ("", "")."""
    day = per.get("3") or per.get("2") or ""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        return "", ""
    t = today.isoformat()
    if day > t:
        return day, "soon"
    digital = per.get("4") or ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", digital) and digital <= t:
        return "", ""
    try:
        if (today - date.fromisoformat(day)).days > CINEMA_RUN and not digital:
            return "", ""
    except ValueError:
        return "", ""
    return day, "now"


@bp.get("/api/person/filmography")
def person_filmography():
    """Every movie and show of a person (TMDB), with what you have: in the library, in Radarr."""
    from concurrent.futures import ThreadPoolExecutor

    from . import arr, extras
    if tmdb_often():
        return jsonify(found=False, tmdb=True, msg="Too many pages at once: wait a minute"), 429
    netguard.waits()
    with ThreadPoolExecutor(max_workers=1) as pool:   # 0.6.5: Radarr's list is read while TMDB answers, not after
        radarr = pool.submit(arr.radarr_tmdb_ids) if arr.configured("radarr") else None
        p = extras.person_full((request.args.get("name") or "").strip()[:120])
        in_radarr = radarr.result() if radarr else set()
    if not p:
        from . import tmdb
        return jsonify(found=False, tmdb=bool(tmdb.key()))
    by_tmdb = {}
    for i in lib["items"].values():
        if i["level"] in ("movie", "show") and i.get("tmdb"):
            by_tmdb[("movie" if i["level"] == "movie" else "tv", str(i["tmdb"]))] = i
    from . import manual
    for i in manual.tops(owner()):   # 0.9.6: the user's titles added by hand
        by_tmdb.setdefault(("movie" if i["level"] == "movie" else "tv", str(i["tmdb"])), i)
    from .library import img_url, reviewed_map
    rv = reviewed_map(owner())
    credits = {}
    for role, rows in p["credits"].items():
        out = []
        for r in rows:
            i = by_tmdb.get((r["kind"], str(r["tmdb"])))
            d = dict(r, poster=img_url(i) if i else ("/api/tmdb-img?p=" + r["poster"] if r["poster"] else ""))
            if i:
                d.update(have="library", link="#/title/" + i["key"], my_rating=rv[i["ref"]]["rating"] if i["ref"] in rv else None)
            elif r["kind"] == "movie":
                d.update(have="radarr" if r["tmdb"] in in_radarr else "", link="#/title/tmdb:movie:%s" % r["tmdb"])
            else:
                d.update(have="", link="/go/imdb?kind=tv&tmdb=%s" % r["tmdb"])
            out.append(d)
        credits[role] = out
    return jsonify(found=True, **dict(p, photo="/api/tmdb-img?p=" + p["photo"] if p["photo"] else "", credits=credits))


@bp.get("/go/imdb")
def go_imdb():
    """Opens a TMDB title on IMDb (its IMDb id is looked up only when you click), or on TMDB when IMDb does not know it."""
    from flask import redirect
    from . import tmdb
    from .auth import closed
    if closed():   # outside /api, with the same rules (it uses the TMDB key)
        return redirect("/")
    kind = "tv" if request.args.get("kind") in ("tv", "show") else "movie"
    tid = request.args.get("tmdb") or ""
    if not re.fullmatch(r"\d{1,10}", tid):
        return redirect("https://www.imdb.com/")
    imdb = ""
    try:
        if tmdb_often():
            return redirect("https://www.themoviedb.org/%s/%s" % (kind, tid))
        if kind == "movie":
            imdb = tmdb.movie_info(tid).get("imdb") or ""
        else:
            imdb = tmdb.tv_imdb(tid)
    except (Exception, netguard.Busy):  # noqa: BLE001  a page of its own: TMDB's rather than "busy"
        imdb = ""
    if re.fullmatch(r"tt\d{5,12}", imdb or ""):
        return redirect("https://www.imdb.com/title/%s/" % imdb)
    return redirect("https://www.themoviedb.org/%s/%s" % (kind, tid))


@bp.get("/api/arr-img")
def arr_img():
    """Pictures of movies and series known to Radarr / Sonarr (calendar), cached on disk; only from TMDB, TheTVDB and
    fanart.tv addresses (never any other address the browser sends)."""
    import hashlib
    import os
    import urllib.request
    from flask import Response, send_file
    from . import arr
    from .feeds import picture_type
    from .util import CACHE_DIR, urlopen
    u = request.args.get("u") or ""
    if not arr.ART_HOSTS.fullmatch(u):
        return Response(status=404)
    d = os.path.join(CACHE_DIR, "arr_img")
    os.makedirs(d, exist_ok=True)
    f = os.path.join(d, hashlib.sha256(u.encode()).hexdigest() + ".img")
    if not os.path.exists(f):
        try:   # public CDNs only (netguard: no local address, redirects checked again), real picture checked by its bytes
            with urlopen(urllib.request.Request(u, headers={"User-Agent": "Reviewarr"}), timeout=20, max_bytes=6 * 1024 * 1024 + 1) as r:
                data = r.read(6 * 1024 * 1024 + 1)
            if len(data) > 6 * 1024 * 1024 or not picture_type(data):
                return Response(status=404)
            write_file(f, data)
        except Exception:  # noqa: BLE001
            resp = Response(status=404)
            resp.headers["Cache-Control"] = "private, max-age=300"
            return resp
    resp = send_file(f, mimetype="image/png" if u.endswith(".png") else "image/webp" if u.endswith(".webp") else "image/jpeg", max_age=30 * 86400)
    resp.headers["Cache-Control"] = "private, max-age=%d" % (30 * 86400)
    return resp


@bp.get("/api/mal-img")
def mal_img():
    """MyAnimeList pictures, cached on disk (only from cdn.myanimelist.net)."""
    import hashlib
    import os
    from flask import Response, send_file
    from .feeds import picture_type
    from .util import CACHE_DIR, urlopen
    import urllib.request
    u = request.args.get("u") or ""
    if not (re.fullmatch(r"https://cdn\.myanimelist\.net/images/anime/\d+/\d+[lt]?\.(jpg|jpeg|webp|png)", u)
            or re.fullmatch(colls.AL_IMG_RE, u)):
        return Response(status=404)
    d = os.path.join(CACHE_DIR, "mal_img")
    os.makedirs(d, exist_ok=True)
    f = os.path.join(d, hashlib.sha256(u.encode()).hexdigest() + ".img")
    if not os.path.exists(f):
        try:
            with urlopen(urllib.request.Request(u, headers={"User-Agent": "Reviewarr"}), timeout=20, max_bytes=4 * 1024 * 1024 + 1) as r:
                data = r.read(4 * 1024 * 1024 + 1)
            if len(data) > 4 * 1024 * 1024 or not picture_type(data):
                return Response(status=404)
            write_file(f, data)
        except Exception:  # noqa: BLE001
            resp = Response(status=404)
            resp.headers["Cache-Control"] = "private, max-age=300"
            return resp
    resp = send_file(f, mimetype="image/webp" if u.endswith(".webp") else "image/jpeg", max_age=30 * 86400)
    resp.headers["Cache-Control"] = "private, max-age=%d" % (30 * 86400)
    return resp


# --------------------------------------------------------------------------
# Review buttons (personal)
# --------------------------------------------------------------------------
@bp.get("/api/me/review-buttons")
def review_buttons_get():
    return jsonify(dict(reviewlinks.prefs(get_prefs(owner())), placeholders=reviewlinks.PLACEHOLDERS, sections=reviewlinks.SECTIONS))


@bp.post("/api/me/review-buttons")
def review_buttons_set():
    who = owner()
    data = body()
    try:
        p = change_prefs(who, lambda p: reviewlinks.save(p, data))
    except ValueError as e:
        return jsonify(ok=False, msg=str(e)), 400
    return jsonify(ok=True, **reviewlinks.prefs(p))
