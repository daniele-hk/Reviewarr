"""0.8.14 Tools › Ratings sync for every user: each user's own ratings export, compared with and copied to
the accounts that user linked, always with their own link (ratesync.py). Every route works on the signed-in user's own
data (owner()); nothing here reads or writes another user's file, ratings or accounts."""
import os

from flask import Blueprint, jsonify, request

from . import importer, ratesync
from .auth import is_admin, outbound, owner, too_often
from .library import lib
from .util import json_body, listing

bp = Blueprint("tools", __name__)
LEVELS = ("movie", "show", "season", "episode")


def _servers(v):
    """The servers the user keeps for this run: a list or 'plex,silo' (unknown names dropped); None = every one."""
    if v is None:
        return None
    names = v.split(",") if isinstance(v, str) else listing(v)
    return {s for s in names if isinstance(s, str) and s in ratesync.SERVERS}


def _ids():
    return {x for x in listing(json_body().get("ids")) if isinstance(x, str) and len(x) <= 200}


def _rating(v):
    if isinstance(v, bool):
        return None
    try:
        r = float(v)
    except (TypeError, ValueError):
        return None
    return r if 1 <= r <= 10 else None


def _dest(who):
    """The accounts the ratings go to, for the chips: [{server, name, detail}] (no key, no address)."""
    from . import ai
    th = ai.ai_prefs(who)
    tg = ratesync.targets(who, is_admin())
    out = []
    for s in ratesync.SERVERS:
        if s not in tg:
            continue
        detail = ("the server account" if tg[s] == "" else "your account") if s == "plex" else \
            "your profile" if s == "silo" else "Like from %d · Dislike up to %d" % (th["like_from"], th["dislike_upto"])
        out.append({"server": s, "name": ratesync.NAMES[s], "detail": detail})
    return out


@bp.get("/api/tools/csv")
def tools_csv():
    who = owner()
    m = ratesync.meta(who, is_admin())
    return jsonify(name=m.get("name", ""), at=m.get("at", ""), rows=len(ratesync.read_rows(who)) if m else 0,
                   source=ratesync.source(who) if m else "", servers=_dest(who))


@bp.post("/api/tools/upload")
def tools_upload():
    who = owner()
    f = request.files.get("file")
    if not f:
        return jsonify(ok=False, msg="No file received"), 400
    if too_often("ratesync-upload", 10, 60):
        return jsonify(ok=False, msg="Too many uploads: try again in a minute."), 429
    raw = f.read(importer.MAX_FILE + 1)
    if raw[:4] == b"PK\x03\x04":   # 0.8.18: the whole Letterboxd export (.zip): its ratings.csv
        if len(raw) > importer.MAX_FILE:
            return jsonify(ok=False, msg="The file is too large (at most 20 MB)"), 400
        try:
            raw = importer.ratings_csv_of_zip(raw)
        except importer.Refused as e:
            return jsonify(ok=False, msg=str(e)), 400
        if raw is None:
            return jsonify(ok=False, msg="No ratings.csv in this .zip (a Letterboxd export has one)"), 400
    _text, err = ratesync.check(raw)
    if err:
        return jsonify(ok=False, msg=err), 400
    name = os.path.basename(f.filename or "")[:100] or "ratings.csv"
    ratesync.store(who, raw, name)
    return jsonify(ok=True, rows=len(ratesync.read_rows(who)), name=name, source=ratesync.source(who))


@bp.post("/api/tools/remove")
def tools_remove():
    try:
        ratesync.remove(owner())
    except OSError:
        return jsonify(ok=False, msg="The file could not be removed: check the data folder"), 500
    return jsonify(ok=True)


@bp.get("/api/tools/sync")
@outbound
def tools_sync():
    who = owner()
    if not ratesync.meta(who, is_admin()) or not ratesync.read_rows(who):
        return jsonify(rows=[], need="csv", servers=_dest(who))
    if not lib["items"]:
        return jsonify(rows=[], need="scan", servers=_dest(who))
    rows, _tg, warn = ratesync.build(who, is_admin(), _servers(request.args.get("servers")))
    return jsonify(rows=rows, source=ratesync.source(who), warn=warn, servers=_dest(who))


@bp.post("/api/tools/apply")
@outbound
def tools_apply():
    who = owner()
    b = json_body()
    if too_often("ratesync-apply", 10, 60):
        return jsonify(ok=False, msg="Too many at once: try again in a minute."), 429
    if not ratesync.targets(who, is_admin()):
        return jsonify(ok=False, msg="Link one of the media servers in Settings › My servers first."), 400
    res = ratesync.apply(who, is_admin(), _ids(), _servers(b.get("servers")), b.get("only_watched", True) is not False)
    return jsonify(ok=True, **res)


def _skip_change(add):
    who = owner()
    ids = _ids()
    ratesync.set_skips(who, [r for r in ratesync.read_rows(who) if r["id"] in ids], add)
    return jsonify(ok=True)


@bp.post("/api/tools/skip")
def tools_skip():
    return _skip_change(True)


@bp.post("/api/tools/unskip")
def tools_unskip():
    return _skip_change(False)


@bp.get("/api/tools/unrated")
@outbound
def tools_unrated():
    who = owner()
    levels = {x for x in (request.args.get("levels") or "movie,show,season").split(",") if x in LEVELS}
    items, warn = ratesync.unrated(who, is_admin(), levels, _servers(request.args.get("servers")))
    return jsonify(items=items, warn=warn, servers=_dest(who))


