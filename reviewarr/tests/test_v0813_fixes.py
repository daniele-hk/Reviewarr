"""0.8.13 fixes: Silo plays read while they were going on
become watched once finished, a Silo play near the end counts like a play seen live, and a play of Tracearr or
Tautulli is never hidden behind an unwatched copy recorded by Reviewarr."""
from contextlib import closing

from reviewarr import library, playlog, settings, silo
from test_v0813_history import _clean, _rows
from test_v0813_silo import HEAT, fake_silo


def _entry(**kw):
    e = {"session_id": "ps_9", "user_id": "11", "profile_id": "21", "profile_name": "Anna", "media_item_id": HEAT,
         "media_type": "movie", "media_title": "Heat", "started_at": "2026-12-06T20:00:00Z", "ended_at": None,
         "end_position_seconds": 1200, "duration_seconds": 10200, "played_seconds": 1200, "completed": False}
    e.update(kw)
    return e


def _silo_ready(monkeypatch, entries):
    fake_silo(monkeypatch)
    library.lib["items"] = {}
    library.scan(include_episodes=True)
    _clean()
    monkeypatch.setattr(silo.SERVER, "_pages", lambda path, q, **k: iter([list(entries)]))


def test_a_silo_play_read_while_going_on_becomes_watched(client, monkeypatch):
    entries = [_entry()]
    _silo_ready(monkeypatch, entries)
    assert playlog.read_history() == 1
    assert _rows()[0]["watched"] == 0
    entries[0] = _entry(ended_at="2026-12-06T22:50:00Z", end_position_seconds=10200, played_seconds=10100, completed=True)
    assert playlog.read_history() == 1
    (p,) = _rows()
    assert p["watched"] == 1 and p["percent"] == 100 and p["duration"] == 10100
    assert playlog.read_history() == 0   # nothing new: no change, no count


def test_a_silo_play_stopped_at_the_credits_counts_as_watched(client, monkeypatch):
    _silo_ready(monkeypatch, [_entry(ended_at="2026-12-06T22:40:00Z", end_position_seconds=9500, played_seconds=9400)])
    playlog.read_history()
    assert _rows()[0]["watched"] == 1


def test_the_silo_history_is_read_again_once_after_the_update(client, monkeypatch):
    asked = []
    _silo_ready(monkeypatch, [])
    monkeypatch.setattr(silo.SERVER, "_pages", lambda path, q, **k: asked.append(q) or iter([[]]))
    settings.update_section("history", silo_after="2026-12-07T10:00:00Z", silo_rev=0)
    playlog.read_history()
    assert not any(k == "ended_after" for k, _ in asked[-1])
    assert settings.load_settings()["history"]["silo_rev"] == playlog.SILO_REV
    playlog.read_history()
    assert ("ended_after", "2026-12-07T10:00:00Z") in asked[-1]


def test_a_watched_tracearr_play_is_not_hidden_behind_an_unwatched_copy(client):
    _clean()
    cols = "row_id, user_id, media_type, rating_key, started, watched, source, dup"
    with closing(playlog.hdb()) as c:
        c.execute("INSERT INTO plays (%s) VALUES (1, 'u', 'movie', 'mv-tt1', 1000, 0, 'builtin', 0)" % cols)
        c.execute("INSERT INTO plays (%s) VALUES (2, 'u', 'movie', 'mv-tt1', 1100, 1, 'tracearr', 0)" % cols)
        c.execute("INSERT INTO plays (%s) VALUES (3, 'u', 'movie', 'mv-tt2', 5000, 1, 'builtin', 0)" % cols)
        c.execute("INSERT INTO plays (%s) VALUES (4, 'u', 'movie', 'mv-tt2', 5200, 1, 'tracearr', 0)" % cols)
        playlog.mark_dups(c)
        dup = dict(c.execute("SELECT row_id, dup FROM plays"))
    # the other app's copy wins (its people, the history the user chose); Reviewarr's only when it alone was finished
    assert (dup[1], dup[2]) == (1, 0) and (dup[3], dup[4]) == (1, 0)


