"""0.9.5: the Episodes ring of Stats has the episodes of the year before to stand against."""
from datetime import datetime

from reviewarr import stats


def _play(ep, day, kind="show"):
    return {"top": "s1" if kind == "show" else ep, "ep": ep, "dt": datetime.fromisoformat(day + "T20:00:00+00:00"), "kind": kind,
            "secs": 1800, "label": ep, "stopped": 0}


def test_episodes_of_the_year_before(client, monkeypatch):
    plays = [_play("e1", "2024-03-01"), _play("e1", "2024-03-02"), _play("e2", "2024-05-01"), _play("m1", "2024-06-01", "movie"),
             _play("e3", "2025-01-01"), _play("e4", "2023-01-01")]
    monkeypatch.setattr(stats, "collect_plays", lambda uid="": (plays, "test"))
    monkeypatch.setattr("reviewarr.diary.own_plays", lambda p, *a: p)
    assert client.get("/api/stats?period=2025").json["kpis"]["prev"]["episodes"] == 2   # e1 twice is one episode, a movie is none
    assert client.get("/api/stats?period=all").json["kpis"]["prev"] is None
    assert client.get("/api/stats?period=2025").json["kpis"]["same"] is None   # a year that is over: only the whole one
