"""Plex media source: reading the library, writing ratings, fetching artwork.

Reviewarr's own Plex client (0.7.1, replaces plexapi): every request goes through util.urlopen, so the network guard
checks the address (the Plex server an admin configured, exact host and port), a redirect to another site drops the
token, answers have a size and time limit. Plex answers in JSON (Accept: application/json): no XML is parsed. The
token travels only in the X-Plex-Token header, never in a URL."""
import json
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from . import VERSION
from .secretbox import get_secret
from .settings import integ
from .util import finite, safe_error, scan_on
from .util import urlopen as _urlopen

# Plex's numbers for the kinds of items in a library section
TYPES = {"movie": 1, "show": 2, "season": 3, "episode": 4}
KEY = re.compile(r"\d{1,12}")   # a ratingKey: Plex's id of an item, digits only (it is put in a path)
PAGE = 200


def configured():
    return bool(integ("plex_url") and get_secret("plex_token"))


def web_url():
    """The Plex web app for title links: the address chosen in Settings; without one, the server's own address for
    admins and Plex's public web app (app.plex.tv) for everyone else, who must not learn the server's internal
    address (audit 0.7.0). app.plex.tv opens the same title for any account that can see this server."""
    if integ("plex_web_url"):
        return integ("plex_web_url")
    from flask import has_request_context
    from .auth import is_admin
    if has_request_context() and not is_admin():
        return "https://app.plex.tv"
    return integ("plex_url")


# ---------------------------------------------------------------- the client

def _request(path, params=None, method="GET", timeout=30, token=None):
    """MediaContainer of one Plex answer (a dict). path is built here, never taken from outside.
    token: a user's own key for this server (0.7.3), else the server account's."""
    if not configured():
        raise RuntimeError("Plex is not configured. Set it up in Settings › Integrations.")
    if token:   # a user's own key never goes to another server, once it is known to be one (same_server)
        from .settings import load_settings
        if load_settings()["plexserver"]["other"]:
            raise OtherServer(OTHER)
    url = integ("plex_url").rstrip("/") + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, method=method, headers={
        "X-Plex-Token": token or get_secret("plex_token"), "Accept": "application/json",
        "X-Plex-Product": "Reviewarr", "X-Plex-Version": VERSION, "X-Plex-Client-Identifier": "reviewarr"})
    with _urlopen(req, timeout=timeout) as r:
        raw = r.read()
    if method != "GET":
        return {}
    data = json.loads(raw.decode("utf-8") or "{}")
    mc = data.get("MediaContainer") if isinstance(data, dict) else None
    if not isinstance(mc, dict):
        raise ValueError("unexpected answer from Plex")
    return mc


def _list(mc, name):
    v = mc.get(name)
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def _str(v, n=500):
    return v[:n] if isinstance(v, str) else ("" if v is None or isinstance(v, (dict, list, bool)) else str(v)[:n])


def _num(v):
    """A number from the answer, or None (a string, a bool or an object is not a number)."""
    return finite(v)


def _int(v):
    n = _num(v)
    return int(n) if n is not None else 0


def server_info(timeout=30):
    """Name, version, machine id and account of the server (the root of its API)."""
    mc = _request("/", timeout=timeout)
    return {k: _str(mc.get(k), 200) for k in ("friendlyName", "version", "machineIdentifier", "myPlexUsername")}


class OtherServer(ValueError):
    """The server at the Plex address says it is another server than the one the admin set up."""


OTHER = "the server at the Plex address says it is another server. An admin can confirm it by saving its address again in Settings > Integrations"


def same_server(machine):
    """Whether the Plex server is still the one the admin set up. Its id is remembered the first time, per address: a
    server that answers there with another id must not get the users' own keys (plex.tv gives a key for the id it says).
    An admin confirms the new one by saving its address again with their password (confirm_server)."""
    from .logs import log
    from .netguard import origin
    from .settings import integ, load_settings, update_section
    machine = str(machine or "")
    if not MACHINE.fullmatch(machine):
        return False
    s, at = load_settings()["plexserver"], str(origin(integ("plex_url")))
    if s["at"] == at and s["id"]:
        if s["id"] != machine:
            if s["other"] != machine:
                update_section("plexserver", other=machine)
                log("security", "The Plex server at the saved address says it is another server: the users' links to it are not read "
                    "until an admin saves its address again (Settings > Integrations)", "warning")
            return False
        if s["other"]:
            update_section("plexserver", other="")
        return True
    if not s["id"]:   # an update from an older version: the server of the last scan
        from .library import lib
        if MACHINE.fullmatch(str(lib.get("machine") or "")) and lib["machine"] != machine:
            update_section("plexserver", at=at, id=lib["machine"])
            return same_server(machine)
    update_section("plexserver", at=at, id=machine, other="")
    return True


