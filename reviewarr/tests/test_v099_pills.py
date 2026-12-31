"""0.9.9 (mockup v133): notes in My reviews, the menu pills of My reviews and Stats, the people of Stats by name only."""
import re
from pathlib import Path

from conftest import OWNER, login, new_client, post
from reviewarr import history
from reviewarr.db import db

STATIC = Path(history.__file__).parents[1] / "static"


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def test_my_reviews_counts_only_your_own_notes(client):
    post(client, "/api/users", {"username": "guest", "password": "Passw0rd!x", "role": "user"})
    with db() as c:
        for who in (OWNER, "guest"):
            c.execute("INSERT INTO reviews (owner, ref, title, body) VALUES (?, 'tt1', 'T', 'B')", (who,))
        c.execute("INSERT INTO reviews (owner, ref, title, body) VALUES (?, 'tt2', 'T2', 'B2')", (OWNER,))
        for _ in range(3):
            c.execute("INSERT INTO notes (owner, ref, body, created, updated) VALUES (?, 'tt1', 'private words', '', '')", (OWNER,))
        c.commit()
    mine = client.get("/api/reviews?short=1")
    assert {r["ref"]: r["notes"] for r in mine.json["reviews"]} == {"tt1": 3, "tt2": 0}
    assert "private words" not in mine.get_data(as_text=True)   # the number, not the text
    g = new_client(client)
    login(g, "guest", "Passw0rd!x")
    assert [r["notes"] for r in g.get("/api/reviews?short=1").json["reviews"]] == [0]
    assert new_client(client).get("/api/reviews").status_code == 401


def test_the_people_of_stats_have_their_name_and_accounts_apart(client, monkeypatch):
    monkeypatch.setattr(history, "_labels", lambda: {"plex:1": ("x", "Plex"), "silo:2": ("y", "Silo")})
    monkeypatch.setattr(history, "owners", lambda: {"plex:1": OWNER, "silo:2": OWNER})
    me = next(p for p in history.picker() if p["id"] == "u:" + OWNER)
    assert me["name"] == OWNER and me["where"] == "Plex, Silo"
    assert 'p.name + (p.where ? " · " + p.where : "")' in read("history.js")   # the History keeps saying them


def test_the_menus_are_loaded_and_close():
    html, js = read("index.html"), read("pillmenu.js")
    assert html.index("pillmenu.js") < html.index("myreviews.js") < html.index("/static/app.js")
    assert '"Escape" && pillOpen' in js and "aria-expanded" in js
    assert "yearPills(s.years, s.period)" in read("app.js") and "peoplePill(s.users" in read("app.js")


def test_a_card_of_my_reviews_keeps_one_line_of_marks():
    css, js = read("app.css"), read("myreviews.js")
    assert re.search(r"\.rc \.ft\{[^}]*white-space:nowrap", css) and ".rc .ft .pms{flex:0 1 auto;min-width:0;flex-wrap:nowrap;overflow:hidden}" in css
    assert "marks(r, cardRoom(r))" in js and '"With notes"' in js and "qnShowMarks() ? all.filter" in js
