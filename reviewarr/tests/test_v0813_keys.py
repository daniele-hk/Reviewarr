"""0.8.13 phase 1: the library belongs to no media server. Every title has a key built from
the title itself; the admin picks the primary server; a server removed or left out keeps its titles until "Forget";
"Start the library again" reads every server from scratch; an older library moves to the new keys once, after a
backup, and nothing kept under the old keys is lost."""
import json
import os
import sqlite3
from contextlib import closing

from conftest import TMP, by_id, lkey, login, new_client, post
from reviewarr import keys, library, settings
from reviewarr.db import db
from reviewarr.util import CACHE_DIR, HISTORY_DB
from test_scan import fake_plex
from test_v071_jellyfin import J_ONLY, fake_jellyfin
from test_v0813_silo import ARRIVAL, HEAT, SOLO, fake_silo


def _guest(client, name="guest", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


def _scan(**kw):
    library.scan(include_episodes=True, **kw)
    assert library.scan_state["status"] == "done", library.scan_state
    return library.lib["items"]


def _set(**schedule):
    s = settings.load_settings()
    s["schedule"].update(schedule)
    settings.save_settings(s)


def _remove_plex():
    s = settings.load_settings()
    s["integrations"]["plex_url"] = ""
    settings.save_settings(s)
    assert not library.plex.configured()


# ------------------------------------------------------------------ keys built from the title
def test_keys_come_from_the_title_not_from_a_server():
    mv = {"level": "movie", "imdb": "tt0113277", "tmdb": "949", "px": "5"}
    assert keys.title_key(mv) == "mv-tt0113277"
    assert keys.title_key(dict(mv, imdb="")) == "mv-tmdb949"
    assert keys.title_key({"level": "show", "imdb": "", "tvdb": "81189", "tmdb": "1396"}) == "tv-tvdb81189"
    assert keys.title_key({"level": "movie", "si": "movie.heat-1995"}, ["si", "px"]) == "mv-simovie.heat-1995"
    assert keys.title_key({"level": "movie", "px": "12", "jf": "a" * 32}, ["jf", "px"]) == "mv-jf" + "a" * 32
    assert keys.child_key("tv-tt1", {"level": "season", "season": 2}) == "tv-tt1~s2"
    assert keys.child_key("tv-tt1", {"level": "episode", "season": 2, "episode": 7}) == "tv-tt1~s2e7"
    assert keys.KEY.fullmatch(keys.title_key({"level": "movie", "si": "../../etc"}, ["si"]))   # never a path


def test_plex_is_not_the_base_any_more(client, monkeypatch):
    fake_plex(monkeypatch)
    fake_silo(monkeypatch)
    _set(primary="silo")
    items = _scan()
    arrival = by_id("si", ARRIVAL)
    assert arrival is by_id("px", "1") and arrival["key"] == "mv-tt2543164"   # one title, on both servers
    assert arrival["source"] == "silo" and arrival["thumb"] == "/t/1"       # Silo's details first, Plex's artwork kept
    links = {lk["id"] for lk in client.get("/api/item?key=" + arrival["key"]).json["links"]}
    assert {"plex", "silo"} <= links
    assert by_id("si", HEAT)["key"] == "mv-tt0113277" and by_id("si", SOLO)["key"] == "tv-si" + SOLO
    assert all("~" not in k or k.split("~")[0] in items for k in items)    # seasons and episodes under their show
    assert "Plex: 2 movies and shows, 1 also on another server, 1 only on Plex" in library.scan_state["msg"]
    _set(primary="plex")
    again = _scan()
    assert set(again) == set(items) and by_id("px", "1")["source"] == "plex"   # the primary changes no key


def test_the_admins_own_plex_marks_stay_when_another_server_is_primary(client, monkeypatch):
    fake_plex(monkeypatch)
    fake_silo(monkeypatch)
    _set(primary="silo")
    _scan()
    assert by_id("si", ARRIVAL)["watched"] is True and by_id("si", ARRIVAL)["rating"] == 9.0   # from the Plex scan
    assert client.get("/api/item?key=mv-tt2543164").json["can_push"] is True                    # still on Plex


def test_a_key_once_given_stays_when_the_title_gains_an_imdb_id(client, monkeypatch):
    from test_v0813_silo import catalog
    import test_v0813_silo as ts
    first = catalog()
    first["movie"][1].pop("imdb_id")   # Heat without its IMDb id: keyed by TMDB
    monkeypatch.setattr(ts, "catalog", lambda: first)
    fake_silo(monkeypatch)
    library.lib["items"] = {}
    _scan()
    assert lkey("si", HEAT) == "mv-tmdb949"
    monkeypatch.setattr(ts, "catalog", catalog)
    fake_silo(monkeypatch)
    _scan()
    assert lkey("si", HEAT) == "mv-tmdb949" and by_id("si", HEAT)["imdb"] == "tt0113277"


# ------------------------------------------------------------------ a server removed or left out
def test_a_removed_server_keeps_its_titles_until_forget(client, monkeypatch):
    fake_plex(monkeypatch)
    fake_jellyfin(monkeypatch)
    library.lib["items"] = {}
    before = dict(_scan())
    _remove_plex()
    after = _scan()
    assert set(after) == set(before)                                     # nothing lost, the same keys
    assert "Plex no longer set up" in library.scan_state["msg"]
    kept = client.get("/api/settings").json["library"]
    assert kept["kept"]["plex"]["configured"] is False and kept["kept"]["plex"]["titles"] == 2
    with db() as c:
        c.execute("INSERT INTO reviews (owner, ref, level, label, plex_key, rating, updated) VALUES ('owner', 'tt1', 'show', 'Pluto', 'tv-tt1', 8, '2026-12-07')")
        c.commit()
    monkeypatch.setattr("reviewarr.library.start_scan", lambda inc, trig, fresh=False: library.scan(inc, trig, fresh) or True)
    r = post(client, "/api/library/forget", {"server": "plex", "confirm": True})
    assert r.json["ok"], r.json
    items = library.lib["items"]
    assert "mv-tt2543164" in items and not items["mv-tt2543164"].get("px")   # also on Jellyfin: stays, without Plex
    assert "tv-tt1" in items                                                  # Pluto is on Jellyfin too
    assert "plex" not in client.get("/api/settings").json["library"]["kept"]
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM reviews WHERE ref = 'tt1'").fetchone()[0] == 1   # the review stays


def test_a_server_left_out_and_forgotten_is_not_read_again_on_its_own(client, monkeypatch):
    fake_plex(monkeypatch)
    fake_jellyfin(monkeypatch)
    library.lib["items"] = {}
    _scan()
    _set(servers=["plex"])
    monkeypatch.setattr("reviewarr.library.start_scan", lambda inc, trig, fresh=False: library.scan(inc, trig, fresh) or True)
    assert post(client, "/api/library/forget", {"server": "jellyfin", "confirm": True}).json["ok"]
    assert lkey("px", "1") and not any(i.get("jf") == J_ONLY for i in library.lib["items"].values())
    _scan()   # Jellyfin has no kept copy now, but was forgotten: not read behind the admin's back
    assert not any(i.get("jf") == J_ONLY for i in library.lib["items"].values())
    r = post(client, "/api/settings/schedule", {"enabled": False, "mode": "24h", "servers": ["plex", "jellyfin"]})
    assert r.json["ok"] and "jellyfin" not in settings.load_settings()["schedule"]["forgotten"]   # ticked again


def test_start_the_library_again_reads_every_server_and_drops_the_kept_ones(client, monkeypatch):
    fake_plex(monkeypatch)
    fake_jellyfin(monkeypatch)
    library.lib["items"] = {}
    _scan()
    _remove_plex()
    monkeypatch.setattr("reviewarr.library.start_scan", lambda inc, trig, fresh=False: library.scan(inc, trig, fresh) or True)
    r = post(client, "/api/library/restart", {"confirm": "restart"})
    assert r.json["ok"], r.json
    assert not any(i.get("px") for i in library.lib["items"].values()) and lkey("jf", J_ONLY) == "mv-tt1160419"
    assert not os.path.exists(os.path.join(TMP, "scan-servers", "plex.json"))


def test_forget_and_start_again_are_for_admins_and_must_be_confirmed(client, monkeypatch):
    fake_plex(monkeypatch)
    g = _guest(client)
    anon = new_client(client)
    for path, b in (("/api/library/forget", {"server": "jellyfin", "confirm": True}), ("/api/library/restart", {"confirm": "restart"})):
        assert post(anon, path, b).status_code == 401
        assert post(g, path, b).status_code == 403
    called = []
    monkeypatch.setattr("reviewarr.library.start_scan", lambda *a, **k: called.append(a) or True)
    assert post(client, "/api/library/forget", {"server": "jellyfin"}).status_code == 400            # not confirmed
    assert post(client, "/api/library/forget", {"server": "../x", "confirm": True}).status_code == 400
    assert post(client, "/api/library/forget", {"server": "plex", "confirm": True}).status_code == 409   # read at every scan
    assert post(client, "/api/library/restart", {"confirm": True}).status_code == 400
    assert post(client, "/api/settings/schedule", {"enabled": False, "mode": "24h", "primary": "kodi"}).status_code == 400
    assert post(g, "/api/settings/schedule", {"enabled": False, "mode": "24h", "primary": "silo"}).status_code == 403
    assert not called and settings.load_settings()["schedule"]["primary"] == ""


# ------------------------------------------------------------------ moving an older library
def _old_library():
    """The fake library as 0.8.12 wrote it (Plex ratingKeys as keys, no 'px'), plus a show without an IMDb id."""
    import fakelib
    it = fakelib.items()
    for i in it.values():
        i.pop("px", None)
    it["400"] = fakelib._base("400", "show", "No ids", section="TV Shows", genres=["Drama"], anime=False, eps_total=1, eps_seen=0)
    it["401"] = fakelib._base("401", "season", "Season 1", section="TV Shows", show_key="400", season=1, show_title="No ids", eps_total=1, eps_seen=0)
    for i in it.values():
        i.pop("px", None)
    library.finalize(it)
    library.lib.update(items=it, keys=0)
    library._by_ref["stamp"] = None
    return it


def _fill(old):
    """One row under the old keys in every place that keeps them."""
    ref_noimdb = old["400"]["ref"]
    assert ref_noimdb == "plex:400" and old["401"]["ref"] == "plex:400:s1"
    with db() as c:
        c.execute("INSERT INTO reviews (owner, ref, level, label, imdb, plex_key, rating, updated) VALUES ('owner', ?, 'movie', 'Dune', ?, '101', 9, 'x')",
                  (old["101"]["ref"], old["101"]["imdb"]))
        c.execute("INSERT INTO reviews (owner, ref, level, label, plex_key, rating, updated) VALUES ('owner', ?, 'show', 'No ids', '400', 7, 'x')", (ref_noimdb,))
        c.execute("INSERT INTO reviews (owner, ref, level, label, plex_key, rating, updated) VALUES ('owner', 'plex:400:s1', 'season', 'S1', '401', 6, 'x')")
        c.execute("INSERT INTO drafts (owner, ref, item_key, label, level) VALUES ('owner', ?, '400', 'No ids', 'show')", (ref_noimdb,))
        c.execute("INSERT INTO notes (owner, ref, item_key, body, created, updated) VALUES ('owner', ?, '400', 'a note', 'x', 'x')", (ref_noimdb,))
        c.execute("INSERT INTO tags (owner, ref, tag) VALUES ('owner', ?, 'fav')", (ref_noimdb,))
        c.execute("INSERT INTO seen (owner, key, at) VALUES ('owner', '200', 'x')")
        c.execute("INSERT INTO follows (owner, fkey, kind, title, item_key) VALUES ('owner', 'f1', 'tv', 'The Bear', '200')")
        c.execute("INSERT INTO mal_match (item_key, mal_id, source) VALUES ('300', 52991, 'manual')")
        c.execute("INSERT INTO issues (owner, item_key, title, what, at) VALUES ('owner', '101', 'Dune', 'audio', 'x')")
        c.execute("INSERT INTO requests (kind, ext_id, title, item_key, app, arr_id, owner, at) VALUES ('movie', 1, 'Dune', '101', 'radarr', 1, 'owner', 'x')")
        c.execute("INSERT INTO care_plan (ref, mode) VALUES (?, 'keep')", (ref_noimdb,))
        c.execute("INSERT INTO care_history (ref, kind, ext_id, app, title, at) VALUES (?, 'tv', 1, 'sonarr', 'No ids', 'x')", (ref_noimdb,))
        c.execute("INSERT INTO notices (owner, at, kind, title, link, dkey) VALUES ('owner', 'x', 'k', 't', '#/title/200/edit', 'd1')")
        c.execute("INSERT INTO prefs (owner, data) VALUES ('owner', ?) ON CONFLICT(owner) DO UPDATE SET data = excluded.data",
                  (json.dumps({"season_keep": ["plex:400:s1#1", "tt14452776#2"]}),))
        c.commit()
    from reviewarr.tautulli import hdb
    with closing(hdb()) as c:
        c.execute("DELETE FROM plays")
        c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, parent_key, grand_key, started, watched) "
                  "VALUES (1, 'u', 'episode', '211', '201', '200', 1700000000, 1)")
        c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, started, watched) VALUES (2, 'u', 'movie', '101', 1700000000, 1)")
        c.commit()
    with open(os.path.join(TMP, "kind_override.json"), "w") as f:
        json.dump({"101": True}, f)
    os.makedirs(os.path.join(CACHE_DIR, "img", "poster"), exist_ok=True)
    pic = os.path.join(CACHE_DIR, "img", "poster", "101-tmdb.jpg")
    with open(pic, "wb") as f:
        f.write(b"\xff\xd8 poster")
    return pic


