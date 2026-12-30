"""0.8.10 Invites and the import from Tracearr.

An invite is a one-time link (#/invite/<token>) that lets a new user choose their own password: 32 random bytes, only
its SHA-256 is kept, valid 72 hours, one per user (a new one replaces the old), used once. The email of an invite holds
the link only, never a password. Emails go through the admin's own email channel (Settings › Notifications), to the
address Tracearr knows for that person; Reviewarr never keeps that address.

The import (admins; no password asked again, it only makes normal users): the people Tracearr knows become Reviewarr users (role user, never admin),
each linked to their Tracearr person, each with an invite. A Reviewarr user with the same name is never linked on its
own: the admin ticks it."""
import hashlib
import re
import secrets
import sqlite3
import time

from .db import db
from .logs import log
from .util import now

HOURS = 72
MAX_IMPORT = 50
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{40,60}")


def _ensure(c):
    c.execute("""CREATE TABLE IF NOT EXISTS invites (hash TEXT PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE,
                 created TEXT, expires REAL NOT NULL, by TEXT DEFAULT '')""")


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create(username, by):
    """A new invite for this user (the old one stops working); returns the token (shown or sent once, never kept), "" when
    the user is gone or who makes it is no longer an admin."""
    token = secrets.token_urlsafe(32)
    with db() as c:
        _ensure(c)
        n = c.execute("INSERT INTO invites (hash, username, created, expires, by) SELECT ?,?,?,?,? WHERE EXISTS (SELECT 1 FROM users WHERE username = ?) "
                      "AND EXISTS (SELECT 1 FROM users WHERE username = ? AND role = 'admin')",
                      (_hash(token), username, now(), time.time() + HOURS * 3600, by, username, by)).rowcount
        if n:
            c.execute("DELETE FROM invites WHERE username = ? AND hash != ?", (username, _hash(token)))
        c.commit()
    return token if n else ""   # deleted meanwhile: the link would open the next account of that name


def still_admin(name):
    """Asked again for each person of an import: it takes a while, and the role may have gone meanwhile."""
    from .auth import get_user
    return (get_user(name) or {}).get("role") == "admin"


NOT_ADMIN = "Not made: you are no longer an admin"


def who(token):
    """The username an invite is for, or None (unknown, used or expired)."""
    if not isinstance(token, str) or not TOKEN_RE.fullmatch(token):
        return None
    with db() as c:
        _ensure(c)
        c.execute("DELETE FROM invites WHERE expires < ?", (time.time(),))
        c.commit()
        r = c.execute("SELECT username FROM invites WHERE hash = ?", (_hash(token),)).fetchone()
    return r[0] if r else None


def accept(token, password):
    """Sets the password of the invited user and uses the invite up. (ok, message or username)."""
    from werkzeug.security import generate_password_hash
    from .auth import end_sessions, forget_waits, get_user, password_problem
    name = who(token)
    if not name or not get_user(name):
        return False, "This invite is not valid any more: ask an admin for a new one"
    problem = password_problem(password, name)
    if problem:
        return False, problem
    with db() as c:
        gone = c.execute("DELETE FROM invites WHERE hash = ?", (_hash(token),)).rowcount   # once: two tabs cannot both use it
        if not gone:
            c.commit()
            return False, "This invite is not valid any more: ask an admin for a new one"
        c.execute("UPDATE users SET pw = ?, must_change = 0, temp_until = '' WHERE username = ?", (generate_password_hash(password), name))
        c.commit()
    end_sessions(name)
    forget_waits(name)
    log("security", "Invite used: %s chose a password" % name, user=name)
    return True, name


def forget(username):
    """Drops the user's unused invite; returns how many. 0.8.13 (hardening): also called when the password is set
    another way (changed, temporary password, command line): a link still around must not set it again."""
    with db() as c:
        _ensure(c)
        n = c.execute("DELETE FROM invites WHERE username = ?", (username,)).rowcount
        c.commit()
    return n


