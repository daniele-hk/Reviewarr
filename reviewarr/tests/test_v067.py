"""0.6.7: person page fix, Day view in 16:9 with trailers on hover, trailers for seasons / shows / anime, the trailer
theatre, backups with a visible result and a folder of their own."""
import io
import json
import os
import re

from conftest import OWNER_PW, TMP, login, new_client, post

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "static")


def _read(name):
    return open(os.path.join(STATIC, name), encoding="utf-8").read()


# --------------------------------------------------------------------------
# person page: the biography placeholder no longer uses the overlay's class
# --------------------------------------------------------------------------
def test_the_loading_class_belongs_to_the_page_overlay_only():
    # .loading is the full-screen overlay (position:fixed, blur). The person page biography placeholder used it too,
    # so for a moment its three bars were spread across a blurred screen while the biography loaded.
    pat = re.compile(r'class(?:Name)?\s*=\s*["\'][^"\']*\bloading\b|classList\.(?:add|toggle)\(\s*["\']loading["\']')
    for name in ("app.js", "calendar.js", "help.js", "trailer.js"):
        assert not pat.search(_read(name)), name
    assert _read("index.html").count('class="loading"') == 1
    css = _read("app.css")
    assert ".pbio.pwait{" in css and ".pbio.loading" not in css


# --------------------------------------------------------------------------
# trailers: lookups in the background, answers from the cache
# --------------------------------------------------------------------------
def _trailers(monkeypatch, cache=None):
    from reviewarr import tmdb, trailers
    store = dict(cache or {})
    queued = []
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(tmdb, "_meta_get", lambda k, age: store.get(k))
    monkeypatch.setattr(tmdb, "_meta_put", lambda k, v: store.__setitem__(k, v))
    monkeypatch.setattr(trailers, "_queue", lambda k, fn, *a: queued.append((k, fn.__name__, a)))
    return trailers, store, queued


def test_calendar_trailers_come_from_the_cache_and_missing_ones_are_queued(monkeypatch):
    trailers, _, queued = _trailers(monkeypatch, {"trl2:t:tvdb42:3": {"y": "abcdefghijk", "src": "season", "at": 0}})
    ev = [{"kind": "episode", "title": "Show", "tvdb": 42, "imdb": "tt1", "season": 3},
          {"kind": "episode", "title": "Other", "tvdb": 43, "imdb": "", "season": 1},
          {"kind": "movie", "title": "Film", "tmdb": 77, "trailer": ""},
          {"kind": "movie", "title": "Radarr's", "tmdb": 78, "trailer": "zzzzzzzzzzz"}]
    assert trailers.attach(ev) == 2
    assert ev[0]["trailer"] == "abcdefghijk" and ev[0]["trailer_of"] == "season"
    assert ev[1]["trailer"] == "" and ev[3]["trailer"] == "zzzzzzzzzzz"   # Radarr's own trailer is kept (TMDB's are only alternatives)
    assert [q[0] for q in queued] == ["trl2:t:tvdb43:1", "trl2:m:77", "trl2:m:78"]


def test_the_viewers_country_comes_first_and_the_others_are_alternatives(monkeypatch):
    v = [["usTrailer01", "US"], ["itTrailer01", "IT"], ["gbTrailer01", "GB"], ["xxTrailer01", ""], ["yyTrailer01", ""]]
    trailers, _, _ = _trailers(monkeypatch, {"trl2:m:9": {"y": "usTrailer01", "v": v, "at": 0}})
    ev = [{"kind": "movie", "title": "x", "tmdb": 9}]
    trailers.attach(ev, "", "it")
    assert ev[0]["trailer"] == "itTrailer01" and ev[0]["trailer_alt"] == ["usTrailer01", "gbTrailer01", "xxTrailer01"]
    ev = [{"kind": "movie", "title": "x", "tmdb": 9, "trailer": "radarrOwn01"}]
    trailers.attach(ev, "", "")
    assert ev[0]["trailer"] == "radarrOwn01" and ev[0]["trailer_alt"][0] == "usTrailer01"


def test_candidates_are_youtube_trailers_best_first(monkeypatch):
    from reviewarr import trailers
    vids = [{"site": "YouTube", "type": "Teaser", "key": "teaserAAAAA", "iso_639_1": "en"},
            {"site": "YouTube", "type": "Trailer", "key": "trailerBBBB", "iso_639_1": "en", "iso_3166_1": "us"},
            {"site": "Vimeo", "type": "Trailer", "key": "vimeoCCCCCC"},
            {"site": "YouTube", "type": "Trailer", "key": "bad key"},
            {"site": "YouTube", "type": "Featurette", "key": "featureDDDD"}]
    assert trailers._cands(vids, "en") == [["trailerBBBB", "US"], ["teaserAAAAA", ""]]


