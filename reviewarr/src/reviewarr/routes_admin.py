"""Admin API: settings, integrations (write-only keys), backups and the image cache (the Ratings sync tool is
for every user since 0.8.14: routes_tools.py)."""
import os
import sqlite3
import threading

from flask import Blueprint, Response, jsonify, request, send_file

from . import ai, arr, backups, emby, images, jellyfin, localart, plex, silo, tautulli, tracearr
from .auth import admin_required, outbound, reauth_problem, too_often
from .logs import log
from .util import describe, json_body, listing, mapping, text, whole
from .secretbox import SECRET_ENV, MasterKeyError, get_secret, secret_source, set_secret
from .settings import effective, INTERVALS, integ, load_settings, save_settings, update_section, valid_url
from .tmdb import tmdb_cache, tmdb_refresh
from .util import SCAN_HISTORY_PATH, local_now, lock, now, read_json, write_json

try:
    from croniter import croniter
except ImportError:  # pragma: no cover
    croniter = None

bp = Blueprint("admin", __name__)


def body():
    return json_body()


# --------------------------------------------------------------------------
# Settings overview (never contains a secret value: only where it comes from)
# --------------------------------------------------------------------------
@bp.get("/api/settings")
@admin_required
def settings_get():
    s = load_settings()
    return jsonify(
        schedule=s["schedule"], backup=s["backup"], library=_library_servers(), history=_history_status(), images=dict(s["images"], sources=images.sources(), local_first=images.local_first(), available=images.available(),
                    localart=localart.status(), **images.cache_stats()),
        tz=os.environ.get("TZ") or local_now().tzname(), cron_available=croniter is not None,
        plex=dict(url=integ("plex_url"), web_url=integ("plex_web_url"), token=secret_source("plex_token"), configured=plex.configured(),
                  url_env=not s["integrations"]["plex_url"] and bool(integ("plex_url"))),
        jellyfin=dict(url=integ("jellyfin_url"), web_url=integ("jellyfin_web_url"), key=secret_source("jellyfin_key"),
                      configured=jellyfin.configured()),
        emby=dict(url=integ("emby_url"), web_url=integ("emby_web_url"), key=secret_source("emby_key"), configured=emby.configured()),
        silo=dict(url=integ("silo_url"), web_url=integ("silo_web_url"), key=secret_source("silo_key"), configured=silo.configured()),
        tautulli=tautulli.info(), tracearr=tracearr.info(), watch_source=tracearr.source(),
        mdblist=_mdblist_status(), omdb=_omdb_status(),
        tmdb=dict(key=secret_source("tmdb_key"), cached=len(tmdb_cache["shows"]), last_run=tmdb_cache["last_run"], error=tmdb_cache["error"]),
        ai=ai.api_status(), ai_share=ai.shared(), ai_limit=ai.month_limit(), ai_month=_ai_month(), compatible=dict(url=integ("compatible_url"), name=integ("compatible_name")), arr=arr.status(),
        secrets={k: secret_source(k) for k in SECRET_ENV}, master_env=bool(os.environ.get("REVIEWARR_MASTER_KEY")))


def _mdblist_status():
    from . import mdblist
    return mdblist.status()


def _omdb_status():
    from . import omdb
    return omdb.status()


SETTABLE = {"plex_url", "plex_web_url", "jellyfin_url", "jellyfin_web_url", "emby_url", "emby_web_url", "silo_url", "silo_web_url", "tautulli_url", "tracearr_url", "anthropic_model", "openai_model", "gemini_model",
            "compatible_url", "compatible_model", "compatible_name", "radarr_url", "sonarr_url"}
URL_KEY = {"plex_url": "plex_token", "jellyfin_url": "jellyfin_key", "emby_url": "emby_key", "silo_url": "silo_key", "tautulli_url": "tautulli_key", "tracearr_url": "tracearr_key", "radarr_url": "radarr_key", "sonarr_url": "sonarr_key",
           "compatible_url": "compatible_key"}


