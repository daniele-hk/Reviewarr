"""0.8.7 Requests: users ask, admins (or users allowed to manage) approve / decline, only admins add
straight to Radarr / Sonarr; Me too; permissions, pause and quality per user; the queue followed after approval."""
import pytest

from conftest import OWNER, new_client, post
from test_v086_external import _guest, world  # noqa: F401  (the fixture: TMDB / MAL answers)
from reviewarr import arr, reqs, tmdb


@pytest.fixture()
def arrs(monkeypatch):
    added = []
    monkeypatch.setattr(arr, "configured", lambda app: True)
    monkeypatch.setattr(arr, "radarr_tmdb_ids", lambda: set())
    monkeypatch.setattr(arr, "_series_ids", lambda: [])
    monkeypatch.setattr(arr, "options", lambda app: ([{"id": 4, "name": "HD-1080p"}, {"id": 5, "name": "Ultra-HD"}], [{"path": "/media", "free": 1}]))
    monkeypatch.setattr(tmdb, "tv_tvdb", lambda tid: "8500" if str(tid) == "500" else "")

    def radarr_add(tmdb_id, profile, root, search):
        added.append(("radarr", tmdb_id, profile, root, None))
        return "Movie"

    def sonarr_add(tvdb_id, profile, root, search, anime=False, seasons=None):
        added.append(("sonarr", tvdb_id, profile, root, seasons))
        return "Show"
    monkeypatch.setattr(arr, "radarr_add", radarr_add)
    monkeypatch.setattr(arr, "sonarr_add", sonarr_add)
    return added


def _defaults(client, **kw):
    d = dict(reqs.DEFAULT_PERMS, **kw)
    assert post(client, "/api/users/discover", {"username": "", "defaults": d, "quality": {"show": {"profile": 4, "root": "/media"}}}).json["ok"]


def _second(client, name="friend"):
    assert post(client, "/api/users", {"username": name, "password": "Guest-word-123!", "role": "user"}).json["ok"]
    from conftest import login
    g = new_client(client)
    login(g, name, "Guest-word-123!")
    return g


# ---------------------------------------------------------------- the flow
def test_user_requests_admin_approves_with_the_users_quality(client, world, arrs):
    _defaults(client)
    g = _guest(client)
    page = g.get("/api/item?key=tmdb:tv:500").json
    assert page["dsc"]["arr"] is None and page["dsc"]["req"]["can"] is True and page["dsc"]["req"]["seasons"] == [1, 2]
    r = post(g, "/api/requests", {"key": "tmdb:tv:500", "seasons": [1]}).json
    assert r["ok"] and r["state"] == "pending"
    again = post(g, "/api/requests", {"key": "tmdb:tv:500"})
    assert again.status_code == 409
    pend = client.get("/api/requests?scope=pending").json["items"]
    assert pend[0]["title"] == "Night Shift" and pend[0]["owner"] == "guest" and pend[0]["what"] == "Show · seasons 1"
    assert any(n["kind"] == "request" for n in client.get("/api/notices").json.get("items", client.get("/api/notices").json.get("notices", [])))
    assert post(client, "/api/requests/%d/approve" % r["id"], {}).json["ok"]
    assert arrs == [("sonarr", 8500, 4, "/media", [1])]
    mine = g.get("/api/requests").json["items"]
    assert mine[0]["state"] == "approved" and mine[0]["decided_by"] == OWNER


def test_whole_show_when_every_season_is_chosen(client, world, arrs):
    _defaults(client, auto_show=True)
    g = _guest(client)
    r = post(g, "/api/requests", {"key": "tmdb:tv:500", "seasons": [1, 2]}).json
    assert r["state"] == "approved" and r["auto"]
    assert arrs == [("sonarr", 8500, 4, "/media", None)]   # whole series: the future seasons too


def test_wrong_seasons_are_refused(client, world, arrs):
    _defaults(client)
    g = _guest(client)
    for bad in ([9], ["x"], [0], "1", [True]):
        assert post(g, "/api/requests", {"key": "tmdb:tv:500", "seasons": bad}).status_code == 400, bad