def test_reviewarrs_copy_wins_only_when_it_alone_was_finished(client):
    _clean()
    cols = "row_id, user_id, media_type, rating_key, started, watched, source, dup"
    with closing(playlog.hdb()) as c:
        c.execute("INSERT INTO plays (%s) VALUES (1, 'u', 'movie', 'mv-tt1', 1000, 1, 'builtin', 0)" % cols)
        c.execute("INSERT INTO plays (%s) VALUES (2, 'u', 'movie', 'mv-tt1', 1100, 0, 'tracearr', 0)" % cols)
        playlog.mark_dups(c)
        dup = dict(c.execute("SELECT row_id, dup FROM plays"))
    assert dup == {1: 0, 2: 1}


def test_a_title_that_changes_key_in_a_scan_takes_its_data_along(client):
    from reviewarr import keys
    from reviewarr.db import db
    prev = {"tv-tvdb1": {"key": "tv-tvdb1", "ref": "tvdb:1", "level": "show", "tvdb": "1"},
            "tv-tvdb1~s1": {"key": "tv-tvdb1~s1", "ref": "tvdb:1:s1", "level": "season", "show_key": "tv-tvdb1"},
            "mv-tt5": {"key": "mv-tt5", "ref": "imdb:tt5", "level": "movie", "imdb": "tt5"}}
    new = {"tv-tt9": {"key": "tv-tt9", "ref": "imdb:tt9", "level": "show", "tvdb": "1", "imdb": "tt9"},
           "tv-tt9~s1": {"key": "tv-tt9~s1", "ref": "imdb:tt9:s1", "level": "season", "show_key": "tv-tt9"},
           "mv-tt5": {"key": "mv-tt5", "ref": "imdb:tt5", "level": "movie", "imdb": "tt5"}}
    with db() as c:
        c.execute("DELETE FROM news")
        c.execute("INSERT INTO news (at, kind, title, body, link, poster, dkey, ref) VALUES "
                  "('2026-12-07', 'renewed', 'X is back', '', '#/title/tv-tvdb1', '/api/img/tv-tvdb1/poster?v=1', 'renewed:x', 'tv-tvdb1')")
        c.commit()
    assert keys.follow(prev, new) == 2
    with db() as c:
        assert c.execute("SELECT ref, link FROM news").fetchone() == ("tv-tt9", "#/title/tv-tt9")
    assert keys.alias_key("tv-tvdb1") == "tv-tt9" and keys.alias_key("tv-tvdb1~s1") == "tv-tt9~s1"
    assert keys.alias_ref("tvdb:1") == "imdb:tt9"
    assert keys.follow(new, new) == 0


def test_your_shows_rows_find_the_show_by_its_imdb_id(client):
    from reviewarr import library, news
    from reviewarr.db import db
    library.lib["items"] = {"tv-tt77": {"key": "tv-tt77", "ref": "imdb:tt77", "level": "show", "imdb": "tt77", "title": "Dark", "label": "Dark"}}
    with db() as c:
        c.execute("DELETE FROM news")
        c.execute("INSERT INTO news (at, kind, title, body, link, poster, dkey, ref) VALUES "
                  "('2026-12-07', 'ended', 'Dark has ended', '', '#/title/gone', '/api/img/gone/poster', 'ended:tt77', 'gone')")
        c.commit()
    (r,) = news.rows()
    assert r["link"] == "#/title/tv-tt77" and r["poster"].startswith("/api/img/tv-tt77/")


