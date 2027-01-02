"""0.9.9: late, refused and quick answers outside Media hub (the eleven points of 2027-01-02)."""
import re

from test_v099_small_things import _node, _read


def _part(name, start, end):
    js = _read(name)
    i = js.index(start)
    return js[i:js.index(end, i)]


def test_a_section_of_settings_is_drawn_only_while_it_is_open():
    fn = _part("pagestate.js", "const setHere", "\n")
    out = _node("let setTab = null, box = {}; const $ = () => box;" + fn + """
        const a = setHere("backups"); setTab = { k: "backups" }; const b = setHere("backups"), c = setHere("library", "artwork"); box = null;
        console.log(JSON.stringify([a, b, c, setHere("backups")]))""")
    assert out == [False, True, False, False]
    for name, fn, tab in (("backups.js", "setBackups", "backups"), ("users.js", "setUsers", "users"), ("libsettings.js", "setLibrary", "library"),
                          ("secsettings.js", "setSecurity", "security"), ("secsettings.js", "setLogs", "security"), ("system.js", "setSystem", "system"),
                          ("account.js", "setSignin", "signin"), ("channels.js", "setNotifications", "notifications")):
        start = _part(name, "async function %s(" % fn, "innerHTML" if fn not in ("setNotifications",) else "renderNotifications();")
        assert 'setHere("%s"' % tab in start, fn


def test_quick_choices_start_from_what_the_one_before_left():
    fn = _part("pagestate.js", "let saveLine", "\n\n")
    out = _node(fn + """(async () => { let on = ["a", "b", "c"]; const wait = () => new Promise(r => setTimeout(r, 10));
        const flip = k => inLine(async () => { const next = on.filter(x => x !== k); await wait(); if (k === "b") throw new Error("x"); on = next; });
        await Promise.allSettled([flip("a"), flip("b"), flip("c")]); console.log(JSON.stringify(on)); })()""")
    assert out == ["b"]   # a save that fails stops nothing
    assert "inLine(" in _read("following.js") and "inLine(" in _read("notifyrules.js")


def test_an_answer_never_draws_a_title_over_another_page():
    for name in ("markwatched.js", "fixmatch.js", "manual.js"):
        for line in _read(name).splitlines():
            if re.search(r"(?<!function )\broute\(\)", line) and "still()" not in line:
                assert "manual.ready" in line or line.strip().startswith(("route();", "if (after)")), (name, line)
    assert "titleBusy()" in _read("markwatched.js")
    assert "route(true)" not in _part("app.js", 'if ($("kindfix"))', 'const row = $("tagrow")')


def test_radarr_away_keeps_quality_and_folder():
    fn = _part("integrations.js", 'if ($("rx-save")) {', "box.scrollIntoView")
    assert fn.index("if (!o.ok)") < fn.index('$("rx-save").disabled = false') and '$("rx-save").disabled = true' in fn
    ud = _part("requests.js", "function udEdit", "modal(`")
    assert "O.profiles.unshift" in ud and "O.roots.unshift" in ud
    assert "{ lost: true }" in _part("requests.js", "async function udDiscover", "const qName")


def test_a_new_password_is_written_twice():
    for name, first, again in (("account.js", "p-new", "p-new2"), ("invite.js", "iv-pass", "iv-pass2"), ("signin.js", "mcp-new", "mcp-new2")):
        assert '$("%s").value !== $("%s").value' % (first, again) in _read(name), name


def test_sign_in_page_not_read_is_never_drawn():
    fn = _part("account.js", "async function setSignin", "innerHTML")
    assert "if (!u.me) return boxFailed(" in fn


def test_a_title_moved_by_hand_can_be_moved_back(client):
    from conftest import post
    from reviewarr.library import lib
    key = next(k for k, i in lib["items"].items() if i["level"] == "movie" and not i.get("anime"))
    assert client.get("/api/item?key=" + key).json["moved"] is False
    post(client, "/api/item/kind", {"key": key, "anime": False})
    assert client.get("/api/item?key=" + key).json["moved"] is True
    post(client, "/api/item/kind", {"key": key, "anime": None})
    assert client.get("/api/item?key=" + key).json["moved"] is False