def test_only_the_day_on_screen_is_looked_up(monkeypatch):
    trailers, _, queued = _trailers(monkeypatch)
    from reviewarr import mal
    monkeypatch.setattr(mal, "load_ids", lambda download=True: {"tvdb": {}})
    ev = [{"kind": "movie", "title": "Today", "tmdb": 1, "date": "2026-11-21"},
          {"kind": "movie", "title": "Later", "tmdb": 2, "date": "2026-12-01"}]
    assert trailers.attach(ev, "2026-11-21") == 1 and [q[0] for q in queued] == ["trl2:m:1"]


def test_anime_waits_for_the_id_table_instead_of_remembering_not_found(monkeypatch):
    trailers, store, queued = _trailers(monkeypatch)
    from reviewarr import mal
    asked = []
    monkeypatch.setattr(mal, "load_ids", lambda download=True: asked.append(download) or {"tvdb": {}})
    monkeypatch.setattr(trailers, "_table", {"asked": 0.0})
    started = []
    monkeypatch.setattr(trailers.threading, "Thread", lambda **kw: type("T", (), {"start": lambda self: started.append(kw["name"])})())
    ev = [{"kind": "episode", "title": "A", "tvdb": 5, "season": 1, "episode": 2, "anime": True, "date": "2026-11-21"}]
    assert trailers.attach(ev, "2026-11-21") == 1
    assert not queued and not store and started == ["anime-ids"]   # downloaded in the background, nothing cached
    trailers.attach([{"kind": "episode", "title": "B", "tvdb": 6, "season": 1, "date": "2026-11-21"}], "2026-11-21")
    assert started == ["anime-ids"]   # asked once, not at every visit


def test_a_show_the_id_table_knows_is_an_anime_whatever_sonarr_says(monkeypatch):
    trailers, _, queued = _trailers(monkeypatch)
    from reviewarr import mal
    monkeypatch.setattr(mal, "load_ids", lambda download=True: {"tvdb": {("77", 2): [(0, 999)]}})
    trailers.attach([{"kind": "episode", "title": "C", "tvdb": 77, "season": 2, "episode": 1, "date": "d"}], "d")
    assert queued[0][1] == "_anime" and queued[0][2][0] == 999


def test_a_cached_value_that_is_not_a_youtube_id_is_never_used(monkeypatch):
    trailers, _, _ = _trailers(monkeypatch, {"trl2:m:5": {"y": "javascript:alert(1)", "v": [["javascript:alert(1)", ""]], "at": 0}})
    ev = [{"kind": "movie", "title": "x", "tmdb": 5}]
    trailers.attach(ev)
    assert ev[0]["trailer"] == ""


def test_anime_uses_the_mal_entry_of_that_season(monkeypatch):
    trailers, _, queued = _trailers(monkeypatch)
    from reviewarr import mal
    monkeypatch.setattr(mal, "load_ids", lambda download=True: {"tvdb": {("500", 1): [(0, 111), (12, 222)]}})
    trailers.attach([{"kind": "episode", "title": "A", "tvdb": 500, "season": 1, "episode": 15, "anime": True}])
    trailers.attach([{"kind": "episode", "title": "A", "tvdb": 500, "season": 1, "episode": 3, "anime": True}])
    assert [q[2][0] for q in queued] == [222, 111] and all(q[1] == "_anime" for q in queued)


def test_a_season_trailer_wins_then_the_show_trailer(monkeypatch):
    from reviewarr import tmdb, trailers
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(tmdb, "tv_info", lambda tid: {"lang": "ja"})
    vids = {"/tv/9/season/2/videos": [], "/tv/9/videos": [{"site": "YouTube", "type": "Trailer", "key": "showtrailer", "iso_639_1": "ja"}]}
    asked = []

    def fake_get(path, **params):
        asked.append((path, params))
        return {"results": vids.get(path, [])}
    monkeypatch.setattr(tmdb, "tmdb_get", fake_get)
    assert trailers._tv(9, "", "", 2) == {"v": [["showtrailer", ""]], "src": "show"}
    assert "ja" in asked[0][1]["include_video_language"]   # trailers in the original language are asked too
    vids["/tv/9/season/2/videos"] = [{"site": "YouTube", "type": "Trailer", "key": "seasontrail", "iso_639_1": "en"}]
    assert trailers._tv(9, "", "", 2) == {"v": [["seasontrail", ""], ["showtrailer", ""]], "src": "season"}


