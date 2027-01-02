"""0.9.9: what the sweeps of 2027-01-02 over the whole app found (every button pressed with the save refused, lost or sent twice;
long and odd content at every width; TMDB, Radarr and Sonarr with pieces of their answers missing)."""
import io
import json

import pytest

from reviewarr import arr, tmdb
from reviewarr.tidy import ARR, TMDB, tidy
from test_v099_late import _part
from test_v099_small_things import _node, _read


def test_the_same_change_pressed_twice_is_sent_once():
    out = _node("""let n = 0; const sent = []; const FormData = class {};
        const apiSend = (p, b) => { const me = ++n; sent.push(p); return new Promise((r, j) => setTimeout(() => p === "/lost" ? j(new Error("x")) : r({ ok: true, n: me }), 5)); };"""
                + _part("app.js", "let onWay = null;", "\nasync function apiSend(") + """
        (async () => { const r = await Promise.all([api("/a", { on: 1 }), api("/a", { on: 1 })]);          // a double press: one
        const s = await Promise.all([api("/a", { on: 1 }), api("/a", { on: 0 }), api("/a", { on: 1 })]);   // on, off, on: three
        await api("/a", { on: 1 }); await api("/a", { on: 1 });                                            // one after the other: two
        await Promise.all([api("/f", new FormData()), api("/f", new FormData()), api("/g"), api("/g")]);   // files and reads: as they are
        await Promise.allSettled([api("/lost", {}), api("/lost", {})]); await api("/lost", {}).catch(() => 0);
        console.log(JSON.stringify([r.map(x => x.n), r[0] !== r[1], s.map(x => x.n), sent.join(" ")])); })()""")
    assert out == [[1, 1], True, [2, 3, 4], "/a /a /a /a /a /a /f /f /g /g /lost /lost"]


def test_the_menus_open_before_any_title_was_opened():
    """Year in review of the Diary is a menu of the same kind as Review on: with no title opened yet it did not open."""
    out = _node("let T = null, RV_T = null, RV_AT = 0;" + _part("reviewstack.js", "function rvList()", "/* 0.9.9: which review")
                + "const a = rvShown(); T = { review: { id: 0, title: 'x' }, reviews: [{ id: 0 }] }; console.log(JSON.stringify([a, rvShown().title]))")
    assert out == [None, "x"]


def test_refused_choices_say_so_where_they_can_be_read():
    send = _part("account.js", "const send = make", "const custom")
    assert 'm.closest("details").open' in send and "renderReviewButtons(false); }" in send   # the message was inside a folded form
    assert "else t.disabled = false;" in _part("system.js", "t.dataset.run)", "actLoad();")
    assert "if (!box.isConnected) return;" in _part("homecoming.js", "const update = ", "const below")


def test_cast_and_similar_titles_that_did_not_come_say_so():
    assert 'if (c.ok === false) return partFailed(box, "Cast"' in _part("app.js", "async function loadCast", "syncArrows(box)")
    assert 'if (r.ok === false) return partFailed(box, "More like this"' in _part("similar.js", "async function loadSimilar", "syncArrows(box)")
    assert "esc(name)" in _part("pagestate.js", "function partFailed", "\n}")


def test_back_on_the_computer_closes_what_belonged_to_the_page():
    js = _part("phoneback.js", "if (window.navigation)", "const eye")
    assert '"traverse"' in js and "phone()" in js and "closeMeMenu()" in js and "l[1]()" in js   # the same closers of the phone: the key shown once stays


def test_cut_text_says_itself_whole():
    js, html = _read("cuttext.js"), _read("index.html")
    assert "/static/cuttext.js?v=" in html and "[title],[data-tip]" in js and "innerHTML" not in js
    assert "removeAttribute(\"title\")" in js


def test_odd_fields_of_other_services_count_as_missing():
    d = tidy({"title": 7, "overview": None, "runtime": "long", "vote_average": True, "genres": [None, "x", {"id": 1}, {"id": 2, "name": "Drama"}],
              "credits": {"cast": [{"id": 1}, {"id": 2, "name": "Ann", "character": []}], "crew": "x"}, "release_dates": {"results": [None, {"iso_3166_1": "US"}]},
              "unknown": [1, None]}, TMDB)
    assert d == {"overview": None, "genres": [{"id": 2, "name": "Drama"}], "credits": {"cast": [{"id": 2, "name": "Ann"}]},
                 "release_dates": {"results": [{"iso_3166_1": "US"}]}, "unknown": [1]}
    assert tidy([{"title": "A", "genres": ["Drama"], "ratings": [], "images": [None, {"url": "/x"}]}], ARR) == [{"title": "A", "genres": ["Drama"], "images": [{"url": "/x"}]}]


