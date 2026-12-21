"""0.9.1 The year in review (recap.py). A user gets only their own year (owner()), an admin's too: there is no way to ask
for another person's. The whole house, for admins only, is made of totals without names."""
from datetime import date

from flask import Blueprint, jsonify, request

from . import diary, recap
from .auth import admin_required, is_admin, owner, too_often
from .util import whole

bp = Blueprint("recap", __name__)


def _asked():
    """The year of ?year=, or None when it is not one."""
    return whole(request.args.get("year"), None, 1900, date.today().year)


@bp.get("/api/recap")
def recap_year():
    y = _asked()
    if y is None:
        return jsonify(ok=False, msg="Invalid year"), 400
    if not is_admin() and not recap.opened(y):   # admins may look before: a preview
        return jsonify(ok=False, msg="Your %d opens on 25 December" % y), 404
    if too_often("recap", 60, 60):
        return jsonify(ok=False, msg="Too many requests at once. Wait a moment."), 429
    book = diary.Book(owner())
    there = recap.years(book, is_admin())
    if y not in there:
        return jsonify(ok=False, msg="There is too little in %d to tell a year" % y), 404
    return jsonify(ok=True, year=y, years=there, early=not recap.opened(y), live=y == book.today.year, pages=recap.Year(book, y).all())


@bp.get("/api/recap/house")
@admin_required
def recap_house():
    y = _asked()
    if y is None:
        return jsonify(ok=False, msg="Invalid year"), 400
    return jsonify(ok=True, year=y, **recap.house(y))
