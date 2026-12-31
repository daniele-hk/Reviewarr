"""0.9.9 About you: the new curiosities tell only what the data says, each in one short line; what a user keeps (notes,
tags, Diary pages, comments received) is counted for that user only. To review draws every title, in steps."""
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from conftest import OWNER, login, new_client, post
from reviewarr import aboutyou, shared, stats
from reviewarr.db import db

STATIC = Path(stats.__file__).parents[1] / "static"


def _film(k, **kw):
    return dict({"key": k, "level": "movie", "title": "Film " + k, "label": "Film " + k, "ref": "tt" + k, "genres": [], "directors": [], "actors": [], "countries": []}, **kw)


def _play(when, top, ep=None, kind="movie", label=""):
    return {"dt": when.astimezone(), "kind": kind, "top": top, "ep": ep or top, "secs": 6000, "label": label or "Film " + top}


def _by_title(cards):
    return {t: (g, x) for g, _i, t, x in cards}


def test_nothing_is_told_without_data():
    assert aboutyou.from_plays([], {}) == [] and aboutyou.from_reviews({}, {}) == []


def test_what_the_plays_tell():
    y = date.today().year - 2
    items = {str(n): _film(str(n), directors=["Ann Lee"], actors=["Bo Ray"], genres=["Horror"], countries=["C%d" % n], released="%d-10-0%d" % (y, n)) for n in range(1, 6)}
    plays = [_play(datetime(y, 10, n + 2, 21), str(n)) for n in range(1, 6)] + [_play(datetime(y, 1, 1, 15), "1"), _play(datetime(y, 3, 1, 15), "1")]
    c = _by_title(aboutyou.from_plays(plays, items))
    assert c["New Year's film"] == (0, "Film 1, the first of %d" % y)
    assert c["5 horror films"][1] == "in October %d, your Halloween mood" % y
    assert c["Ann Lee"][1] == "your most watched director, 5 titles" and c["Bo Ray"][1] == "the face you see most, 5 titles"
    assert "5 countries" in c and "4 in the first week" in c   # one of the five was seen before its release
    assert not any(t.startswith("Quiet") for t in c)   # too few plays to say so


def test_a_year_ago_and_the_quiet_day():
    today = datetime.now().replace(hour=20, minute=0)
    if (today.month, today.day) == (2, 29):
        pytest.skip("no such day a year ago")
    monday = datetime(2024, 1, 1, 20)
    plays = [_play(today.replace(year=today.year - 1), "1")] + [_play(monday + timedelta(days=7 * w + d), "2") for w in range(12) for d in (0, 1, 2, 3, 4, 5) if (w, d) != (0, 0)]
    c = _by_title(aboutyou.from_plays(plays, {}))
    assert c["A year ago today"][1] == "you watched Film 1"
    assert any(t.startswith("Quiet ") for t in c) and any(x == "your busiest month ever, 26 plays" or "busiest month" in x for _, x in c.values())


def test_shows_on_hold_and_almost_there(monkeypatch):
    items, plays = {}, []
    old = datetime.now() - timedelta(days=200)
    for s, total, seen in (("a", 8, 6), ("b", 20, 3), ("c", 5, 5)):
        items[s] = _film(s, level="show", title="Show " + s, eps_total=total)
        for e in range(total):
            k = "%s%d" % (s, e)
            items[k] = {"key": k, "level": "episode", "season": 1, "show_key": s, "ref": k}
            if e < seen:
                plays.append(_play(old + timedelta(days=e), s, k, "show", "Show " + s))
    monkeypatch.setattr("reviewarr.library.status_of", lambda i: "progress")
    c = _by_title(aboutyou.from_plays(plays, items))
    assert c["2 shows on hold"] == (1, "started, and still for three months")
    assert c["Almost there"][1] == "Show a, 2 episodes left"
    monkeypatch.setattr("reviewarr.library.status_of", lambda i: "watched")   # marked watched elsewhere: not unfinished
    assert "Almost there" not in _by_title(aboutyou.from_plays(plays, items))


def test_what_the_reviews_tell():
    items = {str(n): _film(str(n), directors=["Ann Lee"], aud={"imdb": "6.1"}) for n in range(1, 4)}
    sunday = datetime(2026, 1, 4, 12)
    rv = {"tt%d" % n: {"ref": "tt%d" % n, "body": "word " * 1000, "rating": 9 if n < 4 else None, "created": (sunday + timedelta(days=7 * n)).isoformat()} for n in range(1, 9)}
    c = _by_title(aboutyou.from_reviews(rv, items))
    assert c["8,000 words"][1] == "in all your reviews" and c["Sunday writer"][1] == "the day you review most"
    assert c["Hidden gem"][1].endswith("you 9, IMDb 6.1") and c["Ann Lee"][1] == "the director you rate highest, 9.0"
    same_day = {k: dict(r, created=sunday.isoformat()) for k, r in rv.items()}   # brought in together: one day of writing
    assert not any(t.endswith("writer") for t in _by_title(aboutyou.from_reviews(same_day, items)))


