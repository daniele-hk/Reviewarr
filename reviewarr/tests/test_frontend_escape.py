"""Every ${...} in the pages' scripts must go through esc() (rule 5), unless it is one of the reviewed exceptions in
frontend_unescaped.json (literals, numbers, server constants, HTML built from parts already escaped...).

A new ${value} that is not esc(...) makes this test fail: wrap it in esc() (and safeHref() for links), or, when it is
really safe, check it and run `UPDATE_FRONTEND_BASELINE=1 pytest tests/test_frontend_escape.py` to add it to the list.
The list only grows on purpose, so a review of the frontend only has to read what changed in it (0.7.0 audit).

Since the 0.8.0 audit (E-2): only ONE esc(...) call counts as escaped (`esc(a) + b` does not), a long expression keeps a
fingerprint of its whole text, and the places that write HTML or follow an address without a template literal
(innerHTML =, insertAdjacentHTML, setAttribute("href"...), .href =, location, window.open...) are listed as "sink:"
entries: a new one fails the test until it is checked."""
import hashlib
import json
import os
import re
from collections import Counter

from conftest import ROOT

STATIC = os.path.join(ROOT, "src", "static")
BASELINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "frontend_unescaped.json")
SAFE_CALLS = ("esc(",)
SINKS = re.compile(r"\.innerHTML\s*\+?=(?!=)|\.outerHTML\s*=(?!=)|insertAdjacentHTML\(|document\.write|"
                   r"\.setAttribute\(\s*[\"'](?:href|src|style|srcdoc|on\w+)[\"']|\.(?:href|src)\s*=(?!=)|"
                   r"location(?:\.href)?\s*=(?!=)|location\.(?:assign|replace)\(|window\.open\(")


def _interpolations(text):
    """The text of every ${...} (nested ones too), with balanced braces."""
    out, i = [], 0
    while True:
        i = text.find("${", i)
        if i < 0:
            return out
        depth, j = 1, i + 2
        while j < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[j], 0)
            j += 1
        out.append(text[i + 2:j - 1])
        i += 2


def _norm(expr):
    """The expression on one line; a long one keeps its start and a fingerprint of the whole text."""
    e = re.sub(r"\s+", " ", expr).strip()
    return e if len(e) <= 240 else "%s …%s" % (e[:200], hashlib.sha1(e.encode()).hexdigest()[:10])


def _single_call(e, name):
    """True when the whole expression is ONE call name(...): `esc(a) + b` or `esc(a).trim()` is not."""
    if not e.startswith(name):
        return False
    depth, quote, i = 0, None, len(name) - 1
    while i < len(e):
        ch = e[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "'\"`":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i == len(e) - 1
        i += 1
    return False


def _sinks(text):
    for m in SINKS.finditer(text):
        end = text.find("\n", m.start())
        yield re.sub(r"\s+", " ", text[m.start():end if end > 0 else len(text)]).strip()[:240]


def current():
    c = Counter()
    for name in sorted(os.listdir(STATIC)):
        if name.endswith(".js"):
            with open(os.path.join(STATIC, name), encoding="utf-8") as f:
                text = f.read()
            for expr in _interpolations(text):
                e = _norm(expr)
                if not any(_single_call(e, s) for s in SAFE_CALLS):
                    c["%s | %s" % (name, e)] += 1
            for line in _sinks(text):
                c["sink: %s | %s" % (name, line)] += 1
    return c


def test_every_new_page_value_is_escaped():
    now = current()
    if os.environ.get("UPDATE_FRONTEND_BASELINE") == "1":
        with open(BASELINE, "w", encoding="utf-8") as f:
            json.dump(dict(sorted(now.items())), f, indent=0, ensure_ascii=False)
    with open(BASELINE, encoding="utf-8") as f:
        known = Counter(json.load(f))
    new = {k: n - known.get(k, 0) for k, n in now.items() if n > known.get(k, 0)}
    assert not new, "Values written into the page without esc(): %s" % json.dumps(new, indent=1, ensure_ascii=False)[:3000]


def test_the_scanner_sees_what_it_used_to_miss():
    assert not _single_call("esc(a) + b", "esc(") and not _single_call("esc(a).trim()", "esc(")
    assert _single_call("esc(fmt(a, (b || c)))", "esc(") and _single_call('esc(")")', "esc(")
    long = "a" * 300
    assert _norm(long) != _norm(long[:-1] + "b")
    sinks = list(_sinks('el.innerHTML = x;\nlink.href = u;\nlocation = v;\nwindow.open(w);\nif (a.href == b) {}'))
    assert len(sinks) == 4
