"""0.9.8, security: what stays of an account, of a link and of an installation when they go, or come back from a backup."""
import os
import sqlite3
import time
from contextlib import closing

import pytest

from conftest import OWNER, OWNER_PW, login, new_client, post
from reviewarr import aikeys, auth, backups, jellyfin, leavers, medialinks, playlog, plexwl, ratesync, reqlists, reqs, routes_me, scheduler, secretbox, settings, shared, silo
from reviewarr.db import db
from test_v0818_import import _guest
from test_v097_shared import _ref, _save

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 60


def _delete(client, name="guest"):
    return post(client, "/api/users/delete", {"username": name, "password": OWNER_PW})


def _belongings(name="guest"):
    """A photo, plays, a ratings file, keys, a request, a list and a report of theirs."""
    os.makedirs(routes_me.AVATAR_DIR, exist_ok=True)
    with open(routes_me._avatar_base(name) + ".png", "wb") as f:
        f.write(PNG)
    os.makedirs(ratesync.DIR, exist_ok=True)
    with open(ratesync.path_of(name), "w") as f:
        f.write("x")
    with closing(playlog.hdb()) as c:
        c.execute("INSERT INTO plays (row_id, user_id, source, title, started, imported) VALUES (1, ?, 'builtin', 'x', 5, 'tautulli')", ("rv:" + name,))
        c.commit()
    for n in (medialinks._secret(name, "jellyfin"), aikeys._secret(name, "openai"), plexwl._secret(name)):
        secretbox.set_secret(n, "KEY-" + n)


def _left(name="guest"):
    out = []
    with db() as c:
        out += [r[0] for r in c.execute("SELECT name FROM secrets WHERE name LIKE ?", ("%:" + name,))]
        for t in ("requests", "issues", "request_lists", "request_votes", "sessions", "leavers"):
            out += [t for _ in c.execute("SELECT 1 FROM %s WHERE %s = ?" % (t, "username" if t in ("sessions", "leavers") else "owner"), (name,))]
    with closing(playlog.hdb()) as c:
        out += ["play" for _ in c.execute("SELECT 1 FROM plays WHERE user_id = ?", ("rv:" + name,))]
    return out + (["photo"] if routes_me._avatar_path(name) else []) + (["csv"] if os.path.exists(ratesync.path_of(name)) else [])


def _ask(who="guest"):
    with db() as c:
        rid = c.execute("INSERT INTO requests (kind, ext_id, title, owner, at, app, state) VALUES ('movie', 5, 'M', ?, 'x', 'radarr', 'pending')", (who,)).lastrowid
        iid = c.execute("INSERT INTO issues (owner, item_key, title, what, at) VALUES (?, '101', 'M', 'audio', 'x')", (who,)).lastrowid
        lid = c.execute("INSERT INTO request_lists (owner, provider, ref, added) VALUES (?, 'mdblist', 'a/b', 'x')", (who,)).lastrowid
        for k in ("req-new:%d" % rid, "issue-new:%d" % iid, "list-ans:%d:x" % lid, "ai-host:guest:h:1:x", "link:plex:guest:1", "req-new:999", "list-ans:999:%d:x" % lid, "link:plex:guests:1"):
            c.execute("INSERT INTO notices (owner, at, kind, title, body, link, dkey, pending) VALUES ('owner', 'x', 'request', 'guest asks', '', '', ?, '[]')", (k,))
        c.commit()


# ---------------------------------------------------------------- deleting an account
def test_a_deletion_leaves_nothing(client):
    _guest(client)
    _belongings()
    _ask()
    assert _left()
    assert _delete(client).json["ok"] and _left() == []
    with db() as c:   # the notices about them go, the others stay
        assert {r[0].split(":")[1] for r in c.execute("SELECT dkey FROM notices")} == {"999", "plex"}
        assert c.execute("SELECT COUNT(*) FROM notices").fetchone()[0] == 3


@pytest.mark.parametrize("where", ["reviewarr.ratesync.forget", "reviewarr.history.forget_user", "reviewarr.medialinks.forget_keys", "reviewarr.reqs.forget_user", "reviewarr.routes_me._remove_avatar"])
def test_a_deletion_that_stops_half_way_is_finished_later(client, monkeypatch, where):
    _guest(client)
    _belongings()
    _ask()
    with monkeypatch.context() as m:
        def boom(*a):
            raise RuntimeError("stopped here")
        m.setattr(where, boom)
        assert _delete(client).json["ok"] and not auth.get_user("guest")
        with db() as c:   # keys and requests never wait
            assert not c.execute("SELECT 1 FROM secrets WHERE name LIKE '%:guest'").fetchone() and not c.execute("SELECT 1 FROM requests").fetchone()
        assert "leavers" in _left()
    scheduler._daily["at"] = 0
    scheduler.daily_cleanup()
    assert _left() == []


