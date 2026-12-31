"""Personal settings of the signed-in user: interface preferences (per device type), accent colour, profile photo."""
import hashlib
import json
import os
import re
import secrets

from flask import Blueprint, Response, jsonify, request, send_file

from .auth import admin_required, current_user, is_admin, outbound, owner, too_often
from . import libfilters, shared
from .db import change_prefs, get_prefs
from .logs import log
from .util import DATA, json_body, mapping, text

bp = Blueprint("me", __name__)
ACCENTS = ("amber", "crimson", "violet", "ocean", "emerald", "rose", "teal")
HEX = re.compile(r"#[0-9a-f]{6}")   # 0.8.12: an accent of your own, as #rrggbb
# 0.8.12: mode, a theme for each mode, and two light-mode comforts; the token sets live in app.css
LOOK_MODES = ("system", "dark", "light")
DARK_THEMES = ("midnight", "black", "slate", "ember", "forest", "plum")
LIGHT_THEMES = ("paper", "linen", "harbor", "sage")
LOOK_DEFAULT = {"mode": "system", "dark": "midnight", "light": "paper", "glare": False, "white": False}


def clean_look(v):
    """The look a user picked, checked field by field; raises ValueError on anything unknown."""
    v = mapping(v)
    out = dict(LOOK_DEFAULT)
    for k, allowed in (("mode", LOOK_MODES), ("dark", DARK_THEMES), ("light", LIGHT_THEMES)):
        if k in v:
            if v[k] not in allowed:
                raise ValueError(k)
            out[k] = v[k]
    for k in ("glare", "white"):
        if k in v:
            if not isinstance(v[k], bool):
                raise ValueError(k)
            out[k] = v[k]
    return out


def valid_accent(a):
    return isinstance(a, str) and (a in ACCENTS or HEX.fullmatch(a) is not None)
DEVICES = ("desktop", "mobile")
AVATAR_DIR = os.path.join(DATA, "avatars")
MAGIC = {b"\xff\xd8\xff": ("jpg", "image/jpeg"), b"\x89PNG\r\n\x1a\n": ("png", "image/png")}
MAX_AVATAR = 2 * 1024 * 1024


def _clean_ui(ui, depth=0):
    """Only small, plain values (at most three levels): view modes, filters and sort orders."""
    if not isinstance(ui, dict) or depth > 2:
        return {}
    out = {}
    for k, v in list(ui.items())[:60]:
        if not isinstance(k, str) or len(k) > 40:
            continue
        if isinstance(v, (bool, int, float)) or (isinstance(v, str) and len(v) <= 80):
            out[k] = v
        elif isinstance(v, list):
            out[k] = [x for x in v[:20] if isinstance(x, (bool, int, float)) or (isinstance(x, str) and len(x) <= 40)]
        elif isinstance(v, dict):
            out[k] = _clean_ui(v, depth + 1)
    return out


TIME_FORMATS = ("auto", "24", "12")
DATE_FORMATS = ("auto", "dmy", "mdy", "dmy_num", "mdy_num", "iso")


@bp.get("/api/me/prefs")
def prefs_get():
    device = request.args.get("device") if request.args.get("device") in DEVICES else "desktop"
    p = get_prefs(owner())
    return jsonify(ui=(p.get("ui") or {}).get(device, {}), accent=p.get("accent") or "amber", accents=ACCENTS,
                   look=dict(LOOK_DEFAULT, **(p.get("look") or {})),
                   avatar=_avatar_path(owner()) is not None, regions=p.get("regions") or {"cinema": "", "digital": ""},
                   formats=p.get("formats") or {"time": "auto", "date": "auto"},
                   share_new=p.get("share_new"), share_ratings=p.get("share_ratings") is True, share_on=shared.on(),   # 0.9.7: who reads new reviews (None = never chosen: only me)
                   aud_src=libfilters.aud_sources(p.get("aud_src")), filters=p.get("filters") or [])


