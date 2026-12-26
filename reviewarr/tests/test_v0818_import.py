"""0.8.18: Library sync › Reviews, the import of ratings and reviews from IMDb, Letterboxd, Trakt or any
CSV (importer.py). Every route works on the signed-in user's own file and job only."""
import io
import time
import zipfile

import pytest

from conftest import login, new_client, post
from reviewarr import importer, library, tmdb
from reviewarr.db import get_review

ROUTES_POST = ("/api/import/read", "/api/import/preview", "/api/import/full", "/api/import/start", "/api/import/cancel", "/api/import/clear")
IMDB = "Const,Your Rating,Date Rated,Title,Title Type,Year\ntt15239678,9,2024-05-02,Dune: Part Two,movie,2024\n" \
       "tt13238346,8,2024-01-03,Past Lives,movie,2023\ntt0000001,7,2020-01-01,Nowhere,movie,1999\n"
LB_REVIEWS = ("Date,Name,Year,Letterboxd URI,Rating,Rewatch,Review,Tags,Watched Date\n"
              "2024-03-12,Past Lives,2023,https://boxd.it/a,4.5,,\"A quiet ache. Two people who <i>almost</i>&amp; never.<br />Next line\",,2024-03-12\n"
              "2024-05-02,Dune: Part Two,2024,https://boxd.it/b,3,,\"Sand, sound and fury. Big, loud and a little hollow.\",,2024-05-02\n"
              "2023-05-02,Dune: Part Two,2024,https://boxd.it/b,4,,\"Older one. Should lose.\",,2023-05-02\n")
LB_RATINGS = "Date,Name,Year,Letterboxd URI,Rating\n2024-03-12,Past Lives,2023,https://boxd.it/a,4.5\n2024-06-01,Perfect Days,2023,https://boxd.it/c,5\n"
IT = ("Film;Anno;Voto;Titolo recensione;Commento;Visto il;Note\n"
      "Past Lives;2023;4.5;A quiet ache;Two people who almost met, a long and gentle film about time;12/03/2024;cinema\n"
      "Dune: Part Two;2024;3;;Big, loud and a little hollow on a second watch, but still a spectacle;02/05/2024;tv\n"
      "Perfect Days;2023;5;Komorebi;The light through the leaves, a quiet film about a cleaner in Tokyo;;tv\n")


def _guest(client, name="guest", pw="Passw0rd!x"):
    post(client, "/api/users", {"username": name, "password": pw, "role": "user"})
    g = new_client(client)
    login(g, name, pw)
    return g


def _send(c, data, name):
    return c.post("/api/import/read", data={"file": (io.BytesIO(data if isinstance(data, bytes) else data.encode("utf-8")), name)},
                  headers={"X-CSRF-Token": c.csrf})


def _zip(files, **kw):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in files.items():
            z.writestr(n, d)
    return buf.getvalue()


def _wait(c):
    for _ in range(200):
        s = c.get("/api/import/status").json
        if s["state"] != "running":
            return s
        time.sleep(0.02)
    raise AssertionError("the import did not finish")


@pytest.fixture(autouse=True)
def _no_tmdb(monkeypatch):
    monkeypatch.setattr(tmdb, "key", lambda: "")
    importer._pending.clear()
    importer._jobs.clear()


# ---------------------------------------------------------------- who can call it
def test_import_routes_need_a_sign_in(anon):
    for p in ROUTES_POST:
        assert post(anon, p, {}).status_code == 401, p
    assert anon.get("/api/import/status").status_code == 401
    assert anon.get("/api/import/pending").status_code == 401


def test_another_user_never_sees_or_uses_my_file(client):
    assert _send(client, IMDB, "ratings.csv").json["ok"]
    g = _guest(client)
    assert post(g, "/api/import/preview", {"options": {"ratings": True}}).status_code == 404
    assert post(g, "/api/import/start", {"options": {"ratings": True}}).status_code == 404
    assert g.get("/api/import/pending").json == {"ok": False}
    assert client.get("/api/import/pending").json["name"] == "ratings.csv"
    post(g, "/api/import/cancel", {})          # cancels only the guest's own (nothing)
    assert importer.pending("owner") is not None
    assert post(client, "/api/import/start", {"options": {"ratings": True}}).json["ok"]
    _wait(client)
    assert g.get("/api/import/status").json == {"state": "idle"}
    assert get_review(library.lib["items"]["101"]["ref"], "guest") is None