def test_anilist_trailer_only_from_youtube(monkeypatch):
    from reviewarr import mal, trailers
    monkeypatch.setattr(mal, "_al", {"last": 0.0, "lock": __import__("threading").Lock()})
    answer = {"data": {"Media": {"trailer": {"id": "anilistYT01", "site": "youtube"}}}}
    sent = []

    class R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_open(req, timeout=20, **kw):
        sent.append(req)
        return R(json.dumps(answer).encode())
    monkeypatch.setattr(trailers, "urlopen", fake_open)
    assert trailers._anilist(321) == {"v": [["anilistYT01", ""]], "src": "anilist"}
    assert sent[0].full_url == "https://graphql.anilist.co" and json.loads(sent[0].data)["variables"] == {"m": 321}
    answer["data"]["Media"]["trailer"] = {"id": "x123", "site": "dailymotion"}
    assert trailers._anilist(321)["v"] == []


def test_calendar_api_hides_the_lookup_ids(client, monkeypatch):
    from reviewarr import arr
    monkeypatch.setattr(arr, "events", lambda s, e, r=None: [{"date": s.isoformat(), "kind": "episode", "title": "S", "sub": "S01E01", "source": "sonarr",
                                                               "key": "", "have": False, "imdb": "", "tvdb": 1, "tmdb_tv": 2, "episode": 1, "season": 1}])
    from datetime import date
    j = client.get("/api/calendar?days=1&trailers=" + date.today().isoformat()).json
    assert "trailers_pending" in j and j["events"] and not any(k in j["events"][0] for k in ("tvdb", "tmdb_tv", "episode"))


def test_calendar_api_needs_a_session(client):
    assert new_client(client).get("/api/calendar?days=1&trailers=1").status_code == 401


# --------------------------------------------------------------------------
# the UI: trailer theatre, hover player, Day view header
# --------------------------------------------------------------------------
def test_trailer_script_is_loaded_before_the_calendar():
    html = _read("index.html")
    assert html.index("/static/trailer.js") < html.index("/static/calendar.js") < html.index("/static/app.js")
    assert "const YT_ID" in _read("trailer.js") and "const YT_ID" not in _read("calendar.js")


def test_trailers_play_in_the_app_and_only_talk_to_the_youtube_player():
    js, app = _read("trailer.js"), _read("app.js")
    assert 'const YT_ORIGIN = "https://www.youtube-nocookie.com"' in js and "postMessage(" in js
    assert re.findall(r"postMessage\([^;]*?,\s*(\w+)\)", js) == ["YT_ORIGIN", "YT_ORIGIN"]   # never "*"
    # what the player sends back: only from the exact origin AND that player's own window, only numbers are read
    assert 'e.origin !== YT_ORIGIN' in js and "fr.contentWindow === e.source" in js and "Number(info.currentTime)" in js
    assert "controls=0" in js and "disablekb=1" in js   # the Day view player shows none of YouTube's controls
    assert 'setAttribute("sandbox"' in js and "&mute=1" in js
    assert "data-trailer=" in app and 'href="https://www.youtube.com/watch?v=${esc(m.trailer)}"' not in app
    assert 'pref("hoverTrailers", true)' in _read("calendar.js") and 'wirePref("w-hovertr", "hoverTrailers"' in _read("account.js")   # Settings › Profile & look: account.js (0.8.11)


def test_day_view_header_and_hover_colours():
    cal, css = _read("calendar.js"), _read("app.css")
    assert "todaypill" not in cal and "todaypill" not in css and 'class="calnav"' in cal
    assert ".calnav{display:grid;grid-template-columns:38px 300px 38px auto" in css
    assert ".dvban{position:relative;aspect-ratio:16/9" in css and ".dvcard.m{--k:#ffc230" in css
    assert ".dvlist{display:grid;gap:20px;max-width:1060px;margin:0 auto}" in css   # centred
    assert "align-self:center}" in css[css.index(".dvban{"):css.index(".dvban{") + 140]   # the picture centred in the card
    assert "bezel" not in css and ".dvplay" not in css   # no circle of ours over the picture or the trailer
    assert "@media (min-width:981px){.dvcard:not(.open) .dvinfo{contain:size}}" in css   # every card as tall as its picture
    assert "pointer-events:none" in css[css.index(".dvban iframe{"):css.index(".dvban iframe{") + 300]
    assert ".theatre.dark .th-scr{" in css and "@property --thr" in css


