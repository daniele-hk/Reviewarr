"""0.9.8: a full backup holds everything, a link that stopped is told to the admins and never means "nobody watched",
the row of the servers needs enough people, channels at home are for admins, a password from an admin is changed."""
import io
import json
import os
import time
import zipfile
from contextlib import closing

import pytest

from conftest import OWNER, OWNER_PW, login, new_client, post
from test_v086_external import _guest, world as titles  # noqa: F401
from test_v087_requests import arrs  # noqa: F401
from test_v089_care import _link, world  # noqa: F401
from reviewarr import auth, backups, care, fullbackup, keys, localart, netguard, notify, ratesync, routes_me, secretbox, serverstats, settings, tautulli, tracearr
from reviewarr.db import db
from reviewarr.util import DATA, read_json, write_json

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 60


# ---------------------------------------------------------------- the full backup
@pytest.fixture()
def full(client, monkeypatch, tmp_path):
    """Something in every place a full backup reads, and a way to empty them all."""
    monkeypatch.setattr(localart, "ROOT", str(tmp_path / "artwork"))
    _guest(client)
    with db() as c:
        cid = c.execute("INSERT INTO channels (owner, name, kind, secret) VALUES (?, 'x', 'discord', ?)", (OWNER, secretbox.encrypt("discord://1/a/", name=secretbox.for_channel(OWNER)))).lastrowid
        c.commit()
    pic, own, icon = routes_me._avatar_base(OWNER) + ".png", ratesync.path_of("guest"), os.path.join(notify.ICON_DIR, "%d.png" % cid)
    art = str(tmp_path / "artwork" / "Heat (1995)" / "poster.png")
    files = [pic, own, icon, art]

    def fill():
        for p in files:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(b"Const,Your Rating\ntt1,8\n" if p == own else PNG)
        write_json(os.path.join(DATA, "kind_override.json"), {"tv-tt1": "anime"})
        write_json(os.path.join(DATA, "match_override.json"), {"mv-tt2": {"imdb": "tt3"}})
        write_json(keys.ALIAS_PATH, {"keys": {"111": "mv-tt9"}, "refs": {}})
        _plays((1, "plex:1", "builtin"), (2, "7", "tautulli"))

    def empty():
        for p in files:
            if os.path.exists(p):
                os.remove(p)
        for n in fullbackup.MAPS + (fullbackup.ALIASES,):
            if os.path.exists(os.path.join(DATA, n)):
                os.remove(os.path.join(DATA, n))
        keys._alias["at"] = None
        with closing(tautulli.hdb()) as c:
            c.execute("DELETE FROM plays")
            c.commit()
    yield type("F", (), {"files": files, "fill": staticmethod(fill), "empty": staticmethod(empty)})
    empty()


def _plays(*rows):
    with closing(tautulli.hdb()) as c:
        for rid, who, src in rows:
            c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, started, watched, source) VALUES (?, ?, 'movie', ?, ?, 1, ?)",
                      (rid, who, "k%d" % rid, 1764000000 + rid * 90000, src))
        c.commit()
    tautulli.reset_counts()


def _ids():
    with closing(tautulli.hdb()) as c:
        return [r[0] for r in c.execute("SELECT row_id FROM plays ORDER BY row_id")]


def _import(client, blob, **kw):
    return client.post("/api/backups/import", data=dict({"file": (io.BytesIO(blob), "b.rvbk"), "password": OWNER_PW}, **kw), headers={"X-CSRF-Token": client.csrf})


def test_everything_comes_back_from_a_full_backup(client, full):
    full.fill()
    blob = post(client, "/api/backups/export", {"password": OWNER_PW}).data
    full.empty()
    more = _import(client, blob, preview="1").json["preview"]["more"]
    assert more == {"plays": 2, "corrections": 2, "photos": 1, "artwork": 1} and not _ids()
    r = _import(client, blob)
    assert r.json["ok"], r.json
    assert _ids() == [1, 2] and [p for p in full.files if not os.path.exists(p)] == []
    assert read_json(os.path.join(DATA, "match_override.json"), {}) == {"mv-tt2": {"imdb": "tt3"}}
    assert read_json(os.path.join(DATA, "kind_override.json"), {}) == {"tv-tt1": "anime"} and keys.aliases()["keys"] == {"111": "mv-tt9"}


