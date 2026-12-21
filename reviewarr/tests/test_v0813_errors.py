"""0.8.13 (hardening): requests sent on purpose with odd values no longer make the server answer 500.
- <int:...> in a route path: at most 2**63-1 (what SQLite holds); a longer number does not match (404).
- JSON bodies: NaN, Infinity and numbers too large for a float are refused like broken JSON.
- /api/logs?before= with a huge number, /api/notify/test with "fields" that are not an object."""
import pytest
from werkzeug.exceptions import NotFound

import app as appmod
from conftest import post

HUGE = 2 ** 63   # one more than SQLite holds


def _int_rules():
    return [r for r in appmod.app.url_map.iter_rules() if "<int:" in r.rule]


def test_every_int_path_has_a_limit():
    rules = _int_rules()
    assert len(rules) >= 14
    m = appmod.app.url_map.bind("localhost")
    for r in rules:
        method = "POST" if "POST" in r.methods else "GET"
        ok_path = r.rule
        for arg in r.arguments:
            ok_path = ok_path.replace("<int:%s>" % arg, str(HUGE - 1)).replace("<%s>" % arg, "x")
        endpoint, args = m.match(ok_path, method=method)   # the largest id SQLite holds still matches
        assert endpoint == r.endpoint and HUGE - 1 in args.values(), r.rule
        with pytest.raises(NotFound):
            m.match(ok_path.replace(str(HUGE - 1), str(HUGE)), method=method)


def test_huge_ids_in_paths_answer_404_not_500(client):
    for r in _int_rules():
        path = r.rule
        for arg in r.arguments:
            path = path.replace("<int:%s>" % arg, "99999999999999999999").replace("<%s>" % arg, "x")
        resp = post(client, path) if "POST" in r.methods else client.get(path)
        assert resp.status_code == 404, (r.rule, resp.status_code)


@pytest.mark.parametrize("raw", ['{"keep": Infinity}', '{"keep": -Infinity}', '{"keep": NaN}', '{"keep": 1e400}', '[1e999]'])
def test_non_finite_numbers_are_not_json(raw):
    with pytest.raises(ValueError):
        appmod.app.json.loads(raw)


def test_ordinary_numbers_still_parse():
    assert appmod.app.json.loads('{"a": 1.5, "b": 1e300, "c": -2, "d": 123456789012345678901234567890}') == \
        {"a": 1.5, "b": 1e300, "c": -2, "d": 123456789012345678901234567890}


@pytest.mark.parametrize("path", ["/api/backups/config", "/api/security/settings", "/api/settings/ai-share"])
@pytest.mark.parametrize("value", ["Infinity", "NaN", "1e400"])
def test_admin_settings_with_infinite_numbers_do_not_crash(client, path, value):
    body = '{"keep": %s, "idle_days": %s, "limit": %s, "keep_days": %s}' % ((value,) * 4)
    r = client.post(path, data=body, content_type="application/json", headers={"X-CSRF-Token": client.csrf})
    assert r.status_code < 500, (path, value, r.status_code)


def test_logs_before_a_huge_number(client):
    for v in (str(HUGE), "1" + "0" * 30, "-5", "abc"):
        r = client.get("/api/logs?before=" + v)
        assert r.status_code == 200 and isinstance(r.json["events"], list), v
    assert client.get("/api/logs?before=%d" % (HUGE - 1)).status_code == 200


@pytest.mark.parametrize("fields", [[1, 2], 1, "x", True])
def test_notify_fields_that_are_not_an_object(client, fields):
    r = post(client, "/api/notify/test", {"kind": "ntfy", "fields": fields})
    assert r.status_code == 200 and r.json["ok"] is False and r.json["msg"]
    r = post(client, "/api/notify/channels", {"kind": "ntfy", "name": "x", "fields": fields})
    assert r.status_code == 400 and r.json["ok"] is False
