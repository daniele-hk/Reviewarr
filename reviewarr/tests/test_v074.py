"""0.7.4: each user's own AI keys (aikeys.py, /api/me/ai/*): own Model menu, drafts with the own key, never the
admin's local integrations, keys never sent back, per user only."""
import ipaddress
import urllib.request

import pytest

from conftest import OWNER, OWNER_PW, new_client, post
from reviewarr import ai, aikeys, integrations, netguard, secretbox, util
from reviewarr.db import db
from reviewarr.settings import update_section
from test_v071_jellyfin import _guest

KEY_A = "sk-test-anna-own-key-0001"
KEY_B = "sk-test-bruno-own-key-0002"
ADMIN_KEY = "sk-test-admin-shared-0003"


@pytest.fixture(autouse=True)
def _reads():
    aikeys._reads.clear()
    yield
    aikeys._reads.clear()


def _models(monkeypatch, calls, rows=None):
    def fake_get(url, headers=None, timeout=15, own=None):
        calls.append((url, dict(headers or {}), own))
        return {"data": rows if rows is not None else [{"id": "claude-own-1", "display_name": "Own One"}]}
    monkeypatch.setattr(integrations, "_get", fake_get)


# ------------------------------------------------------------------ who can call
@pytest.mark.parametrize("path", ["/api/me/ai/key", "/api/me/ai/remove", "/api/me/ai/models"])
def test_anonymous_is_refused(client, path):
    anon = new_client(client)
    r = post(anon, path, {"provider": "anthropic", "key": KEY_A})
    assert r.status_code == 401


def test_a_user_saves_an_own_key_that_is_never_sent_back(client):
    anna = _guest(client, "anna")
    r = post(anna, "/api/me/ai/key", {"provider": "anthropic", "key": KEY_A, "model": "claude-own-1"})
    assert r.json["ok"] and r.json["own"]["anthropic"]["set"] and "own:anthropic" in r.json["choices"]
    assert KEY_A not in r.get_data(as_text=True)
    page = anna.get("/api/me/assistant").get_data(as_text=True)
    assert KEY_A not in page and '"own:anthropic"' in page
    with db() as c:   # encrypted at rest, under the user's own name
        v = c.execute("SELECT value FROM secrets WHERE name = 'aikey:anthropic:anna'").fetchone()[0]
    assert v and KEY_A not in v
    assert KEY_A not in util.redact("the key " + KEY_A)   # registered for the log filter


def test_keys_belong_to_their_user_only(client):
    anna, bruno = _guest(client, "anna"), _guest(client, "bruno")
    post(anna, "/api/me/ai/key", {"provider": "openai", "key": KEY_A, "model": "gpt-own"})
    assert bruno.get("/api/me/assistant").json["own"]["openai"]["set"] is False
    assert client.get("/api/me/assistant").json["own"]["openai"]["set"] is False   # admins neither
    # another user's name in the body is ignored: the owner is always the session's
    r = post(bruno, "/api/me/ai/remove", {"provider": "openai", "owner": "anna", "username": "anna"})
    assert r.json["ok"]
    assert aikeys.stored_key("anna", "openai") == KEY_A
    r = post(bruno, "/api/me/ai/key", {"provider": "openai", "key": KEY_B, "owner": "anna", "model": "x"})
    assert r.json["ok"] and aikeys.stored_key("anna", "openai") == KEY_A and aikeys.stored_key("bruno", "openai") == KEY_B


def test_bad_values_are_refused(client):
    anna = _guest(client, "anna")
    assert post(anna, "/api/me/ai/key", {"provider": "bogus", "key": KEY_A}).status_code == 400
    assert post(anna, "/api/me/ai/key", {"provider": "openai", "key": "sk\r\nX-Evil: 1"}).status_code == 400
    assert post(anna, "/api/me/ai/key", {"provider": "openai", "key": KEY_A, "model": "<img onerror=x>"}).status_code == 400
    assert post(anna, "/api/me/ai/key", {"provider": "openai", "model": "gpt"}).status_code == 400   # no key yet