def must_be_same(machine):
    if not same_server(machine):
        raise OtherServer(OTHER)


def confirm_server():
    """An admin saved the Plex address again, with their password: the server that answers there now is the right one."""
    from .settings import load_settings, update_section
    update_section("plexserver", id=load_settings()["plexserver"]["other"], other="")


def sections(token=None):
    return [{"key": _str(d.get("key"), 20), "type": _str(d.get("type"), 20), "title": _str(d.get("title"), 200)}
            for d in _list(_request("/library/sections", token=token), "Directory") if KEY.fullmatch(_str(d.get("key"), 20))]


def _section_page(sec_key, libtype, start, size, timeout=120, token=None):
    params = {"type": TYPES[libtype], "includeGuids": 1, "includeCollections": 0,
              "X-Plex-Container-Start": start, "X-Plex-Container-Size": size}
    return _request("/library/sections/%s/all" % sec_key, params, timeout=timeout, token=token)


def section_total(sec_key, libtype):
    mc = _section_page(sec_key, libtype, 0, 0)
    return _int(mc.get("totalSize")) or _int(mc.get("size"))


def section_items(sec_key, libtype, start, size=PAGE):
    return _list(_section_page(sec_key, libtype, start, size), "Metadata")


def item(key, timeout=30):
    """One item with all its details (cast, crew...)."""
    if not KEY.fullmatch(str(key)):
        raise ValueError("not a Plex item id")
    found = _list(_request("/library/metadata/%s" % key, timeout=timeout), "Metadata")
    if not found:
        raise LookupError("the server does not know this item")
    return found[0]


# ---------------------------------------------------------------- reading one item

_IDS = {"imdb": re.compile(r"tt[0-9]{1,12}"), "tmdb": re.compile(r"[0-9]{1,12}"), "tvdb": re.compile(r"[0-9]{1,12}")}


def _guid(it, scheme):
    """An id of another site, only when it looks like one: it goes into addresses."""
    for g in _list(it, "Guid"):
        gid = _str(g.get("id"), 100)
        if gid.startswith(scheme + "://") and _IDS[scheme].fullmatch(gid[len(scheme) + 3:]):
            return gid[len(scheme) + 3:]
    return ""


def _plextv_id(it):
    m = re.fullmatch(r"plex://(?:movie|show)/([0-9a-f]{12,40})", _str(it.get("guid"), 80))
    return m.group(1) if m else ""


def imdb_of(it):
    return _guid(it, "imdb")


def tmdb_of(it):
    return _guid(it, "tmdb")


def tvdb_of(it):
    return _guid(it, "tvdb")


def watched_of(it, level):
    if level in ("show", "season"):
        total, seen = _int(it.get("leafCount")), _int(it.get("viewedLeafCount"))
        return total > 0 and seen >= total
    return _int(it.get("viewCount")) > 0


def tags_of(it, name):
    """Tag names of a list like Genre, Country, Director, Role, Writer."""
    return [t for t in (_str(x.get("tag"), 200) for x in _list(it, name)) if t]


def is_anime(genres, countries, section_title, lang=""):
    """An anime library, the Anime genre, or animation made mainly in Japan: Japan has to be the first country
    (The Super Mario Bros. Movie and The War of the Rohirrim list Japan as a co-producer, they are not anime).
    0.8.13: a server that gives no country (Silo) gives the original language: animation first made in Japanese."""
    g = {x.lower() for x in genres}
    first = (countries[0] if countries else "").lower()
    japanese = first == "japan" or (not countries and str(lang or "").lower() in ("ja", "jpn", "japanese"))
    return "anime" in section_title.lower() or "anime" in g or ("animation" in g and japanese)


def iso_of(ts):
    """An epoch time of Plex (seconds) as an ISO date and time in UTC."""
    n = _num(ts)
    if not n or n < 0:
        return ""
    try:
        return datetime.fromtimestamp(n, tz=timezone.utc).isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return ""


def _date(v):
    s = _str(v, 10)
    return s if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s) else ""


