"""0.9.9 a finished title updates itself only (played.py): no scan of the whole library."""
import urllib.error
from contextlib import closing

import pytest

import fakelib
from conftest import new_client
from reviewarr import library, medialinks, played, plex, tautulli
from reviewarr.db import db

ROW = 990000


@pytest.fixture
def world(client, monkeypatch):
    """The fake library, a Plex that knows 104 and the second season of The Bear as just watched, and what was asked."""
    got = {"items": [], "scans": [], "read": [], "machine": "m1", "gone": set()}
    was = dict(library.lib)
    library.lib.update(items=fakelib.items(), machine="m1")
    library.finalize(library.lib["items"])

    def item(px, timeout=30):
        got["items"].append(px)
        if px in got["gone"]:
            raise urllib.error.HTTPError("http://plex", 404, "no", {}, None)
        i = library.lib["items"][px]
        d = {"ratingKey": px, "type": i["level"], "title": i["title"], "viewCount": 1, "lastViewedAt": 1767200000}
        return dict(d, leafCount=i.get("eps_total"), viewedLeafCount=i.get("eps_total"))
    monkeypatch.setattr(played, "BACKGROUND", False)
    monkeypatch.setattr(played, "_changed", {})
    monkeypatch.setattr(played, "_missing", {})
    monkeypatch.setattr(played, "_wait", [])
    monkeypatch.setattr(plex, "configured", lambda: True)
    monkeypatch.setattr(plex, "server_info", lambda timeout=30: {"machineIdentifier": got["machine"]})
    monkeypatch.setattr(plex, "item", item)
    monkeypatch.setattr(library, "scan_servers", lambda: ["plex"])
    monkeypatch.setattr(library, "save_lib", lambda: None)
    monkeypatch.setattr(library, "start_scan", lambda *a, **k: got["scans"].append(a[1]) or True)
    monkeypatch.setattr(medialinks, "read", lambda o, s, force=False: got["read"].append((o, s)) or (True, ""))
    with db() as c:
        c.execute("DELETE FROM media_links")
        c.commit()
    yield got
    library.lib.clear()
    library.lib.update(was)
    with closing(tautulli.hdb()) as c:
        c.execute("DELETE FROM plays WHERE row_id >= ? AND row_id < ?", (ROW, ROW + 1000))
        c.commit()
    with db() as c:
        c.execute("DELETE FROM media_links")
        c.commit()


def _play(n, kind, key, season="", show="", uid="", server="plex"):
    with closing(tautulli.hdb()) as c:
        c.execute("INSERT OR REPLACE INTO plays (row_id, user_id, media_type, rating_key, parent_key, grand_key, watched, server_type, source) "
                  "VALUES (?,?,?,?,?,?,1,?,'tautulli')", (ROW + n, uid, kind, key, season, show, server))
        c.commit()
    return ROW + n


def _link(owner, server, account):
    with db() as c:
        c.execute("INSERT INTO media_links (owner, server, account, account_id) VALUES (?, ?, 'x', ?)", (owner, server, account))
        c.commit()


def test_a_movie_is_updated_alone(world):
    before = library.lib["items"]
    rest = {k: dict(v) for k, v in before.items() if k != "104"}
    played.after([_play(1, "movie", "104")], "tautulli")
    now = library.lib["items"]
    assert world["items"] == ["104"] and not world["scans"]
    assert now is not before   # the lists worked out from the old one are worked out again
    assert now["104"]["watched"] and now["104"]["watched_at"] and now["104"]["new_seen"]
    assert {k: v for k, v in now.items() if k != "104"} == rest


def test_an_episode_takes_its_season_and_show(world):
    assert not library.lib["items"]["202"]["watched"]
    played.after([_play(1, "episode", "222", "202", "200")], "tautulli")
    now = library.lib["items"]
    assert sorted(world["items"]) == ["200", "202", "222"] and not world["scans"]
    assert now["222"]["watched"] and now["202"]["watched"] and now["202"]["eps_seen"] == 2
    assert now["200"]["watched"] and now["200"]["eps_seen"] == 4


def test_a_title_not_in_the_library_starts_one_scan(world):
    played.after([_play(1, "movie", "99999")], "tracearr")
    played.after([_play(2, "movie", "99999")], "tracearr")
    assert world["scans"] == ["tracearr"] and not world["items"]


def test_nothing_finished_asks_nothing(world):
    played.after([], "tautulli")
    assert not world["items"] and not world["scans"] and not world["read"]


def test_while_a_scan_runs_it_waits(world, monkeypatch):
    monkeypatch.setitem(library.scan_state, "status", "running")
    played.after([_play(1, "movie", "104")], "tautulli")
    assert not world["items"]
    monkeypatch.setitem(library.scan_state, "status", "done")
    played.after([], "tautulli")
    assert world["items"] == ["104"]


def test_another_plex_at_the_address_is_not_believed(world):
    world["machine"] = "other"
    played.after([_play(1, "movie", "104")], "tautulli")
    assert not world["items"] and not library.lib["items"]["104"]["watched"]


def test_a_title_gone_from_plex_or_plex_away_still_reads_the_links(world, monkeypatch):
    _link("owner", "plex", "4242")
    world["gone"].add("104")
    played.after([_play(1, "movie", "104", uid="4242")], "tautulli")
    assert world["read"] == [("owner", "plex")] and "104" in library.lib["items"]

    def away(timeout=30):
        raise OSError("no route")
    monkeypatch.setattr(plex, "server_info", away)
    played.after([_play(2, "movie", "104", uid="4242")], "tautulli")
    assert world["read"] == [("owner", "plex")] * 2 and not world["scans"]


def test_only_who_watched_is_read_again_and_told(world):
    _link("owner", "plex", "4242")
    _link("owner", "jellyfin", "ab" * 16)
    _link("anna", "plex", "77")
    played.after([_play(1, "movie", "104", uid="77")], "tautulli")
    assert world["read"] == [("anna", "plex")]
    assert played.changed("Anna", False) and not played.changed("owner", False)
    assert played.changed("owner", True)   # admins see the marks of the server account
    world["read"].clear()
    played.after([_play(2, "movie", "104", uid="5555", server="jellyfin")], "tautulli")   # nobody we know: the links to that server
    assert world["read"] == [("owner", "jellyfin")]


def test_status_says_it_to_who_it_concerns_and_to_nobody_signed_out(world, client):
    assert client.get("/api/state").json["seen_at"] == ""
    played.after([_play(1, "movie", "104")], "tautulli")
    assert client.get("/api/state").json["seen_at"]
    assert new_client(client).get("/api/state").status_code == 401