@pytest.mark.parametrize("url,saved,usable", [
    ("https://openrouter.ai/api/v1", True, True),
    ("http://openrouter.ai/api/v1", False, False),           # plain http with a name: never (IP addresses only)
    ("http://nas.lan:11434/v1", False, False),               # a home server by name: its IP address is asked for
    ("http://[fd12:3456::20]:11434/v1", True, False),        # IPv6 private (ULA): waits for an admin like IPv4
    ("http://8.8.8.8/v1", False, False),                      # plain http to a public address: never
    ("https://192.168.1.20:11434/v1", True, False),           # home network: waits for an admin
    ("http://100.64.3.9:8080/v1", True, False),               # Tailscale: waits for an admin
    ("http://127.0.0.1:11434/v1", False, False),              # the container itself: never
    ("http://[::1]:11434/v1", False, False),
    ("http://169.254.169.254/latest", False, False),          # link-local, cloud metadata: never
    ("http://0.0.0.0:11434/v1", False, False),
    ("https://user:pw@openrouter.ai/api/v1", False, False),   # credentials in the address
    ("https://openrouter.ai/api/v1?x=1", False, False),
    ("ftp://openrouter.ai/v1", False, False),
    ("javascript:alert(1)", False, False),
])
def test_own_server_addresses(client, url, saved, usable):
    anna = _guest(client, "anna")
    r = post(anna, "/api/me/ai/key", {"provider": "compatible", "url": url, "model": "m1"})
    assert r.json["ok"] is saved, (url, r.json)
    assert (aikeys.creds("anna", "compatible") is not None) is usable


# ------------------------------------------------------------------ the network
def test_own_requests_never_get_the_admins_local_integrations(client, monkeypatch):
    """The admin's own OpenAI compatible server (a local origin Reviewarr may reach) stays closed to a user's key, even
    with the same name and port: own_origins replaces the integration list."""
    update_section("integrations", compatible_url="https://ollama.lan/v1", compatible_model="llama")
    util.forget_origins()
    assert ("ollama.lan", 443) in util.integration_origins()
    monkeypatch.setattr(netguard, "_addresses", lambda host: [(2, ipaddress.ip_address("10.0.0.5"))])
    with pytest.raises(netguard.NetError):
        util.urlopen(urllib.request.Request("https://ollama.lan/v1/models"), 5, own_origins=frozenset())
    anna = _guest(client, "anna")
    assert post(anna, "/api/me/ai/key", {"provider": "compatible", "url": "https://ollama.lan/v1", "model": "llama"}).json["ok"]
    r = post(anna, "/api/me/ai/models", {"provider": "compatible"})
    assert r.json["ok"] is False and "10.0.0.5" not in r.get_data(as_text=True)
    # and the draft too
    with pytest.raises(RuntimeError):
        ai.draft_via_api("own:compatible", "prompt", "anna")


def test_model_menu_with_the_own_key(client, monkeypatch):
    calls = []
    _models(monkeypatch, calls)
    anna = _guest(client, "anna")
    r = post(anna, "/api/me/ai/models", {"provider": "anthropic", "key": KEY_A})
    assert r.json["ok"] and r.json["models"] == [{"id": "claude-own-1", "name": "Own One"}]
    assert calls[-1][1]["x-api-key"] == KEY_A and calls[-1][2] == frozenset()   # own origins: never the admin's list
    assert KEY_A not in r.get_data(as_text=True)


