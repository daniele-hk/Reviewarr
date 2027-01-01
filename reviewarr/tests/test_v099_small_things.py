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
