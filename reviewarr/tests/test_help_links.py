"""Every shortcut into the guide must land on a section that exists."""
import os
import re

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")


def _read(*p):
    with open(os.path.join(SRC, *p), encoding="utf-8") as f:
        return f.read()


def test_every_help_link_has_its_section():
    ids = set(re.findall(r'id="help-([a-z0-9-]+)"', _read("static", "help.html")))
    js = _read("static", "app.js") + _read("static", "channels.js")
    wanted = {a for a in re.findall(r"#/help/([a-z0-9-]+)", js) if not a.endswith("-")}   # "ch-${kind}" is checked below
    wanted |= set(re.findall(r'help: "([a-z0-9-]+)"', js))                     # integrations
    wanted |= set(re.findall(r'"help": "([a-z0-9-]+)"', _read("reviewarr", "routes_security.py")))
    kinds = re.search(r"const CH_KINDS = \{(.*?)\n\};", js, re.S).group(1)       # "Guide →" per channel kind
    wanted |= {"ch-" + k for k in re.findall(r"^\s{2}(\w+): \{", kinds, re.M)}
    inner = set(re.findall(r'href="#help-([a-z0-9-]+)"', _read("static", "help.html")))
    missing = sorted((wanted | inner) - ids)
    assert not missing, "guide sections missing: %s" % missing
