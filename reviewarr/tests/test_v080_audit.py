"""0.8.0 full security audit: one test per fixed finding (each fails on the code before the fix)."""
from reviewarr.logs import query


def _csrf_events():
    return sum(1 for e in query("security") if "CSRF" in e["msg"])


# ---------------------------------------------------------------- A-N1: anonymous floods of the security log
def test_csrf_refusals_from_one_ipv6_64_are_logged_once(anon):
    before = _csrf_events()
    for n in range(30):
        anon.post("/api/me/prefs", json={}, headers={"X-CSRF-Token": "wrong"},
                  environ_base={"REMOTE_ADDR": "2001:db8:1:2::%x" % (n + 1)})
    assert _csrf_events() - before == 1


def test_csrf_refusals_have_a_budget_for_every_address_together(anon):
    before = _csrf_events()
    for n in range(60):
        anon.post("/api/me/prefs", json={}, headers={"X-CSRF-Token": "wrong"},
                  environ_base={"REMOTE_ADDR": "203.0.113.%d" % (n + 1)})
    assert 1 <= _csrf_events() - before <= 20


# ---------------------------------------------------------------- A-N3: Jellyfin link tries never slow down the sign-in
def test_wrong_jellyfin_link_passwords_do_not_slow_down_the_sign_in(client):
    from reviewarr import auth
    from conftest import OWNER, OWNER_PW, login, new_client
    with client.application.test_request_context("/", environ_base={"REMOTE_ADDR": "127.0.0.1"}):
        for _ in range(auth.ADDR_MAX + 2):
            auth.failed("jellyfin-link:%s" % OWNER, "Jellyfin link")
    other = new_client(client)   # an unknown device behind the same address
    assert login(other, "nobody-%d" % 1, "wrong-password").status_code == 401
    assert login(other, OWNER, OWNER_PW).status_code == 200


# ---------------------------------------------------------------- A-N4: the last admin, checked in one statement
def _guest(client):
    from conftest import post
    assert post(client, "/api/users", {"username": "guest", "password": "Passw0rd!x"}).json["ok"]


def test_the_last_admin_stays_even_when_the_count_was_read_stale(client, monkeypatch):
    from reviewarr import auth
    from conftest import OWNER, OWNER_PW, post
    _guest(client)
    monkeypatch.setattr(auth, "admin_count", lambda: 2)   # what a parallel request may have read a moment before
    r = post(client, "/api/users/role", {"username": OWNER, "role": "user", "password": OWNER_PW})
    assert r.status_code == 400 and auth.get_user(OWNER)["role"] == "admin"
    r = post(client, "/api/users/delete", {"username": OWNER, "password": OWNER_PW})
    assert r.status_code == 400 and auth.get_user(OWNER)


def test_demoting_and_deleting_still_work(client):
    from reviewarr import auth
    from conftest import OWNER_PW, post
    _guest(client)
    assert post(client, "/api/users/role", {"username": "guest", "role": "admin", "password": OWNER_PW}).json["ok"]
    assert post(client, "/api/users/role", {"username": "guest", "role": "user", "password": OWNER_PW}).json["ok"]
    assert post(client, "/api/users/delete", {"username": "guest", "password": OWNER_PW}).json["ok"]
    assert not auth.get_user("guest")


# ---------------------------------------------------------------- C8-1: the body of a redirect is never read
def test_a_redirect_closes_its_answer_before_following():
    import urllib.request
    from reviewarr import netguard
    red = next(h for h in netguard._opener(None).handlers if isinstance(h, urllib.request.HTTPRedirectHandler))

    class Endless:
        closed = False

        def read(self, n=-1):
            assert self.closed, "the 3xx body was read"
            return b""

        def close(self):
            self.closed = True
    fp = Endless()
    red.redirect_request(urllib.request.Request("https://feeds.example/rss"), fp, 302, "Found", {}, "https://feeds.example/new")
    assert fp.closed