@bp.post("/api/me/prefs")
def prefs_set():
    b = json_body()
    who = owner()
    p, ui, device = {}, None, "desktop"   # what to write, all checked first
    if "ui" in b:
        device = text(b.get("device")) if text(b.get("device")) in DEVICES else "desktop"
        ui = _clean_ui(b["ui"])
        if len(json.dumps(ui)) > 16000:
            return jsonify(ok=False, msg="Too many preferences"), 400
    if "accent" in b:
        acc = b["accent"].lower() if isinstance(b["accent"], str) else None
        if not valid_accent(acc):
            return jsonify(ok=False, msg="Unknown colour"), 400
        p["accent"] = acc
    if "look" in b:
        try:
            p["look"] = clean_look(b.get("look"))
        except ValueError:
            return jsonify(ok=False, msg="Unknown look"), 400
    if "regions" in b:
        from .tmdb import COUNTRIES
        r = mapping(b.get("regions"))
        clean = {}
        for k in ("cinema", "digital"):
            v = str(r.get(k) or "").upper()
            if v and v not in COUNTRIES:
                return jsonify(ok=False, msg="Choose a country of the list"), 400
            clean[k] = v
        p["regions"] = clean
    if "formats" in b:   # 0.8.2: how dates and times are written for this user, on every device
        f = mapping(b.get("formats"))
        t, d = f.get("time", "auto"), f.get("date", "auto")
        if t not in TIME_FORMATS or d not in DATE_FORMATS:
            return jsonify(ok=False, msg="Unknown format"), 400
        p["formats"] = {"time": t, "date": d}
    if "recap_closed" in b:   # 0.9.6: the box of the year in review taken off Home, for that year, on every device
        y = b["recap_closed"]
        if isinstance(y, bool) or not isinstance(y, int) or not 2000 <= y <= 2100:
            return jsonify(ok=False, msg="Unknown year"), 400
        p["recap_closed"] = y
    if "aud_src" in b:   # 0.8.3: the source of "Audience rating" in each section of the library, on every device
        try:
            p["aud_src"] = libfilters.clean_aud(b.get("aud_src"))
        except ValueError:
            return jsonify(ok=False, msg="Unknown source"), 400
    if "filters" in b:   # 0.8.3: the user's custom filters of the library, checked piece by piece
        try:
            p["filters"] = libfilters.clean(b.get("filters"))
        except ValueError:
            return jsonify(ok=False, msg="This filter cannot be saved"), 400
    one, gone, full = None, text(b.get("filter_gone")), []
    if "filter" in b:   # 0.9.9: one filter added or changed (filter), or deleted (filter_gone): the others stay as they are now
        try:
            one = libfilters.clean_one(b.get("filter"))
        except ValueError:
            return jsonify(ok=False, msg="This filter cannot be saved"), 400

    def change(cur):
        if one or gone:
            rows = [f for f in cur.get("filters") or [] if f.get("id") != gone]
            if one and any(f.get("id") == one["id"] for f in rows):
                rows = [one if f.get("id") == one["id"] else f for f in rows]
            elif one:
                rows.append(one)
            if one and len(rows) > libfilters.MAX_FILTERS:
                full.append(True)
                return False
            cur["filters"] = rows
        cur.update(p)
        if ui is not None:
            cur["ui"] = dict(mapping(cur.get("ui")), **{device: ui})
    now_ = change_prefs(who, change)
    if full:
        return jsonify(ok=False, msg="%d filters at most: delete one first" % libfilters.MAX_FILTERS), 400
    return jsonify(ok=True, filters=now_.get("filters") or []) if one or gone else jsonify(ok=True)


def _avatar_base(name):
    return os.path.join(AVATAR_DIR, hashlib.sha256(("avatar:" + (name or "").lower()).encode()).hexdigest()[:24])


def _avatar_path(name):
    base = _avatar_base(name)
    for ext in ("jpg", "png", "webp"):
        if os.path.exists(base + "." + ext):
            return base + "." + ext
    return None


def picture_size(data):
    """(width, height) a JPG, PNG or WebP says it has, None when it is not really one."""
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
            return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
        if data[:2] == b"\xff\xd8":
            i = 2
            while i + 9 < len(data) and data[i] == 0xFF:
                mark = data[i + 1]
                if mark in range(0xC0, 0xD0) and mark not in (0xC4, 0xC8, 0xCC):
                    return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
                i += 1 if mark == 0xFF else 2 + int.from_bytes(data[i + 2:i + 4], "big")
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            if data[12:16] == b"VP8X":
                return int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
            if data[12:16] == b"VP8L" and data[20] == 0x2F:
                n = int.from_bytes(data[21:25], "little")
                return (n & 0x3FFF) + 1, (n >> 14 & 0x3FFF) + 1
            if data[12:16] == b"VP8 " and data[23:26] == b"\x9d\x01\x2a":
                return int.from_bytes(data[26:28], "little") & 0x3FFF, int.from_bytes(data[28:30], "little") & 0x3FFF
    except IndexError:
        pass
    return None