# ------------------------------------------------------------------ cast photos, Your shows, the TMDB cache
def _two_server_title(monkeypatch):
    from reviewarr import library, plex
    from reviewarr import routes
    item = {"key": "mv-tt0113277", "ref": "imdb:tt0113277", "level": "movie", "title": "Heat", "label": "Heat (1995)",
            "si": "c1", "px": "77", "tmdb": "949", "imdb": "tt0113277"}
    library.lib["items"] = {item["key"]: item}
    import os
    try:
        os.remove(os.path.join(routes.CAST_DIR, "mv-tt0113277.json"))
    except OSError:
        pass
    monkeypatch.setattr(routes, "server_order", lambda: ["silo", "plex"], raising=False)
    monkeypatch.setattr(library, "server_order", lambda: ["silo", "plex"])
    monkeypatch.setattr(silo.SERVER, "configured", lambda: True)
    monkeypatch.setattr(plex, "configured", lambda: True)
    monkeypatch.setattr(silo.SERVER, "cast_of", lambda jid: {"cast": [{"name": "Al Pacino", "role": "Hanna", "thumb": ""}],
                                                             "crew": [], "directors": ["Michael Mann"], "writers": [], "studio": ""})
    return item


def test_silo_cast_takes_the_photos_of_another_server(client, monkeypatch):
    from reviewarr import plex
    _two_server_title(monkeypatch)
    monkeypatch.setattr(plex, "cast_of", lambda jid: {"cast": [{"name": "Al Pacino", "role": "Hanna", "thumb": "/library/metadata/9/thumb"}],
                                                      "crew": []})
    j = client.get("/api/cast?key=mv-tt0113277").get_json()
    assert j["cast"][0]["name"] == "Al Pacino" and j["cast"][0]["img"] == "/api/cast-img/mv-tt0113277/0"


def test_no_server_photos_tmdb_gives_them(client, monkeypatch):
    from reviewarr import plex, tmdb
    _two_server_title(monkeypatch)
    monkeypatch.setattr(plex, "cast_of", lambda jid: {"cast": [], "crew": []})
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(tmdb, "movie_cast", lambda tid: {"cast": [{"name": "Al Pacino", "role": "Hanna", "photo": "/api/tmdb-img?p=/a.jpg"}],
                                                         "directors": [], "writers": []})
    j = client.get("/api/cast?key=mv-tt0113277").get_json()
    assert j["cast"][0]["img"] == "/api/tmdb-img?p=/a.jpg"


def test_your_shows_rows_follow_the_title_as_it_is_now(client):
    from reviewarr import library, news
    from reviewarr.db import db
    library.lib["items"] = {"tv-tt1": {"key": "tv-tt1", "ref": "imdb:tt1", "level": "show", "title": "Dark", "label": "Dark"}}
    with db() as c:
        c.execute("DELETE FROM news")
        c.execute("INSERT INTO news (at, kind, title, body, link, poster, dkey, ref) VALUES "
                  "('2026-12-01', 'ended', 'Dark has ended', '', '#/title/12345', '/api/img/12345/poster?v=1', 'ended:tt1', 'tv-tt1')")
        c.commit()
    (r,) = news.rows()
    assert r["poster"].startswith("/api/img/tv-tt1/poster") and r["link"] == "#/title/tv-tt1"


def test_the_tmdb_cache_grows_with_the_library(client):
    from reviewarr import library, tmdb
    library.lib["items"] = {"k%d" % n: {"key": "k%d" % n, "level": "movie"} for n in range(3000)}
    assert tmdb.meta_cap() == 30000
    library.lib["items"] = {}
    assert tmdb.meta_cap() == 20000


def test_a_picture_no_server_has_is_asked_of_tmdb(client, monkeypatch):
    from reviewarr import images, tmdb
    item = {"key": "mv-tt9", "level": "movie", "tmdb": "1"}
    monkeypatch.setattr(images, "sources", lambda: ["plex"])
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    for src in list(images._DIRECT):
        monkeypatch.setitem(images._DIRECT, src, lambda i, k: None)
    asked = []
    monkeypatch.setattr(images, "_ensure_workers", lambda: None)
    monkeypatch.setattr(images, "_enqueue", lambda i, k: asked.append((i["key"], k)))
    images._missing.pop("tmdb:mv-tt9:poster", None)
    assert images.get_image(item, "poster") == (None, False)
    assert asked == [("mv-tt9", "poster")]


