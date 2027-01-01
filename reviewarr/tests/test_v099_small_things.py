"""0.9.9: the ten small things of 2027-01-01 that a page shows; the numbers behind them have their own tests."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "src" / "static"


def _read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def _node(code):
    if not shutil.which("node"):
        pytest.skip("node is not here")
    return json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, encoding="utf-8", check=True).stdout)


def test_a_lost_file_opens_the_page_again_only_once():
    html, js = _read("index.html"), _read("bootretry.js")
    assert html.index("bootretry.js") < html.index("app.css?v=") < html.index("theme.js")   # it has to see the others fail
    out = _node("""
      const run = (store, lost, broken) => { const on = {}; let n = 0;
        const window = { addEventListener: (k, f) => { on[k] = f; }, removeEventListener: () => {} }, location = { reload: () => { n++; } }, setTimeout = f => f();
        const sessionStorage = { getItem: k => { if (broken) throw 1; return store[k] || null; }, setItem: (k, v) => { if (broken) throw 1; store[k] = v; }, removeItem: k => { delete store[k]; } };
        new Function("window", "location", "setTimeout", "sessionStorage", %s)(window, location, setTimeout, sessionStorage);
        if (lost) on.error({ target: lost }); on.load(); return n; };
      const st = {}, js = { tagName: "SCRIPT" }, css = { tagName: "LINK", rel: "stylesheet" };
      console.log(JSON.stringify([run(st, js), run(st, js), run(st, null), run(st, css), run({}, { tagName: "IMG" }), run({}, js, true)]));
    """ % json.dumps(js))
    assert out == [1, 0, 0, 1, 0, 0]   # once; not twice in a row; a good start forgets it; a picture is not its business; storage off: never


def test_the_first_letter_leaves_one_space():
    js = _read("review.js")
    fn = js[js.index("function rvBodyHTML"):js.index("function renderRead()")]
    tail = "came out of it with sand in my shoes. " * 8
    out = _node("const esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;');" + fn
                + "console.log(JSON.stringify(%s.map(rvBodyHTML)))" % json.dumps(["I " + tail, "It " + tail, '"A ' + tail, "I <b>" + tail, "I short"]))
    assert out[0].startswith('<span class="cap">I</span><span class="capsp"> </span>came') and "capsp" not in out[1]
    assert '<i>"</i>A</span><span class="capsp"> </span>came' in out[2]
    assert "&lt;b>" in out[3] and "<b>" not in out[3] and out[4] == "I short"


def test_the_pages_that_wait_say_for_whom():
    js = _read("loading.js")
    fn = js[js.index("function waitsFor"):js.index("function startLoading")]
    out = _node(fn + "console.log(JSON.stringify([['calendar'],['discover'],['discover','requests'],['stats'],['']].map(waitsFor)))")
    assert "Radarr and Sonarr" in out[0] and "TMDB" in out[1] and out[2:] == ["", "", ""]
    assert 'id="loadwhy"' in _read("index.html") and "function startLoading" not in _read("app.js")


def test_the_other_small_things():
    app, css = _read("app.js"), _read("app.css")
    assert "if (!queueKnown) refreshQueueCount()" in app and "heatToday(s.heat)" in app
    assert '" · first" : "once ·"' in _read("manual.js")
    assert "fs.can === undefined" in _read("person.js")
    assert re.search(r":where\(a,button,[^)]*\):focus-visible\{outline:2px solid var\(--ink\)", css)


def test_up_to_three_ratings_are_one_row():
    js = _read("ratings.js")
    js = js[js.index("const RATING_SRC"):js.index("function ratingsHTML")]
    out = _node("const VERSION = '1', esc = s => String(s), safeHref = s => s, ago = () => 'now', ratingsMissingLinks = () => '';" + js + """
      const t = (aud, ratings) => ratingsInner({ level: 'movie', aud, ratings, rlinks: {} });
      const all = { imdb: { v: 7, of: 10 }, metacritic: { v: 70, of: 100 }, popcorn: { v: 9, of: 100 }, tmdb: { v: 80, of: 100 }, trakt: { v: 80, of: 100 } };
      console.log(JSON.stringify([t({ imdb: 7.5 }), t({ imdb: 7.5, rt: 90 }), t({ imdb: 7.5, tmdb: 8, rt: 90, mc: 70 }), t({}, { mode: 'all', src: all, score: 75 })]));""")
    assert out[0].count("rgrid") == 1 and out[0].count('class="rt big"') == 1 and "rgrid r3 one" in out[0]
    assert out[1].count("rgrid") == 1 and out[1].count('class="rt big"') == 2
    assert out[2].count("rgrid") == 2 and out[2].count('class="rt ') == 4   # four: two rows, as before
    assert "rgrid r3 full" in out[3] and "rgrid r4 full" in out[3] and " one" not in out[3]   # the whole box of MDBList does not change


def test_nothing_followed_yet_says_what_can_be():
    js = _read("following.js")
    links = re.findall(r'"(#/[a-z/]+)", "', js[js.index("const FOL_WAYS"):js.index("function folStart")])
    assert links == ["#/theaters", "#/calendar", "#/library/movie"] and "folStart()" in js[js.index("function renderFollowing"):]


def test_the_tickets_leave_the_cards_of_the_requests_alone():
    """My reviews and Media hub both have a .rct: the row of the ticket put title, steps and labels of a request on one line."""
    css = re.sub(r"/\*.*?\*/", "", _read("app.css"), flags=re.S)
    assert 'class="rct"' in _read("myreviews.js") and 'class="rct"' in _read("reqcenter.js")
    flex = [s.strip() for s, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css) if re.search(r"\.rct\s*$", s.strip()) and "display:" in body]
    assert flex == [".rc .rct"]


def test_media_hub_and_import_on_the_phone():
    hub, imp, css = _read("reqcenter.js"), _read("libimport.js"), _read("app.css")
    assert "em.textContent = n ? n.textContent" in hub and "c.badge}</em>" not in hub   # the number of the open section
    assert 'class="mapt mapcols"' in imp and "Choose a file" in imp and ".mapcols select{width:100%" in css
    assert ".rcslab span.on{display:block" in css
    app = _read("app.js")
    out = _node("const plural = (n, w) => n + ' ' + w + (n === 1 ? '' : 's');" + app[app.index("function ago(s)"):app.index("async function startScan")]
                + "const d = h => new Date(Date.now() - h * 3600000).toISOString(); console.log(JSON.stringify([ago(d(26)), ago(d(50)), ago(d(2))]))")
    assert out == ["1 day ago", "2 days ago", "2 h ago"]
