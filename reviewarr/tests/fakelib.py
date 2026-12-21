"""A small fake library (as the Plex scan would produce it) for tests and the local demo."""


def _base(key, level, title, **kw):
    d = {"key": str(key), "px": str(key), "level": level, "title": title, "source": "plex", "year": kw.pop("year", ""), "imdb": kw.pop("imdb", ""),
         "tmdb": kw.pop("tmdb", ""), "tvdb": kw.pop("tvdb", ""), "rating": kw.pop("rating", None), "watched": kw.pop("watched", False), "section": kw.pop("section", "Movies"),
         "added": kw.pop("added", "2025-01-01T10:00:00+00:00"), "watched_at": kw.pop("watched_at", ""), "released": kw.pop("released", ""),
         "show_key": "", "season_key": "", "season": None, "episode": None, "show_title": "", "thumb": "/library/metadata/%s/thumb/1" % key,
         "art": "/library/metadata/%s/art/1" % key}
    d.update(kw)
    return d


def items():
    out = {}
    movies = [("101", "Dune: Part Two", 2024, "tt15239678", True, ["Science Fiction", "Adventure"]),
              ("102", "Past Lives", 2023, "tt13238346", True, ["Drama", "Romance"]),
              ("103", "Oppenheimer", 2023, "tt15398776", True, ["Drama", "History"]),
              ("104", "Civil War", 2024, "tt17279496", False, ["Action", "Thriller"]),
              ("105", "Perfect Days", 2023, "tt27503384", True, ["Drama"])]
    for i, (k, t, y, imdb, w, g) in enumerate(movies):
        out[k] = _base(k, "movie", t, year=y, imdb=imdb, watched=w, genres=g, anime=False, summary="A film about %s." % t,
                       watched_at="2025-0%d-1%dT20:00:00+00:00" % (i + 1, i) if w else "", aud={"imdb": 7.5 + i / 10, "rt": 90 - i},
                       minutes=120 + i, directors=["Someone"], added="2025-0%d-01T10:00:00+00:00" % (i + 1))
    # a show with two seasons, the first fully watched
    out["200"] = _base("200", "show", "The Bear", year=2022, imdb="tt14452776", section="TV Shows", genres=["Comedy", "Drama"],
                       anime=False, eps_total=4, eps_seen=3, summary="A chef comes home.", watched_at="2025-06-01T20:00:00+00:00")
    for s, (seen, total) in ((1, (2, 2)), (2, (1, 2))):
        sk = "20%d" % s
        out[sk] = _base(sk, "season", "Season %d" % s, section="TV Shows", show_key="200", season=s, show_title="The Bear",
                        eps_total=total, eps_seen=seen, watched=seen >= total)
        for e in (1, 2):
            ek = "2%d%d" % (s, e)
            out[ek] = _base(ek, "episode", "Episode %d" % e, section="TV Shows", show_key="200", season_key=sk, season=s, episode=e,
                            show_title="The Bear", watched=(s == 1 or e == 1), imdb="tt9%d%d0000" % (s, e))
    out["300"] = _base("300", "show", "Frieren", year=2023, imdb="tt22248376", tvdb="424536", section="Anime", genres=["Animation", "Fantasy"],
                       anime=True, eps_total=2, eps_seen=2, watched=True, watched_at="2025-05-01T20:00:00+00:00")
    out["301"] = _base("301", "season", "Season 1", section="Anime", show_key="300", season=1, show_title="Frieren", eps_total=2, eps_seen=2, watched=True)
    return out


def install(lib_module):
    from reviewarr.library import finalize
    it = items()
    finalize(it)
    lib_module.lib.update(scanned_at="2025-06-02T10:00:00+00:00", machine="abc123", items=it, keys=2)   # opaque keys (0.8.13)
    lib_module._by_ref["stamp"] = None
    return it
