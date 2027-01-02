"""Radarr and Sonarr: the release calendar (movies in cinemas / digital / physical, new episodes), adds (0.8.6),
and since 0.8.9 the deletes of Library care (care.py, admins only, files included), nothing else."""
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from datetime import date, datetime, timedelta, timezone

from . import netguard
from .util import urlopen as _urlopen

from .secretbox import get_secret, secret_source
from .settings import integ
from .tidy import ARR, tidy
from .util import safe_error

APPS = {"radarr": "Radarr", "sonarr": "Sonarr"}
_cache = {}
_cache_lock = threading.Lock()
errors = {}


def configured(app):
    return bool(integ(app + "_url") and get_secret(app + "_key"))


def _get(app, path, **params):
    url = "%s/api/v3/%s?%s" % (integ(app + "_url"), path, urllib.parse.urlencode(params))
    req = urllib.request.Request(url, headers={"X-Api-Key": get_secret(app + "_key"), "Accept": "application/json"})
    with _urlopen(req, timeout=20) as r:
        d = json.load(r)
    if isinstance(d, list):
        d = [x for x in d if isinstance(x, dict)]
    return d if path in ("movie", "series") else tidy(d, ARR)   # the whole library is thousands of rows: as it is


def test(app):
    if not configured(app):
        return {"ok": False, "msg": "Set the %s address and API key first" % APPS[app]}
    try:
        st = _get(app, "system/status")
        return {"ok": True, "version": st.get("version", ""), "name": st.get("instanceName") or APPS[app]}
    except urllib.error.HTTPError as e:
        return {"ok": False, "msg": "%s answered HTTP %s%s" % (APPS[app], e.code, " (check the API key)" if e.code == 401 else "")}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "msg": safe_error(e)}


