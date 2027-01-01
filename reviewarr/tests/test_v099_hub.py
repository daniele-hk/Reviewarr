"""0.9.9: Media hub and the import when the server is slow or does not answer (the ten points of 2027-01-01, late)."""
import json
import re

from reviewarr import importer
from test_v099_small_things import _node, _read

ESC = "const esc = s => String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/\"/g, '&quot;');"


def _part(name, start, end):
    js = _read(name)
    i = js.index(start)
    return js[i:js.index(end, i)]


def test_a_late_answer_draws_only_the_page_still_open():
    fn = _part("reqcenter.js", "function hubAgain", "\n")
    out = _node("let n = 0, current = 'discover/requests/all', rcAt = current; const viewRequests = () => { n++; };" + fn
                + "hubAgain('all'); current = 'discover'; hubAgain('all'); current = 'discover/requests'; hubAgain('all'); console.log(n)")
    assert out == 1
    for name in ("reqcenter.js", "issues.js", "care.js"):   # no answer draws a section by itself
        assert not re.search(r"(toast\([^\n]*|again = \(\) => )viewRequests\(", _read(name)), name


def test_two_presses_are_one():
    fn = _part("requests.js", "async function rqOnce", "\nfunction rqPopClose")
    out = _node(fn + """(async () => { let n = 0; const b = { disabled: false }, f = async () => { n++; await new Promise(r => setTimeout(r, 20)); };
        await Promise.all([rqOnce(b, f), rqOnce(b, f)]); const once = n; await rqOnce(b, f);
        await rqOnce(b, async () => { throw new Error("x"); }).catch(() => {}); console.log(JSON.stringify([once, n, b.disabled])); })()""")
    assert out == [1, 2, False]


def _quality(options, opts):
    fn = _part("reqcenter.js", "function rcQualityHTML", "\nfunction rcReadOpts")
    return _node(ESC + "const RC_ANIME_ONLY = new Set(), rcOptName = (a, id) => 'profile ' + id; let rcOptions = %s;" % json.dumps(options) + fn
                 + "console.log(JSON.stringify(rcQualityHTML({ defaults: {} }, %s, 'mdblist')))" % json.dumps(opts))


def _picked(html, attr):   # what the browser sends: the selected choice, else the first
    sel = html[html.index(attr):]
    sel = sel[:sel.index("</select>")]
    got = re.search(r'value="([^"]*)" selected', sel) or re.search(r'value="([^"]*)"', sel)
    return got.group(1)


def test_a_list_keeps_its_quality_when_radarr_does_not_answer():
    mine = {"movie": {"profile": 7, "root": "/movies <b>"}, "show": {"profile": 0, "root": ""}, "anime": {"profile": 6, "root": "/anime"}}
    full = {"radarr": {"profiles": [{"id": 1, "name": "SD"}, {"id": 7, "name": "HD"}], "roots": [{"path": "/a"}]}, "sonarr": {"profiles": [{"id": 1, "name": "SD"}], "roots": [{"path": "/a"}]}}
    for options in (None, {"lost": True}, {"radarr": {"profiles": [], "roots": [], "error": True}}, full):
        h = _quality(options, mine)
        assert _picked(h, 'data-qp="movie"') == "7" and _picked(h, 'data-qr="movie"') == "/movies &lt;b>" and "<b>" not in h
        assert _picked(h, 'data-qp="show"') == "0" and _picked(h, 'data-qr="show"') == ""
        assert _picked(h, 'data-qp="anime"') == "6" and _picked(h, 'data-qr="anime"') == "/anime"
    assert _quality(full, None).count(">Default<") == 0   # a new list starts from what Radarr and Sonarr have


def test_the_hub_offers_try_again_only_when_it_can_help():
    fn = _part("pagestate.js", "const failedHTML", "\nfunction") + ";" + _part("reqcenter.js", "const hubFailed", "\ndocument")
    out = _node(ESC + fn + "console.log(JSON.stringify([hubFailed(null, 'No'), hubFailed({ away: true, msg: 'Gone <i>' }, 'No'), hubFailed({ ok: false, msg: 'Only admins <i>' }, 'No')]))")
    assert "pgagain" in out[0] and "pgagain" in out[1] and "pgagain" not in out[2]
    assert "<i>" not in "".join(out)


def test_approve_all_sends_the_quality_of_each_card_and_asks():
    part = _part("reqcenter.js", 'if ($("rq-all"))', "\n}")
    assert part.index(".rqprof") < part.index("await ask(") < part.index('"/approve", { profile }')


def test_a_lost_answer_keeps_the_import_on_screen():
    fn = _part("libimport.js", "async function impPreview", "\nconst IMP_ST")
    out = _node("""let did = []; const box = { isConnected: true }, $ = () => "impv", toast = () => {}, boxFailed = () => did.push("again"), impDrop = () => did.push("drop"), impList = () => did.push("list");
        let answer; const api = async () => answer;""" + fn + """(async () => { for (answer of [{ ok: false, away: true }, { ok: false, msg: "gone" }, { ok: true, sample: [], counts: {} }]) { $ === 0; await impPreview(box, { seq: 0 }, {}).catch(() => did.push("list")); }
        console.log(JSON.stringify(did)); })()""")
    assert out[:2] == ["again", "drop"]


def test_the_title_of_a_review_is_not_its_text():
    rows = [["Arrival", "A quiet ache", "Two people who almost understood each other. " * 3], ["Dune", "Sand", "Sand, sand and more sand. " * 4]]
    for name in ("Title of review", "Title of the review", "Titolo della recensione", "Review title"):
        plan, _sure = importer.guess(["Name", name, "Words"], rows)
        assert plan == {0: "title", 1: "rtitle", 2: "body"}, name


def test_the_small_window_stays_between_the_top_and_the_menu():
    fn = _part("requests.js", "function rqPopPlace", "\n/* one press")
    out = _node("""let rect, rqPopEl = { offsetWidth: 330, offsetHeight: 150, style: {} }, rqPopAt = { rvRect: () => rect }; const window = { visualViewport: { offsetTop: 0, height: 812 } };
        const ZF = () => 1, zH = () => 812, zW = () => 375, $ = () => ({ rvRect: () => ({ top: 750, height: 62 }) });""" + fn + """
        const at = (top, seen) => { window.visualViewport.height = seen || 812; rect = { top, bottom: top + 34, right: 340 }; rqPopPlace(); return parseFloat(rqPopEl.style.top); };
        console.log(JSON.stringify([at(200), at(650), at(778), at(-90), at(300, 420)]))""")
    assert out == [242, 492, 592, 8, 142]   # under; over; the button is behind the menu; scrolled away; the keyboard is open
