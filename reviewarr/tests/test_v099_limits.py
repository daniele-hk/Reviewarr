"""0.9.9: texts for the assistant are never cut in silence, the calendar holds only the weeks of its month, broken pictures come back."""
import os
import urllib.parse

import pytest
from conftest import ROOT, post

from reviewarr import ai, library, notes


def _static(name):
    with open(os.path.join(ROOT, "src", "static", name), encoding="utf-8") as f:
        return f.read()


def test_long_instructions_are_kept_whole(client):
    long = "Rule. " * 1999 + "THE END"   # 12,001 characters
    long = long[1:]
    assert len(long) == ai.INSTRUCTIONS_MAX
    assert post(client, "/api/me/assistant", {"instructions": long}).json["prefs"]["instructions"] == long
    j = post(client, "/api/review-prompt", {"key": "101", "rating": 7}).json
    assert "THE END" in j["prompt"]
    assert j["prefilled"]   # and all of it is in the link of the chat


def test_too_long_instructions_are_refused_and_the_old_ones_stay(client):
    post(client, "/api/me/assistant", {"instructions": "Be short."})
    r = post(client, "/api/me/assistant", {"instructions": "x" * (ai.INSTRUCTIONS_MAX + 1)})
    assert r.status_code == 400 and "12,001" in r.json["msg"] and "12,000" in r.json["msg"]
    assert client.get("/api/me/assistant").json["prefs"]["instructions"] == "Be short."


@pytest.mark.parametrize("path", ["/api/review-prompt", "/api/review-draft"])
def test_too_long_impressions_are_refused(client, path):
    r = post(client, path, {"key": "101", "notes": "x" * (ai.NOTES_MAX + 1)})
    assert r.status_code == 400 and "5,001" in r.json["msg"]


def test_impressions_and_quick_notes_both_arrive_whole(client):
    typed = "a" * (ai.NOTES_MAX - 7) + "TYPED"
    assert post(client, "/api/notes", {"key": "101", "body": "b" * 4900 + "QUICK"}).json["ok"]
    p = post(client, "/api/review-prompt", {"key": "101", "notes": typed, "quick_notes": True}).json["prompt"]
    assert "TYPED" in p and "QUICK" in p
    assert notes.AI_CHARS + ai.NOTES_MAX < 2 * ai.NOTES_MAX + 500


def test_anonymous_reads_and_writes_nothing(anon):
    assert anon.get("/api/me/assistant").status_code == 401
    for path in ("/api/me/assistant", "/api/review-prompt", "/api/review-draft"):
        assert post(anon, path, {"key": "101", "instructions": "x"}).status_code == 401


def test_the_page_shows_how_much_room_is_left(client):
    assert client.get("/api/me/assistant").json["limits"] == {"instructions": 12000, "notes": 5000}
    assert "textRoom(" in _static("assistant.js") and "textRoom(" in _static("review.js")


def test_calendar_index_and_backdrops():
    assert "i < days" in _static("calendar.js") and "i < 42" not in _static("calendar.js")
    assert "nth-child(43)" not in _static("app.css")   # the corners follow the last week, whatever its number
    assert ".hero .bd img.bad" in _static("app.css")
    assert "se.scrollTop < 4" in _static("settings.js")


def test_the_style_of_the_year_in_review_is_on_only_with_the_show():
    """recap.css has short names (.src, .film, .done...) that other pages use too."""
    js = _static("recap.js")
    assert "recapSheet = link.sheet; recapStyle(false)" in js   # off as soon as it is read
    assert js.index("recapStyle(true)") < js.index("RC.open(") < js.index("finally { recapStyle(false)")
    assert "recap.css" not in _static("index.html")


def test_to_review_has_the_panel_of_the_phone_and_one_look_for_switches():
    js, css = _static("queue.js"), _static("app.css")
    assert "lpPanel(" in js and 'lpLine("Cover size", sizeSlider())' in js and 'id="qq"' in js
    assert ".switch.on i{background:var(--accbg);border-color:var(--acc)}" in css and ".tog input:checked+i{background:var(--accbg);border-color:var(--acc)}" in css


def test_the_longest_prompt_is_already_in_the_chat(client):
    """Instructions, impressions and quick notes at their limits, and the two reviews for the voice: all in the link."""
    words = "Scrivi parole semplici, perché così è più bello da leggere.\n" * 300
    post(client, "/api/me/assistant", {"instructions": words[:ai.INSTRUCTIONS_MAX - 1] + "Z", "samples": True})
    for key in ("102", "103"):
        ref = library.lib["items"][key]["ref"]
        assert post(client, "/api/reviews", {"ref": ref, "key": key, "title": "Bello", "body": words[:3000], "rating": 7}).json["ok"]
    item = library.lib["items"]["101"]
    both = words[:ai.NOTES_MAX] + "\n\nMy notes while watching:\n" + words[:notes.AI_CHARS]
    prompt = ai.build_prompt(item, "owner", both, 8)
    assert len(prompt) > 23000 and prompt.count("Bello") == 2
    url, inside = ai.web_target(ai.ai_prefs("owner"), prompt)
    assert inside and len(url) <= ai.LINK_MAX
    assert urllib.parse.unquote(url.split("?q=")[1]) == prompt   # whole
    p = {"link": "", "provider": "chatgpt"}
    assert ai.web_target(p, "parole " * 9000) == ("https://chatgpt.com/", False)   # too long for the site: copied and pasted