# ------------------------------------------------------------------ Silo live sessions, its refusals, TMDB countries
def test_a_silo_play_seen_live_is_completed_by_its_history_not_doubled(client, monkeypatch):
    from test_v0813_history import T0
    live = [{"session_id": "ps_7", "user_id": "11", "profile_id": "21", "profile_name": "Anna", "media_item_id": HEAT,
             "media_type": "movie", "media_title": "Heat", "position_seconds": 600, "file_duration": 10200, "is_paused": False,
             "client_name": "Silo Web", "device_platform": "Web", "effective_play_method": "transcode",
             "source_video_resolution": "4k", "source_video_codec": "hevc", "target_resolution": "1080", "target_video_codec": "h264"}]
    hist = []
    _silo_ready(monkeypatch, [])
    monkeypatch.setattr(silo.SERVER, "_pages", lambda path, q, **k: iter([list(live) if path == "/admin/sessions" else list(hist)]))
    playlog.poll_live(T0)
    live[0]["position_seconds"] = 9900
    playlog.poll_live(T0 + 9300)
    live.clear()
    playlog.poll_live(T0 + 9345)
    (p,) = _rows()
    assert (p["player"], p["decision"], p["src_res"], p["resolution"], p["vcodec"], p["scodec"]) == ("Silo Web", "transcode", "4k", "1080p", "hevc", "h264")
    assert p["watched"] == 1
    hist.append(_entry(session_id="ps_7", ended_at="2026-12-06T22:50:00Z", end_position_seconds=10200, played_seconds=10100, completed=True))
    playlog.read_history()
    assert len(_rows()) == 1   # the same session: one play


def test_silos_reason_for_a_refusal_is_short_and_plain():
    import io
    import urllib.error
    body = b'{"type": "https://silo.example/problems/permission_denied", "title": "Forbidden", "detail": "The key lacks <b>ratings</b>"}'
    e = urllib.error.HTTPError("u", 403, "Forbidden", {}, io.BytesIO(body))
    assert silo.problem_of(e) == "permission_denied - The key lacks bratings/b"
    assert silo.problem_of(urllib.error.HTTPError("u", 500, "x", {}, io.BytesIO(b"not json"))) == ""


def test_an_animated_title_without_a_country_takes_tmdbs(monkeypatch):
    from reviewarr import library, tmdb
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(tmdb, "countries_of", lambda kind, tid: ["Japan"] if tid == "1" else ["United States of America"])
    items = {"a": {"key": "a", "level": "show", "tmdb": "1", "genres": ["Animation"], "countries": [], "section": "Shows"},
             "b": {"key": "b", "level": "movie", "tmdb": "2", "genres": ["Animation"], "countries": [], "section": "Movies"},
             "c": {"key": "c", "level": "movie", "tmdb": "3", "genres": ["Drama"], "countries": [], "section": "Movies"}}
    assert library.countries_from_tmdb(items) == 2
    assert items["a"]["anime"] is True and items["b"]["anime"] is False and "anime" not in items["c"]


# ------------------------------------------------------------------ v71: Like / Dislike thresholds, Silo profile token
def test_thumb_thresholds_are_per_user_and_checked(client):
    from conftest import post
    assert post(client, "/api/me/media/push", {"dislike_upto": 6, "like_from": 6}).status_code == 400
    assert post(client, "/api/me/media/push", {"dislike_upto": "x", "like_from": 6}).status_code == 400
    r = post(client, "/api/me/media/push", {"dislike_upto": 4, "like_from": 8}).get_json()
    assert (r["dislike_upto"], r["like_from"]) == (4, 8)
    j = client.get("/api/me/media").get_json()
    assert (j["dislike_upto"], j["like_from"]) == (4, 8)