def _audience(it):
    """Community ratings Plex already knows (used until OMDb provides fresher ones)."""
    out = {}
    for val, img in ((it.get("audienceRating"), _str(it.get("audienceRatingImage"), 200)),
                     (it.get("rating"), _str(it.get("ratingImage"), 200))):
        val = _num(val)
        if val is None:
            continue
        if img.startswith("imdb://"):
            out["imdb"] = round(float(val), 1)
        elif img.startswith("rottentomatoes://image.rating.") and "upright" not in img and "spilled" not in img:
            out["rt"] = int(round(float(val) * 10))
        elif img.startswith("themoviedb://"):
            out["tmdb"] = round(float(val), 1)
        elif img.startswith("thetvdb://"):
            out["tvdb"] = round(float(val), 1)
    return out


def record(it, level, section_title):
    """The library entry of one item of a section listing (everything needed is already in the list results)."""
    year = _num(it.get("year"))
    d = {
        "key": _str(it.get("ratingKey"), 20), "px": _str(it.get("ratingKey"), 20), "level": level, "title": _str(it.get("title")), "source": "plex",
        "year": int(year) if year else "",
        "imdb": imdb_of(it) if level != "season" else "", "tmdb": tmdb_of(it) if level in ("movie", "show") else "",
        "tvdb": tvdb_of(it) if level == "show" else "",
        "rating": _num(it.get("userRating")),
        "watched": watched_of(it, level), "section": section_title, "added": iso_of(it.get("addedAt")),
        "watched_at": iso_of(it.get("lastViewedAt")),
        "released": _date(it.get("originallyAvailableAt")),
        "show_key": "", "season_key": "", "season": None, "episode": None, "show_title": "",
        "thumb": _str(it.get("thumb")), "art": _str(it.get("art")),
        # 0.8.14: the title's own plex.tv id (guid plex://movie/<id>), what a plex.tv watchlist needs
        "pg": _plextv_id(it) if level in ("movie", "show") else "",
    }
    if level in ("movie", "show", "season"):
        d["summary"] = _str(it.get("summary"), 900)
    if level in ("movie", "show", "episode"):
        aud = _audience(it)
        if aud:
            d["aud"] = aud
    if level in ("movie", "show"):
        genres = tags_of(it, "Genre")
        d["genres"] = genres
        countries = tags_of(it, "Country")
        d["countries"] = countries[:3]
        d["anime"] = is_anime(genres, countries, section_title)
        d["studio"] = _str(it.get("studio"), 80)   # 0.6.4: About you (your most watched studio)
        d["directors"] = tags_of(it, "Director")[:3]
        d["actors"] = tags_of(it, "Role")[:4]
    if level in ("movie", "episode"):   # episodes too (0.5.10): their length on the page
        d["minutes"] = int(_int(it.get("duration")) / 60000)
    if level in ("show", "season"):
        d["eps_total"] = _int(it.get("leafCount"))
        d["eps_seen"] = _int(it.get("viewedLeafCount"))
    if level == "show":
        d["seasons_n"] = _int(it.get("childCount"))
    idx = _num(it.get("index"))
    if level == "season":
        d.update(show_key=_str(it.get("parentRatingKey"), 20), season=idx, show_title=_str(it.get("parentTitle")))
    elif level == "episode":
        d.update(show_key=_str(it.get("grandparentRatingKey"), 20), season_key=_str(it.get("parentRatingKey"), 20),
                 season=_num(it.get("parentIndex")), episode=idx, show_title=_str(it.get("grandparentTitle")))
    return d


# ---------------------------------------------------------------- what the app uses

def scan_items(include_episodes, progress):
    """Read every movie, show, season (and optionally episode). progress(msg, done_inc, total) is called as it goes."""
    machine = server_info(timeout=120).get("machineIdentifier", "")
    same_server(machine)   # says so in the log when it is another one
    plan = []
    for sec in sections():
        if sec["type"] == "movie":
            types = ["movie"]
        elif sec["type"] == "show":
            types = ["show", "season"] + (["episode"] if include_episodes else [])
        else:
            continue
        for t in types:
            try:
                total = section_total(sec["key"], t)
            except Exception:  # noqa: BLE001
                total = 0
            plan.append((sec, t, total))
    progress(None, 0, sum(p[2] for p in plan))
    items = {}
    for sec, t, _ in plan:
        start = 0
        while True:
            progress("Scanning %s (%s)..." % (sec["title"], t), 0, None)
            batch = section_items(sec["key"], t, start)
            for it in batch:
                rec = record(it, t, sec["title"])
                if KEY.fullmatch(rec["key"]):
                    items[rec["key"]] = rec
            start += len(batch)
            scan_on(start)
            progress(None, len(batch), None)
            if len(batch) < PAGE:
                break
    return items, machine