# ---------------------------------------------------------------- known exports
def test_imdb_export_brings_ratings_with_their_date(client):
    j = _send(client, IMDB, "ratings.csv").json
    assert j["kind"] == "imdb" and j["counts"]["ratings"] == 3 and j["counts"]["reviews"] == 0
    p = post(client, "/api/import/preview", {"options": j["options"]}).json
    assert {r["title"]: r["status"] for r in p["rows"]} == {"Dune: Part Two": "new", "Past Lives": "new", "Nowhere": "missing"}
    assert post(client, "/api/import/start", {"options": j["options"]}).json["ok"]
    s = _wait(client)
    assert s["state"] == "done" and s["report"]["new"] == 2 and s["report"]["missing"] == 1
    assert s["report"]["not_found"] == [{"title": "Nowhere", "year": 1999}]
    rv = get_review(library.lib["items"]["101"]["ref"], "owner")
    assert rv["rating"] == 9 and rv["created"].startswith("2024-05-02") and rv["body"] == ""
    assert importer.pending("owner") is None   # the file is forgotten after the run


def test_letterboxd_zip_merges_its_files_and_cleans_the_text(client):
    raw = _zip({"reviews.csv": LB_REVIEWS, "ratings.csv": LB_RATINGS, "deleted/reviews.csv": "x", "profile.csv": "a,b\n1,2\n"})
    j = _send(client, raw, "letterboxd.zip").json
    assert j["kind"] == "letterboxd" and j["files"] == ["reviews.csv", "ratings.csv"]
    assert j["counts"]["titles"] == 3 and j["counts"]["reviews"] == 2 and j["options"]["first"]
    opts = dict(j["options"], titles=False)
    post(client, "/api/import/start", {"options": opts})
    assert _wait(client)["report"]["new"] == 3
    pl = get_review(library.lib["items"]["102"]["ref"], "owner")
    assert pl["title"] == "A quiet ache" and pl["body"] == "Two people who almost& never.\nNext line" and pl["rating"] == 9
    dune = get_review(library.lib["items"]["101"]["ref"], "owner")
    assert dune["title"] == "Sand, sound and fury" and "Older" not in dune["body"] and dune["rating"] == 6
    assert get_review(library.lib["items"]["105"]["ref"], "owner")["rating"] == 10


def test_first_sentence_can_stay_in_the_text(client):
    j = _send(client, LB_REVIEWS, "reviews.csv").json
    post(client, "/api/import/start", {"options": dict(j["options"], first=False)})
    _wait(client)
    rv = get_review(library.lib["items"]["102"]["ref"], "owner")
    assert rv["title"] == "" and rv["body"].startswith("A quiet ache. Two people")


# ---------------------------------------------------------------- any CSV
def test_any_csv_columns_are_guessed(client):
    j = _send(client, IT, "my-movies.csv").json
    assert j["kind"] == "csv"
    got = {c["name"]: (c["target"], c["sure"]) for c in j["columns"]}
    assert got["Film"] == ("title", True) and got["Anno"] == ("year", True)
    assert got["Voto"] == ("rating:5", True) and got["Titolo recensione"] == ("rtitle", True)
    assert got["Commento"] == ("body", True) and got["Visto il"] == ("watched:dmy", False) and got["Note"][0] == "ignore"
    plan = {str(c["n"]): c["target"] for c in j["columns"]}
    p = post(client, "/api/import/preview", {"plan": plan, "options": j["options"]}).json
    assert [r["rating"] for r in p["rows"]] == [9, 6, 10]
    plan[str(next(c["n"] for c in j["columns"] if c["name"] == "Voto"))] = "ignore"
    p = post(client, "/api/import/preview", {"plan": plan, "options": j["options"]}).json
    assert [r["rating"] for r in p["rows"]] == [None, None, None]


def test_guesses_from_values_and_dates():
    assert importer.parse_date("12/03/2024", "dmy") == "2024-03-12" and importer.parse_date("12/03/2024", "mdy") == "2024-12-03"
    assert importer.parse_date("2 May 2024") == "2024-05-02" and importer.parse_date("May 2, 2024") == "2024-05-02"
    assert importer.parse_date("2024-05-02T20:00:00Z") == "2024-05-02" and importer.parse_date("31/02/2024", "dmy") == ""
    assert importer.date_order(["25/03/2024"]) == ("dmy", True) and importer.date_order(["03/25/2024"]) == ("mdy", True)
    plan, sure = importer.guess(["a", "b", "c"], [["tt0111161", "85", "The Shawshank Redemption"], ["tt0068646", "92", "The Godfather"]])
    assert plan == {0: "imdb", 1: "rating:100", 2: "title"} and sure[0] and not sure[1]
    assert importer.first_sentence("Short. And the rest.") == ("Short", "And the rest.")
    assert importer.first_sentence("x" * 80 + ". rest") is None and importer.first_sentence("Only one.") is None