@bp.post("/api/tools/rate")
@outbound
def tools_rate():
    from .library import status_of
    who = owner()
    b = json_body()
    item = lib["items"].get(str(b.get("key") or "")[:200])
    if item is None or item.get("manual") or item.get("external"):
        return jsonify(ok=False, msg="Title not found, run a scan"), 404
    rating = _rating(b.get("rating"))
    if rating is None:
        return jsonify(ok=False, msg="Rating must be between 1 and 10"), 400
    if b.get("only_watched", True) is not False and status_of(item) != "watched":
        return jsonify(ok=False, msg="You have not watched it"), 400
    if too_often("ratesync-rate", 60, 60):
        return jsonify(ok=False, msg="Too many at once: try again in a minute."), 429
    done, errors = ratesync.rate_one(who, is_admin(), item, rating, _servers(b.get("servers")))
    if not done and not errors:
        return jsonify(ok=False, msg="None of your servers has this title"), 400
    return jsonify(ok=bool(done), done=done, errors=errors, msg=" · ".join(errors))


@bp.post("/api/tools/use")
def tools_use():
    """The file's rating on your review in Reviewarr (or on your draft when there is no review yet)."""
    who = owner()
    rid = str(json_body().get("id") or "")[:200]
    row = next((r for r in ratesync.read_rows(who) if r["id"] == rid), None)
    if not row or not row["imdb"]:
        return jsonify(ok=False, msg="Not in your file"), 404
    item = next((i for i in lib["items"].values() if i.get("imdb") == row["imdb"] and i["level"] in ("movie", "show", "episode")), None)
    if item is None:
        return jsonify(ok=False, msg="Not in the library"), 404
    return jsonify(ok=True, rating=row["imdb_rating"], where=ratesync.use_on_review(who, item, row["imdb_rating"]))


# ---------------------------------------------------------------- 0.8.18 Library sync › Reviews
def _import_args():
    b = json_body()
    opts = importer.opts_of(b.get("options"))
    opts["edits"] = importer.edits_of(b.get("edits"))   # 0.8.19: the review titles changed in the list
    return importer.plan_of(b.get("plan")), opts


@bp.post("/api/import/read")
def import_read():
    """An export or any CSV, kept in memory for the signed-in user only (importer.py)."""
    who = owner()
    f = request.files.get("file")
    if not f:
        return jsonify(ok=False, msg="No file received"), 400
    if too_often("import-read", 10, 60):
        return jsonify(ok=False, msg="Too many uploads: try again in a minute."), 429
    raw = f.read(importer.MAX_FILE + 1)
    try:
        info = importer.read(who, raw, f.filename or "")
    except importer.Refused as e:
        return jsonify(ok=False, msg=str(e)), 400
    return jsonify(ok=True, **info)


@bp.post("/api/import/preview")
def import_preview():
    who = owner()
    if too_often("import-preview", 60, 60):
        return jsonify(ok=False, msg="Too many at once: try again in a minute."), 429
    plan, opts = _import_args()
    out = importer.preview(who, plan, opts)
    if out is None:
        return jsonify(ok=False, msg="Load the file again (it is kept for an hour)"), 404
    return jsonify(ok=True, **out)


@bp.post("/api/import/full")
def import_full():
    """The whole text of both reviews of one title already reviewed (the side by side's Read all)."""
    who = owner()
    if too_often("import-preview", 60, 60):
        return jsonify(ok=False, msg="Too many at once: try again in a minute."), 429
    plan, opts = _import_args()
    out = importer.full(who, plan, opts, str(json_body().get("id") or "")[:12])
    if out is None:
        return jsonify(ok=False, msg="Not found"), 404
    return jsonify(ok=True, **out)


@bp.get("/api/import/pending")
def import_pending():
    """The file loaded earlier and still kept (an hour), so the screen comes back after another tab."""
    if too_often("import-pending", 30, 60):
        return jsonify(ok=False, msg="Too many at once: try again in a minute."), 429
    info = importer.describe(owner())
    return jsonify(ok=bool(info), **(info or {}))


@bp.post("/api/import/start")
def import_start():
    who = owner()
    b = json_body()
    plan, opts = _import_args()
    policy = b.get("policy") if b.get("policy") in ("mine", "file", "both", "each") else "mine"   # 0.8.19: Keep both
    raw = b.get("choices") if isinstance(b.get("choices"), dict) else {}
    choices = {str(k)[:12]: v for k, v in list(raw.items())[:50000] if v in ("mine", "file", "both")}
    if too_often("import-start", 5, 600):
        return jsonify(ok=False, msg="Too many imports: try again in a few minutes."), 429
    if importer.pending(who) is None:
        return jsonify(ok=False, msg="Load the file again (it is kept for an hour)"), 404
    if not importer.start(who, plan, opts, policy, choices):
        return jsonify(ok=False, msg="An import is already running"), 409
    return jsonify(ok=True)


@bp.get("/api/import/status")
def import_status():
    return jsonify(importer.status(owner()))


@bp.post("/api/import/cancel")
def import_cancel():
    """Stops a running import (what is in stays) and forgets the loaded file."""
    importer.cancel(owner())
    return jsonify(ok=True)


@bp.post("/api/import/clear")
def import_clear():
    """Closes the report of the last import."""
    importer.forget_job(owner())
    return jsonify(ok=True)