# ---------------------------------------------------------------- C8-2: an AI error body is read with a limit
def test_an_ai_error_body_is_read_with_a_limit(monkeypatch):
    import urllib.error
    from reviewarr import ai

    class Huge:
        asked = []

        def read(self, n=-1):
            self.asked.append(n)
            return b'{"error": {"message": "quota"}}'

        def close(self):
            pass
    monkeypatch.setattr(ai, "_creds", lambda choice, owner: ("compatible", "k", "m", "https://ai.example/v1", frozenset()))

    def boom(*a, **k):
        raise urllib.error.HTTPError("https://ai.example/v1/chat/completions", 429, "Too Many", {}, Huge())
    monkeypatch.setattr(ai, "_post", boom)
    import pytest
    with pytest.raises(RuntimeError):
        ai.draft_via_api("own:compatible", "notes", "owner")
    assert Huge.asked and all(0 < n <= 1024 * 1024 for n in Huge.asked), Huge.asked


# ---------------------------------------------------------------- C8-4: IPv6 prefixes that are not public
def test_more_ipv6_prefixes_are_not_public():
    import ipaddress
    from reviewarr import netguard
    for a in ("::ffff:0:a00:1", "::ffff:0:7f00:1", "fec0::1", "5f00::1"):
        assert not netguard.is_public(ipaddress.ip_address(a)), a
    assert netguard.is_public(ipaddress.ip_address("2606:4700:4700::1111"))


# ---------------------------------------------------------------- C8-5: one integration never redirects to another
def test_a_request_to_one_integration_may_only_stay_there(monkeypatch):
    from reviewarr import netguard, util
    seen = {}
    monkeypatch.setattr(util, "integration_origins", lambda: frozenset({("radarr.lan", 7878), ("plex.lan", 32400)}))
    monkeypatch.setattr(netguard, "open_url", lambda req, **kw: seen.update(kw))
    util.urlopen("http://radarr.lan:7878/api/v3/movie", timeout=5)
    assert seen["allow_local"] == {("radarr.lan", 7878)}
    util.urlopen("https://api.themoviedb.org/3/x", timeout=5)
    assert seen["allow_local"] is None


# ---------------------------------------------------------------- B1: the queue never writes into the shared library
def test_the_queue_does_not_write_watch_dates_into_the_shared_items(client):
    from reviewarr import library
    r = client.get("/api/queue")
    assert r.status_code == 200 and r.json["items"]
    assert not any("_w" in i for i in library.lib["items"].values())


# ---------------------------------------------------------------- B2: unlinking Plex also ends its Tautulli history
def test_unlinking_plex_forgets_the_tautulli_user(client):
    from reviewarr import auth, medialinks
    from reviewarr.db import db
    from conftest import post
    assert post(client, "/api/users", {"username": "guest", "password": "Passw0rd!x"}).json["ok"]
    medialinks._store_link("guest", "plex", "tok-test", "anna", "4242", "Plex", False)
    with db() as c:
        c.execute("UPDATE users SET tautulli_user = '4242' WHERE username = 'guest'")
        c.commit()
    assert medialinks.unlink("guest", "plex")
    assert not auth.get_user("guest")["tautulli_user"]


def test_unlinking_plex_keeps_a_tautulli_user_chosen_by_hand(client):
    from reviewarr import auth, medialinks
    from reviewarr.db import db
    from conftest import post
    assert post(client, "/api/users", {"username": "guest", "password": "Passw0rd!x"}).json["ok"]
    medialinks._store_link("guest", "plex", "tok-test", "anna", "4242", "Plex", False)
    with db() as c:
        c.execute("UPDATE users SET tautulli_user = '77' WHERE username = 'guest'")
        c.commit()
    assert medialinks.unlink("guest", "plex")
    assert auth.get_user("guest")["tautulli_user"] == "77"


# ---------------------------------------------------------------- B5 / A-I2: a waiting plex.tv sign-in dies with the user
def test_deleting_a_user_drops_their_waiting_plex_sign_in(client):
    import time
    from reviewarr import medialinks
    from conftest import OWNER_PW, post
    assert post(client, "/api/users", {"username": "guest", "password": "Passw0rd!x"}).json["ok"]
    medialinks._pins["guest"] = {"id": 1, "code": "x", "until": time.time() + 600}
    assert post(client, "/api/users/delete", {"username": "guest", "password": OWNER_PW}).json["ok"]
    assert "guest" not in medialinks._pins


