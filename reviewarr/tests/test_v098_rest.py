"""0.9.8, security: the event log, the files of older versions, updates, the publication and the guides, second round."""
import os
import re
import shutil
import stat
import subprocess
import sys
import threading

import pytest

import app as appmod
from conftest import OWNER, post
from reviewarr import care, library, logs, plex, ratesync, scheduler, system, updates
from reviewarr.db import db
from reviewarr.settings import load_settings, update_section
from test_v0818_import import _guest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _read(*p):
    with open(os.path.join(REPO, *p), encoding="utf-8") as f:
        return f.read()


def _last(n=1):
    return logs.query(limit=n)


# ---------------------------------------------------------------- the event log
def test_a_job_that_breaks_leaves_a_line_and_not_a_flood(client, monkeypatch):
    monkeypatch.setattr(scheduler, "_told", {}, raising=False)

    class Stop(Exception):
        pass

    def broken():
        raise RuntimeError("the disk is full")
    n, me, real = [0], threading.get_ident(), scheduler.time.sleep

    def nap(s):
        if threading.get_ident() != me:   # time.sleep is everybody's: a job left by an earlier test took the third turn, and the loop never ended (the CI stood still for 50 minutes)
            return real(s)
        n[0] += 1
        if n[0] == 3:
            raise Stop
    monkeypatch.setattr(scheduler, "media_configured", lambda: False)
    monkeypatch.setattr(scheduler, "_ratings", broken)
    for name in ("scheduler_tick", "tmdb_refresh", "tautulli_tick", "tracearr_tick", "daily_cleanup", "tidy_memory"):
        monkeypatch.setattr(scheduler, name, lambda *a, **k: None)
    monkeypatch.setattr(scheduler.backups, "backup_tick", lambda: None)
    for mod, name in (("notify", "tick"), ("tmdb", "flush_meta"), ("colls", "tick"), ("likeness", "tick"), ("news", "tick"), ("trailers", "warm_tick"),
                      ("reqs", "tick"), ("reqlists", "tick"), ("care", "tick"), ("medialinks", "expire_silo")):
        monkeypatch.setattr("reviewarr.%s.%s" % (mod, name), lambda *a, **k: None)
    monkeypatch.setattr(scheduler.time, "sleep", nap)
    with pytest.raises(Stop):
        scheduler._loop()
    said = [e for e in _last(50) if "the disk is full" in e["msg"]]
    assert len(said) == 1 and said[0]["level"] == "error" and "test_v098_rest.broken" in said[0]["msg"]


def test_the_paused_jobs_keep_their_name():
    j = scheduler._unless("tmdb", scheduler.tmdb_refresh, 25)
    assert scheduler._name(j) == "tmdb.tmdb_refresh"


def test_every_line_has_a_level_the_page_can_show(client):
    src = os.path.join(REPO, "reviewarr", "src", "reviewarr")
    for f in os.listdir(src):
        if f.endswith(".py") and f not in ("tracearr.py", "logs.py"):
            with open(os.path.join(src, f), encoding="utf-8") as h:
                text = h.read()
            assert '"warning")' not in text and '"warning", user' not in text, f
    logs.log("security", "Something to look at", "warning")
    assert _last()[0]["level"] == "warn" and logs.query(level="warn", limit=1)[0]["msg"] == "Something to look at"


def test_another_server_at_the_address_is_among_the_warnings(client, monkeypatch):
    monkeypatch.setitem(library.lib, "machine", "")
    update_section("integrations", plex_url="http://192.168.1.5:32400")
    try:
        assert plex.same_server("ab" * 20) and not plex.same_server("cd" * 20)
        assert _last()[0]["level"] == "warn"
    finally:
        update_section("integrations", plex_url="")
        update_section("plexserver", at="", id="", other="")


def test_what_an_admin_chooses_leaves_a_line(client, monkeypatch):
    before = {k: dict(load_settings()[k]) for k in ("tautulli", "tracearr", "radarr_add")}
    try:
        assert post(client, "/api/tautulli/config", {"user_id": "", "scan_on_new": True}).json["ok"] and "Tautulli settings changed" in _last()[0]["msg"]
        assert post(client, "/api/tracearr/config", {"user_id": "", "scan_on_new": True}).json["ok"] and "Tracearr settings changed" in _last()[0]["msg"]
        assert post(client, "/api/radarr/add-settings", {"profile": 7, "root": "/films"}).json["ok"] and "/films" in _last()[0]["msg"]
    finally:
        for k, v in before.items():
            update_section(k, **v)
    monkeypatch.setattr(care, "plans", lambda: {"radarr:1": {"due": "2020-01-01"}})
    monkeypatch.setattr(care, "find", lambda ref: {"ref": ref, "title": "Heat", "year": 1995, "kind": "movie", "app": "radarr", "seasons": []})
    monkeypatch.setattr(care, "_put_plan", lambda *a, **k: None)
    from datetime import date, timedelta
    day = (date.today() + timedelta(days=9)).isoformat()
    assert care.move_date("second", "radarr:1", day) is None
    m = _last()[0]["msg"]
    assert "Heat" in m and day in m and "2020-01-01" in m and "second" in m


