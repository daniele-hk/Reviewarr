"""0.9.8, security: sign-in, sessions and deleted users, second round."""
import json
import os
import re
import threading
import time
from contextlib import closing

import pytest

import app as appmod
from conftest import OWNER, OWNER_PW, ROOT, login, new_client, post
from reviewarr import auth, invites, leavers, logs, notify, recap, reqs, srvpeople, tracearr
from reviewarr.db import change_prefs, db, get_prefs
from reviewarr.settings import load_settings, update_section
from test_v0818_import import _guest
from test_v097_shared import _save

PW = "Passw0rd!x"
NEW = "An0ther-Way"


@pytest.fixture(autouse=True)
def _clean():
    auth._uses.clear()
    auth._att.clear()
    auth._refused.clear()
    yield
    auth._att.clear()


def _js(name):
    with open(os.path.join(ROOT, "src", "static", name), encoding="utf-8") as f:
        return f.read()


def _log(n=30):
    with closing(logs._conn()) as c:
        return c.execute("SELECT msg, user FROM events ORDER BY id DESC LIMIT ?", (n,)).fetchall()


def _copy(c):
    """Another browser with a copy of every cookie of this one."""
    o = c.application.test_client()
    for k in c._cookies.values():
        o.set_cookie(k.key, k.value, path=k.path)
    o.csrf = c.csrf
    return o


