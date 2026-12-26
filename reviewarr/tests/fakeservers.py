"""Stand-in media servers that answer over real HTTP, for the import of people (0.9.7).

Each one answers only its own addresses, only with its own key, in the format of the real service:
- Jellyfin 12.4: GET /Users, "Authorization: MediaBrowser ... Token=" (its OpenAPI file: UserDto, UserPolicy);
- Emby 4.x: GET /emby/Users, "X-Emby-Token" (dev.emby.media, UserDto);
- Silo: GET /api/v2/admin/users (limit up to 200, page.next_cursor) and /admin/users/{id}/profiles, "Authorization: Bearer sa_..."
  (its contracts/api/v2/openapi.json and docs/admin-users-api.md; problems are application/problem+json);
- Plex Media Server: GET / and /accounts, "X-Plex-Token", JSON (plexopedia.com, Plex Media Server API);
- plex.tv: GET /api/users, "X-Plex-Token", XML (the fields that python-plexapi's MyPlexUser and MyPlexServerShare read).
Every name, address and key here is made up."""
import json
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from xml.sax.saxutils import quoteattr

KEYS = {"jellyfin": "j" * 32, "emby": "e" * 32, "silo": "sa_" + "s" * 40, "plex": "plex-test-token-0001"}
MACHINE = "5f3a" * 10


class FakeServer:
    """mode: "" answers; or an HTTP status (int), "html", "slow", "redirect" for every request."""

    def __init__(self, kind, people):
        self.kind, self.people, self.mode, self.seen, self.delay, self.fail = kind, people, "", [], 3, {}
        fake = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                u = urllib.parse.urlsplit(self.path)
                q = dict(urllib.parse.parse_qsl(u.query))
                fake.seen.append(self.path)
                if fake.mode == "slow":
                    time.sleep(fake.delay)
                if fake.mode == "html":
                    return self.send(200, "<!DOCTYPE html><html><title>Sign in</title></html>", "text/html")
                if fake.mode == "redirect":
                    self.send_response(302)
                    self.send_header("Location", "http://127.0.0.1:%d/web" % fake.port)
                    self.send_header("Content-Length", "0")
                    return self.end_headers()
                if isinstance(fake.mode, int) and not isinstance(fake.mode, bool):
                    return self.problem(fake.mode)
                if not fake.allowed(self.headers):
                    return self.problem(401)
                if u.path in fake.fail:
                    return self.problem(fake.fail[u.path])
                r = getattr(fake, "_" + kind.replace(".", "_"))(u.path, q)
                if r is None:
                    return self.problem(404)
                if isinstance(r, int):
                    return self.problem(r)
                return self.send(200, r if isinstance(r, str) else json.dumps(r, ensure_ascii=False), "application/xml" if isinstance(r, str) else "application/json; charset=utf-8")

            def problem(self, code):
                raw = json.dumps({"type": "about:blank", "title": "Problem", "status": code, "detail": "secret-detail-of-the-server"})
                self.send(code, raw, "application/problem+json", {"Retry-After": "1"} if code == 429 else {})

            def send(self, code, text, kind_, more=None):
                raw = text.encode()
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", kind_)
                    self.send_header("Content-Length", str(len(raw)))
                    for k, v in (more or {}).items():
                        self.send_header(k, v)
                    self.end_headers()
                    self.wfile.write(raw)
                except OSError:
                    pass   # Reviewarr did not wait

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.url = "http://127.0.0.1:%d" % self.port
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def allowed(self, h):
        if self.kind == "jellyfin":
            return h.get("Authorization", "").startswith("MediaBrowser ") and 'Token="%s"' % KEYS["jellyfin"] in h["Authorization"]
        if self.kind == "emby":
            return h.get("X-Emby-Token") == KEYS["emby"]
        if self.kind == "silo":
            return h.get("Authorization") == "Bearer " + KEYS["silo"]
        return h.get("X-Plex-Token") == KEYS["plex"]

    def _jellyfin(self, path, q):
        return [_media_user(p) for p in self.people] if path == "/Users" else None

    def _emby(self, path, q):
        return [_media_user(p) for p in self.people] if path == "/emby/Users" else None

    def _silo(self, path, q):
        if path == "/api/v2/admin/users":
            size, start = int(q.get("limit") or 50), int(q.get("cursor", "c0")[1:])
            if not 1 <= size <= 200:
                return 422
            more = start + size < len(self.people)
            return {"items": [_silo_user(p) for p in self.people[start:start + size]], "page": {"has_more": more, "next_cursor": "c%d" % (start + size) if more else ""}}
        bits = path.split("/")
        if len(bits) == 7 and bits[:5] == ["", "api", "v2", "admin", "users"] and bits[6] == "profiles":
            if q:
                return 422   # this list takes no limit or cursor
            p = next((p for p in self.people if str(p["id"]) == bits[5]), None)
            return {"items": [{"id": i, "name": n, "avatar": "", "avatar_source": "", "avatar_url": "", "has_pin": False, "is_child": n == "Kids", "is_primary": k == 0,
                               "last_seen_at": None, "sync_id": None} for k, (i, n) in enumerate(p["profiles"])], "page": {"has_more": False, "next_cursor": ""}} if p else None
        return None

    def _plex(self, path, q):
        if path == "/":
            return {"MediaContainer": {"size": 1, "friendlyName": "Test server", "machineIdentifier": MACHINE, "myPlex": True, "myPlexUsername": "owner@mail.example", "version": "1.43.0.1"}}
        if path == "/accounts":
            return {"MediaContainer": {"size": len(self.people), "identifier": "com.plexapp.system.accounts", "Account": [
                {"id": i, "key": "/accounts/%d" % i, "name": n, "defaultAudioLanguage": "en", "autoSelectAudio": True, "defaultSubtitleLanguage": "en", "subtitleMode": 0, "thumb": ""}
                for i, n in self.people]}}
        return None

    def _plex_tv(self, path, q):
        if path != "/api/users":
            return None
        return '<?xml version="1.0" encoding="UTF-8"?>\n<MediaContainer friendlyName="myPlex" identifier="com.plexapp.plugins.myplex" machineIdentifier="%s" totalSize="%d" size="%d">\n%s</MediaContainer>' % (
            "0" * 40, len(self.people), len(self.people), "".join(_plex_user(p) for p in self.people))


