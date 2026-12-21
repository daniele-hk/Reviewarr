from reviewarr import colls, extras, feeds, library


def test_headlines_about_sport_or_shopping_are_left_out():
    assert not feeds.on_topic("Women's Football: Chelsea Beat Arsenal in the Final")
    assert not feeds.on_topic("The 25 Best Tech Gifts for Movie Lovers: Gift Guide 2026")
    assert not feeds.on_topic("How to Watch the Troy Trojans vs. South Alabama Jaguars Game Live Online")
    assert feeds.on_topic("Box Office: 'Ebenezer' Opens to $19 Million")
    assert feeds.on_topic("NFL Star Joins the Cast of Netflix's New Series")   # clearly about a title


def test_a_long_series_is_in_progress_until_every_episode_is_seen(client, monkeypatch):
    items = {"sh": {"key": "sh", "level": "show", "title": "Naruto"}}
    for s in (1, 2):
        items["s%d" % s] = {"key": "s%d" % s, "level": "season", "show_key": "sh", "season": s, "eps_total": 2, "eps_seen": 2 if s == 1 else 0}
        for e in (1, 2):
            items["e%d%d" % (s, e)] = {"key": "e%d%d" % (s, e), "level": "episode", "show_key": "sh", "season": s, "episode": e,
                                       "released": "%d-0%d-01" % (2002 + s * 2, e), "watched": s == 1}
    monkeypatch.setattr(library, "lib", {"items": items})
    parts = [{"title": "Naruto", "kind": "TV", "mal": 20, "date": "2002-10-03", "episodes": 220, "status": "watched"}]
    colls._series_bands(parts, {20: [items["s1"], items["s2"]]})
    assert parts[0]["status"] == "progress" and parts[0]["seen"] == "2 of 4 watched"


def test_anime_and_tv_details(monkeypatch):
    monkeypatch.setattr("reviewarr.mal.mal_of", lambda i: 20)
    monkeypatch.setattr("reviewarr.mal.cached", lambda m: {"studios": ["Pierrot"], "source": "manga", "start": "2002-10-03", "end": "2007-02-08",
                                                         "season": "Fall 2002", "episodes": 220, "minutes": 23, "type": "TV", "rank": 650,
                                                         "popularity": 9, "members": 2900000, "age": "PG-13", "status": "finished_airing"})
    d = dict(extras._anime_details({"key": "x"}))
    assert d["Studio"] == "Pierrot" and d["Source"] == "Manga" and d["Aired"] == "Oct 2002 – Feb 2007" and d["Episode length"] == "23 min"
    assert "Members" not in d and "Episodes" not in d and d["MAL ranking"] == "#650 by score · #9 by popularity"
    monkeypatch.setattr(extras.tmdb, "tv_info", lambda t: {"created": ["Vince Gilligan"], "networks": ["AMC"], "seasons": 5, "episodes": 62,
                                                          "status": "Ended", "first": "2008-01-20", "last": "2013-09-29"})
    t = dict(extras._tv_details({"tmdb": "1396"}))
    assert t["Created by"] == "Vince Gilligan" and t["Seasons"] == "5 · 62 episodes" and t["Aired"] == "Jan 2008 – Sep 2013"


def test_a_tv_show_has_a_timeline_of_its_seasons(client, monkeypatch):
    from reviewarr import colls, library
    items = {"sh": {"key": "sh", "level": "show", "title": "Severance", "tmdb": "95396", "tvdb": "371980", "anime": False, "genres": ["Drama"]},
             "s1": {"key": "s1", "level": "season", "show_key": "sh", "season": 1, "eps_total": 9, "eps_seen": 9, "watched": True, "ref": "r1", "title": "Season 1"},
             "e1": {"key": "e1", "level": "episode", "show_key": "sh", "season": 1, "episode": 9, "released": "2022-04-08", "watched": True}}
    monkeypatch.setattr(library, "lib", {"items": items})
    monkeypatch.setattr(colls.tmdb, "tv_info", lambda t: {"name": "Severance", "status": "Returning Series", "runtime": 50, "networks": ["Apple TV+"],
        "seasons_list": [{"n": 1, "name": "Season 1", "date": "2022-02-18", "episodes": 9}, {"n": 2, "name": "Season 2", "date": "2025-01-17", "episodes": 10},
                         {"n": 3, "name": "Season 3", "date": "", "episodes": 0}], "next": None})
    monkeypatch.setattr("reviewarr.library.img_url", lambda i, kind="poster": "")
    p = colls.show_timeline_page("sh", "")
    assert [x["season"] for x in p["parts"]] == [1, 2, 3] and p["parts"][0]["key"] == "s1" and p["parts"][2]["status_mal"] == "not_yet_aired"
    assert p["place"]["s"] == 1 and p["place"]["e"] == 9 and colls.of_item(items["sh"]) == ("Timeline", "ssh", 1)


def test_shopping_and_gear_are_never_headlines():
    assert not feeds.on_topic("Sponsored: Get the PlayStation 5 Pro Bundle Before Christmas")
    assert not feeds.on_topic("The PS5 Is $100 Off Right Now")
    assert not feeds.on_topic("Netflix's Best Shows Are on Sale in This Streaming Bundle")
    assert feeds.on_topic("'The Last of Us' Season 3 Casting Adds Two Stars From the Video Game")
