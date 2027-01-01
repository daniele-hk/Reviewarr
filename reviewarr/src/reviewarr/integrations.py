"""Connection tests for every integration, with the values typed in the form (nothing is saved).
The answer is a short, plain sentence; technical details go to the log."""
import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request

from .logs import log
from .secretbox import get_secret
from .settings import integ, valid_url
from .util import describe, urlopen

SERVICES = {
    "plex": {"name": "Plex", "url": "plex_url", "key": "plex_token", "where": "Plex Web › any item › Get Info › View XML"},
    "jellyfin": {"name": "Jellyfin", "url": "jellyfin_url", "key": "jellyfin_key", "where": "Jellyfin › Dashboard › API Keys"},
    "emby": {"name": "Emby", "url": "emby_url", "key": "emby_key", "where": "Emby › Settings › Advanced › API Keys"},
    "silo": {"name": "Silo", "url": "silo_url", "key": "silo_key", "where": "Silo › Admin › Sign-in & security › API Keys (scopes admin:monitor:read and libraries:read)"},
    "tautulli": {"name": "Tautulli", "url": "tautulli_url", "key": "tautulli_key", "where": "Tautulli › Settings › Web Interface"},
    "tracearr": {"name": "Tracearr", "url": "tracearr_url", "key": "tracearr_key", "where": "Tracearr › Settings › Data & API › API"},
    "tmdb": {"name": "TMDB", "key": "tmdb_key", "where": "themoviedb.org › Settings › API"},
    "mdblist": {"name": "MDBList", "key": "mdblist_key", "where": "mdblist.com › Preferences › API key"},
    "omdb": {"name": "OMDb", "key": "omdb_key", "where": "omdbapi.com › API Key"},
    "radarr": {"name": "Radarr", "url": "radarr_url", "key": "radarr_key", "where": "Radarr › Settings › General"},
    "sonarr": {"name": "Sonarr", "url": "sonarr_url", "key": "sonarr_key", "where": "Sonarr › Settings › General"},
    "anthropic": {"name": "Anthropic", "key": "anthropic_key", "where": "console.anthropic.com › API keys"},
    "openai": {"name": "OpenAI", "key": "openai_key", "where": "platform.openai.com › API keys"},
    "gemini": {"name": "Gemini", "key": "gemini_key", "where": "aistudio.google.com › API keys"},
    "compatible": {"name": "The AI service", "url": "compatible_url", "key": "compatible_key", "where": "your provider's dashboard"},
    "mal": {"name": "MyAnimeList", "key": "mal_client_id", "where": "myanimelist.net/apiconfig"},
    "trakt": {"name": "Trakt", "key": "trakt_client_id", "where": "trakt.tv › Settings › Your API Apps › Client ID"},
}


def _get(url, headers=None, timeout=15, own=None):
    """The address typed by the admin in the form may be local (exact host and port only): it is an admin test.
    own (0.7.4): a user's own key; only the origins in it (approved for that user) may be local."""
    from .netguard import origin
    req = urllib.request.Request(url, headers=dict({"Accept": "application/json"}, **(headers or {})))
    extra = None if own is not None else origin(url)
    with urlopen(req, timeout=timeout, extra_origin=extra, max_bytes=4 * 1024 * 1024, own_origins=own) as r:
        return json.load(r)


def friendly(e, svc):
    from .jellyfin import NoLibraries
    name, where = svc["name"], svc["where"]
    if isinstance(e, NoLibraries):
        return str(e)
    if isinstance(e, urllib.error.HTTPError):
        if e.code in (401, 403):
            return "%s refused the key. Copy it again from %s." % (name, where)
        if e.code == 404:
            return "Something answered at that address, but it does not look like %s. Check the address and the port." % name
        if e.code == 429:
            return "%s says there were too many requests. Try again in a minute." % name
        return "%s answered with an error (%s). Try again later or check the log." % (name, e.code)
    reason = getattr(e, "reason", None)
    if isinstance(e, (socket.timeout, TimeoutError)) or isinstance(reason, (socket.timeout, TimeoutError)):
        return "%s did not answer in time. Is it running?" % name
    if isinstance(e, urllib.error.URLError) or isinstance(e, ConnectionError):
        return "Could not reach %s at that address. Check the address, the port and that it is running." % name
    if isinstance(e, ValueError):
        return "%s answered something unexpected. Check the address." % name
    return "The test did not work. The log has the details."