def _media_user(p):
    return {"Name": p["name"], "ServerId": "f" * 32, "Id": p["id"], "HasPassword": True, "HasConfiguredPassword": True, "HasConfiguredEasyPassword": False, "EnableAutoLogin": False,
            "LastLoginDate": "2026-12-20T19:00:00.0000000Z", "Configuration": {"PlayDefaultAudioTrack": True, "SubtitleMode": "Default"},
            "Policy": {"IsAdministrator": bool(p.get("admin")), "IsHidden": bool(p.get("hidden")), "IsDisabled": bool(p.get("disabled")), "EnableRemoteAccess": True}}


def _silo_user(p):
    return {"id": str(p["id"]), "username": p["name"], "email": "someone@mail.example", "enabled": not p.get("disabled"), "role": "admin" if p.get("admin") else "user", "is_owner": bool(p.get("owner")),
            "created_at": "2026-10-01T10:00:00Z", "updated_at": "2026-10-01T10:00:00Z", "last_active_at": None, "permissions": [], "library_ids": [], "password_login": True}


def _plex_user(p):
    a = {"id": p["id"], "title": p["name"], "username": p.get("username", p["name"]), "email": "someone@mail.example", "recommendationsPlaylistId": "", "thumb": "https://plex.tv/users/x/avatar", "protected": "0",
         "home": "1" if p.get("home") else "0", "allowTuners": "0", "allowSync": "1", "allowCameraUpload": "0", "allowChannels": "0", "allowSubtitleAdmin": "0", "filterAll": "", "filterMovies": "",
         "filterMusic": "", "filterPhotos": "", "filterTelevision": "", "restricted": "1" if p.get("managed") else "0"}
    servers = "".join('<Server id="9%s" serverId="7" machineIdentifier="%s" name="Test server" lastSeenAt="1766500000" numLibraries="2" allLibraries="1" owned="0" pending="%s"/>'
                      % (p["id"], m, "1" if p.get("pending") else "0") for m in p.get("servers", [MACHINE]))
    return "<User %s>%s</User>\n" % (" ".join("%s=%s" % (k, quoteattr(str(v))) for k, v in a.items()), servers)


def uid(n):
    return "%032x" % (0xabc000 + n)


LONG = "Bartholomew Maximilian Featherstonehaugh-Cholmondeley of the Upper Meadow and the Lower Garden"
HTML = '<img src=x onerror="document.title=1">'


def household():
    """The people of the test, on every server: {kind: FakeServer}."""
    return {
        "jellyfin": FakeServer("jellyfin", [
            {"id": uid(1), "name": "root", "admin": True}, {"id": uid(2), "name": "Marta"}, {"id": uid(3), "name": "Old account", "disabled": True},
            {"id": uid(4), "name": "Hidden Hugo", "hidden": True}, {"id": uid(5), "name": "Дмитрий"}, {"id": uid(6), "name": "山田太郎"}, {"id": uid(7), "name": "🎬🍿"},
            {"id": uid(8), "name": "🦊"}, {"id": uid(9), "name": HTML}, {"id": uid(10), "name": "luca@mail.example"}]),
        "emby": FakeServer("emby", [
            {"id": uid(21), "name": "Niccolò D'Àvila", "admin": True}, {"id": uid(22), "name": "marta"}, {"id": uid(23), "name": LONG}, {"id": uid(24), "name": "Al"}]),
        "silo": FakeServer("silo", [
            {"id": 1, "name": "admin", "admin": True, "owner": True, "profiles": [("p-owner", "Admin")]}, {"id": 2, "name": "test", "profiles": [("p-test", "test")]},
            {"id": 3, "name": "famiglia", "profiles": [("p-a", "Famiglia"), ("p-b", "Kids"), ("p-c", "Nonna Pìa")]}, {"id": 4, "name": "gone", "disabled": True, "profiles": [("p-d", "gone")]},
            {"id": 5, "name": "newborn", "profiles": []}]),
        "plex": FakeServer("plex", [(0, ""), (1, "owner"), (2001, "Marta"), (2009, "Left long ago")]),
        "plex_tv": FakeServer("plex_tv", [
            {"id": 2001, "name": "Marta"}, {"id": 2002, "name": "Bimbi", "username": "", "home": True, "managed": True}, {"id": 2003, "name": "Not yet", "pending": True},
            {"id": 2004, "name": "Elsewhere", "servers": ["a" * 40]}, {"id": 2005, "name": "Lost share", "servers": []}, {"id": 2006, "name": "zoe@mail.example"}]),
    }
