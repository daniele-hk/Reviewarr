"""0.8.13 Mark watched / Mark unwatched: on every server the user linked that allows it, always with the
user's own link; the line under the button says why a server is skipped."""
import urllib.error

from conftest import login, new_client, post
from reviewarr import library, medialinks, plex, silo, watchmark
from reviewarr.db import db

JF = "0123456789abcdef0123456789abcdef"
JF_UID = "fedcba9876543210fedcba9876543210"
SI = "mv_heat"


def _guest(client, name="guest", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


def _setup(monkeypatch, calls):
    i = library.lib["items"]["101"]
    i.update(jf=JF, si=SI)
    monkeypatch.setattr(watchmark, "_configured", lambda s: True)
    monkeypatch.setattr(medialinks, "read_soon", lambda owner, server: calls.append(("read", owner, server)))
    monkeypatch.setattr(plex, "scrobble", lambda key, watched, token=None: calls.append(("plex", key, watched, token)))
    monkeypatch.setattr(medialinks.MB["jellyfin"], "set_played",
                        lambda uid, token, device, iid, watched, at=None: calls.append(("jellyfin", uid, token, iid, watched)))
    monkeypatch.setattr(medialinks.MB["silo"], "set_watched",
                        lambda key, profile, cid, watched: calls.append(("silo", key, profile, cid, watched)))
    return i


def _link(who, server, token, account_id):
    medialinks._store_link(who, server, token, "acct", account_id, server.title(), False)


def test_anonymous_and_bad_requests_are_refused(client, monkeypatch):
    _setup(monkeypatch, [])
    anon = new_client(client)
    assert post(anon, "/api/watchmark", {"key": "101", "watched": True}).status_code == 401
    assert post(client, "/api/watchmark", {"key": "nope", "watched": True}).status_code == 404
    assert post(client, "/api/watchmark", {"key": "101", "watched": "yes"}).status_code == 400
    r = post(client, "/api/watchmark", {"key": "101", "watched": True})   # no link: nothing to mark, and why
    assert r.status_code == 400 and "Link" in r.json["msg"]
    assert client.get("/api/item?key=101").json["mark"] is None


def test_each_user_marks_with_their_own_links_only(client, monkeypatch):
    calls = []
    _setup(monkeypatch, calls)
    _link("owner", "plex", "OWNERTOKEN99", "1")
    g = _guest(client)
    _link("guest", "plex", "GUESTTOKEN42", "7")
    _link("guest", "jellyfin", "GuestJellyfinToken0001", JF_UID)
    _link("guest", "silo", "sa_guestsilokey01", "acct/prof1")
    medialinks.set_silo_scopes("guest", ["watch:read"])   # Silo gave a key that may only read
    page = g.get("/api/item?key=101").json
    tg = {t["server"]: t for t in page["mark"]["targets"]}
    assert tg["plex"]["ok"] and tg["jellyfin"]["ok"] and not tg["silo"]["ok"] and "only read" in tg["silo"]["why"]
    assert "emby" not in tg   # not linked and the title is not on Emby: nothing to say
    r = post(g, "/api/watchmark", {"key": "101", "watched": True}).json
    assert r["ok"] and [x["server"] for x in r["results"] if x["ok"]] == ["plex", "jellyfin"]
    assert ("plex", "101", True, "GUESTTOKEN42") in calls and ("jellyfin", JF_UID, "GuestJellyfinToken0001", JF, True) in calls
    assert not any(c[0] == "silo" for c in calls) and not any("OWNERTOKEN99" in c for c in calls)
    with db() as c:
        rows = c.execute("SELECT owner, server, ext, watched FROM media_watched ORDER BY server").fetchall()
    assert rows == [("guest", "jellyfin", JF, 1), ("guest", "plex", "101", 1)]
    calls.clear()
    r = post(g, "/api/watchmark", {"key": "101", "watched": False}).json
    assert ("plex", "101", False, "GUESTTOKEN42") in calls
    with db() as c:
        assert c.execute("SELECT watched FROM media_watched WHERE owner = 'guest' AND server = 'plex'").fetchone()[0] == 0


def test_a_silo_key_that_may_only_read_is_learnt_from_the_refusal(client, monkeypatch):
    calls = []
    _setup(monkeypatch, calls)
    _link("owner", "silo", "sa_ownersilokey01", "acct/prof1")   # a link made before 0.8.13: scopes unknown

    def refuse(key, profile, cid, watched):
        raise urllib.error.HTTPError("http://silo/api/v2/watched/x", 403, "Forbidden", {}, None)
    monkeypatch.setattr(medialinks.MB["silo"], "set_watched", refuse)
    assert medialinks.silo_can_write("owner") is None
    r = post(client, "/api/watchmark", {"key": "101", "watched": True}).json
    assert [x for x in r["results"] if x["server"] == "silo"] == [{"server": "silo", "name": "Silo", "ok": False, "msg": watchmark.READ_ONLY}]
    assert medialinks.silo_can_write("owner") is False
    t = client.get("/api/item?key=101").json["mark"]["targets"]
    assert [x for x in t if x["server"] == "silo"] == [{"server": "silo", "name": "Silo", "ok": False, "why": watchmark.READ_ONLY}]


def test_a_silo_key_that_may_write_marks_the_profile(client, monkeypatch):
    calls = []
    _setup(monkeypatch, calls)
    _link("owner", "silo", "sa_ownersilokey01", "acct/prof1")
    medialinks.set_silo_scopes("owner", ["watch:read", "watch:write"])
    r = post(client, "/api/watchmark", {"key": "101", "watched": True}).json
    assert [x["server"] for x in r["results"] if x["ok"]] == ["silo"] and calls == [("silo", "sa_ownersilokey01", "prof1", SI, True)]


def test_only_linked_servers_with_the_title_are_named(client, monkeypatch):
    # 0.8.13: servers you did not link, or that lack the title, are not mentioned at all
    calls = []
    i = _setup(monkeypatch, calls)
    i.pop("jf")
    _link("owner", "jellyfin", "OwnerJellyfinToken001", JF_UID)
    assert client.get("/api/item?key=101").json["mark"] is None   # no server of yours has it: no button
    r = post(client, "/api/watchmark", {"key": "101", "watched": True}).json
    assert r["ok"] is False and calls == []


def test_the_clients_send_the_mark_with_the_users_key(monkeypatch):
    got = []
    monkeypatch.setattr(plex, "_request", lambda path, params=None, method="GET", timeout=30, token=None: got.append((path, params, method, token)) or {})
    plex.scrobble("101", True, token="USERKEY")
    plex.scrobble("101", False, token="USERKEY")
    assert got[0] == ("/:/scrobble", {"key": "101", "identifier": "com.plexapp.plugins.library"}, "PUT", "USERKEY")
    assert got[1][0] == "/:/unscrobble"
    for bad in (("../x", True, "K"), ("101", True, None)):
        try:
            plex.scrobble(*bad[:2], token=bad[2])
            raise AssertionError("refused")
        except ValueError:
            pass
    srv = medialinks.MB["jellyfin"]
    monkeypatch.setattr(type(srv), "url", lambda self: "http://jf:8096")
    sent = []
    monkeypatch.setattr(srv, "request", lambda path, **kw: sent.append((path, kw.get("method"), kw.get("token"))) or {})
    srv.set_played(JF_UID, "TOKEN", "reviewarr", JF, False)
    assert sent == [("/Users/%s/PlayedItems/%s" % (JF_UID, JF), "DELETE", "TOKEN")]
    try:
        srv.set_played("../admin", "TOKEN", "reviewarr", JF, True)
        raise AssertionError("refused")
    except ValueError:
        pass
    monkeypatch.setattr(type(silo.SERVER), "url", lambda self: "http://silo:8080")
    sent.clear()
    monkeypatch.setattr(silo.SERVER, "request", lambda path, **kw: sent.append((path, kw.get("method"), kw.get("headers"))) or {})
    silo.SERVER.set_watched("sa_key00000001", "prof1", SI, True)
    assert sent == [("/watched/" + SI, "POST", {"X-Profile-Id": "prof1"})]