# ---------------------------------------------------------------- D080-1: parsing a pasted answer takes linear time
def test_parsing_a_draft_full_of_blank_lines_is_fast(client):
    import time
    from conftest import post
    from reviewarr import ai
    t = time.time()
    ai.parse_draft(" \n" * 1500 + "x")
    r = post(client, "/api/parse-draft", {"text": " \n" * 60000})
    assert r.status_code == 200 and time.time() - t < 2
    assert ai.parse_draft("TITLE: **A fine film**\nREVIEW:\nGood.") == ("A fine film", "Good.")
    assert post(client, "/api/parse-draft", {"text": ["not", "text"]}).status_code == 200


# ---------------------------------------------------------------- D080-2: an AI answer is read with a small limit
def test_an_ai_answer_is_read_with_a_small_limit(monkeypatch):
    from reviewarr import ai
    seen = {}

    def fake(req, **kw):
        seen.update(kw)
        raise ValueError("stop")
    monkeypatch.setattr(ai, "_urlopen", fake)
    try:
        ai._post("https://ai.example/v1/chat/completions", {}, {})
    except ValueError:
        pass
    assert 0 < seen["max_bytes"] <= 4 * 1024 * 1024


# ---------------------------------------------------------------- E-1: String.replace never gets data as a string
def test_replace_with_page_data_uses_a_function():
    r"""`$\``, `$'` and `$&` in a replacement STRING are expanded by String.replace even after esc(): a template
    literal or a concatenation as the replacement must be a function (`() => ...`)."""
    import os
    import re
    static = os.path.join(os.path.dirname(__file__), "..", "src", "static")
    bad = []
    for name in sorted(os.listdir(static)):
        if not name.endswith(".js"):
            continue
        src = open(os.path.join(static, name), encoding="utf-8").read()
        for m in re.finditer(r"\.replace(?:All)?\(", src):
            i, depth, q, arg = m.end(), 1, None, 0
            start2 = None
            while i < len(src) and depth:
                ch = src[i]
                if q:
                    if ch == "\\":
                        i += 1
                    elif ch == q:
                        q = None
                elif ch in "'\"`":
                    q = ch
                elif ch in "([{":
                    depth += 1
                elif ch in ")]}":
                    depth -= 1
                elif ch == "," and depth == 1:
                    arg += 1
                    if arg == 1:
                        start2 = i + 1
                i += 1
            if start2 is None:
                continue
            second = src[start2:i - 1].strip()
            if second.startswith(("()", "function", "(m", "(_", "m =>", "_ =>", "c =>", "x =>", "s =>")) or "=>" in second.split("`")[0]:
                continue
            if "${" in second or re.search(r"[\"'`]\s*\+|\+\s*[\"'`]", second):
                bad.append("%s: %s" % (name, src[m.start():m.start() + 120].replace("\n", " ")))
    assert not bad, bad


