"""0.7.3: each user's own Jellyfin account (sign-in, key in secretbox, own watched marks, Unlink)."""
import json
import sqlite3
import urllib.error
import urllib.parse

from conftest import OWNER_PW, by_id, lkey, login, new_client, post
from reviewarr import db as dbmod
from reviewarr import jellyfin, library, medialinks
from test_scan import Answer
from test_v071_jellyfin import J_ARRIVAL, J_EP, J_ONLY, J_PLUTO, J_PLUTO_S2, _guest, _scanned

UID_A, UID_B = "a1" * 16, "b2" * 16
TOK_A, TOK_B = "A" * 32, "B" * 32
ACCOUNTS = {("anna", "jf-pass-1"): (UID_A, TOK_A, "Anna"), ("bruno", "jf-pass-2"): (UID_B, TOK_B, "Bruno")}
PLAYED = {UID_A: [{"Id": J_ONLY, "UserData": {"Played": True, "LastPlayedDate": "2026-11-01T20:00:00.0000000Z"}},
                  {"Id": J_EP, "UserData": {"Played": True, "LastPlayedDate": "2026-11-02T21:00:00.0000000Z"}}],
          UID_B: []}
FOLDERS = {UID_A: [{"Id": J_PLUTO, "UserData": {"Played": False, "UnplayedItemCount": 7}},
                   {"Id": J_PLUTO_S2, "UserData": {"Played": False, "UnplayedItemCount": 3}}],
           UID_B: []}


def fake_users(monkeypatch, calls, revoked=()):
    """The Jellyfin of test_v071 plus the user endpoints: sign-in, a user's items, sign-out."""
    base = jellyfin._urlopen

    def answer(req, timeout, **kw):
        u = urllib.parse.urlsplit(req.full_url)
        auth = dict(req.header_items()).get("Authorization", "")
        calls.append((req.get_method(), u.path, auth, req.data))
        if u.path == "/Users/AuthenticateByName":
            b = json.loads(req.data)
            acc = ACCOUNTS.get((b["Username"], b["Pw"]))
            if not acc:
                raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)
            return Answer(json.dumps({"AccessToken": acc[1], "ServerId": "f" * 32,
                                      "User": {"Id": acc[0], "Name": acc[2], "Policy": {"IsAdministrator": False}}}).encode())
        if u.path == "/Sessions/Logout":
            return Answer(b"")
        if u.path.startswith("/Users/") and u.path.endswith("/Items"):
            uid = u.path.split("/")[2]
            tok = auth.split('Token="')[1].rstrip('"') if 'Token="' in auth else ""
            if tok in revoked or {UID_A: TOK_A, UID_B: TOK_B}.get(uid) != tok:
                raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)
            q = dict(urllib.parse.parse_qsl(u.query))
            rows = PLAYED[uid] if q.get("IsPlayed") == "true" else FOLDERS[uid]
            start = int(q["StartIndex"])
            return Answer(json.dumps({"Items": rows[start:start + int(q["Limit"])], "TotalRecordCount": len(rows)}).encode())
        return base(req, timeout, **kw)
    monkeypatch.setattr(jellyfin, "_urlopen", answer)


def _setup(client, monkeypatch, revoked=()):
    calls = []
    _scanned(monkeypatch)
    fake_users(monkeypatch, calls, revoked)
    medialinks._last.clear()
    return calls


def _link(c, user="anna", pw="jf-pass-1"):
    return post(c, "/api/me/media/jellyfin", {"username": user, "password": pw})


def _brief(c, key):
    return c.get("/api/item?key=" + key).json


# ------------------------------------------------------------------ who may call what
ROUTES = ["/api/me/media/jellyfin", "/api/me/media/read", "/api/me/media/unlink", "/api/me/media/main", "/api/users/media/unlink"]


def test_signed_out_gets_401(client, monkeypatch):
    _setup(client, monkeypatch)
    o = new_client(client)
    assert o.get("/api/me/media").status_code == 401
    for r in ROUTES:
        assert post(o, r, {"server": "jellyfin", "username": "anna", "password": "jf-pass-1"}).status_code == 401, r


