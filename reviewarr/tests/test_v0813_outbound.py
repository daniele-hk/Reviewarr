"""0.8.13 (hardening): requests that wait for another site inside a web request are capped (netguard.lane), so slow
sites can never hold every worker thread; headline pictures have a short deadline and slow sites are skipped."""
import os

import pytest

from conftest import login, new_client, post
from reviewarr import auth, feeds, netguard
from reviewarr.db import db

# every route that waits for another site while the browser waits: (method, path, body)
OUTBOUND = [
    ("post", "/api/feeds/test", {"url": "https://feeds.example.com/rss"}),
    ("post", "/api/headlines/refresh", {}),
    ("get", "/api/headlines/read?id=" + "a" * 24, None),
    ("post", "/api/me/ai/models", {"provider": "openai"}),
    ("post", "/api/review-draft", {"key": "101"}),
    ("post", "/api/notify/test", {"kind": "ntfy", "fields": {}}),
]


@pytest.fixture(autouse=True)
def _empty_lane():
    netguard._lane.update(all=0, who={})
    yield
    netguard._lane.update(all=0, who={})


def _call(c, method, path, body):
    return post(c, path, body) if method == "post" else c.get(path)


def _user(client, name="guest"):
    post(client, "/api/users", {"username": name, "password": "Passw0rd!x", "role": "user"})
    u = new_client(client)
    login(u, name, "Passw0rd!x")
    return u


def test_lane_caps_per_user_and_in_total():
    held = [netguard.lane("bob") for _ in range(netguard.LANE_PER_USER)]
    for h in held:
        h.__enter__()
    with pytest.raises(netguard.Busy):
        netguard.lane("bob").__enter__()               # bob's own places are taken
    others = [netguard.lane("u%d" % i) for i in range(netguard.LANE_MAX - netguard.LANE_PER_USER)]
    for h in others:
        h.__enter__()
    with pytest.raises(netguard.Busy):
        netguard.lane("carol").__enter__()             # everybody's places are taken
    for h in held + others:
        h.__exit__(None, None, None)
    assert netguard._lane == {"all": 0, "who": {}}
    assert netguard.LANE_MAX < 12                      # always fewer than gunicorn's threads (Dockerfile: --threads 12)


def test_lane_is_given_back_when_the_request_fails():
    with pytest.raises(RuntimeError):
        with netguard.lane("bob"):
            raise RuntimeError("the site broke")
    assert netguard._lane == {"all": 0, "who": {}}


def test_every_waiting_route_answers_at_once_when_the_lane_is_full(client):
    u = _user(client)
    netguard._lane.update(all=netguard.LANE_MAX, who={})       # every place taken (by other users)
    for method, path, body in OUTBOUND:
        r = _call(u, method, path, body)
        assert r.status_code == 429 and r.json == {"ok": False, "msg": auth.BUSY_MSG}, path
        r = _call(client, method, path, body)                     # admins too: the threads are the same
        assert r.status_code == 429, path
    assert netguard._lane["all"] == netguard.LANE_MAX             # refused requests take no place


def test_one_user_full_does_not_stop_the_others(client):
    u = _user(client)
    netguard._lane.update(all=netguard.LANE_PER_USER, who={"guest": netguard.LANE_PER_USER})
    r = post(u, "/api/feeds/test", {"url": "file:///etc/passwd"})
    assert r.status_code == 429 and r.json["msg"] == auth.BUSY_MSG
    r = post(client, "/api/feeds/test", {"url": "file:///etc/passwd"})
    assert r.status_code == 200 and r.json["ok"] is False and r.json["msg"] != auth.BUSY_MSG   # checked as before
    assert netguard._lane == {"all": netguard.LANE_PER_USER, "who": {"guest": netguard.LANE_PER_USER}}   # its place given back


def test_signing_in_and_csrf_still_come_first(client):
    netguard._lane.update(all=netguard.LANE_MAX, who={})
    a = new_client(client)                                        # not signed in
    for method, path, body in OUTBOUND:
        assert _call(a, method, path, body).status_code == 401, path
    r = client.post("/api/feeds/test", json={"url": "https://x.example/"})   # no CSRF token
    assert r.status_code == 403


