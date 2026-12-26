import json
import urllib.parse

from conftest import by_id, post
from reviewarr import library, plex, secretbox, settings

T = 1740787200   # 2025-03-01 00:00 UTC, as Plex sends times (epoch seconds)


def tags(*names):
    return [{"tag": n} for n in names]


MOVIE = {"ratingKey": "1", "title": "Arrival", "year": 2016, "Guid": [{"id": "imdb://tt2543164"}, {"id": "tmdb://329865"}],
         "userRating": 9.0, "viewCount": 1, "addedAt": T, "lastViewedAt": T, "originallyAvailableAt": "2025-03-01",
         "thumb": "/t/1", "art": "/a/1", "summary": "Aliens.", "audienceRating": 7.9, "audienceRatingImage": "imdb://image.rating",
         "rating": 9.4, "ratingImage": "rottentomatoes://image.rating.ripe", "Genre": tags("Drama", "Sci-Fi"),
         "Country": tags("USA"), "Director": tags("Denis Villeneuve"), "duration": 6960000}
SHOW = {"ratingKey": "2", "title": "Pluto", "year": 2023, "Guid": [{"id": "imdb://tt1"}], "leafCount": 8, "viewedLeafCount": 8,
        "addedAt": T, "lastViewedAt": T, "thumb": "/t/2", "art": "/a/2", "summary": "Robots.", "Genre": tags("Animation"),
        "Country": tags("Japan"), "childCount": 1}
SEASON = {"ratingKey": "3", "title": "Season 1", "index": 1, "parentRatingKey": "2", "parentTitle": "Pluto", "leafCount": 8,
          "viewedLeafCount": 8, "addedAt": T, "lastViewedAt": T, "thumb": "/t/3", "art": "", "summary": ""}
DATA = {"1": {"movie": [MOVIE]}, "2": {"show": [SHOW], "season": [SEASON]}, "3": {}}
NUM = {v: k for k, v in plex.TYPES.items()}


class Answer:
    def __init__(self, body, ctype="application/json"):
        self.body, self.headers = body, {"Content-Type": ctype}

    def read(self, n=-1):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_plex(monkeypatch, calls=None):
    """A Plex server answering in JSON, at the HTTP level: the client's addresses, headers and parsing are tested."""
    s = settings.load_settings()
    s["integrations"].update(plex_url="http://192.168.1.5:32400")
    settings.save_settings(s)
    secretbox.set_secret("plex_token", "SECRETTOKEN123")
    from reviewarr.util import forget_origins
    forget_origins()   # as Settings does when an address is saved: not the ones read by another test a moment ago

    def answer(req, timeout, **kw):
        u = urllib.parse.urlsplit(req.full_url)
        q = dict(urllib.parse.parse_qsl(u.query))
        if calls is not None:
            calls.append((req.get_method(), req.full_url, dict(req.header_items())))
        if u.path == "/":
            mc = {"friendlyName": "Home", "version": "1.41", "machineIdentifier": "m1", "myPlexUsername": "me"}
        elif u.path == "/library/sections":
            mc = {"Directory": [{"key": "1", "type": "movie", "title": "Movies"}, {"key": "2", "type": "show", "title": "TV"},
                                {"key": "3", "type": "artist", "title": "Music"}]}
        elif u.path.startswith("/library/sections/"):
            rows = DATA[u.path.split("/")[3]].get(NUM[int(q["type"])], [])
            start, size = int(q["X-Plex-Container-Start"]), int(q["X-Plex-Container-Size"])
            mc = {"totalSize": len(rows), "size": len(rows[start:start + size]), "Metadata": rows[start:start + size]}
        elif u.path.startswith("/library/metadata/"):
            mc = {"Metadata": [dict(m, type=t) for d in DATA.values() for t, ms in d.items() for m in ms
                               if m["ratingKey"] == u.path.rsplit("/", 1)[1]]}
        elif u.path == "/:/rate":
            return Answer(b"")
        else:
            raise AssertionError(req.full_url)
        return Answer(json.dumps({"MediaContainer": mc}).encode())
    monkeypatch.setattr(plex, "_urlopen", answer)


def test_scan_reads_plex(client, monkeypatch):
    fake_plex(monkeypatch)
    library.lib["items"] = {}
    library.scan(include_episodes=False, trigger="manual")
    assert library.scan_state["status"] == "done", library.scan_state
    items = library.lib["items"]
    a = by_id("px", "1")
    assert a["key"] == "mv-tt2543164" and by_id("px", "2")["key"] == "tv-tt1" and by_id("px", "3")["key"] == "tv-tt1~s1"
    assert a["label"] == "Arrival (2016)" and a["ref"] == "tt2543164" and a["aud"] == {"imdb": 7.9, "rt": 94}
    assert a["minutes"] == 116 and a["directors"] == ["Denis Villeneuve"] and a["thumb"] == "/t/1"
    assert items["tv-tt1"]["anime"] is True and items["tv-tt1~s1"]["label"] == "Pluto · Season 1" and items["tv-tt1~s1"]["ref"] == "tt1:s1"
    assert library.lib["machine"] == "m1"
    assert not library.stale()


def test_scan_error_is_clean(client, monkeypatch):
    fake_plex(monkeypatch)

    def boom(req, timeout, **kw):
        raise ConnectionError("http://10.0.0.1:32400/?X-Plex-Token=SECRETTOKEN123 refused")
    monkeypatch.setattr(plex, "_urlopen", boom)
    library.scan()
    assert library.scan_state["status"] == "error"
    assert "SECRETTOKEN123" not in library.scan_state["msg"]
