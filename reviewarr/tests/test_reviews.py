from conftest import post
from reviewarr import ai, library


def test_library_and_item(client):
    movies = client.get("/api/library?cat=movie").json["items"]
    assert {m["title"] for m in movies} >= {"Dune: Part Two", "Past Lives"}
    assert all(m["poster"].startswith("/api/img/") for m in movies)
    assert client.get("/api/library?cat=anime").json["items"][0]["title"] == "Frieren"
    show = client.get("/api/item?key=200").json
    assert show["level"] == "show" and [k["short"] for k in show["children"]] == ["Season 1", "Season 2"]
    assert show["review_buttons"]["buttons"][0]["id"] == "imdb"   # the review button now lives apart from the links
    assert any(l["id"] == "plex" for l in show["links"]) is False   # plex not configured: no web url
    season = client.get("/api/item?key=201").json
    assert season["crumbs"][0]["label"].startswith("The Bear")
    assert season["links"][0]["url"].endswith("episodes/?season=1")
    ep = client.get("/api/item?key=211").json
    assert ep["level"] == "episode" and ep["links"][0]["url"] == "https://www.imdb.com/title/tt9110000/"
    movie = client.get("/api/item?key=101").json
    assert movie["aud"]["imdb"] == 7.5 and "rating" not in movie   # no personal server rating on the page


def test_review_cycle_and_drafts(client):
    ref = library.lib["items"]["101"]["ref"]
    assert post(client, "/api/drafts", {"ref": ref, "key": "101", "title": "Half", "body": "Some text", "notes": "great", "rating": 8}).json["ok"]
    it = client.get("/api/item?key=101").json
    assert it["draft"]["body"] == "Some text" and it["draft"]["notes"] == "great"
    assert client.get("/api/home").json["drafts"][0]["label"].startswith("Dune")
    assert client.get("/api/home").json["drafts"][0]["start"] == "Some text"   # 0.9.7: the first words, for the note in Home
    r = post(client, "/api/reviews", {"ref": ref, "key": "101", "title": '"Dune" is huge', "body": "x" * 900, "rating": 9}).json
    assert r["ok"] and r["review"]["rating"] == 9
    assert client.get("/api/item?key=101").json["draft"] is None   # saving removes the draft
    assert client.get("/api/drafts").json["drafts"] == []
    lib_items = {m["key"]: m for m in client.get("/api/library?cat=movie").json["items"]}
    assert lib_items["101"]["reviewed"] and lib_items["101"]["my_rating"] == 9
    assert post(client, "/api/reviews", {"ref": ref, "key": "101", "title": "t", "rating": 11}).status_code == 400
    q = client.get("/api/queue").json["items"]
    assert "101" not in [i["key"] for i in q] and "102" in [i["key"] for i in q]
    s = client.get("/api/search?q=dune").json
    assert s["titles"][0]["key"] == "101" and s["reviews"][0]["title"] == '"Dune" is huge'
    assert post(client, "/api/reviews/delete", {"ref": ref}).json["ok"]
    assert client.get("/api/reviews").json["reviews"] == []


def test_season_and_episode_reviews(client):
    for key in ("201", "211"):
        ref = library.lib["items"][key]["ref"]
        assert post(client, "/api/reviews", {"ref": ref, "key": key, "title": "T", "body": "B", "rating": 7}).json["ok"]
    kids = client.get("/api/item?key=200").json["children"]
    assert kids[0]["reviewed"] and not kids[1]["reviewed"]
    levels = sorted(r["level"] for r in client.get("/api/reviews").json["reviews"])
    assert levels == ["episode", "season"]


def test_tags_and_seen(client):
    ref = library.lib["items"]["102"]["ref"]
    assert post(client, "/api/tags", {"ref": ref, "tags": ["rewatch", "Rewatch", "cozy"]}).json["tags"] == ["cozy", "rewatch"]
    assert post(client, "/api/tags", {"ref": ref, "tags": ["<b>"]}).status_code == 400
    library.lib["items"]["104"]["new_at"] = "2025-06-01T00:00:00+00:00"
    library._marks["hit"] = (None, None)   # changed by hand, not by a scan
    assert client.get("/api/item?key=104").json["new"]
    post(client, "/api/seen", {"key": "104"})
    assert not client.get("/api/item?key=104").json["new"]


