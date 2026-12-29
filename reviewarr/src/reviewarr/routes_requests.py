"""0.8.7 Requests: the routes. Who may do what is in reqs.perms(): requests by users with the permission,
approve / decline by admins and users allowed to manage requests, permissions and pauses by admins only."""
from flask import Blueprint, jsonify, request

from . import reqs
from .auth import admin_required, get_user, is_admin, log_refused, outbound, owner, too_often
from .logs import log
from .util import json_body

bp = Blueprint("requests", __name__)


def _me():
    return owner(), reqs.perms(owner(), admin=is_admin())


def _refused(e):
    return jsonify(ok=False, msg=str(e)), e.code


def _int(v, default=0):
    try:
        n = int(v) if not isinstance(v, bool) and v not in (None, "") else default
    except (TypeError, ValueError, OverflowError):
        return default
    return n if -2 ** 53 < n < 2 ** 53 else default   # SQLite holds 64-bit integers: a huge number is no id


@bp.get("/api/requests")
def requests_list():
    who, p = _me()
    scope = request.args.get("scope") or "mine"
    if scope not in reqs.SCOPES:
        scope = "mine"
    if scope == "pending" and not reqs.may_manage(p):
        return jsonify(ok=False, msg="Only admins see the requests waiting"), 403
    if scope in ("all", "declined") and not (reqs.may_manage(p) or p["see_others"]):
        return jsonify(ok=False, msg="You can see only your own requests"), 403
    return jsonify(ok=True, scope=scope, items=reqs.listing(who, scope, p), counts=reqs.counts(who, p),
                   manage=reqs.may_manage(p), see_others=bool(p["see_others"] or reqs.may_manage(p)))


@bp.get("/api/requests/counts")
def requests_counts():
    from . import issues
    who, p = _me()
    manage = reqs.may_manage(p)
    return jsonify(ok=True, manage=manage, see_others=bool(p["see_others"]), may_issue=bool(p["admin"] or p.get("issues")),
                   issues_open=issues.open_count() if manage else 0, **reqs.counts(who, p))


@bp.post("/api/requests")
@outbound
def requests_create():
    """A request for a title page outside the library (its key: the server reads title, ids and seasons itself)."""
    from .routes import outside_item
    who, p = _me()
    if too_often("request-new", 20, 60):
        return jsonify(ok=False, msg="Too many requests: wait a minute"), 429
    b = json_body()
    item = outside_item(str(b.get("key") or "")[:40])
    if not item:
        return jsonify(ok=False, msg="Title not found"), 404
    seasons = b.get("seasons")
    if seasons is not None and not isinstance(seasons, list):
        return jsonify(ok=False, msg="Choose the seasons again"), 400
    try:
        r = reqs.create(who, item, (seasons or [])[:200], p)
    except reqs.Refused as e:
        return _refused(e)
    log("app", "Request by %s: %s (%s)" % (who, r["title"], r["state"]))
    _make_mine(who, r)
    return jsonify(ok=True, state=r["state"], id=r["id"], auto=r["state"] == "approved")


def _make_mine(who, r):
    """0.8.9: who asks (or says Me too) has the title in their own library at once, to review it while
    it waits ("Added by hand"; the server's copy takes its place when it arrives). TMDB titles only."""
    if r and r["kind"] in ("movie", "show"):
        from . import manual
        manual.add_quietly(who, r["kind"], r["ext_id"])


@bp.post("/api/requests/<int:rid>/cancel")
def requests_cancel(rid):
    try:
        reqs.cancel(owner(), rid)
    except reqs.Refused as e:
        return _refused(e)
    return jsonify(ok=True)


@bp.post("/api/requests/<int:rid>/hide")
def requests_hide(rid):
    try:
        reqs.hide_declined(owner(), rid)
    except reqs.Refused as e:
        return _refused(e)
    return jsonify(ok=True)


@bp.post("/api/requests/<int:rid>/vote")
def requests_vote(rid):
    who, p = _me()
    if not p["admin"] and not p["request"]:
        return jsonify(ok=False, msg="Your account cannot request titles"), 403
    try:
        b = json_body()
        on = b.get("on") is not False
        reqs.may_vote(who, rid, p, str(b.get("key") or "")[:40])
        r = reqs.get(rid)
        if on and r and not reqs.may_request(p, r.get("perm") or r["kind"]):   # paused, or not for this kind of title: as a request of their own
            return jsonify(ok=False, msg="Your account cannot request titles like this one now"), 403
        n = reqs.vote(who, rid, on)
    except reqs.Refused as e:
        return _refused(e)
    if on:
        _make_mine(who, reqs.get(rid))
    return jsonify(ok=True, votes=n)