def test_a_user_cannot_unlink_someone_else(client, monkeypatch):
    _setup(client, monkeypatch)
    g = _guest(client)
    assert _link(g).json["ok"]
    h = _guest(client, "other")
    r = post(h, "/api/users/media/unlink", {"username": "guest", "server": "jellyfin", "password": "Passw0rd!x"})
    assert r.status_code == 403
    assert post(h, "/api/me/media/unlink", {"server": "jellyfin", "username": "guest"}).status_code == 400   # only their own
    assert medialinks.links_of("guest")


def test_admin_unlink_asks_the_password_again(client, monkeypatch):
    calls = _setup(client, monkeypatch)
    g = _guest(client)
    _link(g)
    r = post(client, "/api/users/media/unlink", {"username": "guest", "server": "jellyfin", "password": "wrong"})
    assert r.status_code == 403 and r.json["reauth"]
    assert medialinks.links_of("guest")
    r = post(client, "/api/users/media/unlink", {"username": "guest", "server": "jellyfin", "password": OWNER_PW})
    assert r.json["ok"] and not medialinks.links_of("guest")
    assert any(p == "/Sessions/Logout" and TOK_A in a for _m, p, a, _d in calls)   # Jellyfin forgets the key


def test_users_list_shows_links_to_admins_only(client, monkeypatch):
    _setup(client, monkeypatch)
    g = _guest(client)
    _link(g)
    row = next(u for u in client.get("/api/users").json["users"] if u["username"] == "guest")
    assert row["media"] == [{"server": "jellyfin", "account": "Anna"}]
    mine = g.get("/api/users").json["users"]
    assert [u["username"] for u in mine] == ["guest"] and "media" not in mine[0]


# ------------------------------------------------------------------ linking
def test_link_keeps_the_key_encrypted_and_never_the_password(client, monkeypatch):
    calls = _setup(client, monkeypatch)
    g = _guest(client)
    r = _link(g)
    assert r.json == {"ok": True, "account": "Anna"}
    sign = next(c for c in calls if c[1] == "/Users/AuthenticateByName")
    assert sign[0] == "POST" and "jf-pass-1" not in sign[2] and 'Token="' not in sign[2]
    assert 'DeviceId="reviewarr-' in sign[2]
    with sqlite3.connect(dbmod.DB_PATH) as c:
        dump = "\n".join(c.iterdump())
    assert TOK_A not in dump and "jf-pass-1" not in dump
    assert medialinks.get_secret("link:jellyfin:guest") == TOK_A
    page = g.get("/api/me/media").json
    assert page["links"][0]["account"] == "Anna" and page["can_link"] == ["plex", "jellyfin"] and page["main"] == "jellyfin"
    text = json.dumps(page)
    assert TOK_A not in text and "192.168.1.6" not in text and UID_A not in text


def test_each_user_has_their_own_device_id(client, monkeypatch):
    calls = _setup(client, monkeypatch)
    _link(_guest(client))
    _link(_guest(client, "other"), "bruno", "jf-pass-2")
    devices = {a.split('DeviceId="')[1].split('"')[0] for _m, p, a, _d in calls if p == "/Users/AuthenticateByName"}
    assert len(devices) == 2 and all(jellyfin.DEVICE.fullmatch(d) for d in devices)
    assert all("guest" not in d and "other" not in d for d in devices)


def test_wrong_password_is_counted_apart_from_the_sign_in(client, monkeypatch):
    _setup(client, monkeypatch)
    g = _guest(client)
    codes = [_link(g, "anna", "nope").status_code for _ in range(12)]
    assert codes[0] == 400 and 429 in codes
    assert not medialinks.links_of("guest")
    o = new_client(client)
    assert login(o, "guest", "Passw0rd!x").json["ok"]   # their Reviewarr sign-in is not locked