def test_set_like_uses_the_users_own_link(monkeypatch):
    from reviewarr import jellyfin
    calls = []
    monkeypatch.setattr(jellyfin.SERVER, "request", lambda path, params=None, **k: calls.append((path, params, k.get("method"), k.get("token"))) or {})
    monkeypatch.setattr(jellyfin.SERVER, "url", lambda: "http://jf.local")
    uid, iid = "ab" * 16, "cd" * 16
    jellyfin.SERVER.set_like(uid, "tok", "dev", iid, True)
    jellyfin.SERVER.set_like(uid, "tok", "dev", iid, None)
    assert calls[0] == ("/Users/%s/Items/%s/Rating" % (uid, iid), {"Likes": "true"}, "POST", "tok")
    assert calls[1][2] == "DELETE" and calls[1][3] == "tok"


def test_a_pin_profile_key_is_asked_with_its_profile_token(monkeypatch):
    sent = []
    monkeypatch.setattr(silo.SERVER, "url", lambda: "http://silo.local")
    monkeypatch.setattr(silo.SERVER, "request", lambda path, params=None, **k: sent.append(k.get("headers")) or {"key": "sa_" + "a" * 40, "scopes": ["watch:read"]})
    silo.SERVER.personal_key("t" * 40, "p1", "p1", "Reviewarr", "dev", profile_token="pt" * 20)
    assert sent[0] == {"X-Profile-Id": "p1", "X-Profile-Token": "pt" * 20}


def test_a_review_sets_like_dislike_or_no_thumb_on_jellyfin(client, monkeypatch):
    from conftest import post
    from reviewarr import library, medialinks
    from reviewarr.db import db
    item = {"key": "mv-tt0113277", "ref": "imdb:tt0113277", "level": "movie", "title": "Heat", "label": "Heat (1995)", "jf": "cd" * 16}
    library.lib["items"] = {item["key"]: item}
    with db() as c:
        c.execute("INSERT INTO media_links (owner, server, account, account_id) VALUES ('owner', 'jellyfin', 'haki', ?)", ("ab" * 16,))
        c.commit()
    got = []
    monkeypatch.setattr(medialinks, "link_token", lambda owner, server: ("tok", "ab" * 16))
    monkeypatch.setattr(medialinks.MB["jellyfin"], "set_like", lambda uid, tok, dev, iid, likes: got.append((uid, tok, iid, likes)))
    post(client, "/api/me/media/push", {"dislike_upto": 4, "like_from": 8})
    for rating, want in ((9, True), (3, False), (6, None)):
        r = post(client, "/api/reviews", {"ref": item["ref"], "key": item["key"], "title": "", "body": "Good.", "rating": rating, "push_rating": True}).get_json()
        assert r["ok"] and got[-1] == ("ab" * 16, "tok", "cd" * 16, want)
    assert "Jellyfin" in r["push_msg"]
    r = post(client, "/api/reviews", {"ref": item["ref"], "key": item["key"], "title": "", "body": "Good.", "rating": 9, "push_rating": False}).get_json()
    assert len(got) == 3   # switched off in the editor: nothing sent


def test_a_silo_admin_without_personal_keys_gets_an_account_key(monkeypatch):
    import io
    import urllib.error
    bodies = []

    def req(path, params=None, **k):
        bodies.append(k.get("body"))
        if "profile_id" in (k.get("body") or {}):
            raise urllib.error.HTTPError("u", 403, "Forbidden", {}, io.BytesIO(
                b'{"type": "x/permission_denied", "detail": "Only server admins can create API keys."}'))
        return {"key": "sa_" + "b" * 40, "scopes": k["body"]["scopes"]}
    monkeypatch.setattr(silo.SERVER, "url", lambda: "http://silo.local")
    monkeypatch.setattr(silo.SERVER, "request", req)
    got = []
    key = silo.SERVER.personal_key("t" * 40, "p1", "p1", "Reviewarr", "dev", rate="watch:write", scopes_out=got, account_ok=True)
    assert key.startswith("sa_") and got == ["watch:read", "watch:write"]
    assert [("profile_id" in b, b["scopes"]) for b in bodies] == [(True, ["watch:read", "watch:write"]), (True, ["watch:read"]),
                                                               (False, ["watch:read", "watch:write"])]
    bodies.clear()
    try:   # not an admin (or not the primary profile): no account key, Silo's reason kept
        silo.SERVER.personal_key("t" * 40, "p1", "p2", "Reviewarr", "dev", rate="watch:write")
        raise AssertionError("expected a refusal")
    except urllib.error.HTTPError as e:
        assert "Only server admins" in e.reason_text and all("profile_id" in b for b in bodies)