def test_library_titles_offer_their_trailer():
    from reviewarr import library
    i = {"key": "x1", "level": "movie", "imdb": "", "trailer": {"key": "abcdefghijk", "name": "Official"}}
    assert any(l["id"] == "trailer" and l["url"].endswith("v=abcdefghijk") for l in library.links_of(i))
    i["trailer"] = {"key": "bad key!", "name": "x"}
    assert not any(l["id"] == "trailer" for l in library.links_of(i))


# --------------------------------------------------------------------------
# backups: the result is shown, the folder can be outside the data folder
# --------------------------------------------------------------------------
def test_backup_folder_comes_only_from_the_container(monkeypatch, tmp_path):
    from reviewarr import backups
    monkeypatch.delenv("REVIEWARR_BACKUP_DIR", raising=False)
    assert backups.backup_dir() == (backups.BACKUP_DIR, "")
    monkeypatch.setenv("REVIEWARR_BACKUP_DIR", "/backups")
    if not os.path.exists("/backups"):
        assert backups.backup_dir() == (backups.BACKUP_DIR, "")   # the template's default, its path left empty: silent
    monkeypatch.setenv("REVIEWARR_BACKUP_DIR", str(tmp_path / "missing"))
    d, problem = backups.backup_dir()
    assert d == backups.BACKUP_DIR and "does not exist" in problem
    monkeypatch.setenv("REVIEWARR_BACKUP_DIR", str(tmp_path))
    assert backups.backup_dir() == (os.path.realpath(str(tmp_path)), "")


def test_backups_go_to_the_folder_and_old_ones_stay_listed(client, monkeypatch, tmp_path):
    from reviewarr import backups
    monkeypatch.delenv("REVIEWARR_BACKUP_DIR", raising=False)
    made = post(client, "/api/backups/run").json["name"]
    old = "reviews-20200101-000000-manual.db"   # made before the folder changed (another name: both would share the second)
    os.replace(os.path.join(backups.BACKUP_DIR, made), os.path.join(backups.BACKUP_DIR, old))
    monkeypatch.setenv("REVIEWARR_BACKUP_DIR", str(tmp_path))
    r = post(client, "/api/backups/run").json
    assert r["ok"] and os.path.exists(os.path.join(str(tmp_path), r["name"]))
    j = client.get("/api/backups").json
    assert j["folder"]["external"] and not j["folder"]["problem"]
    rows = {b["name"]: b for b in j["backups"]}
    assert rows[old]["old_place"] and not rows[r["name"]]["old_place"]
    assert backups.backup_path(old) and backups.backup_path("../" + old) is None
    assert j["config"]["result"]["ok"] and j["config"]["result"]["what"] == "manual"


def test_a_failed_backup_shows_the_reason(client, monkeypatch):
    from reviewarr import backups

    def boom(tag=""):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(backups, "make_backup", boom)
    r = post(client, "/api/backups/run")
    assert r.status_code == 500 and r.json["msg"] == "No space left on the disk."
    res = client.get("/api/backups").json["config"]["result"]
    assert res["ok"] is False and res["msg"] == "No space left on the disk."


def test_full_backup_and_restore_results_are_recorded(client):
    assert post(client, "/api/backups/export", {"password": OWNER_PW}).status_code == 200
    assert client.get("/api/backups").json["config"]["result"]["what"] == "full"
    assert post(client, "/api/backups/restore", {"name": "reviews-20990101-000000.db", "password": OWNER_PW}).status_code == 404
    res = client.get("/api/backups").json["config"]["result"]
    assert res["what"] == "restore" and res["ok"] is False


def test_backup_routes_stay_reserved(client):
    assert post(client, "/api/users", {"username": "member", "password": "Guest-word-123!", "role": "user"}).json["ok"]
    m = new_client(client)
    login(m, "member", "Guest-word-123!")
    assert m.get("/api/backups").status_code == 403 and post(m, "/api/backups/run").status_code == 403
    assert new_client(client).get("/api/backups").status_code == 401


def test_template_maps_the_backup_folder():
    xml = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "reviewarr.xml"), encoding="utf-8").read()
    assert 'Target="/backups"' in xml and 'Target="REVIEWARR_BACKUP_DIR" Default="/backups"' in xml