def _key_to_new_address(vals, secrets, saving=False):
    """True when a stored key would go to an address it was never sent to (a new host or port, or no longer encrypted)
    without the key being typed again, or the keys of the users who linked their account would: that needs the admin's password, like showing a secret."""
    from .medialinks import linked_servers
    from .netguard import elsewhere
    if saving and "plex_url" in vals and load_settings()["plexserver"]["other"]:   # another server answers there: saving confirms it
        return True
    linked = linked_servers() if saving else set()   # 0.9.8: the users' own keys go there too, whatever is typed for the server's
    for u, k in URL_KEY.items():
        new, old = effective(u, vals[u]) if u in vals else "", integ(u)   # a field left empty: the container's variable takes its place
        if not new or not elsewhere(new, old):
            continue
        if u[:-4] in linked or (get_secret(k) and not (secrets.get(k) or "").strip()):
            return True
    return False


def _bad_secret(v):
    return len(v) > 4000 or any(ch in v for ch in "\r\n\x00")


@bp.post("/api/settings/integrations")
@admin_required
def settings_integrations():
    """Plain values are saved as sent. Secrets: a non-empty value replaces the stored one; names in "clear" are removed."""
    b = body()
    vals = {k: (str(v).strip()[:300]) for k, v in mapping(b.get("values")).items() if k in SETTABLE and not isinstance(v, (dict, list))}
    for k, v in vals.items():
        if k.endswith("_url") and not valid_url(v):
            return jsonify(ok=False, msg="%s must start with http:// or https://" % k.replace("_", " ").capitalize()), 400
    secrets = {k: v for k, v in mapping(b.get("secrets")).items() if k in SECRET_ENV and isinstance(v, str) and v.strip()}
    for k, v in secrets.items():
        if _bad_secret(v):
            return jsonify(ok=False, msg="That key does not look valid"), 400
    if _key_to_new_address(vals, secrets, saving=True):
        problem = reauth_problem(b, "send a stored key to a new address")
        if problem:
            return jsonify(ok=False, msg=problem, reauth=True), 403
    silo_url = effective("silo_url", vals["silo_url"]) if "silo_url" in vals else ""   # also when it goes back to the container's variable
    if silo_url and not isinstance(b.get("silo_same"), bool):
        from . import siloserver
        if siloserver.must_ask(silo_url):
            return jsonify(ok=False, need="silo_same", msg="Say whether the new address is the same Silo server"), 409
    cleared = [k for k in listing(b.get("clear")) if isinstance(k, str) and k in SECRET_ENV]
    try:
        for k, v in secrets.items():
            set_secret(k, v)
        for k in cleared:
            set_secret(k, "")
    except MasterKeyError as e:
        log("security", "Could not store a key: %s" % e, "error")
        return jsonify(ok=False, msg="Keys cannot be stored: the master key is missing or unreadable. Check the container settings."), 500
    if "plex_url" in vals and load_settings()["plexserver"]["other"]:
        from . import plex
        from .auth import owner
        plex.confirm_server()
        log("security", "The server now at the Plex address was confirmed by %s" % owner(), "warn")
    if "silo_url" in vals:
        from . import siloserver
        siloserver.moved(silo_url, b.get("silo_same"))
    if vals:
        old = load_settings()["integrations"]
        update_section("integrations", **vals)
        changed = [k for k, v in vals.items() if old.get(k) != v]
        if changed:   # where the keys are sent: a security event
            log("security", "Integration settings changed: %s" % ", ".join(sorted(changed)), "warn")
        from .util import forget_origins
        forget_origins()
    if secrets:
        log("security", "Keys saved: %s" % ", ".join(sorted(secrets)))
    if cleared:
        log("security", "Keys removed: %s" % ", ".join(sorted(cleared)), "warn")
    if any(k.startswith(("radarr_", "sonarr_")) for k in list(vals) + list(secrets) + cleared):
        arr.forget()   # 0.8.19: the calendar keeps copies for hours: none from the old address or key
    if "omdb_key" in secrets or "omdb_key" in cleared:
        from . import omdb
        omdb.key_changed()
    return jsonify(ok=True)


@bp.post("/api/settings/ai-share")
@admin_required
def settings_ai_share():
    """Share the AI keys of the admin with the other users (their drafts are billed to these keys). 0.7.4: "limit", the
    drafts a month each user may write with them (0 = no limit)."""
    b = body()
    if "limit" in b:
        try:
            limit = int(b.get("limit") or 0)
        except (TypeError, ValueError):
            return jsonify(ok=False, msg="The limit must be a number"), 400
        if not 0 <= limit <= 100000:
            return jsonify(ok=False, msg="The limit must be between 0 and 100000"), 400
        update_section("ai_api", month_limit=limit)
        log("security", "Monthly limit of drafts with the shared AI keys: %s" % (limit or "none"))
        return jsonify(ok=True, limit=limit)
    on = bool(b.get("share"))
    update_section("ai_api", share=on)
    log("security", "AI keys %s with the other users" % ("shared" if on else "no longer shared"), "warn" if on else "info")
    return jsonify(ok=True, share=on)


