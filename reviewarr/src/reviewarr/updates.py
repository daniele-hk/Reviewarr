"""0.9.0 Updates (Settings › System, admins): which version runs, whether GitHub has a newer one, and what changed.

Once a day (an admin can turn it off) Reviewarr reads its own project on GitHub: the releases on the stable channel, the
last build that passed on develop. Nothing is sent but the request itself. The address is fixed, the answer is data from
outside: versions and commits are checked against their exact form, links are made here and never taken from the answer,
texts are cut and the browser escapes them. Nothing is ever installed from here.

While the project is private GitHub answers 404 to everybody: the page says so, and it starts by itself once public."""
import json
import os
import platform
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.request

from . import CHANNEL, COMMIT, VERSION
from .util import DATA, HERE, listing, local_now, mapping, now, read_json, text, write_json

REPO = "daniele-hk/reviewarr"
API, WEB = "https://api.github.com/repos/" + REPO, "https://github.com/" + REPO
PATH = os.path.join(DATA, "updates.json")
EVERY, RETRY = 24 * 3600, 6 * 3600
MAX_NEWER = 10           # releases or commits told
MAX_NOTES = 12000        # characters of notes of one version
VER = re.compile(r"(\d{1,4})\.(\d{1,4})\.(\d{1,4})(?:\.(\d{1,4}))?")   # a fourth number is accepted too: 0.9.8.1
SHA = re.compile(r"[0-9a-f]{40}")
PAGES = 6                # of 50 commits each, read only until this build is found


class Lost(Exception):
    """This build is not among the last changes: how far behind it is cannot be told."""
_started = time.time()
_lock = threading.Lock()


def _ver(v):
    m = VER.fullmatch(str(v or ""))
    return tuple(int(x or 0) for x in m.groups()) if m else None


def _me():
    """What is running: an answer read by another version is not about this one."""
    return "%s|%s|%s" % (CHANNEL, VERSION, COMMIT)


def _get(path):
    from .util import urlopen
    req = urllib.request.Request(API + path, headers={"Accept": "application/vnd.github+json", "User-Agent": "Reviewarr (self-hosted)"})
    with urlopen(req, timeout=10, max_bytes=4 * 1024 * 1024, total=25) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def whats_new(body):
    """The part of a GitHub release that tells the changes (.github/scripts/release_notes.py writes the rest)."""
    t = text(body).replace("\r\n", "\n")
    m = re.search(r"^## What's new\s*\n(.*?)(?=^## |\Z)", t, re.M | re.S)
    return (m.group(1) if m else t).strip()[:MAX_NOTES]


def _stable():
    """The releases newer than this version, the newest first."""
    out = []
    for r in listing(_get("/releases?per_page=30")):
        r = mapping(r)
        v = text(r.get("tag_name")).removeprefix("v")
        if r.get("draft") or r.get("prerelease") or not _ver(v) or _ver(v) <= _ver(VERSION):
            continue
        out.append({"id": v, "name": text(r.get("name"), 160) or "Reviewarr " + v, "at": text(r.get("published_at"), 25), "notes": whats_new(r.get("body"))})
    out.sort(key=lambda x: _ver(x["id"]), reverse=True)
    return out[:MAX_NEWER], len(out)


def _develop():
    """The changes between this commit and the last build that passed its checks: only that one has an image."""
    runs = listing(mapping(_get("/actions/workflows/build.yml/runs?branch=develop&event=push&status=success&per_page=1")).get("workflow_runs"))
    head = text(mapping(runs[0]).get("head_sha")) if runs else ""
    if not SHA.fullmatch(head) or not COMMIT or head.startswith(COMMIT):
        return [], 0
    out = []
    for page in range(1, PAGES + 1):
        got = listing(_get("/commits?sha=%s&per_page=50%s" % (head, "&page=%d" % page if page > 1 else "")))
        for c in got:
            c = mapping(c)
            sha, info = text(c.get("sha")), mapping(c.get("commit"))
            if not SHA.fullmatch(sha):
                continue
            if sha.startswith(COMMIT):
                return out[:MAX_NEWER], len(out)
            out.append({"id": sha[:7], "name": text(info.get("message")).split("\n")[0][:300], "at": text(mapping(info.get("committer")).get("date"), 25), "notes": ""})
        if len(got) < 50:
            break
    raise Lost   # never "up to date": this build is very old, or one of somebody's own


def _saved():
    d = mapping(read_json(PATH, {}))
    return d if d.get("for") == _me() else {}


def enabled():
    from .settings import load_settings
    return load_settings()["updates"]["check"] is not False


