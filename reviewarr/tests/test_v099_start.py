"""0.9.9: nothing heavy waits inside the first page after a start, and a write of the viewing history never closes it to the others."""
import os
import random
import sqlite3
import time
from contextlib import closing

from reviewarr import playlog, stats, tautulli

COLS = "row_id, user_id, media_type, rating_key, title, show_title, started, watched, duration, source, est, server_type, stopped"
STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "static")


def _fill(c, n):
    r, at = random.Random(1), int(time.time())
    rows = []
    for k in range(n):
        st, est = at - r.randrange(5 * 365 * 86400), int(k % 5 == 0)
        rows.append((700000 + k, "plex:1", "episode", "e%d" % r.randrange(9000), "Ep %d" % r.randrange(20), "Show %d" % r.randrange(400), st, 1, 2700,
                     "builtin" if est else "tautulli", est, "plex" if k % 4 else "silo", st + 2700))
    c.executemany("INSERT INTO plays (%s) VALUES (%s)" % (COLS, ",".join("?" * 13)), rows)


def test_years_of_plays_are_compared_in_moments(client):
    with closing(playlog.hdb()) as c:
        _fill(c, 12000)
        steps = [0]

        def tick():
            steps[0] += 1
            return steps[0] > 40   # a million SQLite steps each; now less than one, before about a thousand
        c.set_progress_handler(tick, 1000000)
        playlog.mark_dups(c)   # sqlite3.OperationalError: interrupted, when it is too much
        c.set_progress_handler(None, 0)
        c.commit()


def test_a_page_never_does_the_work_of_the_start(client, monkeypatch):
    monkeypatch.setattr(playlog, "_dups_checked", [])
    monkeypatch.setattr(playlog, "mark_dups", lambda c: (_ for _ in ()).throw(AssertionError("inside a page")))
    assert client.get("/api/home").status_code == 200 and client.get("/api/stats").status_code == 200
    stats.collect_plays()
    assert playlog._dups_checked == []


def test_a_large_write_leaves_the_history_readable(client):
    with closing(playlog.hdb()) as c:
        _fill(c, 12000)   # far more than what SQLite keeps in memory by itself
        t = time.perf_counter()
        with closing(playlog.hdb()) as other:
            other.execute("SELECT COUNT(*) FROM plays").fetchone()
        assert time.perf_counter() - t < 5
        c.rollback()


def test_the_history_is_free_while_tautulli_answers(client, monkeypatch):
    with closing(playlog.hdb()) as c:
        _fill(c, 40)
        c.commit()
    monkeypatch.setattr(tautulli, "history_source", lambda: "tautulli")
    asked = []

    def slow(cmd, **kw):
        asked.append(kw["row_id"])
        with closing(sqlite3.connect(tautulli.HISTORY_DB, timeout=0)) as w:   # "database is locked" when a write is still open
            w.execute("UPDATE plays SET user = 'x' WHERE row_id = ?", (kw["row_id"],))
            w.commit()
        if len(asked) == 4:
            raise tautulli.TautulliError("Could not reach Tautulli: gone")
        return {"video_full_resolution": "1080p", "video_codec": "h264"}
    monkeypatch.setattr(tautulli, "tautulli_get", slow)
    try:
        tautulli.quality_tick()
    except tautulli.TautulliError:
        pass
    with closing(playlog.hdb()) as c:   # what was read before the error is kept
        assert c.execute("SELECT COUNT(*) FROM plays WHERE q_read = 1").fetchone()[0] == 3


def test_the_notes_filter_does_not_follow_the_marks():
    my, qu = (open(os.path.join(STATIC, f), encoding="utf-8").read() for f in ("myreviews.js", "queue.js"))
    assert "nNotes = all.filter(r => r.notes).length" in my and "qnShowMarks" not in my
    assert '["notes", "With notes"' in qu and '["rated", "Rated"' in qu and "qnShowMarks" not in qu and '["anime", "Anime"]];' in qu
