"""Jellyfin media source (0.7.1): reading the library with the admin's API key, fetching artwork and cast.

Built like plex.py: every request goes through util.urlopen, so the network guard checks the address (the Jellyfin
server an admin configured, exact host and port), a redirect to another site drops the key, answers have a size and
time limit. Jellyfin answers in JSON. The key travels only in a header, never in a URL. Every id the server sends is
checked before it is put in a path.

In the library a Jellyfin item has the key "jf" + its id. A title that is also on Plex stays one title (the Plex
one): it only gains the Jellyfin id (field "jf"), used for artwork and the Jellyfin button.

0.8.11: Emby (emby.py) speaks the same API, Jellyfin being born from it. The client is the class MediaServer, one
instance per server: Jellyfin here (the module's functions are its methods, so callers did not change), Emby in
emby.py with its own differences (numeric ids, the X-Emby-Token header, the /emby path, its web app's links)."""
import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta

from . import VERSION
from .logs import log
from .secretbox import get_secret
from .settings import integ
from .util import finite, safe_error, scan_on
from .util import urlopen as _urlopen

ID = re.compile(r"[0-9a-f]{32}")
PREFIX = "jf"
PAGE = 200
LEVEL = {"Movie": "movie", "Series": "show", "Season": "season", "Episode": "episode"}
TYPE = {v: k for k, v in LEVEL.items()}
# 0.8.19: each level asks only for what record() reads. With the same long list for all, the server looked up the people,
# the studios and the plot of every episode (tens of thousands, about 2 s each 200) and Reviewarr threw them away.
_BASE = "ProviderIds,DateCreated,PremiereDate,CommunityRating,CriticRating"
_TITLE = _BASE + ",Genres,Overview,ProductionLocations,Studios,People"
FIELDS = {"movie": _TITLE, "show": _TITLE + ",ChildCount,RecursiveItemCount",
          "season": "DateCreated,PremiereDate,Overview,ChildCount,RecursiveItemCount", "episode": _BASE}
EMBY_MORE = ",ProductionYear"   # 0.9.7: Emby gives the year only when asked (Jellyfin always does)
IMG = {"poster": "Primary", "backdrop": "Backdrop", "still": "Primary"}
DEVICE = re.compile(r"reviewarr(-[0-9a-f]{16})?")
TOKEN = re.compile(r"[0-9A-Za-z]{16,128}")


def _list(v):
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def _str(v, n=500):
    return v[:n] if isinstance(v, str) else ("" if v is None or isinstance(v, (dict, list, bool)) else str(v)[:n])


def _num(v):
    return finite(v)


def _int(v):
    n = _num(v)
    return int(n) if n is not None else 0


def _provider(it, name):
    p = it.get("ProviderIds")
    if not isinstance(p, dict):
        return ""
    for k, v in p.items():
        if isinstance(k, str) and k.lower() == name:
            return _str(v, 40)
    return ""


def imdb_of(it):
    v = _provider(it, "imdb")
    return v if re.fullmatch(r"tt\d{1,12}", v) else ""


def tmdb_of(it):
    v = _provider(it, "tmdb")
    return v if v.isdigit() else ""


def tvdb_of(it):
    v = _provider(it, "tvdb")
    return v if v.isdigit() else ""