def check():
    """Asks GitHub now and keeps the answer. Returns "" or why it failed, in words for the page."""
    with _lock:
        try:
            newer, count = _develop() if CHANNEL == "develop" else _stable()
            err = ""
        except urllib.error.HTTPError as e:
            newer, count = None, 0
            err = {404: "The project's releases are not public yet", 403: "GitHub asks to wait before another check", 429: "GitHub asks to wait before another check"}.get(e.code, "GitHub answered with an error")
        except Lost:
            newer, count, err = None, 0, "This build is not among the last %d changes: update it, unless you made it yourself" % (PAGES * 50)
        except Exception:  # noqa: BLE001  no network, a broken answer
            newer, count, err = None, 0, "GitHub could not be reached"
        was = _saved()
        out = {"for": _me(), "tried": time.time(), "at": now() if newer is not None else was.get("at", ""), "error": err,
               "newer": newer if newer is not None else listing(was.get("newer")), "count": count if newer is not None else was.get("count", 0)}
        write_json(PATH, out)
    if newer:
        _tell(newer, count)
    return err


def _tell(newer, count):
    """Every admin hears once about each new version (Notifications › For admins › Updates)."""
    from .db import db
    from .notify import event
    last = newer[0]
    if CHANNEL == "develop":
        title = "A new develop build is available"
        body = "%d change%s since %s, the newest: %s" % (count, "" if count == 1 else "s", COMMIT, last["name"])
    else:
        title = "Reviewarr %s is available" % last["id"]
        body = "You have %s." % VERSION
    with db() as c:
        admins = [u for (u,) in c.execute("SELECT username FROM users WHERE role = 'admin'").fetchall()]
    link = link_of(last["id"])
    for who in admins:
        event(who, "update", title, "%s What's new: %s" % (body, link), link, "update:" + last["id"])


def link_of(ident):
    """The page on GitHub of a version, or of the changes up to a commit. Made here from a checked id."""
    if _ver(ident):
        return WEB + "/releases/tag/v" + ident
    if COMMIT and re.fullmatch(r"[0-9a-f]{7}", ident or ""):
        return "%s/compare/%s...%s" % (WEB, COMMIT, ident)
    return WEB + "/releases"


def tick():
    """Once a day, from the background loop; after a failed check, again some hours later."""
    if not enabled():
        return
    was = _saved()
    tried = was.get("tried") if isinstance(was.get("tried"), (int, float)) else 0
    age = time.time() - tried
    if 0 <= age < (RETRY if was.get("error") else EVERY):
        return
    check()


def changelog(version=VERSION):
    """(date and name, notes) of a version from the CHANGELOG.md that comes with the app ("" when it is not there)."""
    for p in (os.path.join(HERE, "reviewarr", "CHANGELOG.md"), os.path.join(os.path.dirname(HERE), "CHANGELOG.md")):
        try:
            with open(p, encoding="utf-8") as f:
                t = f.read().replace("\r\n", "\n")
        except OSError:
            continue
        m = re.search(r"^## %s · ([^\n]*)\n(.*?)(?=^## |\Z)" % re.escape(version), t, re.M | re.S)
        if m:
            return m.group(1).strip()[:160], m.group(2).strip()[:MAX_NOTES]
    return "", ""


def about():
    """The machine Reviewarr runs on: what helps when asking for help. No address, no path of the server."""
    size = 0
    for name in ("reviews.db", "history.db", "logs.db"):
        try:
            size += os.path.getsize(os.path.join(DATA, name))
        except OSError:
            continue
    return {"python": platform.python_version(), "sqlite": sqlite3.sqlite_version, "arch": platform.machine()[:20], "zone": (local_now().astimezone().tzname() or "")[:40],
            "databases": size, "started": int(_started)}


def view():
    d, (when, notes) = _saved(), changelog()
    newer = []
    for x in map(mapping, listing(d.get("newer"))):
        ident = text(x.get("id"), 20)
        newer.append({"id": ident, "name": text(x.get("name"), 300), "at": text(x.get("at"), 25), "notes": text(x.get("notes"), MAX_NOTES), "link": link_of(ident)})
    return {"ok": True, "version": VERSION, "channel": CHANNEL, "commit": COMMIT, "check": enabled(), "at": text(d.get("at"), 40), "error": text(d.get("error"), 120),
            "newer": newer, "count": d.get("count") if isinstance(d.get("count"), int) else len(newer), "when": when, "notes": notes,
            "link": "%s/commit/%s" % (WEB, COMMIT) if CHANNEL == "develop" and COMMIT else WEB + "/releases/tag/v" + VERSION if CHANNEL == "stable" else WEB + "/releases", "about": about()}
