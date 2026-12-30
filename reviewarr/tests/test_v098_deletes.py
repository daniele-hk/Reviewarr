"""0.9.8, security: what is deleted is what was shown or decided, and never on missing or old data."""
import json
import threading
from datetime import date, datetime, timedelta, timezone

import pytest

from conftest import OWNER, OWNER_PW, new_client, post
from test_v087_requests import _defaults, arrs  # noqa: F401
from test_v086_external import _guest, world as titles  # noqa: F401
from test_v089_care import _link, _request, _setup, world  # noqa: F401
from reviewarr import arr, care, filedelete, reqs
from reviewarr.db import db
from reviewarr.library import lib

SHOW = {"id": 70, "tvdbId": 8500, "title": "Night Shift", "path": "/tv/Night Shift", "seasons": [{"seasonNumber": n} for n in (1, 2)]}


# ---------------------------------------------------------------- the title page
@pytest.fixture()
def sonarr(client, monkeypatch):
    gone = []
    monkeypatch.setitem(lib["items"]["200"], "tvdb", "8500")
    monkeypatch.setattr(arr, "configured", lambda app: True)
    monkeypatch.setattr(arr, "options", lambda app: ([], []))
    monkeypatch.setattr(arr, "care_status", lambda app: {})
    st = {"series": dict(SHOW)}
    monkeypatch.setattr(arr, "_get", lambda app, path, **k: [st["series"]] if path == "series" else [])
    monkeypatch.setattr(arr, "sonarr_delete", lambda sid, seasons=None, exclude=False: gone.append((sid, seasons)))
    care._status_cache["val"] = None
    filedelete.set_enabled(True, OWNER)
    yield st, gone
    care._status_cache["val"] = None


def _delete(client, **kw):
    return post(client, "/api/title/delete", dict({"key": "200", "expect": {"app": "sonarr", "id": 70}}, **kw))   # what the window showed


def test_a_season_sonarr_does_not_have_never_means_the_whole_series(client, sonarr):
    _st, gone = sonarr
    for seasons in ([9], ["1"], [1, 9], [True], [1.5], "1", {"0": 1}):
        assert _delete(client, seasons=seasons).status_code == 400, seasons
    assert not gone
    assert _delete(client, seasons=[2]).json["ok"] and gone == [(70, [2])]
    assert _delete(client, seasons=[]).json["ok"] and gone[-1] == (70, None)


def test_only_the_title_the_window_showed_is_deleted(client, sonarr):
    st, gone = sonarr
    shown = client.get("/api/title/files?key=200").json
    assert shown["id"] == 70 and shown["title"] == "Night Shift"
    st["series"] = dict(SHOW, id=71)   # another one meanwhile
    r = _delete(client, expect={"app": shown["app"], "id": shown["id"]})
    assert r.status_code == 400 and not gone
    st["series"] = dict(SHOW)
    assert _delete(client, expect={"app": "sonarr", "id": 70}).json["ok"] and gone == [(70, None)]


def test_a_season_stops_being_monitored_before_its_files_go(monkeypatch):
    done = []
    monkeypatch.setattr(arr, "_get", lambda app, path, **k: [{"id": 1, "seasonNumber": 1}] if path == "episodefile" else {"seasons": [{"seasonNumber": 1, "monitored": True}]})
    monkeypatch.setattr(arr, "_send", lambda app, method, path, data=None, **k: done.append(method))
    arr.sonarr_delete(5, [1])
    assert done == ["PUT", "DELETE"]


def test_a_delete_that_gave_an_error_but_happened_is_written_down(monkeypatch):
    def slow(*a, **k):
        raise TimeoutError()
    monkeypatch.setattr(arr, "_send", slow)
    monkeypatch.setattr(arr, "_gone", lambda app, path: True)
    arr.radarr_delete(1)
    monkeypatch.setattr(arr, "_gone", lambda app, path: False)
    with pytest.raises(TimeoutError):
        arr.radarr_delete(1)


# ---------------------------------------------------------------- requests
def test_a_title_radarr_has_already_never_joins_library_care(client, titles, arrs, monkeypatch):  # noqa: F811
    _defaults(client)
    g = _guest(client)
    rid = post(g, "/api/requests", {"key": "tmdb:tv:500", "seasons": [1]}).json["id"]
    monkeypatch.setattr(arr, "_series_ids", lambda: [(8500, 500)])   # an admin added it by hand meanwhile
    r = post(client, "/api/requests/%d/approve" % rid, {}).json
    assert r["ok"] and reqs.get(rid)["state"] == "available" and not reqs.get(rid)["arr_id"] and not arrs


