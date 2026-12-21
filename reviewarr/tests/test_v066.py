"""Season reminders only for finished seasons, Generate here, faster person pages."""
import os

from conftest import new_client, post
from reviewarr import ai, library, secretbox, tmdb


def _season(n=1, eps=8):
    return {"key": "s9", "level": "season", "show_key": "sh9", "season": n, "eps_total": eps, "eps_seen": eps}


def test_a_season_still_on_air_is_not_finished(monkeypatch):
    monkeypatch.setitem(library.lib["items"], "sh9", {"key": "sh9", "level": "show", "imdb": "tt999"})
    shows = tmdb.tmdb_cache["shows"]
    monkeypatch.setitem(shows, "tt999", {"status": "Returning Series", "next_ep": {"season": 1, "episode": 9}, "seasons": {"1": 12}})
    assert tmdb.season_airing(_season())                      # its next episode belongs to this season
    shows["tt999"] = {"status": "Returning Series", "next_ep": {}, "seasons": {"1": 12}}
    assert tmdb.season_airing(_season())                      # on air, TMDB counts 12 episodes, the server has 8
    shows["tt999"] = {"status": "Returning Series", "next_ep": {"season": 2, "episode": 1}, "seasons": {"1": 8, "2": 10}}
    assert not tmdb.season_airing(_season())                  # season 1 is complete, the next one is season 2
    shows["tt999"] = {"status": "Ended", "next_ep": {}, "seasons": {"1": 12}}
    assert not tmdb.season_airing(_season())                  # an ended show never holds a reminder back
    shows.pop("tt999")
    assert not tmdb.season_airing(_season())                  # nothing known without TMDB
    assert not tmdb.season_airing({"level": "season", "show_key": "nope", "season": None})


def test_tmdb_lookup_keeps_the_episode_count_of_each_season(monkeypatch):
    answers = {"/find/tt1": {"tv_results": [{"id": 5}]},
               "/tv/5": {"status": "Returning Series", "next_episode_to_air": {"season_number": 3, "episode_number": 2, "air_date": "2026-12-01"},
                         "seasons": [{"season_number": 0, "episode_count": 4}, {"season_number": 3, "episode_count": 10},
                                     {"season_number": "x", "episode_count": 1}, "junk"]}}
    monkeypatch.setattr(tmdb, "tmdb_get", lambda path, **k: answers[path])
    e = tmdb.tmdb_lookup("tt1")
    assert e["seasons"] == {"0": 4, "3": 10} and e["next_ep"]["season"] == 3


def test_generate_here_needs_a_configured_api_and_writes_the_draft(client, monkeypatch):
    assert client.get("/api/me/assistant").json["api"] == []   # no key: the button is not shown
    secretbox.set_secret("anthropic_key", "sk-test-gen-1")
    assert client.get("/api/me/assistant").json["api"] == ["anthropic"]   # a key: Generate here appears
    monkeypatch.setattr(ai, "_post", lambda url, payload, headers, timeout=240: {
        "stop_reason": "end_turn", "content": [{"type": "text", "text": "TITLE: A calm film\nREVIEW:\nIt stays with you."}]})
    r = post(client, "/api/review-draft", {"key": "101", "notes": "quiet", "rating": 8}).json
    assert r["ok"] and r["title"] == "A calm film" and r["body"] == "It stays with you."
    monkeypatch.setattr(ai, "_post", lambda url, payload, headers, timeout=240: {"stop_reason": "refusal", "content": []})
    r = post(client, "/api/review-draft", {"key": "101"})
    assert r.status_code == 502 and "declined" in r.json["msg"]


def test_person_page_starts_loading_on_hover():
    js = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "static", "person.js"), encoding="utf-8").read()   # moved out of app.js in 0.8.4
    assert "function personData(" in js and '"pointerover"' in js and 'class="plot pbio pwait"' in js


def _static(name):
    return open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "static", name), encoding="utf-8").read()


def test_the_guide_has_a_summary_and_folded_details_for_every_section():
    import re
    html = _static("help.html")
    sections = re.findall(r'<section class="hsec" data-g="([^"]+)">\s*<h2 id="help-([a-z0-9-]+)">.*?</h2>\s*<p class="lead">([^<]+)</p>\s*'
                          r'<details class="more"( open)?><summary>Details</summary>', html, re.S)
    assert len(sections) == html.count("<h2 ") >= 20               # no section left outside the new layout
    assert all(lead.strip() for _, _, lead, _ in sections)
    assert html.count("<section") == html.count("</section>") and html.count("<details") == html.count("</details>")
    assert 'id="help-q"' in html and 'class="hquick"' in html