def right_size(data, kind):
    """What is wrong with the sides of a picture (_kind: its type), or ""."""
    size = picture_size(data) if kind else None
    if kind and kind[0] == "png" and data[12:16] != b"IHDR":
        size = (1, 1)   # no browser draws it: nothing to measure
    if not size:
        return "Use a JPG, PNG or WebP image"
    if not all(0 < n <= PHOTO_SIDE for n in size):
        return "The image has too many pixels: at most %d on a side" % PHOTO_SIDE
    return ""


PHOTO_SIDE = 4096   # the page sends at most 384: a small file can say it has thousands of pixels, for the browser of who looks


def _kind(data):
    for sig, kind in MAGIC.items():
        if data.startswith(sig):
            return kind
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ("webp", "image/webp")
    return None


@bp.post("/api/me/avatar")
def avatar_set():
    if not current_user():
        return jsonify(ok=False, msg="Create an account first: the photo belongs to a user"), 400
    f = request.files.get("file")
    if not f:
        return jsonify(ok=False, msg="Choose an image"), 400
    data = f.read(MAX_AVATAR + 1)
    if len(data) > MAX_AVATAR:
        return jsonify(ok=False, msg="The image must be 2 MB or smaller"), 400
    kind = _kind(data)
    wrong = right_size(data, kind)
    if wrong:
        return jsonify(ok=False, msg=wrong), 400
    if too_often("avatar", 20, 60):
        return jsonify(ok=False, msg="Too many photos at once: wait a minute"), 429
    os.makedirs(AVATAR_DIR, exist_ok=True)
    path = _avatar_base(owner()) + "." + kind[0]
    tmp = "%s.%s.tmp" % (path, secrets.token_hex(6))
    try:   # the old one goes only when the new one is there
        with open(tmp, "wb") as out:
            out.write(data)
        os.replace(tmp, path)
    except OSError:
        if os.path.exists(tmp):
            os.remove(tmp)
        return jsonify(ok=False, msg="The photo could not be saved, try again"), 500
    _remove_avatar(owner(), keep=kind[0])
    log("app", "Profile photo updated")
    return jsonify(ok=True)


def _remove_avatar(name, keep=""):
    ok = True
    for ext in ("jpg", "png", "webp"):   # all of them: two uploads at once may leave two
        old = _avatar_base(name) + "." + ext
        if ext != keep and os.path.exists(old):
            try:
                os.remove(old)
            except OSError:
                ok = False
    return ok


@bp.post("/api/me/avatar/delete")
def avatar_delete():
    if not _remove_avatar(owner()):
        return jsonify(ok=False, msg="Could not remove the photo, try again"), 500
    return jsonify(ok=True)


@bp.get("/api/avatar/<name>")
def avatar_get(name):
    """Your own photo; admins see everyone's (Settings › Users). Others get 404: no way to probe user names."""
    if name.lower() != owner().lower() and not is_admin():
        return Response(status=404)
    return send_photo(name)


def has_photo(name):
    return _avatar_path(name) is not None