def test_prompt_rules(client):
    item = library.lib["items"]["101"]
    p = ai.build_prompt(item, "", "loved the sound", 8)
    assert "My rating: 8/10" in p and "never write the rating" in p
    assert "between 800 and 2000 characters" in p
    assert "loved the sound" in p and "TITLE:" in p
    assert "hyphens or dashes" in p
    assert "—" not in p and " - " not in p.replace("- ", "")   # no dashes inside our own rules
    # per user settings
    post(client, "/api/me/assistant", {"min_chars": 500, "max_chars": 900, "instructions": "Be short.", "label": "My project", "link": "https://claude.ai/project/abc"})
    j = post(client, "/api/review-prompt", {"key": "101", "notes": "", "rating": 7}).json
    assert "between 500 and 900" in j["prompt"] and "Be short." in j["prompt"]
    assert j["url"] == "https://claude.ai/project/abc" and not j["prefilled"] and j["label"] == "My project"
    post(client, "/api/me/assistant", {"link": "", "provider": "chatgpt", "label": ""})
    j = post(client, "/api/review-prompt", {"key": "101", "rating": 7}).json
    assert j["url"].startswith("https://chatgpt.com/?q=") and j["prefilled"] and j["label"] == "Open ChatGPT"
    assert post(client, "/api/me/assistant", {"link": "javascript:alert(1)"}).status_code == 400
    assert post(client, "/api/me/assistant", {"min_chars": 3000, "max_chars": 1000}).status_code == 400


def test_parse_draft():
    t, b = ai.parse_draft("TITLE: A great night\nREVIEW:\nI loved it.\n\nReally.")
    assert t == "A great night" and b == "I loved it.\n\nReally."
    t, b = ai.parse_draft("**Title:** \"Dune\" is huge\n**Review:** It works.")
    assert t == '"Dune" is huge' and b == "It works."      # titles with inner quotes are kept intact
    t, b = ai.parse_draft("Title: \"Just quoted\"\nREVIEW: x")
    assert t == "Just quoted"
    t, b = ai.parse_draft("My headline\nFirst paragraph.\n\nSecond paragraph.")   # no markers: first line = title
    assert t == "My headline" and b == "First paragraph.\n\nSecond paragraph."
    t, b = ai.parse_draft("Only one line")
    assert t == "" and b == "Only one line"
    t, b = ai.parse_draft("# Heading here\r\nBody")
    assert t == "Heading here" and b == "Body"


def test_stats_and_export(client):
    ref = library.lib["items"]["101"]["ref"]
    post(client, "/api/reviews", {"ref": ref, "key": "101", "title": "T", "body": "B", "rating": 9})
    s = client.get("/api/stats?period=2025").json
    k = s["kpis"]
    assert s["period"] == "2025" and k["movies"] == 4 and k["shows"] == 2 and k["titles"] == 6
    assert s["vs"]["mine"][8] == 1 and s["vs"]["imdb"][7] == 1      # Dune: you 9, IMDb 7.5
    assert s["top_rated"][0]["key"] == "101"
    days = {d["d"]: d for d in s["heat"]["days"]}
    assert days["2025-01-10"]["m"] == 1 and days["2025-01-10"]["t"] == ["Dune: Part Two (2024)"]
    assert len(s["facts"]) >= 3 and all(f["value"] for f in s["facts"])
    assert sum(p["pct"] for p in s["habits"]["parts"]) in (99, 100, 101)
    assert client.get("/api/stats?period=all").json["period"] == "all"
    assert client.get("/api/stats?period=<script>").status_code == 200
    m = client.get("/api/home").json["month"]
    assert set(m["cur"]) == {"titles", "hours", "reviews", "avg"}
    md = client.get("/api/reviews/export?format=md")
    assert md.mimetype == "application/zip"
    assert client.get("/api/reviews/export?format=csv").data.startswith(b"ref,")


def test_img_without_server(client):
    assert client.get("/api/img/101/poster").status_code == 404
    assert client.get("/api/img/101/../../etc").status_code == 404