def cast_of(key):
    """Actors (with their photo path) and directors of one movie, show or season (one request, on demand)."""
    it = item(key)
    roles = _list(it, "Role")
    if not roles and _str(it.get("type"), 20) == "season" and KEY.fullmatch(_str(it.get("parentRatingKey"), 20)):
        it = item(_str(it.get("parentRatingKey"), 20))   # a season has no cast of its own: its show's
        roles = _list(it, "Role")
    crew = [{"name": _str(d.get("tag"), 200), "job": "Director", "thumb": _str(d.get("thumb"))}
            for d in _list(it, "Director")[:4] if _str(d.get("tag"), 200)]
    return {"cast": [{"name": _str(r.get("tag"), 200), "role": _str(r.get("role"), 200), "thumb": _str(r.get("thumb"))}
                     for r in roles[:24] if _str(r.get("tag"), 200)],
            "crew": crew,
            "directors": tags_of(it, "Director")[:4], "writers": tags_of(it, "Writer")[:4],
            "studio": _str(it.get("studio"), 200)}


def rate(key, rating, token=None):
    """Your rating (0 to 10) of one item on the server. token: a user's own key (their rating, 0.7.3)."""
    if not KEY.fullmatch(str(key)):
        raise ValueError("not a Plex item id")
    r = float(rating)
    if not 0 <= r <= 10:
        raise ValueError("a rating goes from 0 to 10")
    _request("/:/rate", {"key": key, "identifier": "com.plexapp.plugins.library", "rating": r}, method="PUT", token=token)


def scrobble(key, watched, token=None):
    """0.8.13 Mark watched / unwatched (the whole show or season too) for the account of the key: a user's own Link
    Plex key, never the server's (token is required)."""
    if not KEY.fullmatch(str(key)):
        raise ValueError("not a Plex item id")
    if not token:
        raise ValueError("no Plex link")
    _request("/:/scrobble" if watched else "/:/unscrobble", {"key": key, "identifier": "com.plexapp.plugins.library"},
             method="PUT", token=token)


# ---------------------------------------------------------------- the people of the server (0.9.7, srvpeople.py)
def server_accounts():
    """[{id, name, managed}]: the names the Plex server remembers (its owner, 1, left out), also of who lost access."""
    out = []
    for a in _list(_request("/accounts", timeout=20), "Account"):
        uid, name = str(_num(a.get("id")) if _num(a.get("id")) is not None else ""), _str(a.get("name"), 80).strip()
        if re.fullmatch(r"\d{2,15}", uid) and name:
            out.append({"id": uid, "name": name, "managed": False})
    return out


def tv_people(machine):
    """[{id, name, managed, pending}]: who the server is shared with and who is in its Plex Home, from plex.tv, with the server's
    own key. The answer is XML and carries emails: only the id and the name are taken."""
    from defusedxml import ElementTree as ET
    if not MACHINE.fullmatch(machine or ""):
        raise ValueError("the Plex server did not say its id")
    req = urllib.request.Request("https://plex.tv/api/users", headers={
        "X-Plex-Token": get_secret("plex_token"), "Accept": "application/xml", "X-Plex-Product": "Reviewarr",
        "X-Plex-Version": VERSION, "X-Plex-Client-Identifier": client_id()})
    with _urlopen(req, timeout=20) as r:
        raw = r.read()
    try:
        root = ET.fromstring(raw)
    except Exception:  # noqa: BLE001
        raise ValueError("unexpected answer from plex.tv") from None
    if root.tag != "MediaContainer":
        raise ValueError("unexpected answer from plex.tv")
    out = []
    for u in root.findall("User"):
        uid, name = u.get("id") or "", _str(u.get("title") or u.get("username"), 80).strip()
        home = u.get("home") == "1"
        here = [s for s in u.findall("Server") if s.get("machineIdentifier") == machine]
        if re.fullmatch(r"\d{2,15}", uid) and name and (home or here):
            out.append({"id": uid, "name": name, "managed": home and u.get("restricted") == "1", "pending": bool(here) and all(s.get("pending") == "1" for s in here)})
    return out


