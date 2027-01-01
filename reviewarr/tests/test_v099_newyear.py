"""0.9.9: the first days of a year or a month, and the custom filters that count back from today."""
import json
import re
import shutil
import subprocess  # nosec B404 (node runs our own file)
from datetime import date, datetime
from pathlib import Path

import pytest

from conftest import new_client, post
from reviewarr import libfilters, stats

STATIC = Path(__file__).resolve().parents[1] / "src" / "static"


def _root(**p):
    return {"id": "fabc123", "name": "Mine", "show": ["movie"], "root": {"op": "and", "items": [p]}}


def _piece(**p):
    return libfilters.clean_one(_root(**p))["root"]["items"][0]


def test_the_server_keeps_the_new_pieces():
    assert _piece(f="released", o="last", v=12, u="month", v2="x", evil=1) == {"f": "released", "o": "last", "v": 12, "u": "month"}
    assert _piece(f="watched", o="older", v=2, u="year") == {"f": "watched", "o": "older", "v": 2, "u": "year"}
    assert _piece(f="released", o="between", v="2026-12-31", v2="2026-01-01") == {"f": "released", "o": "between", "v": "2026-01-01", "v2": "2026-12-31"}
    assert _piece(f="year", o="eq", v=2026) == {"f": "year", "o": "eq", "v": 2026.0}


@pytest.mark.parametrize("p", [
    dict(f="released", o="last", v=0, u="month"), dict(f="released", o="last", v=1001, u="month"), dict(f="released", o="last", v=True, u="month"),
    dict(f="released", o="last", v=1.5, u="month"), dict(f="released", o="last", v="12", u="month"), dict(f="released", o="last", v=12, u="<b>"),
    dict(f="released", o="last", v=12), dict(f="released", o="last"), dict(f="imdb", o="last", v=7, u="day"), dict(f="imdb", o="eq", v=7), dict(f="year", o="eq", v=9999),
])
def test_the_server_refuses(p):
    with pytest.raises(ValueError):
        libfilters.clean_one(_root(**p))


def test_a_filter_of_the_last_months_is_saved(client):
    f = _root(f="released", o="last", v=12, u="month")
    assert post(client, "/api/me/prefs", {"filter": f}).json["filters"][0]["root"]["items"][0]["u"] == "month"
    assert post(client, "/api/me/prefs", {"filter": _root(f="released", o="last", v=12, u="week")}).status_code == 400
    assert post(new_client(client), "/api/me/prefs", {"filter": f}).status_code == 401


def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    out = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)  # nosec B603
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_the_page_counts_back_from_today():
    src = (STATIC / "filters.js").read_text(encoding="utf-8")
    iso = re.search(r"^const isoDay = .*$", (STATIC / "app.js").read_text(encoding="utf-8"), re.M).group(0)
    js = "const document = { addEventListener() {} }, window = { addEventListener() {} };\n" + iso + "\n" + src + """
    const ago = (n, u, y, m, d) => lfAgo(n, u, new Date(y, m - 1, d)), t = new Date(), day = n => isoDay(new Date(t.getFullYear(), t.getMonth(), t.getDate() + n));
    const P = (f, o, v, u) => ({ f, o, v, u }), is = (p, i) => lfMatch({ op: "and", items: [p] }, i);
    console.log(JSON.stringify([ago(1, "month", 2027, 3, 31), ago(12, "month", 2028, 2, 29), ago(1, "year", 2027, 1, 1), ago(1, "day", 2027, 1, 1),
      ["last", "older"].map(o => [day(0), day(-20), day(-40), day(3), "2026", ""].map(released => is(P("released", o, 30, "day"), { released }))),
      [2025, 2026, null].map(year => is(P("year", "eq", 2026), { year })),
      [0, 2].map(notes => [is(P("notes", "has"), { f: { notes } }), is(P("notes", "none"), { f: { notes } })]),
      lfDone(P("released", "last", 12, "month")), lfDone(P("released", "last", undefined, "month")), lfOps("year")[0][0], lfOps("imdb").some(x => x[0] === "eq"), lfFresh("released")]));"""
    r = _node(js)
    assert r[:4] == ["2027-02-28", "2027-02-28", "2026-01-01", "2026-12-31"]
    assert r[4] == [[True, True, False, False, False, False], [False, False, True, False, False, False]]   # to come, or only a year: no
    assert r[5] == [False, True, False] and r[6] == [[False, True], [True, False]]
    assert r[7:11] == [True, False, "eq", False] and r[11] == {"f": "released", "o": "last", "v": 12, "u": "month"}


