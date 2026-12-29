"""0.6.5: the Model menu of the AI services, the bigger answer limit for Claude, habits without the hours chart."""
import urllib.error

from conftest import OWNER_PW, login, new_client, post
from reviewarr import ai, integrations, secretbox, stats

ROUTE = "/api/integrations/models"


def test_models_route_needs_an_admin(client):
    anon = new_client(client)
    assert post(anon, ROUTE, {"service": "anthropic"}).status_code == 401
    assert post(client, "/api/users", {"username": "guest", "password": "Guest-word-123!", "role": "user"}).json["ok"]
    u = new_client(client)
    login(u, "guest", "Guest-word-123!")
    assert post(u, ROUTE, {"service": "anthropic", "secrets": {"anthropic_key": "sk-test-123456"}}).status_code == 403
    assert post(client, ROUTE, {"service": "plex"}).status_code == 400   # only the AI services


def test_anthropic_models_with_the_typed_key(client, monkeypatch):
    seen = {}

    def fake_get(url, headers=None, timeout=15):
        seen["url"], seen["headers"] = url, headers
        return {"data": [{"id": "claude-opus-5-5", "display_name": "Claude Opus 5.5"},
                         {"id": "claude-sonnet-5-5", "display_name": "Claude Sonnet 5.5"}], "has_more": False}
    monkeypatch.setattr(integrations, "_get", fake_get)
    r = post(client, ROUTE, {"service": "anthropic", "secrets": {"anthropic_key": "sk-test-key-777"}}).json
    assert r["ok"] and [m["id"] for m in r["models"]] == ["claude-opus-5-5", "claude-sonnet-5-5"]
    assert r["models"][0]["name"] == "Claude Opus 5.5"
    assert seen["url"].startswith("https://api.anthropic.com/v1/models") and seen["headers"]["x-api-key"] == "sk-test-key-777"
    assert "sk-test-key-777" not in str(r)
    assert client.get("/api/settings").json["secrets"]["anthropic_key"] == ""   # nothing stored


def test_openai_and_gemini_keep_only_text_models(client, monkeypatch):
    monkeypatch.setattr(integrations, "_get", lambda url, headers=None, timeout=15: {"data": [
        {"id": "gpt-old", "created": 1}, {"id": "text-embedding-3-large", "created": 9}, {"id": "whisper-1", "created": 8},
        {"id": "gpt-new", "created": 5}, {"id": "dall-e-3", "created": 7}]})
    r = post(client, ROUTE, {"service": "openai", "secrets": {"openai_key": "sk-test-1234"}}).json
    assert [m["id"] for m in r["models"]] == ["gpt-new", "gpt-old"]   # newest first, no embeddings, audio or images
    monkeypatch.setattr(integrations, "_get", lambda url, headers=None, timeout=15: {"models": [
        {"name": "models/gemini-9-pro", "displayName": "Gemini 9 Pro", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]},
        {"name": "models/imagen-4", "supportedGenerationMethods": ["generateContent"]}]})
    r = post(client, ROUTE, {"service": "gemini", "secrets": {"gemini_key": "AIza-test-1234"}}).json
    assert [m["id"] for m in r["models"]] == ["gemini-9-pro"] and r["models"][0]["name"] == "Gemini 9 Pro"


def test_compatible_models_from_the_typed_address(client, monkeypatch):
    seen = {}

    def fake_get(url, headers=None, timeout=15):
        seen["url"] = url
        return {"data": [{"id": "qwen3:8b"}, {"id": "llama3.1:8b"}, {"id": "openrouter/some-model", "name": "Some model"}]}
    monkeypatch.setattr(integrations, "_get", fake_get)
    r = post(client, ROUTE, {"service": "compatible", "values": {"compatible_url": "http://ollama:11434/v1/"}}).json
    assert seen["url"] == "http://ollama:11434/v1/models"
    assert [m["id"] for m in r["models"]] == ["llama3.1:8b", "openrouter/some-model", "qwen3:8b"]
    assert post(client, ROUTE, {"service": "compatible", "values": {"compatible_url": "file:///etc/passwd"}}).json["ok"] is False


