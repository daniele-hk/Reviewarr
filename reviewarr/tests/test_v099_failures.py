"""0.9.9 (mockup v135): a page that could not be read says so instead of looking empty, the name of the browser's tab, where the
numbers of Stats come from, a review whose title left the library."""
import re
from pathlib import Path

from conftest import OWNER
from reviewarr import stats
from reviewarr.db import db

STATIC = Path(stats.__file__).parents[1] / "static"


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def test_a_failed_reading_is_never_an_empty_page():
    for f, ask, has in (("queue.js", "/api/queue", "items"), ("following.js", "/api/follows", "j.items"), ("newtitles.js", "/api/new", "items"),
                        ("library.js", "libRead(cat)", "j.items"), ("myreviews.js", "/api/reviews?short=1", "j.reviews"), ("calendar.js", "api(calUrl)", "j.events")):
        js = read(f)
        at = js.index(ask, js.index("async function libRead") + 60) if f == "library.js" else js.index(ask)
        assert "notRead(%s, j" % has in js[at:at + 320], f
    app = read("app.js")
    for has in ("notRead(j.queue_n != null, j, soft)", "notRead(s.kpis, s, soft)", "notRead(j.items, j)", "if (!j.found && j.found !== false) return void notRead(false, j)"):
        assert has in app
    assert "boxFailed(" in read("backups.js") and "boxFailed(" in read("system.js") and "boxFailed(" in read("secsettings.js")


def test_the_parts_the_pages_look_for_are_always_sent(client):
    """What notRead() looks for is in every good answer, also with nothing to show: an empty page is not a failed one."""
    for path, key in (("/api/queue", "items"), ("/api/follows", "items"), ("/api/new", "items"), ("/api/library?slim=1&cat=movie", "items"), ("/api/reviews?short=1", "reviews"),
                      ("/api/calendar", "events"), ("/api/theaters", "items"), ("/api/home", "queue_n"), ("/api/stats", "kpis"), ("/api/backups", "config"), ("/api/system", "caches"), ("/api/logs", "events")):
        r = client.get(path)
        assert r.status_code == 200 and r.json.get(key) is not None, path
    for path in ("/api/item?key=nope", "/api/person?name=Nobody%20Xyz", "/api/collection?id=nope"):
        assert client.get(path).json.get("found") is False, path   # not there: told apart from "could not be read"


def test_a_page_read_again_by_itself_stays_as_it_was():
    js = read("pagestate.js")
    assert "if (!soft && !(j && j.login)) pageFailed(" in js
    for view in ("viewQueue", "viewNew", "viewReviews", "viewFollowing", "viewStats"):
        assert "await %s(soft)" % view in read("app.js"), view


def test_the_tab_has_the_name_of_the_page():
    js = read("pagestate.js")
    assert "document.title = " in js and '"Reviewarr"' in js
    assert "tabName();" in read("app.js")
    assert read("index.html").index("pagestate.js") < read("index.html").index("/static/app.js")


def test_stats_tells_where_the_history_comes_from(monkeypatch):
    from reviewarr import tracearr
    assert "viewing history from Tautulli" not in read("app.js") and 'esc(s.history || "Reviewarr")' in read("app.js")
    for source, name in (("", "Reviewarr"), ("tracearr", "Reviewarr and Tracearr"), ("tautulli", "Reviewarr and Tautulli")):
        monkeypatch.setattr(tracearr, "source", lambda s=source: s)
        assert stats._history_name() == name


def test_a_review_whose_title_left_says_so(client):
    with db() as c:
        c.execute("INSERT INTO reviews (owner, ref, level, label, title, body) VALUES (?, 'imdb:tt0000009', 'movie', 'Gone', 'T', 'B')", (OWNER,))
        c.commit()
    j = client.get("/api/item?ref=imdb:tt0000009").json
    assert j["found"] is True and j["in_library"] is False and not j.get("external")
    assert "No longer in the library" in read("app.js")


def test_large_screens_keep_one_line():
    css = read("app.css")
    assert "@media (max-width:1739px){.curc small{white-space:normal" in css
    assert "@media (min-width:621px) and (max-width:1739px){\n  .take.take2{" in css.replace("\r\n", "\n")


def test_dates_are_written_as_everywhere():
    assert re.search(r"const fmtWhen = \(s, secs\) => s \? fmtDate\(s\)", read("app.js"))
    assert "fmtWhen(e.at, true)" in read("secsettings.js")   # the seconds matter in the event log