def test_the_scans_say_who_changed_them(client):
    was = dict(load_settings()["schedule"])
    try:
        assert post(client, "/api/settings/schedule", {"enabled": False, "mode": "24h", "servers": [], "include_episodes": True}).json["ok"]
        e = _last()[0]
        assert "Library scans changed" in e["msg"] and e["user"] == OWNER
    finally:
        update_section("schedule", **was)


def test_the_log_does_not_say_what_somebody_watches(client, monkeypatch):
    from reviewarr import watchmark
    g = _guest(client)
    monkeypatch.setattr(watchmark, "mark", lambda who, item, on: [{"ok": True, "name": "Plex"}])
    key = next(k for k, i in library.lib["items"].items() if i["level"] == "movie")
    assert post(g, "/api/watchmark", {"key": key, "watched": True}).json["ok"]
    m = _last()[0]["msg"]
    assert "guest" in m and "Plex" in m and library.lib["items"][key]["title"] not in m


def test_the_text_of_an_error_is_one_line():
    try:
        raise ValueError("first\n2026-01-01 [ERROR] made up\r\x1b[2Jend")
    except ValueError as e:
        said = appmod._what(e)
    assert "made up" in said and not re.search(r"[\x00-\x1f]", said)


# ---------------------------------------------------------------- files
@pytest.mark.skipif(sys.platform == "win32", reason="permissions of the files: on Linux")
def test_the_databases_of_older_versions_are_closed_to_the_others(client):
    from reviewarr.util import DB_PATH
    os.chmod(DB_PATH, 0o644)
    appmod._for_the_app_alone()
    assert stat.S_IMODE(os.stat(DB_PATH).st_mode) == 0o640


def test_starting_looks_at_the_databases(monkeypatch):
    done = []
    with monkeypatch.context() as m:
        m.setattr(appmod.os, "lstat", lambda p: type("S", (), {"st_mode": stat.S_IFREG | 0o644})())
        m.setattr(appmod.os, "chmod", lambda p, mode: done.append((os.path.basename(p), mode)))
        appmod._for_the_app_alone()
    assert {("reviews.db", 0o640), ("history.db", 0o640), ("logs.db", 0o640), ("reviews.db-wal", 0o640)} <= set(done)
    assert "_for_the_app_alone()" in _read("reviewarr", "src", "app.py").split("def startup():")[1][:200]


def test_a_ratings_file_that_stays_is_tried_again(client, monkeypatch):
    from conftest import OWNER_PW
    from reviewarr import leavers
    _guest(client)
    ratesync.store("guest", b"Name,Year,Rating\nHeat,1995,8\n", "a.csv")
    path, real = ratesync.path_of("guest"), os.remove

    def stuck(p, *a, **k):
        if os.path.abspath(p) == os.path.abspath(path):
            raise PermissionError("busy")
        return real(p, *a, **k)
    with monkeypatch.context() as m:
        m.setattr(os, "remove", stuck)
        with pytest.raises(OSError):
            ratesync.forget("guest")
        assert post(client, "/api/users/delete", {"username": "guest", "password": OWNER_PW}).json["ok"]
        with db() as c:
            assert c.execute("SELECT 1 FROM leavers WHERE username = 'guest'").fetchone()        # not finished: tried again every day
    leavers.tick()
    assert not os.path.exists(path)


def test_the_page_says_when_the_file_was_not_removed(client, monkeypatch):
    def stuck(who):
        raise PermissionError("busy")
    monkeypatch.setattr(ratesync, "remove", stuck)
    r = post(client, "/api/tools/remove", {})
    assert r.status_code == 500 and "data folder" in r.json["msg"]


# ---------------------------------------------------------------- the report and the updates
def test_the_report_names_nobody(monkeypatch):
    p = system._path
    assert p("https://api.trakt.tv/users/daniela/watchlist") == "/users/{...}/watchlist"
    assert p("https://api.mdblist.com/lists/daniela/my-best-films/items") == "/lists/{...}/{...}/items"
    assert "Godfather" not in p("https://en.wikipedia.org/wiki/The_Godfather_(film_series)")
    assert p("https://api.themoviedb.org/3/movie/12345/credits?api_key=x") == "/3/movie/{id}/credits"
    from reviewarr import activity
    monkeypatch.setattr(activity, "table", lambda: [{"id": "tmdb", "state": "paused", "paused": {"at": "2026-01-01", "by": "daniela"}}, {"id": "mal", "paused": None}])
    assert [r["paused"] for r in system._background()] == [True, False]


