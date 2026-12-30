"""0.8.13: the scan's progress bar moves forward once across the media servers; an admin
chooses which media servers a scan reads (the others keep their last scan); Silo's "slow down" (429) is waited out
and a failure names its server; Link Jellyfin with a Quick Connect code."""
import json
import urllib.error
import urllib.parse

import pytest

from conftest import by_id, lkey, login, new_client, post
from reviewarr import jellyfin, library, medialinks, silo
from test_scan import Answer, fake_plex
from test_v071_jellyfin import fake_jellyfin
from test_v0813_silo import HEAT, fake_silo

QC_SECRET, QC_CODE = "S" * 32, "123456"
UID, TOKEN = "e5" * 16, "t" * 32


def _guest(client, name="guest", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


def fake_qc(monkeypatch, enabled=True):
    """Jellyfin with Quick Connect on top of the scan fake: QC["typed"] = True is the user typing the code."""
    fake_jellyfin(monkeypatch)
    base = jellyfin._urlopen
    state = {"typed": False, "calls": []}

    def answer(req, timeout, **kw):
        u = urllib.parse.urlsplit(req.full_url)
        q = dict(urllib.parse.parse_qsl(u.query))
        head = dict(req.header_items())
        state["calls"].append((req.get_method(), req.full_url, head))
        if u.path == "/QuickConnect/Initiate":
            if not enabled:
                raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)
            assert 'Token="' not in head.get("Authorization", "") and 'DeviceId="reviewarr-' in head["Authorization"]
            return Answer(json.dumps({"Secret": QC_SECRET, "Code": QC_CODE, "Authenticated": False}).encode())
        if u.path == "/QuickConnect/Connect":
            if q.get("secret") != QC_SECRET:
                raise urllib.error.HTTPError(req.full_url, 404, "Not found", {}, None)
            return Answer(json.dumps({"Secret": QC_SECRET, "Code": QC_CODE, "Authenticated": state["typed"]}).encode())
        if u.path == "/Users/AuthenticateWithQuickConnect":
            if json.loads(req.data).get("Secret") != QC_SECRET or not state["typed"]:
                raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)
            return Answer(json.dumps({"AccessToken": TOKEN, "User": {"Id": UID, "Name": "Anna", "Policy": {}}}).encode())
        if u.path.startswith("/Users/") and u.path.endswith("/Items"):
            return Answer(json.dumps({"Items": []}).encode())
        if u.path == "/Sessions/Logout":
            return Answer(b"")
        return base(req, timeout, **kw)
    monkeypatch.setattr(jellyfin, "_urlopen", answer)
    medialinks._starts.clear()
    medialinks._qc.clear()
    return state


# ------------------------------------------------------------------ one progress bar for every server
def test_the_bar_only_moves_forward_across_servers(client, monkeypatch):
    fake_plex(monkeypatch)
    fake_jellyfin(monkeypatch)
    fake_silo(monkeypatch)
    seen = []
    real = library._segment

    def spy(progress, step, name):
        sub = real(progress, step, name)

        def wrapped(msg, inc, total):
            sub(msg, inc, total)
            with library.lock:
                seen.append((library.scan_state["done"], library.scan_state["total"]))
        wrapped.count = sub.count
        return wrapped
    monkeypatch.setattr(library, "_segment", spy)
    library.lib["items"] = {}
    library.scan(include_episodes=True)
    assert library.scan_state["status"] == "done", library.scan_state
    fracs = [d / t for d, t in seen if t]
    assert fracs and all(b >= a for a, b in zip(fracs, fracs[1:])), "the bar went back"
    assert {t for _, t in seen} == {3 * library.SEG}   # three servers, one total from the start


