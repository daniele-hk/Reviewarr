"""0.9.8, security: accounts, sessions, invites, account links, keys and the logs."""
import json
import os
import threading
import time

import pytest

import app as appmod
from conftest import OWNER, OWNER_PW, TMP, login, new_client, post
from test_scan import fake_plex  # noqa: F401
from reviewarr import auth, comments, feeds, importer, integrations, invites, jellyfin, library, logs, medialinks, netguard, notify, plex, secretbox, settings, shared, util
from reviewarr.db import db

PW = "Guest-word-123!"


def _user(client, name="guest", role="user"):
    assert post(client, "/api/users", {"username": name, "password": PW, "role": role, "admin_password": OWNER_PW}).json["ok"]
    o = new_client(client)
    assert login(o, name, PW).json["ok"]
    return o


def _events():
    with logs.closing(logs._conn()) as c:
        return [r[0] for r in c.execute("SELECT msg FROM events ORDER BY id")]


# ---------------------------------------------------------------- sessions
def test_no_session_for_an_account_that_changed_while_signing_in(client):
    _user(client)
    old = auth.get_user("guest")
    with db() as c:
        c.execute("UPDATE users SET epoch = epoch + 1 WHERE username = 'guest'")
        c.commit()
    with appmod.app.test_request_context("/"):
        assert auth.login_session(old) is False
        assert auth.login_session(auth.get_user("guest")) is True


def test_a_request_is_carried_out_with_the_rights_its_sender_has_now(client, monkeypatch):
    g = _user(client, "second", "admin")
    real = auth.guard

    def demoted_meanwhile():   # the role goes after the first check, while the body is still coming in
        out = real()
        with db() as c:
            c.execute("UPDATE users SET role = 'user' WHERE username = 'second'")
            c.commit()
        return out
    monkeypatch.setattr(auth, "guard", demoted_meanwhile)
    r = post(g, "/api/users", {"username": "third", "password": PW, "role": "admin", "admin_password": PW})   # with the right password: only the role is missing
    assert r.status_code == 403 and "password" not in r.json["msg"].lower() and not auth.get_user("third")


def test_a_session_has_one_known_device_and_its_failures(client):
    g = _user(client)
    for _ in range(4):   # each request without the device cookie got a new device, and new tries at the password
        g.delete_cookie(auth.DEVICE_COOKIE)
        g.get("/api/auth/status")
    with db() as c:
        n = c.execute("SELECT COUNT(*) FROM devices WHERE username = 'guest'").fetchone()[0]
    assert n <= 2   # the sign-in's own, and the one of the session


def test_an_old_session_never_opens_a_new_account_of_the_same_name(client):
    g = _user(client)
    with db() as c:
        c.execute("UPDATE users SET created = '2999-01-01T00:00:00+00:00' WHERE username = 'guest'")
        c.commit()
    assert g.get("/api/auth/status").json["user"] is None


def test_names_of_the_internal_counters_are_no_user_names(client):
    o = new_client(client)
    for _ in range(12):
        post(o, "/api/auth/login", {"username": "jellyfin-link:guest", "password": "x"})
    assert not [k for k in auth._att if "jellyfin-link:guest" in k]


