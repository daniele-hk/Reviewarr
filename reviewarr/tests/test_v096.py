"""0.9.6: Soon in theaters without TMDB, the age of the last scan, the scale of text sizes, the greys of the themes."""
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from conftest import login, post
from reviewarr import arr, library, tmdb
from reviewarr.settings import update_section

STATIC = Path(__file__).resolve().parents[1] / "src" / "static"


def _radarr(client, monkeypatch):
    post(client, "/api/settings/integrations", {"values": {"radarr_url": "http://radarr:7878"}, "secrets": {"radarr_key": "radarrkey123"}})
    arr._cache.clear()
    monkeypatch.setattr(tmdb, "key", lambda: "")
    day = lambda n: (date.today() + timedelta(days=n)).isoformat() + "T00:00:00Z"
    rows = [{"title": "Later <b>", "year": 2027, "tmdbId": 2, "imdbId": "tt2", "inCinemas": day(40), "youTubeTrailerId": '"><script>'},
            {"title": "Soon", "year": 2027, "tmdbId": 1, "imdbId": "tt1", "inCinemas": day(5), "digitalRelease": day(9),
             "images": [{"coverType": "poster", "remoteUrl": "https://evil.example/x.jpg"}]},
            {"title": "Out", "year": 2026, "tmdbId": 3, "inCinemas": day(-5)}, {"title": "Far", "year": 2027, "tmdbId": 4, "inCinemas": day(200)},
            {"title": "At home only", "year": 2026, "tmdbId": 5, "digitalRelease": day(5)}]
    monkeypatch.setattr(arr, "_get", lambda app, path, **k: rows)


def test_theaters_without_tmdb_shows_the_movies_of_radarr(client, monkeypatch):
    _radarr(client, monkeypatch)
    j = client.get("/api/theaters").json
    assert j["enabled"] and j["source"] == "radarr"
    assert [(m["title"], m["days"]) for m in j["items"]] == [("Soon", 5), ("Later <b>", 40)]
    assert j["items"][0]["art"] == "" and j["items"][1]["trailer"] == ""   # an address or a trailer id that is not one never reaches the page


def test_theaters_with_neither_says_what_is_missing(client, monkeypatch):
    monkeypatch.setattr(tmdb, "key", lambda: "")
    j = client.get("/api/theaters").json
    assert not j["enabled"] and j["items"] == [] and j["source"] == "tmdb"


def test_theaters_needs_a_sign_in(anon):
    assert anon.get("/api/theaters").status_code == 401


def test_theaters_for_a_user_gives_no_radarr_address_and_no_add(client, monkeypatch):
    _radarr(client, monkeypatch)
    post(client, "/api/users", {"username": "guest", "password": "Guest-pass-1!", "role": "user"})
    login(client, "guest", "Guest-pass-1!")
    r = client.get("/api/theaters")
    assert r.json["can_add"] is False and "radarr:7878" not in r.get_data(as_text=True)


@pytest.mark.parametrize("hours,schedule,want", [(1, {"enabled": True, "mode": "24h"}, "ok"), (71, {"enabled": True, "mode": "24h"}, "ok"),
                                                (100, {"enabled": True, "mode": "24h"}, "old"), (400, {"enabled": True, "mode": "24h"}, "off"),
                                                (170, {"enabled": True, "mode": "cron", "cron": "0 4 * * 1"}, "ok"),
                                                (300, {"enabled": True, "mode": "cron", "cron": "0 4 * * 1"}, "old"),
                                                (100, {"enabled": False}, "old"), (400, {"enabled": False}, "off"),
                                                (100, {"enabled": True, "mode": "cron", "cron": "nonsense"}, "old")])
