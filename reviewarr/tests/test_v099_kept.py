"""0.9.9: a quick note open on two devices, a comment not sent yet, clicks that say when they failed, the ticket and the stamp."""
from pathlib import Path

from conftest import post
from reviewarr import stats
from reviewarr.db import db

STATIC = Path(stats.__file__).parents[1] / "static"


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def note(c, body, **more):
    return post(c, "/api/notes", dict({"key": "101", "body": body}, **more))


def test_a_note_never_replaces_a_newer_one(client):
    n = note(client, "From the sofa").json["note"]
    with db() as c:   # the phone, later
        c.execute("UPDATE notes SET body = 'From the phone', updated = '2030-01-01T00:00:00+00:00' WHERE id = ?", (n["id"],))
        c.commit()
    r = note(client, "From the computer", id=n["id"], seen=n["updated"])
    assert r.status_code == 409 and r.json["need"] == "newer" and r.json["note"]["body"] == "From the phone"
    assert note(client, "", id=n["id"], seen=n["updated"]).status_code == 409   # nor is it deleted
    assert note(client, "From the phone", id=n["id"], seen=n["updated"]).json["ok"]   # the same words: an answer that was lost
    now = client.get("/api/item?key=101").json["notes"][0]
    assert note(client, "From the computer", id=n["id"], seen=now["updated"]).json["ok"]
    assert note(client, "As before", id=n["id"]).json["ok"] and note(client, "As before 2", id=n["id"], seen=3).json["ok"]


def test_the_note_of_somebody_else_is_not_found_nor_shown(client):
    ref = client.get("/api/item?key=101").json["ref"]
    with db() as c:
        nid = c.execute("INSERT INTO notes (owner, ref, item_key, label, level, body, created, updated) VALUES ('someone-else',?,'101','x','movie','Their secret','2030-01-01','2030-01-01')", (ref,)).lastrowid
        c.commit()
    r = note(client, "Mine", id=nid, seen="")
    assert r.status_code == 404 and "secret" not in r.get_data(as_text=True)


def test_notes_need_somebody_signed_in(anon):
    assert anon.post("/api/notes", json={"key": "101", "body": "x", "seen": ""}, headers={"X-CSRF-Token": anon.csrf}).status_code == 401


def test_a_comment_being_written_stays_in_memory_only():
    js, un = read("comments.js"), read("unsaved.js")
    assert "cmKept.set(slot" in js and "if (r.ok) cmKept.delete(slot)" in js and 'if ("cx" in d)' in js and "localStorage" not in js and "sessionStorage" not in js
    assert "function forgetWords() { UNSENT.clear(); cmKept.clear(); asKept = null; }" in un and "cmKept.size || asKept != null ||" in un


def test_a_click_that_failed_says_so():
    assert "async function took(" in read("pagestate.js")
    for f, path in (("dsclist.js", "/api/discover/sets/delete"), ("app.js", "/api/settings/integrations"), ("account.js", "/api/me/avatar/delete"),
                    ("care.js", "/api/care/lock"), ("integrations.js", "/api/mal/match"), ("libimport.js", "/api/import/cancel")):
        js = read(f)
        assert 'took("%s"' % path in js and 'await api("%s", {});' % path not in js, f
    saga = read("timeline.js")
    assert "if (bad) toast(" in saga


def test_the_ticket_and_the_stamp():
    my, rv, css = read("myreviews.js"), read("review.js"), read("app.css")
    stub = my[my.index('<div class="stub">'):][:320]
    assert "qnPill(r)" not in stub.split("</a>")[0] and "${qnPill(r)}</div>" in my   # the notes just before the dashed line
    assert "fmtN(r.rating)" in stub and "fmtDate(r.created)" in stub
    assert "calc((100% - 40px) / 3)" in css   # never more than three in a row
    head = rv[rv.index("function rvHeadHTML"):][:900]
    assert 'rv.rating == null ? "Written "' in head   # the day is said once: on the stamp, or here without a rating


def test_a_quote_does_not_take_the_large_letter():
    rv, css = read("review.js"), read("app.css")
    body = rv[rv.index("function rvBodyHTML"):][:700]
    assert "esc(m[1])" in body and "esc(m[2])" in body and "esc(text.slice(m[0].length))" in body and "return esc(text)" in body
    assert ".rev.mag .body .cap{float:left" in css and "::first-letter" not in css