def test_hostile_model_lists_are_cleaned():
    rows = [("<img src=x onerror=alert(1)>", "x"), ("good-model", "Nice <b>name</b>\x07"), ("good-model", "dup"), (None, "x"),
            ({"id": 1}, "x"), ("a" * 151, "too long"), ("ok-2", "n" * 300), ("same", "same")]
    out = integrations.clean_models(rows)
    assert [m["id"] for m in out] == ["good-model", "ok-2", "same"]
    assert out[0]["name"] == "Nice bname/b" and len(out[1]["name"]) == 80 and out[2]["name"] == ""
    assert len(integrations.clean_models([("m%d" % i, "") for i in range(2000)])) == integrations.MAX_MODELS
    # an answer of the wrong shape is no list, not a crash
    assert integrations._rows({"data": "nope"}, "data") == [] and integrations._rows(["x"], "data") == []


def test_model_list_errors_are_plain(client, monkeypatch):
    def refused(url, headers=None, timeout=15):
        raise urllib.error.HTTPError(url, 401, "Unauthorized", None, None)
    monkeypatch.setattr(integrations, "_get", refused)
    r = post(client, ROUTE, {"service": "anthropic", "secrets": {"anthropic_key": "sk-test-SECRET-99"}}).json
    assert not r["ok"] and "refused the key" in r["msg"] and "SECRET" not in r["msg"] and r["models"] == []
    monkeypatch.setattr(integrations, "_get", lambda url, headers=None, timeout=15: {"data": []})
    r = post(client, ROUTE, {"service": "anthropic", "secrets": {"anthropic_key": "sk-test-1234"}}).json
    assert not r["ok"] and "Type the name" in r["msg"]
    assert post(client, ROUTE, {"service": "anthropic"}).json["msg"] == "Enter the key first."


def test_stored_key_is_not_sent_to_a_new_address_to_read_models(client, monkeypatch):
    monkeypatch.setattr(integrations, "_get", lambda url, headers=None, timeout=15: {"data": [{"id": "m1"}]})
    secretbox.set_secret("compatible_key", "stored-compatible-key-1")
    r = post(client, ROUTE, {"service": "compatible", "values": {"compatible_url": "http://attacker.example:8080/v1"}})
    assert r.status_code == 403 and r.json["reauth"]
    r = post(client, ROUTE, {"service": "compatible", "values": {"compatible_url": "http://attacker.example:8080/v1"}, "password": OWNER_PW})
    assert r.json["ok"]
    assert post(client, ROUTE, {"service": "openai", "secrets": {"openai_key": "a\r\nb"}}).status_code == 400


def test_claude_gets_room_to_think_and_clear_errors(client, monkeypatch):
    sent = {}
    secretbox.set_secret("anthropic_key", "sk-test-claude-1")

    def fake_post(url, payload, headers, timeout=240):
        sent.update(payload)
        return answer
    monkeypatch.setattr(ai, "_post", fake_post)
    answer = {"stop_reason": "end_turn", "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": "TITLE: Fine\nREVIEW:\nGood."}]}
    assert ai.draft_via_api("anthropic", "prompt") == ("Fine", "Good.")
    assert sent["max_tokens"] == ai.ANTHROPIC_MAX_TOKENS >= 16000
    answer = {"stop_reason": "refusal", "content": []}
    try:
        ai.draft_via_api("anthropic", "prompt")
        raise AssertionError("a refusal must be reported")
    except RuntimeError as e:
        assert "declined" in str(e)
    answer = {"stop_reason": "max_tokens", "content": [{"type": "thinking", "thinking": ""}]}
    try:
        ai.draft_via_api("anthropic", "prompt")
        raise AssertionError("a cut answer must be reported")
    except RuntimeError as e:
        assert "cut off" in str(e)


def test_habits_without_the_hours_chart():
    import os
    assert '"hours": hours' not in open(stats.__file__, encoding="utf-8").read()
    js = "".join(open(os.path.join(os.path.dirname(os.path.dirname(stats.__file__)), "static", f), encoding="utf-8").read()
                 for f in ("app.js", "timeline.js"))   # 0.8.16: the timeline page and its replay in timeline.js
    assert "Hours of the day" not in js
    assert 'type="date" id="rpfrom"' not in js and 'id="rpfrom"' in js   # the replay uses the app's own calendar