def _resolve(service, values, secrets):
    """(svc, url, key, problem): the form's values, or what is stored when a field is empty."""
    svc = SERVICES.get(service)
    if not svc:
        return None, "", "", "Unknown service"
    values, secrets = values or {}, secrets or {}
    url = (values.get(svc.get("url", ""), "") or "").strip().rstrip("/") or (integ(svc["url"]) if svc.get("url") else "")
    key = (secrets.get(svc["key"], "") or "").strip() or get_secret(svc["key"])
    if svc.get("url"):
        if not url:
            return svc, url, key, "Enter the address first."
        if not valid_url(url):
            return svc, url, key, "The address must start with http:// or https://"
    if not key and service not in ("compatible", "mal"):
        return svc, url, key, "Enter the key first."
    return svc, url, key, ""


def run(service, values=None, secrets=None):
    """Returns {ok, msg}. values/secrets: what the form contains; empty fields fall back to what is stored."""
    svc, url, key, problem = _resolve(service, values, secrets)
    if problem:
        return {"ok": False, "msg": problem}
    values = values or {}
    if service == "mal":   # its own plain reasons (no address to check); without a Client ID it tries Jikan
        from . import mal
        r = mal.test(key)
        if r["ok"] and not key:
            r["msg"] += ". Add a Client ID to use the official API."
        elif not r["ok"] and not key:
            r["msg"] = "Jikan cannot be reached from the server (%s). Add a Client ID to use the official MyAnimeList API." % r["msg"]
        return {"ok": r["ok"], "msg": r["msg"]}
    try:
        msg = _probe(service, url, key, values)
        return {"ok": True, "msg": msg}
    except Exception as e:  # noqa: BLE001
        log("app", "Test of %s failed: %s" % (svc["name"], describe(e)), "warn")
        return {"ok": False, "msg": friendly(e, svc)}


AI_SERVICES = ("anthropic", "openai", "gemini", "compatible")
MAX_MODELS = 500
_MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,149}$")
# models that do not write text (OpenAI and Gemini list everything they sell)
_NOT_TEXT = ("embed", "whisper", "tts", "dall-e", "moderation", "image", "audio", "realtime", "transcribe", "babbage",
             "davinci", "search", "computer-use", "sora", "aqa", "imagen", "veo", "omni-moderation")


def clean_models(rows):
    """[(id, name)] from a provider (hostile data) → [{id, name}]: ids with a strict format, names without control
    characters or markup and short, no duplicates, at most MAX_MODELS."""
    out, seen = [], set()
    for mid, name in rows:
        if not isinstance(mid, str) or not _MODEL_ID.match(mid) or mid in seen:
            continue
        name = re.sub(r"[\x00-\x1f<>]", "", name).strip()[:80] if isinstance(name, str) else ""
        seen.add(mid)
        out.append({"id": mid, "name": "" if name == mid else name})
        if len(out) >= MAX_MODELS:
            break
    return out


def _rows(d, key):
    rows = d.get(key) if isinstance(d, dict) else None
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _text_model(mid):
    return isinstance(mid, str) and not any(w in mid.lower() for w in _NOT_TEXT)


