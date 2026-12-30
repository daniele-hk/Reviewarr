"""0.8.10 Tracearr: the routes. Every one is for admins only (admin_required): the viewing history source, Tracearr's
options and sync, who watched a title on the servers, and the account alerts. Tracearr is only read (GET), through
tracearr.tr_get (util.urlopen / netguard, the configured address, the key from secretbox)."""
import threading

from flask import Blueprint, jsonify, request

from . import invites, srvpeople, tracearr
from .auth import admin_required, current_user, failed, get_user, invite_links, outbound, public_base, reauth_problem, throttled, too_often
from .library import lib
from .logs import log
from .settings import update_section
from .util import json_body

bp = Blueprint("tracearr", __name__)


@bp.post("/api/watch/source")
@admin_required
def watch_source():
    """Tautulli or Tracearr, never both: the history of the old source is cleared and read again from the new one."""
    if too_often("watch-source", 10, 3600):
        return jsonify(ok=False, msg="Too many changes: try again later"), 429
    ok, msg = tracearr.switch(str(json_body().get("source") or ""), current_user()["username"])
    return (jsonify(ok=True, source=tracearr.source()), 200) if ok else (jsonify(ok=False, msg=msg), 400)


@bp.get("/api/history/import")
@admin_required
def history_import_preview():
    """0.8.13: what an import of Tracearr's or Tautulli's plays would copy, person by person (nothing is asked of them:
    the copy Reviewarr keeps)."""
    from . import history
    return jsonify(ok=True, **history.preview())


@bp.post("/api/history/import")
@admin_required
def history_import():
    """Copy the plays of the people picked into Reviewarr's own history ({map: {person id: username}, confirm: true,
    stop: bool}). Two confirmations in the page; the body must say confirm."""
    from . import history
    b = json_body()
    if b.get("confirm") is not True or not isinstance(b.get("map"), dict) or len(b["map"]) > 2000:
        return jsonify(ok=False, msg="Invalid request"), 400
    if too_often("history-import", 6, 3600):
        return jsonify(ok=False, msg="Too many imports: try again later"), 429
    by = current_user()["username"]
    try:
        res = history.run_import(b["map"], by, shared=b.get("shared") is True)
    except history.Shared as e:
        return jsonify(ok=False, need="shared", msg=str(e)), 409
    except ValueError as e:
        return jsonify(ok=False, msg=str(e)), 400
    if b.get("stop") is True:
        tracearr.switch("none", by)
    return jsonify(ok=True, source=tracearr.source(), **res)


@bp.post("/api/history/import/undo")
@admin_required
def history_import_undo():
    from . import history
    if json_body().get("confirm") is not True:
        return jsonify(ok=False, msg="Invalid request"), 400
    return jsonify(ok=True, removed=history.undo(current_user()["username"]))


@bp.get("/api/users/history-accounts")
@admin_required
def users_history_accounts():
    """0.8.13: each Reviewarr user's viewing history accounts (found by themselves or given by hand),
    and the accounts with plays that are nobody's yet."""
    from . import history
    return jsonify(ok=True, **history.accounts_view())


@bp.post("/api/users/history-accounts")
@admin_required
def users_history_accounts_set():
    """{username, add: id} or {username, remove: id}: an account given to a user by hand, or taken back."""
    from . import history
    b = json_body()
    name, by = str(b.get("username") or "")[:64], current_user()["username"]
    try:
        if b.get("add"):
            history.add_account(name, str(b["add"])[:160], by)
        elif b.get("remove"):
            if not history.remove_account(name, str(b["remove"])[:160], by):
                return jsonify(ok=False, msg="Only an account given by hand can be taken back here"), 400
        else:
            return jsonify(ok=False, msg="Invalid request"), 400
    except ValueError as e:
        return jsonify(ok=False, msg=str(e)), 400
    from .tautulli import reset_counts
    reset_counts()
    return jsonify(ok=True, **history.accounts_view())


@bp.post("/api/tracearr/config")
@admin_required
def tracearr_config():
    b = json_body()
    uid = str(b.get("user_id") or "").strip().lower()
    if uid and not tracearr.UUID.fullmatch(uid):
        return jsonify(ok=False, msg="Invalid user"), 400
    update_section("tracearr", user_id=uid, scan_on_new=bool(b.get("scan_on_new")), alerts_notify=bool(b.get("alerts_notify")))
    log("app", "Tracearr settings changed: %s, scan on new titles %s" % ("the history of one person" if uid else "everybody's history", "on" if b.get("scan_on_new") else "off"))
    return jsonify(ok=True, tracearr=tracearr.info())


@bp.post("/api/tracearr/test")
@admin_required
@outbound
def tracearr_test():
    if not tracearr.tracearr_on():
        return jsonify(ok=False, msg="Set the Tracearr address and API key first"), 400
    return jsonify(tracearr.test())


@bp.post("/api/tracearr/sync")
@admin_required
def tracearr_sync():
    if tracearr.source() != "tracearr":
        return jsonify(ok=False, msg="Choose Tracearr for the viewing history first"), 400
    full = bool(json_body().get("full"))

    def run():
        try:
            tracearr.sync(full)
            tracearr.check_alerts()
        except tracearr.TracearrError:
            pass
    threading.Thread(target=run, daemon=True).start()
    return jsonify(ok=True)