# ------------------------------------------------------------------ which servers a scan reads
def test_a_server_left_out_keeps_its_last_scan(client, monkeypatch):
    fake_plex(monkeypatch)
    fake_silo(monkeypatch)
    library.lib["items"] = {}
    library.scan(include_episodes=True)
    assert lkey("si", HEAT) in library.lib["items"]
    assert post(client, "/api/settings/schedule", {"enabled": False, "mode": "24h", "servers": ["plex"]}).json["ok"]
    monkeypatch.setattr(silo, "_urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("Silo must not be read")))
    library.scan(include_episodes=True)
    assert library.scan_state["status"] == "done" and "Silo not read (its last scan kept)" in library.scan_state["msg"]
    items = library.lib["items"]
    assert lkey("si", HEAT) in items and by_id("px", "1").get("si")   # Silo's titles and ids are still there


def test_choosing_servers_is_for_admins_and_needs_one(client, monkeypatch):
    fake_plex(monkeypatch)
    fake_silo(monkeypatch)
    g = _guest(client)
    a = new_client(client)
    for c, code in ((a, 401), (g, 403)):
        assert post(c, "/api/settings/schedule", {"servers": ["plex"]}).status_code == code
    r = post(client, "/api/settings/schedule", {"mode": "24h", "servers": ["nothing", "../x"]})
    assert r.status_code == 400 and "at least one" in r.json["msg"]
    assert post(client, "/api/settings/schedule", {"mode": "24h", "servers": ["silo", "plex"]}).json["schedule"]["servers"] == ["plex", "silo"]
    assert library.scan_servers() == ["plex", "silo"]
    assert post(client, "/api/settings/schedule", {"mode": "24h", "servers": []}).json["ok"]   # [] = every server set up
    assert library.scan_servers() == ["plex", "silo"]


# ------------------------------------------------------------------ Silo's "slow down"
def test_silo_429_is_waited_out(client, monkeypatch):
    fake_plex(monkeypatch)
    fake_silo(monkeypatch)
    real, waits, hits = silo._urlopen, [], {"n": 0}

    def busy(req, timeout, **kw):
        if "/admin/catalog/items" in req.full_url and hits["n"] < 2:
            hits["n"] += 1
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {"Retry-After": "3"}, None)
        return real(req, timeout, **kw)
    monkeypatch.setattr(silo, "_urlopen", busy)
    monkeypatch.setattr(silo, "_sleep", waits.append)
    library.lib["items"] = {}
    library.scan(include_episodes=True)
    assert library.scan_state["status"] == "done" and waits == [3, 3]


def test_a_silo_that_keeps_refusing_names_itself(client, monkeypatch):
    from reviewarr import logs
    fake_plex(monkeypatch)
    fake_silo(monkeypatch)
    monkeypatch.setattr(silo, "_sleep", lambda s: None)
    monkeypatch.setattr(silo, "_urlopen", lambda req, timeout, **kw: (_ for _ in ()).throw(
        urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, None)))
    library.lib["items"] = {"keep": {"key": "keep"}}
    library.scan()
    msg = library.scan_state["msg"]
    assert library.scan_state["status"] == "error" and msg.startswith("Silo asked Reviewarr to slow down") and "rate limit" in msg
    assert library.lib["items"] == {"keep": {"key": "keep"}}
    events = json.dumps(logs.query("", "", "Scan failed", None, 20))
    assert "page 1 of /admin/catalog/items" in events or "/user/libraries" in events


def test_no_wait_while_a_browser_waits(client, monkeypatch):
    fake_silo(monkeypatch)
    waits = []
    monkeypatch.setattr(silo, "_sleep", waits.append)
    monkeypatch.setattr(silo, "_urlopen", lambda req, timeout, **kw: (_ for _ in ()).throw(
        urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {"Retry-After": "5"}, None)))
    with client.application.test_request_context():
        with pytest.raises(urllib.error.HTTPError):
            silo.SERVER.watched("11", "21")
    assert waits == []


