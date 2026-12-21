"""0.8.13 Your Silo ratings in Reviewarr: the review editor's suggestion, always with the signed-in
user's own Silo key. 0.8.14: the Tools tab went (Ratings sync compares Silo with the user's file: test_v0814.py)."""
from conftest import new_client
from reviewarr import silo


def test_anonymous_is_refused(client):
    anon = new_client(client)
    assert anon.get("/api/me/silo-rating?key=101").status_code == 401


def test_the_client_reads_every_page(monkeypatch):
    monkeypatch.setattr(type(silo.SERVER), "url", lambda self: "http://silo:8080")
    pages = [{"items": [{"item_id": "mv_a", "rating": 8, "rated_at": "2026-12-01T10:00:00Z"}, {"item_id": "mv_b", "rating": 11}],
              "page": {"has_more": True, "next_cursor": "n"}}, {"items": [{"item_id": "mv_c", "rating": 3}], "page": {"has_more": False}}]
    sent = []
    monkeypatch.setattr(silo.SERVER, "request", lambda path, params=None, **kw: sent.append(path) or pages[len(sent) - 1])
    got = silo.SERVER.ratings("sa_key00000001", "prof1")
    assert [(c, r) for c, r, _ in got] == [("mv_a", 8), ("mv_c", 3)] and sent == ["/ratings", "/ratings"]
