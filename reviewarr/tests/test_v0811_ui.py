"""0.8.11 app-wide fixes: drop-down menus, labels beside wrapped values, Following rows."""
import os

ST = os.path.join(os.path.dirname(__file__), "..", "src", "static")


def read(name):
    with open(os.path.join(ST, name), encoding="utf-8") as f:
        return f.read()


def test_every_select_behaves_like_the_caret_buttons():
    css, js, idx = read("app.css"), read("dropdowns.js"), read("index.html")
    assert "dropdowns.js?v=" in idx
    assert "select:hover:not(:disabled),select:open" in css            # lit on hover and while open
    assert "select.ptr:focus:not(:hover):not(:open)" in css            # unlit once closed with the mouse
    assert '"pointerdown"' in js and '"keydown"' in js                  # keyboard brings the focus border back


def test_labels_sit_on_the_first_line_of_their_value():
    css = read("app.css")
    assert ".rcset,.rcform,.cform{align-items:baseline}" in css


def test_following_lives_in_its_own_file_and_never_overlaps():
    app, fol, idx, css = read("app.js"), read("following.js"), read("index.html"), read("app.css")
    assert "following.js?v=" in idx
    assert "function renderFollowing" in fol and "function renderFollowing" not in app
    assert 'class="fnw" title="${esc(f.what)}"' in fol                  # cut with …, whole in the tooltip
    assert ".fola{grid-template-columns:72px 116px 36px}" in css        # smaller Mute menu


def test_settings_has_twelve_tabs_in_layout_c_and_old_addresses_still_work():
    st, app, idx = read("settings.js"), read("app.js"), read("index.html")
    assert "settings.js?v=" in idx and "async function viewSettings" in st and "async function viewSettings" not in app
    for k in ("look", "reviews", "media", "notifications", "signin", "users", "integrations", "library", "artwork", "backups", "security", "system", "history"):
        assert '{ k: "%s"' % k in st
    assert 'account: "look", assistant: "reviews", logs: "security"' in st          # bookmarks and old links
    assert 'g: "srv"' in st and "(t.g === \"you\" || admin || t.all)" in st          # Server tabs only for admins...
    assert st.count("all: true") == 1 and '{ k: "history", t: "Viewing history", g: "srv", all: true' in st   # ...but History (0.8.13: each user their own)
    assert 'class="six"' in st and 'class="sas"' in st and "new MutationObserver" in st   # index · column · help
    assert "getBoundingClientRect" not in st and ".rvRect()" in st                     # zoom-aware (big screens)
    assert 'keep: ["Automatic scan"' in st and 'keep: ["Artwork sources"' in st         # Library and Artwork split
    css = read("app.css")
    assert ".setC{display:grid;grid-template-columns:180px minmax(0,var(--cw,820px)) minmax(260px,400px)" in css
    assert ".srw{display:grid" in css and "align-items:start}" in css


def test_event_log_lives_in_security_and_the_assistant_in_reviews():
    app, ai, st = read("app.js"), read("assistant.js"), read("settings.js")
    assert '($("evlog") || sbox()).innerHTML' in read("secsettings.js") and "async function setSecurityLog" in st
    assert '($("aipart") || sbox()).innerHTML' in ai and '<div id="aipart"></div>' in read("account.js")


def test_an_open_integration_spans_its_row_and_a_click_outside_closes_it():
    js, css = read("integrations.js"), read("app.css")
    assert 'class="drawer i1"' in js and 'class="drside"' in js and "function integTip" in js
    assert 'document.addEventListener("pointerdown"' in js and '"#drawer, [data-tile], #modal, .toast' in js
    assert "getBoundingClientRect" not in js and ".drawer.i1::before" in css