def _manager():
    who, p = _me()
    if reqs.may_manage(p):
        return who, p
    log_refused()
    return None, None


@bp.post("/api/requests/<int:rid>/approve")
@outbound
def requests_approve(rid):
    who, _p = _manager()
    if not who:
        return jsonify(ok=False, msg="Only admins answer requests"), 403
    b = json_body()
    try:
        r = reqs.approve(who, rid, _int(b.get("profile")) or None, str(b.get("root") or "")[:300] or None)
    except reqs.Refused as e:
        return _refused(e)
    log("app", "Request approved by %s: %s" % (who, r["title"]))
    return jsonify(ok=True, state=r["state"])


@bp.post("/api/requests/<int:rid>/decline")
def requests_decline(rid):
    who, _p = _manager()
    if not who:
        return jsonify(ok=False, msg="Only admins answer requests"), 403
    reason = json_body().get("reason")
    try:
        r = reqs.decline(who, rid, reason if isinstance(reason, str) else "")
    except reqs.Refused as e:
        return _refused(e)
    log("app", "Request declined by %s: %s" % (who, r["title"]))
    return jsonify(ok=True, state=r["state"])


@bp.get("/api/requests/options")
def requests_options():
    """Profiles and folders for the Approve menu (managers) and Settings › Users (admins)."""
    from . import arr
    who, _p = _manager()
    if not who:
        return jsonify(ok=False, msg="Only admins answer requests"), 403
    out = {}
    for app in ("radarr", "sonarr"):
        if not arr.configured(app):
            continue
        try:
            profiles, roots = arr.options(app)
            out[app] = {"profiles": profiles, "roots": [{"path": r["path"]} for r in roots]}
        except Exception:  # noqa: BLE001
            out[app] = {"profiles": [], "roots": [], "error": True}
    return jsonify(ok=True, **out)


@bp.get("/api/requests/stats")
def requests_stats():
    who, _p = _manager()
    if not who:
        return jsonify(ok=False, msg="Only admins see the statistics"), 403
    days = _int(request.args.get("days"), 30)
    return jsonify(ok=True, **reqs.stats(min(max(days, 1), 3650)))


@bp.get("/api/requests/user")
def requests_user():
    who, _p = _manager()
    if not who:
        return jsonify(ok=False, msg="Only admins see the statistics"), 403
    u = get_user(str(request.args.get("u") or "")[:80])
    if not u:
        return jsonify(ok=False, msg="User not found"), 404
    p = reqs.perms(u["username"])
    return jsonify(ok=True, user=u["username"], items=reqs.user_titles(u["username"]),
                   paused=p["paused"], paused_until=p.get("paused_until", ""), admin=p["admin"])


# ---------------------------------------------------------------- Settings › Users, Discover part (admins)
@bp.get("/api/users/discover")
@admin_required
def users_discover():
    from .auth import users_list
    from .settings import load_settings
    s = load_settings()
    rows = reqs.user_rows()
    users = []
    for u in users_list():
        p = reqs.perms(u["username"], admin=u["role"] == "admin")
        row = rows.get(u["username"].lower(), {})
        users.append({"username": u["username"], "admin": u["role"] == "admin", "perms": {k: p[k] for k in reqs.PERMS},
                      "own": p["own"], "paused": p["paused"], "paused_until": p.get("paused_until", ""),
                      "quality": row.get("quality") or {}})
    from . import reqlists
    lists = {}
    for row in reqlists.lists_of():
        lists.setdefault(row["owner"].lower(), []).append(reqlists.public(row))
    st = reqs.stats(30)
    per = {u["user"].lower(): u for u in st["users"]}
    for u in users:
        x = per.get(u["username"].lower()) or {}
        u["requests"], u["size"] = x.get("requests", 0), x.get("size", 0)
        u["lists"] = lists.get(u["username"].lower(), [])
    return jsonify(ok=True, defaults=reqs.defaults(), perm_keys=list(reqs.PERMS), users=users,
                   list_kinds=reqlists.PROVIDERS, list_ready=reqlists.available(),
                   quality_defaults={"movie": {"profile": s["radarr_add"]["profile"], "root": s["radarr_add"]["root"]},
                                     "show": {"profile": s["sonarr_add"]["profile"], "root": s["sonarr_add"]["root"]},
                                     "anime": {"profile": s["requests"]["anime_profile"], "root": s["requests"]["anime_root"]}})