# ---------------------------------------------------------------- a user's own account (0.7.3)
# Sign-in with plex.tv (PIN): Reviewarr asks plex.tv for a PIN, the user allows it on app.plex.tv in their browser,
# Reviewarr reads the account and the servers it can open, keeps only the key of the admin's server and forgets the
# account's own token (it could do anything on the account). Every request goes through util.urlopen (public
# addresses only for plex.tv); the token travels only in the X-Plex-Token header.

TV = "https://plex.tv/api/v2"
APP_AUTH = "https://app.plex.tv/auth#?"
PIN_ID = re.compile(r"\d{1,15}")
PIN_CODE = re.compile(r"[A-Za-z0-9]{4,64}")
TOKEN = re.compile(r"[A-Za-z0-9_-]{8,128}")
MACHINE = re.compile(r"[0-9a-f]{8,64}")


def client_id():
    """This Reviewarr's own id on plex.tv (random, made once): it names the device the users allow."""
    from .settings import load_settings, update_section
    cid = load_settings()["integrations"].get("plex_client_id") or ""
    if not re.fullmatch(r"reviewarr-[0-9a-f]{24}", cid):
        import secrets
        cid = "reviewarr-" + secrets.token_hex(12)
        update_section("integrations", plex_client_id=cid)
    return cid


def _tv(path, method="GET", token=None, params=None, timeout=20):
    url = TV + path + ("?" + urllib.parse.urlencode(params) if params else "")
    head = {"Accept": "application/json", "X-Plex-Product": "Reviewarr", "X-Plex-Version": VERSION,
            "X-Plex-Client-Identifier": client_id()}
    if token:
        head["X-Plex-Token"] = token
    req = urllib.request.Request(url, method=method, headers=head, data=b"" if method == "POST" else None)
    with _urlopen(req, timeout=timeout) as r:
        raw = r.read()
    data = json.loads(raw.decode("utf-8") or "null")
    if not isinstance(data, (dict, list)):
        raise ValueError("unexpected answer from plex.tv")
    return data


def pin_create():
    """A new PIN: {id, code}."""
    d = _tv("/pins", "POST", params={"strong": "true"})
    d = d if isinstance(d, dict) else {}
    pid, code = str(d.get("id") if _num(d.get("id")) is not None else ""), _str(d.get("code"), 64)
    if not PIN_ID.fullmatch(pid) or not PIN_CODE.fullmatch(code):
        raise ValueError("unexpected answer from plex.tv")
    return {"id": pid, "code": code}


def auth_url(code):
    """The page of app.plex.tv where the user allows this Reviewarr (opened in their browser)."""
    return APP_AUTH + urllib.parse.urlencode({"clientID": client_id(), "code": code, "context[device][product]": "Reviewarr"})


def pin_token(pid, code):
    """The account token once the user allowed the PIN, else ''."""
    if not PIN_ID.fullmatch(str(pid)) or not PIN_CODE.fullmatch(str(code)):
        raise ValueError("bad PIN")
    d = _tv("/pins/%s" % pid, params={"code": code})
    tok = _str(d.get("authToken") if isinstance(d, dict) else "", 200)
    return tok if TOKEN.fullmatch(tok) else ""


def tv_account(token):
    """{id, name} of the plex.tv account."""
    d = _tv("/user", token=token)
    d = d if isinstance(d, dict) else {}
    uid = str(d.get("id") if _num(d.get("id")) is not None else "")
    if not re.fullmatch(r"\d{1,12}", uid):
        raise ValueError("unexpected answer from plex.tv")
    return {"id": uid, "name": _str(d.get("username") or d.get("title"), 100)}


# 0.8.8 the user's own Plex watchlist, read with their plex.tv account key on Plex's metadata service.
# Fixed host, paths built here (the ratingKey is checked first); answers are data, cut to size.
META = "https://metadata.provider.plex.tv"
META_HOSTS = ("https://discover.provider.plex.tv", META)   # Plex moved the watchlist to discover; the old host as a fallback
RATING_KEY = re.compile(r"[0-9a-f]{12,40}")
WATCHLIST_MAX = 1000
WATCHLIST_PAGE = 100