def test_what_is_here_today_is_never_replaced(client, full):
    full.fill()
    blob = backups.export_full()
    full.empty()
    _plays((1, "plex:9", "builtin"), (5, "plex:9", "builtin"))
    write_json(os.path.join(DATA, "kind_override.json"), {"tv-tt1": "show", "tv-tt5": "anime"})
    os.makedirs(os.path.dirname(full.files[0]), exist_ok=True)
    with open(full.files[0], "wb") as f:
        f.write(PNG + b"today")
    assert _import(client, blob).json["ok"]
    with closing(tautulli.hdb()) as c:
        assert c.execute("SELECT user_id FROM plays WHERE row_id = 1").fetchone()[0] == "plex:9"
    assert _ids() == [1, 2, 5] and read_json(os.path.join(DATA, "kind_override.json"), {}) == {"tv-tt1": "show", "tv-tt5": "anime"}
    with open(full.files[0], "rb") as f:
        assert f.read().endswith(b"today")


def test_plays_of_another_source_do_not_mix(client, full, monkeypatch):
    full.fill()
    blob = backups.export_full()
    full.empty()
    monkeypatch.setattr(tracearr, "source", lambda: "tracearr")
    _plays((8, "p", "tracearr"))
    assert _import(client, blob).json["ok"] and _ids() == [1, 8]


def test_a_restore_that_fails_leaves_nothing_of_the_rest(client, full, monkeypatch):
    full.fill()
    blob = backups.export_full()
    full.empty()
    monkeypatch.setattr(fullbackup, "_add_plays", lambda p: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    r = _import(client, blob)
    assert r.status_code == 400 and "Nothing was changed" in r.json["msg"]
    assert not any(os.path.exists(p) for p in full.files) and not read_json(os.path.join(DATA, "kind_override.json"), {}) and not keys.aliases()["keys"]


def test_artwork_too_large_stays_out_and_is_said(client, full, monkeypatch):
    full.fill()
    monkeypatch.setattr(fullbackup, "_artwork", lambda: [(full.files[3], "artwork/Heat (1995)/poster.png", backups.IMPORT_MAX)])
    r = post(client, "/api/backups/export", {"password": OWNER_PW})
    assert r.status_code == 200 and _import(client, r.data, preview="1").json["preview"]["more"]["artwork"] == 0
    assert "data/artwork" in settings.load_settings()["backup"]["result"]["msg"]


@pytest.mark.parametrize("name", ["avatars/../../x.png", "avatars/me.png", "artwork/a/../b.png", "artwork/.x/b.png", "artwork/a\\b/c.png", "artwork/a/b/c.png",
                                  "ratingsync/x.csv", "channel_icons/1.svg", "secret.key", "logs.db", "library.json"])
def test_only_known_names_are_in_a_full_backup(name):
    assert not fullbackup.limit_of(name)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, b"x")
    with pytest.raises(ValueError):
        backups._check_members(zipfile.ZipFile(io.BytesIO(buf.getvalue())))


def test_the_keys_and_the_log_are_never_inside(client, full, monkeypatch):
    full.fill()
    seen = []
    real = fullbackup.add
    monkeypatch.setattr(fullbackup, "add", lambda z, *a: (real(z, *a), seen.extend(z.namelist()))[0])
    backups.export_full()
    assert {"reviews.db", "history.db", "settings.json"} <= set(seen) and not [n for n in seen if "key" in n and n != "key-aliases.json" or "log" in n]


# ---------------------------------------------------------------- a link that stopped working
def _old(owner, at="2020-01-01T00:00:00+00:00", err="Plex no longer accepts this link: unlink it and link it again."):
    with db() as c:
        c.execute("UPDATE media_links SET read_at = ?, read_error = ?, linked = ? WHERE owner = ?", (at, err, at, owner))
        c.commit()


def _told(dkey):
    with db() as c:
        return [r[0] + " " + r[1] for r in c.execute("SELECT title, body FROM notices WHERE owner = ? AND dkey LIKE ?", (OWNER, dkey))]