def test_a_name_in_use_again_is_not_cleaned(client):
    _guest(client)
    _belongings()
    with db() as c:
        c.execute("INSERT INTO leavers (username, at) VALUES ('guest', 'x')")
        c.commit()
    leavers.tick()
    left = _left()
    assert "photo" in left and "play" in left and "leavers" not in left


# ---------------------------------------------------------------- restores
def _backup():
    return backups.make_backup("manual")


def _restore(client, name):
    r = post(client, "/api/backups/restore", {"name": name, "password": OWNER_PW})
    assert r.json["ok"], r.json
    client.csrf = client.get("/api/auth/status").json["csrf"]


def test_a_name_that_a_restore_made_free_starts_clean(client):
    name = _backup()
    _guest(client)
    _belongings()
    _restore(client, name)
    assert not auth.get_user("guest") and "photo" in _left()     # nothing is lost: the restore can be undone
    g = _guest(client)
    assert _left() == ["sessions"] and g.get("/api/avatar/guest").status_code == 404


def test_the_window_names_the_accounts_that_come_back(client):
    _guest(client)
    name = _backup()
    assert post(client, "/api/backups/check", {"name": name}).json["summary"]["back"] == []
    _delete(client)
    s = post(client, "/api/backups/check", {"name": name}).json["summary"]
    assert s["back"] == ["guest"] and s["new_admins"] == []


def test_what_was_withdrawn_stays_withdrawn(client):
    g = _guest(client)
    sid = _save(client, shared=True, spoilers="no").json["review"]["sid"]
    kept = _save(g, "Still shared.", shared=True, spoilers="no").json["review"]["sid"]
    with db() as c:
        for host, state in (("ai.lan", "allowed"), ("ok.lan", "allowed")):
            c.execute("INSERT INTO ai_hosts (owner, host, port, state) VALUES ('guest', ?, 1234, ?)", (host, state))
        c.commit()
    name = _backup()
    post(client, "/api/reviews/bulk", {"refs": [_ref()], "action": "share", "shared": False})
    assert aikeys.decide("guest", "ai.lan", 1234, False, OWNER)
    _restore(client, name)
    assert shared.one(sid) is None and shared.one(kept) and aikeys.approved("guest") == {("ok.lan", 1234)}
    assert {h["host"]: h["state"] for h in aikeys.hosts()} == {"ai.lan": "waiting", "ok.lan": "allowed"}


def test_the_lists_in_memory_follow_the_restore(client):
    from reviewarr import importer, manual
    name = _backup()
    job = {"state": "running", "cancel": False}
    importer._jobs["guest"], manual._cache["guest"] = job, {"m1": {}}
    _restore(client, name)
    assert job["cancel"] and not importer._jobs and not manual._cache


# ---------------------------------------------------------------- a full backup on another installation
def _reset():
    os.remove(settings.SETTINGS_PATH)
    settings._raw["gen"] += 1


def test_a_full_backup_keeps_what_the_admin_had_closed(client):
    settings.update_section("people", reviews=False)
    settings.update_section("security", idle_days=7)
    settings.update_section("requests", defaults=dict(reqs.DEFAULT_PERMS, request=False, released_only=True))
    settings.update_section("ai_api", share=False, month_limit=20)
    settings.update_section("logs", verbose=True)
    settings.update_section("paused", mal={"at": "x", "by": "owner"})
    settings.update_section("care", rules=[{"id": 1}], preview_only=False)
    settings.update_section("share", address="https://reviews.example.com")
    blob = backups.export_full()
    _reset()
    s = settings.load_settings()
    assert s["people"]["reviews"] is True and s["security"]["idle_days"] == 0
    left = backups.import_full(blob, preview=True)["left"]
    assert settings.load_settings()["people"]["reviews"] is True      # the window changes nothing
    out = []
    backups.import_full(blob, left=out)
    s = settings.load_settings()
    assert s["people"]["reviews"] is False and s["security"]["idle_days"] == 7 and s["ai_api"]["month_limit"] == 20 and s["logs"]["verbose"] is True
    assert reqs.defaults()["request"] is False and reqs.defaults()["released_only"] is True and reqs.defaults()["movie"] is True
    assert s["paused"]["mal"] == {"at": "x", "by": "owner"} and s["paused"]["tmdb"] is None
    assert s["care"]["rules"] == [] and s["care"]["preview_only"] is True and s["share"]["address"] == ""
    assert out == left == ["Library care", "Addresses for invite links"]