def _headline(guid, image="https://img.example.com/a.png"):
    feed = feeds.fid(feeds.DEFAULT_FEEDS[0]["url"])               # a built-in feed: on for everybody
    with db() as c:
        c.execute("INSERT OR REPLACE INTO feed_items (feed, guid, title, link, at, summary, seen, image) VALUES (?,?,?,?,?,?,?,?)",
                  (feed, guid, "A headline", "https://news.example.com/a", "2099-01-01T00:00:00+00:00", "", "", image))
        c.commit()
    return feed


def test_cached_pictures_need_no_place_new_ones_wait_for_one(client, monkeypatch):
    feed = _headline("c" * 24)
    d = feeds._img_dir()
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "%s-%s.png" % (feed, "c" * 24)), "wb").write(b"\x89PNG\r\n\x1a\ncached")
    feeds._img_failed.clear()
    netguard._lane.update(all=netguard.LANE_MAX, who={})
    r = client.get("/api/headlines/img?id=" + "c" * 24)
    assert r.status_code == 200 and r.data.endswith(b"cached")   # from the disk cache: served while the lane is full
    calls = []
    monkeypatch.setattr(feeds, "image_bytes", lambda g, f: calls.append(g) or (b"\x89PNG\r\n\x1a\nnew", "image/png"))
    _headline("d" * 24)
    r = client.get("/api/headlines/img?id=" + "d" * 24)
    assert r.status_code == 404 and r.headers["Cache-Control"] == "no-store" and calls == []   # not downloaded now
    netguard._lane.update(all=0, who={})
    r = client.get("/api/headlines/img?id=" + "d" * 24)
    assert r.status_code == 200 and calls == ["d" * 24] and netguard._lane["all"] == 0
    other = new_client(client)
    assert other.get("/api/headlines/img?id=" + "d" * 24).status_code == 401   # still only for signed-in users


def test_a_slow_picture_site_is_skipped_for_a_while(client, monkeypatch):
    feeds._img_failed.clear()
    feeds._img_slow.clear()
    calls = []

    def slow(g, f):
        calls.append(g)
        raise netguard.NetError("The answer is too slow")
    monkeypatch.setattr(feeds, "image_bytes", slow)
    monkeypatch.setattr(feeds, "IMG_SLOW", 0)                    # every failure counts as slow here
    feed = _headline("e" * 24, "https://slow.example.com/1.png")
    _headline("f" * 24, "https://SLOW.example.com/2.png")
    _headline("0" * 24, "https://fast.example.com/3.png")
    assert feeds.cached_image("e" * 24, feed) is None and "slow.example.com" in feeds._img_slow
    assert feeds.cached_image("f" * 24, feed) is None            # another headline, same site: not asked
    assert feeds.cached_image("0" * 24, feed) is None            # another site: asked
    assert calls == ["e" * 24, "0" * 24]
    feeds._img_slow["slow.example.com"] -= feeds.IMG_SLOW_FOR + 1   # after 30 minutes it is tried again
    feeds.cached_image("f" * 24, feed)
    assert calls[-1] == "f" * 24
    feeds._img_slow.clear()


def test_quick_failures_do_not_mark_a_site_slow(client, monkeypatch):
    feeds._img_failed.clear()
    feeds._img_slow.clear()
    monkeypatch.setattr(feeds, "image_bytes", lambda g, f: (_ for _ in ()).throw(netguard.NetError("404")))
    feed = _headline("1" * 24, "https://ok.example.com/missing.png")
    assert feeds.cached_image("1" * 24, feed) is None
    assert feeds._img_slow == {}                                 # one missing picture does not hide the site's others


def test_deadlines_of_headline_requests(client, monkeypatch):
    seen = []

    def fake(url, headers=None, timeout=20, allow_local=None, **kw):
        seen.append((url, kw.get("total")))
        raise netguard.NetError("no network in tests")
    monkeypatch.setattr(netguard, "open_url", fake)
    feed = _headline("2" * 24, "https://img.example.com/p.png")
    with pytest.raises(netguard.NetError):
        feeds.image_bytes("2" * 24, feed)
    feeds._read_cache.clear()
    feeds.read("2" * 24, feed)
    with pytest.raises(netguard.NetError):
        feeds.fetch("https://feeds.example.com/rss")
    assert seen == [("https://img.example.com/p.png", feeds.IMG_TOTAL), ("https://news.example.com/a", 30),
                    ("https://feeds.example.com/rss", 60)]
    assert feeds.IMG_TOTAL <= 20
