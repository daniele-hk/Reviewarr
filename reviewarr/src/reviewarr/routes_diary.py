"""0.9.0 The Diary: its days, its pages and the user's own stickers (diary.py). Every route works on the signed-in user's
own data (owner()), an admin's included: there is no way to ask for another person's diary."""
from flask import Blueprint, Response, jsonify, request

from . import diary, recap
from .auth import is_admin, owner, too_often
from .routes_me import _kind, right_size
from .util import json_body

bp = Blueprint("diary", __name__)


@bp.get("/api/diary/days")
def diary_days():
    b = diary.Book(owner())
    return jsonify(days=b.days(), today=b.today.isoformat(), recaps=recap.years(b, is_admin()))   # 0.9.1: the years told (recap.py)


@bp.get("/api/diary/day")
def diary_day():
    """?d=2026-12-15 (more than once, up to MAX_DAYS): what each day holds, its curiosities and its saved page."""
    asked = [diary.parse_day(x) for x in request.args.getlist("d")[:diary.MAX_DAYS]]
    if not asked or None in asked:
        return jsonify(ok=False, msg="Invalid date"), 400
    asked = list(dict.fromkeys(asked))   # the same day once
    who = owner()
    b = diary.Book(who)
    quiet = {d: q for d, q, _t in b.days()}
    saved = diary.saved_pages(who, asked)
    return jsonify(days=[diary.day_view(b, d, quiet.get(d.isoformat(), 0), saved.get(d)) for d in asked])


@bp.post("/api/diary/page")
def diary_page():
    b = json_body()
    day, page = diary.parse_day(b.get("day")), diary.clean_page(b.get("page"))
    if not day:
        return jsonify(ok=False, msg="Invalid date"), 400
    if page is None:
        return jsonify(ok=False, msg="This page holds too much to be saved"), 400
    if too_often("diary", 240, 60):   # a month of new pages plus some arranging; a script cannot fill the disk
        return jsonify(ok=False, msg="Too many changes at once. Wait a moment."), 429
    if not diary.save_page(owner(), day, page):
        return jsonify(ok=False, msg=diary.room.FULL), 400
    return jsonify(ok=True)


@bp.get("/api/diary/words")
def diary_words():
    return jsonify(diary.words(owner()))


@bp.post("/api/diary/words")
def diary_words_save():
    """The whole list of the user's own words, and of the Diary's ones they took away."""
    b = json_body()
    if not isinstance(b.get("own"), list) or not isinstance(b.get("off"), list):
        return jsonify(ok=False, msg="Invalid words"), 400
    if len(b["own"]) > diary.MAX_WORDS:
        return jsonify(ok=False, msg="You have %d words already: remove one first" % diary.MAX_WORDS), 400
    if too_often("diary-words", 60, 60):
        return jsonify(ok=False, msg="Too many changes at once. Wait a moment."), 429
    return jsonify(ok=True, **diary.save_words(owner(), b["own"], b["off"]))


@bp.get("/api/diary/stickers")
def diary_stickers():
    return jsonify(stickers=diary.stickers(owner()), max=diary.MAX_STICKERS)


@bp.post("/api/diary/stickers")
def diary_sticker_add():
    """A small picture (the browser redraws it at 256 px first). Only JPG, PNG and WebP, told by their first bytes."""
    f = request.files.get("file")
    if not f:
        return jsonify(ok=False, msg="Choose an image"), 400
    data = f.read(diary.MAX_STICKER + 1)
    if len(data) > diary.MAX_STICKER:
        return jsonify(ok=False, msg="The sticker must be 100 KB or smaller"), 400
    kind = _kind(data)
    wrong = right_size(data, kind)
    if wrong:
        return jsonify(ok=False, msg=wrong), 400
    if too_often("sticker", 30, 60):
        return jsonify(ok=False, msg="Too many uploads at once. Wait a moment."), 429
    sid, err = diary.add_sticker(owner(), data, kind[1])
    if err:
        return jsonify(ok=False, msg=err), 400
    return jsonify(ok=True, id=sid, stickers=diary.stickers(owner()))


@bp.post("/api/diary/stickers/delete")
def diary_sticker_delete():
    sid = json_body().get("id")
    if not isinstance(sid, str) or not diary.STICKER_ID.fullmatch(sid) or not diary.delete_sticker(owner(), sid):
        return jsonify(ok=False, msg="Sticker not found"), 404
    return jsonify(ok=True, stickers=diary.stickers(owner()))


@bp.get("/api/diary/sticker/<sid>")
def diary_sticker(sid):
    row = diary.get_sticker(owner(), sid) if diary.STICKER_ID.fullmatch(sid) else None
    kind = _kind(bytes(row[1])) if row and isinstance(row[1], bytes) else None   # 0.9.8: told by its bytes, never by what the row says (a restored backup)
    if not kind:
        return Response(status=404)
    resp = Response(row[1], mimetype=kind[1])
    resp.headers["Cache-Control"] = "private, max-age=2592000"
    return resp
