"""0.9.7 the reviews people of this Reviewarr share with each other (shared.py): reading one, its author's photo, and the
two switches (each user's own for new reviews, the admin's for everybody). Sharing itself is part of saving a review and
of My reviews › Select (routes.py)."""
from flask import Blueprint, Response, jsonify

from . import shared
from .auth import admin_required, owner
from .db import get_prefs, set_prefs
from .logs import log
from .settings import update_section
from .util import json_body

bp = Blueprint("shared", __name__)


@bp.get("/api/shared/<sid>")
def shared_get(sid):
    """One shared review, whole. The same 404 whether it never was, is private again, or the admin switched it off."""
    r = shared.one(sid)
    if not r:
        return jsonify(ok=False, msg="This review is not shared any more"), 404
    from .library import find, img_url
    from .routes_me import has_photo
    item = find(r["plex_key"], r["ref"])   # as the reader sees the title: the library, or one they added themselves
    if item and item["ref"] != r["ref"]:
        item = find(None, r["ref"])
    return jsonify(ok=True, mine=r["name"].lower() == owner().lower(), photo=has_photo(r["name"]), key=item["key"] if item else "",
                   poster=img_url(item) if item else "", label=item["label"] if item else r["label"],
                   **{k: r[k] for k in ("sid", "name", "level", "title", "body", "rating", "created", "updated", "spoilers")})


@bp.get("/api/shared/<sid>/photo")
def shared_photo(sid):
    """The author's photo, only through a review they shared: /api/avatar/<name> still tells nothing about the others."""
    from .routes_me import send_photo
    r = shared.one(sid)
    return send_photo(r["name"]) if r else Response(status=404)


@bp.post("/api/me/share-new")
def share_new():
    """Who reads the reviews this user writes from now on. The ones already written never change."""
    v = json_body().get("on")
    if not isinstance(v, bool):
        return jsonify(ok=False, msg="Say on or off"), 400
    p = get_prefs(owner())
    p["share_new"] = v
    set_prefs(owner(), p)
    return jsonify(ok=True, share_new=v)


@bp.post("/api/settings/people")
@admin_required
def settings_people():
    v = json_body().get("reviews")
    if not isinstance(v, bool):
        return jsonify(ok=False, msg="Say on or off"), 400
    update_section("people", reviews=v)
    log("app", "Reviews shared between users switched %s" % ("on" if v else "off"))
    return jsonify(ok=True, reviews=v)