def test_only_one_first_admin(anon):
    out = []
    clients = [new_client(anon) for _ in range(4)]

    def go(c, n):
        out.append(post(c, "/api/users", {"username": "admin%d" % n, "password": OWNER_PW}).status_code)
    ts = [threading.Thread(target=go, args=(c, n)) for n, c in enumerate(clients)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert out.count(200) == 1 and len(auth.users_list()) == 1


def test_old_backups_are_something_to_inherit(anon):
    assert auth.has_data() is False
    os.makedirs(os.path.join(TMP, "backups"), exist_ok=True)
    open(os.path.join(TMP, "backups", "reviews-20260101-000000.db"), "wb").close()
    assert auth.has_data() is True


# ---------------------------------------------------------------- invites
def test_the_addresses_of_the_invites_need_the_password(client):
    assert post(client, "/api/users/address", {"address": "https://evil.example.com"}).status_code == 403
    assert post(client, "/api/users/address", {"address": "https://ok.example.com", "password": OWNER_PW}).json["ok"]


def test_invites_go_with_the_role_of_who_made_them(client):
    _user(client, "second", "admin")
    _user(client, "friend")
    invites.create("friend", "second")
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM invites WHERE username = 'friend'").fetchone()[0] == 1
    assert post(client, "/api/users/role", {"username": "second", "role": "user", "password": OWNER_PW}).json["ok"]
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM invites WHERE username = 'friend'").fetchone()[0] == 0


# ---------------------------------------------------------------- links with the media servers
def test_an_administrators_account_by_code_only_for_an_admin(client):
    _user(client)
    for server in ("jellyfin", "silo"):
        with pytest.raises(medialinks.LinkError, match="administers"):
            medialinks.by_code_ok("guest", server, "abc", "root", True)
        medialinks.by_code_ok(OWNER, server, "abc", "root", True)
    a = {"user_id": "a" * 32, "token": "T" * 20, "name": "root", "admin": True}
    with pytest.raises(medialinks.LinkError):
        medialinks._finish_mb("guest", "jellyfin", a, "dev")
    assert not medialinks.links_of("guest")


def test_an_account_named_like_another_user_needs_an_admin(client):
    _user(client)
    _user(client, "marco")
    with pytest.raises(medialinks.LinkError, match="another person"):
        medialinks.by_code_ok("guest", "plex", "42", "Marco", False)
    medialinks.by_code_ok("marco", "plex", "42", "Marco", False)
    from reviewarr.history import ACC_DDL
    with db() as c:   # an admin gave it to the guest: the guest can link it, nobody else
        c.execute(ACC_DDL)
        c.execute("INSERT INTO history_accounts (account, username) VALUES ('plex:42', 'guest')")
        c.commit()
    medialinks.by_code_ok("guest", "plex", "42", "Marco", False)
    assert medialinks.taken_by("plex", "42", "marco") == "guest"


def test_one_server_account_has_one_owner_also_at_the_same_moment(client, monkeypatch):
    _user(client, "user1")
    _user(client, "user2")
    monkeypatch.setattr(medialinks, "set_secret", lambda *a: time.sleep(.01))
    for n in range(8):
        got = []

        def go(who, n=n, got=got):
            try:
                medialinks._store_link(who, "emby", "k", "x", "%032x" % n, "Emby", False)
                got.append(who)
            except medialinks.LinkError:
                pass
        ts = [threading.Thread(target=go, args=(w,)) for w in ("user1", "user2")]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert len(got) == 1
    with pytest.raises(medialinks.LinkError):   # a user deleted while the server was answering
        medialinks._store_link("nobody", "emby", "k", "x", "f" * 32, "Emby", False)


def test_the_admins_are_told_of_a_new_link(client, monkeypatch):
    _user(client)
    monkeypatch.setattr(medialinks, "set_secret", lambda *a: None)
    medialinks._store_link("guest", "plex", "k", "marco_plex", "42", "Plex", False)
    assert [n for n in notify.notices(OWNER)[0] if "guest linked" in n["title"] and "marco_plex" in n["body"]]


def test_a_plex_server_that_says_it_is_another_gets_no_user_key(client, monkeypatch):
    monkeypatch.setitem(library.lib, "machine", "")
    assert plex.same_server("ab" * 20) and plex.same_server("ab" * 20)
    assert not plex.same_server("cd" * 20)
    with pytest.raises(plex.OtherServer):
        plex.must_be_same("cd" * 20)
    _user(client)
    monkeypatch.setattr(plex, "configured", lambda: True)
    monkeypatch.setattr(plex, "server_info", lambda timeout=30: {"machineIdentifier": "cd" * 20})
    sent = []
    monkeypatch.setattr(plex, "user_items", lambda *a, **k: sent.append(a) or [])
    medialinks._store_link("guest", "plex", "USERKEY12345", "x", "7", "Plex", False)
    ok, msg = medialinks.read("guest", "plex", force=True)
    assert not ok and not sent
    body = {"values": {"plex_url": settings.integ("plex_url") or "http://plex.local:32400"}}   # saving the address again confirms it, with the password
    assert post(client, "/api/settings/integrations", body).status_code == 403
    assert post(client, "/api/settings/integrations", dict(body, password=OWNER_PW)).json["ok"]
    assert plex.same_server("cd" * 20)


def test_a_new_address_for_linked_users_needs_the_password(client, monkeypatch):
    _user(client)
    settings.update_section("integrations", emby_url="https://emby.example.com")
    monkeypatch.setattr(medialinks, "read_soon", lambda *a: None)
    medialinks._store_link("guest", "emby", "USERKEY12345", "x", "a" * 32, "Emby", False)
    for new in ("https://evil.example.com", "http://emby.example.com"):
        r = post(client, "/api/settings/integrations", {"values": {"emby_url": new}, "secrets": {"emby_key": "0" * 32}})
        assert r.status_code == 403 and r.json["reauth"], new


def test_guesses_on_one_server_account_count_whoever_makes_them(client, monkeypatch):
    err = medialinks.LinkError("Wrong username or password.")
    err.wrong_password = True

    def link(who, name, pw, server="jellyfin"):
        if name == "mine":
            return "mine"
        raise err
    monkeypatch.setattr(medialinks, "link_jellyfin", link)
    g = _user(client)
    codes = []
    for n in range(40):
        codes.append(post(g, "/api/me/media/jellyfin", {"username": "victim", "password": "x%d" % n}).status_code)
        post(g, "/api/me/media/jellyfin", {"username": "mine", "password": "right"})   # used to clear the counter
    assert 429 in codes and codes.index(429) <= 12


# ---------------------------------------------------------------- who sees what the server account watched
def test_just_watched_is_new_only_for_the_server_account(client):
    old = {"1": {"key": "1", "level": "movie", "watched": False}, "2": {"key": "2", "level": "movie", "watched": False}}
    new = {"1": dict(old["1"], watched=True), "2": dict(old["2"]), "3": dict(old["1"], key="3")}
    library.mark_new(old, new, util.now())
    assert "new_at" not in new["1"] and new["1"]["new_seen"] and new["3"]["new_at"]
    _user(client)
    kept = library.lib["items"]
    try:
        library.lib["items"] = new
        assert library.new_keys("guest")[0] == {"3"} and library.new_keys(OWNER)[0] == {"1", "3"}
    finally:
        library.lib["items"] = kept


def test_a_mark_of_an_older_version_is_not_shown_to_the_others(client, monkeypatch):
    _user(client)
    monkeypatch.setitem(library.lib, "split", 0)
    at = util.now()
    monkeypatch.setitem(library.lib, "items", {"1": {"key": "1", "level": "movie", "watched": True, "added": "2020-01-01T00:00:00+00:00", "new_at": at}})
    assert not library.new_keys("guest")[0] and library.new_keys(OWNER)[0] == {"1"}
    n = {"1": dict(library.lib["items"]["1"])}
    n["1"].pop("new_at")
    library.mark_new(library.lib["items"], n, at, split=False)
    assert n["1"].get("new_seen") == at and "new_at" not in n["1"]


# ---------------------------------------------------------------- reviews and comments
def _shared_review(client):
    ref = library.lib["items"]["101"]["ref"]
    post(client, "/api/reviews", {"ref": ref, "key": "101", "title": "T", "body": "Words.", "rating": 8, "shared": True, "spoilers": "no"})
    with db() as c:
        return ref, c.execute("SELECT sid FROM reviews WHERE ref = ?", (ref,)).fetchone()[0]


def test_a_comment_can_be_taken_back_when_its_review_is_private(client):
    ref, sid = _shared_review(client)
    g = _user(client)
    r = post(g, "/api/shared/%s/comments" % sid, {"text": "Mine", "spoiler": False})
    cid = r.json["items"][0]["id"]
    assert post(client, "/api/reviews/bulk", {"action": "share", "refs": [ref], "shared": False}).json["ok"]
    assert post(g, "/api/shared/%s/comments/%d/delete" % (sid, cid)).status_code == 200
    other = _user(client, "friend")
    assert post(other, "/api/shared/%s/comments/%d/delete" % (sid, cid)).status_code == 404


def test_only_me_works_while_sharing_is_off(client, monkeypatch):
    ref, _sid = _shared_review(client)
    monkeypatch.setattr(shared, "on", lambda: False)
    assert post(client, "/api/reviews/bulk", {"action": "share", "refs": [ref], "shared": False}).json["ok"]
    assert post(client, "/api/reviews/bulk", {"action": "share", "refs": [ref], "shared": True, "spoilers": "no"}).status_code == 403


def test_no_spoilers_never_uncovers_an_earlier_review(client):
    with db() as c:
        c.execute("INSERT INTO review_older (owner, ref, created, body, spoilers) VALUES (?, 'x', '2020', 'w', 'yes')", (OWNER,))
        c.commit()
    shared.answer(OWNER, ["x"], "no")
    with db() as c:
        assert c.execute("SELECT spoilers FROM review_older WHERE ref = 'x'").fetchone()[0] == "yes"


# ---------------------------------------------------------------- keys, settings and logs
def test_a_master_key_that_cannot_be_read_is_never_replaced(client, monkeypatch):
    secretbox.raw_master()
    before = open(secretbox.MASTER_PATH, "rb").read()
    real = open

    def refused(path, *a, **k):
        if path == secretbox.MASTER_PATH:
            raise PermissionError(13, "no")
        return real(path, *a, **k)
    monkeypatch.setattr("builtins.open", refused)
    with pytest.raises(secretbox.MasterKeyError):
        secretbox.raw_master()
    monkeypatch.undo()
    assert open(secretbox.MASTER_PATH, "rb").read() == before


def test_a_key_file_that_is_the_one_of_the_data_folder_stays(client, monkeypatch):
    secretbox.raw_master()
    monkeypatch.setenv("REVIEWARR_MASTER_KEY_FILE", secretbox.MASTER_PATH)
    secretbox.rekey()
    assert os.path.exists(secretbox.MASTER_PATH)


def test_settings_that_cannot_be_read_are_not_replaced_by_the_defaults(client, monkeypatch):
    settings.update_section("people", reviews=False)
    assert settings.load_settings()["people"]["reviews"] is False

    def refused():
        raise PermissionError(13, "no")
    monkeypatch.setattr(settings, "_load_file", refused)
    settings._raw["gen"] += 1
    assert settings.load_settings()["people"]["reviews"] is False   # the last good ones
    with pytest.raises(OSError):
        settings.update_section("backup", keep=3)
    monkeypatch.undo()
    settings._raw["gen"] += 1
    assert settings.load_settings()["people"]["reviews"] is False and settings.load_settings()["backup"]["keep"] == 14


def test_a_stored_key_opens_only_in_its_own_place(client):
    settings_row = "tmdb_key"
    secretbox.set_secret(settings_row, "a-secret-value-1")
    with db() as c:
        v = c.execute("SELECT value FROM secrets WHERE name = ?", (settings_row,)).fetchone()[0]
        c.execute("INSERT INTO secrets (name, value, updated) VALUES ('omdb_key', ?, 'x')", (v,))
        c.commit()
    secretbox.clear_cache()
    assert secretbox._stored("omdb_key") == "" and secretbox._stored(settings_row) == "a-secret-value-1"


def test_a_webhook_is_masked_piece_by_piece(client):
    tok = "Zx9" * 20
    notify._mask("discord://123456789012345678/%s/" % tok)
    assert tok not in util.redact("POST /api/webhooks/123456789012345678/%s 401" % tok)


def test_an_encoding_error_never_logs_the_key(client, monkeypatch):
    def broken(*a, **k):
        "KEY-VERY-SECRET-\u2019".encode("latin-1")
    e = None
    try:
        broken()
    except UnicodeEncodeError as x:
        e = x
    assert "VERY-SECRET" in repr(e) and "VERY-SECRET" not in util.describe(e) and "VERY-SECRET" not in appmod._what(e)
    assert "repr(e)" not in open(integrations.__file__, encoding="utf-8").read()


def test_words_of_others_never_mention_anybody_on_discord(client, monkeypatch):
    import apprise
    sent = []
    monkeypatch.setattr(apprise.Apprise, "notify", lambda self, **k: sent.append(k) or True)
    ok, _ = notify.send("discord://123456789012345678/%s/" % ("Ab1" * 20), "hi @everyone", "<@123> @here")
    assert ok and not [w for w in ("@everyone", "@here", "<@1") if w in sent[0]["title"] + sent[0]["body"]]


def test_an_odd_title_does_not_stop_the_notifications(client, monkeypatch):
    cfg = {"host": "mail.example.com", "port": 465, "sec": "ssl", "user": "", "password": "", "from": "a@example.com", "to": "b@example.com"}
    monkeypatch.setattr(notify, "_send_email", lambda url, title, body, local_ok: (True, title))
    assert notify.send("rvmail://" + json.dumps(cfg), "A\u2028B\x85C\x0bD", "x") == (True, "A B C D")

    def boom(*a):
        raise ValueError("Header values may not contain linefeed")
    monkeypatch.setattr(notify, "_send_email", boom)
    assert notify.send("rvmail://" + json.dumps(cfg), "t", "x")[0] is False


def test_the_log_says_who_deleted_a_user(client):
    _user(client)
    assert post(client, "/api/users/delete", {"username": "guest", "password": OWNER_PW}).json["ok"]
    with logs.closing(logs._conn()) as c:
        r = c.execute("SELECT user FROM events WHERE msg LIKE 'User guest deleted%' ORDER BY id DESC LIMIT 1").fetchone()
    assert r[0] == OWNER


def test_a_deleted_user_leaves_no_import_behind(client):
    job = {"state": "running", "cancel": False}
    importer._jobs["guest"], importer._pending["guest"] = job, {"at": time.time(), "name": "x", "kind": "csv", "tables": []}
    importer.forget_user("guest")
    assert job["cancel"] and "guest" not in importer._jobs and "guest" not in importer._pending


def test_a_title_that_arrives_after_its_user_was_deleted_is_not_kept(client, monkeypatch):
    from reviewarr import manual, tmdb
    monkeypatch.setattr(tmdb, "key", lambda: "k" * 32)
    monkeypatch.setattr(tmdb, "movie_info", lambda *a, **k: {"title": "M"})
    monkeypatch.setattr(manual, "in_library", lambda *a: None)
    assert manual.add("nobody", "movie", 5, "")[0] is None and manual.add(OWNER, "movie", 6, "")[0]
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM manual_titles WHERE owner = 'nobody'").fetchone()[0] == 0