@bp.post("/api/users/discover")
@admin_required
def users_discover_set():
    """One user's Discover part (perms / pause / quality), or the defaults (username "")."""
    from .settings import update_section
    b = json_body()
    name = str(b.get("username") or "")[:80]
    if not name:   # the defaults for new users
        d = b.get("defaults")
        q = b.get("quality") if isinstance(b.get("quality"), dict) else {}
        kw = {}
        if isinstance(d, dict):
            kw["defaults"] = {k: bool(d.get(k)) for k in reqs.PERMS}
        movie, show, anime = (q.get(k) if isinstance(q.get(k), dict) else None for k in ("movie", "show", "anime"))
        if anime is not None:
            kw.update(anime_profile=_int(anime.get("profile")), anime_root=str(anime.get("root") or "")[:300])
        if kw:
            update_section("requests", **kw)
        for app, v in (("radarr_add", movie), ("sonarr_add", show)):
            if v is not None:
                update_section(app, profile=_int(v.get("profile")), root=str(v.get("root") or "")[:300])
        log("security", "Discover defaults for new users changed by %s" % owner())
        return jsonify(ok=True, defaults=reqs.defaults())
    u = get_user(name)
    if not u:
        return jsonify(ok=False, msg="User not found"), 404
    if u["role"] == "admin":
        return jsonify(ok=False, msg="Admins always have every permission"), 400
    data = {}
    if "perms" in b:
        data["perms"] = b["perms"] if isinstance(b["perms"], dict) else None
    if "paused" in b:
        v = b["paused"]
        if v not in ("", None, False, "forever") and not (isinstance(v, int) and not isinstance(v, bool) and 0 < v <= 3650):
            return jsonify(ok=False, msg="Choose how long"), 400
        data["paused"] = v
    if isinstance(b.get("quality"), dict):
        data["quality"] = {k: v for k, v in b["quality"].items() if k in reqs.QUALITY_KINDS and isinstance(v, dict)}
        for v in data["quality"].values():
            v["profile"] = _int(v.get("profile"))
    row = reqs.set_user(u["username"], data)
    what = []
    if "perms" in data:
        what.append("permissions" if data["perms"] is not None else "permissions back to the defaults")
    if "paused" in data:
        what.append("requests paused" if row.get("paused") else "requests resumed")
    if "quality" in data:
        what.append("quality")
    log("security", "Discover %s for %s changed by %s" % (", ".join(what) or "settings", u["username"], owner()))
    p = reqs.perms(u["username"], admin=False)
    return jsonify(ok=True, perms={k: p[k] for k in reqs.PERMS}, own=p["own"], paused=p["paused"], paused_until=p.get("paused_until", ""))


# ---------------------------------------------------------------- My lists (0.8.7 step 3): every user, their own lists
def _lists_me():
    """(who, admin) when this user may link lists (admins always, the others with "Requests from lists"), else (who, None)."""
    who, p = _me()
    return who, (True if p["admin"] else False) if (p["admin"] or p.get("lists")) else None


def _list_fail(e):
    return jsonify(ok=False, msg=str(e)), 404 if isinstance(e, LookupError) else 400


@bp.get("/api/requests/lists")
def my_lists():
    from . import reqlists
    who, adm = _lists_me()
    out = {"ok": True, "may": adm is not None, "admin": bool(adm), "kinds": reqlists.PROVIDERS, "ready": reqlists.available(),
           "lists": [reqlists.public(r) for r in reqlists.lists_of(who)], "max": reqlists.MAX_LISTS}
    if adm is not None:   # 0.8.8: the Plex watchlist needs the user's own Plex link (its account name is shown as a hint)
        from . import plexwl
        lk = plexwl.plex_link(who)
        out["plex"] = {"linked": bool(lk), "account": lk["account"] if lk else "", "waiting": plexwl.waiting(who),
                       "allowed": bool(lk and plexwl.key_of(who))}   # 0.8.15: allowed in My servers, nothing to sign in
        out["silo"] = {"linked": bool(reqlists._silo_link(who))}   # 0.8.13: the Silo watchlist needs a Silo link with its own key
    if adm:
        from .settings import load_settings
        s = load_settings()
        out["defaults"] = {"movie": {"profile": s["radarr_add"]["profile"], "root": s["radarr_add"]["root"]},
                           "show": {"profile": s["sonarr_add"]["profile"], "root": s["sonarr_add"]["root"]},
                           "anime": {"profile": s["requests"]["anime_profile"] or s["sonarr_add"]["profile"],
                                     "root": s["requests"]["anime_root"] or s["sonarr_add"]["root"]}}
    return jsonify(out)


