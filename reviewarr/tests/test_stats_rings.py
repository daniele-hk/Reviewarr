"""The rings of the first Stats row: every accent has its neighbour colour for the second lap, in the page and in the server's list."""
import os
import re

from conftest import ROOT
from reviewarr import routes_me

STATIC = os.path.join(ROOT, "src", "static")


def _read(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


def _names(js, const):
    block = re.search(r"const %s = \{(.*?)\};" % const, js, re.S).group(1)
    return dict(re.findall(r'(\w+): "(#[0-9a-f]{6})"', block))


def test_every_accent_has_a_neighbour_colour():
    js = _read("theme.js")
    accents, after = _names(js, "ACCENTS"), _names(js, "ACCENT_NEXT")
    assert set(accents) == set(after) == set(routes_me.ACCENTS)
    assert all(accents[n] != after[n] for n in accents)


def test_the_rings_are_loaded_before_the_page_uses_them():
    assert '<script src="/static/statrings.js?v=' in _read("index.html")
    assert "${statRings(s)}" in _read("app.js")