def test_model_menu_never_falls_back_to_the_admins_key(client, monkeypatch):
    calls = []
    _models(monkeypatch, calls)
    secretbox.set_secret("anthropic_key", ADMIN_KEY)
    anna = _guest(client, "anna")
    r = post(anna, "/api/me/ai/models", {"provider": "anthropic"})
    assert r.status_code == 400 and not calls
    update_section("integrations", compatible_url="https://ai.example.com/v1", compatible_model="m")
    secretbox.set_secret("compatible_key", ADMIN_KEY)
    r = post(anna, "/api/me/ai/models", {"provider": "compatible"})
    assert r.status_code == 400 and not calls   # no own address: the admin's is not used


def test_model_reads_are_limited_per_user(client, monkeypatch):
    calls = []
    _models(monkeypatch, calls)
    anna, bruno = _guest(client, "anna"), _guest(client, "bruno")
    for _ in range(aikeys.READS_PER_MINUTE):
        assert post(anna, "/api/me/ai/models", {"provider": "anthropic", "key": KEY_A}).status_code == 200
    assert post(anna, "/api/me/ai/models", {"provider": "anthropic", "key": KEY_A}).status_code == 429
    assert post(bruno, "/api/me/ai/models", {"provider": "anthropic", "key": KEY_B}).status_code == 200


def test_a_stored_key_to_a_new_address_asks_the_password(client):
    anna = _guest(client, "anna", "Passw0rd!x")
    assert post(anna, "/api/me/ai/key", {"provider": "compatible", "url": "https://ai.example.com/v1", "key": KEY_A, "model": "m"}).json["ok"]
    r = post(anna, "/api/me/ai/key", {"provider": "compatible", "url": "https://evil.example.net/v1", "model": "m"})
    assert r.status_code == 403 and r.json["reauth"]
    assert aikeys.stored_url("anna") == "https://ai.example.com/v1"
    r = post(anna, "/api/me/ai/models", {"provider": "compatible", "url": "https://evil.example.net/v1"})
    assert r.status_code == 403 and r.json["reauth"]
    r = post(anna, "/api/me/ai/key", {"provider": "compatible", "url": "https://evil.example.net/v1", "model": "m", "password": "wrong"})
    assert r.status_code == 403
    r = post(anna, "/api/me/ai/key", {"provider": "compatible", "url": "https://evil.example.net/v1", "model": "m", "password": "Passw0rd!x"})
    assert r.json["ok"]
    # typing the key again needs no password; the same address with another path neither
    assert post(anna, "/api/me/ai/key", {"provider": "compatible", "url": "https://other.example.org/v1", "key": KEY_B, "model": "m"}).json["ok"]
    assert post(anna, "/api/me/ai/key", {"provider": "compatible", "url": "https://other.example.org/api/v2", "model": "m"}).json["ok"]


# ------------------------------------------------------------------ drafts
def test_drafts_use_the_own_key_first(client, monkeypatch):
    sent = []

    def fake_post(url, payload, headers, timeout=240, own=None):
        sent.append((url, payload, headers, own))
        return {"stop_reason": "end_turn", "content": [{"type": "text", "text": "TITLE: Mine\nREVIEW:\nGood."}]}
    monkeypatch.setattr(ai, "_post", fake_post)
    secretbox.set_secret("anthropic_key", ADMIN_KEY)
    update_section("ai_api", share=True)
    anna = _guest(client, "anna")
    assert ai.choices("anna") == ["anthropic"]
    post(anna, "/api/me/ai/key", {"provider": "anthropic", "key": KEY_A, "model": "claude-own-1"})
    assert ai.choices("anna") == ["own:anthropic", "anthropic"]
    assert ai.draft_via_api(ai.choices("anna")[0], "prompt", "anna") == ("Mine", "Good.")
    url, payload, headers, own = sent[-1]
    assert headers["x-api-key"] == KEY_A and payload["model"] == "claude-own-1" and own == frozenset()
    ai.draft_via_api("anthropic", "prompt", "anna")   # the shared one: the admin's integration path, as before
    assert sent[-1][2]["x-api-key"] == ADMIN_KEY and sent[-1][3] is None
    # another user's own key is never reachable
    with pytest.raises(RuntimeError):
        ai.draft_via_api("own:anthropic", "prompt", "bruno")


