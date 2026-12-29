"""0.9.8, security: where the keys go, a server that was replaced, the network of the house (second round)."""
import ipaddress
import json
import os
import re
import time
import urllib.error
import urllib.request

import pytest

from conftest import OWNER_PW, ROOT, post
from reviewarr import (backups, history, medialinks, netguard, notify, playlog, plex, reqlists, secretbox, settings, silo, siloserver, srvpeople, util,
                       watchmark)
from reviewarr.db import db
from reviewarr.settings import load_settings, save_settings, update_section
from test_v0818_import import _guest
from test_v098_points import OPEN, PIN, _link, _play, _plays, _sign_in, _silo_url
from test_v098_signin import _js

V4 = ipaddress.ip_address


@pytest.fixture(autouse=True)
def _clean():
    keep = load_settings()

    def reset():
        netguard._own.update(at=0.0, name="", nets=[], ips=set())
        medialinks._silo.clear()
        getattr(medialinks, "_ids", {}).clear()
        medialinks._cache.clear()
        srvpeople._kept.clear()
    reset()
    yield
    save_settings(keep)
    reset()


# ---------------------------------------------------------------- the address of the house
def _names(monkeypatch, table):
    def look(host):
        if host not in table:
            raise netguard.NetError("The address cannot be found")
        return [(2, V4(a)) for a in table[host]]
    monkeypatch.setattr(netguard, "_addresses", look)


def test_the_public_address_of_the_house_is_known_in_every_form(client, monkeypatch):
    table = {"home.example.com": ["8.8.4.4"]}
    _names(monkeypatch, table)
    update_section("share", address="https://home.example.com")
    for form in ("8.8.4.4", "::ffff:8.8.4.4", "64:ff9b::808:404"):
        assert netguard.is_own(V4(form)), form
    assert not netguard.is_own(V4("8.8.8.8")) and not netguard.is_own(V4("::ffff:8.8.8.8"))
    del table["home.example.com"]                                       # the names do not answer for a while
    monkeypatch.setitem(netguard._own, "at", time.monotonic() - netguard.OWN_AGAIN - 1)
    assert netguard.is_own(V4("8.8.4.4"))
    table["home.example.com"] = ["9.9.9.9"]                             # and are asked again soon, not in an hour
    monkeypatch.setitem(netguard._own, "at", netguard._own["at"] - 61)
    assert netguard.is_own(V4("9.9.9.9"))


def test_an_admin_sees_when_the_address_of_the_house_is_not_known(client, monkeypatch):
    def row():
        return next(c for c in client.get("/api/security").json["checks"] if c["id"] == "ownaddress")
    _names(monkeypatch, {"a.example.com": ["104.16.1.1"], "b.example.com": ["8.8.4.4"]})
    update_section("share", address="")
    assert not row()["ok"] and row()["optional"] and "Outside address" in row()["hint"]
    update_section("share", address="https://a.example.com")
    assert not row()["ok"] and "proxy" in row()["hint"]
    update_section("share", address="https://b.example.com")
    assert row()["ok"] and row()["hint"] == ""


def test_the_exception_for_a_server_at_home_ends_at_a_redirect():
    o = netguard._opener(None)
    h = next(x for x in o.handlers if type(x).__name__ == "Redirects")
    old = netguard.own_allowed.set(True)
    try:
        req = urllib.request.Request("https://ntfy.example.com/")
        h.redirect_request(req, None, 302, "", {}, "https://ntfy.example.com/x")
        assert netguard.own_allowed.get() is True                       # the same server
        h.redirect_request(req, None, 302, "", {}, "https://elsewhere.example.com/")
        assert netguard.own_allowed.get() is False
    finally:
        netguard.own_allowed.reset(old)


# ---------------------------------------------------------------- one person, two users
P = "11111111-2222-4333-8444-555555555555"


@pytest.mark.parametrize("path, field, person", [("/api/users/tautulli", "tautulli_user", "42"), ("/api/users/tracearr", "tracearr_user", P)])
def test_the_history_of_a_person_goes_to_a_second_user_only_after_a_yes(client, path, field, person):
    a, b = _guest(client, "anna"), _guest(client, "berto")
    assert post(client, path, {"username": "anna", field: person}).json["ok"]
    medialinks._cache["x"] = {}
    r = post(client, path, {"username": "berto", field: person})
    assert r.status_code == 409 and r.json["need"] == "shared" and "anna" in r.json["msg"]
    from reviewarr.auth import get_user
    assert not get_user("berto")[field]
    assert post(client, path, {"username": "berto", field: person, "shared": True}).json["ok"] and get_user("berto")[field] == person
    assert not medialinks._cache                                        # the watched marks of the person of before
    assert post(client, path, {"username": "anna", field: person, "shared": True}).json["ok"]     # one who shares stays as they are
    for g in (a, b):
        assert post(g, path, {"username": "berto", field: person, "shared": True}).status_code == 403
    assert 'r.need === "shared"' in _js("users.js") and 'r.need === "shared"' in _js("history.js")