def test_unknown_targets_from_the_browser_are_dropped():
    assert importer.plan_of({"0": "title", "1": "eval", "x": "year", "2": ["rating:5"]}) == {0: "title"}
    assert importer.opts_of({"titles": "yes", "ratings": True}) == {"titles": False, "ratings": True, "reviews": False, "watched": False, "first": False, "review_ratings": False}


# ---------------------------------------------------------------- reviews already there
def test_keep_mine_use_the_files_or_choose(client):
    ref101, ref102 = library.lib["items"]["101"]["ref"], library.lib["items"]["102"]["ref"]
    post(client, "/api/reviews", {"ref": ref101, "key": "101", "title": "Spectacle first", "body": "Mine", "rating": 7})
    post(client, "/api/reviews", {"ref": ref102, "key": "102", "title": "Mine too", "body": "Mine", "rating": 5})
    j = _send(client, LB_REVIEWS, "reviews.csv").json
    p = post(client, "/api/import/preview", {"options": j["options"]}).json
    conf = {c["title"]: c for c in p["conflicts"]}
    assert set(conf) == {"Dune: Part Two (2024)", "Past Lives (2023)"} and p["counts"]["conflicts"] == 2
    d = conf["Dune: Part Two (2024)"]
    assert d["mine"]["title"] == "Spectacle first" and d["file"]["title"] == "Sand, sound and fury" and d["file"]["rating"] == 6
    post(client, "/api/import/start", {"options": j["options"], "policy": "each", "choices": {d["id"]: "file"}})
    r = _wait(client)["report"]
    assert r["updated"] == 1 and r["kept"] == 1
    assert get_review(ref101, "owner")["title"] == "Sand, sound and fury" and get_review(ref102, "owner")["title"] == "Mine too"


def test_a_rating_alone_keeps_my_text(client):
    ref = library.lib["items"]["101"]["ref"]
    post(client, "/api/reviews", {"ref": ref, "key": "101", "title": "T", "body": "My words", "rating": 7})
    j = _send(client, IMDB, "ratings.csv").json
    post(client, "/api/import/start", {"options": j["options"], "policy": "file"})
    _wait(client)
    rv = get_review(ref, "owner")
    assert rv["rating"] == 9 and rv["body"] == "My words" and rv["title"] == "T"


# ---------------------------------------------------------------- the file itself
def test_zip_limits(client):
    assert "too many" in _send(client, _zip({"f%d.csv" % i: "a\n1\n" for i in range(201)}), "x.zip").json["msg"]
    bomb = _zip({"reviews.csv": "Date,Name,Year,Letterboxd URI,Review\n" + "a" * (3 * 1024 * 1024)})
    assert _send(client, bomb, "x.zip").json["msg"] == "A file in the .zip is too large"
    assert _send(client, _zip({"lists/reviews.csv": LB_REVIEWS}), "x.zip").json["ok"] is False   # only top-level files
    assert _send(client, b"PK\x03\x04not a zip", "x.zip").json["msg"] == "Not a valid .zip file"


def test_a_zip_entry_larger_than_it_says_is_refused():
    raw = bytearray(_zip({"reviews.csv": LB_REVIEWS}))
    # make the central directory claim a smaller size than the real data
    i = raw.rfind(b"PK\x01\x02")
    raw[i + 24:i + 28] = (10).to_bytes(4, "little")
    with pytest.raises(importer.Refused):
        importer._zip(bytes(raw))


def test_size_and_rows_limits(client, monkeypatch):
    monkeypatch.setattr(importer, "MAX_ROWS", 2)
    assert "Too many rows" in _send(client, IMDB, "ratings.csv").json["msg"]
    monkeypatch.setattr(importer, "MAX_FILE", 10)
    assert "too large" in _send(client, IMDB, "ratings.csv").json["msg"]


def test_a_file_name_is_never_a_path(client):
    j = _send(client, IMDB, "../../etc/pa\x01ss.csv").json
    assert j["name"] == "pass.csv"


def test_ratings_tab_takes_the_letterboxd_zip(client):
    raw = _zip({"ratings.csv": LB_RATINGS, "reviews.csv": LB_REVIEWS})
    r = client.post("/api/tools/upload", data={"file": (io.BytesIO(raw), "letterboxd.zip")}, headers={"X-CSRF-Token": client.csrf})
    assert r.json["ok"] and r.json["rows"] == 2 and r.json["source"] == "Letterboxd"