def test_nobody_waits_for_a_link_that_stopped(client, world):  # noqa: F811
    _guest(client)
    _link(OWNER)
    _link("guest")
    world["overlay"].update({OWNER: {}, "guest": {}})
    e, p = {"ref": "a1", "key": "200", "seasons": [], "owners": [OWNER], "arrived": "2020-01-01"}, {"p": "nobody", "n": 30}
    assert care._piece(p, e, care.Facts())
    _old("guest")
    f = care.Facts()
    assert not care._piece(p, e, f)
    for i in f.items.values():
        assert i.get("px") or i["key"] != "200"
    f.blind = {"jf"}   # the title is not on the server of that link
    f.items = {k: dict(v, jf="") for k, v in f.items.items()}
    assert care._piece(p, e, f)


def test_the_admins_are_told_once_whose_link_stopped(client, world):  # noqa: F811
    _guest(client)
    _link(OWNER)
    _link("guest")
    care.tell_links()
    assert not _told("link%")
    _old("guest")
    care.tell_links()
    care.tell_links()
    got = _told("link:plex:guest:stopped:%")
    assert len(got) == 1 and "guest's link to Plex" in got[0] and "Settings › Users" in got[0]
    with db() as c:   # never the business of the others
        assert not c.execute("SELECT 1 FROM notices WHERE owner = 'guest' AND dkey LIKE 'link:%:stopped:%'").fetchone()


def test_a_server_that_does_not_answer_is_one_notice(client, world):  # noqa: F811
    _guest(client)
    for who in (OWNER, "guest"):
        _link(who)
        _old(who)
    care.tell_links()
    assert len(_told("links:plex:%")) == 1 and not _told("link:%:stopped:%") and "guest" not in _told("links:plex:%")[0]


# ---------------------------------------------------------------- most watched on the servers
@pytest.mark.parametrize("people,each,row", [(2, 2, False), (4, 1, False), (4, 2, True)])
def test_the_row_of_the_servers_needs_enough_people(client, monkeypatch, people, each, row):
    pop = [{"title": "T%d" % n, "key": "k%d" % n, "views": 3, "people": each} for n in range(4)]
    monkeypatch.setattr(serverstats, "from_history", lambda *a: {"people": people, "popular": pop + [{"title": "One", "key": "z", "views": 9, "people": 1}]})
    got = serverstats.most_watched(7)
    assert [x["key"] for x in got["items"]] == (["k0", "k1", "k2", "k3"] if row else []) and got["people"] == (people if row else 0)


def test_too_few_titles_make_no_row(client, monkeypatch):
    monkeypatch.setattr(serverstats, "from_history", lambda *a: {"people": 9, "popular": [{"title": "T", "key": "k", "views": 3, "people": 5}] * 2})
    assert serverstats.most_watched(7) == {"people": 0, "items": []}


# ---------------------------------------------------------------- channels at home
@pytest.mark.parametrize("admin", [True, False])
def test_a_server_at_home_is_only_for_the_channels_of_an_admin(client, monkeypatch, admin):
    import ipaddress
    at = ipaddress.ip_address("8.8.4.4")
    monkeypatch.setattr(netguard, "_addresses", lambda host: [(2, at)])
    monkeypatch.setattr(netguard, "is_own", lambda ip: ip == at)
    went = []

    def go(sock, addr):
        went.append(addr)
        raise OSError("stop here")
    monkeypatch.setattr(netguard.socket.socket, "connect", go)
    ok, msg = notify.send("ntfys://ntfy.example.com/topic", "t", "b", local_ok=admin)
    assert not ok and bool(went) is admin and (msg == notify.AT_HOME) is not admin
    mail = "rvmail://" + json.dumps({"host": "mail.example.com", "port": 465, "sec": "ssl", "to": "a@example.com", "from": "b@example.com"})
    del went[:]
    ok, msg = notify.send(mail, "t", "b", local_ok=admin)
    assert not ok and bool(went) is admin


# ---------------------------------------------------------------- a password given by an admin
def test_a_password_given_by_an_admin_is_changed_at_the_first_sign_in(client):
    r = client.post("/api/users", json={"username": "newone", "password": "First-word-1!"}, headers={"X-CSRF-Token": client.csrf})
    assert r.json["ok"] and auth.get_user("newone")["must_change"] == 1
    g = new_client(client)
    assert login(g, "newone", "First-word-1!").json["must_change"]
    assert g.get("/api/library").status_code == 403
    r = post(g, "/api/users/password", {"current": "First-word-1!", "new": "Their-own-2!"})
    assert r.json["ok"] and auth.get_user("newone")["must_change"] == 0 and g.get("/api/library").status_code == 200
    assert auth.get_user(OWNER)["must_change"] == 0