def test_a_quiet_day_keeps_its_sentence_and_the_next_ones_change():
    fn = _part("homecoming.js", "const QUIET", "const SOFA")
    out = _node(fn + """const day = n => new Date(Date.UTC(2027, 0, 2 + n)).toISOString().slice(0, 10), l = [...Array(60)].map((_, n) => quietLine(day(n), true));
        console.log(JSON.stringify([l, l.map((_, n) => quietLine(day(n), true)), new Set(l).size, QUIET.length, quietLine(day(0), false), day(0)]))""")
    line, again, seen, many, other, _ = out
    assert line == again and seen == many and other
    assert all(line[n] != line[n + 1] and line[n] != line[n + 7] for n in range(50))


def test_fix_match_saves_only_the_title_it_shows():
    fn = _part("fixmatch.js", "function fixMatchModal", "function malFixModal")
    assert "asked++; found = null" in fn and "if (n !== asked" in fn


def test_the_last_question_is_the_one_answered():
    for name, start, end in (("dscedit.js", "const load = async add", "if (!add"), ("dsclist.js", '$("dl-kq").oninput', "300)"), ("fixmatch.js", "const search = async", "mf-go")):
        assert "n !== asked" in _part(name, start, end) if name != "dscedit.js" else "n !== asked" in _read(name), name
    assert "n === hubAsk" in _read("hubservers.js") and "state !== careAlertState" in _read("care.js")
    assert "inLine(" in _read("diaryedit.js") and "inLine(" in _part("account.js", "async function renderReviewButtons", "box.onchange")


def test_a_rule_about_a_user_who_left_never_passes_to_another():
    fn = _part("care.js", "const careNames", "\n")
    out = _node("let CARE = { users: ['anna', 'bob'] };" + fn + "console.log(JSON.stringify([careNames('zoe'), careNames('bob'), careNames(undefined)]))")
    assert out == [["zoe", "anna", "bob"], ["anna", "bob"], ["anna", "bob"]]
    assert "careNames(p.v).map(" in _read("care.js")
    from reviewarr import care
    rule = {"name": "x", "state": "on", "spec": {"items": [{"p": "asked_by", "v": "zoe-not-here"}]}}
    assert care.clean_rule(rule, [])[1].startswith("One of the conditions")
    assert care.clean_rule(dict(rule, spec={"items": []}), [])[1] == "Add at least one piece"


def test_what_is_being_typed_stays_when_a_section_is_drawn_again():
    fn = _part("pagestate.js", "function typedKept", "\n/* something")
    out = _node("""const mk = (id, type, value, defaultValue) => ({ id, type, value, defaultValue });
        let now = [mk("a", "text", "new", "old"), mk("b", "number", "9", "9"), mk("c", "password", "x", ""), mk("d", "number", "999", "14")];
        const document = { querySelectorAll: () => now }, $ = id => now.find(i => i.id === id);""" + fn + """
        const back = typedKept(); now = [mk("a", "text", "old", "old"), mk("b", "number", "9", "9"), mk("c", "password", "", ""), mk("d", "number", "365", "365")]; back();
        console.log(JSON.stringify(now.map(i => i.value)))""")
    assert out == ["new", "9", "", "365"]   # never a password, and never over what was saved meanwhile
    for name in ("libsettings.js", "users.js", "backups.js"):
        assert "typedKept()" in _read(name) and "  back();" in _read(name), name
    assert "renderNotifications()" not in _part("notifyrules.js", "function wireNotifyRules", "0.8.10: no On switch")


def test_links_about_one_part_of_settings_open_on_it():
    parts = _part("settings.js", "const SET_PARTS", "\n")
    used = set()
    for name in ("app.js", "calendar.js", "dschide.js", "titlebuttons.js", "sharedreviews.js", "review.js"):
        used |= set(re.findall(r'href="#/settings/\w+/(\w+)"', _read(name)))
    assert {"buttons", "sharing", "marks", "country"} <= used and all(re.search(r"\b%s: " % p, parts) for p in used)
    assert 'href="#/settings/reviews/buttons">Manage review buttons' in _read("titlebuttons.js")
    for title, name in (("Review buttons", "account.js"), ("Dates and times", "account.js"), ("Ratings and watched marks", "account.js"), ("Who sees your reviews", "sharedreviews.js"), ("Review assistant", "assistant.js")):
        assert title in parts and "<h3>" + title in _read(name) or '"' + title in parts and title in _read(name), title