def test_one_jellyfin_account_for_one_user(client, monkeypatch):
    calls = _setup(client, monkeypatch)
    _link(_guest(client))
    r = _link(_guest(client, "other"))
    assert r.status_code == 400 and "already linked" in r.json["msg"]
    assert not medialinks.links_of("other")
    assert any(p == "/Sessions/Logout" for _m, p, _a, _d in calls)


def test_not_set_up_means_nothing_to_link(client):
    g = _guest(client)
    assert g.get("/api/me/media").json["can_link"] == []
    assert _link(g).status_code == 400


# ------------------------------------------------------------------ the user's own marks
def test_a_linked_user_sees_their_own_marks(client, monkeypatch):
    _setup(client, monkeypatch)
    g, h = _guest(client), _guest(client, "other")
    _link(g)
    dune, arrival, pluto = _brief(g, lkey("jf", J_ONLY)), _brief(g, lkey("px", "1")), _brief(g, lkey("px", "2"))
    assert dune["status"] == "watched"
    assert arrival["status"] == "unwatched"             # the server account watched it, not Anna
    assert pluto["status"] == "progress"
    assert _brief(client, lkey("px", "1"))["status"] == "watched"     # the admin without a link: the server account, as before
    assert _brief(client, lkey("jf", J_ONLY))["status"] == "unwatched"
    assert _brief(h, lkey("jf", J_ONLY))["status"] == "unwatched" and _brief(h, lkey("px", "1"))["status"] == "unwatched"


def test_stats_come_from_the_link(client, monkeypatch):
    _setup(client, monkeypatch)
    g = _guest(client)
    _link(g)
    with library.viewing_as("guest"):
        assert library.personal() and not library.server_account()
        assert library.plex_watched_at(by_id("jf", J_ONLY)).startswith("2026-11-01")
    with library.viewing_as("other-not-there"):
        assert not library.personal()
    from reviewarr import stats
    with library.viewing_as("guest"):
        plays, _src = stats.collect_plays("-")
    assert {p["top"] for p in plays} >= {lkey("jf", J_ONLY)}


def test_unlink_removes_key_and_marks(client, monkeypatch):
    calls = _setup(client, monkeypatch)
    g = _guest(client)
    _link(g)
    assert post(g, "/api/me/media/unlink", {"server": "jellyfin"}).json["ok"]
    assert medialinks.get_secret("link:jellyfin:guest") == ""
    assert _brief(g, lkey("jf", J_ONLY))["status"] == "unwatched"
    with sqlite3.connect(dbmod.DB_PATH) as c:
        assert c.execute("SELECT COUNT(*) FROM media_watched").fetchone()[0] == 0
    assert any(p == "/Sessions/Logout" and TOK_A in a for _m, p, a, _d in calls)


def test_read_now_once_a_minute_and_a_revoked_key_says_so(client, monkeypatch):
    _setup(client, monkeypatch)
    g = _guest(client)
    _link(g)
    medialinks._last.clear()
    assert post(g, "/api/me/media/read", {"server": "jellyfin"}).json["ok"]
    r = post(g, "/api/me/media/read", {"server": "jellyfin"})
    assert r.status_code == 400 and "minute" in r.json["msg"]
    assert post(g, "/api/me/media/read", {"server": "../plex"}).status_code == 400
    _setup(client, monkeypatch, revoked=(TOK_A,))
    r = post(g, "/api/me/media/read", {"server": "jellyfin"})
    assert r.status_code == 400 and "link it again" in r.json["msg"]
    page = g.get("/api/me/media").json
    assert "link it again" in page["links"][0]["read_error"]
    assert _brief(g, lkey("jf", J_ONLY))["status"] == "watched"   # what was read stays until the link works again


def test_a_scan_reads_every_link(client, monkeypatch):
    calls = _setup(client, monkeypatch)
    _link(_guest(client))
    n = sum(1 for _m, p, _a, _d in calls if p.startswith("/Users/" + UID_A))
    library.scan(include_episodes=True)
    assert sum(1 for _m, p, _a, _d in calls if p.startswith("/Users/" + UID_A)) > n