def _model_rows(service, url, key, own=None):
    kw = {"own": own} if own is not None else {}   # a user's own key (0.7.4): only their approved origins
    if service == "anthropic":   # newest first, as Anthropic sends them
        d = _get("https://api.anthropic.com/v1/models?limit=1000", {"x-api-key": key, "anthropic-version": "2023-06-01"}, **kw)
        return [(r.get("id"), r.get("display_name")) for r in _rows(d, "data")]
    if service == "openai":
        d = _get("https://api.openai.com/v1/models", {"Authorization": "Bearer " + key}, **kw)
        rows = [r for r in _rows(d, "data") if _text_model(r.get("id"))]
        rows.sort(key=lambda r: r.get("created") if isinstance(r.get("created"), int) else 0, reverse=True)
        return [(r.get("id"), "") for r in rows]
    if service == "gemini":
        d = _get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000", {"x-goog-api-key": key}, **kw)
        rows = [r for r in _rows(d, "models") if "generateContent" in (r.get("supportedGenerationMethods") or [])]
        out = []
        for r in rows:
            mid = r.get("name")
            mid = mid[7:] if isinstance(mid, str) and mid.startswith("models/") else mid
            if _text_model(mid):
                out.append((mid, r.get("displayName")))
        return out
    d = _get(url + "/models", {"Authorization": "Bearer " + key} if key else {}, **kw)   # OpenAI compatible
    rows = sorted(_rows(d, "data"), key=lambda r: str(r.get("id")).lower())
    return [(r.get("id"), r.get("name")) for r in rows]


def models(service, values=None, secrets=None):
    """The models an AI provider offers now, read with the key typed in the form or the stored one.
    Returns {ok, models: [{id, name}], msg}; the key is never part of the answer."""
    if service not in AI_SERVICES:
        return {"ok": False, "models": [], "msg": "Unknown service"}
    svc, url, key, problem = _resolve(service, values, secrets)
    if problem:
        return {"ok": False, "models": [], "msg": problem}
    try:
        found = clean_models(_model_rows(service, url, key))
    except Exception as e:  # noqa: BLE001
        log("app", "Model list of %s failed: %s" % (svc["name"], describe(e)), "warn")
        return {"ok": False, "models": [], "msg": friendly(e, svc)}
    if not found:
        return {"ok": False, "models": [], "msg": "%s sent no model that writes text. Type the name of the model." % svc["name"]}
    return {"ok": True, "models": found, "msg": ""}


def own_models(service, url, key, own):
    """0.7.4: the models read with a user's own key and address. Never falls back to the admin's stored key or
    address; own = the origins approved for that user (the admin's integrations never count)."""
    svc = SERVICES[service]
    try:
        found = clean_models(_model_rows(service, url, key, own=frozenset(own)))
    except Exception as e:  # noqa: BLE001
        log("app", "Model list of %s (own key) failed: %s" % (svc["name"], describe(e)), "warn")
        return {"ok": False, "models": [], "msg": friendly(e, svc)}
    if not found:
        return {"ok": False, "models": [], "msg": "%s sent no model that writes text. Type the name of the model." % svc["name"]}
    return {"ok": True, "models": found, "msg": "Connected, %d model%s available." % (len(found), "" if len(found) == 1 else "s")}