def _ai_month():
    """{user: drafts this month with the shared keys}, for the drawer of the AI keys (admins)."""
    from .aikeys import shared_drafts
    from .auth import users_list
    names = {u["username"].lower(): u["username"] for u in users_list()}
    return {names.get(k, k): n for k, n in shared_drafts().items()}


def _form(b, action):
    """The values and keys typed in an integration form, checked like a test: (values, secrets, error response)."""
    from .util import register_secret
    values = {k: str(v).strip()[:300] for k, v in mapping(b.get("values")).items() if k in SETTABLE and not isinstance(v, (dict, list))}
    secrets = {k: v[:4000] for k, v in mapping(b.get("secrets")).items() if k in SECRET_ENV and isinstance(v, str)}
    if any(_bad_secret(v) for v in secrets.values()):
        return values, secrets, (jsonify(ok=False, msg="That key does not look valid"), 400)
    for v in secrets.values():
        register_secret(v.strip())   # never in a log line, even if the request fails
    if _key_to_new_address(values, secrets):
        problem = reauth_problem(b, action)
        if problem:
            return values, secrets, (jsonify(ok=False, msg=problem, reauth=True), 403)
    return values, secrets, None


@bp.post("/api/integrations/test")
@admin_required
@outbound
def integrations_test():
    from . import integrations
    b = body()
    values, secrets, err = _form(b, "test a stored key on a new address")
    if err:
        return err
    return jsonify(integrations.run(text(b.get("service")), values, secrets))


@bp.post("/api/integrations/models")
@admin_required
@outbound
def integrations_models():
    """0.6.5: the models an AI provider offers now, for the Model menu (names only, never the key)."""
    from . import integrations
    b = body()
    service = str(b.get("service") or "")
    if service not in integrations.AI_SERVICES:
        return jsonify(ok=False, models=[], msg="Unknown service"), 400
    values, secrets, err = _form(b, "read the models with a stored key on a new address")
    if err:
        return err
    return jsonify(integrations.models(service, values, secrets))


@bp.post("/api/arr/test")
@admin_required
@outbound
def arr_test():
    app_name = text(body().get("app"))
    if app_name not in arr.APPS:
        return jsonify(ok=False, msg="Unknown app"), 400
    return jsonify(arr.test(app_name))


@bp.post("/api/settings/schedule")
@admin_required
def settings_schedule():
    b = body()
    mode = text(b.get("mode")) if text(b.get("mode")) in list(INTERVALS) + ["cron"] else "24h"
    cron = text(b.get("cron"), 200).strip() or "0 4 * * *"
    if mode == "cron":
        err = check_cron(cron)
        if err:
            return jsonify(ok=False, msg=err), 400
    with lock:
        s = load_settings()
        sch = s["schedule"]
        sch.update(enabled=bool(b.get("enabled")), mode=mode, cron=cron, include_episodes=bool(b.get("include_episodes", True)))
        if "servers" in b:   # 0.8.13: which media servers the scans read; at least one, only known names
            from .library import NAMES
            got = b.get("servers")
            pick = [n for n in NAMES if isinstance(got, list) and n in got]
            if isinstance(got, list) and got and not pick:
                return jsonify(ok=False, msg="Choose at least one media server"), 400
            sch["servers"] = pick
            sch["forgotten"] = [n for n in sch.get("forgotten") or [] if n not in pick]   # ticked again: read again
        if "primary" in b:   # 0.8.13: the server whose details a title shows first ('' = the first one set up)
            from .library import NAMES
            p = text(b.get("primary"), 20)
            if p and p not in NAMES:
                return jsonify(ok=False, msg="Unknown media server"), 400
            sch["primary"] = p
        sch["next_run"] = compute_next(sch, local_now()).isoformat(timespec="seconds") if sch["enabled"] else None
        told = "Library scans changed: %s, servers read: %s, first server: %s" % (
            ("cron " + cron if mode == "cron" else "every " + mode) if sch["enabled"] else "off", ", ".join(sch.get("servers") or []) or "all", sch.get("primary") or "automatic")
        save_settings(s)
    log("app", told)
    return jsonify(ok=True, schedule=sch)