def test_the_choice_is_saved_in_the_prefs(client):
    anna = _guest(client, "anna")
    assert post(anna, "/api/me/assistant", {"api": "own:openai"}).json["prefs"]["api"] == "own:openai"
    assert post(anna, "/api/me/assistant", {"api": "own:bogus"}).json["prefs"]["api"] == ""
    post(anna, "/api/me/assistant", {"api": "own:openai"})
    post(anna, "/api/me/ai/key", {"provider": "openai", "key": KEY_A, "model": "gpt-own"})
    post(anna, "/api/me/ai/remove", {"provider": "openai"})
    assert anna.get("/api/me/assistant").json["prefs"]["api"] == "ask"   # 0.9.8: no other key takes its place by itself
    assert aikeys.stored_key("anna", "openai") == ""


def test_deleting_a_user_deletes_their_own_keys(client):
    anna = _guest(client, "anna")
    post(anna, "/api/me/ai/key", {"provider": "gemini", "key": KEY_A, "model": "gemini-own"})
    assert aikeys.stored_key("anna", "gemini") == KEY_A
    r = post(client, "/api/users/delete", {"username": "anna", "password": OWNER_PW})
    assert r.json["ok"]
    with db() as c:
        assert not c.execute("SELECT 1 FROM secrets WHERE name LIKE 'aikey:%:anna'").fetchall()
    assert OWNER  # the admin is still there


# ------------------------------------------------------------------ delivery 2: a home server, allowed by an admin
HOME = "http://192.168.1.20:11434/v1"


@pytest.mark.parametrize("method,path", [("get", "/api/ai-hosts"), ("post", "/api/ai-hosts/decide")])
def test_approvals_are_for_admins_only(client, method, path):
    anon = new_client(client)
    anna = _guest(client, "anna")
    call = (lambda c: c.get(path)) if method == "get" else (lambda c: post(c, path, {"owner": "anna", "host": "192.168.1.20", "port": 11434, "allow": True, "password": "Passw0rd!x"}))
    assert call(anon).status_code == 401
    assert call(anna).status_code == 403   # not even for their own request


def test_a_home_server_waits_for_an_admin(client, monkeypatch):
    calls = []
    _models(monkeypatch, calls)
    anna = _guest(client, "anna")
    r = post(anna, "/api/me/ai/key", {"provider": "compatible", "url": HOME, "model": "llama3.1:8b"})
    assert r.json["ok"]
    home = r.json["own"]["compatible"]["home"]
    assert home["state"] == "waiting" and home["origin"] == "192.168.1.20:11434"
    assert "own:compatible" not in r.json["choices"] and aikeys.creds("anna", "compatible") is None
    r = post(anna, "/api/me/ai/models", {"provider": "compatible"})
    assert r.status_code == 400 and not calls   # never contacted before the approval
    with pytest.raises(RuntimeError):
        ai.draft_via_api("own:compatible", "prompt", "anna")
    # the admins are told, in the bell
    n = client.get("/api/notices").json
    assert any("anna asks to use an AI server" in x["title"] and x["link"] == "#/settings/users" for x in n["items"])
    assert [h["state"] for h in client.get("/api/ai-hosts").json["hosts"]] == ["waiting"]
    # saving again does not ask twice
    post(anna, "/api/me/ai/key", {"provider": "compatible", "url": HOME, "model": "llama3.1:8b"})
    assert len(client.get("/api/ai-hosts").json["hosts"]) == 1