def test_the_guide_lives_in_its_own_script_loaded_before_app_js():
    idx, js = _static("index.html"), _static("help.js")
    assert idx.index("/static/help.js") < idx.index("/static/app.js")
    assert "async function viewHelp" in js and "async function viewHelp" not in _static("app.js")


def test_only_the_no_cookie_youtube_player_may_be_framed(client):
    csp = client.get("/").headers["Content-Security-Policy"]
    rules = dict(r.strip().split(" ", 1) for r in csp.split(";"))
    assert rules["frame-src"] == "https://www.youtube-nocookie.com"
    assert rules["default-src"] == "'self'" and rules["script-src"] == "'self'" and rules["frame-ancestors"] == "'none'"
    assert "child-src" not in rules and "*" not in csp


def test_calendar_events_carry_plots_and_a_checked_trailer_id():
    from reviewarr import arr
    assert arr.youtube_id("dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    for bad in ("", None, "abc", "dQw4w9WgXcQ&x=1", "javascript:x", "../../evil/", "dQw4w9WgXcQQ"):
        assert arr.youtube_id(bad) == ""
    long = "word " * 200
    out = arr.plot(long)
    assert len(out) <= 601 and out.endswith("…") and arr.plot("  a \n b ") == "a b"


def test_calendar_needs_sign_in_and_the_day_view_loads_before_app_js(anon):
    assert anon.get("/api/calendar?start=2026-11-21&days=31").status_code == 401
    idx, js = _static("index.html"), _static("calendar.js")
    assert idx.index("/static/calendar.js") < idx.index("/static/app.js")
    assert "async function viewCalendar" in js and "async function viewCalendar" not in _static("app.js")
    # the player address is built only from a checked id, after a click or a hover (0.6.7: the player lives in trailer.js)
    tj = _static("trailer.js")
    assert 'YT_ORIGIN + "/embed/" + encodeURIComponent(id)' in tj and 'const YT_ORIGIN = "https://www.youtube-nocookie.com"' in tj
    assert "YT_ID.test(id" in tj and "YT_ID.test(o.id" in tj


def test_radarr_and_sonarr_events_bring_their_plots_and_trailer(monkeypatch):
    from datetime import date
    from reviewarr import arr
    movie = {"title": "Saltwater Kings", "year": 2026, "digitalRelease": "2026-11-21T00:00:00Z", "imdbId": "tt1234567", "tmdbId": 5,
             "overview": "Two brothers  take a boat.", "youTubeTrailerId": "dQw4w9WgXcQ"}
    ep = {"airDateUtc": "2026-11-21T20:00:00Z", "seasonNumber": 2, "episodeNumber": 5, "title": "The Signal Box", "overview": "Mara opens the ledger.",
          "series": {"id": 9, "title": "The Northern Line", "overview": "A remote station."}}
    two = [dict(ep), dict(ep, episodeNumber=6, overview="More spoilers.")]
    monkeypatch.setattr(arr, "_fetch", lambda app, s, e: [movie] if app == "radarr" else feed)
    d = date(2026, 11, 21)
    m = arr.movie_events(d, d)[0]
    assert m["overview"] == "Two brothers take a boat." and m["trailer"] == "dQw4w9WgXcQ"
    movie["youTubeTrailerId"] = "<script>"
    assert arr.movie_events(d, d)[0]["trailer"] == ""
    feed = [ep]
    e = arr.episode_events(d, d)[0]
    assert e["overview"] == "A remote station." and e["ep_overview"] == "Mara opens the ledger."
    feed = two                                                    # several episodes on one day: no single episode plot
    assert arr.episode_events(d, d)[0]["ep_overview"] == ""


def test_the_channel_comes_only_from_known_values(monkeypatch):
    import importlib
    import reviewarr
    try:
        for ch, commit, want in (("develop", "a1b2c3d4e5f6", ("develop", "a1b2c3d")), ("stable", "", ("stable", "")),
                                 ("<b>x</b>", "not-a-commit;rm", ("", "")), ("", "ABCDEF1", ("", ""))):
            monkeypatch.setenv("REVIEWARR_CHANNEL", ch)
            monkeypatch.setenv("REVIEWARR_COMMIT", commit)
            importlib.reload(reviewarr)
            assert (reviewarr.CHANNEL, reviewarr.COMMIT) == want
    finally:
        monkeypatch.delenv("REVIEWARR_CHANNEL", raising=False)
        monkeypatch.delenv("REVIEWARR_COMMIT", raising=False)
        importlib.reload(reviewarr)


def test_the_status_tells_the_channel(client):
    j = client.get("/api/auth/status").json
    assert j["channel"] in ("", "stable", "develop") and "commit" in j
    assert new_client(client).get("/api/auth/status").json["channel"] is None   # 0.7.0: only after sign-in