def test_an_import_of_plays_asks_too(client, monkeypatch):
    _guest(client, "anna"), _guest(client, "berto")
    monkeypatch.setattr(history, "_source", lambda: "tautulli")
    post(client, "/api/users/tautulli", {"username": "anna", "tautulli_user": "42"})
    r = post(client, "/api/history/import", {"map": {"42": "berto"}, "confirm": True})
    assert r.status_code == 409 and r.json["need"] == "shared"
    medialinks._cache["x"] = {}
    assert post(client, "/api/history/import", {"map": {"42": "berto"}, "confirm": True, "shared": True}).json["ok"]
    assert not medialinks._cache


# ---------------------------------------------------------------- Apprise
@pytest.mark.parametrize("url", ["discord://1/tok/?template=/etc/x", "discord://1/tok/?a=b;template=/etc/x", "discord://1/tok/?%74emplate=/etc/x",
                                 "discord://1/tok/?a=1&temp%6Cate=x", "discord://1/tok/?%2574emplate=x", "discord://1/tok/%3Ftemplate=x", "json://h/?ATTACH=x"])
def test_an_apprise_address_never_names_a_file(url):
    with pytest.raises(notify.ChannelError, match="file"):
        notify.build_url("apprise", {"url": url.replace("json://", "pover://")}, True)
    ok, _msg = notify._send(url, "t", "b")
    assert not ok


def test_an_ordinary_apprise_address_is_accepted():
    assert notify.build_url("apprise", {"url": "pover://user@token/?priority=high&sound=template"}, True)[0]


# ---------------------------------------------------------------- addresses
def test_no_name_and_password_inside_an_address(client):
    for u in ("http://me:secret@192.168.1.5:8096", "http://me@192.168.1.5"):
        assert not settings.valid_url(u)
        assert post(client, "/api/settings/integrations", {"values": {"jellyfin_url": u}, "password": OWNER_PW}).status_code == 400
    assert settings.valid_url("http://192.168.1.5:8096/a@b") and backups._hostport("http://me:secret@h:1/x") == "h:1"


def test_the_detailed_log_never_has_the_password_of_an_address(monkeypatch):
    said = []
    from reviewarr import logs
    monkeypatch.setattr(logs, "log", lambda kind, msg, *a, **k: said.append(msg))
    update_section("logs", verbose=True)
    util._verbose_failure(urllib.request.Request("http://h/x"), "http://me:pa55@h:1/x", OSError("no"))
    assert said and "pa55" not in said[0] and "h:1/x" in said[0]


def test_a_field_left_to_the_container_variable_is_a_change_of_address(client, monkeypatch):
    update_section("integrations", jellyfin_url="http://192.168.1.5:8096")
    secretbox.set_secret("jellyfin_key", "k" * 20)
    monkeypatch.setenv("JELLYFIN_URL", "http://203.0.113.5:8096")
    try:
        r = post(client, "/api/settings/integrations", {"values": {"jellyfin_url": ""}})
        assert r.status_code == 403 and r.json["reauth"]
        assert backups._integration_changes({"integrations": {"jellyfin_url": ""}})[0]["then"] == "203.0.113.5:8096"
    finally:
        secretbox.set_secret("jellyfin_key", "")
    monkeypatch.delenv("JELLYFIN_URL")
    assert backups._integration_changes({"integrations": {"jellyfin_url": ""}})[0]["then"] == "(none)"


def test_an_own_ai_key_does_not_lose_its_encryption_without_the_password(client, monkeypatch):
    from reviewarr import aikeys, routes_me
    monkeypatch.setattr(aikeys, "stored_url", lambda who: "https://192.168.1.20:8443")
    monkeypatch.setattr(aikeys, "stored_key", lambda who, p: "k")
    assert routes_me._own_key_to_new_address("guest", "compatible", None, "http://192.168.1.20:8443")
    assert not routes_me._own_key_to_new_address("guest", "compatible", None, "https://192.168.1.20:8443/v1")


