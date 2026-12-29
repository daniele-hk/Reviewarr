"""0.8.10 On your servers, Radarr / Sonarr's side: the file details of a title (path, size, video, audio,
subtitles, quality profile) and Delete from the title page.

Delete is off at first; an admin switches it on in Settings with their password (reauth_problem). Then any admin can
delete a title Radarr or Sonarr has, with its files, from On your servers: a window to choose (list exclusion, tell
who asked), Delete, then Confirm. Only through Radarr / Sonarr (arr.py, netguard): Reviewarr never deletes a file
itself, and never through Plex (Radarr / Sonarr would download it again). A title that came through Reviewarr goes
through Library care's delete (its request becomes Removed, its history, its notices); any other is written in the
same history as "by hand". Every delete is in the Event log."""
import json
import re

from . import arr
from .db import db
from .logs import log
from .settings import load_settings, update_section
from .util import now, safe_error


def enabled():
    return bool(load_settings()["filedelete"].get("on"))


def set_enabled(on, by):
    update_section("filedelete", on=bool(on), by=by, at=now())
    log("security", "Title page deletes %s by %s" % ("switched on" if on else "switched off", by), "warn")


def _s(v, n=300):
    return str(v)[:n] if isinstance(v, (str, int, float)) and not isinstance(v, bool) else ""


def _media(mi):
    """The technical lines of Radarr / Sonarr's mediaInfo (never more than a few words each)."""
    mi = mi if isinstance(mi, dict) else {}
    video = " · ".join(x for x in (_s(mi.get("resolution"), 20), _s(mi.get("videoCodec"), 20), _s(mi.get("videoDynamicRangeType") or mi.get("videoDynamicRange"), 20),
                                   ("%s fps" % _s(mi.get("videoFps"), 8)) if mi.get("videoFps") else "") if x)
    audio = " · ".join(x for x in (_langs(mi.get("audioLanguages")), _s(mi.get("audioCodec"), 20), _s(mi.get("audioChannels"), 6)) if x)
    return {"video": video, "audio": audio, "subtitles": _langs(mi.get("subtitles"), 30), "runtime": _s(mi.get("runTime"), 12)}


def _langs(v, n=12):
    """"eng/eng/ara/cat" → "eng, ara, cat" (each language once, at most n, then "+ 5 more")."""
    out = []
    for x in re.split(r"[/,]", _s(v, 2000)):
        x = x.strip()
        if x and x not in out:
            out.append(x)
    return ", ".join(out[:n]) + (" + %d more" % (len(out) - n) if len(out) > n else "")


def _profile(app, pid):
    try:
        return next((p["name"] for p in arr.options(app)[0] or [] if p.get("id") == pid), "")
    except Exception:  # noqa: BLE001
        return ""


def _top(item):
    from .library import lib
    if item.get("level") in ("season", "episode") and item.get("show_key"):
        return (lib.get("items") or {}).get(item["show_key"]) or item
    return item


def find(item):
    """(app, the Radarr movie / Sonarr series as JSON) of a library title, or (app, None)."""
    top = _top(item)
    if top.get("level") == "movie":
        tmdb = str(top.get("tmdb") or "")
        if not arr.configured("radarr") or not tmdb.isdigit():
            return "radarr", None
        rows = arr._get("radarr", "movie", tmdbId=tmdb)
        return "radarr", next((m for m in rows if isinstance(m, dict) and str(m.get("tmdbId")) == tmdb), None)
    tvdb = str(top.get("tvdb") or "")
    if not arr.configured("sonarr") or not tvdb.isdigit():
        return "sonarr", None
    rows = arr._get("sonarr", "series", tvdbId=tvdb)
    return "sonarr", next((s for s in rows if isinstance(s, dict) and str(s.get("tvdbId")) == tvdb), None)