@pytest.mark.parametrize("answer", ([], "text", None, 7))
def test_an_answer_of_another_kind_is_no_answer(monkeypatch, answer):
    monkeypatch.setattr(tmdb, "key", lambda: "k" * 32)
    monkeypatch.setattr(tmdb, "_urlopen", lambda *a, **k: io.BytesIO(json.dumps(answer).encode()))
    with pytest.raises(ValueError):
        tmdb.tmdb_get("/movie/1")
    assert tmdb.movie_info(987654) == {}


def test_a_movie_with_pieces_missing_still_has_its_page(monkeypatch):
    monkeypatch.setattr(tmdb, "key", lambda: "k" * 32)
    monkeypatch.setattr(tmdb, "_urlopen", lambda *a, **k: io.BytesIO(json.dumps(
        {"title": "A", "credits": {"cast": [None, {"id": 1}, {"id": 2, "name": "Ann"}], "crew": [None, {"job": "Director"}]}, "genres": [None],
         "videos": {"results": [None]}, "production_countries": [None], "release_dates": {"results": [None]}}).encode()))
    info = tmdb.movie_info(987655)
    assert info["title"] == "A" and info["actors"] == ["Ann"] and info["directors"] == [] and info["genres"] == []


def test_empty_places_in_the_lists_of_radarr(monkeypatch):
    monkeypatch.setattr(arr, "integ", lambda k: "http://radarr.test:7878")
    monkeypatch.setattr(arr, "_urlopen", lambda *a, **k: io.BytesIO(json.dumps([None, "x", {"title": "A", "inCinemas": 3}]).encode()))
    assert arr._get("radarr", "calendar") == [{"title": "A"}]
    assert arr._get("radarr", "movie") == [{"title": "A", "inCinemas": 3}]   # thousands of rows: as they are


def test_my_lists_with_none_linked_has_the_form_at_the_left():
    css = _read("app.css")
    assert ".rcgrid:not(:has(>.rclist:not(.rcadd))){display:block}" in css and ".rcgrid>.rcadd:only-child{max-width:620px" in css


def test_a_finished_play_is_looked_at_once(monkeypatch):
    """The same play given twice by Tracearr (finished, then not) was newly finished at every reading: a scan every five minutes."""
    from contextlib import closing
    from reviewarr import played, tautulli, tracearr
    cid, seen = "0a1b2c3d-0000-4000-8000-000000000001", []
    rows = [{"id": cid, "media_type": "movie", "media_title": "Twice", "watched": w, "started_at": "2026-12-30T20:00:00Z"} for w in (True, False)]
    monkeypatch.setattr(played, "after", lambda ids, trigger: seen.extend(ids))
    monkeypatch.setattr(tracearr, "source", lambda: "tracearr")
    monkeypatch.setattr(tracearr, "_pages", lambda path, params, **k: iter(rows if params.get("media_type") == "movie" else []))
    monkeypatch.setattr(tracearr, "tr_get", lambda *a, **k: {})
    monkeypatch.setattr(tracearr, "check_alerts", lambda: None)
    monkeypatch.setattr(tautulli, "_scanned", {})
    tracearr.update_section("tracearr", last_sync="2026-12-30T10:00:00+00:00", scan_on_new=True)
    try:
        for _ in range(3):
            tracearr._next[0] = 0
            assert tracearr.tick()["new_watched"] == 1   # it does look newly finished each time
        assert seen == [tracearr.row_id(cid)]
        other = cid.replace("0a", "0c", 1)
        rows.append(dict(rows[0], id=other))
        tracearr._next[0] = 0
        tracearr.tick()
        assert seen == [tracearr.row_id(cid), tracearr.row_id(other)]
    finally:
        with closing(tautulli.hdb()) as c:
            c.execute("DELETE FROM plays WHERE title = 'Twice'")
            c.commit()
        tracearr.update_section("tracearr", last_sync=None)


def test_scan_history_names_what_started_each_scan():
    js = _part("libsettings.js", "const trig = {", "|| \"manual\"")
    assert all(k in js for k in ("auto:", "tautulli:", "tracearr:", "upgrade:", '"fix match":'))
