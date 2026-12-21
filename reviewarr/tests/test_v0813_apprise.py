"""0.8.13 (hardening): Apprise opens its own connections (requests / urllib3, smtplib). They now go through the network
guard: only the servers an admin wrote in the address may be on the local network; a redirect, a server named elsewhere
in the address (mailto's smtp=) or a proxy from the environment can no longer reach other local services."""
import contextvars
import os
import smtplib
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

from conftest import post
from reviewarr import netguard, notify


class _Server:
    """A local HTTP service that records what reaches it; `redirect` answers 307 to that address."""

    def __init__(self, redirect=None):
        self.hits = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def _any(self):
                n = int(self.headers.get("Content-Length") or 0)
                if n:
                    self.rfile.read(n)
                outer.hits.append((self.command, self.path))
                if redirect:
                    self.send_response(307)
                    self.send_header("Location", redirect)
                else:
                    self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            do_GET = do_POST = _any

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture()
def srv():
    made = []

    def make(redirect=None):
        s = _Server(redirect)
        made.append(s)
        return s
    yield make
    for s in made:
        s.close()


def _listener():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(5)
    s.settimeout(0.5)
    return s


def _accepted(s):
    try:
        c, _ = s.accept()
        c.close()
        return True
    except OSError:
        return False


def _security_log():
    from reviewarr import logs
    with closing(logs._conn()) as c:
        return [r[0] for r in c.execute("SELECT msg FROM events WHERE cat = 'security'")]


def test_the_admins_own_server_still_works(client, srv):
    s = srv()
    ok, msg = notify.send("json://127.0.0.1:%d/hook" % s.port, "T", "B", local_ok=True)
    assert ok, msg
    assert s.hits == [("POST", "/hook")]


def test_a_redirect_to_another_local_service_is_stopped(client, srv):
    inner = srv()
    outer = srv(redirect="http://localhost:%d/internal-admin-api" % inner.port)
    ok, msg = notify.send("json://127.0.0.1:%d/hook" % outer.port, "T", "B", local_ok=True)
    assert not ok and msg == notify.NOT_LOCAL_APPRISE
    assert outer.hits == [("POST", "/hook")] and inner.hits == []


def test_a_written_port_is_the_only_port(client, srv):
    inner = srv()
    outer = srv(redirect="http://127.0.0.1:%d/other-port" % inner.port)   # same host, another port
    ok, msg = notify.send("json://127.0.0.1:%d/hook" % outer.port, "T", "B", local_ok=True)
    assert not ok and inner.hits == []


def test_a_mail_server_named_in_the_query_must_be_public(client):
    lst = _listener()
    try:
        url = "mailto://user:pass@mail.example.net?smtp=127.0.0.1&port=%d&mode=insecure&to=a@example.net" % lst.getsockname()[1]
        r = post(client, "/api/notify/test", {"kind": "apprise", "fields": {"url": url}})
        assert r.json["ok"] is False and r.json["msg"].startswith("Stopped")
        assert not _accepted(lst)
    finally:
        lst.close()
    assert any("Apprise tried to reach a local address" in m for m in _security_log())


def test_proxies_from_the_environment_are_not_used(client):
    lst = _listener()
    proxy = "http://127.0.0.1:%d" % lst.getsockname()[1]
    os.environ["HTTPS_PROXY"] = os.environ["HTTP_PROXY"] = proxy
    try:
        ok, _ = notify.send("jsons://hooks.example.invalid/x", "T", "B", local_ok=True)
        assert not ok and not _accepted(lst)   # straight to the (unknown) host, never through the proxy
        # a proxy on the internet would pass the address check and hide the real destination: inside the guard
        # requests does not take any proxy from the environment, whatever its address
        with netguard.guarded({}):
            merged = requests.Session().merge_environment_settings("https://example.com/x", {}, None, None, None)
            assert not merged["proxies"].get("https") and not merged["proxies"].get("http")
            assert requests.utils.resolve_proxies(requests.Request("GET", "https://example.com/x").prepare(), {}) == {}
        # outside the guard requests still reads them as before (no change for the rest of the process)
        assert requests.utils.get_environ_proxies("https://example.com").get("https") == proxy
    finally:
        os.environ.pop("HTTPS_PROXY", None)
        os.environ.pop("HTTP_PROXY", None)
        lst.close()


def test_guard_covers_requests_smtplib_and_apprise_worker_threads(srv):
    s = srv()
    url = "http://127.0.0.1:%d/x" % s.port
    with netguard.guarded({}) as g:
        with pytest.raises(requests.ConnectionError):
            requests.get(url, timeout=3)
        with pytest.raises(OSError):
            smtplib.SMTP("127.0.0.1", s.port, timeout=3)
        # Apprise runs services in worker threads with a copy of the context: the guard goes with it
        ctx = contextvars.copy_context()
        with ThreadPoolExecutor(1) as ex:
            fut = ex.submit(ctx.run, requests.get, url, timeout=3)
            with pytest.raises(requests.ConnectionError):
                fut.result()
    assert g["refused"] == 3 and s.hits == []
    # an allowed host and port works, the same host on another port does not
    with netguard.guarded({"127.0.0.1": {s.port}}) as g:
        assert requests.get(url, timeout=3).status_code == 200
        with pytest.raises(requests.ConnectionError):
            requests.get("http://127.0.0.1:%d/x" % _free_port(), timeout=3)
    assert g["refused"] == 1


def test_outside_the_guard_nothing_changes(srv):
    s = srv()
    assert requests.get("http://127.0.0.1:%d/x" % s.port, timeout=3).status_code == 200
    socket.create_connection(("127.0.0.1", s.port), timeout=3).close()
    assert netguard._guard.get() is None


def test_unknown_names_are_not_counted_as_refused():
    with netguard.guarded({}) as g:
        with pytest.raises(requests.ConnectionError):
            requests.get("http://no-such-host.invalid/", timeout=3)
    assert g["refused"] == 0


def test_a_users_channel_has_no_local_servers(client, monkeypatch, srv):
    """local_ok=False: even a host written in the address must be public (a user's Discord or Telegram)."""
    s = srv()
    seen = {}
    real = netguard.guarded

    def spy(hosts=None):
        seen["hosts"] = hosts
        return real(hosts)
    monkeypatch.setattr(netguard, "guarded", spy)
    ok, _ = notify.send("discord://127.0.0.1:%d/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/" % s.port, "T", "B", local_ok=False)
    assert seen["hosts"] == {} and not ok and s.hits == []


def _free_port():
    t = socket.socket()
    t.bind(("127.0.0.1", 0))
    p = t.getsockname()[1]
    t.close()
    return p