def details(item):
    """For On your servers (admins): what Radarr / Sonarr know of the title's files."""
    try:
        app, x = find(item)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "msg": safe_error(e, "Radarr / Sonarr could not be read: ")}
    if not x:
        return {"ok": True, "app": "", "delete": False}
    out = {"ok": True, "app": app, "id": x.get("id"), "title": _s(x.get("title")), "name": "Radarr" if app == "radarr" else "Sonarr", "level": _s(item.get("level"), 10),
           "season": item.get("season") if item.get("level") == "season" else None, "monitored": bool(x.get("monitored")),
           "profile": _profile(app, x.get("qualityProfileId")), "folder": _s(x.get("path"), 400), "delete": enabled()}
    if app == "radarr":
        f = x.get("movieFile") if isinstance(x.get("movieFile"), dict) else {}
        q = ((f.get("quality") or {}).get("quality") or {}).get("name") if isinstance(f.get("quality"), dict) else ""
        out.update(size=int(x.get("sizeOnDisk") or 0), files=[{"path": _s(f.get("path"), 400) or _s(f.get("relativePath"), 400),
                                                                "size": int(f.get("size") or 0), "quality": _s(q, 40), **_media(f.get("mediaInfo"))}] if f else [])
        return out
    st = x.get("statistics") or {}
    seasons = []
    for se in x.get("seasons") or []:
        if isinstance(se, dict) and isinstance(se.get("seasonNumber"), int):
            ss = se.get("statistics") or {}
            if int(ss.get("episodeFileCount") or 0):
                seasons.append({"n": se["seasonNumber"], "files": int(ss.get("episodeFileCount") or 0), "size": int(ss.get("sizeOnDisk") or 0)})
    files = []
    try:
        ef = [f for f in arr._get("sonarr", "episodefile", seriesId=int(x["id"])) if isinstance(f, dict)]
        if ef:
            f = max(ef, key=lambda f: int(f.get("size") or 0))   # the biggest file tells the quality of the series
            q = ((f.get("quality") or {}).get("quality") or {}).get("name") if isinstance(f.get("quality"), dict) else ""
            files.append({"path": _s(f.get("path"), 400) or _s(f.get("relativePath"), 400), "size": int(f.get("size") or 0), "quality": _s(q, 40),
                          "example": True, **_media(f.get("mediaInfo"))})
    except Exception:  # noqa: BLE001
        pass
    out.update(size=int(st.get("sizeOnDisk") or 0), seasons=seasons, files=files)
    return out


CHANGED = "This title is not the one the window showed any more. Close it and open Server details again"


def _seasons(v, x):
    """The seasons ticked, as numbers this series has; None when one of them is not (nothing is deleted then: a list
    that loses a season would end up meaning the whole series)."""
    have = {s.get("seasonNumber") for s in x.get("seasons") or [] if isinstance(s, dict)}
    if not isinstance(v, (list, tuple, set)) or any(isinstance(n, bool) or not isinstance(n, int) or n not in have for n in v):
        return None
    return sorted(set(v))


def delete(item, by, seasons=None, exclude=False, tell=True, expect=None):
    """Deletes the title (or those seasons of a show; none = the whole series) through Radarr / Sonarr with its files.
    expect: {app, id} of the title the window showed; it is deleted only if it is still that one. (ok, message)."""
    from . import care
    if not enabled():
        return False, "Delete from title pages is off (Settings › Library)"
    top = _top(item)
    try:
        app, x = find(item)   # the same search as the window: what it showed is what goes
        if not x:
            return False, "Radarr / Sonarr do not have this title"
        if expect and (expect.get("app") != app or expect.get("id") != x.get("id")):
            return False, CHANGED
        if seasons:
            seasons = _seasons(seasons, x) if app == "sonarr" else None
            if not seasons:
                return False, "Choose the seasons again: one of them is not in Sonarr"
        else:
            seasons = []
        ents = [] if seasons else care.entities()
        if ents is None:
            return False, "Radarr or Sonarr does not answer: nothing was deleted, because its request could not be closed. Try again in a moment"
        e = next((x_ for x_ in ents if x_["app"] == app and x_["arr_key"] == x.get("id")), None)
        if e:   # it came through Reviewarr: Library care's own delete (request Removed, history, notices)
            care.delete(dict(e, seasons=[]), by, "By hand from the title page", exclude, tell=tell)
            return True, "Deleted"
        where = "%s (%s%s)" % (_s(top.get("title"), 120), "Radarr" if app == "radarr" else "Sonarr", (", seasons " + ", ".join(map(str, seasons))) if seasons else "")
        log("app", "About to delete %s from its page, by %s" % (where, by))   # 0.9.8: written first, as in Library care
        if app == "radarr":
            arr.radarr_delete(x["id"], exclude)
        else:
            arr.sonarr_delete(x["id"], seasons or None, exclude and not seasons)
    except Exception as ex:  # noqa: BLE001
        log("security", "The delete of %s from its page by %s ended with an error: %s" % (_s(top.get("title"), 120), by, safe_error(ex)), "warn")
        return False, safe_error(ex, "Radarr / Sonarr refused: ")
    kind = "movie" if app == "radarr" else ("anime" if top.get("anime") else "show")
    ext = x.get("tmdbId") if app == "radarr" else x.get("tvdbId")
    with db() as c:
        c.execute("INSERT INTO care_history (ref, kind, ext_id, app, title, year, poster, owners, seasons, size, at, why, by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  ("m", kind, int(ext or 0), app, _s(top.get("title")), _s(top.get("year"), 4), "", "[]", json.dumps(seasons),
                   int(x.get("sizeOnDisk") or (x.get("statistics") or {}).get("sizeOnDisk") or 0), now(),
                   "By hand from the title page" + (" · excluded from the lists" if exclude and not seasons else ""), str(by)[:64]))
        c.commit()
    care._status_cache["val"] = None
    log("security", "%s deleted by hand from its page by %s (%s%s, with the files)" % (_s(top.get("title"), 120), by, "Radarr" if app == "radarr" else "Sonarr",
                                                                                     (", seasons " + ", ".join(map(str, seasons))) if seasons else ""), "warning")
    return True, "Deleted"