def _library_servers():
    """0.8.13: Settings › Library: the primary server and every server whose titles are in the library."""
    from .library import NAMES, forgotten, kept_servers, primary
    return {"primary": primary(), "chosen": load_settings()["schedule"].get("primary") or "", "kept": kept_servers(),
            "forgotten": forgotten(), "names": NAMES}


def _history_status():
    from .playlog import status
    try:
        return status()
    except Exception:  # noqa: BLE001  a broken history file never breaks Settings
        return {"record": False, "plays": 0, "since": "", "servers": {}}


@bp.post("/api/settings/history")
@admin_required
def settings_history():
    """0.8.13: Record plays on or off (Settings › Viewing history). The plays recorded so far stay."""
    b = body()
    if not isinstance(b.get("record"), bool):
        return jsonify(ok=False, msg="Say on or off"), 400
    update_section("history", record=b["record"])
    log("security", "Viewing history recorded by Reviewarr switched %s" % ("on" if b["record"] else "off"), "warn")
    return jsonify(ok=True, history=_history_status())


@bp.post("/api/library/forget")
@admin_required
def library_forget():
    """Forget one server's kept titles (a server no longer set up, or left out of the scans): they leave the library
    at the scan that starts now. Reviews, notes and lists stay; a title that comes back finds them again."""
    from .library import NAMES, drop_server_cache, scan_servers, start_scan
    b = body()
    name = text(b.get("server"), 20)
    if name not in NAMES:
        return jsonify(ok=False, msg="Unknown media server"), 400
    if b.get("confirm") is not True:
        return jsonify(ok=False, msg="Confirm first"), 400
    if name in scan_servers():
        return jsonify(ok=False, msg="%s is read at every scan: leave it out of the scans (or remove it) first" % NAMES[name]), 409
    with lock:
        s = load_settings()
        sch = s["schedule"]
        sch["forgotten"] = sorted(set(sch.get("forgotten") or []) | {name})
        save_settings(s)
    drop_server_cache(name)
    log("app", "Library: the titles kept from %s are forgotten" % NAMES[name])
    started = start_scan(load_settings()["schedule"]["include_episodes"], "manual")
    return jsonify(ok=True, scan=started)


@bp.post("/api/library/restart")
@admin_required
def library_restart():
    """Start the library again: every server set up is read from scratch; the titles kept from servers no longer set
    up go. Reviews, notes, lists and plays stay (titles keep their keys)."""
    from .library import media_configured, start_scan
    if body().get("confirm") != "restart":
        return jsonify(ok=False, msg="Confirm first"), 400
    if not media_configured():
        return jsonify(ok=False, msg="Set up a media server first (Settings › Integrations)"), 400
    with lock:
        s = load_settings()
        s["schedule"]["forgotten"] = []
        save_settings(s)
    if not start_scan(load_settings()["schedule"]["include_episodes"], "manual", fresh=True):
        return jsonify(ok=False, msg="A scan is already running"), 409
    log("app", "Library: started again from every media server set up")
    return jsonify(ok=True)


def check_cron(expr):
    from datetime import datetime
    if croniter is None:
        return "CRON is not available, use one of the fixed intervals"
    expr = (expr or "").strip()
    if len(expr.split()) != 5 or not croniter.is_valid(expr):
        return "Invalid CRON expression. Use 5 fields: minute hour day month weekday"
    try:
        it = croniter(expr, local_now())
        times = [it.get_next(datetime) for _ in range(6)]
    except (ValueError, KeyError, ArithmeticError):   # valid fields that never happen, e.g. 31 February (gave a 500)
        return "This CRON expression never runs"
    if min((b - a).total_seconds() for a, b in zip(times, times[1:])) < 300:
        return "Too frequent: leave at least 5 minutes between scans"
    return None


def compute_next(sch, base):
    from datetime import datetime, timedelta
    if sch["mode"] == "cron":
        return croniter(sch["cron"], base).get_next(datetime)
    return base + timedelta(hours=INTERVALS.get(sch["mode"], 24))


@bp.post("/api/settings/test-plex")
@admin_required
@outbound
def settings_test_plex():
    return jsonify(plex.test())


@bp.get("/api/scan-history")
@admin_required
def scan_history():
    return jsonify(history=read_json(SCAN_HISTORY_PATH, []))


