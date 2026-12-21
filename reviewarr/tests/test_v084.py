"""0.8.4: the person page leads back to where it was opened from (a title, Stats...) and lives in person.js."""
import os

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "static")


def _read(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


def test_person_page_moved_out_of_app_js():
    app, person, index = _read("app.js"), _read("person.js"), _read("index.html")
    assert "async function viewPerson(" in person and "async function viewPerson(" not in app
    assert "function personData(" in person and "function personData(" not in app
    # loaded with its own script tag (same CSP), before app.js
    assert index.index('/static/person.js?v=') < index.index('/static/app.js?v=')


def test_person_page_remembers_its_origin():
    app, person = _read("app.js"), _read("person.js")
    # the router tells person.js the page being left, and lights the menu entry of that page
    assert 'if (v === "person") trailPerson(h, current); else personRoute(false, current);' in app and "setNav(personNav())" in app
    assert 'setNav("stats"); await viewPerson' not in app
    # the crumb: Back to <title> from a title page, Stats as before when opened from Stats or with nothing remembered
    assert '<div class="crumb">${personCrumb()}</div>' in person
    assert '\'<a href="#/stats">Stats</a> › Your people\'' in person
    # the label and the link are escaped; a stored origin is checked before use
    assert 'id="pback">← Go back to ${esc(o.label)}</a>' in person
    assert "typeof o.hash === \"string\"" in person and "/^[a-z]+(\/|$)/.test(o.hash)" in person


def test_person_page_still_served(client):
    r = client.get("/static/person.js")
    assert r.status_code == 200 and b"viewPerson" in r.data


def test_the_poster_check_means_watched_everywhere():
    app, similar, index = _read("app.js"), _read("similar.js"), _read("index.html")
    assert "it.reviewed ? '<span class=\"rv\"" not in app and "j.review ? '<span class=\"rv\"" not in app
    # 0.8.5: one helper, so Preferences › Posters can turn the ✓ off everywhere
    tl = _read("timeline.js")   # 0.8.16: the timeline page moved out of app.js
    assert app.count('watchedMark(') + tl.count('watchedMark(') == 5 and app.count('<span class="rv" title="Watched">') == 1
    assert 'pref("watchedCheck", true)' in app
    # More like this: its own file, the same row and cards as the rest of the app
    assert "async function loadSimilar(" in similar and "rowHTML(" in similar and "card(it" in similar
    assert index.index("/static/similar.js?v=") < index.index("/static/app.js?v=")