def iso_of(v):
    """'2024-05-01T10:20:30.0000000Z' → '2024-05-01T10:20:30+00:00' (UTC), or ''."""
    s = _str(v, 40)
    return s[:19] + "+00:00" if re.match(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", s) else ""


def _date(v):
    """The day of a premiere. Emby keeps the midnight of its own clock and answers in UTC ('1995-04-30T22:00:00Z' for 1 May in
    Rome): the nearest midnight is the day (0.9.7, seen on a real Emby)."""
    s = _str(v, 40)
    try:
        day = date.fromisoformat(s[:10])
        return (day + timedelta(days=1) if re.match(r"T(1[2-9]|2[0-3]):", s[10:]) else day).isoformat()
    except (ValueError, OverflowError):
        return ""


def _names(v, n):
    return [x for x in (_str(t, 200) for t in (v or []) if isinstance(t, str)) if x][:n] if isinstance(v, list) else []


def _people(it, kind):
    return [_str(p.get("Name"), 200) for p in _list(it.get("People")) if _str(p.get("Type"), 20) == kind and _str(p.get("Name"), 200)]


def _images(it):
    tags = it.get("ImageTags")
    back = it.get("BackdropImageTags")
    return bool(isinstance(tags, dict) and tags.get("Primary")), bool(isinstance(back, list) and back)


def device_of(owner):
    """The DeviceId of one Reviewarr user's link (a hash: the user name never goes to the server). 0.9.7: with this Reviewarr's
    own id, or two Reviewarrs on the same Jellyfin end each other's link (one sign-in per device; the older keys still work)."""
    from .plex import client_id
    return "reviewarr-" + hashlib.sha256(("rv-link:%s:%s" % (client_id(), owner.lower())).encode()).hexdigest()[:16]


class NoThumbs(ValueError):
    """This server keeps no Like or Dislike (Emby 4.10 answers yes and forgets them). Its text is for the page."""


class NoLibraries(ValueError):
    """0.9.9: the server takes the key and refuses it the list of the libraries. The text is fixed, so it can be shown."""

    def __init__(self, name):
        super().__init__("%s accepted the key, but the key cannot list any movie or show library. Use a key with administrator rights, "
                         "or of a user who can see the libraries." % name)


class MediaServer:
    """One Jellyfin-like server. Every difference between Jellyfin and Emby is an attribute here; `mod` is the module
    whose _urlopen is used (tests replace it there)."""

    def __init__(self, mod, name, source, prefix, setting, id_re, base="", emby=False):
        self.mod, self.name, self.source, self.prefix, self.setting = mod, name, source, prefix, setting
        self.ID, self.base, self.emby = id_re, base, emby
        self.thumbs = None   # Emby: whether it keeps a Like or Dislike, known after the first one (0.9.7)
        self.fields = (prefix, prefix + "_p", prefix + "_b")   # id, has a poster, has a backdrop
        self.photo = prefix + "p:"                            # a cast photo: '<prefix>p:<person id>'

    # ------------------------------------------------------------ settings
    def url(self):
        return integ(self.setting + "_url")

    def key(self):
        return get_secret(self.setting + "_key")

    def configured(self):
        return bool(self.url() and self.key())

    def web_url(self):
        """The web app for title links: the address chosen in Settings; without one, the server's own address for
        admins only (other users must not learn the server's internal address, as with Plex). '' = no button."""
        if integ(self.setting + "_web_url"):
            return integ(self.setting + "_web_url")
        from flask import has_request_context
        from .auth import is_admin
        if has_request_context() and not is_admin():
            return ""
        return self.url()

    def item_link(self, base, iid, server):
        if self.emby:
            return "%s/web/index.html#!/item?id=%s&serverId=%s" % (base, iid, server)
        return "%s/web/#/details?id=%s&serverId=%s" % (base, iid, server)

    # ------------------------------------------------------------ ids
    def clean_id(self, v):
        """An id as Reviewarr keeps it (Jellyfin: 32 lowercase hex characters; Emby: digits, or 32 hex on old
        servers), or ''."""
        s = v.replace("-", "").lower() if isinstance(v, str) else ""
        return s if self.ID.fullmatch(s) else ""

    def key_of(self, iid):
        return self.prefix + iid

    def id_of(self, key):
        """The server's id of a library key '<prefix><id>', or ''."""
        k, n = str(key or ""), len(self.prefix)
        return k[n:] if k.startswith(self.prefix) and self.ID.fullmatch(k[n:]) else ""

    # ------------------------------------------------------------ the client
    def headers(self, token, device="reviewarr"):
        """device: each user's own link has its own DeviceId (the server keeps one sign-in per user and device)."""
        if not DEVICE.fullmatch(device):
            raise ValueError("bad device id")
        head = 'MediaBrowser Client="Reviewarr", Device="Reviewarr", DeviceId="%s", Version="%s"' % (device, VERSION)
        if self.emby:   # Emby: who is asking in X-Emby-Authorization, the key in X-Emby-Token (its documented header)
            out = {"X-Emby-Authorization": head}
            if token:
                out["X-Emby-Token"] = token
            return out
        return {"Authorization": head + (', Token="%s"' % token if token else "")}

    def request(self, path, params=None, timeout=30, url=None, token=None, extra_origin=None, body=None, device="reviewarr", method=None):
        """One JSON answer. path is built here, never taken from outside. body: a POST with that JSON."""
        if url is None:
            if not self.configured():
                raise RuntimeError("%s is not configured. Set it up in Settings › Integrations." % self.name)
            url, token = self.url(), self.key()
        full = url.rstrip("/") + self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        head = dict(self.headers(token, device), Accept="application/json")
        data = None
        if body is not None:
            data, head["Content-Type"] = json.dumps(body).encode(), "application/json"
        req = urllib.request.Request(full, data=data, headers=head, method=method or ("POST" if body is not None else "GET"))
        with self.mod._urlopen(req, timeout=timeout, extra_origin=extra_origin) as r:
            raw = r.read()
        data = json.loads(raw.decode("utf-8").strip() or "{}")
        if not isinstance(data, (dict, list)):
            raise ValueError("unexpected answer from %s" % self.name)
        return data

    def set_played(self, uid, token, device, iid, watched, at=None):
        """0.8.13 Mark watched / unwatched for one user, with the token of their own link (a show or season: every
        episode). at (0.9.7, a UTC datetime): when; without it the server may keep the date of an older play."""
        when = None if not at else {"DatePlayed": at.strftime("%Y%m%d%H%M%S")} if self.emby else {"datePlayed": at.strftime("%Y-%m-%dT%H:%M:%SZ")}
        iid, uid = self.clean_id(iid), self.clean_id(uid)
        if not iid or not uid or not token:
            raise ValueError("not a %s title or link" % self.name)
        self.request("/Users/%s/PlayedItems/%s" % (uid, iid), params=when if watched else None, url=self.url(), token=token, device=device, timeout=20,
                     body={}, method="POST" if watched else "DELETE")

    def set_like(self, uid, token, device, iid, likes):
        """0.8.13: Like (True), Dislike (False) or no thumb (None) for one user, with their own link: the
        only personal rating Jellyfin and Emby keep (POST / DELETE /Users/{user}/Items/{item}/Rating)."""
        iid, uid = self.clean_id(iid), self.clean_id(uid)
        if not iid or not uid or not token:
            raise ValueError("not a %s title or link" % self.name)
        path = "/Users/%s/Items/%s/Rating" % (uid, iid)
        if likes is None:
            self.request(path, url=self.url(), token=token, device=device, timeout=20, body={}, method="DELETE")
        else:
            d = self.request(path, {"Likes": "true" if likes else "false"}, url=self.url(), token=token, device=device, timeout=20,
                             body={}, method="POST")
            if self.emby:   # 0.9.7: its answer says whether the thumb was kept
                self.thumbs = isinstance(d, dict) and isinstance(d.get("Likes"), bool)
                if not self.thumbs:
                    raise NoThumbs("this version of Emby keeps no Like or Dislike: your rating stays in Reviewarr")

    def server_info(self, timeout=30, url=None, token=None, extra_origin=None):
        d = self.request("/System/Info", timeout=timeout, url=url, token=token, extra_origin=extra_origin)
        d = d if isinstance(d, dict) else {}
        sid = _str(d.get("Id"), 64).replace("-", "").lower()
        return {"name": _str(d.get("ServerName"), 200), "version": _str(d.get("Version"), 40),
                "id": sid if ID.fullmatch(sid) else ""}

    def libraries(self):
        """Movie and show libraries: [{id, type 'movie'|'show', title}]."""
        out, limited = self.find_libraries()
        if limited:
            log("app", "The %s key has no administrator rights: only the libraries its user can see are read" % self.name)
        return out

    def find_libraries(self, **how):
        """(libraries, limited). The list is for administrators: a server that gives a key no such rights answers 403, and
        then (0.9.9, Jellyfin only) the views of the key's own user are read: limited. None of those is an error, never an
        empty library. how: url, token, extra_origin and timeout of a test, as in server_info."""
        try:
            return self._folders(self.request("/Library/VirtualFolders", **how), "ItemId"), False
        except urllib.error.HTTPError as e:
            if e.code != 403 or self.emby:
                raise
        try:
            d = self.request("/UserViews", **how)
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404):
                raise NoLibraries(self.name) from e
            raise
        out = self._folders(d.get("Items") if isinstance(d, dict) else None, "Id")
        if not out:
            raise NoLibraries(self.name)
        return out, True

    def _folders(self, rows, field):
        out = []
        for f in _list(rows):
            kind = {"movies": "movie", "tvshows": "show"}.get(_str(f.get("CollectionType"), 20))
            fid = self.clean_id(f.get(field))
            if kind and fid:
                out.append({"id": fid, "type": kind, "title": _str(f.get("Name"), 200)})
        return out

    def _page(self, lib_id, level, start, size, timeout=120):
        # 0.8.3: CollapseBoxSetItems false: with "Group movies into collections" on, Jellyfin otherwise answers with
        # the collections (BoxSet) in place of the movies they hold, and they entered Movies as if they were movies
        params = {"ParentId": lib_id, "Recursive": "true", "IncludeItemTypes": TYPE[level], "Fields": FIELDS[level] + (EMBY_MORE if self.emby else ""),
                  "StartIndex": start, "Limit": size, "CollapseBoxSetItems": "false", "EnableUserData": "false",
                  "EnableTotalRecordCount": "false" if size else "true"}   # the count only when it is what is asked
        d = self.request("/Items", params, timeout=timeout)
        return d if isinstance(d, dict) else {}

    def library_total(self, lib_id, level):
        return _int(self._page(lib_id, level, 0, 0).get("TotalRecordCount"))

    def library_items(self, lib_id, level, start, size=PAGE):
        return _list(self._page(lib_id, level, start, size).get("Items"))

    # ------------------------------------------------------------ reading one item
    def record(self, it, level, section_title):
        """The library entry of one item, in the same shape as plex.record (no viewing data: it comes with the
        user's own link)."""
        from .plex import is_anime
        jid = self.clean_id(it.get("Id"))
        year = _num(it.get("ProductionYear"))
        poster, backdrop = _images(it)
        f_id, f_p, f_b = self.fields
        d = {
            "key": self.key_of(jid) if jid else "", "level": level, "title": _str(it.get("Name")), "source": self.source,
            "year": int(year) if year else "",
            "imdb": imdb_of(it) if level != "season" else "", "tmdb": tmdb_of(it) if level in ("movie", "show") else "",
            "tvdb": tvdb_of(it) if level == "show" else "",
            "rating": None, "watched": False, "section": section_title, "added": iso_of(it.get("DateCreated")),
            "watched_at": "", "released": _date(it.get("PremiereDate")),
            "show_key": "", "season_key": "", "season": None, "episode": None, "show_title": "",
            "thumb": "", "art": "", f_id: jid, f_p: poster, f_b: backdrop,
        }
        if level in ("movie", "show", "season"):
            d["summary"] = _str(it.get("Overview"), 900)
        if level in ("movie", "show", "episode"):
            aud = {}
            cr, rt = _num(it.get("CommunityRating")), _num(it.get("CriticRating"))
            if cr is not None and 0 <= cr <= 10:
                aud["tmdb"] = round(float(cr), 1)
            if rt is not None and 0 <= rt <= 100:
                aud["rt"] = int(round(rt))
            if aud:
                d["aud"] = aud
        if level in ("movie", "show"):
            genres = _names(it.get("Genres"), 20)
            countries = _names(it.get("ProductionLocations"), 3)
            d["genres"] = genres
            d["countries"] = countries
            d["anime"] = is_anime(genres, countries, section_title)
            studios = [_str(s.get("Name"), 80) for s in _list(it.get("Studios"))]
            d["studio"] = studios[0] if studios else ""
            d["directors"] = _people(it, "Director")[:3]
            d["actors"] = _people(it, "Actor")[:4]
        if level in ("movie", "episode"):
            d["minutes"] = int(_int(it.get("RunTimeTicks")) / 600000000)
        if level in ("show", "season"):
            d["eps_total"] = _int(it.get("RecursiveItemCount")) or (_int(it.get("ChildCount")) if level == "season" else 0)
            d["eps_seen"] = 0
        if level == "show":
            d["seasons_n"] = _int(it.get("ChildCount"))
        idx = _num(it.get("IndexNumber"))
        show = self.clean_id(it.get("SeriesId"))
        if level == "season":
            d.update(show_key=self.key_of(show) if show else "", season=idx, show_title=_str(it.get("SeriesName")))
        elif level == "episode":
            season = self.clean_id(it.get("SeasonId"))
            d.update(show_key=self.key_of(show) if show else "", season_key=self.key_of(season) if season else "",
                     season=_num(it.get("ParentIndexNumber")), episode=idx, show_title=_str(it.get("SeriesName")))
        return d

    # ------------------------------------------------------------ what the app uses
    def scan_items(self, include_episodes, progress):
        """Every movie, show, season (and optionally episode) of the movie and show libraries. Returns (items, server id)."""
        server = self.server_info(timeout=120).get("id", "")
        plan, libs = [], self.libraries()
        for lb in libs:
            levels = ["movie"] if lb["type"] == "movie" else ["show", "season"] + (["episode"] if include_episodes else [])
            for lv in levels:
                try:
                    total = self.library_total(lb["id"], lv)
                except Exception:  # noqa: BLE001
                    total = 0
                plan.append((lb, lv, total))
        progress(None, 0, sum(p[2] for p in plan))
        items = {}
        for lb, lv, _ in plan:
            start = 0
            while True:
                progress("Scanning %s on %s (%s)..." % (lb["title"], self.name, lv), 0, None)
                batch = self.library_items(lb["id"], lv, start)
                for it in batch:
                    kind = _str(it.get("Type"), 20)
                    if kind and kind != TYPE[lv]:   # a collection (BoxSet), a folder...: never a title of the library
                        continue
                    rec = self.record(it, lv, lb["title"])
                    if rec["key"]:
                        items[rec["key"]] = rec
                start += len(batch)
                scan_on(start)
                progress(None, len(batch), None)
                if len(batch) < PAGE:
                    break
        self._count(items, None if include_episodes else [lb for lb in libs if lb["type"] == "show"])
        return items, server

    def _count(self, items, libs):
        """0.9.7: without a user, Emby says how many episodes neither a show nor a season has, and Jellyfin not the show's: with a
        scan without episodes (libs) they are counted from a bare list, never kept. A show has what its seasons have."""
        seasons = [i for i in items.values() if i["level"] == "season"]
        if libs and any(not i["eps_total"] for i in seasons):
            n = {}
            for lb in libs:
                start = 0
                while True:
                    d = self.request("/Items", {"ParentId": lb["id"], "Recursive": "true", "IncludeItemTypes": TYPE["episode"], "Fields": "", "EnableImages": "false",
                                                "EnableUserData": "false", "EnableTotalRecordCount": "false", "CollapseBoxSetItems": "false", "StartIndex": start, "Limit": PAGE}, timeout=120)
                    batch = _list(d.get("Items")) if isinstance(d, dict) else []
                    for it in batch:
                        k = self.key_of(self.clean_id(it.get("SeasonId")))
                        n[k] = n.get(k, 0) + 1
                    start += len(batch)
                    scan_on(start)
                    if len(batch) < PAGE:
                        break
            for i in seasons:
                i["eps_total"] = i["eps_total"] or n.get(i["key"], 0)
        shows = {}
        for i in seasons:
            shows[i["show_key"]] = shows.get(i["show_key"], 0) + i["eps_total"]
        for k, total in shows.items():
            if k in items and not items[k]["eps_total"]:
                items[k]["eps_total"] = total

    # ------------------------------------------------------------ a user's own account (0.7.3)
    def authenticate(self, username, password, device):
        """Signs in on the admin's server with the user's own name and password (sent only there, never kept).
        Returns {token, user_id, name, admin}; raises on a wrong answer."""
        if not self.url():
            raise RuntimeError("%s is not configured." % self.name)
        d = self.request("/Users/AuthenticateByName", url=self.url(), token="", device=device,
                         body={"Username": username, "Pw": password})
        d = d if isinstance(d, dict) else {}
        user = d.get("User") if isinstance(d.get("User"), dict) else {}
        token, uid = _str(d.get("AccessToken"), 200), self.clean_id(user.get("Id"))
        if not TOKEN.fullmatch(token) or not uid:
            raise ValueError("unexpected answer from %s" % self.name)
        pol = user.get("Policy") if isinstance(user.get("Policy"), dict) else {}
        return {"token": token, "user_id": uid, "name": _str(user.get("Name"), 100), "admin": pol.get("IsAdministrator") is True}

    # ------------------------------------------------------------ Quick Connect (Jellyfin, 0.8.13)
    def qc_start(self, device):
        """Asks Jellyfin for a Quick Connect code: the user types it in Jellyfin (user menu › Quick Connect), signed in
        there as themselves. Returns {secret, code}; the secret never leaves Reviewarr. Raises when Quick Connect is
        off on the server (HTTP 401 / 403)."""
        if self.emby or not self.url():
            raise RuntimeError("Quick Connect is not available.")
        try:
            d = self.request("/QuickConnect/Initiate", url=self.url(), token="", device=device, body={}, timeout=15)
        except urllib.error.HTTPError as e:
            if e.code != 405:   # Jellyfin 10.8 opens it with GET
                raise
            d = self.request("/QuickConnect/Initiate", url=self.url(), token="", device=device, timeout=15)
        d = d if isinstance(d, dict) else {}
        secret, code = _str(d.get("Secret"), 200), _str(d.get("Code"), 20)
        if not re.fullmatch(r"[0-9A-Za-z]{16,200}", secret) or not re.fullmatch(r"\d{4,10}", code):
            raise ValueError("unexpected answer from %s" % self.name)
        return {"secret": secret, "code": code}

    def qc_ready(self, secret, device):
        """Has the user typed the code in Jellyfin yet?"""
        d = self.request("/QuickConnect/Connect", {"secret": secret}, url=self.url(), token="", device=device, timeout=15)
        return isinstance(d, dict) and d.get("Authenticated") is True

    def qc_authenticate(self, secret, device):
        """The sign-in the approved code gives: {token, user_id, name, admin}, like authenticate()."""
        d = self.request("/Users/AuthenticateWithQuickConnect", url=self.url(), token="", device=device, body={"Secret": secret})
        d = d if isinstance(d, dict) else {}
        user = d.get("User") if isinstance(d.get("User"), dict) else {}
        token, uid = _str(d.get("AccessToken"), 200), self.clean_id(user.get("Id"))
        if not TOKEN.fullmatch(token) or not uid:
            raise ValueError("unexpected answer from %s" % self.name)
        pol = user.get("Policy") if isinstance(user.get("Policy"), dict) else {}
        return {"token": token, "user_id": uid, "name": _str(user.get("Name"), 100), "admin": pol.get("IsAdministrator") is True}

    def logout(self, token, device):
        """Tells the server to forget the key of a link (Unlink). Best effort: the key is removed here anyway."""
        self.request("/Sessions/Logout", url=self.url(), token=token, device=device, body={}, timeout=15)

    def user_items(self, uid, token, device, types, played_only, progress=None, ratings=None):
        """The user's own data (UserData) of every item of these types, a page at a time:
        [(id, played, last played ISO, unplayed episodes or -1)]. ratings: a dict that gets the user's thumbs
        {id: 1 Like, 0 Dislike} (0.8.14, Ratings sync)."""
        if not self.clean_id(uid):
            raise ValueError("not a %s user id" % self.name)
        out, start = [], 0
        while True:
            params = {"Recursive": "true", "IncludeItemTypes": ",".join(TYPE[t] for t in types), "EnableUserData": "true",
                      "Fields": "UserDataLastPlayedDate" if self.emby else "", "EnableImages": "false", "StartIndex": start, "Limit": PAGE, "CollapseBoxSetItems": "false"}
            if played_only:
                params["IsPlayed"] = "true"
            d = self.request("/Users/%s/Items" % uid, params, url=self.url(), token=token, device=device, timeout=120)
            batch = _list(d.get("Items")) if isinstance(d, dict) else []
            for it in batch:
                jid = self.clean_id(it.get("Id"))
                ud = it.get("UserData") if isinstance(it.get("UserData"), dict) else {}
                if not jid:
                    continue
                if ratings is not None and isinstance(ud.get("Likes"), bool):
                    ratings[jid] = 1.0 if ud["Likes"] else 0.0
                unpl = _num(ud.get("UnplayedItemCount"))
                out.append((jid, ud.get("Played") is True, iso_of(ud.get("LastPlayedDate")), int(unpl) if unpl is not None and unpl >= 0 else -1))
            start += len(batch)
            if progress:
                progress(len(batch))
            if len(batch) < PAGE or start >= 200000:
                break
        return out

    def fetch_image(self, jid, kind, width, height, index=0):
        """Image bytes of one item, resized by the server. Only checked ids and fixed image types are asked."""
        if not self.ID.fullmatch(jid or "") or kind not in IMG:
            raise ValueError("not a %s image Reviewarr asks for" % self.name)
        path = "/Items/%s/Images/%s" % (jid, IMG[kind]) + ("/%d" % int(index) if kind == "backdrop" else "")
        q = {"maxWidth": width, "maxHeight": height, "quality": 90}
        if not self.emby:   # Emby sends its stored format (JPEG for almost every poster); any image/* is accepted
            q["format"] = "Jpg"
        req = urllib.request.Request("%s%s%s?%s" % (self.url().rstrip("/"), self.base, path, urllib.parse.urlencode(q)),
                                     headers=dict(self.headers(self.key()), Accept="image/*"))
        with self.mod._urlopen(req, timeout=20) as r:
            ctype = r.headers.get("Content-Type", "")
            data = r.read(6 * 1024 * 1024 + 1)
        from .feeds import picture_type
        if not ctype.startswith("image/") or not picture_type(data) or len(data) > 6 * 1024 * 1024:
            raise ValueError("not an image")
        return data

    def cast_of(self, jid):
        """Actors (photo as '<prefix>p:<person id>'), directors, writers and studio of one item (one request, on demand)."""
        if not self.ID.fullmatch(jid or ""):
            raise ValueError("not a %s item id" % self.name)
        d = self.request("/Items", {"Ids": jid, "Fields": "People,Studios,ParentId,SeriesId"})
        found = _list(d.get("Items")) if isinstance(d, dict) else []
        if not found:
            raise LookupError("the server does not know this item")
        it = found[0]
        if not _list(it.get("People")) and _str(it.get("Type"), 20) == "Season" and self.clean_id(it.get("SeriesId")):
            return self.cast_of(self.clean_id(it.get("SeriesId")))   # a season has no cast of its own: its show's
        cast = []
        for p in _list(it.get("People")):
            if _str(p.get("Type"), 20) != "Actor" or not _str(p.get("Name"), 200):
                continue
            pid = self.clean_id(p.get("Id"))
            cast.append({"name": _str(p.get("Name"), 200), "role": _str(p.get("Role"), 200),
                         "thumb": self.photo + pid if pid and p.get("PrimaryImageTag") else ""})
            if len(cast) >= 24:
                break
        studios = [_str(s.get("Name"), 200) for s in _list(it.get("Studios"))]
        return {"cast": cast, "crew": [{"name": n, "job": "Director", "thumb": ""} for n in _people(it, "Director")[:4]],
                "directors": _people(it, "Director")[:4], "writers": _people(it, "Writer")[:4],
                "studio": studios[0] if studios else ""}

    def test(self):
        try:
            info = self.server_info(timeout=20)
            return {"ok": True, "server": info["name"], "version": info["version"]}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "msg": safe_error(e)}


def _bind(server, names):
    """The module-level functions of a server module: its instance's methods (callers keep `jellyfin.scan_items`...)."""
    return {n: getattr(server, n) for n in names}


API = ("configured", "web_url", "item_link", "clean_id", "key_of", "id_of", "server_info", "libraries", "library_total",
       "library_items", "record", "scan_items", "authenticate", "logout", "user_items", "fetch_image", "cast_of", "test")

import sys  # noqa: E402

SERVER = MediaServer(sys.modules[__name__], "Jellyfin", "jellyfin", PREFIX, "jellyfin", ID)
globals().update(_bind(SERVER, API))
