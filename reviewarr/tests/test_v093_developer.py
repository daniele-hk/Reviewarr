"""0.9.3: the measurements that only help to develop Reviewarr are off unless the container asks for them."""
import os
import subprocess
import sys

import pytest
from conftest import login, new_client, post
from reviewarr import system

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
ONLY_DEVELOPER = {"files", "counts", "memory", "uptime", "threads", "timings"}


def _guest(client, name):
    post(client, "/api/users", {"username": name, "password": "Passw0rd!x", "role": "user"})
    g = new_client(client)
    login(g, name, "Passw0rd!x")
    return g


def test_an_admin_sees_the_caches_and_nothing_else(client):
    assert system.MEASURING is False
    r = client.get("/api/system").json
    assert r["caches"] and r["measuring"] is False and not ONLY_DEVELOPER & set(r)


def test_nothing_is_recorded_or_downloadable_while_off(client):
    system.reset()
    client.get("/api/home")
    system.record_slow("GET /api/item", 0.9, 3, "admin")
    system.record_out("https://api.themoviedb.org/3/movie/1", 0.4, True)
    assert not system._req and not system._slow and not system._out
    assert client.get("/api/system/report").status_code == 404
    assert post(client, "/api/system/timings/reset").status_code == 404


@pytest.mark.parametrize("on", [False, True])
def test_the_numbers_stay_for_admins_whatever_the_switch(client, monkeypatch, on):
    monkeypatch.setattr(system, "MEASURING", on)
    g, nobody = _guest(client, "measured%d" % on), new_client(client)
    for path in ("/api/system", "/api/system/report"):
        assert nobody.get(path).status_code == 401 and g.get(path).status_code == 403
    assert post(nobody, "/api/system/timings/reset").status_code == 401
    assert post(g, "/api/system/timings/reset").status_code == 403


def test_the_developer_gets_the_numbers(client, monkeypatch):
    monkeypatch.setattr(system, "MEASURING", True)
    r = client.get("/api/system").json
    assert r["measuring"] is True and r["caches"] and ONLY_DEVELOPER <= set(r)
    assert client.get("/api/system/report").status_code == 200
    system.reset()


@pytest.mark.parametrize("value,on", [(None, False), ("", False), ("0", False), ("true", False), ("1", True)])
def test_only_the_container_turns_them_on(value, on, tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "REVIEWARR_DEVELOPER"}
    env["DATA_DIR"] = str(tmp_path)
    if value is not None:
        env["REVIEWARR_DEVELOPER"] = value
    out = subprocess.run([sys.executable, "-c", "from reviewarr import system; print(system.MEASURING)"], cwd=SRC, env=env,
                         capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == str(on), out.stderr[-500:]
