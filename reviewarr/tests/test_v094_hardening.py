"""0.9.4: what the independent security review led to: invite links behind a proxy, one address per cached picture, the
size of the picture caches, the words left in the browser after signing out, and the nginx example."""
import os
import re
import shutil
import subprocess  # nosec B404 (node runs our own file)

import pytest

import app as appmod
from conftest import OWNER, OWNER_PW
from reviewarr import arr, invites, system, tracearr, util

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    return open(os.path.join(APP, *parts), encoding="utf-8").read()



# ---------------------------------------------------------------- invite links
@pytest.mark.parametrize("headers,start", [({}, "http://localhost/#/invite/"),
                                           ({"X-Forwarded-Proto": "https"}, "https://localhost/#/invite/"),
                                           ({"X-Forwarded-Proto": "javascript"}, "http://localhost/#/invite/")])
def test_an_invite_link_has_the_scheme_the_visitor_uses(client, headers, start):
    t = client.get("/api/auth/status").json["csrf"]
    r = client.post("/api/users/invite", json={"username": OWNER, "password": OWNER_PW}, headers=dict(headers, **{"X-CSRF-Token": t}))
    assert r.status_code == 200 and r.json["link"].startswith(start)


def test_imported_people_get_the_same_address(client, monkeypatch):
    seen = []
    monkeypatch.setattr(tracearr, "tracearr_on", lambda: True)
    monkeypatch.setattr(invites, "import_people", lambda admin, picks, email, base: seen.append(base) or [])
    t = client.get("/api/auth/status").json["csrf"]
    r = client.post("/api/users/tracearr-import", json={"people": [{"id": "x"}], "password": OWNER_PW},
                    headers={"X-Forwarded-Proto": "https", "X-CSRF-Token": t})
    assert r.json["ok"] and seen == ["https://localhost"]


# ---------------------------------------------------------------- pictures
GOOD = ("https://artworks.thetvdb.com/banners/v4/series/1-2/posters/5f.a_b.jpg", "https://artworks.thetvdb.com/banners/posters/1-2.jpg",
        "https://artworks.thetvdb.com/banners/x.png", "https://assets.fanart.tv/fanart/movies/12/moviebanner/a-5.2.jpg",
        "https://image.tmdb.org/t/p/w780/abc.jpg")


@pytest.mark.parametrize("url", GOOD)
def test_real_picture_addresses_still_pass(url):
    assert arr.ART_HOSTS.fullmatch(url)


@pytest.mark.parametrize("path", ["a/../posters/x.jpg", "../x.jpg", "./posters/x.jpg", "posters//x.jpg", "/posters/x.jpg", "posters/.x.jpg", "posters/é.jpg"])
@pytest.mark.parametrize("host", ["artworks.thetvdb.com/banners/", "assets.fanart.tv/fanart/"])
def test_one_picture_has_one_address(client, monkeypatch, host, path):
    monkeypatch.setattr(util, "urlopen", lambda *a, **k: pytest.fail("asked the other site"))
    assert client.get("/api/arr-img", query_string={"u": "https://" + host + path}).status_code == 404


def test_many_new_pictures_do_not_wait_for_the_hourly_check(monkeypatch, tmp_path):
    runs = []
    monkeypatch.setattr(system, "cap_sizes", lambda: runs.append(1))
    monkeypatch.setattr(system, "prune", lambda: None)
    monkeypatch.setattr(system, "CAP_AFTER", 1000)
    monkeypatch.setitem(system._capped, "at", __import__("time").time())
    monkeypatch.setitem(util.saved, "bytes", 0)
    util.write_file(str(tmp_path / "a.img"), b"x" * 900)
    system.tick()
    assert runs == []
    util.write_file(str(tmp_path / "b.img"), b"x" * 900)
    system.tick()
    system.tick()
    assert runs == [1]   # once, then the count starts again


# ---------------------------------------------------------------- signing out
def test_signing_out_forgets_the_impressions_on_the_device():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    fn = re.search(r"function impForget\(\) \{.*?\n\}\n", _read("src", "static", "notes.js"), re.S).group(0)
    js = """const m = { "rv-imp:a:1": "x", "rv-imp:b:2": "y", "rv.look": "z" };
      const localStorage = new Proxy(m, { get: (t, k) => k === "removeItem" ? (n => { delete t[n]; }) : t[k] });
      %s impForget(); console.log(Object.keys(m).join());""" % fn
    out = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)  # nosec B603
    assert out.stdout.strip() == "rv.look", out.stderr
    logout = re.search(r"async function logout\(\) \{.*\}", _read("src", "static", "app.js")).group(0)
    assert logout.index("impForget()") < logout.index("refreshAuth()")


# ---------------------------------------------------------------- the nginx example
NGINX = _read("deploy", "nginx", "reviewarr-locations.conf")


def test_the_upload_limits_of_nginx_are_the_ones_of_the_app():
    sizes = {p: int(mb) * 1024 * 1024 for p, mb in re.findall(r"location = (\S+) \{\s+client_max_body_size (\d+)m;", NGINX)}
    assert sizes == appmod.UPLOADS
    assert "client_max_body_size %dk;" % (appmod.SMALL_BODY // 1024) in NGINX


def test_nginx_limits_the_requests_that_check_a_password():
    rx = re.compile(re.search(r"location ~ (\S+) \{\s+limit_req zone=rv_sensitive", NGINX).group(1))
    posts = {r.rule for r in appmod.app.url_map.iter_rules() if "POST" in r.methods and rx.search(r.rule)}
    assert posts == {"/api/users", "/api/users/password", "/api/users/set-password", "/api/users/delete", "/api/users/role",
                     "/api/users/reset-mfa", "/api/users/invite", "/api/users/tracearr-import", "/api/users/media/unlink",
                     "/api/mfa/setup", "/api/mfa/enable", "/api/mfa/disable", "/api/mfa/recovery", "/api/security/reveal",
                     "/api/me/ai/key", "/api/me/media/jellyfin", "/api/me/media/emby"}
    assert "zone=rv_sensitive:" in _read("deploy", "nginx", "reviewarr.conf")


# ---------------------------------------------------------------- the Tailscale companion
def test_the_tailscale_companion_is_ready_to_install():
    import xml.etree.ElementTree as ET  # nosec B405 (our own files)
    r = ET.fromstring(_read("deploy", "tailscale", "reviewarr-tailscale.xml"))
    assert "--security-opt=no-new-privileges" in r.findtext("ExtraParams")
    assert "no-new-privileges:true" in _read("deploy", "tailscale", "docker-compose.yml")
    assert r.findtext("Privileged") == "false" and r.findtext("Network") == "container:reviewarr"
    for tag, end in (("TemplateURL", "reviewarr/deploy/tailscale/reviewarr-tailscale.xml"), ("Icon", "reviewarr/assets/icon-tailscale.png")):
        assert r.findtext(tag) == "https://raw.githubusercontent.com/daniele-hk/reviewarr/main/" + end
        assert os.path.exists(os.path.join(os.path.dirname(APP), *end.split("/")))
    empty = [c.get("Target") for c in r.iter("Config") if not (c.text or "").strip()]
    assert empty == ["TS_AUTHKEY"]   # the only empty field, and it may stay empty
    assert next(c for c in r.iter("Config") if c.get("Target") == "TS_AUTHKEY").get("Required") == "false"