def _probe(service, url, key, values):
    q = urllib.parse.urlencode
    if service == "plex":
        d = _get(url + "/", {"X-Plex-Token": key})
        mc = d.get("MediaContainer") or {}
        return "Connected to %s (Plex %s)." % (mc.get("friendlyName") or "your server", (mc.get("version") or "").split("-")[0])
    if service in ("jellyfin", "emby"):   # 0.8.11: Emby speaks Jellyfin's API (jellyfin.MediaServer)
        from . import emby, jellyfin
        from .netguard import origin
        srv = jellyfin.SERVER if service == "jellyfin" else emby.SERVER
        info = srv.server_info(timeout=15, url=url, token=key, extra_origin=origin(url))
        if not info["id"]:
            raise ValueError("not a %s answer" % srv.name)
        ok = "Connected to %s (%s %s)." % (info["name"] or "your server", srv.name, info["version"])
        if service == "jellyfin":   # 0.9.9: the scan needs the libraries too, and some servers refuse them to a good key
            try:
                if srv.find_libraries(timeout=15, url=url, token=key, extra_origin=origin(url))[1]:
                    return ok + " The key has no administrator rights: only the libraries its user can see are read."
            except jellyfin.NoLibraries:
                raise
            except Exception as e:  # noqa: BLE001  the key works: only this extra look failed
                log("app", "The libraries of Jellyfin could not be read in the test: %s" % describe(e), "warn")
        return ok
    if service == "silo":   # 0.8.13: Silo's own API (silo.py), a key of a Silo admin
        from . import silo
        from .netguard import origin
        info = silo.SERVER.server_info(timeout=15, url=url, token=key, extra_origin=origin(url))
        ok = "Connected to Silo%s." % (" " + info["version"] if info["version"] else "")
        try:   # 0.8.19: the second scope the key needs (a key's scopes cannot be changed later in Silo)
            silo.SERVER.request("/user/libraries", timeout=15, url=url, token=key, extra_origin=origin(url))
        except urllib.error.HTTPError as e:
            if e.code == 403:
                return ok + " The key has no libraries:read scope, so the names of your libraries are missing: make a new key with admin:monitor:read and libraries:read."
        except Exception:  # noqa: BLE001  the key works: only this extra look failed
            pass
        return ok
    if service == "tautulli":
        d = _get("%s/api/v2?%s" % (url, q({"apikey": key, "cmd": "get_tautulli_info"})))
        resp = d.get("response") or {}
        if resp.get("result") != "success":
            raise urllib.error.HTTPError(url, 401, "refused", None, None)
        return "Connected to Tautulli %s." % ((resp.get("data") or {}).get("tautulli_version") or "")
    if service == "tracearr":
        d = _get(url.rstrip("/") + "/api/v2/public/servers", {"Authorization": "Bearer " + key})
        n = len(d.get("data") or []) if isinstance(d, dict) else 0
        return "Connected to Tracearr %s (%d server%s)." % (str((d or {}).get("tracearr_version") or "")[:20], n, "" if n == 1 else "s")
    if service == "tmdb":
        if key.startswith("eyJ"):
            _get("https://api.themoviedb.org/3/configuration", {"Authorization": "Bearer " + key})
        else:
            _get("https://api.themoviedb.org/3/configuration?" + q({"api_key": key}))
        return "TMDB accepted the key."
    if service == "mdblist":
        from . import mdblist
        return mdblist.test(key)
    if service == "omdb":   # 0.8.19
        from . import omdb
        return omdb.test(key)
    if service in ("radarr", "sonarr"):
        d = _get(url + "/api/v3/system/status", {"X-Api-Key": key})
        if not isinstance(d, dict) or "version" not in d:
            raise ValueError("not an *arr answer")
        return "Connected to %s %s." % (d.get("instanceName") or SERVICES[service]["name"], d.get("version", ""))
    if service == "anthropic":
        _get("https://api.anthropic.com/v1/models", {"x-api-key": key, "anthropic-version": "2023-06-01"})
        return "Anthropic accepted the key."
    if service == "openai":
        _get("https://api.openai.com/v1/models", {"Authorization": "Bearer " + key})
        return "OpenAI accepted the key."
    if service == "gemini":
        _get("https://generativelanguage.googleapis.com/v1beta/models", {"x-goog-api-key": key})
        return "Gemini accepted the key."
    if service == "compatible":
        d = _get(url + "/models", {"Authorization": "Bearer " + key} if key else {})
        n = len(d.get("data") or []) if isinstance(d, dict) else 0
        return "Connected%s." % (", %d models available" % n if n else "")
    if service == "trakt":   # 0.8.7: lists that become requests; a free app's Client ID, no sign-in
        from .reqlists import TRAKT_API, trakt_headers
        _get(TRAKT_API + "/movies/trending?limit=1", trakt_headers(key))
        return "Trakt accepted the Client ID."
    if service == "mal":   # without a Client ID: Jikan
        from . import mal
        r = mal.test(key)
        if not r["ok"]:
            raise urllib.error.HTTPError("https://api.myanimelist.net", 401, "refused", None, None) if "refused" in r["msg"] else ValueError(r["msg"])
        return r["msg"] + ("" if key else ". Add a Client ID to use the official API.")
    raise ValueError("unknown")