def test_allow_asks_the_password_and_opens_only_that_host_for_that_user(client, monkeypatch):
    calls = []
    _models(monkeypatch, calls, rows=[{"id": "llama3.1:8b"}])
    anna, bruno = _guest(client, "anna"), _guest(client, "bruno")
    post(anna, "/api/me/ai/key", {"provider": "compatible", "url": HOME, "model": "llama3.1:8b"})
    post(bruno, "/api/me/ai/key", {"provider": "compatible", "url": HOME, "model": "llama3.1:8b"})
    req = {"owner": "anna", "host": "192.168.1.20", "port": 11434, "allow": True}
    r = post(client, "/api/ai-hosts/decide", req)
    assert r.status_code == 403 and r.json["reauth"]
    assert post(client, "/api/ai-hosts/decide", dict(req, password="wrong")).status_code == 403
    assert aikeys.approved("anna") == frozenset()
    assert post(client, "/api/ai-hosts/decide", dict(req, password=OWNER_PW)).json["ok"]
    assert aikeys.approved("anna") == frozenset({("192.168.1.20", 11434)})
    assert aikeys.approved("bruno") == frozenset()          # the same address of another user: still waiting
    assert aikeys.creds("bruno", "compatible") is None
    r = post(anna, "/api/me/ai/models", {"provider": "compatible"})
    assert r.json["ok"] and calls[-1][0] == HOME + "/models" and calls[-1][2] == frozenset({("192.168.1.20", 11434)})
    assert anna.get("/api/me/assistant").json["own"]["compatible"]["home"]["state"] == "allowed"
    assert any("was allowed" in x["title"] for x in anna.get("/api/notices").json["items"])
    # only that port: another one of the same machine stays closed, even for anna
    with pytest.raises(netguard.NetError):
        util.urlopen(urllib.request.Request("http://192.168.1.20:22/"), 5, own_origins=aikeys.approved("anna"))
    assert post(anna, "/api/me/ai/key", {"provider": "compatible", "url": "http://192.168.1.20:8080/v1", "model": "m"}).json["ok"]
    assert aikeys.creds("anna", "compatible") is None       # a new port: a new request
    # drafts get anna's approved origins only
    post(anna, "/api/me/ai/key", {"provider": "compatible", "url": HOME, "model": "llama3.1:8b"})
    sent = []
    monkeypatch.setattr(ai, "_post", lambda url, payload, headers, timeout=240, own=None: sent.append((url, own)) or
                        {"choices": [{"message": {"content": "TITLE: T\nREVIEW:\nB."}}]})
    assert ai.draft_via_api("own:compatible", "prompt", "anna") == ("T", "B.")
    assert sent[-1] == (HOME + "/chat/completions", frozenset({("192.168.1.20", 11434)}))


def test_refuse_and_revoke(client):
    anna = _guest(client, "anna")
    post(anna, "/api/me/ai/key", {"provider": "compatible", "url": HOME, "model": "m"})
    req = {"owner": "anna", "host": "192.168.1.20", "port": 11434}
    assert post(client, "/api/ai-hosts/decide", dict(req, allow=False)).json["ok"]   # refusing needs no password
    assert aikeys.creds("anna", "compatible") is None
    assert anna.get("/api/me/assistant").json["own"]["compatible"]["home"]["state"] == "refused"
    post(anna, "/api/me/ai/key", {"provider": "compatible", "url": HOME, "model": "m"})   # asking again changes nothing
    assert [h["state"] for h in client.get("/api/ai-hosts").json["hosts"]] == ["refused"]
    post(client, "/api/ai-hosts/decide", dict(req, allow=True, password=OWNER_PW))
    assert aikeys.creds("anna", "compatible") is not None
    post(client, "/api/ai-hosts/decide", dict(req, allow=False))   # Revoke: at the next request
    assert aikeys.creds("anna", "compatible") is None


def test_an_admin_cannot_open_a_host_nobody_asked_for(client):
    _guest(client, "anna")
    r = post(client, "/api/ai-hosts/decide", {"owner": "anna", "host": "192.168.1.1", "port": 80, "allow": True, "password": OWNER_PW})
    assert r.status_code == 404 and aikeys.approved("anna") == frozenset()
    assert post(client, "/api/ai-hosts/decide", {"owner": "anna", "host": "x", "port": "nope", "allow": False}).status_code == 404