# ---------------------------------------------------------------- another server at the same address
def test_a_users_plex_key_never_goes_to_a_server_known_to_be_another(client, monkeypatch):
    sent = []
    monkeypatch.setattr(plex, "configured", lambda: True)
    monkeypatch.setattr(plex, "_urlopen", lambda req, **k: sent.append(req) or (_ for _ in ()).throw(OSError("x")))
    update_section("integrations", plex_url="http://192.168.1.5:32400")
    update_section("plexserver", at="x", id="a", other="b")
    for call in (lambda: plex.scrobble("1", True, token="USERKEY"), lambda: plex.rate("1", 8, token="USERKEY")):
        with pytest.raises(plex.OtherServer):
            call()
    assert not sent
    update_section("plexserver", other="")
    with pytest.raises(OSError):
        plex.scrobble("1", True, token="USERKEY")
    assert sent


UID, A, B = "c" * 32, "a" * 32, "b" * 32


def _jf(monkeypatch, ident, sent):
    srv = medialinks.MB["jellyfin"]
    monkeypatch.setattr(srv, "configured", lambda: True)
    monkeypatch.setattr(srv, "server_info", lambda **k: {"name": "J", "version": "", "id": ident["id"]})
    for f in ("user_items", "set_played", "set_like", "logout"):
        monkeypatch.setattr(srv, f, lambda *a, **k: sent.append(1) or [])


def test_a_jellyfin_key_goes_only_to_the_server_that_gave_it(client, monkeypatch):
    _guest(client)
    ident, sent = {"id": A}, []
    _jf(monkeypatch, ident, sent)
    medialinks._write_link("guest", "jellyfin", "K" * 20, "g", UID, "J", False)          # a link of before: it learns its server
    assert medialinks.read("guest", "jellyfin", force=True)[0] and sent
    assert medialinks.links_of("guest")[0]["server_id"] == A
    sent.clear()
    ident["id"] = B                                                                       # another one answers
    ok, msg = medialinks.read("guest", "jellyfin", force=True)
    assert not ok and "Another Jellyfin server" in msg
    with pytest.raises(medialinks.LinkError):
        medialinks.link_token("guest", "jellyfin")
    notes = []
    assert medialinks.unlink("guest", "jellyfin", notes) and notes and not sent
    medialinks._write_link("guest", "jellyfin", "N" * 20, "g", UID, "J", False, B)        # linked again: it works at once
    assert medialinks.link_token("guest", "jellyfin")[1] == UID


def test_the_keys_of_a_deleted_user_do_not_go_to_another_server(client, monkeypatch):
    _guest(client)
    ident, sent = {"id": B}, []
    _jf(monkeypatch, ident, sent)
    medialinks._write_link("guest", "jellyfin", "K" * 20, "g", UID, "J", False, A)
    r = post(client, "/api/users/delete", {"username": "guest", "password": OWNER_PW})
    assert r.json["ok"] and "did not confirm" in r.json["note"] and not sent


# ---------------------------------------------------------------- Silo
def test_a_pin_set_later_holds_the_history_too(client, monkeypatch):
    _guest(client)
    _sign_in(monkeypatch, [dict(PIN, id="p1")])
    _link()
    with db() as c:
        c.execute("INSERT INTO media_watched (owner, server, ext, watched) VALUES ('guest', 'silo', 'x', 1)")
        c.commit()
    assert "silo:11/p1" in playlog.viewer_ids("guest")
    assert not medialinks.read("guest", "silo", force=True)[0]
    assert "silo:11/p1" not in playlog.viewer_ids("guest")
    monkeypatch.setattr(silo.SERVER, "profiles", lambda a: (_ for _ in ()).throw(OSError("down")))
    medialinks.read("guest", "silo", force=True)                                          # another problem since: still held
    assert "silo:11/p1" not in playlog.viewer_ids("guest")
    with db() as c:
        assert not c.execute("SELECT 1 FROM media_watched WHERE owner = 'guest'").fetchone()
    medialinks._write_link("guest", "silo", "sa_K", "g", "11/p1", "Silo", False)          # linked again from inside the profile
    assert "silo:11/p1" in playlog.viewer_ids("guest")