def _counts():
    with db() as c:
        return {t: c.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0] for t in  # nosec B608 (fixed names)
                ("reviews", "drafts", "notes", "tags", "seen", "follows", "mal_match", "issues", "requests", "care_plan", "care_history", "notices")}


def test_an_older_library_moves_to_the_new_keys_and_nothing_is_lost(client):
    old = _old_library()
    pic = _fill(old)
    before = _counts()
    out = keys.migrate(library.lib)
    assert out and out["keys"] == len(old) and library.lib["keys"] == keys.VERSION
    items = library.lib["items"]
    assert "mv-tt15239678" in items and "tv-tt14452776~s1e1" in items and "tv-px400" in items and "tv-px400~s1" in items
    assert items["mv-tt15239678"]["px"] == "101" and items["tv-tt14452776~s2"]["show_key"] == "tv-tt14452776"
    assert _counts() == before                                                  # not one row lost
    with db() as c:
        rv = dict(c.execute("SELECT ref, plex_key FROM reviews WHERE owner = 'owner'").fetchall())
        assert rv == {"tt15239678": "mv-tt15239678", "tv-px400": "tv-px400", "tv-px400:s1": "tv-px400~s1"}
        assert c.execute("SELECT ref, item_key FROM drafts").fetchone() == ("tv-px400", "tv-px400")
        assert c.execute("SELECT ref, item_key FROM notes").fetchone() == ("tv-px400", "tv-px400")
        assert c.execute("SELECT ref FROM tags").fetchone()[0] == "tv-px400"
        assert c.execute("SELECT key FROM seen").fetchone()[0] == "tv-tt14452776"
        assert c.execute("SELECT item_key FROM follows").fetchone()[0] == "tv-tt14452776"
        assert c.execute("SELECT item_key FROM mal_match").fetchone()[0] == "tv-tt22248376"
        assert c.execute("SELECT item_key FROM issues").fetchone()[0] == "mv-tt15239678"
        assert c.execute("SELECT item_key FROM requests").fetchone()[0] == "mv-tt15239678"
        assert c.execute("SELECT ref FROM care_plan").fetchone()[0] == "tv-px400"
        assert c.execute("SELECT ref FROM care_history").fetchone()[0] == "tv-px400"
        assert c.execute("SELECT link FROM notices").fetchone()[0] == "#/title/tv-tt14452776/edit"
        assert json.loads(c.execute("SELECT data FROM prefs WHERE owner = 'owner'").fetchone()[0])["season_keep"] == ["tv-px400:s1#1", "tt14452776#2"]
    with closing(sqlite3.connect(HISTORY_DB)) as c:
        rows = {r[0]: r[1:] for r in c.execute("SELECT row_id, rating_key, parent_key, grand_key, server_type, raw_key FROM plays")}
    assert rows[1] == ("tv-tt14452776~s1e1", "tv-tt14452776~s1", "tv-tt14452776", "plex", "211")
    assert rows[2][0] == "mv-tt15239678" and rows[2][3:] == ("plex", "101")
    assert json.load(open(os.path.join(TMP, "kind_override.json"))) == {"mv-tt15239678": True}
    assert not os.path.exists(pic) and os.path.exists(os.path.join(CACHE_DIR, "img", "poster", "mv-tt15239678-tmdb.jpg"))
    folder = os.path.join(TMP, "backups", out["backup"])
    assert os.path.exists(os.path.join(folder, "library.json")) and os.path.exists(os.path.join(folder, "history.db"))
    assert any(n.startswith("reviews-") and "before-keys" in n for n in os.listdir(os.path.join(TMP, "backups")))
    # old links still open the right page, old refs still find the title
    page = client.get("/api/item?key=101").json
    assert page["found"] and page["key"] == "mv-tt15239678"
    assert library.find(None, "plex:400")["key"] == "tv-px400"
    # once only
    assert keys.migrate(library.lib) is None and _counts() == before


