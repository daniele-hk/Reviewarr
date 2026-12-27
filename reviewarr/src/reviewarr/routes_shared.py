"""0.9.7 the reviews people of this Reviewarr share with each other (shared.py): reading one, its author's photo, and the
two switches (each user's own for new reviews, the admin's for everybody). Sharing itself is part of saving a review and
of My reviews › Select (routes.py)."""
from flask import Blueprint, Response, jsonify, request

from . import comments, shared
from .auth import admin_required, is_admin, owner, too_often
from .db import get_prefs, set_prefs
from .logs import log
from .settings import update_section
from .util import json_body

bp = Blueprint("shared", __name__)


@bp.get("/api/shared/<sid>")
def shared_get(sid):
    """One shared review. The same 404 whether it never was, is private again, or the admin switched it off.
    0.9.8: one with spoilers, or with no answer about them, comes without its words until the reader asks for them (?open=1)."""
    r = shared.one(sid)
    if not r:
        return jsonify(ok=False, msg="This review is not shared any more"), 404
    from .library import find, img_url
    from .routes_me import has_photo
    item = find(r["plex_key"], r["ref"])   # as the reader sees the title: the library, or one they added themselves
    if item and item["ref"] != r["ref"]:
        item = find(None, r["ref"])
    mine = r["name"].lower() == owner().lower()
    covered = r["spoilers"] != "no" and not mine and request.args.get("open") != "1"
    if covered:
        r = dict(r, title="", body="")
    return jsonify(ok=True, mine=mine, covered=covered, photo=has_photo(r["name"]), key=item["key"] if item else "",
                   poster=img_url(item) if item else "", label=item["label"] if item else r["label"],
                   **{k: r[k] for k in ("sid", "name", "level", "title", "body", "rating", "created", "updated", "spoilers")})


@bp.get("/api/shared/photo/<name>")
def shared_photo(name):
    """The photo of who shares a review or their ratings: the same 404 for everybody else, user or not."""
    from .routes_me import send_photo
    return send_photo(name) if len(name) <= 40 and shared.seen(name) else Response(status=404)


@bp.get("/api/shared/<sid>/comments")
def comments_get(sid):
    """The comments under a shared review: for who can read the review."""
    try:
        return jsonify(ok=True, items=comments.listing(sid, owner(), is_admin()))
    except comments.Refused as e:
        return jsonify(ok=False, msg=str(e)), e.code


@bp.post("/api/shared/<sid>/comments")
def comments_add(sid):
    """A comment, or the answer to one of the same review ({text, spoiler, parent})."""
    if too_often("comment", 20, 600):
        return jsonify(ok=False, msg="Too many comments at once: wait a few minutes"), 429
    try:
        b = json_body()
        comments.add(sid, owner(), b.get("text"), b.get("spoiler", False), b.get("parent", 0))
        return jsonify(ok=True, items=comments.listing(sid, owner(), is_admin()))
    except comments.Refused as e:
        return jsonify(ok=False, msg=str(e)), e.code


@bp.get("/api/shared/<sid>/comments/<int:cid>/words")
def comments_words(sid, cid):
    """The words of a comment marked as a spoiler, when the reader uncovers it."""
    if cid >= 2 ** 53:
        return jsonify(ok=False, msg="Comment not found"), 404
    try:
        return jsonify(ok=True, body=comments.words(sid, cid))
    except comments.Refused as e:
        return jsonify(ok=False, msg=str(e)), e.code


@bp.post("/api/shared/<sid>/comments/<int:cid>")
def comments_edit(sid, cid):
    """The words and the spoiler mark of a comment ({text, spoiler}): only by who wrote it."""
    if cid >= 2 ** 53:
        return jsonify(ok=False, msg="Comment not found"), 404
    if too_often("comment-edit", 30, 600):
        return jsonify(ok=False, msg="Too many changes at once: wait a few minutes"), 429
    b = json_body()
    try:
        comments.edit(sid, cid, owner(), b.get("text"), b.get("spoiler"))
        return jsonify(ok=True, items=comments.listing(sid, owner(), is_admin()))
    except comments.Refused as e:
        return jsonify(ok=False, msg=str(e)), e.code


@bp.post("/api/shared/<sid>/comments/<int:cid>/delete")
def comments_delete(sid, cid):
    """By who wrote it, or by an admin."""
    if cid >= 2 ** 53:
        return jsonify(ok=False, msg="Comment not found"), 404
    try:
        who = comments.remove(sid, cid, owner(), is_admin())
        if who.lower() != owner().lower():
            log("app", "%s deleted a comment of %s" % (owner(), who))
        try:
            return jsonify(ok=True, items=comments.listing(sid, owner(), is_admin()))
        except comments.Refused:   # deleted, on a review that cannot be read any more
            return jsonify(ok=True, items=[])
    except comments.Refused as e:
        return jsonify(ok=False, msg=str(e)), e.code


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


@bp.post("/api/me/share-ratings")
def share_ratings():
    """All of this user's ratings, given and to come, seen by the others or by nobody. The reviews keep their own choice."""
    v = json_body().get("on")
    if not isinstance(v, bool):
        return jsonify(ok=False, msg="Say on or off"), 400
    p = get_prefs(owner())
    p["share_ratings"] = v
    set_prefs(owner(), p)
    return jsonify(ok=True, share_ratings=v)


@bp.post("/api/settings/people")
@admin_required
def settings_people():
    v = json_body().get("reviews")
    if not isinstance(v, bool):
        return jsonify(ok=False, msg="Say on or off"), 400
    update_section("people", reviews=v)
    log("app", "Reviews shared between users switched %s" % ("on" if v else "off"))
    return jsonify(ok=True, reviews=v)