def _valid_sources(v):
    """A list of known artwork sources, each once, in the given order ([] for anything else)."""
    return list(dict.fromkeys(x for x in (v if isinstance(v, list) else []) if isinstance(x, str) and x in images.SOURCES))


@bp.post("/api/settings/images")
@admin_required
def settings_images():
    b = body()
    if b.get("clear"):
        n = images.clean_cache(everything=True)
        images.bump_epoch()
        started = images.start_refresh() if b.get("refresh") else False
        log("app", "Artwork cache cleared (%d images)%s" % (n, ", refresh started" if started else ""))
        return jsonify(ok=True, removed=n, refresh=started, **images.cache_stats())
    if b.get("refresh"):
        return jsonify(ok=images.start_refresh(), msg="A refresh is already running")
    if b.get("stop"):   # 0.7.2: a refresh started by mistake
        stopped = images.stop_refresh()
        if stopped:
            log("app", "Artwork refresh stopped")
        return jsonify(ok=stopped, msg="" if stopped else "No artwork refresh is running")
    if b.get("undo"):   # 0.7.2: back to the previous order (one step); its covers come back from the cache
        prev = _valid_sources(load_settings()["images"].get("prev_sources"))
        if not prev:
            return jsonify(ok=False, msg="Nothing to undo"), 400
        images.stop_refresh()
        update_section("images", sources=prev, prev_sources=[])
        images.bump_epoch()
        started = images.start_refresh(after_stop=True)
        log("app", "Artwork sources undone: %s" % " then ".join(prev))
        return jsonify(ok=True, sources=prev, refresh=started)
    if "sources" in b:
        src = _valid_sources(b.get("sources"))
        if not src:
            return jsonify(ok=False, msg="Choose at least one source"), 400
        old = images.sources()
        changed = src != old
        update_section("images", sources=src, local_off="local" not in src, **({"prev_sources": old} if changed else {}))
        started = False
        if changed:
            images.bump_epoch()
            started = images.start_refresh()
        log("app", "Artwork sources: %s" % " then ".join(src))
        return jsonify(ok=True, refresh=started, prev=old if changed else None)
    if "local_first" in b:   # 0.8.4: the local folder first, or in its place in the order
        on = b.get("local_first") is True
        update_section("images", local_first=on)
        images.bump_epoch()
        log("app", "Local artwork %s" % ("always first" if on else "in the order of the sources"))
        return jsonify(ok=True, local_first=on)
    try:
        days = min(max(int(b.get("keep_days", 180)), 7), 3650)
    except (TypeError, ValueError):
        return jsonify(ok=False, msg="Invalid number of days"), 400
    update_section("images", keep_days=days)
    return jsonify(ok=True)


@bp.get("/api/settings/localart")
@admin_required
def settings_localart():
    """0.8.4: what the local artwork folder holds (counts, what was not used and why)."""
    return jsonify(ok=True, **localart.status())


@bp.post("/api/settings/localart/rescan")
@admin_required
def settings_localart_rescan():
    if too_often("localart-rescan", 6, 60):
        return jsonify(ok=False, msg="Too many rescans: wait a minute"), 429
    st = localart.rescan()
    log("app", "Local artwork read: %d images for %d titles" % (st["images"], st["matched"]))
    return jsonify(ok=True, **st)


# --------------------------------------------------------------------------
# Tautulli and TMDB
# --------------------------------------------------------------------------
@bp.post("/api/tautulli/config")
@admin_required
def tautulli_config():
    b = body()
    uid = str(b.get("user_id") or "")
    if uid and not uid.isdigit():
        return jsonify(ok=False, msg="Invalid user"), 400
    update_section("tautulli", user_id=uid, scan_on_new=bool(b.get("scan_on_new")))
    log("app", "Tautulli settings changed: %s, scan on new titles %s" % ("the history of one person" if uid else "everybody's history", "on" if b.get("scan_on_new") else "off"))
    return jsonify(ok=True, tautulli=tautulli.info())


@bp.post("/api/tautulli/test")
@admin_required
@outbound
def tautulli_test():
    if not tautulli.tautulli_on():
        return jsonify(ok=False, msg="Set the Tautulli address and API key first"), 400
    return jsonify(tautulli.test())