def forget_by(admin):
    """0.9.8: drops the unused invites this admin made, when they lose the role: a link to somebody else's account, kept
    aside, would still have opened it. Returns how many."""
    with db() as c:
        _ensure(c)
        n = c.execute("DELETE FROM invites WHERE by = ? COLLATE NOCASE", (admin,)).rowcount
        c.commit()
    return n


def pending():
    """{username: expires} of the invites not used yet (Settings › Users)."""
    with db() as c:
        _ensure(c)
        return {u.lower(): e for u, e in c.execute("SELECT username, expires FROM invites WHERE expires >= ?", (time.time(),)).fetchall()}


# ---------------------------------------------------------------- email
def mailer(admin):
    """The admin's first email channel that is on (its URL, with the secret), or None."""
    from .notify import channels
    return next((ch for ch in channels(admin, with_secret=True) if ch["kind"] == "email" and ch["enabled"] and ch.get("url")), None)


def send(admin, to, username, link):
    """The invite by email, through the admin's own mail server, to this address only. (ok, message)."""
    import json
    from .notify import EMAIL_RE, _send_email
    ch = mailer(admin)
    if not ch:
        return False, "No email channel: add one in Settings › Notifications"
    if not EMAIL_RE.fullmatch(to or ""):
        return False, "No valid address"
    try:
        scheme, cfg = ch["url"].split("://", 1)
        cfg = json.loads(cfg)
        cfg["to"] = to
        url = scheme + "://" + json.dumps(cfg, separators=(",", ":"))
    except (ValueError, KeyError, TypeError):
        return False, "The email channel is damaged"
    body = ("Hello %s,\n\nyou have an account on Reviewarr, the review journal of the movies and shows on our media server.\n\n"
            "Your username: %s\nChoose your password here (the link works once, for %d hours):\n%s\n\n"
            "Then sign in with your username and that password.\n\n(Sent by %s from Reviewarr. If you did not expect it, ignore this email.)"
            % (username, username, HOURS, link, admin))
    return _send_email(url, "Your Reviewarr account", body, True)


# ---------------------------------------------------------------- the people of Tracearr
def _suggest(name, taken):
    base = re.sub(r"[^a-z0-9_.-]", "", (name or "").split("@")[0].lower().replace(" ", "."))[:28].strip(".-") or "user"
    base = base if len(base) >= 3 else (base + "user")[:6]
    cand, n = base, 2
    while cand.lower() in taken:
        cand, n = "%s%d" % (base, n), n + 1
    return cand


def _mask(email):
    if not isinstance(email, str) or "@" not in email:
        return ""
    name, dom = email.split("@", 1)
    return name[:1] + "…@" + dom[:80]


def people():
    """For the import (admins): every person Tracearr knows, read now, with what Reviewarr would do. The emails are
    only shown masked and never kept."""
    from . import tracearr
    rows = list(tracearr._pages("/users", {"pageSize": 100}, limit=50))
    with db() as c:
        users = c.execute("SELECT username, COALESCE(tracearr_user, '') FROM users").fetchall()
    taken = {u.lower() for u, _ in users}
    linked = {t: u for u, t in users if t}
    from .history import owners
    own = owners()   # by the Plex account they linked, or were given
    out = []
    for r in rows:
        ident = tracearr.identity_row(r)
        if not ident or all(a["removed"] for a in ident["accounts"]) and ident["accounts"]:
            continue
        names = {ident["name"].lower(), str(r.get("username") or "").lower()}
        same = "" if ident["id"] in linked else next((u for u, t in users if not t and u.lower() in names), "")
        out.append({"id": ident["id"], "name": ident["name"], "accounts": [a for a in ident["accounts"] if not a["removed"]],
                    "linked": linked.get(ident["id"]) or own.get("plex:%s" % (ident["plex"] or "-"), ""), "same": same,   # never linked on its own: the admin ticks it
                    "username": _suggest(ident["name"], taken), "email": _mask(r.get("email"))})
    return out


