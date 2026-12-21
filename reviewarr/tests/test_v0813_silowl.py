"""0.8.13 Silo watchlist: the badge "★ On your Silo watchlist" on a title page, and the Silo watchlist as a
list in Discover › Requests › My lists, both with the user's own Silo link (its personal key, nothing to sign in)."""
import urllib.error

from conftest import login, new_client, post
from reviewarr import library, medialinks, reqlists, reqs, silo, silowl


def _guest(client, name="guest", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


def _link(who, key="sa_guestsilokey01", prof="prof1"):
    medialinks._store_link(who, "silo", key, "acct", "acct/" + prof, "Silo", False)


class FakeSilo:
    def __init__(self):
        self.calls, self.members, self.titles, self.refuse = [], {}, [], False

    def on_watchlist(self, key, profile, cid):
        self.calls.append(("member", key, profile, cid))
        if self.refuse:
            raise urllib.error.HTTPError("http://silo/x", 403, "Forbidden", {}, None)
        return self.members.get((key, cid), False)

    def watchlist_titles(self, key, profile, limit=2000):
        self.calls.append(("titles", key, profile))
        if self.refuse:
            raise urllib.error.HTTPError("http://silo/x", 403, "Forbidden", {}, None)
        return True, list(self.titles)


def _setup(monkeypatch):
    f = FakeSilo()
    monkeypatch.setattr(type(silo.SERVER), "configured", lambda self: True)
    for name in ("on_watchlist", "watchlist_titles"):
        monkeypatch.setattr(silo.SERVER, name, getattr(f, name))
    library.lib["items"]["101"]["si"] = "mv_dune2"
    silowl._cache.clear()
    return f


def test_the_badge_reads_the_users_own_watchlist(client, monkeypatch):
    f = _setup(monkeypatch)
    anon = new_client(client)
    assert anon.get("/api/silo/watchlist?key=101").status_code == 401
    assert client.get("/api/silo/watchlist?key=101").json == {"ok": True, "on": None}   # no Silo link: nothing asked
    assert client.get("/api/item?key=101").json["silo_wl"] is False and f.calls == []
    _link("owner", "sa_ownersilokey01")
    g = _guest(client)
    _link("guest", "sa_guestsilokey01", "prof2")
    f.members[("sa_guestsilokey01", "mv_dune2")] = True
    assert g.get("/api/item?key=101").json["silo_wl"] is True
    assert g.get("/api/silo/watchlist?key=101").json["on"] is True
    assert client.get("/api/silo/watchlist?key=101").json["on"] is False   # the owner's watchlist is another
    assert ("member", "sa_guestsilokey01", "prof2", "mv_dune2") in f.calls and ("member", "sa_ownersilokey01", "prof1", "mv_dune2") in f.calls
    n = len(f.calls)
    g.get("/api/silo/watchlist?key=101")
    assert len(f.calls) == n   # kept for two minutes
    assert g.get("/api/silo/watchlist?key=nope").status_code == 404


def test_a_refusal_shows_no_badge(client, monkeypatch):
    f = _setup(monkeypatch)
    _link("owner")
    f.refuse = True
    assert client.get("/api/silo/watchlist?key=101").json["on"] is None


def test_the_silo_watchlist_becomes_requests(client, monkeypatch):
    f = _setup(monkeypatch)
    g = _guest(client)
    monkeypatch.setattr(reqs, "perms", lambda who, admin=None: {"admin": False, "paused": False, "lists": True})
    made = []
    monkeypatch.setattr(reqs, "create", lambda who, item, note, p, source="": made.append((who, item["key"], source)) or {"id": len(made)})
    cancelled = []
    monkeypatch.setattr(reqs, "get", lambda rid: {"owner": "guest", "state": "pending"})
    monkeypatch.setattr(reqs, "votes", lambda rid: [])
    monkeypatch.setattr(reqs, "cancel", lambda who, rid: cancelled.append(rid))
    from reviewarr import routes
    monkeypatch.setattr(routes, "outside_item", lambda key: {"key": key, "title": key, "year": "2024"})
    try:
        reqlists.add("guest", "silo", "", None, "")
        raise AssertionError("needs a Silo link")
    except ValueError as e:
        assert "Link Silo" in str(e)
    _link("guest", "sa_guestsilokey01", "prof2")
    rid = reqlists.add("guest", "silo", "", None, "")
    try:
        reqlists.add("guest", "silo", "", None, "")
        raise AssertionError("one per user")
    except ValueError:
        pass
    f.titles = [("movie", 11), ("show", 22)]
    row = reqlists.get(rid, "guest")
    assert reqlists.public(row)["label"] == "Silo watchlist" and reqlists.public(row)["every"] == reqlists.EVERY_PLEX
    assert reqlists.run(row) == 0   # the first look only notes what is on it
    f.titles = [("movie", 33), ("movie", 11), ("show", 22)]
    assert reqlists.run(reqlists.get(rid, "guest")) == 1
    assert made == [("guest", "tmdb:movie:33", "Silo watchlist")] and ("titles", "sa_guestsilokey01", "prof2") in f.calls
    f.titles = [("movie", 11), ("show", 22)]   # taken off the watchlist: its waiting request goes
    reqlists.run(reqlists.get(rid, "guest"))
    assert cancelled == [1]
    f.refuse = True
    reqlists.run(reqlists.get(rid, "guest"))
    assert reqlists.get(rid, "guest")["last_error"] == reqlists.SILO_GONE
    r = g.get("/api/requests/lists").json
    assert r["kinds"]["silo"] == "Silo watchlist" and r["silo"] == {"linked": True}


def test_the_client_reads_only_tmdb_titles(monkeypatch):
    monkeypatch.setattr(type(silo.SERVER), "url", lambda self: "http://silo:8080")
    pages = [{"items": [{"media_type": "movie", "tmdb_id": 11}, {"media_type": "tv", "tmdb_id": 22}, {"media_type": "book", "tmdb_id": 5},
                        {"media_type": "movie", "tmdb_id": "x"}], "page": {"has_more": True, "next_cursor": "c2"}},
             {"items": [{"media_type": "movie", "tmdb_id": 11}], "page": {"has_more": False}}]
    sent = []
    monkeypatch.setattr(silo.SERVER, "request", lambda path, params=None, **kw: sent.append((path, params, kw.get("headers"))) or pages[len(sent) - 1])
    assert silo.SERVER.watchlist_titles("sa_key00000001", "prof1") == (True, [("movie", 11), ("show", 22)])
    assert sent[1][1] == [("limit", 200), ("cursor", "c2")] and sent[0][2] == {"X-Profile-Id": "prof1"}


def test_silo_with_its_requests_off_says_what_to_turn_on(client, monkeypatch):
    """0.8.19: Silo answers 409 (capability_disabled) for titles outside the library while its own requests are off."""
    from reviewarr import watchlists
    _setup(monkeypatch)
    g = _guest(client)
    monkeypatch.setattr(reqs, "perms", lambda who, admin=None: {"admin": False, "paused": False, "lists": True})
    _link("guest", "sa_guestsilokey01", "prof2")
    rid = reqlists.add("guest", "silo", "", None, "")
    off = urllib.error.HTTPError("http://silo/x", 409, "Conflict", {}, None)

    def refuse(key, profile, limit=2000):
        raise off
    monkeypatch.setattr(silo.SERVER, "watchlist_titles", refuse)
    assert reqlists.run(reqlists.get(rid, "guest")) == 0
    mine = next(x for x in g.get("/api/requests/lists").json["lists"] if x["id"] == rid)
    assert mine["error"] == silo.REQUESTS_OFF and "Allow requests" in mine["error"] and "409" not in mine["error"]
    assert reqlists.get(rid, "guest")["seen"] is None   # nothing noted: the first real look still only notes what is there
    assert watchlists._why("silo", off) == silo.REQUESTS_OFF   # adding a title from its page says the same
    assert "409" in watchlists._why("plex", off)
    assert new_client(client).get("/api/requests/lists").status_code == 401


def test_the_silo_test_names_the_missing_scope(client, monkeypatch):
    """0.8.19: a key without libraries:read works, but Test says what is missing; only admins may test."""
    monkeypatch.setattr(silo.SERVER, "server_info", lambda **k: {"name": "Silo", "version": "1.2", "id": "silo"})
    answer = {"code": 403}

    def libs(path, **k):
        assert path == "/user/libraries" and k["token"] == "sa_serverkey0001"
        if answer["code"]:
            raise urllib.error.HTTPError("http://silo/x", answer["code"], "no", {}, None)
        return {"items": []}
    monkeypatch.setattr(silo.SERVER, "request", libs)
    body = {"service": "silo", "values": {"silo_url": "http://silo:8090"}, "secrets": {"silo_key": "sa_serverkey0001"}}
    r = post(client, "/api/integrations/test", body).json
    assert r["ok"] and "libraries:read" in r["msg"] and "sa_serverkey0001" not in r["msg"]
    for code in (0, 500):   # every scope, or Silo busy: nothing to say
        answer["code"] = code
        assert post(client, "/api/integrations/test", body).json["msg"] == "Connected to Silo 1.2."
    assert post(_guest(client), "/api/integrations/test", body).status_code == 403
    assert post(new_client(client), "/api/integrations/test", body).status_code == 401
