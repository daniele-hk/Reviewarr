"""Answers of other services, made safe to read (0.9.9): a field of the wrong type counts as missing, an empty place in a
list goes, a person or a genre without a name too. The code that reads them already copes with what is missing, so one odd
field no longer costs the whole page. Used where the answers enter: tmdb.tmdb_get, arr._get."""

_NUM = (int, float)
TMDB = dict.fromkeys(("name", "title", "original_name", "original_title", "overview", "release_date", "first_air_date", "air_date", "poster_path",
                      "backdrop_path", "profile_path", "still_path", "logo_path", "character", "job", "department", "known_for_department", "iso_639_1",
                      "iso_3166_1", "site", "type", "key", "imdb_id", "biography", "birthday", "deathday", "place_of_birth", "original_language",
                      "media_type", "status", "certification", "provider_name", "english_name", "link", "tagline", "homepage"), str)
TMDB.update(dict.fromkeys(("runtime", "vote_count", "vote_average", "episode_count", "season_number", "episode_number", "popularity", "order",
                           "total_pages", "total_results", "budget", "revenue", "total_episode_count", "number_of_episodes", "number_of_seasons"), _NUM))
TMDB.update(dict.fromkeys(("cast", "crew", "genres", "genre_ids", "parts", "seasons", "episodes", "roles", "jobs", "production_companies",
                           "production_countries", "spoken_languages", "networks", "created_by", "known_for", "origin_country", "episode_run_time",
                           "movie_results", "tv_results", "person_results", "flatrate", "also_known_as"), list))
TMDB.update(dict.fromkeys(("credits", "aggregate_credits", "combined_credits", "external_ids", "videos", "content_ratings", "belongs_to_collection",
                           "next_episode_to_air", "last_episode_to_air"), dict))
TMDB.update({"results": (list, dict), "release_dates": (list, dict), "keywords": (list, dict), "type": (str, int), "id": (int, str)})   # a release date has a number for its type

ARR = dict.fromkeys(("title", "sortTitle", "overview", "inCinemas", "digitalRelease", "physicalRelease", "airDate", "airDateUtc", "imdbId", "titleSlug",
                     "path", "status", "added", "name", "version", "instanceName", "coverType", "remoteUrl", "url", "youTubeTrailerId", "rootFolderPath",
                     "timeleft", "seriesType", "certification", "network", "airTime"), str)
ARR.update(dict.fromkeys(("year", "tmdbId", "tvdbId", "sizeOnDisk", "size", "sizeleft", "seasonNumber", "episodeNumber", "runtime", "movieId", "seriesId",
                          "freeSpace", "qualityProfileId", "episodeFileCount", "episodeCount", "totalEpisodeCount", "percentOfEpisodes"), _NUM))
ARR.update(dict.fromkeys(("images", "genres", "seasons", "records", "tags"), list))
ARR.update(dict.fromkeys(("ratings", "statistics", "series", "movie", "imdb"), dict))

_NAMED = {"cast", "crew", "genres", "production_companies"}    # lists of things that are nothing without a name
_ROWS = _NAMED | {"results", "parts", "seasons", "episodes", "roles", "jobs", "images", "records", "production_countries", "spoken_languages",
                  "networks", "created_by", "known_for", "movie_results", "tv_results", "person_results", "flatrate"}


def _fits(x, want):
    return x is None or (isinstance(x, want) and not isinstance(x, bool))


def tidy(v, kinds, _of=""):
    if isinstance(v, dict):
        return {k: tidy(x, kinds, k) for k, x in v.items() if k not in kinds or _fits(x, kinds[k])}
    if isinstance(v, list):
        out = [tidy(x, kinds) for x in v if x is not None]
        if _of in _ROWS and not (_of == "genres" and kinds is ARR):   # Radarr's genres are plain words
            out = [x for x in out if isinstance(x, dict) and (_of not in _NAMED or x.get("name") or x.get("title"))]
        return out
    return v