@bp.post("/api/requests/lists")
@outbound
def my_lists_add():
    from . import reqlists
    who, adm = _lists_me()
    if adm is None:
        return jsonify(ok=False, msg="Your account cannot link lists: ask an admin"), 403
    if too_often("lists-add", 10, 60):
        return jsonify(ok=False, msg="Too many lists at once: wait a minute"), 429
    b = json_body()
    provider = b.get("provider") if isinstance(b.get("provider"), str) else ""
    try:
        rid = reqlists.add(who, provider, b.get("ref") if isinstance(b.get("ref"), str) else "", b.get("opts") if adm else None, b.get("name"))
    except ValueError as e:
        return _list_fail(e)
    log("security", "List linked by %s: %s (%s)" % (who, reqlists.PROVIDERS[provider], "adds to Radarr / Sonarr" if adm else "requests"))
    return jsonify(ok=True, id=rid, lists=[reqlists.public(r) for r in reqlists.lists_of(who)])


@bp.post("/api/requests/lists/<int:rid>/edit")
@outbound
def my_lists_edit(rid):
    from . import reqlists
    who, adm = _lists_me()
    if adm is None:
        return jsonify(ok=False, msg="Your account cannot link lists: ask an admin"), 403
    if too_often("lists-edit", 20, 60):
        return jsonify(ok=False, msg="Too many changes at once: wait a minute"), 429
    b = json_body()
    ref = b.get("ref") if isinstance(b.get("ref"), str) else None
    try:
        row, changed = reqlists.edit(who, rid, ref, b.get("opts") if adm and isinstance(b.get("opts"), dict) else None,
                                     b.get("name") if isinstance(b.get("name"), str) else None)
    except (LookupError, ValueError) as e:
        return _list_fail(e)
    if changed:
        log("security", "List changed by %s: %s" % (who, reqlists.PROVIDERS.get(row["provider"], "")))
    return jsonify(ok=True, changed=changed, list=reqlists.public(row))


@bp.post("/api/requests/lists/<int:rid>/delete")
def my_lists_delete(rid):
    from . import reqlists
    who, _adm = _lists_me()   # removing stays possible without the permission
    if not reqlists.remove(who, rid):
        return jsonify(ok=False, msg="List not found"), 404
    log("security", "List removed by %s" % who)
    return jsonify(ok=True)


@bp.post("/api/requests/lists/<int:rid>/run")
@outbound
def my_lists_run(rid):
    """Check now (the first time: only the picture of what is on it)."""
    from . import reqlists
    who, adm = _lists_me()
    if adm is None:
        return jsonify(ok=False, msg="Your account cannot link lists: ask an admin"), 403
    row = reqlists.get(rid, who)
    if not row:
        return jsonify(ok=False, msg="List not found"), 404
    if too_often("lists-run", 6, 60):
        return jsonify(ok=False, msg="Too many checks: wait a minute"), 429
    made = reqlists.run(row, force=True)
    row = reqlists.get(rid, who)
    return jsonify(ok=True, made=made, list=reqlists.public(row) if row else None)


# ---------------------------------------------------------------- 0.8.8 Plex watchlist: the user's own plex.tv key
def _wl_me():
    who, adm = _lists_me()
    return who if adm is not None else None


@bp.post("/api/requests/plexwl/start")
@outbound
def plexwl_start():
    """Allow on plex.tv: a PIN for the watchlist and the page of app.plex.tv to open (the account linked in Account)."""
    from . import plexwl, reqlists
    who, adm = _lists_me()
    if adm is None:
        return jsonify(ok=False, msg="Your account cannot link lists: ask an admin"), 403
    b = json_body()
    rid = b.get("reauth")
    if isinstance(rid, int) and not isinstance(rid, bool):   # Allow again on a watchlist whose key plex.tv refused
        intent = {"reauth": rid}
    else:
        intent = {"name": b.get("name") if isinstance(b.get("name"), str) else "", "opts": b.get("opts") if adm and isinstance(b.get("opts"), dict) else None}
    if "reauth" in intent and not reqlists.get(rid, who):
        return jsonify(ok=False, msg="List not found"), 404
    try:
        out = plexwl.start(who, intent)
    except plexwl.WatchlistError as e:
        return jsonify(ok=False, msg=str(e)), 400
    return jsonify(ok=True, **out)


