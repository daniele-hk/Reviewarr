"""0.6.8: theatre fallback trailers, Week lift, a tick per notice, the weekly digest opens the Week view, email channel,
headline bubbles fixed."""
import json
import os
import socket
import threading

from conftest import OWNER, ROOT, login, new_client, post
from reviewarr import feeds, library, netguard, notify, tmdb
from reviewarr.db import db

STATIC = os.path.join(ROOT, "src", "static")


def _read(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


def _guest(client, name="guest", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


# ---------------------------------------------------------------- trailers
def test_pick_trailer_keeps_alternatives():
    vids = [{"site": "YouTube", "type": "Trailer", "key": k, "iso_639_1": lang, "official": True, "published_at": "2026-0%d" % i}
            for i, (k, lang) in enumerate([("aaaaaaaaaaa", "en"), ("bbbbbbbbbbb", "it"), ("ccccccccccc", "en"), ("bad", "en"), ("ddddddddddd", "fr")], 1)]
    t = tmdb._pick_trailer(vids, "it")
    assert t["key"] == "bbbbbbbbbbb"   # the original language first
    assert t["alt"] and len(t["alt"]) <= 3 and "bbbbbbbbbbb" not in t["alt"] and "bad" not in t["alt"]


def test_title_link_carries_only_valid_alternatives():
    item = {"key": "x", "level": "movie", "imdb": "", "trailer": {"key": "aaaaaaaaaaa", "name": "T", "alt": ["bbbbbbbbbbb", "<script>", 5, "ccccccccccc"]}}
    link = next(lk for lk in library.links_of(item) if lk["id"] == "trailer")
    assert link["alt"] == ["bbbbbbbbbbb", "ccccccccccc"]


def test_theatre_falls_back_and_says_not_available():
    js = _read("trailer.js")
    assert "Trailer not available" in js and "cannot be played here" not in js
    assert "data-talt" in js and "data-talt" in _read("app.js") and "b.dataset.talt" in js
    assert "YT_ID.test(x)" in js   # every alternative id is checked before it reaches a player


# ---------------------------------------------------------------- Week lift
def test_week_cards_lift_with_reduced_motion():
    css = _read("app.css")
    assert ".wev:hover,.wev:hover .bd img{transform:none}" not in css
    assert "@media (prefers-reduced-motion:reduce){.wev .bd img{transition:none}.wev:hover .bd img{transform:none}}" in css


# ---------------------------------------------------------------- a tick per notice
def test_mark_one_notice_read_only_own(client):
    assert notify.add_notice(OWNER, "episode", "One", "", "#/home", "n1", [])
    assert notify.add_notice(OWNER, "episode", "Two", "", "#/home", "n2", [])
    items = client.get("/api/notices").json["items"]
    one = next(n for n in items if n["title"] == "One")
    g = _guest(client)
    assert post(g, "/api/notices/read", {"id": one["id"]}).json["ok"]   # someone else's id: nothing happens
    assert all(not n["read"] for n in client.get("/api/notices").json["items"])
    assert post(client, "/api/notices/read", {"id": one["id"]}).json["ok"]
    state = {n["title"]: n["read"] for n in client.get("/api/notices").json["items"]}
    assert state == {"One": True, "Two": False}
    assert "ntick" in _read("notices.js") and "ntick" not in _read("app.js")   # the bell lives in its own file (0.6.8)


def test_mark_read_needs_sign_in(anon):
    assert post(anon, "/api/notices/read", {"id": 1}).status_code == 401


# ---------------------------------------------------------------- weekly digest → Week view
def test_digest_opens_week_view():
    src = open(os.path.join(ROOT, "src", "reviewarr", "notify.py"), encoding="utf-8").read()
    assert '"Your week in Reviewarr", body, "#/calendar/week"' in src
    cal = _read("calendar.js")
    assert 'arg === "week"' in cal and 'setPref("calMode", "week")' in cal
    assert 'n.kind === "digest" && n.link === "#/calendar"' in _read("notices.js")   # the ones sent before 0.6.8 too


# ---------------------------------------------------------------- email
GOOD = {"server": "smtp.example.com", "security": "starttls", "user": "me@example.com", "password": "app-pass-123", "to": "you@example.com"}


def test_email_fields_checked():
    import pytest
    for bad, msg in ((dict(GOOD, to="you@example.com\r\nBcc: x@evil.com"), "address"), (dict(GOOD, to=""), "address"),
                     (dict(GOOD, server="smtp.example.com:25"), "server"), (dict(GOOD, server="http://x"), "server"),
                     (dict(GOOD, security="weird"), "security"), (dict(GOOD, port="99999"), "port"),
                     (dict(GOOD, user="", **{"from": "a@b.com"}), "user name"), (dict(GOOD, password="a\nb"), "look wrong")):
        with pytest.raises(notify.ChannelError, match=msg):
            notify.build_url("email", bad, True)
    with pytest.raises(notify.ChannelError, match="Only an admin"):
        notify.build_url("email", dict(GOOD, security="none", password=""), False)
    with pytest.raises(notify.ChannelError, match="never sent without encryption"):
        notify.build_url("email", dict(GOOD, security="none"), True)


def test_email_user_cannot_use_local_server():
    import pytest
    for host in ("localhost", "127.0.0.1", "192.168.1.10"):
        with pytest.raises(notify.ChannelError, match="only mail servers on the internet"):
            notify.build_url("email", dict(GOOD, server=host), False)
    url, hint = notify.build_url("email", dict(GOOD, server="localhost", security="none", password="", user="", **{"from": "r@example.com"}), True)
    assert url.startswith("rvmail://") and "localhost" in hint and "you@" not in hint


def test_email_channel_stored_encrypted_and_routes_guarded(client):
    anon = new_client(client)   # signed out
    assert post(anon, "/api/notify/channels", {"kind": "email", "fields": GOOD}).status_code == 401
    assert post(anon, "/api/notify/test", {"kind": "email", "fields": GOOD}).status_code == 401
    r = post(client, "/api/notify/channels", {"kind": "email", "name": "Mail", "fields": GOOD})
    assert r.json["ok"], r.json
    with db() as c:
        secret = c.execute("SELECT secret FROM channels WHERE owner = ?", (OWNER,)).fetchone()[0]
    assert "app-pass-123" not in secret and "you@example.com" not in secret
    assert "app-pass-123" not in json.dumps(client.get("/api/notify").json)
    g = _guest(client)
    r = post(g, "/api/notify/channels", {"kind": "email", "fields": dict(GOOD, server="127.0.0.1")})
    assert not r.json.get("ok") and "internet" in r.json["msg"]


class _FakeSMTP:
    """A tiny SMTP server on 127.0.0.1 that keeps what it receives."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.data = b""
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        conn, _ = self.sock.accept()
        f = conn.makefile("rb")
        conn.sendall(b"220 fake\r\n")
        while True:
            line = f.readline()
            if not line:
                break
            cmd = line[:4].upper()
            if cmd == b"EHLO":
                conn.sendall(b"250-fake\r\n250 8BITMIME\r\n")
            elif cmd == b"DATA":
                conn.sendall(b"354 go\r\n")
                while True:
                    ln = f.readline()
                    if ln in (b".\r\n", b""):
                        break
                    self.data += ln
                conn.sendall(b"250 ok\r\n")
            elif cmd == b"QUIT":
                conn.sendall(b"221 bye\r\n")
                break
            else:
                conn.sendall(b"250 ok\r\n")
        conn.close()


def test_email_sent_through_netguard(monkeypatch):
    srv = _FakeSMTP()
    calls = []
    real = netguard.connect
    monkeypatch.setattr(netguard, "connect", lambda h, p, t, allow=None: calls.append((h, p, allow)) or real(h, p, t, allow))
    url, _ = notify.build_url("email", {"server": "localhost", "port": str(srv.port), "security": "none", "from": "r@example.com", "to": "you@example.com"}, True)
    ok, msg = notify.send(url, "Line one\r\nBcc: evil@example.com", "Hello there", local_ok=True)
    assert ok, msg
    assert [c for c in calls if c[1] == srv.port] == [("localhost", srv.port, {("localhost", srv.port)})]   # other tests leave background threads
    text = srv.data.decode()
    assert "Subject: Line one Bcc: evil@example.com" in text and "\nBcc:" not in text and "Hello there" in text
    # the same channel for someone who is not an admin: never on the local network, never without encryption
    ok, msg = notify.send(url, "t", "b", local_ok=False)
    assert not ok and "Paused" in msg


def test_email_user_local_refused_at_send(monkeypatch):
    url = "rvmail://" + json.dumps({"host": "localhost", "port": 587, "sec": "starttls", "user": "", "password": "", "from": "a@example.com", "to": "b@example.com"})
    ok, msg = notify.send(url, "t", "b", local_ok=False)
    assert not ok and "only mail servers on the internet" in msg
    ok, msg = notify.send("rvmail://{broken", "t", "b", local_ok=True)
    assert not ok and "damaged" in msg


def test_email_in_guide_and_form():
    assert 'id="help-ch-email"' in _read("help.html")
    js = _read("channels.js")
    assert 'email: { name: "Email"' in js and 'v !== "none" || isAdmin()' in js


# ---------------------------------------------------------------- headline bubbles
def test_headline_bubble_class_defined_once():
    import re
    css = _read("app.css")
    assert all(len(re.findall(r"(?m)^\.%s\{" % c, css)) == 1 for c in ("hlc", "hltx")) and ".hbx{" not in css   # a leftover rule with the same name put source, time and title on one line
    assert not hasattr(feeds, "prepictures")   # pictures only when the feed has them (a tidier mosaic)


# ---------------------------------------------------------------- Trailer button on every title page, right after Plex
def test_add_trailer_goes_after_plex():
    links = [{"id": "imdb"}, {"id": "mal"}, {"id": "plex"}, {"id": "other"}]
    library.add_trailer(links, "aaaaaaaaaaa", ["bbbbbbbbbbb", "aaaaaaaaaaa", "<x>"])
    assert [lk["id"] for lk in links] == ["imdb", "mal", "plex", "trailer", "other"]
    assert links[3]["alt"] == ["bbbbbbbbbbb"]
    library.add_trailer(links, "ccccccccccc")   # never twice
    assert sum(lk["id"] == "trailer" for lk in links) == 1
    no_plex = [{"id": "imdb"}]
    library.add_trailer(no_plex, "javascript:")   # not a YouTube id: nothing
    assert no_plex == [{"id": "imdb"}]
    library.add_trailer(no_plex, "aaaaaaaaaaa")
    assert no_plex[-1]["id"] == "trailer"


def test_title_page_trailer_from_cache_only(client, monkeypatch):
    from reviewarr import trailers
    item = next(i for i in library.lib["items"].values() if i["level"] == "movie")
    seen = []

    def fake_attach(events, day="", region=""):
        seen.append((dict(events[0]), day))
        events[0]["trailer"], events[0]["trailer_alt"] = "aaaaaaaaaaa", ["bbbbbbbbbbb"]
        return 0
    monkeypatch.setattr(trailers, "attach", fake_attach)
    item_tmdb = item.get("tmdb")
    item["tmdb"] = item_tmdb or "603"
    try:
        j = client.get("/api/item?key=" + item["key"]).json
    finally:
        item["tmdb"] = item_tmdb
    assert seen and seen[0][1] == "title" and seen[0][0]["kind"] == "movie"
    t = [lk for lk in j["links"] if lk["id"] == "trailer"]
    assert t and t[0]["url"].endswith("aaaaaaaaaaa") and "trailer_pending" not in j
    # not in the cache yet: no button at all (it never pops in later), the lookup is only queued
    monkeypatch.setattr(trailers, "attach", lambda events, day="", region="": 1)
    j = client.get("/api/item?key=" + item["key"]).json
    assert not any(lk["id"] == "trailer" for lk in j["links"])
    assert "awaitTrailer" not in _read("app.js")


def test_warm_tick_queues_library_a_few_at_a_time(monkeypatch):
    from reviewarr import trailers
    monkeypatch.setattr(trailers.tmdb, "key", lambda: "k")
    monkeypatch.setattr(trailers, "_warm", {"at": 0.0, "pos": 0, "done_at": 0.0})
    calls = []
    monkeypatch.setattr(trailers, "attach", lambda events, day="", region="": calls.append(events[0]) or 0)
    trailers.warm_tick(now=1000.0)
    assert 0 < len(calls) <= len([i for i in library.lib["items"].values() if i["level"] in ("movie", "show", "season")])
    n = len(calls)
    trailers.warm_tick(now=1010.0)   # less than a minute later: nothing
    assert len(calls) == n
    for t in range(2000, 2000 + 60 * 200, 61):   # a whole round, then the rest of six hours
        trailers.warm_tick(now=float(t))
    assert trailers._warm["done_at"]
    n = len(calls)
    trailers.warm_tick(now=trailers._warm["done_at"] + 120)
    assert len(calls) == n
    assert trailers.event_for({"level": "movie", "tmdb": "x"}) is None and trailers.event_for({"level": "movie", "external": True, "tmdb": "1"}) is None
    sea = trailers.event_for({"level": "season", "season": 2}, {"level": "show", "tvdb": "123", "imdb": "tt1", "tmdb": "9", "anime": True})
    assert sea["season"] == 2 and sea["tvdb"] == "123" and sea["anime"] is True


def test_title_page_needs_sign_in(client):
    item = next(i for i in library.lib["items"].values() if i["level"] == "movie")
    assert new_client(client).get("/api/item?key=" + item["key"]).status_code == 401


# ---------------------------------------------------------------- guide and About you
def test_guide_jumps_below_the_search_bar():
    js = _read("help.js")
    assert 'page.querySelector(".hsearch")' in js and "bar.offsetHeight" in js


def test_about_you_cards_same_size():
    css = _read("app.css")
    # 0.9.9: one line each for the title and the text, so every card has the same height
    assert ".curc small{display:block;color:var(--mute);font-size:13px;line-height:1.45;white-space:nowrap" in css
    assert ".curc b{display:block;font-size:16px;line-height:1.3;margin:0 0 1px;white-space:nowrap" in css