def test_decline_with_a_reason_and_hide(client, world, arrs):
    _defaults(client)
    g = _guest(client)
    rid = post(g, "/api/requests", {"key": "tmdb:tv:500"}).json["id"]
    assert post(client, "/api/requests/%d/decline" % rid, {"reason": "  Too <b>big</b>  "}).json["ok"]
    mine = g.get("/api/requests").json["items"][0]
    assert mine["state"] == "declined" and mine["reason"] == "Too <b>big</b>"   # escaped by the page (esc)
    assert post(client, "/api/requests/%d/decline" % rid, {}).status_code == 409    # already answered
    assert post(g, "/api/requests/%d/approve" % rid, {}).status_code == 403          # not a manager
    assert post(g, "/api/requests/%d/hide" % rid, {}).json["ok"]
    assert g.get("/api/requests").json["items"] == []


def test_me_too_sorts_pending_and_cancel_is_only_for_the_owner(client, world, arrs, monkeypatch):
    _defaults(client)
    g = _guest(client)
    f = _second(client)
    rid = post(g, "/api/requests", {"key": "tmdb:tv:500"}).json["id"]
    assert post(f, "/api/requests/%d/cancel" % rid, {}).status_code == 404     # someone else's request
    assert post(g, "/api/requests/%d/vote" % rid, {}).status_code == 400       # your own
    assert post(f, "/api/requests/%d/vote" % rid, {}).json["votes"] == 1
    page = f.get("/api/item?key=tmdb:tv:500").json["dsc"]["req"]
    assert page["state"] == "pending" and page["voted"] and not page["mine"] and page["can"] is False
    assert post(g, "/api/requests/%d/cancel" % rid, {}).json["ok"]
    assert client.get("/api/requests?scope=pending").json["items"] == []


def test_others_names_only_with_see_others(client, world, arrs):
    _defaults(client, see_others=False)
    g = _guest(client)
    f = _second(client)
    post(g, "/api/requests", {"key": "tmdb:tv:500"})
    assert f.get("/api/requests?scope=all").status_code == 403
    assert "by" not in f.get("/api/item?key=tmdb:tv:500").json["dsc"]["req"]


# ---------------------------------------------------------------- who may do what
def test_admins_add_straight_away_never_request(client, world, arrs):
    j = client.get("/api/item?key=tmdb:tv:500").json["dsc"]
    assert j["arr"] and j["req"]["can"] is False
    assert post(client, "/api/requests", {"key": "tmdb:tv:500"}).status_code == 400


def test_users_cannot_add_straight_to_radarr_or_sonarr(client, world, arrs):
    g = _guest(client)
    for app in ("radarr", "sonarr"):
        assert post(g, "/api/%s/add" % app, {"id": 1, "profile": 4, "root": "/media"}).status_code == 403
        assert g.get("/api/%s/options" % app).status_code == 403
    assert arrs == []


def test_permissions_refuse(client, world, arrs):
    _defaults(client, show=False)
    g = _guest(client)
    assert post(g, "/api/requests", {"key": "tmdb:tv:500"}).status_code == 403
    _defaults(client)
    assert post(client, "/api/users/discover", {"username": "guest", "paused": 7}).json["paused"] is True
    assert g.get("/api/item?key=tmdb:tv:500").json["dsc"]["req"]["paused"] is True
    assert post(g, "/api/requests", {"key": "tmdb:tv:500"}).status_code == 403
    assert post(client, "/api/users/discover", {"username": "guest", "paused": ""}).json["paused"] is False
    assert post(g, "/api/requests", {"key": "tmdb:tv:500"}).json["ok"]


def test_blocked_titles_cannot_be_requested(client, world, arrs):
    _defaults(client)
    assert post(client, "/api/discover/block", {"key": "tmdb:tv:500"}).json["ok"]
    g = _guest(client)
    assert g.get("/api/item?key=tmdb:tv:500").json["dsc"]["req"]["can"] is False
    assert post(g, "/api/requests", {"key": "tmdb:tv:500"}).status_code == 403


def test_answering_needs_manage(client, world, arrs):
    _defaults(client)
    g = _guest(client)
    f = _second(client)
    rid = post(g, "/api/requests", {"key": "tmdb:tv:500"}).json["id"]
    for path in ("/api/requests/%d/approve" % rid, "/api/requests/%d/decline" % rid):
        assert post(f, path, {}).status_code == 403
    for path in ("/api/requests?scope=pending", "/api/requests/stats", "/api/requests/options", "/api/requests/user?u=guest"):
        assert f.get(path).status_code == 403
    assert post(client, "/api/users/discover", {"username": "friend", "perms": dict(reqs.DEFAULT_PERMS, manage=True)}).json["own"]
    assert f.get("/api/requests?scope=pending").json["items"][0]["owner"] == "guest"
    assert post(f, "/api/requests/%d/approve" % rid, {}).json["ok"]


