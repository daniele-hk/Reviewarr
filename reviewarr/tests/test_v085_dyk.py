"""0.8.5 Did you know, a stricter filter: a strong curious word or two common ones, no lists of credits, no critics,
no release logistics or TV ratings, no Reception section; good curiosities still pass."""
import io
import json

from reviewarr import extras

PRODUCERS = ("Lawrence, Alex Saks, Marc Provissiero, Naomi Odenkirk, and Justine Polsky serve as producers while Stupnitsky "
             "co-wrote the screenplay with John Phillips.")


def _trivia(monkeypatch, text):
    body = json.dumps({"query": {"pages": [{"extract": text}]}}).encode()
    monkeypatch.setattr(extras, "urlopen", lambda req, timeout=15: io.BytesIO(body))
    monkeypatch.setattr(extras.tmdb, "_meta_get", lambda k, a: None)
    monkeypatch.setattr(extras.tmdb, "_meta_put", lambda k, v: None)
    return extras.trivia("No Hard Feelings", "tt15671028")


def test_a_list_of_producers_is_not_a_curiosity(monkeypatch):
    # No Hard Feelings (2023): it passed only because of "wrote the"
    assert _trivia(monkeypatch, "== Production ==\n" + PRODUCERS + "\n") == []


def test_one_common_word_is_not_enough_two_are(monkeypatch):
    text = ("== Production ==\nThe film was first screened for a small group of friends of the director in Los Angeles.\n"
            "It was the first time the actress had worked with a director, and the only comedy she ever made there.\n"
            "The director never expected the actress to agree, and it was the first comedy she ever read for him.\n")
    s = _trivia(monkeypatch, text)
    assert s == ["The director never expected the actress to agree, and it was the first comedy she ever read for him."]


def test_critics_release_dates_and_ratings_are_left_out(monkeypatch):
    text = ("== Release ==\nThe film was originally scheduled for release in June 2023 but was pushed back by two weeks.\n"
            "The pilot was originally watched by 3.2 million viewers according to Nielsen, a record for the network.\n"
            "== Reception ==\nCritics praised the performance, and many originally doubted that the comedy would work at all.\n"
            "== Casting ==\nThe lead actress improvised most of the beach scene, which was shot in a single night in 2022.\n")
    s = _trivia(monkeypatch, text)
    assert s == ["The lead actress improvised most of the beach scene, which was shot in a single night in 2022."]


def test_good_curiosities_still_pass(monkeypatch):
    text = ("== Production ==\nThe director originally wanted a different actor, who turned down the role two weeks before filming began in 2019.\n"
            "== Filming ==\nThe lead performed her own stunts in the car chase and was slightly injured during the second take.\n")
    s = _trivia(monkeypatch, text)
    assert len(s) == 2 and s[0].startswith("The director originally") and "stunts" in s[1]


def test_the_cache_is_new_so_old_facts_are_filtered_again(monkeypatch):
    keys = []
    monkeypatch.setattr(extras.tmdb, "_meta_get", lambda k, a: keys.append(k))
    monkeypatch.setattr(extras, "urlopen", lambda req, timeout=15: io.BytesIO(b'{"query": {"pages": []}}'))
    monkeypatch.setattr(extras.tmdb, "_meta_put", lambda k, v: None)
    extras.trivia("No Hard Feelings", "tt15671028")
    assert keys == ["wp4:tt15671028"]
