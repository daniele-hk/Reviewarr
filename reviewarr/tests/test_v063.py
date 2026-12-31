"""0.6.3: About you in Stats, faster headline pictures."""
import os
from datetime import datetime, timedelta

from conftest import OWNER, OWNER_PW, TMP, login, new_client, post
from reviewarr import feeds, library, stats
from reviewarr.db import db


def _p(dt, top, ep=None, kind="show", secs=1500, label="Demo"):
    return {"dt": dt.astimezone(), "kind": kind, "top": top, "ep": ep or top, "secs": secs, "label": label}


def test_about_you_tells_how_you_watch(client):
    items = library.lib["items"]
    for s in (1, 2, 3):
        for e in range(1, 6):
            k = "9%d%d" % (s, e)
            items[k] = {"key": k, "level": "episode", "season": s, "episode": e, "show_key": "990", "season_key": "99%d" % s,
                        "label": "Ep", "title": "Ep", "ref": k}
    items["990"] = {"key": "990", "level": "show", "title": "Night Show", "label": "Night Show", "ref": "tt990", "year": 2015,
                    "countries": ["Japan"], "anime": True}
    base = datetime(2025, 12, 25, 23, 0)
    plays = [_p(base + timedelta(minutes=30 * e), "990", "91%d" % e) for e in range(1, 6)]          # S1 on Christmas night
    plays += [_p(base + timedelta(hours=8, minutes=30 * e), "990", "92%d" % e) for e in range(1, 6)]  # S2 the next morning
    plays += [_p(base + timedelta(hours=20, minutes=30 * e), "990", "93%d" % e) for e in range(1, 6)]  # S3 that evening
    plays += [_p(base - timedelta(days=200 + 40 * k), "990", "911") for k in range(3)]             # coming back now and then
    cards = stats.about_you(plays, {}, lambda i: None, "tautulli")
    titles = {c["title"] for c in cards}
    texts = " | ".join(c["text"] for c in cards)
    assert "Night owl" in titles and "Christmas Day" in titles and "from a season finale to the next season" in texts
    assert any(c["title"].endswith("in a day") for c in cards) and "fastest season (Night Show S" in texts
    assert "Comfort show" in titles and "Japan 100%" in titles
    facts = [{"icon": "flame", "value": "9 episodes", "label": "Binge record · Night Show"}, {"icon": "star", "value": "8/10", "label": "Your most common rating"}]
    merged = stats.merge_curiosities(cards, facts)   # 0.6.4: one pool, the curiosities About you already tells are left out
    assert len(merged) == len(cards) + 1 and merged[-1]["group"] == "How you review" and merged[-1]["title"] == "8/10"
    assert all(c["group"] in stats.GROUPS for c in merged)
    for k in [k for k in items if k.startswith("99") or k.startswith("91") or k.startswith("92") or k.startswith("93")]:
        items.pop(k, None)


def test_about_you_reviews_and_privacy(client):
    ref = library.lib["items"]["102"]["ref"]
    post(client, "/api/reviews", {"ref": ref, "key": "102", "title": "Mine", "body": "one two three four", "rating": 8})
    a = client.get("/api/stats").json["about"]
    assert any(c["group"] == "How you review" for c in a)
    post(client, "/api/users", {"username": "guest", "password": "Passw0rd!x", "role": "user"})
    g = new_client(client)
    login(g, "guest", "Passw0rd!x")
    s = g.get("/api/stats").json
    assert s["source"] == "none" and s["about"] == []      # nobody else's viewing, no reviews of their own yet


def test_failed_pictures_are_not_tried_again(client, monkeypatch):
    calls = []
    monkeypatch.setattr(feeds, "image_bytes", lambda g, f: calls.append(1) or None)
    feeds._img_failed.clear()
    assert feeds.cached_image("e" * 24, "f" * 16) is None
    assert feeds.cached_image("e" * 24, "f" * 16) is None
    assert len(calls) == 1


def test_pictures_saved_by_older_versions_are_kept(client):
    d = feeds._img_dir()
    os.makedirs(d, exist_ok=True)
    with db() as c:
        c.execute("INSERT INTO feed_items (feed, guid, title, link, at, summary, seen, image) VALUES (?,?,?,?,?,?,?,?)",
                  ("1" * 16, "7" * 24, "One feed", "https://ex.com/a", "2099-01-01T00:00:00+00:00", "", "", "https://ex.com/a.png"))
        c.commit()
    open(os.path.join(d, "7" * 24 + ".png"), "wb").write(b"\x89PNG\r\n\x1a\nold")
    got = feeds.cached_image("7" * 24, "1" * 16, fetch=False)
    assert got and got[1] == "image/png" and os.path.exists(os.path.join(d, "%s-%s.png" % ("1" * 16, "7" * 24)))
    # the same guid in two feeds: an old picture is never given to either (it may be the other feed's)
    with db() as c:
        c.execute("INSERT INTO feed_items (feed, guid, title, link, at, summary, seen, image) VALUES (?,?,?,?,?,?,?,?)",
                  ("2" * 16, "8" * 24, "x", "https://ex.com/b", "2099-01-01T00:00:00+00:00", "", "", "https://ex.com/b.png"))
        c.execute("INSERT INTO feed_items (feed, guid, title, link, at, summary, seen, image) VALUES (?,?,?,?,?,?,?,?)",
                  ("3" * 16, "8" * 24, "y", "https://ex.com/c", "2099-01-01T00:00:00+00:00", "", "", "https://ex.com/c.png"))
        c.commit()
    open(os.path.join(d, "8" * 24 + ".png"), "wb").write(b"\x89PNG\r\n\x1a\nold")
    assert feeds.cached_image("8" * 24, "2" * 16, fetch=False) is None