@bp.post("/api/tautulli/sync")
@admin_required
def tautulli_sync():
    if not tautulli.tautulli_on():
        return jsonify(ok=False, msg="Set the Tautulli address and API key first"), 400
    full = bool(body().get("full"))

    def run():
        try:
            tautulli.tautulli_sync(full)
        except tautulli.TautulliError:
            pass
    threading.Thread(target=run, daemon=True).start()
    return jsonify(ok=True)


@bp.post("/api/tmdb/refresh")
@admin_required
def tmdb_refresh_route():
    from .tmdb import key
    if not key():
        return jsonify(ok=False, msg="Set the TMDB key first"), 400
    threading.Thread(target=lambda: tmdb_refresh(limit=None, force=True), daemon=True).start()
    return jsonify(ok=True)


# --------------------------------------------------------------------------
# Background activity (0.6.9, Settings › System): admins only, it names library titles
# --------------------------------------------------------------------------
@bp.get("/api/admin/activity")
@admin_required
def activity_get():
    from . import activity
    return jsonify(rows=activity.table())


@bp.post("/api/admin/activity/<name>/run")
@admin_required
def activity_run(name):
    from . import activity
    if name not in activity.ORDER:
        return jsonify(ok=False, msg="Unknown worker"), 404
    ok, msg = activity.run_now(name)
    if ok:
        log("app", "Background activity: %s started by hand" % activity.NAMES[name])
    return jsonify(ok=ok, msg=msg), (200 if ok else 409)


@bp.post("/api/admin/activity/<name>/pause")
@admin_required
def activity_pause(name):
    """Pause (on=true) or resume a worker. The pause is kept until resumed, also after restarts."""
    from . import activity
    from .auth import owner
    if name not in activity.PAUSABLE:
        return jsonify(ok=False, msg="This worker cannot be paused"), 404
    on = body().get("on") is True
    activity.set_paused(name, on, owner())
    log("app", "Background activity: %s %s" % (activity.NAMES[name], "paused (until resumed)" if on else "resumed"))
    return jsonify(ok=True, paused=on)


# --------------------------------------------------------------------------
# Backups
# --------------------------------------------------------------------------
@bp.get("/api/backups")
@admin_required
def backups_get():
    folder, problem = backups.backup_dir()
    return jsonify(backups=backups.backup_files(), config=load_settings()["backup"],
                   folder={"path": folder, "external": folder != backups.BACKUP_DIR, "problem": problem})


@bp.post("/api/backups/run")
@admin_required
def backups_run():
    name, reason = backups.run_backup("manual")
    return jsonify(ok=bool(name), name=name, msg=reason), (200 if name else 500)


@bp.post("/api/backups/config")
@admin_required
def backups_config():
    b = body()
    keep = b.get("keep", load_settings()["backup"].get("keep") or 14)
    if isinstance(keep, bool) or not isinstance(keep, int) or not 1 <= keep <= 365:   # 0.9.8: an empty field is not "1"
        return jsonify(ok=False, msg="How many backups to keep? From 1 to 365"), 400
    gone = backups.pruned(keep) if keep < int(load_settings()["backup"].get("keep") or 14) else 0
    if gone:
        problem = reauth_problem(b, "delete %d older backups" % gone)
        if problem:
            return jsonify(ok=False, msg=problem, reauth=True, removes=gone), 403
    update_section("backup", enabled=bool(b.get("enabled")), keep=keep)
    backups.prune_backups(keep)
    log("security", "Daily backups %s, %d kept%s" % ("on" if b.get("enabled") else "OFF", keep, ", %d older ones deleted" % gone if gone else ""),
        "info" if b.get("enabled") and not gone else "warn")
    return jsonify(ok=True)


def _confirm(b, action):
    problem = reauth_problem(b, action)
    return (jsonify(ok=False, msg=problem, reauth=True), 403) if problem else None


@bp.post("/api/backups/download")
@admin_required
def backups_download():
    b = body()
    denied = _confirm(b, "download a daily backup")
    if denied:
        return denied
    path = backups.backup_path(b.get("name"))
    if not path:
        return jsonify(ok=False, msg="Backup not found"), 404
    log("security", "Daily backup downloaded: %s" % os.path.basename(path), "warn")
    return send_file(path, as_attachment=True, download_name=os.path.basename(path))


UNSIGNED_MSG = ("This backup was not made and signed by this Reviewarr: it was made before version 0.8.13, copied into the "
                "folder by hand, or changed since. Restore it only if you know where it comes from.")


