"""0.8.4: artwork from a local folder: tolerant names, seasons and episodes, local first or in the order,
only plain images inside the folder, admin-only routes."""
import os

import pytest

from conftest import login, new_client, post
from reviewarr import images, localart

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


@pytest.fixture()
def art(tmp_path, monkeypatch):
    root = tmp_path / "artwork"
    root.mkdir()
    monkeypatch.setattr(localart, "ROOT", str(root))
    localart._idx.update(built=False, map={}, sig="")
    images._src["at"] = 0
    yield root
    localart._idx.update(built=False, map={}, sig="")
    images._src["at"] = 0


def _put(root, rel, data=JPEG):
    p = root.joinpath(*rel.split("/"))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _guest(client, name="guestart", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


def test_names_are_read_tolerantly():
    assert localart.parse_folder("Dune (2021) {tmdb-438631}") == {"imdb": "", "tmdb": "438631", "tvdb": "", "year": 2021, "title": "dune"}
    assert localart.parse_folder("Shōgun (2024) [tt2788316]")["imdb"] == "tt2788316"
    assert localart.parse_folder("Shōgun (2024) [tt2788316]")["title"] == "shogun"
    assert localart.parse_folder("[tvdbid-424536]")["tvdb"] == "424536"
    assert localart.norm("Spider-Man: No Way Home") == "spider man no way home"
    assert localart.norm("Fast & Furious") == "fast and furious"
    assert localart.file_kind("poster") == ("poster", None, None) and localart.file_kind("FanArt") == ("backdrop", None, None)
    assert localart.file_kind("Season 01") == ("season", 1, None) and localart.file_kind("season01-poster") == ("season", 1, None)
    assert localart.file_kind("Specials") == ("season", 0, None) and localart.file_kind("Season00") == ("season", 0, None)
    assert localart.file_kind("S01E03") == ("episode", 1, 3) and localart.file_kind("s1e3") == ("episode", 1, 3)
    assert localart.file_kind("notes") is None


def test_folders_match_titles_seasons_and_episodes(client, art):
    _put(art, "Dune Part Two (2024)/poster.jpg")
    _put(art, "Dune Part Two (2024)/background.png", PNG)
    _put(art, "Dune Part Two (2024)/notes.jpg")                 # a name it does not know
    _put(art, "Dune Part Two (2024)/readme.txt", b"hello")       # not an image: ignored
    _put(art, "The Bear [tt14452776]/Season01.jpg")
    _put(art, "The Bear [tt14452776]/S01E02.jpg")
    _put(art, "The Bear [tt14452776]/Season 5.jpg")              # no such season
    _put(art, "frieren/poster.webp", b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"0" * 40)
    _put(art, "Nothing Like This (1999)/poster.jpg")
    _put(art, "Past Lives/S01E01.jpg")                            # a movie has no episodes
    st = localart.rescan()
    m = localart._idx["map"]
    assert m[("101", "poster")].endswith("poster.jpg") and m[("101", "backdrop")].endswith("background.png")
    assert ("201", "poster") in m and ("212", "still") in m and ("300", "poster") in m
    why = {u["name"]: u["why"] for u in st["unmatched"]}
    assert why["Dune Part Two (2024)/notes.jpg"] == "file name not recognised"
    assert why["The Bear [tt14452776]/Season 5.jpg"] == "the show has no season 5"
    assert why["Nothing Like This (1999)"] == "no title with this name and year"
    assert why["Past Lives/S01E01.jpg"] == "a movie has no seasons or episodes"
    assert not any("readme" in n for n in why)
    assert st["matched"] == 3 and st["images"] == 5
    # an episode's poster is its season's; a season shows its show's backdrop when it has none
    assert localart._source({"key": "211", "level": "episode", "season_key": "201", "show_key": "200"}, "poster").endswith("Season01.jpg")


def test_two_titles_with_one_name_need_the_year(client, art):
    from reviewarr.library import lib
    lib["items"]["109"] = dict(lib["items"]["102"], key="109", year=1990, imdb="tt0000109")
    try:
        _put(art, "Past Lives/poster.jpg")
        _put(art, "Past Lives (1990)/poster.jpg")
        st = localart.rescan()
        assert {u["name"]: u["why"] for u in st["unmatched"]}["Past Lives"] == "2 titles: add the year or the id"
        assert ("109", "poster") in localart._idx["map"] and ("102", "poster") not in localart._idx["map"]
    finally:
        lib["items"].pop("109", None)


def test_the_image_is_served_and_wins_by_default(client, art, tmp_path, monkeypatch):
    _put(art, "Dune Part Two (2024)/poster.jpg", JPEG + b"local")
    plex_file = tmp_path / "plex.jpg"
    plex_file.write_bytes(JPEG + b"plex")
    monkeypatch.setitem(images._DIRECT, "plex", lambda item, kind: str(plex_file))
    localart.rescan()
    r = client.get("/api/img/101/poster")
    assert r.status_code == 200 and r.data.endswith(b"local")
    # the toggle off: the order decides (Plex first here)
    assert post(client, "/api/settings/images", {"sources": ["plex", "local"]}).json["ok"]
    assert post(client, "/api/settings/images", {"local_first": False}).json["local_first"] is False
    images._src["at"] = 0
    assert client.get("/api/img/101/poster").data.endswith(b"plex")
    assert post(client, "/api/settings/images", {"sources": ["local", "plex"]}).json["ok"]
    images._src["at"] = 0
    assert client.get("/api/img/101/poster").data.endswith(b"local")
    # unticked: never used, even with "always first" on
    assert post(client, "/api/settings/images", {"local_first": True}).json["ok"]
    assert post(client, "/api/settings/images", {"sources": ["plex"]}).json["ok"]
    images._src["at"] = 0
    assert "local" not in images.sources()
    assert client.get("/api/img/101/poster").data.endswith(b"plex")


def test_on_by_default_in_settings(client, art):
    _put(art, "Frieren (2023)/poster.jpg")
    s = client.get("/api/settings").json["images"]
    assert s["sources"][0] == "local" and s["local_first"] is True
    assert s["localart"]["images"] == 1 and "1 found" in s["available"]["local"]


def test_only_plain_images_inside_the_folder(client, art, tmp_path, monkeypatch):
    _put(art, "Dune Part Two (2024)/poster.jpg", b"<svg onload=alert(1)>" + b"0" * 40)   # not an image by its bytes
    localart.rescan()
    assert client.get("/api/img/101/poster").status_code == 404
    # a file outside the folder put in the map by hand is refused
    outside = tmp_path / "secret.jpg"
    outside.write_bytes(JPEG)
    localart._idx["map"][("102", "poster")] = str(outside)
    assert localart.get({"key": "102", "level": "movie"}, "poster") is None
    localart._idx["map"][("102", "poster")] = str(art / ".." / "secret.jpg")
    assert localart.get({"key": "102", "level": "movie"}, "poster") is None
    # too large
    monkeypatch.setattr(localart, "MAX_BYTES", 32)
    _put(art, "Oppenheimer (2023)/poster.jpg")
    st = localart.rescan()
    assert {u["name"]: u["why"] for u in st["unmatched"]}["Oppenheimer (2023)/poster.jpg"].startswith("larger than")


def test_large_files_are_used_and_listed(client, art, monkeypatch):
    monkeypatch.setattr(localart, "LARGE_BYTES", 100)
    _put(art, "Civil War (2024)/poster.jpg", JPEG + b"0" * 2000)
    _put(art, "Past Lives (2023)/poster.jpg")
    st = localart.rescan()
    assert ("104", "poster") in localart._idx["map"]                       # still used
    assert [x["name"] for x in st["large"]] == ["Civil War (2024)/poster.jpg"]
    assert client.get("/api/settings/localart").json["large"][0]["mb"] == 0.0


def test_symlinked_folders_are_skipped(client, art, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    _put(elsewhere, "poster.jpg")
    try:
        os.symlink(str(elsewhere), str(art / "Past Lives (2023)"), target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not allowed here")
    localart.rescan()
    assert ("102", "poster") not in localart._idx["map"]


def test_a_change_in_the_folder_gives_new_image_addresses(client, art):
    localart.rescan()
    before = images.epoch()
    _put(art, "Civil War (2024)/poster.jpg")
    localart.rescan()
    images._ep["at"] = 0
    assert images.epoch() == before + 1
    localart.rescan()                       # nothing changed: same addresses
    images._ep["at"] = 0
    assert images.epoch() == before + 1


def test_cleanup_keeps_the_local_copies(client, art):
    from reviewarr import cleanup
    _put(art, "Civil War (2024)/poster.jpg")
    localart.rescan()
    f = localart.get({"key": "104", "level": "movie"}, "poster")
    assert f and os.path.basename(f) in cleanup._img_used()[0]["poster"]


def test_local_artwork_routes_are_for_the_admin(client, art):
    assert client.get("/api/settings/localart").json["ok"]
    assert post(client, "/api/settings/localart/rescan").json["ok"]
    nobody = new_client(client)
    assert nobody.get("/api/settings/localart").status_code == 401
    assert post(nobody, "/api/settings/localart/rescan").status_code == 401
    g = _guest(client)
    assert g.get("/api/settings/localart").status_code == 403
    assert post(g, "/api/settings/localart/rescan").status_code == 403
    assert post(g, "/api/settings/images", {"local_first": False}).status_code == 403
    assert client.post("/api/settings/localart/rescan", json={}).status_code in (400, 403)   # no CSRF token


def test_rescan_is_rate_limited(client, art):
    codes = [post(client, "/api/settings/localart/rescan").status_code for _ in range(7)]
    assert codes[:6] == [200] * 6 and codes[6] == 429