def send_photo(name):
    """The photo of a user; who may ask is decided by the caller (avatar_get, routes_shared.py)."""
    path = _avatar_path(name[:40])
    if not path:
        return Response(status=404)
    ext = path.rsplit(".", 1)[1]
    resp = send_file(path, mimetype={"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}[ext], max_age=300)
    resp.headers["Content-Disposition"] = "inline"
    resp.headers["Cache-Control"] = "private, max-age=300"   # never in a cache shared by several people
    return resp


# -------------------------------------------------------------------------- 0.7.3: your own media server account

@bp.get("/api/me/media")
def media_get():
    """Your links (names, when read, a plain error), never a key or an address."""
    from . import ai, plex, silo
    from .medialinks import plex_key_of, public, silo_rater, thumb_servers
    who = owner()
    p = ai.ai_prefs(who)
    thumbs = sorted(thumb_servers(who))   # 0.8.13
    return jsonify(ok=True, push=p["push_rating"], push_watched=p["push_watched"],   # 0.8.13: Plex, and Silo with a key of the profile's own
                   can_push=bool((plex.configured() and (plex_key_of(who) or is_admin())) or (silo.configured() and silo_rater(who)) or thumbs),
                   thumbs=thumbs, dislike_upto=p["dislike_upto"], like_from=p["like_from"], plextv=_plextv(who), **public(who))


def _plextv(who):
    """0.8.15: the plex.tv permission of the watchlist, for the line under the Plex link (no key)."""
    from . import plexwl
    if not plexwl.plex_link(who):
        return None
    return {"allowed": bool(plexwl.key_of(who)), "waiting": plexwl.waiting(who), "list": plexwl.has_watchlist(who),
            "account": plexwl.plex_link(who)["account"]}


@bp.post("/api/me/plextv/start")
@outbound
def plextv_start():
    """Allow on plex.tv (Settings › My servers): a PIN; app.plex.tv opens in a new tab. Only the watchlist key, no list."""
    from . import plexwl
    from .auth import too_often
    if too_often("plextv-start", 6, 60):
        return jsonify(ok=False, msg="Too many tries: wait a minute"), 429
    try:
        out = plexwl.start(owner(), {"key_only": True})
    except plexwl.WatchlistError as e:
        return jsonify(ok=False, msg=str(e)), 400
    return jsonify(ok=True, **out)


@bp.post("/api/me/plextv/check")
@outbound
def plextv_check():
    """Asked every few seconds until plex.tv says yes (or the PIN expires)."""
    from . import plexwl
    from .auth import too_often
    from .logs import log
    who = owner()
    if too_often("plextv-check", 40, 60):
        return jsonify(ok=False, msg="Too many checks: wait a minute"), 429
    try:
        state, detail = plexwl.check(who)
    except plexwl.WatchlistError as e:
        return jsonify(ok=False, msg=str(e)), 400
    if state == "waiting":
        return jsonify(ok=True, waiting=True, left=detail)
    log("security", "Plex watchlist of %s allowed in My servers (plex.tv key kept)" % who)
    return jsonify(ok=True, waiting=False, account=detail["account"], count=detail["count"])


@bp.post("/api/me/plextv/cancel")
def plextv_cancel():
    from . import plexwl
    plexwl.cancel(owner())
    return jsonify(ok=True)


@bp.post("/api/me/plextv/remove")
@outbound
def plextv_remove():
    """Takes the permission away: the watchlist button stops writing on Plex (a linked Plex watchlist list too)."""
    from . import plexwl, watchlists
    who = owner()
    plexwl.drop_key(who)
    watchlists.forget(who)
    return jsonify(ok=True)


@bp.post("/api/me/media/jellyfin")
@outbound
def media_link_jellyfin():
    """Your Jellyfin name and password: sent to the admin's Jellyfin only, never kept. Wrong ones are counted like
    sign-ins (a counter of their own, so they never lock your Reviewarr sign-in)."""
    return _link_by_password("jellyfin")


@bp.post("/api/me/media/jellyfin/qc/start")
@outbound
def media_qc_start():
    """0.8.13 Link Jellyfin with a Quick Connect code (typed in Jellyfin, signed in there as yourself)."""
    from .medialinks import LinkError, start_qc
    try:
        return jsonify(ok=True, **start_qc(owner()))
    except LinkError as e:
        return jsonify(ok=False, msg=str(e), password=bool(getattr(e, "quick_connect_off", False))), 400


@bp.post("/api/me/media/jellyfin/qc/check")
@outbound
def media_qc_check():
    from .medialinks import LinkError, check_qc
    if too_often("link-check", 60, 60):   # the window asks every two seconds
        return jsonify(ok=False, msg="Too many checks at once: wait a minute"), 429
    try:
        state, detail = check_qc(owner())
    except LinkError as e:
        return jsonify(ok=False, msg=str(e)), 400
    if state == "waiting":
        return jsonify(ok=True, waiting=True, left=detail)
    return jsonify(ok=True, waiting=False, account=detail)


@bp.post("/api/me/media/jellyfin/qc/cancel")
def media_qc_cancel():
    from .medialinks import cancel_qc
    cancel_qc(owner())
    return jsonify(ok=True)


@bp.post("/api/me/media/silo/start")
@outbound
def media_silo_start():
    """0.8.13 Link Silo: a code to approve in Silo, signed in there as yourself (nothing is typed here)."""
    from .medialinks import LinkError, start_silo
    try:
        return jsonify(ok=True, **start_silo(owner()))
    except LinkError as e:
        return jsonify(ok=False, msg=str(e)), 400


@bp.post("/api/me/media/silo/check")
@outbound
def media_silo_check():
    """Asked every few seconds by the Link Silo window until the code is approved (or expires)."""
    from .medialinks import LinkError, check_silo
    if too_often("link-check", 60, 60):   # the window asks every two seconds
        return jsonify(ok=False, msg="Too many checks at once: wait a minute"), 429
    try:
        state, detail = check_silo(owner())
    except LinkError as e:
        return jsonify(ok=False, msg=str(e)), 400
    if state == "waiting":
        return jsonify(ok=True, waiting=True, left=detail)
    if state == "choose":
        return jsonify(ok=True, waiting=False, profiles=detail)
    return jsonify(ok=True, waiting=False, account=detail)


@bp.post("/api/me/media/silo/profile")
@outbound
def media_silo_profile():
    """The profile of your Silo account to link, when it has several."""
    from .medialinks import LinkError, choose_silo
    pid = json_body().get("profile")
    if not isinstance(pid, str) or not pid or len(pid) > 128:
        return jsonify(ok=False, msg="Choose a profile"), 400
    try:
        return jsonify(ok=True, account=choose_silo(owner(), pid))
    except LinkError as e:
        return jsonify(ok=False, msg=str(e)), 400


@bp.post("/api/me/media/silo/cancel")
@outbound
def media_silo_cancel():
    from .medialinks import cancel_silo
    cancel_silo(owner())
    return jsonify(ok=True)


@bp.post("/api/me/media/emby")
@outbound
def media_link_emby():
    """0.8.11 (experimental): the same for Emby, with its own counter."""
    return _link_by_password("emby")


def _link_by_password(server):
    from .auth import failed, succeeded, throttled
    from .medialinks import NAMES, LinkError, link_jellyfin
    b = json_body()
    who = owner()
    name, pw = str(b.get("username") or "").strip()[:100], str(b.get("password") or "")[:256]
    if not name or not pw:
        return jsonify(ok=False, msg="Type your %s username and password" % NAMES[server]), 400
    counter = server + "-link:" + who.lower()
    account_counter = server + "-link:account:" + name.lower()   # guesses on one account, whoever makes them
    wait = throttled(counter) or throttled(account_counter)
    if wait:
        return jsonify(ok=False, msg=wait), 429
    try:
        account = link_jellyfin(who, name, pw, server)
    except LinkError as e:
        if getattr(e, "wrong_password", False):
            failed(counter, "%s link" % NAMES[server])
            failed(account_counter, "%s link" % NAMES[server], say=False)
        return jsonify(ok=False, msg=str(e)), 400
    succeeded(account_counter)   # not the user's own counter: their account must not reopen the guesses on others
    return jsonify(ok=True, account=account)


def _server_arg(b):
    from .medialinks import NAMES
    s = b.get("server")
    return s if isinstance(s, str) and s in NAMES else ""


@bp.post("/api/me/media/read")
@outbound
def media_read():
    from .medialinks import read
    server = _server_arg(json_body())
    if not server:
        return jsonify(ok=False, msg="Invalid request"), 400
    ok, msg = read(owner(), server)
    return jsonify(ok=ok, msg=msg), 200 if ok else 400


@bp.post("/api/me/media/unlink")
@outbound
def media_unlink():
    from .medialinks import unlink
    server, notes = _server_arg(json_body()), []
    if not server or not unlink(owner(), server, notes):
        return jsonify(ok=False, msg="Not linked"), 400
    log("security", "%s account unlinked by its user" % server.capitalize())
    return jsonify(ok=True, note=" ".join(notes))


@bp.post("/api/users/media/unlink")
@admin_required
def users_media_unlink():
    """An admin removes someone's link (Settings › Users). Asks the admin's password (and code) again."""
    from .auth import get_user, reauth_problem
    from .medialinks import unlink
    b = json_body()
    target, server = get_user(str(b.get("username") or "").strip()[:64]), _server_arg(b)
    if not target or not server:
        return jsonify(ok=False, msg="Invalid request"), 400
    problem = reauth_problem(b, "unlink a media server account")
    if problem:
        return jsonify(ok=False, msg=problem, reauth=True), 403
    notes = []
    if not unlink(target["username"], server, notes):
        return jsonify(ok=False, msg="Not linked"), 400
    log("security", "%s account of %s unlinked by an admin" % (server.capitalize(), target["username"]), "warn")
    return jsonify(ok=True, note=" ".join(notes))


@bp.post("/api/me/media/plex/start")
@outbound
def media_plex_start():
    """Sign-in with plex.tv: a PIN for this user, and the page of app.plex.tv to open (in their browser)."""
    from .medialinks import LinkError, start_plex
    try:
        url = start_plex(owner())
    except LinkError as e:
        return jsonify(ok=False, msg=str(e)), 400
    return jsonify(ok=True, url=url)


@bp.post("/api/me/media/plex/check")
@outbound
def media_plex_check():
    """Asked every few seconds by the Link Plex window until plex.tv says yes (or the PIN expires)."""
    from .medialinks import LinkError, check_plex
    if too_often("link-check", 60, 60):   # the window asks every two seconds
        return jsonify(ok=False, msg="Too many checks at once: wait a minute"), 429
    try:
        state, detail = check_plex(owner())
    except LinkError as e:
        return jsonify(ok=False, msg=str(e)), 400
    if state == "waiting":
        return jsonify(ok=True, waiting=True, left=detail)
    return jsonify(ok=True, waiting=False, account=detail)


@bp.post("/api/me/media/plex/cancel")
def media_plex_cancel():
    from .medialinks import cancel_plex
    cancel_plex(owner())
    return jsonify(ok=True)


@bp.post("/api/me/media/push")
def media_push():
    """Settings › Reviews: my rating also on the servers (on), Mark watched also on the servers (watched, 0.8.14),
    the Jellyfin / Emby thresholds."""
    from . import ai
    b = json_body()
    ch = {"push_rating": bool(b.get("on"))} if "on" in b else {}
    if "watched" in b:
        ch["push_watched"] = b.get("watched") is True
    ch.update({k: b[k] for k in ("dislike_upto", "like_from") if k in b})   # 0.8.13: Jellyfin / Emby thumbs
    p, err = ai.save_ai_prefs(owner(), ch)
    if err:
        return jsonify(ok=False, msg=err), 400
    return jsonify(ok=True, on=p["push_rating"], watched=p["push_watched"], dislike_upto=p["dislike_upto"], like_from=p["like_from"])


# --------------------------------------------------------------------------
# 0.7.4: the user's own AI keys (aikeys.py). Every signed-in user, for themself only: the owner is always the session's.
# --------------------------------------------------------------------------
def _own_ai_body():
    """(provider, key or None, url or None, model or None, error response)."""
    from . import aikeys, integrations
    from .routes_admin import _bad_secret
    b = json_body()
    provider = str(b.get("provider") or "")
    if provider not in aikeys.PROVIDERS:
        return b, provider, None, None, None, (jsonify(ok=False, msg="Unknown provider"), 400)
    key = b.get("key")
    key = str(key).strip() if isinstance(key, str) and key.strip() else None
    if key is not None and _bad_secret(key):
        return b, provider, None, None, None, (jsonify(ok=False, msg="That key does not look valid"), 400)
    url = b.get("url") if provider == "compatible" and isinstance(b.get("url"), str) else None
    model = b.get("model") if isinstance(b.get("model"), str) else None
    if model is not None:
        model = model.strip()
        if model and not integrations._MODEL_ID.match(model):
            return b, provider, None, None, None, (jsonify(ok=False, msg="That model name does not look valid"), 400)
    if key:
        from .util import register_own
        register_own(key)   # never in a line this request writes, even if it fails
    return b, provider, key, url, model, None


def _own_key_to_new_address(who, provider, key, url):
    """A stored key of this user going to an address it was never sent to, without being typed again."""
    from . import aikeys
    from .netguard import elsewhere
    if provider != "compatible" or url is None or key:
        return False
    stored = aikeys.stored_url(who)
    return bool(aikeys.stored_key(who, provider)) and bool(stored) and elsewhere(url, stored)


@bp.post("/api/me/ai/key")
def own_ai_key_save():
    from . import ai, aikeys
    from .auth import reauth_problem
    from .secretbox import MasterKeyError
    who = owner()
    if too_often("ai-key", 10, 60):
        return jsonify(ok=False, msg="Too many changes at once: wait a minute"), 429
    b, provider, key, url, model, err = _own_ai_body()
    if err:
        return err
    if _own_key_to_new_address(who, provider, key, url):
        problem = reauth_problem(b, "send your own AI key to a new address")
        if problem:
            return jsonify(ok=False, msg=problem, reauth=True), 403
    if provider == "compatible" and url is None and not aikeys.stored_url(who):
        return jsonify(ok=False, msg="Enter the address first."), 400
    if provider != "compatible" and not key and not aikeys.stored_key(who, provider):
        return jsonify(ok=False, msg="Enter the key first."), 400
    before = (True, aikeys.stored_url(who), aikeys.status(who)[provider]["model"])
    try:
        problem = aikeys.save(who, provider, key=key, url=url, model=model)
    except MasterKeyError:
        log("security", "Could not store an own AI key: the master key is missing", "error")
        return jsonify(ok=False, msg="Keys cannot be stored: the master key is missing or unreadable. Ask an admin."), 500
    if problem:
        return jsonify(ok=False, msg=problem), 400
    if before != (key is None, aikeys.stored_url(who), aikeys.status(who)[provider]["model"]):   # a save that changes nothing leaves no line
        log("security", "Own AI settings saved: %s%s" % (ai.API[provider], ", new key" if key else ""))
    return jsonify(ok=True, own=aikeys.status(who), choices=ai.choices(who))


@bp.post("/api/me/ai/remove")
def own_ai_key_remove():
    from . import ai, aikeys
    who = owner()
    provider = str(json_body().get("provider") or "")
    if provider not in aikeys.PROVIDERS:
        return jsonify(ok=False, msg="Unknown provider"), 400
    if aikeys.remove(who, provider):
        log("security", "Own AI key removed: %s" % ai.API[provider], "warn")
    return jsonify(ok=True, own=aikeys.status(who), choices=ai.choices(who))


@bp.post("/api/me/ai/models")
@outbound
def own_ai_models():
    """The models of a provider read with the user's own key (typed in the form, or stored): names only."""
    from . import aikeys, integrations
    from .auth import reauth_problem
    who = owner()
    b, provider, key, url, _model, err = _own_ai_body()
    if err:
        return err
    if not aikeys.may_read(who):
        return jsonify(ok=False, models=[], msg="Too many reads in a minute. Try again shortly."), 429
    if _own_key_to_new_address(who, provider, key, url):
        problem = reauth_problem(b, "send your own AI key to a new address")
        if problem:
            return jsonify(ok=False, models=[], msg=problem, reauth=True), 403
    key = key or aikeys.stored_key(who, provider)
    if provider == "compatible":
        url = (url if url is not None else aikeys.stored_url(who)).strip().rstrip("/")
        problem = aikeys.check_url(who, url)
        if problem:
            return jsonify(ok=False, models=[], msg=problem), 400
    elif not key:
        return jsonify(ok=False, models=[], msg="Enter the key first."), 400
    return jsonify(integrations.own_models(provider, url or "", key or "", aikeys.approved(who)))


# --------------------------------------------------------------------------
# 0.8.13 Your Silo rating in the review editor: "Your Silo rating: N · Use it" (0.8.14: the Tools tab went, Ratings
# sync compares Silo with your file). Always the signed-in user's own Silo profile, read with its own personal key.
# --------------------------------------------------------------------------
def _silo_item(key):
    from .library import lib
    i = lib["items"].get(str(key or "")[:200])
    return i if i and i.get("si") else None


@bp.get("/api/me/silo-rating")
@outbound
def my_silo_rating():
    """The user's Silo rating of one title, for the review editor (null when there is none)."""
    from . import silowl
    i = _silo_item(request.args.get("key"))
    return jsonify(ok=True, rating=silowl.rating_of(owner(), i) if i else None)




# ---------------------------------------------------------------- 0.8.18 the first sign-in (onboard.py)
@bp.get("/api/onboard")
def onboard_get():
    from . import onboard
    return jsonify(onboard.state(owner(), is_admin()))


@bp.post("/api/onboard")
def onboard_set():
    from . import onboard
    if not onboard.act(owner(), str(json_body().get("action") or "")):
        return jsonify(ok=False, msg="Unknown action"), 400
    return jsonify(ok=True)