# ---------------------------------------------------------------- D080-3: two backups at once never share a file
def test_backups_started_together_get_their_own_files(client, monkeypatch):
    import datetime
    import os
    import threading
    import time
    from reviewarr import backups
    fixed = datetime.datetime(2026, 11, 25, 10, 0, 0)
    monkeypatch.setattr(backups, "local_now", lambda: fixed)
    real_exists = os.path.exists

    def slow_exists(p):
        time.sleep(0.05)   # widens the moment between choosing the name and writing the file
        return real_exists(p)
    monkeypatch.setattr(backups.os.path, "exists", slow_exists)
    names = []
    ts = [threading.Thread(target=lambda: names.append(backups.make_backup("manual"))) for _ in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(set(names)) == 3, names


# ---------------------------------------------------------------- B4: the monthly limit holds for drafts started at once
def test_drafts_started_together_never_pass_the_monthly_limit(client, monkeypatch):
    import threading
    import time
    from conftest import post
    from reviewarr import ai, secretbox
    from reviewarr.settings import update_section
    from test_v071_jellyfin import _guest

    def slow(url, payload, headers, timeout=240, own=None):
        time.sleep(0.3)
        return {"stop_reason": "end_turn", "content": [{"type": "text", "text": "TITLE: T\nREVIEW:\nB."}]}
    monkeypatch.setattr(ai, "_post", slow)
    secretbox.set_secret("anthropic_key", "sk-test-admin-shared-0003")
    update_section("ai_api", share=True, month_limit=1)
    bruno = _guest(client, "bruno")
    oks = []
    ts = [threading.Thread(target=lambda: oks.append(post(bruno, "/api/review-draft", {"key": "101"}).status_code))
          for _ in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(oks) == [200, 429, 429], oks


def test_a_draft_that_failed_does_not_count(client, monkeypatch):
    from conftest import post
    from reviewarr import ai, secretbox
    from reviewarr.settings import update_section
    from test_v071_jellyfin import _guest

    def down(*a, **k):
        raise OSError("unreachable")
    monkeypatch.setattr(ai, "_post", down)
    secretbox.set_secret("anthropic_key", "sk-test-admin-shared-0003")
    update_section("ai_api", share=True, month_limit=1)
    bruno = _guest(client, "bruno")
    for _ in range(2):
        assert post(bruno, "/api/review-draft", {"key": "101"}).status_code == 502
    assert bruno.get("/api/me/assistant").json["shared_left"] == [0, 1]


# ---------------------------------------------------------------- A-N2: wrongly typed JSON fields never give a 500
def test_wrongly_typed_fields_never_give_a_server_error(client, monkeypatch):
    import glob
    import os
    import re
    from reviewarr import netguard
    from conftest import OWNER, OWNER_PW, login, new_client

    def no_network(*a, **k):
        raise netguard.NetError("no network in tests")
    monkeypatch.setattr(netguard, "open_url", no_network)
    src = os.path.join(os.path.dirname(__file__), "..", "src", "reviewarr")
    keys = {"username", "password", "code", "current", "new"}
    for f in glob.glob(os.path.join(src, "*.py")):
        keys |= set(re.findall(r'\bb(?:ody\(\))?\.get\("([a-z_0-9]+)"', open(f, encoding="utf-8").read()))
    skip = {"/api/auth/logout", "/api/backups/import"}
    rules = [r.rule for r in client.application.url_map.iter_rules()
             if r.rule.startswith("/api/") and "POST" in r.methods and r.rule not in skip]
    c, bad = client, []
    import app as appmod
    for name, val in (("list", [1]), ("object", {"a": 1}), ("int", 5), ("float", 1e308), ("huge", 10 ** 30), ("bool", True)):
        appmod._hits.clear()   # every round reaches the routes: the flood limit (1500 a minute) would answer 429 instead (0.8.8)
        for rule in rules:
            path = re.sub(r"<[^>]+>", "1", rule)
            r = c.post(path, json={k: val for k in keys}, headers={"X-CSRF-Token": c.csrf})
            if r.status_code == 500:
                bad.append("%s %s" % (rule, name))
            if not c.get("/api/auth/status").json.get("user"):
                c = new_client(client)
                login(c, OWNER, OWNER_PW)
    assert not bad, bad


# ---------------------------------------------------------------- B3: the last-plays cache never mixes two users
def test_last_plays_of_two_users_never_mix(client, monkeypatch):
    from contextlib import closing
    from reviewarr import tautulli
    with closing(tautulli.hdb()) as c:
        c.execute("DELETE FROM plays")
        c.executemany("INSERT INTO plays (user_id, media_type, rating_key, grand_key, started, watched) VALUES (?,?,?,?,?,1)",
                      [("1", "movie", "101", "", 1000), ("2", "movie", "101", "", 2000)])
        c.commit()
    monkeypatch.setattr(tautulli, "plays_count", lambda: 2)
    assert tautulli.last_plays("1") == {"101": 1000}   # warm: the cache holds user 1

    class Interleaved(dict):
        """Another user's request runs between this request's first and second look at the cache."""
        reads = 0

        def __getitem__(self, k):
            Interleaved.reads += 1
            if Interleaved.reads == 2:
                tautulli.last_plays("2")
            return dict.__getitem__(self, k)
    monkeypatch.setattr(tautulli, "_lp_cache", Interleaved(tautulli._lp_cache))
    assert tautulli.last_plays("1") == {"101": 1000}


# ---------------------------------------------------------------- C8-3: the deadline covers the headers too
def test_a_server_dripping_its_headers_is_cut_at_the_deadline():
    import socket
    import threading
    import time
    from reviewarr import netguard
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    stop = threading.Event()

    def drip():
        conn, _ = srv.accept()
        conn.recv(4096)
        conn.sendall(b"HTTP/1.1 200 OK\r\n")
        try:
            while not stop.is_set():
                conn.sendall(b"X-A: b\r\n")   # headers that never end, each line well within the read timeout
                time.sleep(0.05)
        except OSError:
            pass
        conn.close()
    threading.Thread(target=drip, daemon=True).start()
    out = {}

    def call():
        try:
            netguard.open_url("http://127.0.0.1:%d/" % port, timeout=5, allow_local={("127.0.0.1", port)}, total=1)
            out["r"] = "answered"
        except Exception as e:  # noqa: BLE001
            out["r"] = e
    t = threading.Thread(target=call, daemon=True)
    t0 = time.monotonic()
    t.start()
    t.join(6)
    stop.set()
    srv.close()
    assert not t.is_alive() and time.monotonic() - t0 < 4, "the request was not cut"
    assert isinstance(out["r"], Exception)


# ---------------------------------------------------------------- D080-4: cached pictures never share one ".tmp"
def test_no_cache_writes_through_a_shared_tmp_name():
    import glob
    import os
    import re
    src = os.path.join(os.path.dirname(__file__), "..", "src", "reviewarr")
    shared = [os.path.basename(f) for f in glob.glob(os.path.join(src, "*.py"))
              if re.search(r'\+ *"\.tmp"', open(f, encoding="utf-8").read())]
    assert not shared, shared


def test_pictures_saved_at_once_end_whole(tmp_path):
    import threading
    from reviewarr.util import write_file
    f = str(tmp_path / "p" / "poster.jpg")
    datas, errors = [bytes([n]) * 200000 for n in range(8)], []

    def save(d):
        try:
            write_file(f, d)
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    ts = [threading.Thread(target=save, args=(d,)) for d in datas]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    got = open(f, "rb").read()
    assert not errors and got in datas and not [x for x in (tmp_path / "p").iterdir() if x.name.endswith(".tmp")]


# ---------------------------------------------------------------- D080-5: restored settings keep their kind of value
def test_a_restored_backup_brings_only_well_formed_settings(client):
    import os
    from reviewarr import backups
    from reviewarr.settings import load_settings
    from reviewarr.util import SETTINGS_PATH, write_json
    write_json(SETTINGS_PATH, {"backup": {"keep": "x", "enabled": "yes"},
                               "integrations": {"radarr_url": "javascript:alert(1)", "sonarr_url": "http://sonarr.lan:8989",
                                                "mal_enabled": 0},
                               "schedule": {"mode": "5m", "cron": "not a cron", "include_episodes": False},
                               "images": {"keep_days": 30, "sources": [{"x": 1}]}}, private=True)
    blob = backups.export_full()
    os.remove(SETTINGS_PATH)
    backups.import_full(blob)
    s = load_settings()
    assert s["backup"]["keep"] == 14 and s["backup"]["enabled"] is True
    assert s["integrations"]["radarr_url"] == "" and s["integrations"]["mal_enabled"] is True
    assert s["schedule"]["mode"] == "24h" and s["schedule"]["cron"] == "0 4 * * *"
    assert s["images"]["sources"] == ["plex", "tmdb"]
    # the well-formed ones come back
    assert s["integrations"]["sonarr_url"] == "http://sonarr.lan:8989" and s["schedule"]["include_episodes"] is False
    assert s["images"]["keep_days"] == 30


# ---------------------------------------------------------------- A-I1: ending one session forgets its known device
def test_ending_one_session_forgets_the_device_it_made(client):
    from reviewarr.db import db
    from conftest import OWNER, OWNER_PW, login, new_client, post
    other = new_client(client)
    assert login(other, OWNER, OWNER_PW).status_code == 200

    def devices():
        with db() as c:
            return c.execute("SELECT COUNT(*) FROM devices WHERE username = ?", (OWNER,)).fetchone()[0]
    before = devices()
    items = client.get("/api/me/sessions").json["items"]
    theirs = next(i for i in items if not i["current"])
    assert post(client, "/api/me/sessions/end", {"id": theirs["id"]}).json["count"] == 1
    assert devices() == before - 1
    assert other.get("/api/auth/status").json.get("user") in (None, "")


# ---------------------------------------------------------------- A-I3: IPv6 literals in ALLOWED_HOSTS
def test_allowed_hosts_understands_ipv6_literals(client, monkeypatch):
    import app as appmod
    monkeypatch.setattr(appmod, "ALLOWED_HOSTS", {"::1", "reviewarr.lan"})
    assert client.get("/api/auth/status", headers={"Host": "[::1]"}).status_code == 200
    assert client.get("/api/auth/status", headers={"Host": "[::1]:8099"}).status_code == 200
    assert client.get("/api/auth/status", headers={"Host": "reviewarr.lan:8099"}).status_code == 200
    assert client.get("/api/auth/status", headers={"Host": "[::2]"}).status_code == 400
    assert client.get("/api/auth/status", headers={"Host": "evil.example"}).status_code == 400


# ---------------------------------------------------------------- A-I4: a user probing admin routes leaves a trace
def test_admin_routes_refused_to_a_user_are_logged_once_in_a_while(client):
    from conftest import post
    from test_v071_jellyfin import _guest
    bruno = _guest(client, "bruno")
    before = sum(1 for e in _security() if "Admin request refused for bruno" in e["msg"])
    for _ in range(5):
        assert bruno.get("/api/backups").status_code == 403
        assert post(bruno, "/api/backups/run").status_code == 403
    assert sum(1 for e in _security() if "Admin request refused for bruno" in e["msg"]) - before == 1


def _security():
    from reviewarr.logs import query
    return query("security")


# ---------------------------------------------------------------- A-I5: the master key is shown once, even at once
def test_the_master_key_is_shown_once_even_to_parallel_requests(client, monkeypatch):
    import threading
    import time
    from conftest import OWNER_PW, post
    from reviewarr import routes_security
    real = routes_security.reauth_problem

    def slow(b, what):
        time.sleep(0.2)   # the password check takes a moment: the other requests arrive meanwhile
        return real(b, what)
    monkeypatch.setattr(routes_security, "reauth_problem", slow)
    got = []
    ts = [threading.Thread(target=lambda: got.append(post(client, "/api/security/reveal", {"password": OWNER_PW}).status_code))
          for _ in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(got) == [200, 409, 409], got


# ---------------------------------------------------------------- E-3: server values in the page go through esc() too
def test_server_numbers_and_constants_are_escaped_too():
    import os
    import re
    from test_frontend_escape import current
    now = "\n".join(current())
    for expr in ('e.have ? "have" : e.source', "m.tmdb", "c.id", "c.kind", "VERSION", "u.recovery_left", "r.calls",
                 "x.days", "x.files.toLocaleString()", "doneN", "st.total"):
        assert not re.search(r"\| %s$" % re.escape(expr), now, re.M), expr
    trailer = open(os.path.join(os.path.dirname(__file__), "..", "src", "static", "trailer.js"), encoding="utf-8").read()
    assert 'url.startsWith("/")) return' not in trailer   # //host and /\host are refused for the colour picture