def test_an_admins_own_home_server_needs_no_request_while_admin(client):
    assert post(client, "/api/me/ai/key", {"provider": "compatible", "url": HOME, "model": "m"}).json["ok"]
    assert client.get("/api/ai-hosts").json["hosts"] == []
    assert aikeys.creds(OWNER, "compatible") is not None
    post(client, "/api/users", {"username": "boss", "password": "Passw0rd!x", "role": "user"})
    with db() as c:   # the owner loses the admin role: the exception goes with it, at the next request
        c.execute("UPDATE users SET role = 'admin' WHERE username = 'boss'")
        c.execute("UPDATE users SET role = 'user' WHERE username = ?", (OWNER,))
        c.commit()
    assert aikeys.creds(OWNER, "compatible") is None


def test_deleting_a_user_deletes_their_home_servers(client):
    anna = _guest(client, "anna")
    post(anna, "/api/me/ai/key", {"provider": "compatible", "url": HOME, "model": "m"})
    assert post(client, "/api/users/delete", {"username": "anna", "password": OWNER_PW}).json["ok"]
    assert client.get("/api/ai-hosts").json["hosts"] == []


# ------------------------------------------------------------------ closing polish
def _fake_draft(monkeypatch):
    monkeypatch.setattr(ai, "_post", lambda url, payload, headers, timeout=240, own=None:
                        {"stop_reason": "end_turn", "content": [{"type": "text", "text": "TITLE: T\nREVIEW:\nB."}]})


def test_drafts_are_limited_and_counted_per_user(client, monkeypatch):
    _fake_draft(monkeypatch)
    aikeys._reads.clear()
    secretbox.set_secret("anthropic_key", ADMIN_KEY)
    update_section("ai_api", share=True)
    anna, bruno = _guest(client, "anna"), _guest(client, "bruno")
    post(anna, "/api/me/ai/key", {"provider": "anthropic", "key": KEY_A, "model": "claude-own-1"})
    for _ in range(aikeys.DRAFTS_PER_MINUTE):
        assert post(anna, "/api/review-draft", {"key": "101"}).json["ok"]
    assert post(anna, "/api/review-draft", {"key": "101"}).status_code == 429
    assert post(bruno, "/api/review-draft", {"key": "101"}).json["ok"]   # bruno: the shared key
    assert anna.get("/api/me/assistant").json["own"]["anthropic"]["drafts"] == aikeys.DRAFTS_PER_MINUTE
    users = {u["username"]: u for u in client.get("/api/users").json["users"]}
    assert users["anna"]["own_ai"] == ["anthropic"] and users["anna"]["shared_drafts"] == 0
    assert users["bruno"]["own_ai"] == [] and users["bruno"]["shared_drafts"] == 1
    page = client.get("/api/users").get_data(as_text=True)
    assert KEY_A not in page and ADMIN_KEY not in page
    mine = bruno.get("/api/users").json["users"]   # a user sees only themself, without the AI lines
    assert [u["username"] for u in mine] == ["bruno"] and "own_ai" not in mine[0]


def test_the_waiting_count_is_for_admins(client):
    anna = _guest(client, "anna")
    assert client.get("/api/state").json["ai_waiting"] == 0
    post(anna, "/api/me/ai/key", {"provider": "compatible", "url": HOME, "model": "m"})
    assert client.get("/api/state").json["ai_waiting"] == 1
    assert anna.get("/api/state").json["ai_waiting"] == 0
    post(client, "/api/ai-hosts/decide", {"owner": "anna", "host": "192.168.1.20", "port": 11434, "allow": False})
    assert client.get("/api/state").json["ai_waiting"] == 0


