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