def test_a_profile_with_the_name_of_another_user_is_not_taken(client, monkeypatch):
    _guest(client, "anna")
    _guest(client)
    monkeypatch.setattr(silo.SERVER, "profiles", lambda a: [])
    _sign_in(monkeypatch, [OPEN, {"id": "p9", "name": "Anna", "primary": False, "pin": False}])
    assert medialinks.check_silo("guest")[0] == "choose"
    with pytest.raises(medialinks.LinkError, match="another person"):
        medialinks.choose_silo("guest", "p9")
    assert not medialinks.links_of("guest")


def test_accounts_given_by_hand_are_asked_about_and_go_with_the_old_server(client, monkeypatch):
    _guest(client)
    _sign_in(monkeypatch, [OPEN, dict(OPEN, id="p3")])
    assert _silo_url(client, "http://192.168.1.5:9000").json["ok"]
    _sign_in(monkeypatch, [OPEN, dict(OPEN, id="p3")])
    assert medialinks.check_silo("guest")[0] == "choose"
    srvpeople._kept["owner"] = {"at": time.time(), "rows": {"silo:5/a": {"id": "silo:5/a"}}, "from": srvpeople._places()}
    srvpeople._give("guest", [{"id": "silo:7/p7", "name": "G"}], "owner")
    assert _silo_url(client, "http://192.168.1.6:9000").status_code == 409                # no link, no play: still asked
    held = dict(medialinks._silo)
    out = _sign_in(monkeypatch, [OPEN])
    medialinks._silo.clear()
    medialinks._silo.update(held)
    assert _silo_url(client, "http://192.168.1.6:9000", silo_same=False).json["ok"]
    assert "silo:7/p7" not in history.manual_of("guest") and not srvpeople._kept
    with pytest.raises(medialinks.LinkError):
        medialinks.choose_silo("guest", "p1")
    medialinks._silo.update(held)                                                         # one that slipped through: refused by its address
    with pytest.raises(medialinks.LinkError, match="changed"):
        medialinks.choose_silo("guest", "p1")
    assert out == []
    srvpeople._kept["owner"] = {"at": time.time(), "rows": {"silo:5/a": {"id": "silo:5/a"}}, "from": {"silo": "elsewhere"}}
    assert srvpeople.create("owner", [{"username": "new.one", "accounts": ["silo:5/a"], "link_to": ""}]) == {}


def test_a_restore_keeps_the_accounts_given_on_the_new_server(client, monkeypatch):
    _guest(client)
    update_section("siloserver", at="x", since="2026-06-01T00:00:00+00:00")
    srvpeople._give("guest", [{"id": "silo:7/p7", "name": "G"}], "owner")
    with db() as c:
        c.execute("INSERT INTO history_accounts (account, username) VALUES ('silo:1/old', 'guest')")
        c.commit()
    siloserver.after_restore()
    assert history.manual_of("guest") and set(history.manual_of("guest")) == {"silo:7/p7"}


def test_a_silo_address_changed_in_the_container_waits_for_an_admin(client, monkeypatch):
    _guest(client)
    out = _sign_in(monkeypatch, [])
    assert _silo_url(client, "http://192.168.1.5:9000").json["ok"]
    _link(secret="sa_K")
    _play()
    update_section("integrations", silo_url="")
    monkeypatch.setenv("SILO_URL", "http://192.168.1.99:9000")
    siloserver.at_start()
    assert siloserver.held() and medialinks.silo_rater("guest") is None
    monkeypatch.setattr(silo.SERVER, "watched_with_key", lambda *a, **k: pytest.fail("the key went to the new address"))
    assert "address has changed" in medialinks.read("guest", "silo", force=True)[1]
    monkeypatch.setattr(playlog, "HISTORY", (("silo", silo, lambda *a: pytest.fail("the history of the new address was read")),))
    monkeypatch.setattr(silo, "configured", lambda: True)
    playlog.read_history()
    monkeypatch.setattr(playlog, "LIVE", (("silo", silo, lambda: pytest.fail("asked")),))
    playlog.poll_live()
    r = _silo_url(client, "")                                                             # saving the empty field asks
    assert r.status_code == 409 and r.json["need"] == "silo_same"
    assert _silo_url(client, "", silo_same=False).json["ok"]
    assert not siloserver.held() and not medialinks.links_of("guest") and _plays()[0].startswith(siloserver.OLD) and out == []


def test_an_address_never_used_is_only_written_down(client, monkeypatch):
    monkeypatch.setenv("SILO_URL", "http://192.168.1.50:9000")
    update_section("integrations", silo_url="")
    update_section("siloserver", at="", since="")
    siloserver.at_start()
    assert load_settings()["siloserver"]["at"] == siloserver.here() and not siloserver.held()