def _facts(n, period):
    at = datetime(date.today().year, 1, 1, 21).astimezone()
    play = {"top": "m1", "kind": "movie", "dt": at, "secs": 6000, "ep": "m1", "title": "One", "label": "One"}
    item = {"title": "One", "label": "One", "level": "movie", "year": 1999, "minutes": 100, "genres": ["Drama"], "anime": False}
    sel = [play] * n
    return stats._facts(sel, {"m1": sel}, {"m1": item}, stats.Counter({"Drama": 1}), {}, period, "builtin", lambda i: 8, {}, sel, [])


def test_one_play_is_not_the_most_of_anything():
    said = [(f["value"], f["label"]) for f in _facts(1, str(date.today().year))]
    assert said and not any(re.search(r"\b1 (titles|plays|times|days|genres|episodes)\b", v + " " + x) for v, x in said), said
    assert not any("weekend" in x or "Most active" in x or "most common" in x for _, x in said)
    assert any("weekend" in f["label"] for f in _facts(12, "all"))


def test_a_past_year_is_not_this_year():
    past = [f["label"] for f in _facts(3, "2019")]
    assert any("in 2019" in x for x in past) and not any("this year" in x for x in past)


def test_the_new_year_has_its_pill_before_the_first_play(client):
    from contextlib import closing
    from reviewarr import library
    from reviewarr.tautulli import hdb
    y = date.today().year
    for i in library.lib["items"].values():
        i["watched_at"] = ""
    with closing(hdb()) as c:
        c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, grand_key, title, started, watched, duration, dup) "
                  "VALUES (990002, '1', 'movie', 'm-1', '', 'One', ?, 1, 6000, 0)", (int(datetime(y - 1, 6, 1, 21).timestamp()),))
        c.commit()
    r = client.get("/api/stats?user=all").json
    assert r["years"] == [y, y - 1] and r["period"] == str(y - 1)   # the pill is there, the page opens where there is something
    now_ = client.get("/api/stats?user=all&period=%d" % y)
    assert now_.status_code == 200 and now_.json["period"] == str(y) and now_.json["kpis"]["titles"] == 0


def test_the_same_days_of_last_year_add_up_from_january(client, monkeypatch):
    class Day(date):
        @classmethod
        def today(cls):
            return cls(2028, 2, 29)
    play = lambda ep, day, kind="show": {"top": "s1" if kind == "show" else ep, "ep": ep, "dt": datetime.fromisoformat(day + "T20:00:00").astimezone(),   # noqa: E731
                                         "kind": kind, "secs": 3600, "label": ep}
    plays = [play("e1", "2027-01-01"), play("e2", "2027-02-28"), play("m1", "2027-02-10", "movie"), play("e3", "2027-03-01"), play("m2", "2027-12-31", "movie"), play("e9", "2028-01-02")]
    monkeypatch.setattr(stats, "date", Day)
    monkeypatch.setattr(stats, "collect_plays", lambda uid="", since=0: (plays, "tautulli"))
    monkeypatch.setattr("reviewarr.diary.own_plays", lambda p, *a: p)
    k = client.get("/api/stats?period=2028").json["kpis"]
    assert k["same"] == {"titles": 2, "hours": 3.0, "episodes": 2, "day": "2027-02-28"}   # 29 February has no day in 2027
    assert k["prev"]["titles"] == 3 and k["prev"]["episodes"] == 3
    assert client.get("/api/stats?period=all").json["kpis"]["same"] is None


def test_the_years_of_stats_are_three_and_earlier():
    js = (STATIC / "pillmenu.js").read_text(encoding="utf-8")
    fn = re.search(r"^function yearPills.*?^\}", js, re.S | re.M).group(0)
    out = _node("const esc = String, pillMenu = (id, l, r) => `[${id}:${l}:${r}]`;\n" + fn + """
      console.log(JSON.stringify([[2027, 2026, 2025, 2024, 2023], [2027, 2026]].map(y => yearPills(y, "2027").split('<span class="yrw">')[1].split("[syear")[0])));""")
    assert [y in out[0].split("[syold")[0] for y in ("2027", "2026", "2025", "2024", "2023")] == [True, True, True, False, False]
    assert "2024" in out[0] and "2023" in out[0] and "syold" not in out[1]


def test_this_month_has_no_red_numbers():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "more = (now, was) => now > was ? delta(now, was)" in js and '" in all of " + prevName' in js and "delta(c." not in js