def import_people(admin, picks, email, base_url):
    from . import tracearr
    from .medialinks import CLAIM
    from .notify import EMAIL_RE
    with CLAIM:   # one import at a time, and nobody links an account meanwhile
        results = _import(admin, picks, base_url)
    for res in results if email else ():   # then the emails: a slow mail server kept everybody from linking an account
        if not res.get("link"):
            continue
        try:
            addr = (tracearr.tr_get("/users/" + res["id"]) or {}).get("email")
        except tracearr.TracearrError as e:
            res["mail"] = str(e)
            continue
        if isinstance(addr, str) and EMAIL_RE.fullmatch(addr):
            ok, msg = send(admin, addr, res["username"], res["link"])
            res["mailed"], res["mail"] = ok, ("Sent to %s" % _mask(addr)) if ok else msg
        else:
            res["mailed"], res["mail"] = False, "Tracearr knows no address"
    return results


def _import(admin, picks, base_url):
    """picks: [{id, username, link_to?}] chosen by the admin. Creates the users (or links the existing one the admin
    ticked) and makes an invite for each new one. Returns one result per pick."""
    from werkzeug.security import generate_password_hash
    from . import tracearr
    from .auth import INVITED, USERNAME_RE, get_user
    from .history import _hdb_names, owners
    results = []
    with db() as c:
        linked = {t for (t,) in c.execute("SELECT tracearr_user FROM users WHERE COALESCE(tracearr_user, '') != ''")}
    for p in picks[:MAX_IMPORT]:
        pid = str(p.get("id") or "").lower()
        res = {"id": pid, "username": "", "ok": False}
        results.append(res)
        if not still_admin(admin):
            res["msg"] = NOT_ADMIN
            continue
        if not tracearr.UUID.fullmatch(pid) or pid in linked:
            res["msg"] = "Already linked" if pid in linked else "Unknown person"
            continue
        theirs = owners().get("plex:%s" % ((_hdb_names().get(pid) or {}).get("plex") or "-"))
        if theirs and theirs.lower() != str(p.get("link_to") or "").strip().lower():
            res["msg"] = "This person's Plex account belongs to %s already" % theirs
            continue
        target = str(p.get("link_to") or "").strip()
        if target:   # the admin ticked "same person" on an existing user: link only
            u = get_user(target)
            if not u or u.get("tracearr_user"):
                res["msg"] = "That user is already linked"
                continue
            with db() as c:
                c.execute("UPDATE users SET tracearr_user = ? WHERE username = ?", (pid, u["username"]))
                c.commit()
            linked.add(pid)
            log("security", "Tracearr person linked to %s by %s (import)" % (u["username"], admin))
            res.update(ok=True, username=u["username"], linked=True)
            continue
        name = str(p.get("username") or "").strip()
        if not USERNAME_RE.fullmatch(name):
            res["msg"] = "Username: 3 to 32 characters, letters, numbers, dot, dash or underscore"
            continue
        if get_user(name):
            res["msg"] = "That username already exists"
            continue
        try:
            with db() as c:   # a password nobody knows: only the invite opens the account
                c.execute("INSERT INTO users (username, pw, created, role, tracearr_user, temp_until) VALUES (?,?,?,?,?,?)",
                          (name, generate_password_hash(secrets.token_urlsafe(32)), now(), "user", pid, INVITED))
                c.commit()
        except sqlite3.IntegrityError:   # taken in the meantime
            res["msg"] = "That username already exists"
            continue
        from . import leavers, onboard
        leavers.start_clean(name)
        onboard.mark_new(name)   # 0.8.18: the light setup at the first sign-in
        linked.add(pid)
        token = create(name, admin)
        if not token:
            res["msg"] = NOT_ADMIN
            continue
        link = base_url.rstrip("/") + "/#/invite/" + token
        log("security", "User %s created from Tracearr by %s (invite)" % (name, admin))
        res.update(ok=True, username=name, link=link, hours=HOURS)
    return results
