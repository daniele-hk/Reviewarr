"""0.8.13 (hardening), plex.tv sign-in (PIN):
- it is finished only by the sign-in session that started it, and dies with it (Link Plex and Plex watchlist);
- the Plex account that owns the server is linked only to an admin of Reviewarr: plex.tv does not say who allowed a
  PIN, so a sign-in page passed on to the server owner gave the server's owner key to whoever started it."""
from contextlib import closing

import pytest

from conftest import login, new_client, post
from reviewarr import db as dbmod
from reviewarr import logs, medialinks, plex, plexwl
from test_v062 import _guest
from test_v073 import FRIEND_KEY, _plex_setup

PW = "Passw0rd!x"


def _security_log():
    with closing(logs._conn()) as c:
        return [r[0] for r in c.execute("SELECT msg FROM events WHERE cat = 'security'")]


def _again(client, name="guest"):
    """Another sign-in of the same user (another device, or after signing out)."""
    o = new_client(client)
    login(o, name, PW)
    return o


def _owned(monkeypatch):
    real = plex.server_access
    monkeypatch.setattr(plex, "server_access", lambda t, m: dict(real(t, m), owned=True))


def test_link_plex_is_finished_only_by_the_session_that_started_it(client, monkeypatch):
    _calls, state = _plex_setup(client, monkeypatch)
    g = _guest(client)
    assert post(g, "/api/me/media/plex/start").json["ok"]
    g2 = _again(client)
    state["allowed"] = True
    r = post(g2, "/api/me/media/plex/check")
    assert r.status_code == 400 and "another session" in r.json["msg"]
    assert not medialinks.links_of("guest") and medialinks.get_secret("link:plex:guest") == ""
    d = post(g, "/api/me/media/plex/check").json   # the session that started it still can
    assert d == {"ok": True, "waiting": False, "account": "marco"}
    assert medialinks.get_secret("link:plex:guest") == FRIEND_KEY


def test_link_plex_ends_with_its_session(client, monkeypatch):
    _calls, state = _plex_setup(client, monkeypatch)
    g = _guest(client)
    post(g, "/api/me/media/plex/start")
    assert post(g, "/api/auth/logout").json["ok"]
    g.csrf = g.get("/api/auth/status").json["csrf"]
    assert login(g, "guest", PW).json["ok"]   # same browser, new session
    state["allowed"] = True
    r = post(g, "/api/me/media/plex/check")
    assert r.status_code == 400 and "another session" in r.json["msg"] and not medialinks.links_of("guest")
    assert post(g, "/api/me/media/plex/start").json["ok"]   # starting again works
    assert post(g, "/api/me/media/plex/check").json["account"] == "marco"


def test_the_server_owners_plex_account_links_only_to_an_admin(client, monkeypatch):
    _calls, state = _plex_setup(client, monkeypatch)
    _owned(monkeypatch)
    g = _guest(client)
    with dbmod.db() as c:
        c.execute("UPDATE users SET tautulli_user = '99' WHERE username = 'guest'")
        c.commit()
    post(g, "/api/me/media/plex/start")
    state["allowed"] = True
    r = post(g, "/api/me/media/plex/check")
    assert r.status_code == 400 and "owns the Plex server" in r.json["msg"] and "Nothing was saved" in r.json["msg"]
    assert not medialinks.links_of("guest") and medialinks.get_secret("link:plex:guest") == ""
    with dbmod.db() as c:
        assert c.execute("SELECT tautulli_user FROM users WHERE username = 'guest'").fetchone()[0] == "99"
    assert any("Plex link refused" in m and "guest" in m for m in _security_log())
    assert post(g, "/api/me/media/plex/check").status_code == 400   # the PIN is spent
    # an admin links it as before
    medialinks._starts.clear()
    state["allowed"] = False
    post(client, "/api/me/media/plex/start")
    state["allowed"] = True
    d = post(client, "/api/me/media/plex/check").json
    assert d["ok"] and d["account"] == "marco"
    from conftest import OWNER
    assert [lk["owned"] for lk in medialinks.links_of(OWNER)] == [True]


@pytest.fixture
def plextv(monkeypatch):
    monkeypatch.setattr(plex, "configured", lambda: True)
    monkeypatch.setattr(plex, "pin_create", lambda: {"id": "123", "code": "abcd1234"})
    monkeypatch.setattr(plex, "auth_url", lambda code: "https://app.plex.tv/auth#?code=" + code)
    monkeypatch.setattr(plex, "pin_token", lambda pid, code: "TOKEN-abcdef123456")
    monkeypatch.setattr(plex, "tv_account", lambda token: {"id": "42", "name": "giulia_plex"})
    monkeypatch.setattr(plex, "watchlist_size", lambda token: 3)
    plexwl._pins.clear()
    plexwl._held.clear()
    medialinks._starts.clear()
    yield
    plexwl._pins.clear()
    plexwl._held.clear()
    medialinks._starts.clear()


def test_the_watchlist_sign_in_belongs_to_its_session(client, plextv):
    from test_v088 import _allow
    _allow(client)
    g = _guest(client)
    medialinks._store_link("guest", "plex", "server_key_123456", "giulia_plex", "42", "Plex", False)
    assert post(g, "/api/requests/plexwl/start", {"name": "My Plex"}).json["ok"]
    g2 = _again(client)
    assert g2.get("/api/requests/lists").json["plex"]["waiting"] == 0
    assert g.get("/api/requests/lists").json["plex"]["waiting"] > 0
    r = post(g2, "/api/requests/plexwl/check", {})
    assert r.status_code == 400 and "another session" in r.json["msg"] and plexwl.key_of("guest") == ""
    a = post(g, "/api/requests/plexwl/check", {}).json
    assert a["ok"] and a["waiting"] is False and isinstance(a["list"], int) and plexwl.key_of("guest") == "TOKEN-abcdef123456"


def test_a_key_allowed_in_another_session_is_not_taken(client):
    plexwl._held["guest"] = {"token": "TOKEN-abcdef123456", "account_id": "42", "account": "giulia_plex", "count": 1,
                             "until": 10 ** 12, "sid": "f" * 64}
    try:
        with pytest.raises(plexwl.WatchlistError):
            plexwl.take("guest")   # outside that session
        assert "guest" in plexwl._held   # left to the session that allowed it
    finally:
        plexwl._held.clear()