@bp.post("/api/backups/check")
@admin_required
def backups_check():
    """Before a restore (and before the password is asked): is the daily backup signed by this Reviewarr, and what
    does it hold (accounts, admins this installation does not have, reviews). Changes nothing (0.8.13)."""
    try:
        signed, info = backups.check_local(body().get("name"))
    except FileNotFoundError:
        return jsonify(ok=False, msg="Backup not found"), 404
    except (sqlite3.Error, OSError):
        return jsonify(ok=False, msg="The backup file is damaged or cannot be read"), 400
    return jsonify(ok=True, signed=signed, summary=info, msg="" if signed else UNSIGNED_MSG)


@bp.post("/api/backups/restore")
@admin_required
def backups_restore():
    b = body()
    denied = _confirm(b, "restore a backup")
    if denied:
        return denied
    left = []
    try:
        saved, signed = backups.restore_local(b.get("name"), allow_unsigned=b.get("unsigned_ok") is True,
                                              expect=str(b.get("fingerprint") or "")[:64], left=left)
    except FileNotFoundError:
        backups.record("restore", False, "Backup not found.")
        return jsonify(ok=False, msg="Backup not found"), 404
    except backups.Unsigned as e:
        log("security", "Restore of an unsigned backup stopped for confirmation: %s" % b.get("name"), "warn")
        return jsonify(ok=False, unsigned=True, summary=e.summary, msg=UNSIGNED_MSG), 409
    except backups.Busy as e:
        return jsonify(ok=False, msg=str(e)), 409
    except backups.HalfDone as e:
        log("security", "Backup restored only in part: %s" % describe(e.__cause__ or e), "error")
        return jsonify(ok=False, msg=str(e)), 500
    except (sqlite3.Error, OSError) as e:
        log("security", "Backup restore failed (%s): %s" % (b.get("name"), describe(e)), "error")
        backups.record("restore", False, "The backup file is damaged or cannot be read (the log has the details).")
        return jsonify(ok=False, msg="Restore failed: the backup file is damaged or cannot be read (the log has the details)"), 400
    log("security", "Backup restored: %s%s (previous state saved as %s)" % (b.get("name"), "" if signed else ", NOT signed by this Reviewarr, confirmed by the admin", saved), "warn")
    backups.record("restore", True, b.get("name"))
    return jsonify(ok=True, saved_as=saved, left=left)


@bp.post("/api/backups/export")
@admin_required
def backups_export():
    denied = _confirm(body(), "download a full backup")
    if denied:
        return denied
    try:
        left = []
        blob = backups.export_full(left)
    except (ValueError, MasterKeyError, OSError, sqlite3.Error) as e:
        log("security", "Full backup not made: %s" % describe(e), "error")
        msg = "No space left on the disk" if getattr(e, "errno", None) == 28 else "The full backup could not be made (the log has the details)"
        backups.record("full", False, msg + ".")
        return jsonify(ok=False, msg=msg), 400
    name = "reviewarr-full-%s.rvbk" % local_now().strftime("%Y%m%d-%H%M")
    if len(blob) > backups.IMPORT_MAX:   # said now, not on the day it is needed
        log("security", "Full backup not made: %d MB, more than the %d MB the page can restore" % (len(blob) >> 20, backups.IMPORT_MAX >> 20), "error")
        backups.record("full", False, "Too big to be restored from the page.")
        return jsonify(ok=False, msg="This full backup would be %d MB, and the page can restore at most %d MB. Keep a copy of the data folder instead." % (
            len(blob) >> 20, backups.IMPORT_MAX >> 20)), 400
    log("security", "Full encrypted backup downloaded%s" % (" (without the artwork folder: too large)" if left else ""), "warn")
    backups.record("full", True, name + (". Your own artwork is too large to go in: copy the folder data/artwork too" if left else ""))   # prepared and sent: the file is saved by the browser, not on the server
    return Response(blob, mimetype="application/octet-stream", headers={"Content-Disposition": "attachment; filename=" + name})