def test_an_error_that_says_already_is_checked(client, titles, arrs, monkeypatch):  # noqa: F811
    _defaults(client)
    g = _guest(client)
    rid = post(g, "/api/requests", {"key": "tmdb:tv:500", "seasons": [1]}).json["id"]

    def refuse(*a, **k):
        raise ValueError("Sonarr refused it (HTTP 400): already added")
    monkeypatch.setattr(arr, "sonarr_add", refuse)
    assert post(client, "/api/requests/%d/approve" % rid, {}).status_code == 400 and reqs.get(rid)["state"] == "pending"


def test_a_series_is_never_the_first_of_several_with_that_name(client, titles, arrs, monkeypatch):  # noqa: F811
    _defaults(client)
    g = _guest(client)
    rid = post(g, "/api/requests", {"key": "tmdb:tv:500", "seasons": [1]}).json["id"]
    with db() as c:
        c.execute("UPDATE requests SET arr_id = 0, year = '' WHERE id = ?", (rid,))
        c.commit()
    monkeypatch.setattr(arr, "lookup", lambda app, q: [{"id": 1, "title": "Night Shift UK"}, {"id": 2, "title": "Night Shift US"}])
    assert post(client, "/api/requests/%d/approve" % rid, {}).status_code == 400 and not arrs


def test_a_request_being_approved_cannot_be_cancelled(client, titles, arrs, monkeypatch):  # noqa: F811
    _defaults(client)
    g = _guest(client)
    rid = post(g, "/api/requests", {"key": "tmdb:tv:500", "seasons": [1]}).json["id"]
    got = []

    def add(*a, **k):
        for fn in (lambda: reqs.cancel("guest", rid), lambda: reqs.decline(OWNER, rid, ""), lambda: reqs.approve(OWNER, rid)):
            try:
                fn()
            except reqs.Refused as e:
                got.append(e.code if hasattr(e, "code") else 409)
        return "x"
    monkeypatch.setattr(arr, "sonarr_add", add)
    assert post(client, "/api/requests/%d/approve" % rid, {}).json["ok"] and len(got) == 3 and reqs.get(rid)["state"] == "approved"