def test_deleting_a_user_removes_their_key(client, monkeypatch):
    _setup(client, monkeypatch)
    _link(_guest(client))
    r = post(client, "/api/users/delete", {"username": "guest", "password": OWNER_PW})
    assert r.json["ok"]
    assert medialinks.get_secret("link:jellyfin:guest") == "" and not medialinks.links_of("guest")


def test_the_link_shown_first_follows_the_library(client, monkeypatch):
    """0.8.13: no Main library of each user any more; Settings › Library's primary server decides."""
    _setup(client, monkeypatch)
    g = _guest(client)
    _link(g)
    assert medialinks.main_of("guest") == "jellyfin"
    assert post(g, "/api/me/media/main", {"server": "jellyfin"}).status_code in (404, 405)   # the old switch is gone


# ------------------------------------------------------------------ fixes from the 0.7.2 check-list
def test_stop_says_stopping_at_once(client, monkeypatch):
    import threading
    from reviewarr import images, plex
    from test_scan import fake_plex
    from test_v072 import _reset_job, _wait_job
    _reset_job()
    from reviewarr.settings import update_section
    update_section("images", sources=["plex", "tmdb"])   # an earlier test may have left another order
    images._src["v"] = None
    fake_plex(monkeypatch)
    library.lib["items"] = {}
    library.scan(include_episodes=False)
    images.clean_cache(everything=True)
    gate = threading.Event()
    monkeypatch.setattr(plex, "fetch_image", lambda *a: gate.wait(5) and b"plex")
    assert images.start_refresh()
    assert not client.get("/api/state").json["art"].get("stopping")
    assert post(client, "/api/settings/images", {"stop": True}).json["ok"]
    st = client.get("/api/state").json["art"]
    assert st["status"] == "running" and st["stopping"] is True     # the downloads under way are ending
    gate.set()
    _wait_job()
    st = client.get("/api/state").json["art"]
    assert st["status"] == "stopped" and not st["stopping"]
    _reset_job()


def test_closing_confirm_its_you_counts_as_cancel():
    import os
    js = open(os.path.join(os.path.dirname(__file__), "..", "src", "static", "app.js"), encoding="utf-8").read()
    assert "modalCancel = () => resolve(null);" in js and "if (c) c();" in js
    assert "Stopping the artwork refresh" in js


def test_no_browser_confirm_left():
    """0.7.3: every "are you sure?" is the app's own window (ask), never the browser's confirm()."""
    import glob
    import os
    import re
    for f in glob.glob(os.path.join(os.path.dirname(__file__), "..", "src", "static", "*.js")):
        js = open(f, encoding="utf-8").read()
        assert not re.search(r"(?<![\w.])confirm\(", js), f
    js = open(os.path.join(os.path.dirname(__file__), "..", "src", "static", "app.js"), encoding="utf-8").read()
    assert "function ask(text" in js and "modalCancel = () => resolve(false);" in js


# ------------------------------------------------------------------ Plex: sign-in with plex.tv (part B)
from reviewarr import plex  # noqa: E402

MACHINE = "ab12" * 10
ACC_TOKEN, FRIEND_KEY = "ACCOUNTTOKEN-xyz123", "FRIENDSERVERKEY99"