@bp.post("/api/backups/import")
@admin_required
def backups_import():
    f = request.files.get("file")
    if not f:
        return jsonify(ok=False, msg="Choose a backup file"), 400
    # 0.8.13: preview=1 only opens the file and tells what it holds (accounts, admins this installation does not
    # have, integration addresses that would change), before the password is asked; it changes nothing
    preview = request.form.get("preview") == "1"
    if not preview:
        denied = _confirm(request.form, "restore a full backup")
        if denied:
            return denied
    from .auth import failed, owner, throttled
    secret_given = bool((request.form.get("master_key") or "").strip() or request.form.get("passphrase"))
    if secret_given:   # an old master key or a 0.2.0 passphrase is a secret too: limited like a password
        wait = throttled(owner())
        if wait:
            return jsonify(ok=False, msg=wait), 429
    left = []
    try:
        saved = backups.import_full(f.read(), request.form.get("master_key") or "", request.form.get("passphrase") or "", preview=preview, left=left)
    except backups.Busy as e:
        return jsonify(ok=False, msg=str(e)), 409
    except ValueError as e:   # our own plain messages (wrong key, not a backup, incomplete)
        # only the app's own ValueError texts are shown; a library's (bad padding, broken JSON...) stays in the log
        msg = str(e) if type(e) is ValueError else "Restore failed: the backup cannot be read (the log has the details)"
        if secret_given and ("master key" in msg or "passphrase" in msg):
            failed(owner(), "backup key or passphrase")
        log("security", "Full backup %s refused: %s" % ("preview" if preview else "restore", describe(e)), "warn")
        if not preview:
            backups.record("import", False, msg)
        return jsonify(ok=False, msg=msg), 400
    except backups.HalfDone as e:
        log("security", "Full backup restored only in part: %s" % describe(e.__cause__ or e), "error")
        return jsonify(ok=False, msg=str(e)), 500
    except (sqlite3.Error, MasterKeyError, OSError) as e:
        log("security", "Full backup %s failed: %s" % ("preview" if preview else "restore", describe(e)), "error")
        msg = "no space left on the disk. Nothing was changed" if getattr(e, "errno", None) == 28 else "the backup cannot be read, or the disk refused it (the log has the details). Nothing was changed"
        if not preview:
            try:
                backups.record("import", False, msg[0].upper() + msg[1:] + ".")
            except OSError:   # the same full disk
                pass
        return jsonify(ok=False, msg="Restore failed: " + msg), 400
    if preview:
        return jsonify(ok=True, preview=saved)
    log("security", "Full backup restored (previous state saved as %s)%s" % (saved, ". Not taken from it, to be set by hand: " + ", ".join(left) if left else ""), "warn")
    backups.record("import", True, f.filename or "")
    return jsonify(ok=True, saved_as=saved, left=left)


# --------------------------------------------------------------------------
# 0.7.4: a user's own AI server on the home network (aikeys.py). Only a request that exists can be decided: an admin
# never opens a host for a user who did not ask for it, and an approval is for that user, host and port only.
# --------------------------------------------------------------------------
@bp.get("/api/ai-hosts")
@admin_required
def ai_hosts_list():
    from . import aikeys
    return jsonify(hosts=aikeys.hosts())


@bp.post("/api/ai-hosts/decide")
@admin_required
def ai_hosts_decide():
    from . import aikeys
    from .auth import current_user
    b = body()
    allow = b.get("allow") is True
    port = whole(b.get("port"), None, 1, 65535)
    if port is None:
        return jsonify(ok=False, msg="Request not found"), 404
    who, host = str(b.get("owner") or "")[:64], str(b.get("host") or "")[:255]
    if allow:   # opening a host of your network: your password (and code) again
        problem = reauth_problem(b, "allow an AI server on your network")
        if problem:
            return jsonify(ok=False, msg=problem, reauth=True), 403
    if not aikeys.decide(who, host, port, allow, current_user()["username"]):
        return jsonify(ok=False, msg="Request not found"), 404
    return jsonify(ok=True, hosts=aikeys.hosts())


@bp.post("/api/ai-hosts/remove")
@admin_required
def ai_hosts_remove():
    """A refused request leaves the list (an allowed one must be revoked first)."""
    from . import aikeys
    b = body()
    port = whole(b.get("port"), None, 1, 65535)
    if port is None:
        return jsonify(ok=False, msg="Request not found"), 404
    if not aikeys.remove_host(str(b.get("owner") or "")[:64], str(b.get("host") or "")[:255], port):
        return jsonify(ok=False, msg="Request not found"), 404
    log("security", "Refused AI server request removed: %s:%d of %s" % (b.get("host"), port, str(b.get("owner"))[:64]))
    return jsonify(ok=True, hosts=aikeys.hosts())
