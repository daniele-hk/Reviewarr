"""0.8.9 Library care: the routes. Everything that reads or changes Library care is for admins only
(admin_required); the settings and rules are locked behind Edit (reauth_problem, then 15 minutes for that sign-in).
Two routes are for every signed-in user: Spotlight › Leaving soon and "I'm still watching" (only who asked)."""
from flask import Blueprint, jsonify

from . import care
from .auth import admin_required, is_admin, owner, reauth_problem, too_often
from .logs import log
from .settings import change_section
from .util import json_body

bp = Blueprint("care", __name__)


def _ref(v):
    v = str(v or "")
    return v if len(v) <= 12 and v[:1] in ("r", "a") and v[1:].isdigit() else ""


def _locked(b, action):
    """None when this admin may change settings / rules now: unlocked by Edit, or, the very first time, the password
    sent with the save. Otherwise (response, code)."""
    if care.unlocked():
        return None
    if not care.settings().get("setup"):
        problem = reauth_problem(b, action)
        if problem:
            return jsonify(ok=False, msg=problem, reauth=True), 403
        care.unlock()
        return None
    return jsonify(ok=False, msg="Locked: press Edit and confirm with your password", locked=True), 403


@bp.get("/api/care")
@admin_required
def care_overview():
    return jsonify(ok=True, **care.overview())


@bp.get("/api/care/history")
@admin_required
def care_history():
    return jsonify(ok=True, items=care.history())


@bp.post("/api/care/unlock")
@admin_required
def care_unlock():
    problem = reauth_problem(json_body(), "edit Library care")
    if problem:
        return jsonify(ok=False, msg=problem), 403
    log("security", "Library care opened for changes")
    return jsonify(ok=True, seconds=care.unlock())


@bp.post("/api/care/lock")
@admin_required
def care_lock():
    care.lock_again()
    return jsonify(ok=True)


@bp.post("/api/care/settings")
@admin_required
def care_settings():
    b = json_body()
    refused = _locked(b, "set up Library care")
    if refused:
        return refused
    vals, err = care.clean_settings(b)
    if err:
        return jsonify(ok=False, msg=err), 400

    def change(s):   # 0.9.8: only these: a rule saved by another admin meanwhile stays as they left it
        s.update(vals, setup=True, rules=s.get("rules") or [dict(r) for r in care.DEFAULT_RULES])
    change_section("care", change)
    log("security", "Library care settings: run at %02d:00, preview only %s, ask first %s, guard %s (%d%%)" % (
        vals["hour"], "on" if vals["preview_only"] else "off", "on" if vals["ask_first"] else "off", "on" if vals["guard"] else "off", vals["guard_pct"]))
    return jsonify(ok=True)


@bp.post("/api/care/rules")
@admin_required
def care_rule_save():
    b = json_body()
    refused = _locked(b, "change the rules of Library care")
    if refused:
        return refused

    def change(s):
        old = s.get("rules") or [dict(r) for r in care.DEFAULT_RULES]
        rule, err = care.clean_rule(b.get("rule") if isinstance(b.get("rule"), dict) else {}, old)
        if not err:
            known = rule["id"] in [r["id"] for r in old]
            s.update(rules=[rule if r["id"] == rule["id"] else r for r in old] + ([] if known else [rule]), setup=True)
        return rule, err
    rule, err = change_section("care", change)
    if err:
        return jsonify(ok=False, msg=err), 400
    log("security", "Library care rule \"%s\": %s" % (rule["name"], rule["state"]))
    return jsonify(ok=True, id=rule["id"])


@bp.post("/api/care/rules/<int:rid>/delete")
@admin_required
def care_rule_delete(rid):
    refused = _locked(json_body(), "change the rules of Library care")
    if refused:
        return refused

    def change(s):
        old = s.get("rules") or [dict(r) for r in care.DEFAULT_RULES]
        r = next((r for r in old if r["id"] == rid), None)
        if r and not r.get("builtin"):
            s["rules"] = [x for x in old if x["id"] != rid]
        return r
    r = change_section("care", change)
    if not r:
        return jsonify(ok=False, msg="Rule not found"), 404
    if r.get("builtin"):
        return jsonify(ok=False, msg="A built-in rule can only be switched off"), 400
    log("security", "Library care rule \"%s\" removed" % r["name"])
    return jsonify(ok=True)


@bp.post("/api/care/preview")
@admin_required
def care_preview():
    if too_often("care-preview", 6, 60):
        return jsonify(ok=False, msg="Wait a minute"), 429
    return jsonify(ok=True, **care.run(preview=True))


@bp.post("/api/care/plan")
@admin_required
def care_plan():
    b = json_body()
    ref = _ref(b.get("ref"))
    err = care.set_plan(owner(), ref, b.get("mode"), b.get("days")) if ref else "Title not found"
    if err:
        return jsonify(ok=False, msg=err), 404 if err == "Title not found" else 400
    return jsonify(ok=True)


@bp.post("/api/care/spare")
@admin_required
def care_spare():
    ref = _ref(json_body().get("ref"))
    err = care.spare(owner(), ref) if ref else "Title not found"
    if err:
        return jsonify(ok=False, msg=err), 404
    return jsonify(ok=True)


@bp.post("/api/care/date")
@admin_required
def care_date():
    b = json_body()
    ref = _ref(b.get("ref"))
    err = care.move_date(owner(), ref, b.get("day")) if ref else "Title not found"
    if err:
        return jsonify(ok=False, msg=err), 404 if err == "Title not found" else 400
    return jsonify(ok=True)