def test_remove_a_refused_request(client):
    anon = new_client(client)
    anna = _guest(client, "anna")
    post(anna, "/api/me/ai/key", {"provider": "compatible", "url": HOME, "model": "m"})
    req = {"owner": "anna", "host": "192.168.1.20", "port": 11434}
    assert post(anon, "/api/ai-hosts/remove", req).status_code == 401
    assert post(anna, "/api/ai-hosts/remove", req).status_code == 403
    assert post(client, "/api/ai-hosts/remove", req).status_code == 404   # still waiting: decide it first
    post(client, "/api/ai-hosts/decide", dict(req, allow=True, password=OWNER_PW))
    assert post(client, "/api/ai-hosts/remove", req).status_code == 404   # allowed: revoke it first
    post(client, "/api/ai-hosts/decide", dict(req, allow=False))
    assert post(client, "/api/ai-hosts/remove", req).json["hosts"] == []
    post(anna, "/api/me/ai/key", {"provider": "compatible", "url": HOME, "model": "m"})   # they may ask again
    assert [h["state"] for h in client.get("/api/ai-hosts").json["hosts"]] == ["waiting"]


# ------------------------------------------------------------------ monthly limit of the shared keys, last sign-in
def test_the_monthly_limit_of_the_shared_keys(client, monkeypatch):
    from reviewarr.settings import load_settings
    _fake_draft(monkeypatch)
    anon = new_client(client)
    secretbox.set_secret("anthropic_key", ADMIN_KEY)
    update_section("ai_api", share=True)
    anna, bruno = _guest(client, "anna"), _guest(client, "bruno")
    assert post(anon, "/api/settings/ai-share", {"limit": 2}).status_code == 401
    assert post(bruno, "/api/settings/ai-share", {"limit": 0}).status_code == 403
    assert post(client, "/api/settings/ai-share", {"limit": "x"}).status_code == 400
    assert post(client, "/api/settings/ai-share", {"limit": -1}).status_code == 400
    assert post(client, "/api/settings/ai-share", {"limit": 2}).json["limit"] == 2
    assert load_settings()["ai_api"]["month_limit"] == 2 and load_settings()["ai_api"]["share"] is True   # kept (DEFAULTS)
    for _ in range(2):
        assert post(bruno, "/api/review-draft", {"key": "101"}).json["ok"]
    r = post(bruno, "/api/review-draft", {"key": "101"})
    assert r.status_code == 429 and "come back on 1 " in r.json["msg"]
    assert bruno.get("/api/me/assistant").json["shared_left"] == [2, 2]
    # their own key never counts, and keeps working
    post(anna, "/api/me/ai/key", {"provider": "anthropic", "key": KEY_A, "model": "claude-own-1"})
    for _ in range(3):
        assert post(anna, "/api/review-draft", {"key": "101"}).json["ok"]
    # admins never count against it
    for _ in range(3):
        assert post(client, "/api/review-draft", {"key": "101"}).json["ok"]
    assert client.get("/api/me/assistant").json["shared_left"] is None
    s = client.get("/api/settings").json
    assert s["ai_limit"] == 2 and s["ai_month"]["bruno"] == 2 and "anna" not in s["ai_month"]
    assert client.get("/api/users").json["ai_limit"] == 2 and bruno.get("/api/users").json["ai_limit"] == 0
    assert post(client, "/api/settings/ai-share", {"limit": 0}).json["ok"]
    assert post(bruno, "/api/review-draft", {"key": "101"}).json["ok"]   # 0 = no limit


def test_last_sign_in_is_shown_to_admins(client):
    post(client, "/api/users", {"username": "marco", "password": "Passw0rd!x", "role": "user"})
    users = {u["username"]: u for u in client.get("/api/users").json["users"]}
    assert users["marco"]["last_seen"] == "" and users[OWNER]["last_seen"]
    _guest(client, "anna")
    users = {u["username"]: u for u in client.get("/api/users").json["users"]}
    assert users["anna"]["last_seen"]