def _meta(path, token, params=None, timeout=20):
    import urllib.error
    raw, last = None, None
    for host in META_HOSTS:
        url = host + path + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(url, headers={"Accept": "application/json", "X-Plex-Token": token, "X-Plex-Product": "Reviewarr",
                                                   "X-Plex-Version": VERSION, "X-Plex-Client-Identifier": client_id()})
        try:
            with _urlopen(req, timeout=timeout, max_bytes=4 * 1024 * 1024) as r:
                raw = r.read(4 * 1024 * 1024)
            break
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):   # the key: the other host would say the same
                raise
            last = e
    if raw is None:
        raise last
    data = json.loads(raw.decode("utf-8") or "null")
    mc = data.get("MediaContainer") if isinstance(data, dict) else None
    if not isinstance(mc, dict):
        raise ValueError("unexpected answer from Plex")
    return mc


def _tmdb_guid(meta):
    for g in _list(meta, "Guid"):
        m = re.fullmatch(r"tmdb://(\d{1,9})", _str(g.get("id"), 40))
        if m:
            return int(m.group(1))
    return 0


def watchlist(token, known=None):
    """The titles of a plex.tv account's watchlist: (complete, [(ratingKey, kind, tmdb id or 0)]).
    known: {ratingKey: [kind, tmdb id]} already looked up (only new titles cost a second request).
    complete is False when the answer was cut short (then nothing is taken as removed)."""
    known = known if isinstance(known, dict) else {}
    out, start, total = [], 0, None
    while start < WATCHLIST_MAX:
        mc = _meta("/library/sections/watchlist/all", token, {"X-Plex-Container-Start": start, "X-Plex-Container-Size": WATCHLIST_PAGE,
                                                               "includeGuids": 1})
        rows = _list(mc, "Metadata")
        total = _int(mc.get("totalSize")) if _num(mc.get("totalSize")) is not None else total
        for m in rows:
            rk, kind = _str(m.get("ratingKey"), 40), _str(m.get("type"), 10)
            if not RATING_KEY.fullmatch(rk) or kind not in ("movie", "show"):
                continue
            tid = _tmdb_guid(m)
            if not tid and isinstance(known.get(rk), list) and len(known[rk]) == 2:
                tid = known[rk][1] if isinstance(known[rk][1], int) else 0
            if not tid:   # not in the list answer: one look at the title (a failure stops the whole read)
                tid = _tmdb_guid(next(iter(_list(_meta("/library/metadata/%s" % rk, token), "Metadata")), {}))
            out.append((rk, kind, tid))
        start += len(rows)
        if not rows or len(rows) < WATCHLIST_PAGE or (total is not None and start >= total):
            break
    complete = start >= total if total is not None else start < WATCHLIST_MAX
    return complete, out[:WATCHLIST_MAX]


def _meta_put(path, token, params):
    """0.8.14: a change on plex.tv's discover service (the account's watchlist), with that account's own key."""
    url = META_HOSTS[0] + path + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, data=b"", method="PUT", headers={"Accept": "application/json", "X-Plex-Token": token,
                                 "X-Plex-Product": "Reviewarr", "X-Plex-Version": VERSION, "X-Plex-Client-Identifier": client_id()})
    with _urlopen(req, timeout=20, max_bytes=256 * 1024) as r:
        r.read(256 * 1024)


def set_watchlist(token, rating_key, on):
    """0.8.14: add or remove a title on the plex.tv account's watchlist (rating_key: its plex.tv id)."""
    if not RATING_KEY.fullmatch(str(rating_key or "")):
        raise ValueError("not a plex.tv title")
    _meta_put("/actions/addToWatchlist" if on else "/actions/removeFromWatchlist", token, {"ratingKey": rating_key})


def plextv_key(token, kind, tmdb_id, title, year=None):
    """0.8.14: the plex.tv id of a title the server does not have, found by its title on plex.tv and checked by its
    TMDB id (never a guess: '' when no result has that TMDB id)."""
    if kind not in ("movie", "show") or not tmdb_id or not title:
        return ""
    mc = _meta("/library/search", token, {"query": str(title)[:120], "limit": 10, "searchTypes": "movies" if kind == "movie" else "tv",
                                          "searchProviders": "discover", "includeMetadata": 1, "includeGuids": 1})
    rows = []
    for sr in _list(mc, "SearchResults"):
        for r in _list(sr, "SearchResult"):
            m = r.get("Metadata") if isinstance(r.get("Metadata"), dict) else None
            if m:
                rows.append(m)
    for m in rows[:6]:
        rk = _str(m.get("ratingKey"), 40)
        if not RATING_KEY.fullmatch(rk) or _str(m.get("type"), 10) != kind:
            continue
        tid = _tmdb_guid(m) or _tmdb_guid(next(iter(_list(_meta("/library/metadata/%s" % rk, token, {"includeGuids": 1}), "Metadata")), {}))
        if tid == int(tmdb_id):
            return rk
    return ""