# ---------------------------------------------------------------- CSV export (formula injection)
def test_csv_export_neutralises_formulas_behind_spaces_and_wide_signs(client):
    ref = library.lib["items"]["101"]["ref"]
    post(client, "/api/reviews", {"ref": ref, "key": "101", "title": "＝HYPERLINK(1)", "body": "|cmd", "rating": 7})
    text = post(client, "/api/reviews/export", {"refs": [ref], "format": "csv"}).get_data(as_text=True)
    assert "'＝HYPERLINK" in text and "'|cmd" in text
    from reviewarr.routes import _cell
    assert _cell(" =1+1") == "' =1+1" and _cell("\n=1") == "'\n=1" and _cell("plain") == "plain" and _cell(7) == 7


def test_a_title_not_in_the_library_becomes_one_of_mine(client, monkeypatch):
    from reviewarr import manual
    monkeypatch.setattr(tmdb, "key", lambda: "k")
    monkeypatch.setattr(importer, "_tmdb_id", lambda rec: ("movie", 999) if rec["title"] == "Nowhere" else None)
    monkeypatch.setattr(tmdb, "movie_info", lambda tid: {"title": "Nowhere", "year": 1999, "imdb": "tt0000001"})
    csv_ = "Title,Year,Rating,Watched\nNowhere,1999,8,2020-02-03\nNothing at all,1990,5,\n"
    j = _send(client, csv_, "mine.csv").json
    assert j["options"]["titles"]
    plan = {str(c["n"]): c["target"] for c in j["columns"]}
    assert plan == {"0": "title", "1": "year", "2": "rating:10", "3": "watched:ymd"}
    post(client, "/api/import/start", {"plan": plan, "options": dict(j["options"], watched=True)})
    r = _wait(client)["report"]
    assert r["titles"] == 1 and r["new"] == 1 and r["watched"] == 1 and r["not_found"] == [{"title": "Nothing at all", "year": 1990}]
    key = manual.key_for("owner", "movie", 999)
    rec = manual.get("owner", key)
    assert rec["watched_at"] == "2020-02-03" and get_review(rec["ref"], "owner")["rating"] == 8
    assert manual.key_for("guest", "movie", 999) == ""


def test_only_what_is_ticked_is_counted(client):
    """0.8.18: with Reviews alone, titles with a rating only or not in the library are not counted."""
    raw = _zip({"reviews.csv": LB_REVIEWS, "ratings.csv": LB_RATINGS + "2024-06-02,Somewhere Else,1990,https://boxd.it/z,4\n"})
    j = _send(client, raw, "letterboxd.zip").json
    opts = {"titles": False, "ratings": False, "reviews": True, "watched": False, "first": False}
    p = post(client, "/api/import/preview", {"options": opts}).json
    assert p["counts"]["new"] == 2 and p["counts"]["add"] == 0 and p["counts"]["missing"] == 0 and p["counts"]["skip"] == 2
    assert {r["title"] for r in p["rows"]} == {"Past Lives", "Dune: Part Two"}
    p = post(client, "/api/import/preview", {"options": dict(opts, ratings=True)}).json
    assert p["counts"]["new"] == 3 and p["counts"]["missing"] == 1
    post(client, "/api/import/start", {"options": opts})
    r = _wait(client)["report"]
    assert r["new"] == 2 and r["missing"] == 0 and r["titles"] == 0
    assert get_review(library.lib["items"]["105"]["ref"], "owner") is None   # rating only: not asked for


def test_read_all_gives_the_whole_texts_of_my_own_conflict_only(client):
    ref = library.lib["items"]["102"]["ref"]
    post(client, "/api/reviews", {"ref": ref, "key": "102", "title": "Mine", "body": "word " * 200, "rating": 5})
    j = _send(client, LB_REVIEWS, "reviews.csv").json
    p = post(client, "/api/import/preview", {"options": j["options"]}).json
    cf = p["conflicts"][0]
    assert cf["mine"]["more"] is True and cf["file"]["more"] is False and cf["mine"]["body"].endswith("…")
    f = post(client, "/api/import/full", {"options": j["options"], "id": cf["id"]}).json
    assert f["mine"] == ("word " * 200).strip() and f["file"].startswith("Two people")
    assert post(client, "/api/import/full", {"options": j["options"], "id": "r999"}).status_code == 404
    g = _guest(client)
    assert post(g, "/api/import/full", {"options": j["options"], "id": cf["id"]}).status_code == 404


def test_a_rating_of_a_file_becomes_a_whole_number():
    """0.9.7: ratings are 1 to 10 without halves, as in the app."""
    from reviewarr.importer import _rating
    assert [_rating(v, 100) for v in ("75", "74", "100", "4")] == [8, 7, 10, None]
    assert [_rating(v, 5) for v in ("4.5", "0.5", "3.25")] == [9, 1, 7]
    assert [_rating(v, 10) for v in ("7.5", "7.4", "0", "11")] == [8, 7, None, None]