def test_a_full_backup_never_opens_what_is_closed_here(client):
    settings.update_section("ai_api", share=True, month_limit=0)
    settings.update_section("filedelete", on=True)
    blob = backups.export_full()
    _reset()
    settings.update_section("people", reviews=False)
    settings.update_section("security", idle_days=3)
    settings.update_section("history", record=False)
    settings.update_section("updates", check=False)
    settings.update_section("requests", defaults=dict(reqs.DEFAULT_PERMS, movie=False))
    out = []
    backups.import_full(blob, left=out)
    s = settings.load_settings()
    assert s["people"]["reviews"] is False and s["security"]["idle_days"] == 3 and s["ai_api"]["share"] is False and s["filedelete"]["on"] is False
    assert reqs.defaults()["movie"] is False and s["history"]["record"] is False and s["updates"]["check"] is False
    assert "Delete from title pages" in out and "Shared AI keys and their monthly limit" in out and "Users can share reviews and ratings" in out


@pytest.mark.parametrize("bad", [None, [], "x", {"people": "x", "security": {"idle_days": "7"}, "requests": {"defaults": []}, "ai_api": {"month_limit": True}, "paused": {"mal": "x", "zzz": {"at": "a", "by": "b"}}}])
def test_odd_settings_in_a_full_backup_change_nothing(client, bad):
    before = settings.load_settings()
    cur = settings.load_settings()
    backups._take_settings(cur, bad if isinstance(bad, dict) else {})
    assert cur == before


def test_every_setting_is_restored_or_named():
    """A new section must be added to one of the two."""
    named = {n for n, _l, _k in backups.NOT_TAKEN + backups.LIMITS}
    taken = {"integrations", "schedule", "backup", "images", "tautulli", "tracearr", "history", "updates", "logs", "paused"}
    own = {"plexserver", "siloserver"}   # written by Reviewarr at the first contact with the server
    assert set(settings.DEFAULTS) == named | taken | own


# ---------------------------------------------------------------- stickers
@pytest.mark.parametrize("mime", ["text/html", "text/javascript", "text/css", "image/svg+xml", "image/png"])
def test_a_sticker_is_a_picture_or_nothing(client, mime):
    with db() as c:
        c.execute("INSERT INTO diary_stickers (id, owner, mime, data, created) VALUES ('AAAAAAAAAAAAAAAA', 'owner', ?, ?, 'x')", (mime, b"<script>alert(1)</script>"))
        c.execute("INSERT INTO diary_stickers (id, owner, mime, data, created) VALUES ('BBBBBBBBBBBBBBBB', 'owner', ?, ?, 'x')", (mime, PNG))
        c.commit()
    assert client.get("/api/diary/sticker/AAAAAAAAAAAAAAAA").status_code == 404
    r = client.get("/api/diary/sticker/BBBBBBBBBBBBBBBB")
    assert r.status_code == 200 and r.mimetype == "image/png"


# ---------------------------------------------------------------- links
@pytest.fixture()
def _servers(monkeypatch):
    calls = []
    for srv in (jellyfin.SERVER, silo.SERVER):
        monkeypatch.setattr(srv, "configured", lambda: True)
        monkeypatch.setattr(srv, "logout", lambda token, device: calls.append(token))
    monkeypatch.setattr(medialinks, "read_soon", lambda *a: None)
    yield calls
    medialinks._silo.clear()


def _list(who, provider):
    with db() as c:
        c.execute("INSERT INTO request_lists (owner, provider, ref, added, seen) VALUES (?, ?, 'p1', 'x', '[1]')", (who, provider))
        c.commit()


def test_another_account_over_the_first_takes_nothing_of_it(client, monkeypatch, _servers):
    from reviewarr import tracearr
    _guest(client)
    monkeypatch.setattr(tracearr, "identity_of_plex", lambda pid: "T-" + pid)
    medialinks._store_link("guest", "plex", "K1", "first", "100", "Plex", False)
    with db() as c:
        c.execute("UPDATE users SET tautulli_user = '100', tracearr_user = 'T-100' WHERE username = 'guest'")
        c.execute("INSERT INTO media_ratings (owner, server, ext, value) VALUES ('guest', 'plex', '1', 8)")
        c.commit()
    secretbox.set_secret(plexwl._secret("guest"), "WATCHLIST-KEY-1")
    _list("guest", "plex")
    medialinks._store_link("guest", "plex", "K1b", "first", "100", "Plex", False)     # the same account again: all stays
    assert plexwl.key_of("guest") and reqlists.lists_of("guest") and auth.get_user("guest")["tracearr_user"] == "T-100"
    medialinks._store_link("guest", "plex", "K2", "second", "200", "Plex", False)
    u = auth.get_user("guest")
    assert not u["tautulli_user"] and not u["tracearr_user"] and not plexwl.key_of("guest") and reqlists.lists_of("guest") == []
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM media_ratings").fetchone()[0] == 0
    assert medialinks.links_of("guest")[0]["account_id"] == "200" and secretbox.get_secret("link:plex:guest") == "K2"