# ------------------------------------------------------------------ Link Jellyfin with Quick Connect
def test_quick_connect_links_without_a_password(client, monkeypatch):
    state = fake_qc(monkeypatch)
    g = _guest(client)
    r = post(g, "/api/me/media/jellyfin/qc/start", {}).json
    assert r == {"ok": True, "code": QC_CODE, "url": ""}          # the secret never reaches the browser, nor the address
    assert post(g, "/api/me/media/jellyfin/qc/check", {}).json["waiting"]
    state["typed"] = True                                         # the user typed the code in Jellyfin
    r = post(g, "/api/me/media/jellyfin/qc/check", {}).json
    assert r == {"ok": True, "waiting": False, "account": "Anna"}
    assert medialinks.get_secret("link:jellyfin:guest") == TOKEN and medialinks.links_of("guest")[0]["account_id"] == UID
    assert post(g, "/api/me/media/jellyfin/qc/check", {}).status_code == 400   # one code, one link


def test_quick_connect_who_may_call_and_sessions(client, monkeypatch):
    state = fake_qc(monkeypatch)
    o = new_client(client)
    for path in ("start", "check", "cancel"):
        assert post(o, "/api/me/media/jellyfin/qc/" + path, {}).status_code == 401
    g = _guest(client)
    post(g, "/api/me/media/jellyfin/qc/start", {})
    g2 = new_client(client)
    login(g2, "guest", "Passw0rd!x")
    state["typed"] = True
    r = post(g2, "/api/me/media/jellyfin/qc/check", {})
    assert r.status_code == 400 and "another session" in r.json["msg"]
    h = _guest(client, "other")
    assert post(h, "/api/me/media/jellyfin/qc/check", {}).status_code == 400   # nothing started for this user
    assert post(g, "/api/me/media/jellyfin/qc/check", {}).json["account"] == "Anna"
    medialinks._starts.clear()
    post(h, "/api/me/media/jellyfin/qc/start", {})
    r = post(h, "/api/me/media/jellyfin/qc/check", {})   # the same Jellyfin account for someone else
    assert r.status_code == 400 and "another user" in r.json["msg"]


def test_quick_connect_off_offers_the_password(client, monkeypatch):
    fake_qc(monkeypatch, enabled=False)
    g = _guest(client)
    r = post(g, "/api/me/media/jellyfin/qc/start", {})
    assert r.status_code == 400 and r.json["password"] is True and "username and password" in r.json["msg"]


def test_quick_connect_starts_are_limited_and_cancel_forgets(client, monkeypatch):
    fake_qc(monkeypatch)
    g = _guest(client)
    post(g, "/api/me/media/jellyfin/qc/start", {})
    assert post(g, "/api/me/media/jellyfin/qc/cancel", {}).json["ok"] and "guest" not in medialinks._qc
    for _ in range(4):
        assert post(g, "/api/me/media/jellyfin/qc/start", {}).json["ok"]
    r = post(g, "/api/me/media/jellyfin/qc/start", {})
    assert r.status_code == 400 and "Too many" in r.json["msg"]


def test_the_admin_gets_jellyfins_page_with_the_code_filled_in(client, monkeypatch):
    fake_qc(monkeypatch)
    r = post(client, "/api/me/media/jellyfin/qc/start", {}).json
    assert r["url"] == "http://192.168.1.6:8096/web/#/quickconnect?code=" + QC_CODE


# ------------------------------------------------------------------ 0.8.13 follow-ups
def test_a_server_left_out_without_a_copy_is_read_anyway(client, monkeypatch):
    import shutil
    shutil.rmtree(library.SERVER_CACHE, ignore_errors=True)   # no server read yet on this installation
    fake_plex(monkeypatch)
    fake_silo(monkeypatch)
    assert post(client, "/api/settings/schedule", {"mode": "24h", "servers": ["silo"]}).json["ok"]
    library.lib["items"] = {}
    library.scan(include_episodes=True)   # Plex was never read: it is read now, its titles are not lost
    items = library.lib["items"]
    assert library.scan_state["status"] == "done" and lkey("px", "1") in items and by_id("px", "1")["source"] == "plex" and by_id("px", "1").get("si")
    assert "Plex not read" not in library.scan_state["msg"]
    monkeypatch.setattr("reviewarr.plex.scan_items", lambda *a, **k: (_ for _ in ()).throw(AssertionError("Plex has its copy now")))
    library.scan(include_episodes=True)
    assert library.scan_state["status"] == "done" and "Plex not read (its last scan kept)" in library.scan_state["msg"]
    assert lkey("px", "1") in library.lib["items"]


