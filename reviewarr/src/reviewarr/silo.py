"""Silo media source (0.8.13): Silo's own API (/api/v2), read with an API key of a Silo admin.

Silo (siloserver.org) is a media server in prerelease; its native API is documented by an OpenAPI file in its
repository (contracts/api/v2/openapi.json). What Reviewarr uses, all read only:
- GET /admin/catalog/items   movies, series and episodes with their IMDb / TMDB / TVDB ids (scope admin:monitor:read);
- GET /user/libraries         the library names (scope libraries:read);
- GET /admin/users/{id}/profiles and /admin/playback-history   a linked user's profile and the plays it finished;
- GET /admin/users/{id}/profiles/{p}/catalog   the profile's own watched flags, only with an unscoped key (optional);
- POST /auth/device/start, /poll, /cancel, /auth/logout   Link Silo (Settings › My servers): the user approves a code
  in Silo, signed in there as themselves; the session it gives is closed at once, nothing of it is kept.

Built like jellyfin.py (its MediaServer interface, so the library, the links, the artwork and the Tracearr plays treat
Silo like the others): every request goes through util.urlopen (the network guard: only the Silo address an admin
configured may be local), the key travels only in the Authorization header, every id Silo sends is checked before it
goes into a path. A Silo content id (for example "movie:heat-1995" style ids, only letters, digits, '.', '_' and '-')
becomes the library key "si_" + id. Silo lists no seasons: a season is made from its episodes, with the id
"<series id>~s<number>" (Tracearr writes it "<series id>/season/<number>", see season_of)."""
import base64
import hashlib
import json
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import VERSION, netguard
from .jellyfin import MediaServer, _int, _list, _num, _str, iso_of
from .util import safe_error, scan_on
from .util import urlopen as _urlopen  # noqa: F401  (replaced by the tests; used through SERVER.mod)

CID = r"[A-Za-z0-9][A-Za-z0-9._-]{0,159}"
ID = re.compile(CID + r"(?:~s\d{1,4})?")
ACCOUNT = re.compile(r"[A-Za-z0-9._-]{1,64}")
PREFIX = "si_"
PAGE = 200
API = "/api/v2"
# 0.8.19: Silo answers 409 (capability_disabled) for watchlist titles outside the library while its own requests are off
REQUESTS_OFF = ("Requests are switched off in Silo, and only with them on does Silo keep titles your library does not have: "
                "turn on Allow requests in Silo's admin settings (Requests)")
TOKEN = re.compile(r"[A-Za-z0-9._~+/=-]{16,4096}")
POSTER = re.compile(r"/api/v2/[A-Za-z0-9._~%/-]{1,500}(\?[A-Za-z0-9._~%=&-]{0,800})?")
LEVEL = {"movie": "movie", "series": "show", "episode": "episode"}
MOVIE_LIBS = {"movie", "movies", "film", "films"}
SHOW_LIBS = {"series", "show", "shows", "tv", "tvshows", "anime"}
MAX_PLAYS = 50000
RETRIES = 6
_sleep = time.sleep   # replaced by the tests
PER_SECOND = 15       # Silo's standard tier allows 20 requests a second per key: Reviewarr stays below it
_pace_lock, _pace_at = threading.Lock(), [0.0]
KEY_RE = re.compile(r"sa_[A-Za-z0-9_-]{8,200}")
REQUEST_SCOPE = "requests"   # 0.9.9: titles the library does not have go on the watchlist only with this one (Silo may make a request of them)
RATING_SCOPES = ("ratings:write", "watch:write")   # 0.8.13: a personal key's scope that may set ratings (Silo 3339: watch:write)


def _pace():
    """At most PER_SECOND requests a second to Silo, whatever thread asks."""
    netguard.waits()
    with _pace_lock:
        wait = _pace_at[0] + 1.0 / PER_SECOND - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _pace_at[0] = time.monotonic()


def _date(v):
    s = _str(v, 40)[:10]
    return s if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s) else ""


def _iso(v):
    """Silo's RFC 3339 instants ('2026-12-07T10:20:30.123Z') in the app's form, or ''."""
    return iso_of(v)


def _ids(v, n):
    return [x for x in (_str(t, 200).strip() for t in (v or []) if isinstance(t, str)) if x][:n] if isinstance(v, list) else []


def season_id(series, number):
    return "%s~s%d" % (series, int(number))


def season_of(raw):
    """Tracearr's season key '<series>/season/<n>' as Reviewarr's season id, or ''."""
    m = re.fullmatch(r"(%s)/season/(\d{1,4})" % CID, raw or "")
    return season_id(m.group(1), m.group(2)) if m else ""


