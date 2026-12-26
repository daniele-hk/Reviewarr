"""0.9.7: Spotlight never waits again for a source that is down, and names the same anime season as Discover."""
import datetime
import threading

import pytest

from reviewarr import discover, mal, news


@pytest.fixture(autouse=True)
def clean():
    news._lists.clear()
    yield
    news._lists.clear()


def _settle():
    for t in threading.enumerate():
        if t.name == "spotlight":
            t.join(5)


def _age(name):
    at, val, keep = news._lists[name]
    news._lists[name] = (at - keep - 1, val, keep)


def test_a_source_that_is_down_is_asked_once():
    asked = []

    def down():
        asked.append(1)
        raise OSError("timed out")
    assert news._cached("x", down)["error"] and news._cached("x", down)["error"]
    assert len(asked) == 1


def test_an_old_list_shows_at_once_and_is_renewed_behind():
    gate = threading.Event()
    news._cached("x", lambda: {"items": [1], "error": ""})
    _age("x")

    def slow():
        gate.wait(5)
        return {"items": [2], "error": ""}
    assert news._cached("x", slow)["items"] == [1]   # not kept waiting
    gate.set()
    _settle()
    assert news._cached("x", slow)["items"] == [2]


def test_a_failure_keeps_the_last_good_list():
    def down():
        raise OSError("timed out")
    news._cached("x", lambda: {"items": [1], "error": ""})
    _age("x")
    news._cached("x", down)
    _settle()
    assert news._cached("x", down) == {"items": [1], "error": ""}


def test_after_an_error_the_list_comes_back_by_itself():
    def down():
        raise OSError("timed out")
    news._cached("x", down)
    _age("x")
    assert news._cached("x", lambda: {"items": [3], "error": ""})["error"]
    _settle()
    assert news._cached("x", down)["items"] == [3]


def test_the_anime_season_changes_by_itself_and_is_the_one_of_discover(monkeypatch):
    asked = []

    def api(path, **kw):
        asked.append(path)
        return {"data": []}
    monkeypatch.setattr(mal, "source", lambda: "api")
    monkeypatch.setattr(mal, "_api", api)
    real = discover.season_of
    for day, name in ((datetime.date(2026, 12, 31), "Fall 2026"), (datetime.date(2027, 1, 1), "Winter 2027")):
        monkeypatch.setattr(discover, "season_of", lambda d=None, day=day: real(d or day))
        assert news.anime_season()["season"] == name
    assert asked == ["/anime/season/2026/fall", "/anime/season/2027/winter"]
