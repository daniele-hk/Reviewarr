"""0.8.9: small fixes before Library care (text checks on the static files)."""
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "src" / "static"


def _read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def test_a_title_leads_back_to_the_page_it_was_opened_from():
    app = _read("app.js")
    assert 'reviews: "My reviews"' in app and 'theaters: "Soon in theaters"' in app and 'news: "Spotlight"' in app
    assert 'if (p[0] === "discover" && p[1] === "requests") return { label: "Media hub"' in app
    assert "if (pageFrom) return '<a href=\"' + esc(safeHref(pageFrom.back)) + '\">' + esc(pageFrom.label) + \"</a>\" + tail;" in app
    # the crumb's address comes from fixed route names (or an encoded person), never from the rest of the hash
    assert '(RC_SUBS.includes(p[2]) ? "/" + p[2] : "")' in app and '"#/person/" + encodeURIComponent(p[1])' in app
    # 0.8.17: the trail (jumpback.js) leads back one step at a time; the same show keeps its way back
    jb = _read("jumpback.js")
    assert "trailEnter(h, current, fromMenu)" in app and "const pageFrom = trailFrom(j);" in app
    assert 'back: "#/" + (prev || "home")' in jb and "page: wasTitle ? null : crumbFrom(prev)" in jb and "from = family ? p.prevFrom" in jb


def test_every_theaters_movie_opens_its_page():
    app = _read("app.js")
    assert 'm.tmdb ? "#/title/" + encodeURIComponent("tmdb:movie:" + m.tmdb) : ""' in app


def test_about_you_pauses_only_on_a_card():
    app = _read("app.js")
    assert '$("cur").onmouseover = e => { paused = !!e.target.closest(".curc"); }' in app
    assert '$("aboutp").onmouseenter' not in app


def test_spotlight_posters_lift():
    css = _read("app.css")
    assert ".rowwrap.nwrow .hrow{padding-top:6px}" in css and ".nwc:hover{transform:translateY(-3px)}" in css


# ---------------------------------------------------------------- notes and adding
def test_a_page_outside_the_library_has_no_journal_until_it_is_yours():
    # 0.9.1: Review / Write are shown on every TMDB movie or show, but Write (and Note, Mark watched)
    # first make the title the user's own record; a title already in Radarr / Sonarr is reviewed where it is
    app, ny = _read("app.js"), _read("notyet.js")
    assert 'const hasJournal = j => !j.external || !!(j.dsc && (dscMineOf(j) || (j.dsc.req && j.dsc.req.state === "in_arr")));' in app
    assert '${hasJournal(j) ? `<span data-t="review">Review</span>' in app
    assert 'if (j.mine_key) { trailMoved(j.mine_key); return; }' in app
    assert 'id="dsc-mine" title="Only in Reviewarr, only for you: nothing is downloaded"' in ny
    assert 'api("/api/manual/add", { kind: t.kind, tmdb: t.tmdb, watched: watched || "" })' in ny
    assert "if (!T || !T.external || !dscMineOf(T) || nyInArr(T)) return;" in ny and 'nyAdopt(T, "", "edit")' in ny


def test_own_record_lookup_is_per_user(client):
    from reviewarr import manual
    from reviewarr.db import db
    with db() as c:
        c.execute("INSERT INTO manual_titles (owner, kind, tmdb, anime, added, watched_at, data) VALUES ('owner', 'movie', 77, 0, 'x', '', '{}')")
        c.commit()
    assert manual.key_for("owner", "movie", 77).startswith("m")
    assert manual.key_for("guest", "movie", 77) == "" and manual.key_for("owner", "show", 77) == ""
    assert manual.key_for("owner", "movie", "77; drop") == "" and manual.key_for("owner", "x", 77) == ""


def test_a_request_or_me_too_makes_the_title_yours(client, monkeypatch):
    from conftest import post
    from reviewarr import manual, reqs
    from test_v086_external import _guest
    calls = []
    monkeypatch.setattr(manual, "add_quietly", lambda who, kind, tid: calls.append((who, kind, tid)))
    monkeypatch.setattr(reqs, "vote", lambda who, rid, on: 2)
    monkeypatch.setattr(reqs, "get", lambda rid: {"kind": "movie", "ext_id": 55})
    g = _guest(client)
    assert post(g, "/api/requests/7/vote", {"on": True}).json["ok"]
    assert calls == [("guest", "movie", 55)]
    assert post(g, "/api/requests/7/vote", {"on": False}).json["ok"] and len(calls) == 1   # taking it back adds nothing


def test_one_accent_scrollbar_everywhere():
    css = _read("app.css")
    assert ":root{--sbar:color-mix(in srgb,var(--acc) 38%,transparent)}" in css
    assert "*{scrollbar-width:thin;scrollbar-color:var(--sbar) transparent}" in css
    assert "scrollbar-color:var(--line) transparent" not in css
