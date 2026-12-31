"""0.8.12: Settings fixes after the 0.8.11 redesign (static checks on the shipped JS / CSS)."""
import os
import re

from conftest import post

STATIC = os.path.join(os.path.dirname(__file__), "..", "src", "static")


def read(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


def test_index_lights_the_last_section_at_the_bottom():
    js = read("settings.js")
    assert "scrollHeight - se.scrollTop - se.clientHeight" in js and "setSpyPick" in js
    assert "function setAsidePlace" in js


def test_sticky_columns_stay_under_the_top_bar():
    css = read("app.css")
    assert re.search(r"^\.six\{position:sticky;top:76px", css, re.M)
    assert ".sas{display:flex;flex-direction:column;gap:14px}" in css and ".sas>.sasbox{position:sticky" not in css   # scrolls with the page


def test_assistant_receives_goes_to_the_right_column():
    js = read("assistant.js")
    assert 'data-for="Review assistant"' in js and 'id="aspanel"' in js


def test_every_integration_says_what_uses_it_and_links_the_guide_once():
    js = read("integrations.js")
    ids = re.findall(r'\{ id: "([a-z]+)", name:', js)
    assert len(ids) >= 15
    for i in ids:
        block = js[js.index('{ id: "%s",' % i):]
        assert block[:block.index("fields:")].count("uses: ") == 1, i
    assert "How to set it up →" not in js and "Step by step in the guide" not in js


def test_log_levels_have_their_own_colours():
    assert 'class="logrow lg-${esc(e.level)}"' in read("secsettings.js")
    css = read("app.css")
    assert "--warn:" in css and ".lv-warn{color:var(--warn)" in css


def test_background_activity_does_not_wait_for_the_cache_report():
    js = read("system.js")
    start = js.index("async function setSystem")
    body = js[start:js.index("\n}\n", start)]
    assert body.index("actStart()") < body.index('await api("/api/system")')


def test_assistant_box_sits_beside_its_panel_and_about_stays_on_top():
    css = read("app.css")
    assert ".sas{display:flex;flex-direction:column;gap:14px}" in css and ".sas>.sasbox{position:sticky" not in css   # scrolls with the page
    assert 'data-for="Review assistant">' in read("assistant.js")   # always shown, not when a scroll reaches it


def test_mal_steps_live_in_the_guide_only():
    assert "step2" not in read("integrations.js")
    assert read("help.html").count('class="step2"') == 3


def test_background_activity_is_read_ahead():
    assert "function actPreload" in read("system.js") and "actPreload()" in read("settings.js")


def test_guide_offers_a_way_back():
    js = read("help.js")
    assert "function helpBack" in js and "function helpBackLink" in js and 'q.after(a)' in js   # a plain link beside the guide's search field
    assert 'id="backLink"' not in read("index.html")
    assert "helpBack(v, current)" in read("app.js")


# ---- themes ----
def test_look_defaults_to_system_midnight_paper(client):
    d = client.get("/api/me/prefs?device=desktop").json
    assert d["look"] == {"mode": "system", "dark": "midnight", "light": "paper", "glare": False, "white": False}


def test_look_is_saved_and_checked(client):
    assert post(client, "/api/me/prefs", {"look": {"mode": "light", "light": "harbor", "dark": "plum", "glare": True, "white": True}}).json["ok"]
    assert client.get("/api/me/prefs?device=desktop").json["look"] == {"mode": "light", "dark": "plum", "light": "harbor", "glare": True, "white": True}
    for bad in ({"mode": "neon"}, {"light": "midnight"}, {"dark": "paper"}, {"glare": "yes"}, {"white": 1}, {"mode": ["light"]}):
        assert post(client, "/api/me/prefs", {"look": bad}).status_code == 400, bad


def test_accent_of_your_own_is_a_plain_hex_colour(client):
    assert post(client, "/api/me/prefs", {"accent": "#12AB9f"}).json["ok"]
    assert client.get("/api/me/prefs?device=desktop").json["accent"] == "#12ab9f"
    for bad in ("#12ab9", "#12ab9fz", "red", "#12ab9f;}", "url(x)", 5, None):
        assert post(client, "/api/me/prefs", {"accent": bad}).status_code == 400, bad


def test_look_needs_a_sign_in(anon):
    assert anon.get("/api/me/prefs?device=desktop").status_code == 401
    assert post(anon, "/api/me/prefs", {"look": {"mode": "light"}}).status_code in (401, 403)


def test_look_is_per_user(client):
    """Each account keeps its own look; there is no user id in the request to point at someone else."""
    from conftest import new_client, login
    assert post(client, "/api/me/prefs", {"look": {"mode": "light"}}).json["ok"]
    assert post(client, "/api/users", {"username": "guest", "password": "Guest-word-123!", "role": "user"}).json["ok"]
    other = new_client(client)
    login(other, "guest", "Guest-word-123!")
    assert other.get("/api/me/prefs?device=desktop").json["look"]["mode"] == "system"
    assert post(other, "/api/me/prefs", {"look": {"mode": "dark", "dark": "ember"}}).json["ok"]
    assert client.get("/api/me/prefs?device=desktop").json["look"]["mode"] == "light"


def test_theme_tokens_for_every_theme():
    css = read("app.css")
    for t in ("midnight", "black", "slate", "ember", "forest", "plum", "paper", "linen", "harbor", "sage"):
        assert '[data-theme="%s"]{' % t in css, t
    assert '[data-mode="light"]{color-scheme:light' in css
    js = read("theme.js")
    assert "prefers-color-scheme: light" in js and "function useLook" in js
    idx = read("index.html")
    assert idx.index("theme.js") < idx.index("app.js")


def test_theme_cards_do_not_borrow_the_theaters_classes():
    js = read("account.js")
    assert 'class="lkcard' in js and 'class="lkmini"' in js and 'class="lkgrid"' in js
    assert 'class="thc' not in js and 'class="thm"' not in js and 'class="thgrid"' not in js


def test_no_help_cursor_over_tooltips():
    assert "cursor:help" not in read("app.css")


def test_artwork_sources_are_dragged():
    js = read("libsettings.js")
    assert "function dragOrder" in js and 'class="grip"' in js and 'data-mv=' not in js


def test_drag_follows_the_pointer_on_the_window_in_one_go():
    js = read("libsettings.js")
    assert 'window.addEventListener("pointermove", move)' in js and "setPointerCapture" not in js   # moving the row never drops the drag
    css = read("app.css")
    assert ".srcrow.dragging{" in css and "scale:1.025" in css


def test_out_of_month_days_are_faded_until_pointed_at():   # 0.9.9: they stood out as much as the days of the month
    css = read("app.css")
    assert ".calgrid .cd.out>*{opacity:.42" in css and ".calgrid .cd.out:is(:hover,:focus-within)>*{opacity:1}" in css