def test_another_jellyfin_account_closes_the_key_of_the_first(client, _servers):
    _guest(client)
    medialinks._store_link("guest", "jellyfin", "J1", "a", "u1", "J", False)
    medialinks._store_link("guest", "jellyfin", "J2", "b", "u2", "J", False)
    assert _servers == ["J1"]


def test_the_silo_watchlist_goes_with_the_link(client, _servers):
    _guest(client)
    medialinks._store_link("guest", "silo", "sa_K1", "a", "11/21", "Silo", False)
    _list("guest", "silo")
    assert medialinks.unlink("guest", "silo") and reqlists.lists_of("guest", True) == []
    medialinks._store_link("guest", "silo", "sa_K1", "a", "11/21", "Silo", False)
    _list("guest", "silo")
    medialinks._store_link("guest", "silo", "sa_K2", "b", "11/22", "Silo", False)      # another profile over the first
    assert reqlists.lists_of("guest", True) == []


def test_a_key_that_stays_open_is_told(client, monkeypatch, _servers):
    g = _guest(client)
    link = lambda server, key: medialinks._store_link("guest", server, key, "a", "u1", "S", False)
    link("jellyfin", "J1")
    assert post(g, "/api/me/media/unlink", {"server": "jellyfin"}).json == {"ok": True, "note": ""} and _servers == ["J1"]
    link("silo", "sa_K1")
    r = post(client, "/api/users/media/unlink", {"username": "guest", "server": "silo", "password": OWNER_PW}).json
    assert r["ok"] and "API Keys" in r["note"]

    def away(token, device):
        raise OSError("no answer")
    monkeypatch.setattr(jellyfin.SERVER, "logout", away)
    link("jellyfin", "J2")
    assert "Dashboard" in post(g, "/api/me/media/unlink", {"server": "jellyfin"}).json["note"]
    link("jellyfin", "J3")
    monkeypatch.setattr(jellyfin.SERVER, "configured", lambda: False)                    # the integration was removed
    assert "Jellyfin" in post(g, "/api/me/media/unlink", {"server": "jellyfin"}).json["note"]
    link("jellyfin", "J4")
    link("silo", "sa_K2")
    note = _delete(client).json["note"]
    assert "Jellyfin" in note and "Silo" in note
    from reviewarr import logs
    with logs.closing(logs._conn()) as c:
        assert c.execute("SELECT COUNT(*) FROM events WHERE msg LIKE 'Jellyfin did not confirm that the key of guest%'").fetchone()[0] >= 3


def test_a_silo_sign_in_left_half_way_is_closed(client, monkeypatch, _servers):
    _guest(client)
    wait = lambda tok, until: medialinks._silo.update(guest={"code": "", "secret": "", "token": tok, "account": "11", "profiles": [], "until": until, "sid": "", "interval": 5, "at": medialinks.siloserver.here()})
    monkeypatch.setattr(silo.SERVER, "device_start", lambda device: {"code": "c", "secret": "s", "expires_in": 600, "interval": 5, "user_code": "AB-CD"})
    monkeypatch.setattr(silo.SERVER, "device_cancel", lambda code, device: None)
    monkeypatch.setattr(medialinks, "session_tag", lambda: "")
    monkeypatch.setattr(medialinks, "same_session", lambda p: True)
    wait("S1", time.time() + 99)
    medialinks.start_silo("guest")                  # started again
    wait("S2", time.time() - 1)
    with pytest.raises(medialinks.LinkError):
        medialinks._silo_pending("guest")           # too late
    wait("S3", time.time() + 99)
    medialinks.expire_silo()
    assert "guest" in medialinks._silo
    wait("S3", time.time() - 1)
    medialinks.expire_silo()                        # nobody came back
    wait("S4", time.time() + 99)
    _delete(client)
    assert _servers == ["S1", "S2", "S3", "S4"] and not medialinks._silo


# ---------------------------------------------------------------- sessions
def test_an_ended_session_leaves_no_known_device(client):
    _guest(client)
    with db() as c:
        c.execute("DELETE FROM devices")
        c.execute("DELETE FROM sessions WHERE username = 'guest'")
        c.commit()
    a, b = new_client(client), new_client(client)
    for s in (a, b):
        login(s, "guest", "Passw0rd!x")
    for _ in range(4):
        b.delete_cookie(auth.DEVICE_COOKIE)
        b.get("/api/me/sessions")
    sid = next(s["id"] for s in a.get("/api/me/sessions").json["items"] if not s["current"])
    assert post(a, "/api/me/sessions/end", {"id": sid}).json["count"] == 1
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM devices WHERE username = 'guest'").fetchone()[0] == 1   # only this browser's