def _many(b, n, total):
    """The big batch guard for a delete by hand: None when it may start (then care.end_by_hand(owner(), n) at the end),
    or the answer that asks for the password."""
    if care.start_by_hand(owner(), n, total):
        return None
    problem = reauth_problem(b, "delete %d title%s at once" % (n, "" if n == 1 else "s"))
    if problem:
        return jsonify(ok=False, msg=problem, guard=True, count=n), 403
    care.confirmed(owner())
    care.start_by_hand(owner(), n, total, sure=True)
    return None


@bp.post("/api/care/delete")
@admin_required
def care_delete():
    """Delete now (one title or a selection) and Delete in Leaving soon. A confirmation in the page; the password too
    when it is a big batch (the guard)."""
    b = json_body()
    raw = b.get("refs")
    if not isinstance(raw, list) or not raw or len(raw) > 5000:
        return jsonify(ok=False, msg="Choose the titles"), 400
    refs = list(dict.fromkeys(r for r in (_ref(x) for x in raw) if r))
    if not refs or len(refs) != len(raw):
        return jsonify(ok=False, msg="Title not found"), 404
    if too_often("care-delete", 30, 60):
        return jsonify(ok=False, msg="Too many deletes at once: wait a minute"), 429
    ents = care.entities()
    if ents is None:
        return jsonify(ok=False, msg="Radarr / Sonarr could not be read: nothing was deleted"), 502
    known = {e["ref"] for e in ents}
    if any(r not in known for r in refs):
        return jsonify(ok=False, msg="Title not found"), 404
    refused = _many(b, len(refs), len(ents))
    if refused:
        return refused
    try:
        done, errors = care.delete_now(owner(), refs, "Delete now" if not b.get("leaving") else "Leaving soon", exclude=b.get("exclude") is True)
    finally:
        care.end_by_hand(owner(), len(refs))
    if errors and not done:
        return jsonify(ok=False, msg="Radarr / Sonarr gave an error: look there at what is left of these titles", errors=errors), 502
    return jsonify(ok=True, deleted=done, errors=errors)


@bp.get("/api/care/leaving")
def care_leaving():
    """Spotlight › Leaving soon (every signed-in user)."""
    return jsonify(ok=True, items=care.leaving_for(owner(), is_admin()))


@bp.post("/api/care/postpone")
def care_postpone():
    """I'm still watching: only who asked (or said Me too), once."""
    if too_often("care-postpone", 10, 60):
        return jsonify(ok=False, msg="Wait a minute"), 429
    ref = _ref(json_body().get("ref"))
    day, err = care.postpone(owner(), ref) if ref else (None, "Title not found")
    if err:
        return jsonify(ok=False, msg=err), 404 if err == "Title not found" else 409
    return jsonify(ok=True, due=day)


# ---------------------------------------------------------------- 0.8.10 On your servers: files and Delete (filedelete.py)
def _item(key):
    from .library import lib
    return (lib.get("items") or {}).get(str(key or "")[:40])


@bp.get("/api/title/files")
@admin_required
def title_files():
    """What Radarr / Sonarr know of a title's files (admins): path, size, video, audio, subtitles, profile."""
    from flask import request
    from . import filedelete
    item = _item(request.args.get("key"))
    if not item:
        return jsonify(ok=False, msg="Not found"), 404
    return jsonify(filedelete.details(item))


@bp.post("/api/title/delete")
@admin_required
def title_delete():
    """Delete from the title page (admins, once switched on in Settings with the password): through Radarr / Sonarr."""
    from . import filedelete
    b = json_body()
    item = _item(b.get("key"))
    if not item:
        return jsonify(ok=False, msg="Not found"), 404
    if not filedelete.enabled():
        return jsonify(ok=False, msg="Delete from title pages is off (Settings › Library)"), 403
    if too_often("title-delete", 10, 60):
        return jsonify(ok=False, msg="Too many deletes at once: wait a minute"), 429
    if not isinstance(b.get("seasons"), (list, type(None))):   # never "the whole series" by mistake
        return jsonify(ok=False, msg="Choose the seasons again"), 400
    if item.get("level") in ("season", "episode") and not b.get("seasons") and b.get("whole") is not True:   # 0.9.8: asked in words
        return jsonify(ok=False, msg="Choose the seasons, or the whole series"), 400
    expect = b.get("expect")
    if not isinstance(expect, dict) or not expect.get("app") or not expect.get("id"):   # 0.9.8: always what the window showed
        return jsonify(ok=False, msg=filedelete.CHANGED), 400
    ents = care.entities()
    refused = _many(b, 1, len(ents or []))
    if refused:
        return refused
    try:
        ok, msg = filedelete.delete(item, owner(), b.get("seasons") or [], b.get("exclude") is True, b.get("tell") is not False, expect=expect)
    finally:
        care.end_by_hand(owner(), 1)
    return (jsonify(ok=True), 200) if ok else (jsonify(ok=False, msg=msg), 400)


@bp.post("/api/settings/filedelete")
@admin_required
def settings_filedelete():
    """Switch Delete from title pages on (the admin's password) or off."""
    from . import filedelete
    b = json_body()
    on = b.get("on") is True
    if on:
        problem = reauth_problem(b, "switch on Delete from title pages")
        if problem:
            return jsonify(ok=False, msg=problem, reauth=True), 403
    filedelete.set_enabled(on, owner())
    return jsonify(ok=True, on=on)


@bp.get("/api/settings/filedelete")
@admin_required
def settings_filedelete_get():
    from . import filedelete
    return jsonify(ok=True, on=filedelete.enabled())