def test_watched_marks_count_from_every_link(client, monkeypatch):
    from reviewarr import db as dbmod
    fake_plex(monkeypatch)
    fake_silo(monkeypatch)
    library.lib["items"] = {}
    library.scan(include_episodes=True)
    _guest(client)
    with dbmod.db() as c:
        c.execute("INSERT INTO media_links (owner, server, account, account_id, server_name, owned, linked) VALUES "
                  "('guest', 'plex', 'p', '9', 'Plex', 0, 'x'), ('guest', 'silo', 's', '11/21', 'Silo', 0, 'x')")
        c.execute("INSERT INTO media_watched (owner, server, ext, watched, watched_at, unplayed) VALUES "
                  "('guest', 'silo', ?, 1, '2026-11-02T10:00:00+00:00', -1)", (HEAT,))
        c.execute("INSERT INTO media_watched (owner, server, ext, watched, watched_at, unplayed) VALUES "
                  "('guest', 'plex', '1', 1, '2026-11-01T10:00:00+00:00', -1)")
        c.commit()
    medialinks._cache.clear()
    ov = medialinks.overlay("guest", library.lib["items"])
    assert ov[lkey("si", HEAT)][0] and ov[lkey("px", "1")][0]   # watched on Silo, watched on Plex: both count, whatever the Main library
    from reviewarr import settings as _s   # 0.8.13: the link shown first follows the library's primary server
    sv = _s.load_settings()
    sv["schedule"]["primary"] = "silo"
    _s.save_settings(sv)
    medialinks._cache.clear()
    assert medialinks.main_of("guest") == "silo"
    assert medialinks.overlay("guest", library.lib["items"])[lkey("px", "1")][0]


def test_this_month_compares_the_same_days(client, monkeypatch):
    from datetime import date, datetime, timedelta
    from reviewarr import stats
    today = date.today()
    first_prev = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
    late = datetime(first_prev.year, first_prev.month, 28, 20).astimezone()
    early = datetime(first_prev.year, first_prev.month, 1, 20).astimezone()
    plays = [{"dt": early, "kind": "movie", "top": "a", "ep": "a", "secs": 3600, "label": "A"},
             {"dt": late, "kind": "movie", "top": "b", "ep": "b", "secs": 3600, "label": "B"}]
    monkeypatch.setattr(stats, "collect_plays", lambda uid="", since=0: (plays, "tautulli"))
    m = stats.month_summary("admin")
    assert m["upto"] == today.day
    assert m["prev"]["titles"] == (2 if today.day >= 28 else 1)   # the 28th counts only once this month reaches it


def test_quick_connect_answers_at_once_and_reads_the_marks_in_the_background(client, monkeypatch):
    """After Authorize in Jellyfin the page kept waiting (the first read of a big library ran
    inside the check)."""
    import threading
    state = fake_qc(monkeypatch)
    g = _guest(client)
    post(g, "/api/me/media/jellyfin/qc/start", {})
    gate, started = threading.Event(), threading.Event()

    def slow(owner, server, force=False):
        started.set()
        gate.wait(5)
        return True, ""
    monkeypatch.setattr(medialinks, "read", slow)
    monkeypatch.setattr(medialinks, "BACKGROUND_READ", True)
    state["typed"] = True
    r = post(g, "/api/me/media/jellyfin/qc/check", {}).json
    assert r["ok"] and r["account"] == "Anna" and not gate.is_set()   # answered while the read still runs
    assert started.wait(5)
    gate.set()


def test_the_page_checks_again_when_you_come_back_to_it():
    import os
    js = open(os.path.join(os.path.dirname(__file__), "..", "src", "static", "media.js"), encoding="utf-8").read()
    assert 'addEventListener("visibilitychange", wake)' in js and 'removeEventListener("visibilitychange", wake)' in js