def test_a_backup_restored_from_before_the_move_gets_the_new_keys(client):
    old = _old_library()
    _fill(old)
    src = os.path.join(TMP, "old-copy.db")
    from reviewarr.util import DB_PATH
    with closing(sqlite3.connect(DB_PATH)) as a, closing(sqlite3.connect(src)) as b:
        a.backup(b)
        b.execute("PRAGMA user_version = 0")   # as a backup made by 0.8.12
    keys.migrate(library.lib)
    moved = keys.move_db  # the same function the restore uses through catch_up_db
    assert keys.db_version(src) == 0
    keys.catch_up_db(src)
    with closing(sqlite3.connect(src)) as c:
        assert c.execute("SELECT plex_key FROM reviews WHERE ref = 'tv-px400'").fetchone()[0] == "tv-px400"
    assert keys.db_version(src) == keys.DB_VERSION and moved
    os.remove(src)


def test_a_failing_move_leaves_the_old_keys_working(client, monkeypatch):
    _old_library()
    monkeypatch.setattr(keys, "backup_before", lambda: (_ for _ in ()).throw(OSError("disk full")))
    monkeypatch.setattr(library, "read_json", lambda p, d: {"items": dict(library.lib["items"]), "keys": 0} if p == library.LIB_PATH else d)
    library.load_lib()
    assert "101" in library.lib["items"] and library.lib["keys"] == 0   # nothing moved without its backup