def test_rating_push_route(client, monkeypatch):
    from conftest import post
    from reviewarr import library, routes
    item = {"key": "mv-tt1", "ref": "imdb:tt1", "level": "movie", "title": "Heat", "label": "Heat"}
    library.lib["items"] = {item["key"]: item}
    got = []
    monkeypatch.setattr(routes, "_push_rating", lambda me, it, rating: got.append((me, it["key"], rating)) or (True, ["rating set on Plex"]))
    assert post(client, "/api/reviews/rating-push", {"key": "nope", "rating": 7}).status_code == 400
    assert post(client, "/api/reviews/rating-push", {"key": "mv-tt1", "rating": 11}).status_code == 400
    assert post(client, "/api/reviews/rating-push", {"key": "mv-tt1", "rating": True}).status_code == 400
    r = post(client, "/api/reviews/rating-push", {"key": "mv-tt1", "rating": 7}).get_json()
    assert r["ok"] and r["push_msg"] == "rating set on Plex" and got == [("owner", "mv-tt1", 7.0)]


def test_rating_push_refuses_anonymous(anon):
    from conftest import post
    assert post(anon, "/api/reviews/rating-push", {"key": "mv-tt1", "rating": 7}).status_code in (401, 403)


# ------------------------------------------------------------------ detailed log, settings kept, Silo account key reads
def test_the_detailed_log_writes_failed_requests_without_their_query(client, monkeypatch):
    import urllib.error
    import urllib.request
    from conftest import post
    from reviewarr import logs, netguard, util

    def boom(req, **k):
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, None)
    monkeypatch.setattr(netguard, "open_url", boom)
    req = urllib.request.Request("https://silo.example/api/v2/ratings/x?apikey=SECRET123")
    for on in (False, True):
        assert post(client, "/api/logs/verbose", {"on": on}).get_json()["verbose"] is on
        try:
            util.urlopen(req, timeout=5)
        except urllib.error.HTTPError:
            pass
    rows = [e["msg"] for e in logs.query("app", "", "Detail:", None, 50) if "silo.example" in e["msg"]]   # other threads may log too
    assert len(rows) == 1 and "silo.example/api/v2/ratings/x" in rows[0] and "HTTP 403" in rows[0] and "SECRET123" not in rows[0]
    assert client.get("/api/logs").get_json()["verbose"] is True
    post(client, "/api/logs/verbose", {"on": False})


def test_the_detailed_log_switch_is_for_admins(client):
    from conftest import post
    from test_v0813_history import _guest
    g = _guest(client)
    assert post(g, "/api/logs/verbose", {"on": True}).status_code == 403


def test_the_detailed_log_switch_refuses_anonymous(anon):
    from conftest import post
    assert post(anon, "/api/logs/verbose", {"on": True}).status_code in (401, 403)


def test_one_time_full_reads_are_remembered(client):
    from reviewarr import settings
    settings.update_section("tracearr", rev=2)
    settings.update_section("tautulli", rev=2)
    s = settings.load_settings()
    assert s["tracearr"]["rev"] == 2 and s["tautulli"]["rev"] == 2   # dropped before: every sync read everything again


def test_an_account_key_reads_the_profiles_marks_with_its_id(monkeypatch):
    sent = []
    monkeypatch.setattr(silo.SERVER, "_patient", lambda path, q, t, where, token=None, headers=None: sent.append(headers) or {"items": [], "page": {}})
    silo.SERVER.watched_with_key("sa_" + "c" * 40, profile="p1")
    assert sent == [{"X-Profile-Id": "p1"}]