def fake_tv(monkeypatch, calls, access=True, plex_id=4242, name="marco"):
    """plex.tv (PIN, user, resources) and the admin's Plex answering the friend's own key with the friend's marks."""
    base = plex._urlopen
    state = {"allowed": False}

    def answer(req, timeout, **kw):
        u = urllib.parse.urlsplit(req.full_url)
        head = dict(req.header_items())
        tok = head.get("X-plex-token", "")
        calls.append((req.get_method(), req.full_url, head))
        if u.netloc == "plex.tv":
            if u.path == "/api/v2/pins" and req.get_method() == "POST":
                return Answer(json.dumps({"id": 777, "code": "abcd1234"}).encode())
            if u.path == "/api/v2/pins/777":
                return Answer(json.dumps({"id": 777, "authToken": ACC_TOKEN if state["allowed"] else None}).encode())
            assert tok == ACC_TOKEN, "plex.tv asked without the account token"
            if u.path == "/api/v2/user":
                return Answer(json.dumps({"id": plex_id, "username": name}).encode())
            if u.path == "/api/v2/resources":
                res = [{"name": "Other", "clientIdentifier": "ff" * 20, "provides": "server", "accessToken": "OTHERKEY1234"}]
                if access:
                    res.append({"name": "Plex Casa", "clientIdentifier": MACHINE, "provides": "server", "owned": False,
                                "accessToken": FRIEND_KEY})
                return Answer(json.dumps(res).encode())
            raise AssertionError(req.full_url)
        if u.path == "/":
            return Answer(json.dumps({"MediaContainer": {"friendlyName": "Home", "machineIdentifier": MACHINE}}).encode())
        if tok == FRIEND_KEY and u.path.startswith("/library/sections/") and u.path.endswith("/all"):
            q = dict(urllib.parse.parse_qsl(u.query))
            rows = {"1": [{"ratingKey": "1", "viewCount": 0}],
                    "2": [{"ratingKey": "2", "leafCount": 8, "viewedLeafCount": 3, "lastViewedAt": 1767225600}]}
            got = rows.get(u.path.split("/")[3], []) if q["type"] in ("1", "2") else []
            return Answer(json.dumps({"MediaContainer": {"size": len(got), "Metadata": got}}).encode())
        return base(req, timeout, **kw)
    monkeypatch.setattr(plex, "_urlopen", answer)
    return state


def _plex_setup(client, monkeypatch, **kw):
    from test_scan import fake_plex
    calls = []
    fake_plex(monkeypatch)
    library.lib["items"] = {}
    library.scan(include_episodes=False)
    state = fake_tv(monkeypatch, calls, **kw)
    medialinks._pins.clear()
    medialinks._starts.clear()
    medialinks._last.clear()
    return calls, state


def test_plex_routes_need_a_sign_in(client, monkeypatch):
    _plex_setup(client, monkeypatch)
    o = new_client(client)
    for r in ("/api/me/media/plex/start", "/api/me/media/plex/check", "/api/me/media/plex/cancel", "/api/me/media/push"):
        assert post(o, r, {}).status_code == 401, r


def test_plex_link_keeps_only_the_server_key(client, monkeypatch):
    calls, state = _plex_setup(client, monkeypatch)
    g = _guest(client)
    with dbmod.db() as c:
        c.execute("UPDATE users SET tautulli_user = '99' WHERE username = 'guest'")
        c.commit()
    r = post(g, "/api/me/media/plex/start").json
    assert r["ok"] and r["url"].startswith("https://app.plex.tv/auth#?") and "code=abcd1234" in r["url"]
    assert "clientID=reviewarr-" in r["url"]
    w = post(g, "/api/me/media/plex/check").json
    assert w["ok"] and w["waiting"] and w["left"] > 0
    state["allowed"] = True
    d = post(g, "/api/me/media/plex/check").json
    assert d == {"ok": True, "waiting": False, "account": "marco"}
    assert medialinks.get_secret("link:plex:guest") == FRIEND_KEY
    with sqlite3.connect(dbmod.DB_PATH) as c:
        dump = "\n".join(c.iterdump())
        tt = c.execute("SELECT tautulli_user FROM users WHERE username = 'guest'").fetchone()[0]
    assert ACC_TOKEN not in dump and FRIEND_KEY not in dump
    assert tt == "4242"                                          # always the Plex account's own Tautulli user
    tv = [c for c in calls if "plex.tv" in c[1]]
    assert all(c[1].startswith("https://plex.tv/api/v2/") and ACC_TOKEN not in c[1] for c in tv)
    ids = {c[2]["X-plex-client-identifier"] for c in tv}   # one id for this Reviewarr: the PIN, the page and the checks
    assert len(ids) == 1 and "clientID=" + ids.pop() in r["url"]
    page = g.get("/api/me/media").json
    assert page["links"][0]["account"] == "marco" and "plex" in page["can_link"] and page["can_push"] is True
    assert ACC_TOKEN not in json.dumps(page) and FRIEND_KEY not in json.dumps(page)
    assert _brief(g, lkey("px", "1"))["status"] == "unwatched"               # the server account watched Arrival, not marco
    assert _brief(g, lkey("px", "2"))["status"] == "progress"
    assert post(g, "/api/me/media/plex/check").status_code == 400   # one PIN, one link