def test_plex_plays_follow_the_library_keys(client, monkeypatch):
    fake_plex(monkeypatch)
    fake_silo(monkeypatch)
    from reviewarr import tracearr
    library.lib["items"] = {}
    _set(primary="silo")
    _scan()
    m = tracearr._key_maps()
    assert tracearr.keys_for("plex", "1", m) == "mv-tt2543164" and tracearr.keys_for("plex", "999", m) == "px999"
    assert tracearr.keys_for("plex", "../x", m) == ""


# ------------------------------------------------------------------ nothing lost
def test_a_scan_of_silo_alone_keeps_what_plex_knows(client, monkeypatch):
    """IMDb ratings (Hot takes), genres, countries and the Anime choice come from Plex when Silo, the primary, has none."""
    fake_plex(monkeypatch)
    fake_silo(monkeypatch)
    library.lib["items"] = {}
    _scan()
    _set(primary="silo", servers=["silo"])
    _scan()
    a = by_id("si", ARRIVAL)
    assert a["source"] == "silo" and a["aud"]["imdb"] == 7.9 and a["genres"] == ["Drama", "Sci-Fi"] and a["countries"] == ["USA"]
    assert a["minutes"] == 116 and a["thumb"] == "/t/1" and a["watched"] is True
    pluto = by_id("px", "2")
    assert pluto["anime"] is True                                   # Plex knows it is from Japan


