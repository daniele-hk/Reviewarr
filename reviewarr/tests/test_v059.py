from reviewarr import arr, library


def test_previous_and_next_season_and_episode(monkeypatch):
    items = {"s%d" % n: {"key": "s%d" % n, "level": "season", "show_key": "sh", "season": n} for n in (0, 1, 2, 3)}
    for s in (1, 2):
        for e in (1, 2):
            items["e%d%d" % (s, e)] = {"key": "e%d%d" % (s, e), "level": "episode", "show_key": "sh", "season": s, "episode": e, "title": "Ep"}
    monkeypatch.setattr(library, "lib", {"items": items})
    s = library.siblings(items["s1"])
    assert s["prev"] is None and s["next"]["key"] == "s2"
    assert library.siblings(items["s3"])["next"]["key"] == "s0"            # specials last
    e = library.siblings(items["e12"])
    assert e["prev"]["key"] == "e11" and e["next"]["key"] == "e21" and e["next"]["label"].startswith("S02E01")
    assert library.siblings({"level": "movie"}) is None


def test_movies_in_radarr_are_found_by_title_and_numbers(monkeypatch):
    movies = [(["Demon Slayer: Kimetsu no Yaiba Infinity Castle Part 2", "Gekijouban Kimetsu no Yaiba Mugen Jou-hen Dai Ni Shou"], 0, 222, True, ""),
              (["Demon Slayer: Kimetsu no Yaiba Infinity Castle", "Infinity Castle Part 1"], 2025, 111, True, "tt0000111")]
    monkeypatch.setattr(arr, "radarr_movies", lambda: movies)
    monkeypatch.setattr("reviewarr.tmdb.movie_search", lambda t, y=None: [])
    assert arr.radarr_find(["Demon Slayer: Kimetsu no Yaiba - Infinity Castle Part 2"]) == (222, True)
    assert arr.radarr_find(["Demon Slayer: Kimetsu no Yaiba - Infinity Castle Part 3"]) is None   # Part 3 is not Part 2
    assert arr.radarr_find(["Something else"], imdb="tt0000111") == (111, True)
    monkeypatch.setattr("reviewarr.tmdb.movie_search", lambda t, y=None: [(333, "Demon Slayer: Infinity Castle Part 3", 2027)])
    movies.append((["Kimetsu no Yaiba: Mugen Jou-hen 3"], 2027, 333, False, ""))
    assert arr.radarr_find(["Demon Slayer: Infinity Castle Part 3"]) == (333, False)