@bp.get("/api/tracearr/media")
@admin_required
def tracearr_media():
    """A title page's "On the server" (admins): copies and who watched it, read from Tracearr now (0.8.16: or who
    watched it from the Tautulli plays already read)."""
    if tracearr.source() not in ("tracearr", "tautulli"):
        return jsonify(ok=False, msg="Neither Tracearr nor Tautulli is the viewing history source"), 400
    key = str(request.args.get("key") or "")[:40]
    item = (lib.get("items") or {}).get(key)
    if not item:
        return jsonify(ok=False, msg="Not found"), 404
    if item.get("level") in ("season", "episode") and item.get("show_key"):
        item = (lib.get("items") or {}).get(item["show_key"]) or item
    if tracearr.source() == "tautulli":
        from . import tautulli
        return jsonify(tautulli.on_server(item, str(request.args.get("window") or "all_time")))
    return jsonify(tracearr.on_server(item, str(request.args.get("window") or "all_time")))


@bp.get("/api/tracearr/alerts")
@admin_required
def tracearr_alerts():
    """Library care › Account alerts: the newest 50 (open, done or all), never the IP address or the raw evidence."""
    state = request.args.get("state") if request.args.get("state") in ("open", "done", "all") else "open"
    return jsonify(tracearr.alerts(state))


# ---------------------------------------------------------------- invites and the import (invites.py)
@bp.post("/api/auth/invite/check")
def invite_check():
    """Anyone with the link: whose invite it is (to greet them). Throttled like a sign-in."""
    wait = throttled("(invite)")
    if wait:
        return jsonify(ok=False, msg=wait), 429
    name = invites.who(json_body().get("token"))
    if not name:
        failed("(invite)", "invite link")
        return jsonify(ok=False, msg="This invite is not valid any more: ask an admin for a new one"), 404
    return jsonify(ok=True, username=name)


@bp.post("/api/auth/invite")
def invite_accept():
    """Anyone with the link: choose the password of the invited account (once). Then they sign in as usual."""
    wait = throttled("(invite)")
    if wait:
        return jsonify(ok=False, msg=wait), 429
    b = json_body()
    ok, res = invites.accept(b.get("token"), str(b.get("password") or ""))
    if not ok:
        if "invite" in res:
            failed("(invite)", "invite link")
        return jsonify(ok=False, msg=res), 400
    return jsonify(ok=True, username=res)


@bp.post("/api/users/invite")
@admin_required
def users_invite():
    """A new invite link for a user (the old one stops working); asks the admin's own password, like a temporary one."""
    b = json_body()
    problem = reauth_problem(b, "invite link")
    if problem:
        return jsonify(ok=False, msg=problem, reauth=True), 403
    target = get_user(str(b.get("username") or "").strip()[:64])
    if not target:
        return jsonify(ok=False, msg="User not found"), 404
    token = invites.create(target["username"], current_user()["username"])
    if not token:
        return jsonify(ok=False, msg="User not found"), 404
    from .logs import log
    log("security", "Invite link made for %s" % target["username"], "warn")
    return jsonify(ok=True, link=public_base() + "/#/invite/" + token, links=invite_links(token), hours=invites.HOURS)


@bp.get("/api/users/server-people")
@admin_required
def server_people():
    """0.9.7: who has an account on the media servers (srvpeople.py), read now."""
    me = current_user()["username"]
    if too_often("server-people:" + me.lower(), 6, 60):
        return jsonify(ok=False, msg="Too many reads at once: try again in a minute"), 429
    return jsonify(ok=True, **srvpeople.read(me))


@bp.post("/api/users/server-import")
@admin_required
def server_import():
    """0.9.7: makes the users the admin reviewed, always with the normal role. No password, as for inviting one
    normal user (the maintainer's choice, 2026-12-26); deleting users, new admins and roles keep asking it."""
    b = json_body()
    res = srvpeople.create(current_user()["username"], b.get("people"))
    if res is None:
        return jsonify(ok=False, msg="Choose from 1 to %d people" % srvpeople.MAX_IMPORT), 400
    if res == {}:
        return jsonify(ok=False, msg="The list is too old: close this window and read the servers again"), 409
    return jsonify(ok=True, results=res)


@bp.get("/api/users/tracearr-people")
@admin_required
def tracearr_people():
    if not tracearr.tracearr_on():
        return jsonify(ok=False, msg="Set up Tracearr first"), 400
    try:
        rows = invites.people()
    except tracearr.TracearrError as e:
        return jsonify(ok=False, msg=str(e)), 502
    return jsonify(ok=True, people=rows, mailer=bool(invites.mailer(current_user()["username"])), max=invites.MAX_IMPORT)


@bp.post("/api/users/tracearr-import")
@admin_required
@outbound
def tracearr_import():
    """Creates the people the admin ticked as users (role user) with an invite each. No password, as server_import."""
    b = json_body()
    picks = [p for p in (b.get("people") or []) if isinstance(p, dict)] if isinstance(b.get("people"), list) else []
    if not picks:
        return jsonify(ok=False, msg="Tick at least one person"), 400
    if len(picks) > invites.MAX_IMPORT:
        return jsonify(ok=False, msg="At most %d people at a time" % invites.MAX_IMPORT), 400
    if not tracearr.tracearr_on():
        return jsonify(ok=False, msg="Set up Tracearr first"), 400
    res = invites.import_people(current_user()["username"], picks, bool(b.get("email")), public_base())
    return jsonify(ok=True, results=res)