def test_an_admin_with_all_people_by_default_still_sees_every_play(client):
    from reviewarr import tautulli
    from reviewarr import auth
    with client.application.test_request_context("/api/stats"):
        from flask import g as fg
        fg.rv_user = auth.get_user("owner")
        assert tautulli.tautulli_user() == ""                        # "All people" (Settings), as before 0.8.13


def test_spotlight_posters_follow_the_new_keys(client):
    old = _old_library()
    with db() as c:
        c.execute("DELETE FROM news")
        c.execute("INSERT INTO news (at, kind, title, link, poster, dkey, ref) VALUES ('x', 'ended', 'The Bear has ended', '#/title/200', "
                  "'/api/img/200/poster?v=3', 'ended:tt14452776', '200')")
        c.commit()
    keys.migrate(library.lib)
    with db() as c:
        assert c.execute("SELECT link, poster, ref FROM news").fetchone() == (
            "#/title/tv-tt14452776", "/api/img/tv-tt14452776/poster?v=3", "tv-tt14452776")
    assert old


def test_silo_alone_knows_anime_from_the_original_language():
    """A user with Silo only (no country from it) must still get Anime right."""
    from reviewarr import plex, silo
    assert plex.is_anime(["Animation"], [], "Movies", "ja") and not plex.is_anime(["Animation"], [], "Movies", "en")
    assert not plex.is_anime(["Animation"], ["United States of America", "Japan"], "Movies", "ja")   # a country wins
    rec = silo.SERVER.record({"content_id": "movie.x", "title": "X", "genres": ["Animation"], "original_language": "ja"}, "movie", "Movies")
    assert rec["anime"] is True and rec["lang"] == "ja"
