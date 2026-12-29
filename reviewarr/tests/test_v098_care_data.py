"""0.9.8, security: Library care and deletes never act on data that is missing, old or about something else."""
import json
import threading
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from conftest import OWNER, OWNER_PW, post
from test_v086_external import _guest, world as titles  # noqa: F401
from test_v087_requests import _defaults, arrs  # noqa: F401
from test_v089_care import _link, _request, _setup, world  # noqa: F401
from test_v098_deletes import _delete, _due, _ready, sonarr  # noqa: F401
from reviewarr import arr, care, filedelete, fixmatch, keys, library, medialinks, playlog, reqs, settings, tautulli, tracearr
from reviewarr.db import db
from reviewarr.library import lib
from reviewarr.settings import update_section
from reviewarr.util import now

real_watch_ok, real_overlay = care.watch_ok, medialinks.overlay


def _play(rid, who, key, show="", season="", watched=1, kind="episode"):
    with closing(tautulli.hdb()) as c:
        c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, parent_key, grand_key, started, watched, server_type, source, raw_key) "
                  "VALUES (?,?,?,?,?,?,1764000000,?,'plex','builtin','')", (rid, who, kind, key, season, show, watched))
        c.commit()
    tautulli.reset_counts()


def _show(**kw):
    return dict({"ref": "a1", "key": "200", "seasons": [], "owners": [OWNER], "arrived": "2020-01-01"}, **kw)


# ---------------------------------------------------------------- who is watching, also without a link
def test_a_show_somebody_without_a_link_is_watching_stays(client, world):  # noqa: F811
    assert care.Facts().protected(_show(), {}) == []
    _play(1, "plex:77", "211", "200", "201")
    assert "someone is watching it" in care.Facts().protected(_show(), {})
    assert "someone is watching it" in care.Facts().protected(_show(seasons=[1]), {})
    assert care.Facts().protected(_show(seasons=[2]), {}) == []            # only season 2 was asked: nobody is on it
    for n, (k, s) in enumerate((("212", "201"), ("221", "202"), ("222", "202"))):
        _play(2 + n, "plex:77", k, "200", s)
    assert care.Facts().protected(_show(), {}) == []                       # finished
    _play(9, "plex:78", "221", "200", "202", watched=0)
    assert "someone is watching it" in care.Facts().protected(_show(), {})  # another one, still in the first episode


def test_who_marked_it_all_as_watched_is_not_watching_it(client, world, monkeypatch):  # noqa: F811
    _link("guest")
    world["overlay"]["guest"] = {"200": (1, "", 4), "201": (1, "", 2), "202": (1, "", 2)}
    monkeypatch.setattr(playlog, "viewer_ids", lambda who, admin=False: ["plex:77"] if who == "guest" else [])
    _guest(client)
    _play(1, "plex:77", "211", "200", "201")
    assert care.Facts().protected(_show(), {}) == []


def test_a_history_that_cannot_be_read_protects_and_stops_the_run(client, world, monkeypatch):  # noqa: F811
    _link(OWNER)
    world["overlay"][OWNER] = {}
    e = _show(key="101")
    assert care._piece({"p": "nobody", "n": 30}, e, care.Facts())
    with db() as c:
        c.execute("UPDATE media_links SET read_at = ?", (datetime.now().isoformat(),))
        c.commit()
    assert real_watch_ok() == (True, "")

    def broken():
        import sqlite3
        raise sqlite3.DatabaseError("disk image is malformed")
    monkeypatch.setattr(tautulli, "hdb", broken)
    tautulli.reset_counts()
    assert not real_watch_ok()[0]
    f = care.Facts()
    assert not care._piece({"p": "nobody", "n": 30}, e, f)
    assert "the viewing history could not be read" in f.protected(_show(), {})