def _mfa(client, c, pw=PW):
    """2FA on; returns (secret, recovery codes)."""
    s = post(c, "/api/mfa/setup", {"password": pw}).json["secret"]
    r = post(c, "/api/mfa/enable", {"code": auth.totp_at(s, int(time.time() // 30))})
    assert r.json["ok"], r.json
    return s, r.json["recovery"]


# ---------------------------------------------------------------- a copy of the session
def test_a_copied_session_ends_with_a_change_of_password(client):
    g = _guest(client)
    other = _copy(g)
    assert other.get("/api/auth/status").json["user"] == "guest"
    old = g.csrf
    r = post(g, "/api/users/password", {"current": PW, "new": NEW})
    assert r.json["ok"] and r.json["csrf"] == g.csrf != old
    assert g.get("/api/auth/status").json["user"] == "guest"
    assert other.get("/api/auth/status").json["user"] is None and other.get("/api/home").status_code == 401
    assert post(g, "/api/seen", {}).status_code != 403                      # the new token works
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM sessions WHERE username = 'guest'").fetchone()[0] == 1
        assert c.execute("SELECT COUNT(*) FROM devices WHERE username = 'guest'").fetchone()[0] == 1


def test_a_copied_session_ends_with_a_change_of_two_factor(client):
    g = _guest(client)
    a = _copy(g)
    _s, codes = _mfa(client, g)
    assert a.get("/api/auth/status").json["user"] is None and g.get("/api/auth/status").json["user"] == "guest"
    b = _copy(g)
    assert post(g, "/api/mfa/disable", {"password": PW, "code": codes[0]}).json["ok"]
    assert b.get("/api/auth/status").json["user"] is None and g.get("/api/auth/status").json["user"] == "guest"


def test_a_late_answer_never_brings_back_the_old_session(client):
    """The cookie is sent only when it changes: an answer on its way during the change would have put the old one back."""
    g = _guest(client)
    late = _copy(g)
    assert post(g, "/api/users/password", {"current": PW, "new": NEW}).json["ok"]
    r = late.get("/api/home")
    assert r.status_code == 401 and "reviewarr_sid" not in " ".join(r.headers.getlist("Set-Cookie"))
    assert "Set-Cookie" not in g.get("/api/home").headers


def test_signing_in_again_ends_the_session_of_before(client):
    g = _guest(client)
    before = _copy(g)
    login(g, "guest", PW)
    assert before.get("/api/auth/status").json["user"] is None
    assert len(g.get("/api/me/sessions").json["items"]) == 1


def test_a_clock_ahead_when_the_account_was_made_does_not_lock_it_out(client):
    _guest(client)
    with db() as c:
        c.execute("UPDATE users SET created = '2999-01-01T00:00:00+00:00' WHERE username = 'guest'")
        c.commit()
    g = new_client(client)
    login(g, "guest", PW)
    assert g.get("/api/auth/status").json["user"] == "guest"
    with db() as c:                                                         # another account of the same name
        c.execute("UPDATE users SET created = '2998-01-01T00:00:00+00:00' WHERE username = 'guest'")
        c.commit()
    assert g.get("/api/auth/status").json["user"] is None


# ---------------------------------------------------------------- the first admin
@pytest.mark.parametrize("host, head, free", [("192.168.1.20:8099", {}, True), ("8.8.8.8:8099", {}, False), ("[2001:4860:4860::8888]:8099", {}, False),
                                              ("192.168.1.20:8099", {"X-Forwarded-For": "203.0.113.9"}, False), ("localhost", {"X-Real-IP": "10.0.0.2"}, False)])
def test_the_window_without_a_code_is_only_for_the_home_network(host, head, free):
    with appmod.app.test_request_context("/", base_url="http://" + host, headers=head):
        assert auth.home_name() is free


# ---------------------------------------------------------------- waits
def test_a_temporary_password_ends_the_wait_of_the_account(client):
    _guest(client)
    for n in range(12):
        c = new_client(client)
        with appmod.app.test_request_context("/", environ_base={"REMOTE_ADDR": "203.0.113.%d" % n}):
            auth.failed("guest")
    c = new_client(client)
    assert post(c, "/api/auth/login", {"username": "guest", "password": PW}).status_code == 429
    r = post(client, "/api/users/set-password", {"username": "guest", "password": OWNER_PW})
    c = new_client(client)
    assert post(c, "/api/auth/login", {"username": "guest", "password": r.json["password"]}).json["ok"]


def test_the_log_says_who_tries_the_password_of_a_media_server(client, monkeypatch):
    from reviewarr import medialinks
    g = _guest(client)

    def wrong(*a):
        e = medialinks.LinkError("Wrong user name or password")
        e.wrong_password = True
        raise e
    monkeypatch.setattr(medialinks, "link_jellyfin", wrong)
    assert post(g, "/api/me/media/jellyfin", {"username": "somebody", "password": "typed-by-mistake"}).status_code == 400
    rows = [r for r in _log() if "Jellyfin link" in r[0]]
    assert len(rows) == 1 and rows[0][1] == "guest" and "for guest" in rows[0][0]


# ---------------------------------------------------------------- password and code
def test_new_recovery_codes_need_the_password_too(client):
    g = _guest(client)
    _s, codes = _mfa(client, g)
    r = post(g, "/api/mfa/recovery", {"password": "wrong", "code": codes[0]})
    assert r.status_code == 400 and "recovery" not in r.json
    assert len(post(g, "/api/mfa/recovery", {"password": PW, "code": codes[0]}).json["recovery"]) == len(codes)


def test_a_new_password_needs_the_code_when_two_factor_is_on(client):
    g = _guest(client)
    _s, codes = _mfa(client, g)
    r = post(g, "/api/users/password", {"current": PW, "new": NEW})
    assert r.status_code == 400 and r.json["code"] is True
    r = post(g, "/api/users/password", {"current": PW, "new": "short", "code": codes[0]})
    assert r.status_code == 400 and "code" not in r.json                    # refused before the code is used up
    assert post(g, "/api/users/password", {"current": PW, "new": NEW, "code": codes[0]}).json["ok"]
    for f in ("account.js", "signin.js"):
        assert re.search(r'users/password", \{[^}]*code:', _js(f)), f
    assert re.search(r'mfa/recovery", \{ password:', _js("account.js"))


@pytest.mark.parametrize("what", ["password", "enable", "disable", "recovery"])
def test_a_change_never_ends_after_the_session_was_closed(client, monkeypatch, what):
    """An admin gives a temporary password while the change is being worked out: the temporary one stays."""
    g = _guest(client)
    if what == "enable":
        s = post(g, "/api/mfa/setup", {"password": PW}).json["secret"]
        call = ("/api/mfa/enable", {"code": auth.totp_at(s, int(time.time() // 30))})
    elif what == "password":
        call = ("/api/users/password", {"current": PW, "new": NEW})
    else:
        _s, codes = _mfa(client, g)
        call = ("/api/mfa/" + what, {"password": PW, "code": codes[0]})
    real, done = auth._as_before if hasattr(auth, "_as_before") else None, []

    def meanwhile(me):
        if not done:
            done.append(1)
            auth._new_password("guest", "Temp-orary-1", 1, "2999-01-01T00:00:00+00:00")
            with db() as c:
                c.execute("DELETE FROM sessions WHERE username = 'guest'")
                c.execute("UPDATE users SET epoch = epoch + 1 WHERE username = 'guest'")
                c.commit()
        return real(me)
    monkeypatch.setattr(auth, "_as_before", meanwhile)
    before = auth.get_user("guest")
    r = post(g, *call)
    after = auth.get_user("guest")
    assert r.status_code == 401 and done
    assert auth.check_password_hash(after["pw"], "Temp-orary-1") and after["must_change"] == 1
    assert (after["mfa_enabled"], after["recovery"] if what != "disable" else None) == (before["mfa_enabled"], before["recovery"] if what != "disable" else None) \
        or what in ("disable", "recovery") and after["mfa_enabled"] == 1


@pytest.mark.parametrize("pw", ["Password1!", "P@ssw0rd2026!", "Welcome1!", "qwerty123!", "12345678!", "Admin!2024"])
def test_the_most_common_passwords_are_refused(pw):
    assert "easy to guess" in auth.password_problem(pw)
    assert auth.password_problem("Marta1!2345", "marta") and not auth.password_problem("Marta1!2345", "luca")
    assert not auth.password_problem(OWNER_PW) and not auth.password_problem(auth.temporary_password())


# ---------------------------------------------------------------- admins
def test_an_admin_with_a_temporary_password_is_not_the_one_who_stays(client):
    _guest(client)
    post(client, "/api/users/role", {"username": "guest", "role": "admin", "password": OWNER_PW})
    post(client, "/api/users/set-password", {"username": "guest", "password": OWNER_PW})
    assert auth.admin_count() == 1
    r = post(client, "/api/users/role", {"username": OWNER, "role": "user", "password": OWNER_PW})
    assert r.status_code == 400 and "At least one admin" in r.json["msg"]
    assert post(client, "/api/users/delete", {"username": OWNER, "password": OWNER_PW}).status_code == 400


def test_an_import_stops_when_its_admin_loses_the_role(client, monkeypatch):
    _guest(client, "second")
    post(client, "/api/users/role", {"username": "second", "role": "admin", "password": OWNER_PW})
    ids = ["11111111-2222-4333-8444-55555555555%d" % n for n in range(3)]
    real, made = invites.create, []

    def create(username, by):
        t = real(username, by)
        made.append(username)
        with db() as c:
            c.execute("UPDATE users SET role = 'user' WHERE username = 'second'")
            c.commit()
        return t
    monkeypatch.setattr(invites, "create", create)
    out = invites.import_people("second", [{"id": i, "username": "person%d" % n} for n, i in enumerate(ids)], False, "https://r.example.com")
    assert [r["ok"] for r in out] == [True, False, False] and made == ["person0"] and not auth.get_user("person1")
    assert real("guest" if auth.get_user("guest") else "person0", "second") == ""
    monkeypatch.setitem(srvpeople._kept, "second", {"at": time.time(), "rows": {"plex:1": {"id": "plex:1"}}})
    out = srvpeople.create("second", [{"username": "person9", "accounts": ["plex:1"], "link_to": ""}])
    assert out and not out[0]["ok"] and not auth.get_user("person9")


def test_refusals_inside_the_routes_leave_a_trace(client):
    g = _guest(client)
    assert post(g, "/api/users", {"username": "another", "password": PW}).status_code == 403
    assert any("Admin request refused for guest (POST /api/users)" in r[0] for r in _log())
    auth._refused.clear()
    assert post(g, "/api/requests/1/decline", {}).status_code == 403
    assert any("/api/requests/1/decline" in r[0] for r in _log())


# ---------------------------------------------------------------- who is gone
def test_nothing_is_written_for_who_is_gone(client):
    assert notify.add_notice("nobody-here", "news", "t", "b", "", "k:1", []) is False
    with db() as c:
        assert not c.execute("SELECT 1 FROM notices WHERE owner = 'nobody-here'").fetchone()
    _guest(client)
    assert notify.add_notice("guest", "news", "t", "b", "", "k:1", []) is True and notify.add_notice("guest", "news", "t", "b", "", "k:1", []) is False


def test_a_new_account_never_finds_what_was_written_late_under_its_name(client):
    with db() as c:
        c.execute("INSERT INTO notices (owner, at, kind, title, body, link, dkey, pending, app, read) VALUES ('guest','2026-01-01','news','old','','','old:1','[]',1,0)")
        c.execute("INSERT INTO requests (kind, ext_id, title, owner, at, app) VALUES ('movie', 77, 'Old', 'guest', '2026-01-01', 'radarr')")
        c.commit()
    change_prefs("guest", lambda p: p.update(mainServer="silo"))
    recap._teaser["guest"] = (time.time() + 600, (2026, None), {"year": 2026, "line": "of another"})
    _guest(client)
    with db() as c:
        assert not c.execute("SELECT 1 FROM notices WHERE dkey = 'old:1'").fetchone()
        assert not c.execute("SELECT 1 FROM requests WHERE owner = 'guest'").fetchone()
    assert get_prefs("guest").get("mainServer") != "silo" and "guest" not in recap._teaser


def test_a_request_is_never_made_for_who_was_deleted_meanwhile():
    import inspect
    assert "EXISTS (SELECT 1 FROM users WHERE username = ?)" in inspect.getsource(reqs.create)


def test_the_name_of_a_deleted_user_leaves_what_stays(client):
    _guest(client)
    update_section("paused", omdb={"at": "x", "by": "Guest"})
    update_section("filedelete", on=True, by="guest", at="x")
    with db() as c:
        c.execute("INSERT INTO care_history (ref, kind, ext_id, app, title, year, owners, at, why, by) VALUES ('r1','movie',1,'radarr','T','2020',?, '2026-01-01','', 'guest')",
                  (json.dumps(["guest", OWNER]),))
        c.execute("INSERT INTO requests (kind, ext_id, title, owner, at, app, decided_by) VALUES ('movie', 78, 'Other', ?, '2026-01-01', 'radarr', 'guest')", (OWNER,))
        c.execute("INSERT INTO notices (owner, at, kind, title, body, link, dkey, pending, app, read) VALUES (?,'2026-01-01','care','guest postponed T','','','care-post:r1','[]',1,0)", (OWNER,))
        c.commit()
    assert post(client, "/api/users/delete", {"username": "guest", "password": OWNER_PW}).json["ok"]
    with db() as c:
        assert c.execute("SELECT by, owners FROM care_history WHERE ref = 'r1'").fetchone() == (leavers.NOBODY, json.dumps([leavers.NOBODY, OWNER]))
        assert c.execute("SELECT decided_by FROM requests WHERE ext_id = 78").fetchone()[0] == leavers.NOBODY
        assert not c.execute("SELECT 1 FROM notices WHERE dkey = 'care-post:r1'").fetchone()
        for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT IN ('leavers', 'withdrawn')").fetchall():
            for row in c.execute("SELECT * FROM %s" % t):
                assert not any(isinstance(v, str) and re.search(r"\bguest\b", v, re.I) for v in row), t
    s = load_settings()
    assert s["paused"]["omdb"]["by"] == s["filedelete"]["by"] == leavers.NOBODY and s["filedelete"]["on"] is True
    update_section("paused", omdb=None)
    update_section("filedelete", on=False, by="", at="")


# ---------------------------------------------------------------- what is left on the device
def test_a_file_with_the_reviews_is_kept_nowhere(client):
    _save(client, "Words")
    for f in ("csv", "md"):
        assert client.get("/api/reviews/export?format=" + f).headers["Cache-Control"] == "no-store"


def test_signing_out_starts_the_page_again():
    app, signin = _js("app.js"), _js("signin.js")
    again = app[app.index("function startAgain("):app.index("async function refreshAuth(")]
    assert "sessionStorage.clear()" in again and "location.reload()" in again and "forgetDevice()" in again
    assert "tellTabs(); startAgain();" in app and "if (tabUser && !restart) { startAgain(msg); return; }" in signin


def test_every_page_drops_an_answer_that_comes_late():
    """Between the start of a page and its drawing there is always a check that it is still the one wanted."""
    ok = {"viewCalendar", "viewTools", "viewShared", "viewDiary", "viewSettings", "viewNews", "viewSupport", "viewDscMore"}   # no waiting before the drawing, or a check of their own
    seen = set()
    for name in os.listdir(os.path.join(ROOT, "src", "static")):
        if not name.endswith(".js"):
            continue
        for m in re.finditer(r"^async function (view[A-Z]\w*)\(.*?^\}", _js(name), re.S | re.M):
            seen.add(m[1])
            assert m[1] in ok or re.search(r"pageApi\(|still\(\)|pageGone\(\)|current !== ", m[0]), m[1]
    assert {"viewStats", "viewTitle", "viewHome", "viewSettings"} <= seen