class SiloServer(MediaServer):
    """Silo through its native API, with the methods of jellyfin.MediaServer the app calls."""

    def __init__(self, mod):
        super().__init__(mod, "Silo", "silo", PREFIX, "silo", ID)
        self.fields = ("si", "si_p", "si_b")   # id, has a poster, has a backdrop (Silo's catalog gives posters only)
        self.photo = "sip:"                    # no cast photos from Silo: never produced, kept for the shared code

    # ------------------------------------------------------------ ids and links
    def clean_id(self, v):
        s = v.strip() if isinstance(v, str) else ""
        return s if ID.fullmatch(s) and ".." not in s else ""

    def item_link(self, base, iid, server=""):
        """Silo's web app: /item/<content id> (a season opens its series)."""
        cid = iid.split("~s")[0]
        return "%s/item/%s" % (base.rstrip("/"), urllib.parse.quote(cid, safe=""))

    # ------------------------------------------------------------ the client
    def headers(self, token, device="reviewarr"):
        out = {"X-Silo-Device-Id": device, "X-Silo-Device-Name": "Reviewarr", "X-Silo-Device-Platform": "Reviewarr %s" % VERSION}
        if token:
            out["Authorization"] = "Bearer " + token
        return out

    def request(self, path, params=None, timeout=30, url=None, token=None, extra_origin=None, body=None, device="reviewarr", headers=None, method=None):
        """One JSON answer. path is built here, never taken from outside; params may be a list of pairs (repeated
        names, as content_ids)."""
        if url is None:
            if not self.configured():
                raise RuntimeError("Silo is not configured. Set it up in Settings › Integrations.")
            url, token = self.url(), self.key()
        full = url.rstrip("/") + API + path + ("?" + urllib.parse.urlencode(params) if params else "")
        head = dict(self.headers(token, device), Accept="application/json", **(headers or {}))
        data = None
        if body is not None:
            data, head["Content-Type"] = json.dumps(body).encode(), "application/json"
        req = urllib.request.Request(full, data=data, headers=head, method=method or ("POST" if body is not None else "GET"))
        _pace()
        with self.mod._urlopen(req, timeout=timeout, extra_origin=extra_origin) as r:
            raw = r.read()
        data = json.loads(raw.decode("utf-8").strip() or "{}")
        if not isinstance(data, dict):
            raise ValueError("unexpected answer from Silo")
        return data

    def _pages(self, path, params, timeout=120, limit=None, paged=True, patient=True):
        """Every item of a paged list (items + page.next_cursor). paged=False: a list Silo answers in one go, which
        refuses the limit and cursor parameters (profiles, a user's libraries)."""
        cursor, seen, pages = "", 0, 0
        while True:
            q = list(params) + ([("limit", PAGE)] + ([("cursor", cursor)] if cursor else []) if paged else [])
            d = self._patient(path, q, timeout, "page %d of %s" % (pages + 1, path)) if patient else self.request(path, q, timeout=timeout)
            pages += 1
            batch = _list(d.get("items"))
            yield batch
            seen += len(batch)
            scan_on(seen)
            page = d.get("page") if isinstance(d.get("page"), dict) else {}
            cursor = _str(page.get("next_cursor"), 8192)
            if not paged or not (page.get("has_more") is True and cursor and batch) or (limit and seen >= limit):
                return

    def _patient(self, path, q, timeout, where, token=None, headers=None):
        """One request of a long read (scan, a user's marks). Silo limits how fast a key may ask: on 429 it waits
        as long as Silo says (Retry-After, at most a minute), up to RETRIES times, then gives up naming the place."""
        from flask import has_request_context
        tries = 0 if has_request_context() else RETRIES   # never a wait while a browser waits (Read now)
        for attempt in range(tries + 1):
            try:
                return self.request(path, q, timeout=timeout, headers=headers, **({"url": self.url(), "token": token} if token else {}))
            except urllib.error.HTTPError as e:
                if e.code != 429 or attempt == tries:
                    e.where = where
                    raise
                ra = (e.headers.get("Retry-After") if e.headers else "") or ""
                wait = int(ra) if ra.strip().isdigit() else 2 ** (attempt + 1)
                _sleep(max(1, min(wait, 60)))
        raise RuntimeError("unreachable")

    def server_info(self, timeout=30, url=None, token=None, extra_origin=None):
        """{name, version, id}: the key must open the admin catalog (admin:monitor:read); the build is read when the
        key may (an unscoped key), else the version stays empty."""
        self.request("/admin/catalog/capabilities", timeout=timeout, url=url, token=token, extra_origin=extra_origin)
        version = ""
        try:
            b = self.request("/admin/system/build", timeout=timeout, url=url, token=token, extra_origin=extra_origin)
            version = _str(b.get("display"), 60) or ("build %d" % _int(b.get("build_number")) if _int(b.get("build_number")) else "")
        except urllib.error.HTTPError as e:
            if e.code not in (401, 403):
                raise
        return {"name": "Silo", "version": version, "id": "silo"}

    def libraries(self):
        """Movie and show libraries: [{id, type 'movie'|'show', title}]."""
        try:
            items = [x for b in self._pages("/user/libraries", [], paged=False) for x in b]
        except urllib.error.HTTPError as e:
            if e.code not in (401, 403):
                raise
            items = []
        out = []
        for lb in items:
            t = _str(lb.get("type"), 30).lower()
            kind = "movie" if t in MOVIE_LIBS else "show" if t in SHOW_LIBS else ""
            lid = _str(lb.get("id"), 64)
            if kind and ACCOUNT.fullmatch(lid):
                out.append({"id": lid, "type": kind, "title": _str(lb.get("name"), 200)})
        return out

    # ------------------------------------------------------------ reading one item
    def record(self, it, level, section_title):
        """The library entry of one catalog item, in the same shape as plex.record and jellyfin's."""
        from .plex import is_anime
        cid = self.clean_id(it.get("content_id"))
        year = _num(it.get("year"))
        d = {
            "key": self.key_of(cid) if cid else "", "level": level, "title": _str(it.get("title")), "source": self.source,
            "year": int(year) if year else "",
            "imdb": "", "tmdb": "", "tvdb": "",
            "rating": None, "watched": False, "section": section_title, "added": _iso(it.get("added_at")),
            "watched_at": "", "released": _date(it.get("release_date") or it.get("first_air_date") or it.get("air_date")),
            "show_key": "", "season_key": "", "season": None, "episode": None, "show_title": "",
            "thumb": "", "art": "", "si": cid, "si_p": bool(_str(it.get("poster_url"), 2000)), "si_b": False,
        }
        imdb, tmdb, tvdb = _str(it.get("imdb_id"), 20), _str(it.get("tmdb_id"), 20), _str(it.get("tvdb_id"), 20)
        if level != "season" and re.fullmatch(r"tt\d{1,12}", imdb):
            d["imdb"] = imdb
        if level in ("movie", "show") and tmdb.isdigit():
            d["tmdb"] = tmdb
        if level == "show" and tvdb.isdigit():
            d["tvdb"] = tvdb
        if level in ("movie", "show", "episode"):
            aud = {}
            tr, rt = _num(it.get("rating_tmdb")), _num(it.get("rating_rt_critic"))
            if tr is not None and 0 <= tr <= 10:
                aud["tmdb"] = round(float(tr), 1)
            if rt is not None and 0 <= rt <= 100:
                aud["rt"] = int(round(rt))
            if aud:
                d["aud"] = aud
        if level in ("movie", "show"):
            genres = _ids(it.get("genres"), 20)
            d["genres"] = genres
            d["countries"] = []
            d["lang"] = _str(it.get("original_language"), 10).lower()   # 0.8.13: Silo gives no country: the language says anime
            d["anime"] = is_anime(genres, [], section_title, d["lang"])
            studios = _ids(it.get("studios"), 3) or _ids(it.get("networks"), 3)
            d["studio"] = studios[0] if studios else ""
            cast = sorted(_list(it.get("cast")), key=lambda c: _int(c.get("order")))
            d["actors"] = [_str(c.get("name"), 200) for c in cast if _str(c.get("name"), 200)][:4]
            d["directors"] = [_str(c.get("name"), 200) for c in _list(it.get("crew"))
                              if _str(c.get("job"), 40).lower() == "director" and _str(c.get("name"), 200)][:3]
        if level == "movie":
            size = sum(_int(v.get("file_size")) for v in _list(it.get("versions")))
            if size > 0:
                d["size"] = size
        if level == "show":
            d["eps_total"], d["eps_seen"], d["seasons_n"] = 0, 0, 0
        if level == "episode":
            show = self.clean_id(it.get("series_id"))
            season, ep = _num(it.get("season_number")), _num(it.get("episode_number"))
            d.update(show_key=self.key_of(show) if show else "", season=int(season) if season is not None else None,
                     episode=int(ep) if ep is not None else None, show_title=_str(it.get("series_title")),
                     season_key=self.key_of(season_id(show, season)) if show and season is not None and 0 <= season < 10000 else "")
        return d

    def _season(self, show, number, eps):
        """A season made from its episodes (Silo lists none)."""
        added = min((e["added"] for e in eps if e.get("added")), default="")
        released = min((e["released"] for e in eps if e.get("released")), default="")
        sid = season_id(show["si"], number)
        return {"key": self.key_of(sid), "level": "season", "title": "Specials" if number == 0 else "Season %d" % number,
                "source": self.source, "year": "", "imdb": "", "tmdb": "", "tvdb": "", "rating": None, "watched": False,
                "section": show["section"], "added": added, "watched_at": "", "released": released,
                "show_key": show["key"], "season_key": "", "season": number, "episode": None, "show_title": show["title"],
                "thumb": "", "art": "", "si": sid, "si_p": show["si_p"], "si_b": False, "summary": "",
                "eps_total": len(eps), "eps_seen": 0}

    # ------------------------------------------------------------ what the app uses
    def scan_items(self, include_episodes, progress):
        """Every movie, show, season (and optionally episode) of the movie and show libraries. Returns (items, 'silo').
        The episodes are always read: the seasons are made from them."""
        libs = {lb["id"]: lb for lb in self.libraries()}
        progress(None, 0, 0)
        items, shows, eps = {}, {}, []
        for typ in ("movie", "series", "episode"):
            level = LEVEL[typ]
            for batch in self._pages("/admin/catalog/items", [("type", typ), ("include_people", "true" if typ != "episode" else "false")]):
                progress("Scanning Silo (%s)..." % {"movie": "movies", "series": "shows", "episode": "episodes"}[typ], 0, None)
                for it in batch:
                    if _str(it.get("type"), 20) != typ:
                        continue
                    lids = [x for x in _ids(it.get("library_ids"), 20) if x in libs]
                    if libs and not lids and typ != "episode":
                        continue   # a library that is neither movies nor shows (music, books...)
                    want = "movie" if typ == "movie" else "show"
                    lib = next((libs[x] for x in lids if libs[x]["type"] == want), None)
                    if libs and typ != "episode" and not lib:
                        continue
                    rec = self.record(it, level, lib["title"] if lib else "")
                    if not rec["key"]:
                        continue
                    if level == "episode":
                        eps.append(rec)
                    else:
                        items[rec["key"]] = rec
                        if level == "show":
                            shows[rec["key"]] = rec
                progress(None, len(batch), None)
        seasons = {}
        for e in eps:
            show = shows.get(e["show_key"])
            if not show or e["season"] is None or not e["season_key"]:
                continue
            e["section"] = show["section"]
            seasons.setdefault((e["show_key"], e["season"]), []).append(e)
            if include_episodes:
                items[e["key"]] = e
        for (sk, number), group in seasons.items():
            show = shows[sk]
            s = self._season(show, number, group)
            items[s["key"]] = s
            show["eps_total"] += len(group)
            show["seasons_n"] += 1
        return items, "silo"

    # ------------------------------------------------------------ a user's own account: Silo's device sign-in
    def device_start(self, device):
        """Opens a device sign-in on the admin's Silo (no credential): the user approves its eight-digit code in Silo
        (Activate), signed in there as themselves. It is bound to a random secret only this server holds, so nobody
        else can collect it. Returns {code, user_code, secret, expires_in, interval}."""
        if not self.url():
            raise RuntimeError("Silo is not configured.")
        raw = secrets.token_bytes(32)
        binding = base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).rstrip(b"=").decode()
        d = self.request("/auth/device/start", url=self.url(), token="", device=device,
                         body={"binding": binding, "client_purpose": "device_login", "device_name": "Reviewarr",
                               "device_platform": "Reviewarr"})
        code, user_code = _str(d.get("device_code"), 512), _str(d.get("user_code"), 20)
        if not re.fullmatch(r"[A-Za-z0-9._~+/=-]{8,512}", code) or not re.fullmatch(r"\d{4}-?\d{4}", user_code):
            raise ValueError("unexpected answer from Silo")
        return {"code": code, "user_code": user_code, "secret": base64.urlsafe_b64encode(raw).rstrip(b"=").decode(),
                "expires_in": max(60, min(_int(d.get("expires_in")) or 900, 1800)), "interval": max(2, min(_int(d.get("interval")) or 5, 30))}

    def device_poll(self, code, secret, device):
        """('pending' | 'approved' | 'denied' | 'canceled' | 'expired' | 'consumed', {token, user_id, name, admin,
        profile_id} once approved). The tokens are given once: the caller closes the session at once."""
        try:
            d = self.request("/auth/device/poll", url=self.url(), token="", device=device, body={"device_code": code, "binding_secret": secret})
        except urllib.error.HTTPError as e:
            if e.code in (400, 404, 410):
                return "expired", None
            raise
        status = _str(d.get("status"), 20)
        if status != "approved":
            return (status if status in ("pending", "denied", "canceled", "expired", "consumed") else "pending"), None
        tok = d.get("tokens") if isinstance(d.get("tokens"), dict) else {}
        user = tok.get("user") if isinstance(tok.get("user"), dict) else {}
        token, uid, pid = _str(tok.get("access_token"), 4096), _str(user.get("id"), 64), _str(d.get("profile_id"), 128)
        if not TOKEN.fullmatch(token) or not ACCOUNT.fullmatch(uid):
            raise ValueError("unexpected answer from Silo")
        ptok = _str(d.get("profile_token"), 4096)   # 0.8.13: a session bound to one profile (a PIN-protected one) needs it
        return "approved", {"token": token, "user_id": uid, "name": _str(user.get("username"), 100),
                            "admin": user.get("role") == "admin", "profile_id": pid if ACCOUNT.fullmatch(pid) else "",
                            "profile_token": ptok if TOKEN.fullmatch(ptok or "") else ""}

    def rating_scope(self, token, acting_profile, device, profile_token=""):
        """0.8.13: the scope of a personal key that may set the profile's ratings, if this Silo offers one (its list of
        scopes, read with the user's session), else ''. Only a name that says it writes ratings is taken."""
        try:
            d = self.request("/api-keys/scopes", url=self.url(), token=token, device=device, timeout=15,
                             headers=_profile_headers(acting_profile, profile_token))
        except Exception:  # noqa: BLE001  an older Silo: no ratings from Reviewarr
            return ""
        names = {_str(s.get("name"), 40) for s in _list(d.get("scopes")) if _str(s.get("audience"), 10) == "user"}
        self.offered = sorted(n for n in names if n)[:40]   # 0.8.13: written to the event log at Link Silo (which scope does what)
        return next((n for n in RATING_SCOPES if n in names), "")

    def personal_key(self, token, acting_profile, profile, label, device, rate="", scopes_out=None, profile_token="", account_ok=False, wish=False):
        """With the session of the user's own sign-in: a key of their own, bound to their profile, that may only read
        what that profile watched (scope watch:read), and set its ratings when Silo offers that scope (rate, 0.8.13).
        Silo lets any account make one once the admin turned on personal keys (user_keys_enabled). 0.8.13: refused
        with the writing scope, a read-only key is asked; refused again and account_ok (an admin of Silo whose chosen
        profile is the account's primary one), an account key acting through that profile. Otherwise raises.
        wish (0.9.9): also the watchlist for titles outside the library, asked first and left out when refused."""
        want = ["watch:read"] + ([rate] if rate in RATING_SCOPES else [])
        steps = ([want + [REQUEST_SCOPE]] if wish and len(want) > 1 else []) + [want] + ([["watch:read"]] if len(want) > 1 else [])
        tries = [(s, bind) for bind in ([profile, None] if account_ok else [profile]) for s in steps]
        last, why = None, ""
        for scopes, bind in tries:
            body = {"label": label[:60], "scopes": scopes}
            if bind:
                body["profile_id"] = bind
            try:
                d = self.request("/api-keys", url=self.url(), token=token, device=device, timeout=15,
                                 headers=_profile_headers(acting_profile, profile_token), body=body)
                want = scopes
                break
            except urllib.error.HTTPError as e:
                if e.code != 403:
                    raise
                last, why = e, problem_of(e) or why
        else:
            last.reason_text = why
            raise last
        key = _str(d.get("key"), 300)
        got = d.get("scopes") if isinstance(d.get("scopes"), list) else []
        if not KEY_RE.fullmatch(key) or any(not isinstance(x, str) or x not in want for x in got):   # never a key that may do more than asked
            raise ValueError("unexpected answer from Silo")
        if scopes_out is not None:   # 0.8.13: what the key may do (Mark watched needs watch:write)
            scopes_out[:] = got or want
        return key

    def set_rating(self, key, profile, cid, rating):
        """0.8.13: the profile's rating of a title (1 to 10), with its own personal key."""
        if not KEY_RE.fullmatch(key or "") or not ID.fullmatch(cid or "") or not ACCOUNT.fullmatch(profile or ""):
            raise ValueError("not a Silo title or key")
        r = max(1, min(10, int(round(float(rating)))))
        self.request("/ratings/" + urllib.parse.quote(cid, safe=""), url=self.url(), token=key, timeout=15,
                     headers={"X-Profile-Id": profile}, body={"rating": r}, method="PUT")
        return r

    def set_watched(self, key, profile, cid, watched):
        """0.8.13 Mark watched / unwatched for the profile (a season or series: every episode), with its own personal
        key (Silo answers 403 when the key may only read)."""
        if not KEY_RE.fullmatch(key or "") or not ID.fullmatch(cid or "") or not ACCOUNT.fullmatch(profile or ""):
            raise ValueError("not a Silo title or key")
        self.request("/watched/" + urllib.parse.quote(cid, safe=""), url=self.url(), token=key, timeout=15,
                     headers={"X-Profile-Id": profile}, body={} if watched else None, method="POST" if watched else "DELETE")

    def on_watchlist(self, key, profile, cid):
        """0.8.13: whether a library title is on the profile's watchlist (its own personal key)."""
        if not KEY_RE.fullmatch(key or "") or not ID.fullmatch(cid or "") or not ACCOUNT.fullmatch(profile or ""):
            raise ValueError("not a Silo title or key")
        d = self.request("/watchlist/%s/membership" % urllib.parse.quote(cid, safe=""), url=self.url(), token=key, timeout=10,
                         headers={"X-Profile-Id": profile})
        return d.get("is_member") is True

    def set_watchlist(self, key, profile, on, cid="", kind="", tmdb_id=0):
        """0.8.14: add or remove a title on the profile's watchlist, with its own personal key: a library
        title by its Silo id (PUT / DELETE /watchlist/{id}), a title the library does not have by its TMDB id
        (/watchlist/titles/{movie|series}/{tmdb}). Removing one that is not there succeeds (Silo's own rule)."""
        if not KEY_RE.fullmatch(key or "") or not ACCOUNT.fullmatch(profile or ""):
            raise ValueError("not a Silo key")
        if cid:
            if not ID.fullmatch(cid):
                raise ValueError("not a Silo title")
            path = "/watchlist/" + urllib.parse.quote(cid, safe="")
        else:
            if kind not in ("movie", "show") or not isinstance(tmdb_id, int) or isinstance(tmdb_id, bool) or not 0 < tmdb_id < 10 ** 9:
                raise ValueError("not a TMDB title")
            path = "/watchlist/titles/%s/%d" % ("movie" if kind == "movie" else "series", tmdb_id)
        self.request(path, url=self.url(), token=key, timeout=15, headers={"X-Profile-Id": profile}, method="PUT" if on else "DELETE")

    def watchlist_titles(self, key, profile, limit=2000):
        """0.8.13: (complete, [(kind, tmdb id)]) of the profile's watchlist titles the library does not have (Silo's
        /watchlist/titles), newest first; complete is False when the answer was cut short."""
        if not KEY_RE.fullmatch(key or "") or not ACCOUNT.fullmatch(profile or ""):
            raise ValueError("not a Silo key")
        out, seen, cursor = [], set(), ""
        for _ in range(max(1, limit // PAGE)):
            q = [("limit", PAGE)] + ([("cursor", cursor)] if cursor else [])
            d = self.request("/watchlist/titles", q, url=self.url(), token=key, timeout=20, headers={"X-Profile-Id": profile})
            for it in _list(d.get("items")):
                tid, mt = it.get("tmdb_id"), _str(it.get("media_type"), 20).lower()
                kind = "movie" if mt == "movie" else "show" if mt in ("tv", "series", "show") else ""
                if kind and isinstance(tid, int) and not isinstance(tid, bool) and 0 < tid < 10 ** 9 and (kind, tid) not in seen:
                    seen.add((kind, tid))
                    out.append((kind, tid))
            page = d.get("page") if isinstance(d.get("page"), dict) else {}
            cursor = _str(page.get("next_cursor"), 8192)
            if not (page.get("has_more") is True and cursor):
                return True, out
        return False, out

    def ratings(self, key, profile, limit=5000):
        """0.8.13: [(content id, rating 1-10, rated ISO)] of the profile (GET /ratings, its own personal key)."""
        if not KEY_RE.fullmatch(key or "") or not ACCOUNT.fullmatch(profile or ""):
            raise ValueError("not a Silo key")
        out, cursor = [], ""
        for _ in range(max(1, limit // PAGE)):
            q = [("limit", PAGE)] + ([("cursor", cursor)] if cursor else [])
            d = self.request("/ratings", q, url=self.url(), token=key, timeout=20, headers={"X-Profile-Id": profile})
            for it in _list(d.get("items")):
                cid, r = self.clean_id(it.get("item_id")), it.get("rating")
                if cid and isinstance(r, int) and not isinstance(r, bool) and 1 <= r <= 10:
                    out.append((cid, r, _iso(it.get("rated_at"))))
            page = d.get("page") if isinstance(d.get("page"), dict) else {}
            cursor = _str(page.get("next_cursor"), 8192)
            if not (page.get("has_more") is True and cursor):
                break
        return out

    def device_cancel(self, code, device):
        self.request("/auth/device/cancel", url=self.url(), token="", device=device, body={"device_code": code}, timeout=15)

    def logout(self, token, device):
        """Closes the session the device sign-in opened (best effort)."""
        self.request("/auth/logout", url=self.url(), token=token, device=device, body={}, timeout=15)

    def accounts(self):
        """0.9.7: the accounts that can sign in (admin key): [{id, name, admin}]. Their emails are never taken."""
        out = []
        for batch in self._pages("/admin/users", [], timeout=30, limit=1000, patient=False):
            for u in batch:
                uid = _str(u.get("id"), 64)
                if ACCOUNT.fullmatch(uid) and u.get("enabled") is not False:
                    out.append({"id": uid, "name": _str(u.get("username"), 80), "admin": u.get("is_owner") is True or u.get("role") == "admin"})
        return out

    def profiles(self, account):
        """The profiles of a Silo account (admin key): [{id, name, primary, pin}], the primary one first."""
        if not ACCOUNT.fullmatch(account or ""):
            raise ValueError("not a Silo account id")
        out = []
        for batch in self._pages("/admin/users/%s/profiles" % account, [], timeout=30, paged=False, patient=False):   # asked while the user waits
            for p in batch:
                pid = _str(p.get("id"), 128)
                if ACCOUNT.fullmatch(pid):
                    out.append({"id": pid, "name": _str(p.get("name"), 100), "primary": p.get("is_primary") is True, "pin": p.get("has_pin") is True})
        out.sort(key=lambda p: not p["primary"])
        return out

    def watched_with_key(self, key, progress=None, profile=""):
        """What a profile watched, read with its own watch:read key (Link Silo): every movie and episode it finished,
        marked by hand or imported from another server included. [(content id, True, ISO, -1)]."""
        if not KEY_RE.fullmatch(key or ""):
            raise ValueError("not a Silo key")
        rows, cursor, pages = {}, "", 0
        while pages < MAX_PLAYS // PAGE:
            q = [("status", "completed"), ("limit", PAGE)] + ([("cursor", cursor)] if cursor else [])
            d = self._patient("/progress", q, 120, "page %d of /progress" % (pages + 1), token=key,
                              headers={"X-Profile-Id": profile} if ACCOUNT.fullmatch(profile or "") else None)   # an account key needs it
            pages += 1
            batch = _list(d.get("items"))
            for p in batch:
                cid, at = self.clean_id(p.get("media_item_id")), _iso(p.get("updated_at"))
                if cid and p.get("completed") is True and (cid not in rows or at > rows[cid][2]):
                    rows[cid] = (cid, True, at, -1)
            if progress:
                progress(len(batch))
            page = d.get("page") if isinstance(d.get("page"), dict) else {}
            cursor = _str(page.get("next_cursor"), 8192)
            if not (page.get("has_more") is True and cursor and batch):
                break
        return list(rows.values())

    def watched(self, account, profile, progress=None):
        """What one profile watched: [(content id, played, last played ISO, episodes not watched or -1)].
        The plays it finished come from Silo's playback history (admin:monitor:read). With an unscoped key the
        profile's own flags are read too (a title marked watched by hand, a series' unwatched episodes)."""
        if not ACCOUNT.fullmatch(account or "") or not ACCOUNT.fullmatch(profile or ""):
            raise ValueError("not a Silo profile")
        rows = {}
        q = [("user_id", account), ("profile_id", profile), ("completed", "true")]
        for batch in self._pages("/admin/playback-history", q, limit=MAX_PLAYS):
            for h in batch:
                cid, at = self.clean_id(h.get("media_item_id")), _iso(h.get("ended_at") or h.get("started_at"))
                if cid and (cid not in rows or at > rows[cid][2]):
                    rows[cid] = (cid, True, at, -1)
            if progress:
                progress(len(batch))
        try:
            for typ in ("movie", "series"):
                path = "/admin/users/%s/profiles/%s/catalog" % (account, profile)
                for batch in self._pages(path, [("type", typ), ("skip_total", "true")], limit=MAX_PLAYS):
                    for it in batch:
                        cid = self.clean_id(it.get("content_id"))
                        st = it.get("user_state") if isinstance(it.get("user_state"), dict) else {}
                        if not cid or not st:
                            continue
                        played, at = st.get("played") is True, _iso(it.get("progress_updated_at"))
                        unpl = _num(st.get("unplayed_count"))
                        if typ == "series":
                            if played or _num(st.get("watched_count")):
                                rows[cid] = (cid, played, at, int(unpl) if unpl is not None and unpl >= 0 else (0 if played else -1))
                        elif played:
                            old = rows.get(cid)
                            rows[cid] = (cid, True, max(at, old[2]) if old else at, -1)
        except urllib.error.HTTPError as e:
            if e.code not in (401, 403):   # a scoped key may not read a profile's flags: the plays are enough
                raise
        return list(rows.values())

    def user_items(self, uid, token, device, types, played_only, progress=None):
        """Not used for Silo (medialinks reads Silo with watched()); kept so the shared interface is complete."""
        account, _, profile = (uid or "").partition("/")
        return [r for r in self.watched(account, profile, progress) if not played_only or r[1]]

    def _catalog_item(self, cid, people=False):
        base = cid.split("~s")[0]
        d = self.request("/admin/catalog/items", [("content_ids", base), ("limit", 1)] + ([("include_people", "true")] if people else []), timeout=20)
        found = [x for x in _list(d.get("items")) if _str(x.get("content_id"), 200) == base]
        if not found:
            raise LookupError("Silo does not know this item")
        it = found[0]
        if it.get("type") == "episode" and people and self.clean_id(it.get("series_id")):
            return self._catalog_item(self.clean_id(it.get("series_id")), people)
        return it

    def fetch_image(self, jid, kind, width, height, index=0):
        """The poster of an item (a season: its series'). Silo gives a short-lived signed address in its catalog: it is
        asked first, checked (an /api/v2 path of the same server) and fetched at once."""
        if not self.ID.fullmatch(jid or "") or kind not in ("poster", "still"):
            raise ValueError("not a Silo image Reviewarr asks for")
        it = self._catalog_item(jid)
        path = _str(it.get("poster_url"), 2000)
        if not POSTER.fullmatch(path) or ".." in path:
            raise LookupError("no poster on Silo")
        req = urllib.request.Request(self.url().rstrip("/") + path, headers={"Accept": "image/*"})
        with self.mod._urlopen(req, timeout=20) as r:
            ctype = r.headers.get("Content-Type", "")
            data = r.read(6 * 1024 * 1024 + 1)
        from .feeds import picture_type
        if not ctype.startswith("image/") or not picture_type(data) or len(data) > 6 * 1024 * 1024:
            raise ValueError("not an image")
        return data

    def cast_of(self, jid):
        """Actors, directors, writers and studio of one item (one request, on demand); no photos from Silo."""
        if not self.ID.fullmatch(jid or ""):
            raise ValueError("not a Silo item id")
        it = self._catalog_item(jid, people=True)
        cast = [{"name": _str(c.get("name"), 200), "role": _str(c.get("character"), 200), "thumb": ""}
                for c in sorted(_list(it.get("cast")), key=lambda c: _int(c.get("order"))) if _str(c.get("name"), 200)][:24]
        crew = _list(it.get("crew"))

        def job(name):
            return [_str(c.get("name"), 200) for c in crew if _str(c.get("job"), 40).lower() == name and _str(c.get("name"), 200)][:4]
        studios = _ids(it.get("studios"), 1) or _ids(it.get("networks"), 1)
        return {"cast": cast, "crew": [{"name": n, "job": "Director", "thumb": ""} for n in job("director")],
                "directors": job("director"), "writers": job("writer") or job("screenplay"), "studio": studios[0] if studios else ""}

    def test(self):
        try:
            info = self.server_info(timeout=20)
            return {"ok": True, "server": info["name"], "version": info["version"]}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "msg": safe_error(e)}


def _profile_headers(profile, profile_token=""):
    """X-Profile-Id, and X-Profile-Token when the sign-in gave one (a PIN-protected profile: without it Silo answers
    403 profile_verification_required)."""
    h = {"X-Profile-Id": profile}
    if profile_token:
        h["X-Profile-Token"] = profile_token
    return h


SAID = {"permission_denied": "permission denied", "profile_verification_required": "the profile asks for its PIN", "not_found": "it does not know this title",
        "rate_limited": "too many requests", "validation_error": "it does not accept this value"}


def short_reason(why):
    """What a user reads of problem_of: one of the reasons known here, never the server's own words (they are in the log)."""
    said = SAID.get(str(why or "").split(" - ")[0])
    return " · Silo says: " + said if said else ""


def problem_of(e):
    """0.8.13: the short reason in Silo's problem answer of a refused request (the last part of its type, such as
    permission_denied, and its detail), '' when there is none. Read once, at most 4 KB; only letters, digits and plain punctuation."""
    try:
        d = json.loads(e.read(4096) or b"{}")
    except Exception:  # noqa: BLE001
        return ""
    if not isinstance(d, dict):
        return ""
    bits = [str(d.get("type") or "").rstrip("/").rsplit("/", 1)[-1], str(d.get("detail") or "")]   # RFC 9457 problem
    out = " - ".join(re.sub(r"[^A-Za-z0-9 _.,:;()'/-]", "", b) for b in bits if b)
    return out[:160]


import sys  # noqa: E402

SERVER = SiloServer(sys.modules[__name__])
configured, web_url, item_link, clean_id, key_of, id_of = (SERVER.configured, SERVER.web_url, SERVER.item_link,
                                                          SERVER.clean_id, SERVER.key_of, SERVER.id_of)
scan_items, test = SERVER.scan_items, SERVER.test