def test_what_a_user_keeps_is_counted_for_them_only(client):
    post(client, "/api/users", {"username": "guest", "password": "Passw0rd!x", "role": "user"})
    with db() as c:
        for n in range(4):
            c.execute("INSERT INTO notes (owner, ref, body, created, updated) VALUES (?, 'tt1', 'x', '', '')", (OWNER,))
            c.execute("INSERT INTO tags (owner, ref, tag) VALUES (?, ?, 'rewatch')", (OWNER, "tt%d" % n))
            c.execute("INSERT INTO diary_pages (owner, day, data, updated) VALUES (?, ?, '{}', '')", (OWNER, "2026-01-0%d" % (n + 1)))
        for ref, on in (("tt1", 1), ("tt2", 0)):   # one shared, one taken back
            c.execute("INSERT INTO reviews (owner, ref, title, body, shared, sid) VALUES (?, ?, 'T', 'B', ?, ?)", (OWNER, ref, on, "sid" + ref))
        for who, sid in (("guest", "sidtt1"), (OWNER, "sidtt1"), ("guest", "sidtt2"), ("gone", "sidtt1")):
            c.execute("INSERT INTO review_comments (sid, owner, body, at) VALUES (?, ?, 'hello', '')", (sid, who))
        c.commit()
    c = _by_title(aboutyou.own(OWNER, 12))
    assert {"4 quick notes", "4 Diary pages", "rewatch", "12 waiting", "1 comment"} == set(c)
    assert aboutyou.own("guest", 0) == []
    if shared.on():
        g = new_client(client)
        login(g, "guest", "Passw0rd!x")
        texts = " ".join(x["title"] for x in g.get("/api/stats").json["about"])
        assert "rewatch" not in texts and "quick notes" not in texts
    assert new_client(client).get("/api/stats").status_code == 401


def test_every_sentence_is_short_and_the_longest_review_is_told_once():
    facts = [{"icon": "spark", "value": "3327 characters", "label": "Your longest review · X"}, {"icon": "star", "value": "8/10", "label": "Your most common rating"}]
    got = stats.merge_curiosities([], facts)
    assert [x["text"] for x in got] == ["your most common rating"]
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert ">Curiosities, always in a new combination" in js and "s.about.length)} curiosities" not in js


def test_to_review_draws_every_title_in_steps():
    js = (STATIC / "queue.js").read_text(encoding="utf-8")
    assert ".slice(0, 600)" not in js and 'id="qmore"' in js and "queueMax += 600" in js


def test_a_play_of_a_film_that_left_the_library_never_breaks_stats(client):
    """The film seen in October and then deleted from the servers took the whole page away."""
    from contextlib import closing
    from reviewarr.tautulli import hdb
    when = int(datetime(date.today().year - 1, 10, 20, 21).timestamp())
    with closing(hdb()) as c:
        c.execute("INSERT INTO plays (row_id, user_id, media_type, rating_key, grand_key, title, started, watched, duration, dup) "
                  "VALUES (990001, '1', 'movie', 'gone-1', '', 'Gone', ?, 1, 6000, 0)", (when,))
        c.commit()
    r = client.get("/api/stats?period=all&user=all")
    assert r.status_code == 200 and "kpis" in r.json and any(y == date.today().year - 1 for y in r.json["years"])
    gone = [_play(datetime(2025, 10, 5, 21), "gone"), _play(datetime(2025, 10, 6, 21), "gone", "e1", "show")]
    assert isinstance(aboutyou.from_plays(gone, {}), list) and isinstance(stats.about_you(gone, {}, None, "tautulli"), list)


def test_a_curiosity_that_fails_is_left_out_alone(client, monkeypatch):
    def broken(*a):
        raise KeyError("level")
    monkeypatch.setattr(aboutyou, "from_plays", broken)
    monkeypatch.setattr(aboutyou, "own", broken)
    stats._about_cache.clear()
    assert client.get("/api/stats").status_code == 200


def test_a_page_that_fails_says_so():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "if (notRead(s.kpis, s, soft)) return;" in js and 'id="pgagain">Try again' in (STATIC / "pagestate.js").read_text(encoding="utf-8")
    assert "if (!soft && n === pageNo) pageFailed" in js   # never over another page opened meanwhile


def test_posted_on_marks_are_with_the_other_marks():
    js = (STATIC / "account.js").read_text(encoding="utf-8")
    look, reviews = js.index("async function setLook"), js.index("async function setReviews")
    assert js.count('srow("Posted on marks"') == 1 and look < js.index('srow("Posted on marks"') < reviews


def test_the_calendar_writes_the_days_in_full():
    js, css = ((STATIC / f).read_text(encoding="utf-8") for f in ("calendar.js", "app.css"))
    assert '"Monday", "Tuesday", "Wednesday"' in js and "@media (max-width:1100px){.calgrid .wd span{display:none}}" in css