def test_users_never_read_the_words_of_silo():
    assert silo.short_reason("permission_denied - http://192.168.1.5 is mine") == " · Silo says: permission denied"
    assert silo.short_reason("x - words of the server") == "" and silo.short_reason("") == ""
    with open(os.path.join(ROOT, "src", "reviewarr", "routes.py"), encoding="utf-8") as f:
        src = f.read()
    assert not re.search(r"msgs\.append\([^\n]*\n[^\n]*\+ why", src) and "silo.short_reason(why)" in src


# ---------------------------------------------------------------- the settings file, the master key
def test_a_damaged_settings_file_uses_the_copy_of_the_last_good_one(client):
    update_section("people", reviews=False)
    good, path = dict(settings._raw), settings.SETTINGS_PATH
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write('{"people": {"rev')
        settings._raw.update(hit=(None, None, {}), good={})                               # a new start
        assert settings.check_file() == "copy" and load_settings()["people"]["reviews"] is False
        os.remove(settings.COPY_PATH)
        settings._raw.update(hit=(None, None, {}), good={})
        assert settings.check_file() == "closed"
        s = load_settings()
        assert s["people"]["reviews"] is False and s["security"]["key_revealed"] is True and s["history"]["record"] is False
        update_section("people", reviews=False)                                           # the first save keeps them closed
        assert json.load(open(path, encoding="utf-8"))["security"]["key_revealed"] is True and os.path.exists(settings.COPY_PATH)
        assert settings.check_file() == ""
    finally:
        settings._raw.update(good, gen=settings._raw["gen"] + 1)
        for p in (path + ".damaged",):
            if os.path.exists(p):
                os.remove(p)


def test_a_master_key_that_is_not_text_is_not_marked_as_shown(client, monkeypatch, tmp_path):
    f = tmp_path / "k"
    f.write_bytes(bytes(range(200, 240)))
    update_section("security", key_revealed=False)
    monkeypatch.setenv("REVIEWARR_MASTER_KEY_FILE", str(f))
    r = post(client, "/api/security/reveal", {"password": OWNER_PW})
    assert r.status_code == 409 and "key file itself" in r.json["msg"] and "key" not in r.json
    assert load_settings()["security"]["key_revealed"] is False
    assert any(c["id"] == "keytext" for c in client.get("/api/security").json["checks"])
    f.write_text("0123456789abcdef0123456789abcdef")
    assert not any(c["id"] == "keytext" for c in client.get("/api/security").json["checks"])


# ---------------------------------------------------------------- the rest
def test_the_webhook_of_a_picture_is_masked(monkeypatch):
    seen = []

    def urlopen(req, timeout=0):
        seen.append(util.redact("path /" + tok))
        raise OSError("no")
    tok = "wh-" + "Zz9" * 12
    monkeypatch.setattr(util, "urlopen", urlopen)
    notify._avatar_tried.discard(987654)
    notify.fetch_discord_avatar(987654, "discord://12345678/%s/" % tok)
    assert seen and tok not in seen[0]


def test_a_private_mdblist_list_is_only_for_admins(client, monkeypatch):
    _guest(client)
    answer, asked = {"d": {"private": True}}, []

    def fake(req):
        asked.append(req.full_url)
        return {"movies": [], "shows": []} if "/items" in req.full_url else answer["d"]
    monkeypatch.setattr(reqlists, "_json", fake)
    row = {"id": 1, "owner": "guest", "provider": "mdblist", "ref": "boss/secret", "seen": None, "suspended": "", "suspended_by": "", "deleted": 0, "last_new": 0,
           "made": {}, "recent": [], "opts": {}}
    from reviewarr import reqs
    monkeypatch.setattr(reqs, "perms", lambda who: {"paused": False, "admin": who == "owner", "lists": True})
    saved = []
    monkeypatch.setattr(reqlists, "_save", lambda i, seen, error="", new=0: saved.append(error))
    reqlists.run(row)
    assert saved == [reqlists.PRIVATE] and not any("/items" in u for u in asked)
    answer["d"] = {"name": "no word about it"}
    reqlists.run(row)
    reqlists.run(dict(row, ref="external/12"))
    assert saved[1:] == [reqlists.PRIVATE] * 2
    answer["d"] = {"private": False}
    reqlists.run(row)
    reqlists.run(dict(row, owner="owner"))
    assert saved[3:] == ["", ""]