def _day(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone().date()
    except (ValueError, AttributeError):
        return None


FRESH = 120          # the calendar follows changes in Radarr / Sonarr within two minutes...
STALE = 6 * 3600     # ...and 0.8.19: an older copy (up to 6 hours) is shown at once while a fresh one is asked behind it
_refreshing = set()


def _ask(app, start, end):
    if app == "radarr":
        return _get(app, "calendar", start=start.isoformat(), end=end.isoformat(), unmonitored="false")
    return _get(app, "calendar", start=start.isoformat(), end=end.isoformat(), unmonitored="false", includeSeries="true")


def _keep(key, data):
    with _cache_lock:
        _cache.pop(key, None)
        _cache[key] = (time.time(), data)
        while len(_cache) > 40:
            _cache.pop(next(iter(_cache)))


def _refresh(app, start, end, key):
    """Behind the page: one refresh per window at a time; a failure keeps the older copy (and shows the error)."""
    try:
        data = _ask(app, start, end)
        errors.pop(app, None)
        _keep(key, data)
    except Exception as e:  # noqa: BLE001
        errors[app] = safe_error(e)
    finally:
        with _cache_lock:
            _refreshing.discard(key)


def _fetch(app, start, end):
    """0.8.19: Home asked Radarr live at almost every visit (671 ms in the 0.8.18 report): now only the first time,
    or when the copy is more than STALE old."""
    key = (app, start.isoformat(), end.isoformat())
    with _cache_lock:
        hit = _cache.get(key)
        age = time.time() - hit[0] if hit else None
        if hit and age < FRESH:
            return hit[1]
        if hit and age < STALE:
            if key not in _refreshing:
                _refreshing.add(key)
                threading.Thread(target=_refresh, args=(app, start, end, key), daemon=True, name="calendar").start()
            return hit[1]
    try:
        data = _ask(app, start, end)
        errors.pop(app, None)
    except Exception as e:  # noqa: BLE001
        errors[app] = safe_error(e)
        return []
    _keep(key, data)
    return data


def _kept(app, start, end):
    """True when _fetch would answer at once."""
    with _cache_lock:
        hit = _cache.get((app, start.isoformat(), end.isoformat()))
    return bool(hit) and time.time() - hit[0] < STALE


def _months(start, end):
    """0.8.19: whole months are asked (the events outside the days wanted are left out by the caller): the same copy
    serves Home and every view of the Calendar, and tomorrow too. With the exact days, each day and each view asked again."""
    first = start.replace(day=1)
    return first, end if end.day == 1 else (end.replace(day=28) + timedelta(days=4)).replace(day=1)


def forget():
    """The address or key of Radarr / Sonarr changed: nothing from the old one is shown again."""
    with _cache_lock:
        _cache.clear()
        _lists.clear()
    from . import care
    care._status_cache["val"] = None   # its numbers are the old server's: nothing is deleted with them


def _local_time(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone().strftime("%H:%M")
    except (ValueError, AttributeError):
        return ""


def _imdb_rating(m):
    try:
        return round(float(((m.get("ratings") or {}).get("imdb") or {}).get("value")), 1) or None
    except (TypeError, ValueError):
        return None


def movie_events(start, end, regions=None, early=False):
    """Movie releases. regions: {"cinema": "IT" or "", "digital": "" (= Radarr's own dates) or a country}.
    With a TMDB key the dates of the chosen countries replace Radarr's (which follow the original release).
    early: the background round (warmup.py), which renews those dates before they are due."""
    from .library import by_imdb_index
    from . import tmdb
    regions = regions or {}
    rc, rd = (regions.get("cinema") or "").upper(), (regions.get("digital") or "").upper()
    use_tmdb = bool((rc or rd) and tmdb.key())
    idx, out, lookups = by_imdb_index(), [], 0
    # a wider window: a country's date can be weeks away from the original one
    movies = _fetch("radarr", *_months(start - timedelta(days=120 if use_tmdb else 0), end + timedelta(days=121 if use_tmdb else 1)))
    if use_tmdb:   # 0.8.19: the dates missing from the cache are asked together, not one movie after another
        near = [m["tmdbId"] for m in movies if m.get("tmdbId")][:80]
        tmdb.ahead(tmdb.dates_ahead(near, tmdb.DATES_EARLY if early else tmdb.DATES_AGE))
    for m in movies:
        dates = {"3": _day(m.get("inCinemas") or ""), "4": _day(m.get("digitalRelease") or ""), "5": _day(m.get("physicalRelease") or "")}
        tags = {"3": "", "4": "", "5": ""}
        if use_tmdb and m.get("tmdbId") and lookups < 80:
            lookups += 1
            rel = tmdb.release_dates(m["tmdbId"])
            if rc:
                c = rel.get(rc) or {}
                d = c.get("3") or c.get("2")
                dates["3"] = date.fromisoformat(d) if d else None
                tags["3"] = rc
            if rd:
                c = rel.get(rd) or {}
                for t in ("4", "5"):
                    dates[t] = date.fromisoformat(c[t]) if c.get(t) else dates[t]
                    tags[t] = rd if c.get(t) else ""
        item = idx.get(m.get("imdbId") or "")
        for t, what in (("3", "In cinemas"), ("4", "Digital release"), ("5", "Physical release")):
            d = dates[t]
            if d and start <= d <= end:
                out.append({"date": d.isoformat(), "kind": "movie", "title": m.get("title") or "", "year": m.get("year"),
                            "sub": what + (" (%s)" % tags[t] if tags[t] else ""), "release": what, "source": "radarr",
                            "key": item["key"] if item else "", "have": bool(m.get("hasFile")), "imdb": m.get("imdbId") or "",
                            "tmdb": m.get("tmdbId"), "runtime": m.get("runtime") or 0, "rating": _imdb_rating(m),
                            "genres": (m.get("genres") or [])[:3], "time": "", "fanart": fanart_of(m), "arr_poster": fanart_of(m, ("poster",)),
                            "overview": plot(m.get("overview")), "trailer": youtube_id(m.get("youTubeTrailerId"))})
    return out


def theaters(start, end):
    """0.9.6: Soon in theaters without TMDB: Radarr's movies with a cinema date in the window, in the shape of tmdb.theaters."""
    out = [{"tmdb": e["tmdb"], "imdb": e["imdb"], "trailer": e["trailer"] or "", "trailer_alt": [], "title": e["title"], "date": e["date"],
            "year": e["year"], "poster": "", "art": e["arr_poster"], "overview": e["overview"] or "", "genres": e["genres"]}
           for e in movie_events(start, end) if e["release"] == "In cinemas" and e["tmdb"]]
    return sorted(out, key=lambda x: (x["date"], x["title"]))


# a path of plain names: no empty, "." or ".." part, so one picture has one address (and one file in the cache)
_ART_PATH = r"(?:[\w\-][\w\-.]*/)*[\w\-][\w\-.]*"
ART_HOSTS = re.compile(r"https://(image\.tmdb\.org/t/p/[\w]+/[\w\-]+\.(jpg|jpeg|png|webp)|artworks\.thetvdb\.com/banners/" + _ART_PATH + r"\.(jpg|jpeg|png|webp)|assets\.fanart\.tv/fanart/" + _ART_PATH + r"\.(jpg|jpeg|png|webp))", re.ASCII)


YOUTUBE_ID = re.compile(r"[\w-]{11}")


def youtube_id(v):
    """A YouTube video id as Radarr gives it, or '' (the page builds the player address from it)."""
    v = str(v or "").strip()
    return v if YOUTUBE_ID.fullmatch(v) else ""


def plot(v, limit=600):
    """A plot as plain text, cut at a word near the limit."""
    v = " ".join(str(v or "").split())
    return v if len(v) <= limit else v[:limit].rsplit(" ", 1)[0] + "…"


def fanart_of(x, kinds=("fanart", "banner")):
    """The wide picture Radarr / Sonarr have for a movie or series (its fanart, else its banner; or its poster with
    kinds=("poster",)), through Reviewarr's picture proxy (the page only loads pictures from Reviewarr). '' when there is none."""
    imgs = {i.get("coverType"): i.get("remoteUrl") or "" for i in x.get("images") or []}
    for kind in kinds:
        u = imgs.get(kind) or ""
        u = re.sub(r"^https://image\.tmdb\.org/t/p/original/", "https://image.tmdb.org/t/p/%s/" % ("w342" if kinds == ("poster",) else "w780"), u)
        if ART_HOSTS.fullmatch(u):
            return "/api/arr-img?u=" + urllib.parse.quote(u, safe="")
    return ""


def episode_events(start, end):
    """New episodes; several episodes of the same show on the same day become one entry."""
    from .library import by_imdb_index
    idx, groups = by_imdb_index(), {}
    for ep in _fetch("sonarr", *_months(start, end + timedelta(days=1))):
        d = _day(ep.get("airDateUtc") or "") or (date.fromisoformat(ep["airDate"]) if ep.get("airDate") else None)
        if not d or not (start <= d <= end):
            continue
        s = ep.get("series") or {}
        groups.setdefault((s.get("id") or s.get("title"), d), []).append(ep)
    out = []
    for (_, d), eps in groups.items():
        eps.sort(key=lambda e: (e.get("seasonNumber") or 0, e.get("episodeNumber") or 0))
        first, s = eps[0], eps[0].get("series") or {}
        item = idx.get(s.get("imdbId") or "")
        n_s, n_e = first.get("seasonNumber") or 0, first.get("episodeNumber") or 0
        if len(eps) == 1:
            label = "S%02dE%02d" % (n_s, n_e)
            if n_e == 1:
                label += " · Season premiere" if n_s > 1 else " · Series premiere"
            if first.get("title") and first["title"] != "TBA":
                label += " · " + first["title"]
        else:
            last = eps[-1].get("episodeNumber") or 0
            whole = n_e == 1 and (first.get("seasonNumber") == eps[-1].get("seasonNumber"))
            label = "S%02d · E%02d to E%02d (%d episodes)%s" % (n_s, n_e, last, len(eps), " · whole season" if whole and len(eps) >= 4 else "")
        out.append({"date": d.isoformat(), "kind": "episode", "title": s.get("title") or "", "sub": label, "source": "sonarr",
                    "key": item["key"] if item else "", "have": all(e.get("hasFile") for e in eps), "imdb": s.get("imdbId") or "",
                    "time": _local_time(first.get("airDateUtc") or ""), "network": s.get("network") or "",
                    "runtime": s.get("runtime") or 0, "count": len(eps), "season": n_s, "episode": n_e,
                    "tvdb": s.get("tvdbId") or "", "tmdb_tv": s.get("tmdbId") or "", "anime": s.get("seriesType") == "anime" or "Anime" in (s.get("genres") or []), "fanart": fanart_of(s), "arr_poster": fanart_of(s, ("poster",)),
                    # the series plot is shown as it is; the episode's own plot may spoil, the page blurs it until hovered
                    "overview": plot(s.get("overview")), "ep_overview": plot(first.get("overview")) if len(eps) == 1 else ""})
    return out


def events(start, end, regions=None, early=False):
    """Calendar events from Radarr and Sonarr between two dates (inclusive)."""
    out = []
    shows = {}
    side = None
    if configured("sonarr") and not _kept("sonarr", *_months(start, end + timedelta(days=1))):
        netguard.waits()   # this request stands still until Sonarr's thread is back
    if configured("sonarr"):   # 0.8.19: Sonarr is asked while Radarr is (one after the other before)
        def run():
            try:
                shows["v"] = episode_events(start, end)
            except Exception as e:  # noqa: BLE001  like Radarr: the calendar shows what it has
                errors["sonarr"] = safe_error(e)
        side = threading.Thread(target=run, daemon=True, name="calendar")
        side.start()
    if configured("radarr"):
        out += movie_events(start, end, regions, early)
    if side:
        side.join(30)
        out += shows.get("v") or []
    return out


# --------------------------------------------------------------------------
# Adding movies to Radarr (the only write: a new movie, never a change or a deletion)
# --------------------------------------------------------------------------
_lists = {}


def _post(app, path, data):
    url = "%s/api/v3/%s" % (integ(app + "_url"), path)
    req = urllib.request.Request(url, data=json.dumps(data).encode(), method="POST",
                                 headers={"X-Api-Key": get_secret(app + "_key"), "Accept": "application/json", "Content-Type": "application/json"})
    with _urlopen(req, timeout=30) as r:
        return json.load(r)


def _cached(name, ttl, fn, stale=0):
    """stale (0.8.19): a copy up to this many seconds old is given at once, while a fresh one is asked behind the page."""
    hit = _lists.get(name)
    age = time.time() - hit[0] if hit else None
    if hit and age < ttl:
        return hit[1]
    if hit and age < stale:
        with _cache_lock:
            if name in _refreshing:
                return hit[1]
            _refreshing.add(name)

        def again():
            try:
                val = fn()
                if _lists.get(name) is hit:   # not when the copy was dropped meanwhile (a movie added, another address)
                    _lists[name] = (time.time(), val)
            except Exception:  # noqa: BLE001  the older copy stays until it is too old
                pass
            finally:
                with _cache_lock:
                    _refreshing.discard(name)
        threading.Thread(target=again, daemon=True, name="calendar").start()
        return hit[1]
    val = fn()
    _lists[name] = (time.time(), val)
    return val


LIST_STALE = 600   # Radarr takes about a second to give all its movies: after a minute the older list is shown once more


def options(app):
    """Quality profiles and root folders of Radarr or Sonarr, for the add dialog (cached 10 minutes)."""
    profiles = _cached(app + ":profiles", 600, lambda: [{"id": p["id"], "name": p.get("name") or str(p["id"])} for p in _get(app, "qualityprofile")])
    roots = _cached(app + ":roots", 600, lambda: [{"path": r["path"], "free": r.get("freeSpace")} for r in _get(app, "rootfolder") if r.get("path")])
    return profiles, roots


def radarr_options():
    return options("radarr")


def sonarr_language():
    """Sonarr v3 needs a language profile; Sonarr v4 has none (the endpoint is gone): None then."""
    def load():
        try:
            rows = _get("sonarr", "languageprofile")
            return rows[0]["id"] if rows else None
        except Exception:  # noqa: BLE001
            return None
    return _cached("sonarr:lang", 600, load)


def _series_ids():
    """(TVDB id, TMDB id) of every series already in Sonarr (one list, cached one minute); [] when it cannot be reached."""
    if not configured("sonarr"):
        return []
    try:
        return _cached("series", 60, lambda: [(s.get("tvdbId"), s.get("tmdbId")) for s in _get("sonarr", "series")], LIST_STALE)
    except Exception as e:  # noqa: BLE001
        errors["sonarr"] = safe_error(e)
        return []


def series_facts(show):
    """0.9.9 What Sonarr knows of a show: {"ended", "seasons": {n: {"next": an episode has a date to come, "total": episodes,
    the ones to come too}}}, or None (no Sonarr, not there, no answer). One list for every show, kept 10 minutes; a
    failure too, so a Sonarr that is off is not asked again for each one."""
    if not configured("sonarr"):
        return None

    def load():
        out = {}
        try:
            rows = _get("sonarr", "series")
        except Exception as e:  # noqa: BLE001
            errors["sonarr"] = safe_error(e)
            return out
        for s in rows if isinstance(rows, list) else []:
            if not isinstance(s, dict):
                continue
            seasons = {}
            for x in s.get("seasons") or []:
                st = (x.get("statistics") or {}) if isinstance(x, dict) else None
                if isinstance(st, dict) and isinstance(x.get("seasonNumber"), int):
                    total = st.get("totalEpisodeCount")
                    seasons[x["seasonNumber"]] = {"next": bool(st.get("nextAiring")), "total": total if isinstance(total, int) else 0}
            facts = {"ended": s.get("status") == "ended", "seasons": seasons}
            for name in ("tvdb", "tmdb"):
                if s.get(name + "Id"):
                    out[(name, str(s[name + "Id"]))] = facts
        return out
    d = _cached("series:facts", 600, load)
    return next((d[k] for k in (("tvdb", str(show.get("tvdb") or "")), ("tmdb", str(show.get("tmdb") or ""))) if k in d), None)


def air_time(show, season, episode, day):
    """0.8.19 When an episode goes on air ('2026-12-09T02:00:00Z') from Sonarr, or ''. A season is asked once and kept a
    day. day: the date the library has; a Sonarr date more than a day away is another numbering of the episodes: ''."""
    from . import tmdb
    tvdb = str(show.get("tvdb") or "")
    if not configured("sonarr") or not (tvdb.isdigit() or str(show.get("tmdb") or "").isdigit()) or not all(
            isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in (season, episode)):
        return ""
    ck = "air:%s:%s:%d" % (tvdb, show.get("tmdb") or "", season)
    hit = tmdb._meta_get(ck, 86400)
    if hit is None:
        try:
            ids = _cached("series:ids", 600, lambda: [(s.get("id"), str(s.get("tvdbId") or ""), str(s.get("tmdbId") or "")) for s in _get("sonarr", "series")])
            sid = next((i for i, tv, _ in ids if tvdb and tv == tvdb), None) or next(
                (i for i, _, tm in ids if not tvdb and tm == str(show.get("tmdb"))), None)
            rows = _get("sonarr", "episode", seriesId=int(sid), seasonNumber=season) if sid else []
        except Exception as e:  # noqa: BLE001  a bonus: the page shows the date alone
            errors["sonarr"] = safe_error(e)
            return ""
        hit = {"t": {str(r.get("episodeNumber")): str(r["airDateUtc"])[:20] for r in rows if isinstance(r, dict) and r.get("airDateUtc")}}
        tmdb._meta_put(ck, hit)
    v = (hit.get("t") or {}).get(str(episode)) or ""
    try:
        if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", v) or abs((date.fromisoformat(v[:10]) - date.fromisoformat(str(day)[:10])).days) > 1:
            return ""
    except ValueError:
        return ""
    return v


def sonarr_tvdb_ids():
    """TVDB ids of every series already in Sonarr (cached one minute)."""
    return {t for t, _ in _series_ids() if t}


def web_link(app, tvdb=None, tmdb=None, term=""):
    """A link into Radarr / Sonarr's own pages: the series or movie when it is there, otherwise their add search.
    ({'url', 'label'} or None when the app is not set up.) Specials and OVAs are found inside the series page in Sonarr."""
    if not configured(app):
        return None
    from flask import has_request_context
    from .auth import is_admin
    if has_request_context() and not is_admin():   # the Radarr / Sonarr address stays with the admins (audit 0.7.0)
        return None
    base = integ(app + "_url")
    if app == "sonarr" and tvdb:
        try:
            slugs = _cached("series:slugs", 60, lambda: {s.get("tvdbId"): s.get("titleSlug") for s in _get("sonarr", "series") if s.get("tvdbId")})
        except Exception:  # noqa: BLE001
            slugs = {}
        if slugs.get(int(tvdb)):
            return {"url": "%s/series/%s" % (base, urllib.parse.quote(slugs[int(tvdb)])), "label": "Open in Sonarr"}
    if app == "radarr" and tmdb and int(tmdb) in radarr_tmdb_ids():
        return {"url": "%s/movie/%s" % (base, int(tmdb)), "label": "Open in Radarr"}
    return {"url": "%s/add/new?term=%s" % (base, urllib.parse.quote(term or "")), "label": "Search in %s" % APPS[app]}


def lookup(app, term):
    """Search Radarr / Sonarr's own lookup (by 'tmdb:123', 'tvdb:123', 'imdb:tt…' or a title): up to 6 results."""
    term = (term or "").strip()[:120]
    if not term:
        return []
    rows = _get(app, "movie/lookup" if app == "radarr" else "series/lookup", term=term)
    have = radarr_tmdb_ids() if app == "radarr" else sonarr_tvdb_ids()
    out = []
    for r in (rows or [])[:6]:
        rid = r.get("tmdbId") if app == "radarr" else r.get("tvdbId")
        if not rid:
            continue
        out.append({"id": rid, "title": r.get("title") or "", "year": r.get("year"), "overview": (r.get("overview") or "")[:240],
                    "network": r.get("network") or r.get("studio") or "", "have": rid in have})
    return out


def radarr_tmdb_ids():
    """TMDB ids of every movie already in Radarr (cached one minute: a movie removed in Radarr is no longer
    shown as "In Radarr" a minute later); empty when Radarr cannot be reached."""
    if not configured("radarr"):
        return set()
    try:
        return _cached("movies", 60, lambda: {m.get("tmdbId") for m in _get("radarr", "movie") if m.get("tmdbId")}, LIST_STALE)
    except Exception as e:  # noqa: BLE001
        errors["radarr"] = safe_error(e)
        return set()


def radarr_movies():
    """[(titles, year, tmdbId, monitored, imdbId)] of every movie in Radarr, with its original and alternate titles
    (cached one minute), to recognise a movie known only by name (an anime movie from MyAnimeList)."""
    if not configured("radarr"):
        return []
    try:
        return _cached("movies_full", 60, lambda: [
            ([m.get("title") or "", m.get("originalTitle") or ""] + [a.get("title") or "" for a in m.get("alternateTitles") or []][:20],
             m.get("year") or 0, m.get("tmdbId"), bool(m.get("monitored")), m.get("imdbId") or "") for m in _get("radarr", "movie")])
    except Exception as e:  # noqa: BLE001
        errors["radarr"] = safe_error(e)
        return []


def _nums(s):
    """The numbers of a title that tell sequels apart ("Part 2" is not "Part 3"); years are left out."""
    return {n for n in re.findall(r"\d+", s or "") if not (len(n) == 4 and n[:2] in ("19", "20"))}


def radarr_find(titles, year=None, imdb=""):
    """The Radarr movie for a title known only by name: (tmdbId, monitored) or None. Announced movies count too: in Radarr
    is in Radarr, even before anything is downloaded. Tried in order: the IMDb id; the titles in Radarr (with their
    alternate titles, the same numbers, the year within one when both are known); a TMDB search whose result is in Radarr."""
    from . import tmdb
    from .mal import _similar
    movies = radarr_movies()
    if not movies:
        return None
    titles = [t for t in titles if t]
    if imdb:
        for _, _, tid, mon, im in movies:
            if im and im == imdb:
                return tid, mon
    best = None
    for names, y, tid, mon, _ in movies:
        if year and y and abs(int(y) - int(year)) > 1:
            continue
        for t in titles:
            for n in names:
                if not n or _nums(t) != _nums(n):
                    continue
                s = _similar(t, [n])
                if s >= 2 and (not best or s > best[0]):
                    best = (s, tid, mon)
    if best:
        return best[1], best[2]
    mon_of = {tid: mon for _, _, tid, mon, _ in movies}
    for t in titles[:2]:
        for tid, tt, ty in tmdb.movie_search(t):
            if tid in mon_of and _nums(t) == _nums(tt) and _similar(t, [tt]) >= 2 and not (year and ty and abs(ty - int(year)) > 1):
                return tid, mon_of[tid]
    return None

def radarr_add(tmdb_id, profile_id, root, search):
    """Adds a movie to Radarr, monitored. Returns its title. Raises ValueError with a plain reason."""
    tmdb_id = int(tmdb_id)
    profiles, roots = radarr_options()
    if profile_id not in {p["id"] for p in profiles}:
        raise ValueError("Choose a quality profile")
    if root not in {r["path"] for r in roots}:
        raise ValueError("Choose a root folder")
    if tmdb_id in radarr_tmdb_ids():
        raise ValueError("This movie is already in Radarr")
    found = _get("radarr", "movie/lookup/tmdb", tmdbId=tmdb_id)
    movie = found[0] if isinstance(found, list) and found else found
    if not isinstance(movie, dict) or not movie.get("title"):
        raise ValueError("Radarr does not know this movie")
    movie.update(qualityProfileId=profile_id, rootFolderPath=root, monitored=True, minimumAvailability="announced",
                 addOptions={"searchForMovie": bool(search), "monitor": "movieOnly"})
    movie.pop("id", None)
    try:
        _post("radarr", "movie", movie)
    except urllib.error.HTTPError as e:
        raise ValueError("Radarr refused it (HTTP %s)%s" % (e.code, ": already added" if e.code in (400, 409) else "")) from None
    _lists.pop("movies", None)
    return movie["title"]


def sonarr_add(tvdb_id, profile_id, root, search, anime=False, seasons=None):
    """Adds a series to Sonarr, monitored: all seasons and the future ones, or (0.8.7 requests) only the seasons given.
    Returns its title. Raises ValueError with a plain reason."""
    tvdb_id = int(tvdb_id)
    profiles, roots = options("sonarr")
    if profile_id not in {p["id"] for p in profiles}:
        raise ValueError("Choose a quality profile")
    if root not in {r["path"] for r in roots}:
        raise ValueError("Choose a root folder")
    if tvdb_id in sonarr_tvdb_ids():
        raise ValueError("This series is already in Sonarr")
    found = _get("sonarr", "series/lookup", term="tvdb:%d" % tvdb_id)
    series = found[0] if isinstance(found, list) and found else None
    if not isinstance(series, dict) or not series.get("title"):
        raise ValueError("Sonarr does not know this series")
    series.update(qualityProfileId=profile_id, rootFolderPath=root, monitored=True, seasonFolder=True,
                  seriesType="anime" if anime else (series.get("seriesType") or "standard"),
                  addOptions={"searchForMissingEpisodes": bool(search), "monitor": "all"})
    if seasons:   # only these seasons: each season's own flag, no new seasons later
        wanted = {int(n) for n in seasons}
        series["seasons"] = [dict(x, monitored=x.get("seasonNumber") in wanted) for x in series.get("seasons") or [] if isinstance(x, dict)]
        series["monitorNewItems"] = "none"
        series["addOptions"] = {"searchForMissingEpisodes": bool(search), "monitor": "none" if not series["seasons"] else "unknown"}
    else:
        series["monitorNewItems"] = "all"
    lang = sonarr_language()
    if lang:
        series["languageProfileId"] = lang
    series.pop("id", None)
    try:
        _post("sonarr", "series", series)
    except urllib.error.HTTPError as e:
        raise ValueError("Sonarr refused it (HTTP %s)%s" % (e.code, ": already added" if e.code in (400, 409) else "")) from None
    _lists.pop("series", None)
    return series["title"]


def request_status(app):
    """0.8.7 requests: {Radarr TMDB id / Sonarr TVDB id: {"has_file", "size", "seasons": {n: (files, episodes)},
    "queue": {"pct", "left"} or None}} from the movie / series list and the download queue (read only)."""
    out = {}
    if app == "radarr":
        rows = _get("radarr", "movie")
        by_id = {}
        for m in rows:
            if m.get("tmdbId"):
                out[m["tmdbId"]] = {"has_file": bool(m.get("hasFile")), "size": int(m.get("sizeOnDisk") or 0), "queue": None}
                by_id[m.get("id")] = m["tmdbId"]
        key = "movieId"
    else:
        rows = _get("sonarr", "series")
        by_id = {}
        for s in rows:
            if s.get("tvdbId"):
                st = s.get("statistics") or {}
                seasons = {x.get("seasonNumber"): (int((x.get("statistics") or {}).get("episodeFileCount") or 0),
                                                   int((x.get("statistics") or {}).get("totalEpisodeCount") or 0))
                           for x in s.get("seasons") or [] if isinstance(x, dict) and isinstance(x.get("seasonNumber"), int)}
                out[s["tvdbId"]] = {"has_file": int(st.get("episodeFileCount") or 0) > 0, "size": int(st.get("sizeOnDisk") or 0),
                                    "seasons": seasons, "queue": None}
                by_id[s.get("id")] = s["tvdbId"]
        key = "seriesId"
    q = _get(app, "queue", pageSize=200)
    sums = {}
    for rec in (q.get("records") if isinstance(q, dict) else q) or []:
        ext = by_id.get(rec.get(key))
        if ext is None:
            continue
        size, left = float(rec.get("size") or 0), float(rec.get("sizeleft") or 0)
        a = sums.setdefault(ext, [0.0, 0.0, ""])
        a[0] += size; a[1] += left
        a[2] = a[2] or str(rec.get("timeleft") or "")
    for ext, (size, left, tl) in sums.items():
        if size > 0:
            out[ext]["queue"] = {"pct": max(0, min(100, int(round(100 * (size - left) / size)))), "left": _timeleft(tl)}
    return out


def _timeleft(tl):
    """Radarr's "01:20:05" (or "1.02:00:00") as "about 1 h 20 min"; "" when unknown."""
    m = re.fullmatch(r"(?:(\d+)\.)?(\d+):(\d+):(\d+)", tl or "")
    if not m:
        return ""
    mins = int(m.group(1) or 0) * 1440 + int(m.group(2)) * 60 + int(m.group(3))
    if mins < 1:
        return "under a minute"
    return "about " + ("%d h %d min" % (mins // 60, mins % 60) if mins >= 60 else "%d min" % mins)


def status():
    return {app: {"url": integ(app + "_url"), "key": secret_source(app + "_key"), "configured": configured(app), "error": errors.get(app, "")}
            for app in APPS}


# ---------------------------------------------------------------- 0.8.9 Library care (care.py decides, admins only)
def _send(app, method, path, data=None, **params):
    """DELETE / PUT to Radarr / Sonarr, through netguard like every other request (the configured address only)."""
    url = "%s/api/v3/%s%s" % (integ(app + "_url"), path, ("?" + urllib.parse.urlencode(params)) if params else "")
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None, method=method,
                                 headers={"X-Api-Key": get_secret(app + "_key"), "Accept": "application/json", "Content-Type": "application/json"})
    with _urlopen(req, timeout=60) as r:
        raw = r.read()
    _lists.clear()                    # the cached lists (In Radarr, series ids) are read again
    return json.loads(raw) if raw.strip() else None


def care_status(app):
    """{TMDB id (Radarr) / TVDB id (Sonarr): {"id": its id there, "size", "has_file", "added", "seasons": {n: (size, files)}}}."""
    out = {}
    if app == "radarr":
        for m in _get("radarr", "movie"):
            if m.get("tmdbId"):
                f = m.get("movieFile") or {}
                out[m["tmdbId"]] = {"id": m.get("id"), "size": int(m.get("sizeOnDisk") or 0), "has_file": bool(m.get("hasFile")),
                                    "added": str(f.get("dateAdded") or m.get("added") or "")[:19], "seasons": {},
                                    "since": str(m.get("added") or "")[:19], "tmdb": m.get("tmdbId"), "imdb": str(m.get("imdbId") or ""),
                                    "poster": fanart_of(m, ("poster",))}
        return out
    for x in _get("sonarr", "series"):
        if not x.get("tvdbId"):
            continue
        st = x.get("statistics") or {}
        seasons = {}
        for se in x.get("seasons") or []:
            if isinstance(se, dict) and isinstance(se.get("seasonNumber"), int):
                ss = se.get("statistics") or {}
                seasons[se["seasonNumber"]] = (int(ss.get("sizeOnDisk") or 0), int(ss.get("episodeFileCount") or 0))
        out[x["tvdbId"]] = {"id": x.get("id"), "size": int(st.get("sizeOnDisk") or 0), "has_file": int(st.get("episodeFileCount") or 0) > 0,
                            "added": str(x.get("added") or "")[:19], "seasons": seasons, "tmdb": x.get("tmdbId"),
                            "since": str(x.get("added") or "")[:19], "imdb": str(x.get("imdbId") or ""), "poster": fanart_of(x, ("poster",))}
    return out


def recycle_bin(app):
    """Radarr / Sonarr's Recycling Bin (Settings › Media Management): {"path", "days"}; path "" = deleted files are gone."""
    c = _get(app, "config/mediamanagement")
    return {"path": str(c.get("recycleBin") or "")[:200], "days": int(c.get("recycleBinCleanupDays") or 0)}


def has(app, ext_id):
    """Whether Radarr (TMDB id) or Sonarr (TVDB id) has this title, asked now. Raises when it cannot be read: "I could
    not look" is never "it is not there"."""
    _lists.pop("movies" if app == "radarr" else "series", None)
    errors.pop(app, None)
    there = ext_id in (radarr_tmdb_ids() if app == "radarr" else {t for t, _ in _series_ids()})
    if not there and errors.get(app):
        raise ValueError("%s could not be read: try again in a moment" % APPS[app])
    return there


def added_at(app, ext_id):
    """When the title was added to Radarr (TMDB id) or Sonarr (TVDB id), as they say; None when they do not."""
    field, path = ("tmdbId", "movie") if app == "radarr" else ("tvdbId", "series")
    for x in _get(app, path):
        if isinstance(x, dict) and x.get(field) == ext_id:
            at = datetime.fromisoformat(str(x.get("added") or "").replace("Z", "+00:00"))
            return at if at.tzinfo else at.replace(tzinfo=timezone.utc)
    return None


def _gone(app, path):
    """After a delete that gave an error (a slow disk, a lost answer): has the title gone all the same?"""
    try:
        _get(app, path)
        return False
    except urllib.error.HTTPError as e:
        return e.code == 404
    except Exception:  # noqa: BLE001
        return False


def _delete_whole(app, path, **params):
    try:
        _send(app, "DELETE", path, **params)
    except Exception:
        if not _gone(app, path):
            raise
        _lists.clear()


def radarr_delete(movie_id, exclude=False):
    """The movie leaves Radarr with its files. exclude: also on Radarr's list exclusions, so that its own import lists
    never add it again (the admin ticks it in Delete now; off by default)."""
    _delete_whole("radarr", "movie/%d" % int(movie_id), deleteFiles="true", addImportExclusion="true" if exclude else "false")


def sonarr_delete(series_id, seasons=None, exclude=False):
    """seasons None / []: the whole series leaves Sonarr with its files. Otherwise only the files of those seasons are
    deleted and the seasons are no longer monitored (the series and its other seasons stay). exclude (Sonarr's list
    exclusions) only counts for a whole series: Sonarr excludes series, not seasons."""
    sid = int(series_id)
    if not seasons:
        _delete_whole("sonarr", "series/%d" % sid, deleteFiles="true", addImportListExclusion="true" if exclude else "false")
        return
    want = {int(n) for n in seasons}
    files = [f["id"] for f in _get("sonarr", "episodefile", seriesId=sid) if isinstance(f, dict) and f.get("seasonNumber") in want and f.get("id")]
    ser = _get("sonarr", "series/%d" % sid)
    for se in ser.get("seasons") or []:
        if isinstance(se, dict) and se.get("seasonNumber") in want:
            se["monitored"] = False
    _send("sonarr", "PUT", "series/%d" % sid, ser)   # first: Sonarr must not download again what goes now
    if files:
        try:
            _send("sonarr", "DELETE", "episodefile/bulk", {"episodeFileIds": files})
        except Exception:   # a slow disk: asked again before saying that it failed
            left = {f.get("id") for f in _get("sonarr", "episodefile", seriesId=sid) if isinstance(f, dict)}
            if left & set(files):
                raise