@pytest.mark.parametrize("behind", [3, 49, 50, 60, 120])
def test_a_build_far_behind_is_told_how_far(monkeypatch, behind):
    shas = ["%040x" % (0xabc0000 + i) for i in range(400)]
    monkeypatch.setattr(updates, "COMMIT", shas[behind])

    def get(path):
        if path.startswith("/actions"):
            return {"workflow_runs": [{"head_sha": shas[0]}]}
        page = int((re.search(r"&page=(\d+)", path) or [0, 1])[1])
        return [{"sha": s, "commit": {"message": "x", "committer": {"date": "2026-01-01"}}} for s in shas[(page - 1) * 50:page * 50]]
    monkeypatch.setattr(updates, "_get", get)
    assert updates._develop()[1] == behind


def test_a_build_that_is_not_found_is_never_up_to_date(client, monkeypatch):
    monkeypatch.setattr(updates, "COMMIT", "f" * 40)
    monkeypatch.setattr(updates, "CHANNEL", "develop")
    asked = []

    def get(path):
        asked.append(path)
        return {"workflow_runs": [{"head_sha": "a" * 40}]} if path.startswith("/actions") else [{"sha": "%040x" % i, "commit": {}} for i in range(50)]
    monkeypatch.setattr(updates, "_get", get)
    assert "not among the last" in updates.check() and len(asked) <= 8
    assert "not among the last" in client.get("/api/system/updates").json["error"]


# ---------------------------------------------------------------- the publication
def test_nothing_unchecked_takes_part_in_a_release():
    w = _read(".github", "workflows", "build.yml")
    assert "pip install --upgrade" not in w and "--require-hashes -r src/requirements.txt -r tests/requirements.txt" in w
    blocks = [b for b in re.split(r"\n(?=[a-zA-Z#])", _read("reviewarr", "tests", "requirements.txt")) if not b.startswith("#")]
    assert len(blocks) > 20 and all(re.match(r"[A-Za-z0-9._-]+==", b) and "--hash=sha256:" in b for b in blocks)
    caches = re.findall(r"cache-(?:from|to): *(.*)", w)
    assert len(caches) == 4 and all("refs/heads/develop" in c and c.split("}}")[0].strip().endswith("|| ''") for c in caches)
    assert "/reviewarr/tests" in _read(".github", "dependabot.yml")


def test_a_waiting_release_is_not_taken_away_by_develop():
    group = re.search(r"\n  group: (.*)", _read(".github", "workflows", "build.yml")).group(1)
    assert "'publish-stable'" in group and "'publish-develop'" in group and "'publish'" not in group


def test_what_is_published_is_looked_at_every_week():
    w = _read(".github", "workflows", "weekly.yml")
    assert "schedule:" in w and "pip_audit" in w and "apt-get" in w and ": write" not in w
    assert re.search(r"permissions:\n  contents: read\n", w) and all(re.search(r"@[0-9a-f]{40}", u) for u in re.findall(r"uses: (.*)", w))


# ---------------------------------------------------------------- the guides
def test_the_guides_agree_on_the_proxy_and_the_first_start():
    help_, nginx, readme = _read("reviewarr", "src", "static", "help.html"), _read("reviewarr", "deploy", "nginx", "reviewarr.conf"), _read("README.md")
    assert "address or network" not in help_ and "docker network inspect" in nginx
    assert "never changes or deletes anything" not in help_
    steps = readme[readme.index("### Docker Compose"):readme.index("### Unraid")]
    assert steps.index("127.0.0.1:8099:8099") < steps.index("docker compose up")