def test_the_same_title_is_asked_once_also_at_the_same_moment(client, titles, arrs):  # noqa: F811
    from reviewarr.db import init_db  # noqa: F401
    _defaults(client)
    g = _guest(client)
    out = []
    ts = [threading.Thread(target=lambda: out.append(post(new_client_like(g), "/api/requests", {"key": "tmdb:tv:500", "seasons": [1]}).status_code)) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM requests WHERE ext_id = 500").fetchone()[0] == 1
    assert out.count(200) == 1


def new_client_like(g):
    from conftest import login
    o = new_client(g)
    login(o, "guest", "Guest-word-123!")
    return o


# ---------------------------------------------------------------- Library care
def _due(ref, days=0, **kw):
    care._put_plan(ref, **dict({"mode": "after", "days": 1, "due": (date.today() + timedelta(days=days)).isoformat(), "notified": "2026-01-02T00:00:00", "why": "x"}, **kw))


def _ready(client, world, *tmdb):  # noqa: F811
    """Movies 101.. of the library are these TMDB titles of Radarr, asked by the owner."""
    _setup(client, guard=False)
    out = []
    for n, t in enumerate(tmdb):
        key = str(101 + n)
        lib["items"][key]["tmdb"] = str(t)
        out.append(_request(OWNER, t, key))
    return out


def test_dont_delete_counts_for_the_title_not_for_the_line(client, world):  # noqa: F811
    a, = _ready(client, world, 11)
    b = _request("guest", 11, "101")
    _due(a)
    care._put_plan(b, mode="spare")
    care.run()
    assert not world["deleted"]
    care._drop_plan(b)
    _due(a)
    care.run()
    assert world["deleted"] == [1]
    with db() as c:   # the other line of the same title is closed with it
        assert {r[0] for r in c.execute("SELECT state FROM requests")} == {"removed"}


def test_a_title_the_library_does_not_have_is_never_deleted_on_its_own(client, world):  # noqa: F811
    _setup(client, guard=False)
    ref = _request(OWNER, 12, "nowhere")
    _due(ref)
    care.run()
    assert not world["deleted"]
    assert "not found in the library" in client.get("/api/care").json["titles"][0]["protected"]


def test_dont_delete_pressed_during_the_run_is_in_time(client, world, monkeypatch):  # noqa: F811
    a, b = _ready(client, world, 11, 12)
    _due(a)
    _due(b)
    real = arr.radarr_delete

    def first(mid, exclude=False):
        real(mid, exclude)
        care._put_plan(b if mid == 1 else a, mode="spare")
    monkeypatch.setattr(arr, "radarr_delete", first)
    care.run()
    assert len(world["deleted"]) == 1


def test_old_or_failed_reads_never_say_that_nobody_watched(client, world):  # noqa: F811
    ref, = _ready(client, world, 11)
    _link(OWNER)
    world["overlay"][OWNER] = {}
    old = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat(timespec="seconds")

    def state():
        e = care.find(ref)
        return care.Facts().person(OWNER, e)[0]
    with db() as c:
        c.execute("UPDATE media_links SET read_at = ?", (datetime.now(timezone.utc).isoformat(timespec="seconds"),))
        c.commit()
    assert state() == "never"
    for sql, v in (("UPDATE media_links SET read_at = ?", old), ("UPDATE media_links SET read_error = ?", "refused")):
        with db() as c:
            c.execute(sql, (v,))
            c.commit()
        assert state() == "no_data"
    world["overlay"][OWNER] = {"101": (1, "2026-01-01", -1)}
    assert state() == "watched"   # what was seen stays seen


def test_an_id_that_differs_is_another_title():
    show = {"level": "show", "tvdb": "100", "tmdb": "5"}
    assert care.same_title(show, "sonarr", 100) and not care.same_title(show, "sonarr", 200)
    assert not care.same_title({"level": "movie", "tmdb": "5"}, "radarr", 6) and not care.same_title({"level": "movie"}, "sonarr", 6)
    assert care.same_title({"level": "show", "tmdb": "5"}, "sonarr", 9, 5) and not care.same_title({"level": "show", "tmdb": "5"}, "sonarr", 9, 6)


def test_a_title_added_again_starts_over(client, world):  # noqa: F811
    ref, = _ready(client, world, 11)
    _due(ref)
    world["status"][11]["since"] = datetime.now().isoformat(timespec="seconds")
    care._status_cache["val"] = None
    care.run()
    assert not world["deleted"] and not care.plans()[ref]["due"]


def test_a_title_gone_from_radarr_is_not_looked_after_any_more(client, world):  # noqa: F811
    a, _b = _ready(client, world, 11, 12)
    care._put_plan(a, mode="after", days=5)
    world["deleted_tmdb"] = {11}
    care._status_cache["val"] = None
    care.run()
    assert reqs.get(int(a[1:]))["state"] == "removed" and a not in care.plans()
    world["deleted_tmdb"] = {11, 12, 13}   # an empty Radarr: another server, nothing is decided
    care._status_cache["val"] = None
    care.run()
    assert reqs.get(int(_b[1:]))["state"] == "available"


def test_still_watching_keeps_its_new_date(client, world):  # noqa: F811
    ref, = _ready(client, world, 11)
    _due(ref, days=20, postponed_by=OWNER)
    due = care.plans()[ref]["due"]
    care.run()
    assert care.plans()[ref]["due"] == due and not world["deleted"]


def test_the_guard_is_not_worn_out_by_the_days(client, world):  # noqa: F811
    ref, = _ready(client, world, 11)
    _due(ref, held="guard")
    r = care.run()
    assert not world["deleted"] and r["held"] == 1 and care.plans()[ref]["held"] == "guard"


def test_a_new_radarr_address_forgets_the_numbers_of_the_old_one():
    care._status_cache.update(at=9e18, val={"radarr": {}})
    arr.forget()
    assert care._status_cache["val"] is None


def test_a_deleted_user_asks_for_nothing_any_more(client, world):  # noqa: F811
    with db() as c:
        c.execute("INSERT INTO care_added (kind, ext_id, tmdb, app, arr_id, title, year, poster, owner, source, at) VALUES ('movie', 11, 11, 'radarr', 11, 'M', '', '', 'guest', '', '2026-01-01')")
        c.commit()
    care.forget_user("guest")
    e = care.entities()[0]
    assert e["owners"] == [] and not care._piece({"p": "watched"}, e, care.Facts()) and not care._piece({"p": "not_started", "n": 1}, e, care.Facts())


def test_once_a_day_wherever_the_server_is():
    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    assert care._local_day(at) == datetime.now().astimezone().date().isoformat() and care._local_day("x") == ""


def test_who_may_delete_from_a_title_page(client, sonarr):
    assert post(new_client(client), "/api/title/delete", {"key": "200"}).status_code == 401
    assert json.dumps(sonarr[1]) == "[]" and OWNER_PW