def watchlist_size(token):
    """How many titles are on the watchlist (one small request)."""
    mc = _meta("/library/sections/watchlist/all", token, {"X-Plex-Container-Start": 0, "X-Plex-Container-Size": 1})
    return max(0, _int(mc.get("totalSize")))


def server_access(token, machine):
    """The key of the server `machine` for this account ({token, name, owned}), or None when it cannot open it."""
    if not MACHINE.fullmatch(str(machine or "")):
        raise ValueError("unknown server id")
    data = _tv("/resources", token=token, params={"includeHttps": 1, "includeRelay": 0})
    for r in data if isinstance(data, list) else []:
        if not isinstance(r, dict) or _str(r.get("clientIdentifier"), 64) != machine or "server" not in _str(r.get("provides"), 100):
            continue
        tok = _str(r.get("accessToken"), 200)
        if TOKEN.fullmatch(tok):
            return {"token": tok, "name": _str(r.get("name"), 200), "owned": r.get("owned") is True}
    return None


def user_items(token, progress=None, ratings=None):
    """What this account watched on the admin's server, read with its own key:
    [(ratingKey, watched, last watched ISO, episodes not watched or -1)]. ratings: a dict that gets this account's
    own ratings {ratingKey: 0-10} (0.8.14, Ratings sync), from the same pages."""
    out = []
    for sec in sections(token):
        types = ["movie"] if sec["type"] == "movie" else ["show", "season", "episode"] if sec["type"] == "show" else []
        for t in types:
            start = 0
            while True:
                batch = _list(_section_page(sec["key"], t, start, PAGE, token=token), "Metadata")
                for it in batch:
                    k = _str(it.get("ratingKey"), 20)
                    if not KEY.fullmatch(k):
                        continue
                    at = iso_of(it.get("lastViewedAt"))
                    ur = _num(it.get("userRating")) if ratings is not None else None
                    if ur is not None and 0 < ur <= 10:
                        ratings[k] = ur
                    if t in ("show", "season"):
                        total, seen = _int(it.get("leafCount")), _int(it.get("viewedLeafCount"))
                        if seen or at:
                            out.append((k, total > 0 and seen >= total, at, max(0, total - seen) if total else -1))
                    elif _int(it.get("viewCount")) > 0:
                        out.append((k, True, at, -1))
                start += len(batch)
                if progress:
                    progress(len(batch))
                if len(batch) < PAGE or start >= 200000:
                    break
    return out


PLEX_IMG = re.compile(r"/library/[\w/.:%-]{1,300}|https://(metadata-static\.plex\.tv|image\.tmdb\.org|assets\.fanart\.tv|"
                      r"artworks\.thetvdb\.com|thetvdb\.com|metadata\.provider\.plex\.tv)/[\w/.%:=?&-]{1,400}")


def fetch_image(path, width, height):
    """JPEG bytes of a Plex image, resized by Plex. The token travels in a header, never in a URL we log.
    Plex fetches `path` itself: only its own library paths and the known artwork sites are passed (metadata is
    external data: a crafted thumb address must not make Plex fetch from the local network for us)."""
    if not PLEX_IMG.fullmatch(path or ""):
        raise ValueError("not an image address Reviewarr asks Plex for")
    q = urllib.parse.urlencode({"width": width, "height": height, "minSize": 1, "upscale": 1, "url": path})
    req = urllib.request.Request("%s/photo/:/transcode?%s" % (integ("plex_url"), q),
                                 headers={"X-Plex-Token": get_secret("plex_token"), "Accept": "image/*"})
    with _urlopen(req, timeout=20) as r:
        ctype = r.headers.get("Content-Type", "")
        data = r.read(6 * 1024 * 1024 + 1)
    from .feeds import picture_type
    if not ctype.startswith("image/") or not picture_type(data) or len(data) > 6 * 1024 * 1024:
        raise ValueError("not an image")
    return data


def test():
    try:
        info = server_info(timeout=20)
        return {"ok": True, "server": info["friendlyName"], "version": info["version"], "user": info["myPlexUsername"]}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "msg": safe_error(e)}