def test_saving_a_review_does_not_wait_for_the_servers():
    js = _read("review.js")
    fn = js[js.index("async function saveReview"):js.index("/* ---------- Posted on")]
    assert "push_rating: false" in fn and fn.index("await opReview(") < fn.index("pushAfterSave(")
    out = _node("""let pushTimer = 0, pushDone = ""; const sent = [], said = []; const toast = (m, bad) => said.push([m, !!bad]);
        let answer = { ok: true, pushed: true, push_msg: "rating set on Plex" }; const api = async (p, b) => { sent.push(b.rating); return answer; };"""
                + _part("review.js", "function pushAfterSave", "\nfunction pushRatingSoon")
                + """(async () => { const w = () => new Promise(r => setTimeout(r, 5)); pushAfterSave("1", 8, "Review saved"); await w(); pushDone = "1|8"; pushAfterSave("1", 8, "Review saved"); await w();
        answer = { ok: false, msg: "busy" }; pushAfterSave("1", 9, "Review saved"); await w(); console.log(JSON.stringify([sent, said])); })()""")
    assert out == [[8, 9], [["Review saved · rating set on Plex", False], ["Review saved · rating not sent to the servers: busy", True]]]


def test_headlines_never_draw_over_the_other_tab():
    fn = _part("spotlight.js", "async function viewHeadlines", "const langs")
    assert "n !== hlAsked || !box0.isConnected" in fn
    assert "inLine(" in _part("spotlight.js", "async function feedsModal", "modal(`")


def test_an_answer_for_another_person_or_collection_is_dropped():
    js = _part("person.js", "async function viewPerson", "draw(fs.on);")
    assert js.count("if (!still()) return;") == 2 and "if (still()) draw(r.on)" in js   # the filmography and Follow were those of the person before
    js = _read("timeline.js")
    body = js[js.index("async function viewCollection"):js.index("/* timeline page, left")]
    assert "again = () => { if (still()) viewCollection(id); }" in body and "if (done) again();" in body
    assert "if (!still() || !r ||" in body and "if (!box || !still()) return;" in body
    assert "if (!j.items && !CL.data) return boxFailed(" in _read("collections.js")   # "no collections yet" was said when nobody knew


def test_a_window_closed_while_it_was_asking_does_not_come_back():
    out = _node("""let open = null, box = { hidden: true }; const el = () => ({ isConnected: true });
        const $ = id => id === "modal" ? box : { firstElementChild: open };
        const show = () => { if (open) open.isConnected = false; open = el(); box.hidden = false; }, hide = () => { if (open) open.isConnected = false; open = null; box.hidden = true; };"""
                + _part("pagestate.js", "const winStill", "\n/* something is being written")
                + """show(); const a = winStill(), r = [a()]; show(); r.push(a()); const b = winStill(); hide(); r.push(b()); show(); r.push(b(), winStill()()); hide(); r.push(winStill()()); console.log(JSON.stringify(r));""")
    assert out == [True, False, False, False, True, False]
    media = _read("media.js")
    assert media.count("if (stop || !asking())") == 3 and media.count("const here = winStill(), c = await api(") == 3
    for name, n in (("srvimport.js", 1), ("invite.js", 1), ("dscedit.js", 2), ("dsclist.js", 1), ("libselect.js", 1), ("serverwatch.js", 1), ("app.js", 1)):
        assert _read(name).count("winStill()") == n, name


def test_the_search_to_add_a_title_keeps_to_the_last_words():
    fn = _part("app.js", "async function addToArr", "/* cover size")
    assert "if (n !== asked || !here()) return;" in fn and "chosen = null;" in fn and "if (!opened()) return;" in fn