@bp.post("/api/requests/plexwl/check")
@outbound
def plexwl_check():
    """Asked every few seconds until plex.tv says yes (or the PIN expires)."""
    from . import plexwl
    who = _wl_me()
    if not who:
        return jsonify(ok=False, msg="Your account cannot link lists: ask an admin"), 403
    if too_often("plexwl-check", 40, 60):
        return jsonify(ok=False, msg="Too many checks: wait a minute"), 429
    try:
        state, detail = plexwl.check(who)
    except plexwl.WatchlistError as e:
        return jsonify(ok=False, msg=str(e)), 400
    if state == "waiting":
        return jsonify(ok=True, waiting=True, left=detail)
    log("security", "Plex watchlist of %s linked or allowed again (plex.tv key kept)" % who)
    return jsonify(ok=True, waiting=False, account=detail["account"], count=detail["count"], list=detail["list"])


@bp.post("/api/requests/plexwl/cancel")
def plexwl_cancel():
    from . import plexwl
    plexwl.cancel(owner())
    return jsonify(ok=True)


@bp.post("/api/requests/lists/<int:rid>/reply")
def my_lists_reply(rid):
    """The owner answers the admin who suspended the list (a notice to that admin)."""
    from . import reqlists
    who, _adm = _lists_me()
    if too_often("lists-reply", 5, 300):
        return jsonify(ok=False, msg="Too many messages: wait a few minutes"), 429
    text = json_body().get("text")
    try:
        row = reqlists.reply(who, rid, text if isinstance(text, str) else "")
    except (LookupError, ValueError) as e:
        return _list_fail(e)
    return jsonify(ok=True, list=reqlists.public(row))


# ---------------------------------------------------------------- the admin suspends a user's list (Settings › Users)
@bp.post("/api/users/discover/lists/suspend")
@admin_required
def users_lists_suspend():
    from . import reqlists
    b = json_body()
    reason = b.get("reason")
    row = reqlists.suspend(owner(), _int(b.get("id")), b.get("on") is not False, reason if isinstance(reason, str) else "")
    if not row:
        return jsonify(ok=False, msg="List not found"), 404
    log("security", "List of %s %s by %s" % (row["owner"], "suspended" if row["suspended"] else "resumed", owner()))
    return jsonify(ok=True, list=reqlists.public(row))


# ---------------------------------------------------------------- 0.8.8 issue reports (library titles)
def _issue_fail(e):
    return jsonify(ok=False, msg=str(e)), e.code


@bp.get("/api/issues")
def issues_list():
    """mine (everyone) or open / fixed (admins and users who manage requests)."""
    from . import issues
    who, p = _me()
    scope = request.args.get("scope") or "mine"
    try:
        items = issues.listing(who, reqs.may_manage(p), scope if scope in ("mine", "open", "fixed") else "mine")
    except issues.Refused as e:
        return _issue_fail(e)
    return jsonify(ok=True, items=items, manage=reqs.may_manage(p), what=issues.WHAT)


@bp.post("/api/issues")
def issues_report():
    """Report a problem on a library title (needs "Report issues"; admins always)."""
    from . import issues
    who, p = _me()
    if too_often("issue-new", 6, 300):
        return jsonify(ok=False, msg="Too many reports at once: wait a few minutes"), 429
    b = json_body()
    try:
        r = issues.report(who, p, b.get("key") if isinstance(b.get("key"), str) else "", b.get("what") if isinstance(b.get("what"), str) else "",
                          b.get("text") if isinstance(b.get("text"), str) else "")
    except issues.Refused as e:
        return _issue_fail(e)
    log("app", "Issue reported by %s: %s (%s)" % (who, r["title"], r["what"]))
    return jsonify(ok=True, issue=r)


@bp.post("/api/issues/<int:iid>/fix")
def issues_fix(iid):
    """Fixed (or open again, on=false), with an optional reply: admins and users who manage requests."""
    from . import issues
    who, p = _me()
    if not reqs.may_manage(p):
        log_refused()
        return jsonify(ok=False, msg="Not allowed"), 403
    b = json_body()
    try:
        r = issues.fix(who, iid, b.get("reply") if isinstance(b.get("reply"), str) else "", b.get("on") is not False)
    except issues.Refused as e:
        return _issue_fail(e)
    return jsonify(ok=True, issue=r)


@bp.post("/api/issues/<int:iid>/delete")
def issues_delete(iid):
    """The reporter takes back an open report; who manages may remove any."""
    from . import issues
    who, p = _me()
    try:
        issues.remove(who, reqs.may_manage(p), iid)
    except issues.Refused as e:
        return _issue_fail(e)
    return jsonify(ok=True)