def test_tautulli_not_read_lately_stops_the_run(client, world, monkeypatch):  # noqa: F811
    _link(OWNER)
    world["overlay"][OWNER] = {}
    monkeypatch.setattr(tracearr, "source", lambda: "tautulli")
    _play(1, "5", "101", kind="movie")
    e = _show(key="102")
    for bad in ({"last_sync": (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(), "error": ""}, {"last_sync": None, "error": ""}, {"last_sync": now(), "error": "down"}):
        update_section("tautulli", **bad)
        assert not real_watch_ok()[0], bad
        assert not care._piece({"p": "nobody", "n": 30}, e, care.Facts()), bad
    update_section("tautulli", last_sync=now(), error="")
    assert not real_watch_ok()[0]                       # a reading of everything that never got to its end
    update_section("tautulli", rev=tautulli.REV)
    assert real_watch_ok() == (True, "") and care._piece({"p": "nobody", "n": 30}, e, care.Facts())


def test_never_started_needs_a_server_that_has_the_title(client, world):  # noqa: F811
    with db() as c:
        c.execute("INSERT INTO media_links (owner, server, account, linked, read_at) VALUES (?, 'jellyfin', 'x', 'x', ?)", (OWNER, now()))
        c.commit()
    world["overlay"][OWNER] = {}
    assert care.Facts().person(OWNER, _show(key="101"))[0] == "no_data"   # it is on Plex only
    lib["items"]["101"]["jf"] = "a" * 32
    assert care.Facts().person(OWNER, _show(key="101"))[0] == "never"


def test_every_copy_of_a_title_counts(client, monkeypatch):
    one = {"key": "px1", "level": "movie", "imdb": "tt0000001", "px": "1"}
    two = dict(one, key="px2", px="2")
    three = dict(one, key="px3", px="3")
    out, _ = keys.assign({"px1": one, "px2": two, "px3": three})
    (k, i), = out.items()
    assert keys.copies(i, "px") == ["1", "2", "3"]
    monkeypatch.setitem(lib, "items", {k: dict(i, title="T")})
    assert {tracearr.keys_for("plex", x, tracearr._key_maps()) for x in "123"} == {k}
    with db() as c:
        c.execute("INSERT INTO media_watched (owner, server, ext, watched, watched_at, unplayed) VALUES (?, 'plex', '2', 1, '2026-01-01', -1)", (OWNER,))
        c.commit()
    assert medialinks._key_rows(OWNER, lib["items"], [{"server": "plex"}])[k][0] == 1


# ---------------------------------------------------------------- the daily run
@pytest.mark.parametrize("change", ["preview", "ask", "rule"])
def test_a_choice_made_during_the_run_stops_what_is_left(client, world, monkeypatch, change):  # noqa: F811
    a, b = _ready(client, world, 11, 12)
    _link(OWNER)
    world["overlay"][OWNER] = {}
    update_section("care", rules=[{"id": 1, "name": "Old", "builtin": "nobody", "days": 5, "state": "on", "after": 7, "spec": None}])
    for ref in (a, b):
        _due(ref, mode="keep", days=0)
        care._put_plan(ref, days=0)
    real = arr.radarr_delete

    def first(mid, exclude=False):
        real(mid, exclude)
        if change == "preview":
            update_section("care", preview_only=True)
        elif change == "ask":
            update_section("care", ask_first=True)
        else:
            update_section("care", rules=[dict(care.settings()["rules"][0], state="off")])
    monkeypatch.setattr(arr, "radarr_delete", first)
    with db() as c:
        c.execute("UPDATE care_plan SET due = ?", (datetime.now().date().isoformat(),))
        c.commit()
    care.run()
    assert len(world["deleted"]) == 1


def test_what_was_put_back_by_hand_is_the_admins_own(client, world):  # noqa: F811
    with db() as c:
        c.execute("INSERT INTO request_lists (owner, provider, ref, added, recent) VALUES (?, 'mdblist', 'a/b', 'x', ?)",
                  (OWNER, json.dumps([{"key": "tmdb:movie:12", "title": "A"}, {"key": "tmdb:movie:13", "title": "B"}])))
        c.execute("INSERT INTO requests (kind, ext_id, title, year, item_key, app, arr_id, owner, at, state) VALUES ('movie', 13, 'B', '', 'tmdb:movie:13', 'radarr', 0, ?, 'x', 'available')", (OWNER,))
        c.commit()
    assert [e["title"] for e in care.entities()] == ["A"]   # B was there before: only asked for
    with db() as c:   # taken off Radarr by hand, then put back by hand
        c.execute("DELETE FROM care_added")
        c.commit()
    assert care.entities() == []


def test_a_list_does_not_bring_back_what_was_deleted_here(client, titles, arrs):  # noqa: F811
    item = {"key": "tmdb:movie:900", "level": "movie", "title": "Once", "year": "2020", "tmdb": "900", "external": True}
    with db() as c:
        c.execute("INSERT INTO care_history (ref, kind, ext_id, app, title, at) VALUES ('a4', 'movie', 900, 'radarr', 'Once', 'x')")
        c.commit()
    assert reqs.add_direct(OWNER, item, {}) is False
    with db() as c:
        c.execute("DELETE FROM care_history")
        c.commit()
    assert reqs.add_direct(OWNER, item, {}) is True


# ---------------------------------------------------------------- deletes by hand
def test_from_a_season_or_an_episode_the_whole_series_is_asked_in_words(client, sonarr):  # noqa: F811
    _st, gone = sonarr
    for key in ("201", "211"):
        assert client.get("/api/title/files?key=" + key).json["season"] == (1 if key == "201" else None)
        assert _delete(client, key=key).status_code == 400
        assert _delete(client, key=key, seasons=[], whole="yes").status_code == 400
    assert not gone
    assert _delete(client, key="201", seasons=[1]).json["ok"] and gone == [(70, [1])]
    assert _delete(client, key="201", whole=True).json["ok"] and gone[-1] == (70, None)


def test_a_delete_says_what_was_shown(client, sonarr):  # noqa: F811
    for expect in (None, {}, {"app": "sonarr"}, "x", {"id": 70}):
        assert _delete(client, expect=expect).status_code == 400, expect
    assert not sonarr[1]


def test_many_deletes_from_title_pages_ask_for_the_password(client, sonarr):  # noqa: F811
    _st, gone = sonarr
    for _ in range(care.MIN_GUARD):
        assert _delete(client, seasons=[1]).json["ok"]
    r = _delete(client, seasons=[1])
    assert r.status_code == 403 and r.json["guard"] and len(gone) == care.MIN_GUARD
    assert _delete(client, seasons=[1], password="wrong").status_code == 403
    assert _delete(client, seasons=[1], password=OWNER_PW).json["ok"]
    assert not care._under_way


def test_two_deletes_at_once_count_together(client, world, monkeypatch):  # noqa: F811
    for n in range(20, 26):
        world["status"][n] = {"id": n, "size": 1, "has_file": True, "added": "2026-01-01T10:00:00", "seasons": {}}
    refs = [_request(OWNER, n, "") for n in range(20, 26)]
    inside, go = threading.Event(), threading.Event()
    monkeypatch.setattr(arr, "radarr_delete", lambda mid, exclude=False: (inside.set(), go.wait(10)))
    other = client.application.test_client()
    with client.session_transaction() as s, other.session_transaction() as o:
        o.update(dict(s))
    t = threading.Thread(target=lambda: post(client, "/api/care/delete", {"refs": refs[:4]}))
    t.start()
    assert inside.wait(10)
    r = other.post("/api/care/delete", json={"refs": refs[4:]}, headers={"X-CSRF-Token": client.csrf})
    go.set()
    t.join()
    assert r.status_code == 403 and r.json["guard"]


def test_a_delete_from_a_page_leaves_a_trace_also_when_it_fails(client, sonarr, monkeypatch):  # noqa: F811
    lines = []
    monkeypatch.setattr(filedelete, "log", lambda kind, text, *a, **k: lines.append(text))

    def refuse(*a, **k):
        assert "About to delete" in lines[0] and "seasons 2" in lines[0] and OWNER in lines[0]
        raise TimeoutError()
    monkeypatch.setattr(arr, "sonarr_delete", refuse)
    assert _delete(client, seasons=[2]).status_code == 400
    assert "ended with an error" in lines[-1]


# ---------------------------------------------------------------- two saves at once, files not readable
def test_two_admins_saving_at_once_both_keep_their_change(client, world, monkeypatch):  # noqa: F811
    _setup(client)
    real = care.clean_settings

    def meanwhile(b):   # while these settings are checked, another admin switches a rule off
        settings.change_section("care", lambda s: s.update(rules=[dict(r, state="off") for r in s["rules"]]))
        return real(b)
    monkeypatch.setattr(care, "clean_settings", meanwhile)
    assert post(client, "/api/care/settings", {"hour": 6, "preview_only": True, "ask_first": True, "guard": True, "guard_pct": 20, "password": OWNER_PW}).json["ok"]
    assert care.settings()["hour"] == 6 and {r["state"] for r in care.settings()["rules"]} == {"off"}


def test_a_correction_file_that_cannot_be_read_is_never_written_over(client, monkeypatch):
    library.set_kind("101", True)
    library.set_kind("102", True)
    import builtins
    real = builtins.open

    def refused(path, *a, **k):
        if str(path) == library.KIND_PATH and "r" in (a[0] if a else k.get("mode", "r")):
            raise PermissionError(13, "busy")
        return real(path, *a, **k)
    monkeypatch.setattr(builtins, "open", refused)
    for save in (lambda: library.set_kind("103", True), lambda: library.set_kinds(["103"], True)):
        with pytest.raises(OSError):
            save()
    monkeypatch.setattr(builtins, "open", real)
    assert library.kind_overrides() == {"101": True, "102": True}
    with real(library.KIND_PATH, "w") as f:
        f.write("{broken")
    library.set_kind("104", True)   # damaged for good: kept aside
    import os
    assert os.path.exists(library.KIND_PATH + ".damaged") and library.kind_overrides() == {"104": True}
    os.remove(library.KIND_PATH + ".damaged")
    with real(fixmatch.PATH, "w") as f:
        f.write('{"101": {"imdb": "tt1"}}')

    def busy(path, *a, **k):
        if str(path) in (fixmatch.PATH, keys.ALIAS_PATH):
            raise PermissionError(13, "busy")
        return real(path, *a, **k)
    monkeypatch.setattr(builtins, "open", busy)
    with pytest.raises(OSError):
        fixmatch.reset("101")
    with real(keys.ALIAS_PATH, "w") as f:
        f.write("{}")
    with pytest.raises(OSError):
        keys.move_refs({"tt1": "tt2"})


def test_the_length_known_later_completes_a_play(client, monkeypatch):
    s = {"sid": "1", "raw_key": "101", "pos": 0, "paused": False, "runtime": 0, "user_id": "plex:1", "user": "", "media_type": "movie", "title": "D", "server": "plex"}
    looks = [[s], [dict(s, pos=5900, runtime=6000)], []]

    class On:
        @staticmethod
        def configured():
            return True
    monkeypatch.setattr(playlog, "LIVE", (("plex", On, lambda: looks.pop(0)),))
    for at in (1764000000, 1764005900, 1764005960):
        playlog.poll_live(at)
    with closing(tautulli.hdb()) as c:
        assert c.execute("SELECT percent, watched FROM plays").fetchall() == [(98, 1)]