def test_the_dot_knows_how_old_the_last_scan_is(client, monkeypatch, hours, schedule, want):
    update_section("schedule", **schedule)
    monkeypatch.setitem(library.lib, "scanned_at", (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds"))
    r = client.get("/api/state"); assert r.status_code == 200, r.get_data(as_text=True)[:300]
    assert r.json["scan_age"] == want


def test_never_scanned_has_no_age(client, monkeypatch):
    monkeypatch.setitem(library.lib, "scanned_at", None)
    assert library.scan_age() == ""


def test_text_sizes_stay_on_the_scale():
    """New rules use these sizes; the few outside are tiny badges and big numbers."""
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    scale = {11, 12, 13, 14, 15, 16, 18, 20, 22, 24, 0}
    odd = [float(x) for x in re.findall(r"font-size:\s*([\d.]+)px", css) if float(x) not in scale]
    assert len(odd) <= 24 and all(x < 10 or x == 19 or x > 26 for x in odd), sorted(odd)


def _light(h):
    v = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    v = [x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in v]
    return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]


def test_the_faintest_grey_of_every_theme_can_be_read():
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    themes = re.findall(r'^\[data-theme="(\w+)"\]\{(--[^}]*--dim:[^}]*)\}', css, re.M)
    assert len(themes) == 10
    for name, body in themes:
        c = dict(re.findall(r"--(\w+):(#[0-9a-f]{6})", body))
        for ground in ("bg", "panel"):
            a, b = sorted((_light(c["dim"]), _light(c[ground])))
            assert (b + .05) / (a + .05) >= 4.5, (name, ground)


def test_one_edit_on_the_title_page_opens_the_review_in_front():
    assert "r-edit" not in (STATIC / "review.js").read_text(encoding="utf-8")
    assert "rvEditTab()" in (STATIC / "app.js").read_text(encoding="utf-8")


def test_memory_goes_back_after_a_scan_also_when_it_fails(client, monkeypatch):
    calls = []
    monkeypatch.setattr(library, "give_back", lambda: calls.append(library._by_ref["stamp"] is library.lib["items"]))
    monkeypatch.setattr(library, "_scan", lambda *a: None)
    library.scan()
    assert calls == [True]
    monkeypatch.setattr(library, "_scan", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        library.scan()
    assert calls == [True, True]


def test_giving_memory_back_works_on_every_system():
    from reviewarr.util import give_back
    give_back()
    give_back()


def test_memory_is_tidied_every_five_minutes(monkeypatch):
    from reviewarr import scheduler
    calls = []
    monkeypatch.setattr(scheduler, "give_back", lambda: calls.append(1))
    monkeypatch.setitem(scheduler._tidied, "at", 0)
    scheduler.tidy_memory()
    scheduler.tidy_memory()
    assert calls == [1]


def test_repeated_texts_are_kept_once_with_the_same_values():
    import json
    raw = {str(n): {"key": str(n), "show_title": "A long title %d" % (n % 2), "genres": ["Drama", "Crime %d" % (n % 2)], "season": n, "parts": [{"a": 1}, None], "x": None} for n in range(6)}
    a, before = json.loads(json.dumps(raw)), json.dumps(raw)
    lists = a["0"]["genres"]
    library.share_texts(a)
    assert json.dumps(a) == before and a["0"]["genres"] is lists   # the same lists: nobody is left with an old one
    assert a["0"]["show_title"] is a["2"]["show_title"] and a["1"]["genres"][0] is a["4"]["genres"][0]


def test_the_container_sets_how_memory_is_kept():
    docker = (STATIC.parent / "Dockerfile").read_text(encoding="utf-8")
    assert "ENV MALLOC_ARENA_MAX=2 MALLOC_TRIM_THRESHOLD_=131072 MALLOC_MMAP_THRESHOLD_=131072" in docker


def test_tmdb_answers_are_kept_as_text_and_the_file_stays_the_same(monkeypatch, tmp_path):
    import json
    path = tmp_path / "tmdb_meta.json"
    path.write_text(json.dumps({"find:tt1": {"id": "5", "at": 9e9}, "old": {"id": "é \" x", "at": 1}}), encoding="utf-8")
    monkeypatch.setattr(tmdb, "_META_PATH", str(path))
    monkeypatch.setitem(tmdb._meta, "data", None)
    monkeypatch.setitem(tmdb._dirty, "since", 0.0)
    assert tmdb._meta_get("find:tt1", 1)["id"] == "5" and tmdb._meta_get("old", 60) is None and tmdb._meta_get("none", 60) is None
    tmdb._meta_put("new", {"c": ["Japan"]})
    assert all(type(v) is str for v in tmdb._meta["data"].values())
    tmdb._meta_get("new", 60)["c"].append("x")   # what a page does with its answer never reaches the kept one
    assert tmdb._meta_get("new", 60)["c"] == ["Japan"]
    tmdb.flush_meta(force=True)
    kept = json.loads(path.read_text(encoding="utf-8"))
    assert kept["old"] == {"id": "é \" x", "at": 1} and kept["new"]["c"] == ["Japan"] and len(kept) == 3
    monkeypatch.setattr(tmdb, "meta_cap", lambda: 2)
    tmdb._meta_put("newer", {"c": []})
    tmdb.flush_meta(force=True)
    assert "old" not in tmdb._meta["data"] and "newer" in tmdb._meta["data"]   # the oldest answers go first


def test_an_address_cut_between_two_pieces_is_still_found():
    import io
    from reviewarr import cleanup
    text = "x" * 95 + '"/abcdef123456.jpg"' + "y" * 200
    assert any("/abcdef123456.jpg" in cleanup._TMDB_PATH.findall(t) for t in cleanup._pieces(io.StringIO(text), 100, 40))


def test_the_unused_pictures_are_counted_again_only_when_something_changed(client, monkeypatch):
    from reviewarr import cleanup
    calls, real = [], cleanup.scan
    monkeypatch.setattr(cleanup, "scan", lambda: calls.append(1) or real())
    monkeypatch.setitem(cleanup._counted, "v", None)
    first = cleanup.preview()
    assert cleanup.preview() == first and len(calls) == 1
    monkeypatch.setitem(library.lib, "scanned_at", "2030-01-01T00:00:00+00:00")
    cleanup.preview()
    assert len(calls) == 2
    cleanup.clean()   # what is removed is always looked for again
    assert len(calls) == 3


def test_a_scan_estimates_a_server_without_reading_its_whole_copy(client, monkeypatch):
    library._save_server_cache("silo", ({"si-1": {"key": "si-1", "level": "movie"}}, "s"), 41)
    monkeypatch.setattr(library, "read_json", lambda p, d, _r=library.read_json: _r(p, d) if p.endswith(".meta.json") else pytest.fail("the whole copy was read"))
    monkeypatch.setitem(library.scan_state, "done", 0)
    sub = library._segment(None, 0, "silo")
    sub("", 41, 0)
    assert library.scan_state["done"] == int(library.SEG * 0.99)
    library.drop_server_cache("silo")


def test_when_tmdb_does_not_answer_the_older_dates_are_shown_and_nobody_waits_twice(monkeypatch):
    import json
    import time
    calls = []

    def down(path, **k):
        calls.append(path)
        raise OSError("unreachable")
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(tmdb, "tmdb_get", down)
    monkeypatch.setattr(tmdb, "_dates_down", {})
    monkeypatch.setitem(tmdb._meta, "data", {"rel:7": json.dumps({"dates": {"IT": {"3": "2027-01-05"}}, "at": time.time() - 5 * 86400})})
    assert tmdb.release_dates(7) == tmdb.release_dates(7) == {"IT": {"3": "2027-01-05"}} and tmdb.release_dates(8) == tmdb.release_dates(8) == {}
    assert len(calls) == 2


def test_the_background_round_renews_the_dates_before_they_are_due(monkeypatch):
    import json
    import time
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(tmdb, "_dates_down", {})
    monkeypatch.setattr(tmdb, "flush_meta", lambda force=False: None)
    monkeypatch.setattr(tmdb, "tmdb_get", lambda path, **k: {"results": []})
    monkeypatch.setitem(tmdb._meta, "data", {"rel:%d" % n: json.dumps({"dates": {"IT": {}}, "at": time.time() - 2.7 * 86400}) for n in (1, 2)})
    assert tmdb.dates_ahead([1, 2]) == []
    jobs = tmdb.dates_ahead([1, 2], tmdb.DATES_EARLY)
    assert len(jobs) == 2
    tmdb.ahead(jobs)
    assert tmdb.dates_ahead([1, 2], tmdb.DATES_EARLY) == []


def test_the_published_image_is_signed_and_only_its_job_may_do_it():
    w = (STATIC.parents[2] / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
    image = w[w.index("\n  image:"):w.index("\n  release:")]
    assert image.index("push: true") < image.index("uses: actions/attest@") and "subject-digest: ${{ steps.build.outputs.digest }}" in image
    for extra in ("id-token: write", "attestations: write"):
        assert w.count(extra) == 1 and extra in image
    assert all(re.search(r"@[0-9a-f]{40}\b", x) for x in re.findall(r"uses: (\S+)", w))   # every action pinned to a commit


def test_texts_name_the_sections_of_settings_as_they_are_called():
    """A name of before sends people to a page that is not there."""
    sections = set(re.findall(r'\{ k: "\w+", t: "([^"]+)"', (STATIC / "settings.js").read_text(encoding="utf-8")))
    assert len(sections) == 13 and {"My servers", "Security & log", "Profile & look"} <= sections
    old = re.compile(r"Settings › (?:Account|Look|Logs?|Media servers|Servers|Assistant|Preferences|Security(?! & log))\b[^<\n]{0,30}")
    wrong = [(f.name, m) for f in [*STATIC.glob("*.js"), STATIC / "help.html", *(STATIC.parent / "reviewarr").glob("*.py")]
             for m in old.findall(f.read_text(encoding="utf-8").replace("&amp;", "&"))]
    assert not wrong


def test_the_number_beside_to_review(client):
    """Only the number, the same titles as the page; it goes down by one when a review is saved, back up when it is deleted."""
    from conftest import new_client
    assert new_client(client).get("/api/queue?count=1").status_code == 401
    items = client.get("/api/queue").json["items"]
    assert items and client.get("/api/queue?count=1").json == {"n": len(items)}
    r = post(client, "/api/reviews", {"ref": items[0]["ref"], "key": items[0]["key"], "title": "T", "body": "Words", "rating": 7})
    assert r.json["ok"] and client.get("/api/queue?count=1").json["n"] == len(items) - 1
    post(client, "/api/reviews/delete", {"ref": items[0]["ref"]})
    assert client.get("/api/queue?count=1").json["n"] == len(items)


def test_no_new_badge_and_no_line_for_every_title():
    """The maintainer's choice of 24 December: what is new is on Home; a mark that works needs no line under the buttons."""
    js = "".join(f.read_text(encoding="utf-8") for f in sorted(STATIC.glob("*.js")))
    assert ">NEW<" not in js and "NEW mark" not in js
    line = (STATIC / "markwatched.js").read_text(encoding="utf-8").split("function markLineHTML(j) {")[1].split("\n}")[0]
    assert "m.targets.some(t => t.ok)" in line


def test_every_drawn_icon_has_its_symbol():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    have = set(re.findall(r'<symbol id="i-([a-z0-9-]+)"', html))
    used = set(re.findall(r'href="#i-([a-z0-9-]+)"', html + (STATIC / "help.html").read_text(encoding="utf-8")))
    for f in STATIC.glob("*.js"):
        used |= set(re.findall(r'\bico\("([a-z0-9-]+)"\)', f.read_text(encoding="utf-8")))
    assert used | {"grid", "cards", "list", "banner", "coll"} <= have


def test_next_title_follows_the_list_on_screen():
    """Both pages leave the titles as they show them (after filters and sort), and the trail keeps the way back to them."""
    read = lambda n: (STATIC / n).read_text(encoding="utf-8")
    assert 'nextList("queue", found)' in read("queue.js") and 'nextList("reviews", vis)' in read("myreviews.js")
    assert read("myreviews.js").index("vis = vis.sort(") < read("myreviews.js").index('nextList("reviews", vis)')
    assert "vis = found.slice(0, queueMax)" in read("queue.js")   # 0.9.9: Next goes on after the titles drawn so far
    assert "nextTaken(h)" in read("jumpback.js")


def test_no_two_scripts_share_a_name():
    """The scripts are plain ones, all in one space: a function declared twice silently replaces the first."""
    seen, twice = {}, []
    names = re.findall(r'<script src="/static/([\w.]+)', (STATIC / "index.html").read_text(encoding="utf-8"))   # the Diary's own files are modules
    for f in [STATIC / n for n in names]:
        for name in re.findall(r"^(?:async )?(?:function\*? |const |let |var |class )([A-Za-z_$][\w$]*)", f.read_text(encoding="utf-8"), re.M):
            if name in seen and seen[name] != f.name:
                twice.append((name, seen[name], f.name))
            seen[name] = f.name
    assert not twice


def _rate(client, i, title="", words="", **more):
    r = post(client, "/api/reviews", dict({"ref": i["ref"], "key": i["key"], "title": title, "body": words, "rating": 7}, **more))
    assert r.json["ok"], r.json
    return r.json


def test_a_rating_alone_is_not_a_review(client):
    q = client.get("/api/queue").json["items"]
    i = q[0]
    before = client.get("/api/home").json
    assert _rate(client, i)["review"]["told"] is False
    again = {x["key"]: x for x in client.get("/api/queue").json["items"]}
    assert len(again) == len(q) and again[i["key"]]["my_rating"] == 7 and again[i["key"]]["reviewed"] is False
    home = client.get("/api/home").json
    assert home["reviews_n"] == before["reviews_n"] and i["ref"] not in {r["ref"] for r in home["recent"]}
    assert i["ref"] not in {r["ref"] for r in client.get("/api/reviews").json["reviews"]}
    assert not client.get("/api/search?q=" + i["title"][:6]).json["reviews"]
    assert client.get("/api/item?key=" + i["key"]).json["review"]["rating"] == 7
    # the rating is never lost from an export, whose columns stay the same
    for fmt in ("json", "csv", "md"):
        r = client.get("/api/reviews/export?format=" + fmt)
        assert r.status_code == 200 and b"told" not in r.data
    # the first words make it a review, written today and not on the day of the rating
    from reviewarr.db import db
    with db() as c:
        c.execute("UPDATE reviews SET created = '2020-01-01T12:00:00+00:00' WHERE ref = ?", (i["ref"],))
        c.commit()
    r = _rate(client, i, "T", "Words")["review"]
    assert r["told"] is True and not r["created"].startswith("2020")
    assert i["key"] not in {x["key"] for x in client.get("/api/queue").json["items"]}
    assert i["ref"] in {x["ref"] for x in client.get("/api/reviews").json["reviews"]}


def test_ratings_alone_count_in_the_averages_not_as_reviews(client):
    from reviewarr import stats
    from reviewarr.db import review_rows
    i = client.get("/api/queue").json["items"][0]
    was = stats.month_summary("owner")
    _rate(client, i)
    now = stats.month_summary("owner")
    assert now["cur"]["reviews"] == was["cur"]["reviews"] and now["streak"] == was["streak"] and now["cur"]["avg"] is not None
    assert [r["told"] for r in review_rows("owner", i["ref"])] == [False]


def test_a_rating_alone_of_another_user_stays_theirs(client):
    i = client.get("/api/queue").json["items"][0]
    _rate(client, i, "Mine", "Mine words")
    post(client, "/api/users", {"username": "guest", "password": "Guest-pass-1!", "role": "user"})
    login(client, "guest", "Guest-pass-1!")
    assert _rate(client, i)["review"]["told"] is False   # the owner's words do not make the guest's rating a review
    assert client.get("/api/reviews").json["reviews"] == []


def test_the_writing_page_keeps_the_text_first():
    js = (STATIC / "review.js").read_text(encoding="utf-8")
    page = js[js.index('<div class="edpc">'):js.index('class="savebar"')]
    order = [page.index(x) for x in ("${title}", "${text}", "id=\"aiz\"", "${postedRow()}")]
    assert order == sorted(order)


def test_no_operator_is_lost_in_a_comment():
    """"a // note +" and the rest on the next line: the rest is never used (the ratings on the posters had gone that way)."""
    bad = []
    for f in sorted(STATIC.glob("*.js")):
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            code, _, note = line.partition("   // ")
            if note and code.strip() and re.search(r"(\+|&&|\|\|)\s*$", note):
                bad.append("%s:%d" % (f.name, n))
    assert bad == []


def test_ratings_and_progress_on_posters_are_the_users_choice():
    app, acc = ((STATIC / f).read_text(encoding="utf-8") for f in ("app.js", "account.js"))
    for key, row in (("posterRating", "w-prate"), ("posterProgress", "w-pbar")):
        assert app.count('pref("%s", false)' % key) == 1
        assert 'prefSwitch("%s", pref("%s", false))' % (row, key) in acc and 'wirePref("%s", "%s", false' % (row, key) in acc


def test_nothing_of_the_app_shows_before_the_sign_in():
    html, css, app, inv = ((STATIC / f).read_text(encoding="utf-8") for f in ("index.html", "app.css", "app.js", "invite.js"))
    assert '<body class="boot">' in html and ".boot :is(.app,.bnav,.sheet){visibility:hidden}" in css
    assert 'if (ME.user) document.body.classList.remove("boot")' in app and 'classList.remove("boot")' in inv
    assert html.index('<div id="login"') > html.index('<nav class="bnav"')   # the sign-in box is outside what is hidden


def test_the_rated_group_has_the_drafts_too(client):
    q = client.get("/api/queue").json["items"]
    assert not any(i["rated"] for i in q)
    a, b = q[0], q[1]
    _rate(client, a)
    assert post(client, "/api/drafts", {"ref": b["ref"], "key": b["key"], "title": "", "body": "", "notes": "", "rating": 8}).json["ok"]
    assert {i["key"] for i in client.get("/api/queue").json["items"] if i["rated"]} == {a["key"], b["key"]}
    post(client, "/api/users", {"username": "guest", "password": "Guest-pass-1!", "role": "user"})
    login(client, "guest", "Guest-pass-1!")
    assert not any(i["rated"] for i in client.get("/api/queue").json["items"])   # never the ratings of somebody else


def test_the_assistant_is_closed_at_first_and_the_preview_follows():
    js, acc = ((STATIC / f).read_text(encoding="utf-8") for f in ("review.js", "account.js"))
    assert '<details class="aiz" id="aiz"><summary>' in js and "aiOpen" not in js
    prev = acc[acc.index("function lookAside"):acc.index("async function setReviews")]
    assert all('pref("%s"' % k in prev for k in ("watchedCheck", "queueNotes", "posterRating", "posterProgress"))
    assert "lookAside()" in acc[acc.index("function wirePref"):acc.index("function wirePref") + 700]


def test_nothing_of_the_user_before_stays_in_the_tab():
    app, pal = ((STATIC / f).read_text(encoding="utf-8") for f in ("app.js", "palette.js"))
    auth = app[app.index("async function refreshAuth"):app.index("async function refreshAuth") + 1400]
    assert "ME.user !== tabUser" in auth and auth.index("location.reload()") < auth.index("tabUser = ME.user || tabUser")
    add = pal[pal.index("function recentAdd"):pal.index("function recentForget")]
    assert add.index("recentForget(recentKey())") < add.index("localStorage.setItem")
    out, again, gone = (app[app.index(x):].split("\n", n)[:n] for x, n in (("async function logout()", 1), ("function startAgain(", 7), ("function forgetDevice()", 1)))
    assert "startAgain()" in out[0] and "forgetDevice()" in "".join(again) and "location.reload()" in "".join(again)   # signing out leaves neither
    assert "impForget(); recentForget();" in gone[0]


def test_an_empty_page_says_what_is_missing(client, monkeypatch):
    from conftest import new_client
    from reviewarr import routes
    assert client.get("/api/queue").json["start"] == ""                                       # there are titles
    post(client, "/api/users", {"username": "guest", "password": "Guest-pass-1!", "role": "user"})
    g = new_client(client)
    login(g, "guest", "Guest-pass-1!")
    monkeypatch.setattr(routes, "media_configured", lambda: True)
    for url in ("/api/queue", "/api/home", "/api/stats"):
        assert g.get(url).json["start"] == "link", url                                        # never the admin's viewings
    monkeypatch.setattr(routes, "personal", lambda: True)
    assert g.get("/api/queue").json["start"] == "watch"
    monkeypatch.setattr(routes, "media_configured", lambda: False)
    assert g.get("/api/queue").json["start"] == "server"
    monkeypatch.setattr(routes, "media_configured", lambda: True)
    monkeypatch.setitem(library.lib, "items", {})
    assert g.get("/api/queue").json["start"] == "scan"


def test_everything_reviewed_is_said_only_when_it_is_true(client):
    for i in client.get("/api/queue").json["items"]:
        post(client, "/api/reviews", {"ref": i["ref"], "key": i["key"], "title": "T", "body": "About %s." % i["key"], "rating": 7})
    j = client.get("/api/queue").json
    assert j["items"] == [] and j["start"] == ""
    q = (STATIC / "queue.js").read_text(encoding="utf-8")
    assert q.index("!items.length && j.start") < q.index("Everything you finished has a review")


def test_the_plots_of_the_library_list(client, monkeypatch):
    from conftest import new_client
    from reviewarr import manual
    keys = [i["key"] for i in client.get("/api/library?cat=movie").json["items"]][:3]
    library.lib["items"][keys[0]]["summary"] = "A  long\nstory. " * 200
    r = post(client, "/api/library/plots", {"keys": keys + ["nobody-has-it"]}).json
    assert set(r["plots"]) == set(keys) and r["plots"][keys[0]].startswith("A long story.") and len(r["plots"][keys[0]]) <= 421
    for bad in (None, "x", ["a"] * 401, [1], ["a" * 81]):
        assert post(client, "/api/library/plots", {"keys": bad}).status_code == 400
    admin = client.get("/api/auth/status").json["user"]
    # a title added by hand: its plot goes to who added it and to nobody else
    monkeypatch.setattr(manual, "tops", lambda who, cat=None: [{"key": "m1", "summary": "Mine"}] if who == admin else [])
    assert post(client, "/api/library/plots", {"keys": ["m1"]}).json["plots"] == {"m1": "Mine"}
    post(client, "/api/users", {"username": "guest", "password": "Guest-pass-1!", "role": "user"})
    g = new_client(client)
    login(g, "guest", "Guest-pass-1!")
    assert post(g, "/api/library/plots", {"keys": ["m1"]}).json["plots"] == {}
    assert new_client(client).post("/api/library/plots", json={"keys": keys}).status_code in (401, 403)