def test_only_admins_change_permissions(client, world, arrs):
    g = _guest(client)
    assert g.get("/api/users/discover").status_code == 403
    assert post(g, "/api/users/discover", {"username": "guest", "perms": dict(reqs.DEFAULT_PERMS, auto_show=True)}).status_code == 403
    assert post(g, "/api/users/discover", {"username": "", "defaults": dict(reqs.DEFAULT_PERMS, auto_show=True)}).status_code == 403
    assert reqs.perms("guest")["auto_show"] is False
    assert post(client, "/api/users/discover", {"username": OWNER, "perms": {}}).status_code == 400   # admins have everything
    assert post(client, "/api/users/discover", {"username": "guest", "paused": "soon"}).status_code == 400


def test_anonymous_gets_401(client):
    a = client.application.test_client()
    csrf = a.get("/api/auth/status").json["csrf"]
    for m, path in (("get", "/api/requests"), ("post", "/api/requests"), ("post", "/api/requests/1/approve"), ("post", "/api/requests/1/vote"),
                    ("get", "/api/users/discover"), ("get", "/api/requests/stats")):
        r = getattr(a, m)(path, json={}, headers={"X-CSRF-Token": csrf})
        assert r.status_code == 401, path


def test_deleting_a_user_forgets_their_requests(client, world, arrs):
    _defaults(client)
    g = _guest(client)
    rid = post(g, "/api/requests", {"key": "tmdb:tv:500"}).json["id"]
    reqs.forget_user("guest")
    assert reqs.get(rid) is None


# ---------------------------------------------------------------- after approval
def test_queue_then_arrived_notifies_requester_and_me_too(client, world, arrs, monkeypatch):
    _defaults(client, auto_show=True)
    g = _guest(client)
    f = _second(client)
    rid = post(g, "/api/requests", {"key": "tmdb:tv:500"}).json["id"]
    post(f, "/api/requests/%d/vote" % rid, {})
    status = {8500: {"has_file": False, "size": 10, "seasons": {1: (0, 2), 2: (0, 1)}, "queue": {"pct": 40, "left": "about 5 min"}}}
    monkeypatch.setattr(arr, "request_status", lambda app: status if app == "sonarr" else {})
    reqs.poll(force=True)
    assert g.get("/api/requests").json["items"][0]["state"] == "dl" and g.get("/api/requests").json["items"][0]["pct"] == 40
    status[8500] = {"has_file": True, "size": 3 * 10 ** 9, "seasons": {1: (2, 2), 2: (1, 1)}, "queue": None}
    reqs.poll(force=True)
    assert reqs.get(rid)["state"] == "available" and reqs.get(rid)["size"] == 3 * 10 ** 9
    from reviewarr import notify
    assert any(n["title"].startswith("Downloaded") for n in notify.notices("friend")[0])
    st = client.get("/api/requests/stats").json
    assert st["arrived"] == 1 and st["users"][0]["user"] == "guest" and st["users"][0]["size"] == 3 * 10 ** 9


def test_timeleft_reads_radarr_times():
    assert arr._timeleft("01:20:05") == "about 1 h 20 min" and arr._timeleft("00:07:00") == "about 7 min"
    assert arr._timeleft("1.02:00:00") == "about 26 h 0 min" and arr._timeleft("") == "" and arr._timeleft("x") == ""


def test_approve_anyway_a_declined_request(client, world, arrs):
    """0.8.7 step 3: Request center › Declined has Approve anyway (managers only); the reason goes."""
    _defaults(client)
    g = _guest(client)
    rid = post(g, "/api/requests", {"key": "tmdb:tv:500"}).json["id"]
    assert post(client, "/api/requests/%d/decline" % rid, {"reason": "no"}).json["ok"]
    assert post(g, "/api/requests/%d/approve" % rid, {}).status_code == 403
    assert post(client, "/api/requests/%d/approve" % rid, {}).json["state"] == "approved"
    mine = g.get("/api/requests").json["items"][0]
    assert mine["state"] == "approved" and mine["reason"] == "" and arrs
    assert post(client, "/api/requests/%d/approve" % rid, {}).status_code == 409    # only once