# ---------------------------------------------------------------- the filter of the container's traffic
FAKE = r'''#!/bin/bash
# a small iptables: a folder for each program, a file for each chain
set -u
d="${FAKE_DIR:?}/$(basename "$0")"; mkdir -p "$d"; [ -f "$d/DOCKER-USER" ] || : > "$d/DOCKER-USER"
[ "$1" = -w ] && shift
op=$1; chain=$2; shift 2
if [ -n "${FAKE_REFUSE:-}" ] && [[ " $* " == *"$FAKE_REFUSE"* ]]; then exit 2; fi
case "$op" in
  -N) [ ! -e "$d/$chain" ] || exit 1; : > "$d/$chain" ;;
  -F) : > "$d/$chain" ;;
  -X) if grep -qE -- "-j $chain\$" "$d/DOCKER-USER"; then exit 1; fi; unlink "${d:?}/${chain:?}" ;;
  -L) [ -e "$d/$chain" ] ;;
  -S) [ -e "$d/$chain" ] || exit 1; sed "s/^/-A $chain /" "$d/$chain" ;;
  -A) [ -e "$d/$chain" ] || exit 1; echo "$*" >> "$d/$chain" ;;
  -I) shift; { echo "$*"; cat "$d/$chain"; } > "$d/tmp"; mv "$d/tmp" "$d/$chain" ;;
  -D) grep -vxF -- "$*" "$d/$chain" > "$d/tmp"; mv "$d/tmp" "$d/$chain" ;;
esac
'''


def _bash():
    if sys.platform == "win32":
        p = os.path.join(os.environ.get("ProgramFiles", "C:/Program Files"), "Git", "usr", "bin", "bash.exe")
        return p if os.path.exists(p) else None
    return shutil.which("bash")


@pytest.fixture()
def egress(tmp_path):
    if not _bash():
        pytest.skip("no bash")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for name, text in (("iptables", FAKE), ("ip6tables", FAKE), ("id", "#!/bin/bash\necho 0\n"), ("docker", "#!/bin/bash\nexit 0\n")):
        (bin_ / name).write_bytes(text.encode())
        os.chmod(bin_ / name, 0o755)
    state = tmp_path / "state"
    script = os.path.join(REPO, "reviewarr", "deploy", "docker-egress.sh").replace("\\", "/")
    first = str(bin_) if sys.platform != "win32" else "/" + str(bin_).replace("\\", "/").replace(":", "", 1)

    def run(*args, **env):
        return subprocess.run([_bash(), "-c", 'export PATH="$FIRST:/usr/bin:/bin:$PATH"; exec bash "$@"', "x", script, *args], capture_output=True, text=True, timeout=60,
                              env=dict(os.environ, FIRST=first, FAKE_DIR=str(state).replace("\\", "/"), **env))

    def rules(prog="iptables"):
        d = state / prog
        return {f.name: f.read_text().splitlines() for f in sorted(d.iterdir()) if f.is_file()} if d.exists() else {}
    run.rules = rules
    return run


GOOD = ("--subnet", "172.30.0.0/24", "--allow", "192.168.1.20", "--allow", "192.168.1.21:7878", "--dns", "192.168.1.1")


def _in_use(rules):
    jumps = [x.split("-j ")[1] for x in rules["DOCKER-USER"]]
    assert len(jumps) == 1 and set(rules) == {"DOCKER-USER", jumps[0]}
    return rules[jumps[0]]


def test_a_wrong_address_leaves_the_filter_as_it_was(egress):
    r = egress(*GOOD)
    assert r.returncode == 0, r.stderr
    was = egress.rules()
    assert any("192.168.1.20 -j RETURN" in x for x in _in_use(was))
    for bad in (("--subnet", "172.30.0.0/24", "--allow", "192.168.1.300"), ("--subnet", "172.30.0.0/99"), ("--subnet", "172.30.0.0/24", "--dns", "192.168.01.1"),
                ("--subnet", "172.30.0.0/24", "--allow", "192.168.1.4:70000"), ("--subnet", "172.30.0.0/24", "--subnet6", "fd00:30::/200")):
        r = egress(*bad)
        assert r.returncode != 0 and egress.rules() == was, bad
    r = egress("--subnet", "172.30.0.0/24", "--allow", "192.168.1.99", FAKE_REFUSE="198.18.0.0/15")       # refused half way
    assert r.returncode != 0 and "nothing was changed" in r.stderr and egress.rules() == was


def test_the_filter_is_applied_again_and_taken_away(egress):
    assert egress(*GOOD).returncode == 0
    first = _in_use(egress.rules())
    assert egress(*GOOD, "--subnet6", "fd00:30::/64").returncode == 0
    assert _in_use(egress.rules()) == first and _in_use(egress.rules("ip6tables"))
    assert egress(*GOOD).returncode == 0 and _in_use(egress.rules()) == first
    assert egress("--remove").returncode == 0
    assert egress.rules() == {"DOCKER-USER": []} and egress.rules("ip6tables") == {"DOCKER-USER": []}


def test_a_first_start_that_fails_says_the_filter_is_off(egress):
    r = egress(*GOOD, FAKE_REFUSE="198.18.0.0/15")
    assert r.returncode != 0 and "NOT active" in r.stderr and egress.rules() == {"DOCKER-USER": []}