def test_guide_describes_the_new_things():
    h = _read("help.html")
    assert "update script" not in h
    for words in ("Click to unmute", "AniList", "REVIEWARR_BACKUP_DIR", "It is a <b>download</b>", "the room darkens"):
        assert words in h, words
    assert TMP   # the test data folder is in use (never the real one)


def test_a_develop_build_gives_its_assets_a_new_address(anon, monkeypatch):
    import reviewarr
    from reviewarr import VERSION
    r = anon.get("/")
    assert '?v=%s"' % VERSION in r.get_data(as_text=True)
    monkeypatch.setattr(reviewarr, "CHANNEL", "develop")
    monkeypatch.setattr(reviewarr, "COMMIT", "abc1234")
    r = anon.get("/")
    html = r.get_data(as_text=True)
    assert html.count('?v=%s-abc1234"' % VERSION) == 94 and '?v=%s"' % VERSION not in html   # app.css + scripts (0.9.9: pillmenu, pagestate, unsaved, otherpage, channels, homecoming, bootretry, loading; 0.9.8: imgretry, signin; 0.9.7: sharedreviews, comments; 0.9.6: libdesk, uiicons, nexttitle; 0.9.5: keys, phoneback, collections, statrings, libselect, hlpage, libphone; 0.9.3: support; 0.9.1: recap, notyet, datepick; 0.9.0: diary, updates; 0.8.19: reviewstack; 0.8.18: libimport, onboard; 0.8.17: secsettings, integmap, dscedit; 0.8.16: nowplaying, timeline; 0.8.15: myrating; 0.8.14: hubservers; silowl became watchlist; 0.8.13: history, backups, fixmatch, markwatched, silowl; 0.8.12: theme; 0.8.11: dropdowns, following, settings; 0.8.10: serverwatch, statsplus, invite, jumpback, notifyrules, watchchart; notices.js since 0.6.8; system, review, myreviews, tools, account since 0.6.9; titlebuttons, libsettings since 0.7.2; users, media since 0.7.3; assistant, integrations since 0.7.4; ratings since 0.8.1; notes, queue, palette, details, datefmt since 0.8.2; reviewon, filters, library, manual since 0.8.3; person, similar since 0.8.4; discover, dschide, dsclist since 0.8.6; requests, reqcenter since 0.8.7; plexwl, issues since 0.8.8; care since 0.8.9)
    assert r.headers["Cache-Control"] == "no-cache" and "script-src 'self'" in r.headers["Content-Security-Policy"]


def test_refused_trailers_fall_back_and_a_late_trailer_starts_under_the_pointer():
    js, cal = _read("trailer.js"), _read("calendar.js")
    assert 'd.event === "onError"' in js and '"rv-refused"' in js and "ban.dataset.alt = alts.join" in js
    assert 'ban.matches(":hover")' in js
    assert "data-alt=" in cal and "function dvFit(" in cal


def test_anilist_trailer_survives_a_season_tmdb_does_not_have(monkeypatch):
    import urllib.error
    from reviewarr import tmdb, trailers
    monkeypatch.setattr(trailers, "_anilist", lambda m: {"v": [["anilistYT01", ""]], "src": "anilist"})
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(tmdb, "tv_info", lambda tid: {"lang": "ja"})

    def fake_get(path, **params):
        if "/season/" in path:
            raise urllib.error.HTTPError(path, 404, "Not Found", {}, None)
        raise urllib.error.HTTPError(path, 500, "Server Error", {}, None)
    monkeypatch.setattr(tmdb, "tmdb_get", fake_get)
    assert trailers._anime(5, 9, "", "", 3) == {"v": [["anilistYT01", ""]], "src": "anilist"}   # TMDB failing never loses it
    assert trailers._videos("/tv/9/season/3/videos", "ja") == []   # a season TMDB lacks = no videos, not an error


def test_anilist_trailer_stays_first_whatever_the_country(monkeypatch):
    v = [["anilistYT01", ""], ["itTrailer01", "IT"]]
    trailers, _, _ = _trailers(monkeypatch, {"trl2:m:4": {"y": "anilistYT01", "v": v, "src": "anilist", "at": 0}})
    ev = [{"kind": "movie", "title": "x", "tmdb": 4}]
    trailers.attach(ev, "", "IT")
    assert ev[0]["trailer"] == "anilistYT01"


def test_episodes_show_their_own_plot_or_the_shows_never_both():
    cal = _read("calendar.js")
    assert "const epPlot = !movie && !!e.ep_overview;" in cal and "e.overview && !epPlot" in cal and "${epPlot ? `<div class=\"dvspoil\"" in cal