def test_plex_account_without_access_is_refused(client, monkeypatch):
    _calls, state = _plex_setup(client, monkeypatch, access=False)
    g = _guest(client)
    post(g, "/api/me/media/plex/start")
    state["allowed"] = True
    r = post(g, "/api/me/media/plex/check")
    assert r.status_code == 400 and "cannot open" in r.json["msg"] and "Nothing was saved" in r.json["msg"]
    assert not medialinks.links_of("guest") and medialinks.get_secret("link:plex:guest") == ""


def test_plex_pin_expires_and_starts_are_limited(client, monkeypatch):
    _plex_setup(client, monkeypatch)
    g = _guest(client)
    post(g, "/api/me/media/plex/start")
    medialinks._pins["guest"]["until"] = 0
    r = post(g, "/api/me/media/plex/check")
    assert r.status_code == 400 and "expired" in r.json["msg"]
    codes = [post(g, "/api/me/media/plex/start").status_code for _ in range(6)]
    assert codes[:4] == [200] * 4 and codes[-1] == 400


def test_one_plex_account_for_one_user(client, monkeypatch):
    _calls, state = _plex_setup(client, monkeypatch)
    g, h = _guest(client), _guest(client, "other")
    state["allowed"] = True
    post(g, "/api/me/media/plex/start")
    assert post(g, "/api/me/media/plex/check").json["ok"]
    post(h, "/api/me/media/plex/start")
    r = post(h, "/api/me/media/plex/check")
    assert r.status_code == 400 and "already linked" in r.json["msg"]


def test_rating_goes_to_plex_with_the_users_own_key(client, monkeypatch):
    calls, state = _plex_setup(client, monkeypatch)
    g, h = _guest(client), _guest(client, "other")
    assert g.get("/api/item?key=" + lkey("px", "1")).json["can_push"] is False     # no link, not an admin: no push
    state["allowed"] = True
    post(g, "/api/me/media/plex/start")
    post(g, "/api/me/media/plex/check")
    assert g.get("/api/item?key=" + lkey("px", "1")).json["can_push"] is True
    del calls[:]
    r = post(g, "/api/reviews", {"ref": by_id("px", "1")["ref"], "key": "1", "title": "T", "body": "Body of the review.", "rating": 7, "push_rating": True}).json
    assert r["ok"] and r["pushed"], r
    rate = [c for c in calls if "/:/rate" in c[1]]
    assert rate and rate[0][2]["X-plex-token"] == FRIEND_KEY
    assert by_id("px", "1")["rating"] == 9.0               # the server account's own rating is untouched
    r = post(h, "/api/reviews", {"ref": by_id("px", "1")["ref"], "key": "1", "title": "T", "body": "Body.", "rating": 5, "push_rating": True}).json
    assert r["ok"] and not r["pushed"]


def test_push_switch_is_personal(client, monkeypatch):
    _plex_setup(client, monkeypatch)
    g = _guest(client)
    r = post(g, "/api/me/media/push", {"on": False}).json
    assert (r["ok"], r["on"]) == (True, False)   # 0.8.13: with the Jellyfin / Emby thresholds
    assert g.get("/api/me/media").json["push"] is False
    assert client.get("/api/me/media").json["push"] is True
