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
SINKS = re.compile(r"\.(?:inner|outer)HTML\s*(?:\+|\|\||\?\?|&&)?=(?!=)|insertAdjacentHTML\(|document\.write|"
                   r"\.setAttribute\(\s*[\"'](?:href|src|style|srcdoc|on\w+)[\"']|\.(?:href|src)\s*(?:\+|\|\||\?\?|&&)?=(?!=)|"
                   r"location(?:\.href)?\s*=(?!=)|location\.(?:assign|replace)\(|window\.open\(")
# 0.9.8: ways to write HTML or follow an address that this app does not use at all: the first one fails the test
NEVER = re.compile(r"\[\s*[\"'`](?:innerHTML|outerHTML|href|src|srcdoc)[\"'`]\s*\]\s*\+?=(?!=)|[{,]\s*(?:innerHTML|outerHTML|srcdoc)\s*:|createContextualFragment|"
                   r"setHTMLUnsafe|parseHTMLUnsafe|DOMParser|\.(?:srcdoc|action|formAction)\s*=(?!=)|\.setAttributeNS\(|\beval\(|new Function\(|javascript:")
# checked one by one like the sinks: an attribute whose name is not a plain text, a whole style, the other ways to go to an address
MORE = re.compile(r"\.setAttribute\(\s*(?![\"'])|\.cssText\s*\+?=(?!=)|(?<![\w.])open\(|\.hash\s*=(?!=)|(?<![\w.])modal\(\s*(?!`)|"
                  r"(?<![\w.{])(?<!function )(?:srow|showTip)\(")   # these two write one of their values as HTML
GLUED = re.compile(r"""(["'])(?:(?!\1)[^\\\n]|\\.)*<[a-z/](?:(?!\1)[^\\\n]|\\.)*\1\s*\+\s*(?![\s"'`])|(?<![\s"'`(,=:?&|+])\s*\+\s*(["'])(?:(?!\2)[^\\\n<]|\\.)*</?[a-z]""")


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


def _statement(text, i):
    """From i to the end of the statement: the line where every bracket and template opened after i is closed again."""
    depth, quote, j = 0, None, i
    while j < len(text):
        ch = text[j]
        if quote:
            if ch == "\\":
                j += 1
            elif ch == quote or (ch == "\n" and quote != "`"):
                quote = None
        elif ch in "'\"`":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif depth <= 0 and (ch == ";" or ch == "\n" and text[i:j].rstrip()[-1:] not in "+?:&|=(,." and text[j:].lstrip()[:1] not in "+?:&|."):
            break
        if depth < 0:
            break
        j += 1
    return text[i:j]


def _sinks(text):
    """One line per place; a statement longer than its line keeps a fingerprint of all of it."""
    for m in SINKS.finditer(text):
        end = text.find("\n", m.start())
        line = re.sub(r"\s+", " ", text[m.start():end if end > 0 else len(text)]).strip()
        whole = re.sub(r"\s+", " ", _statement(text, m.start())).strip()
        yield line if len(line) <= 240 and len(whole) <= len(line) else "%s …%s" % (line[:200], hashlib.sha1(max(whole, line, key=len).encode()).hexdigest()[:10])


def _attributes(text):
    """What a value in the HTML of a template is: an address must go through safeHref (or start with the app's own path), an
    attribute has quotes, and nothing is written in an onclick (the CSP stops it, but it is never needed)."""
    for m in re.finditer(r"""\s(on[a-z]+)=["']?[^"'>]*\$\{""", text):
        yield "on: " + m.group(0).strip()[:80]
    for m in re.finditer(r"""<[a-z][^<>`]*?\s([a-z-]+)=\$\{[^}]*\}""", text):
        yield "unquoted: " + m.group(0)[-80:]
    for m in re.finditer(r"""\s(?:href|src|action)="\$\{(?!esc\(safeHref\()([^}]*)\}""", text):
        yield "address: " + re.sub(r"\s+", " ", m.group(1))[:160]
    for m in re.finditer(r"""\s(?:href|src|action)=\\?"(["'])\s*\+(?!\s*esc\(safeHref\()\s*([^\n]{0,80})""", text):   # put together with +
        yield "address: + " + re.sub(r"\s+", " ", m.group(2))


def _tokens(text):
    """(kind, start, end) of the strings of a script: "quoted" for '...' and "...", "template" for the text parts of `...`.
    Comments and regular expressions are skipped."""
    i, n, stack, last = 0, len(text), [], ""
    while i < n:
        c = text[i]
        if stack and stack[-1] == "T":
            j = i
            while j < n and text[j] != "`" and not text.startswith("${", j):
                j += 2 if text[j] == "\\" else 1
            yield "template", i, j
            if text.startswith("${", j):
                stack.append(0)
                i, last = j + 2, "("
            else:
                stack.pop()
                i, last = j + 1, "`"
            continue
        if text.startswith("//", i):
            i = text.find("\n", i) if "\n" in text[i:] else n
            continue
        if text.startswith("/*", i):
            i = text.index("*/", i) + 2
            continue
        if c == "/" and (last in "(,=:[!&|?{};+>" or text[max(0, i - 8):i].rstrip().endswith("return")):
            j, inside = i + 1, False
            while j < n and (text[j] != "/" or inside):
                if text[j] == "\\":
                    j += 1
                elif text[j] in "[]":
                    inside = text[j] == "["
                j += 1
            i, last = j + 1, "r"
            continue
        if c in "\"'":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            yield "quoted", i, j + 1
            i, last = j + 1, c
            continue
        if c == "`":
            stack.append("T")
        elif stack and c in "{}":
            if c == "}" and stack[-1] == 0:
                stack.pop()
                i += 1
                continue
            stack[-1] += 1 if c == "{" else -1
        if not c.isspace():
            last = c
        i += 1


def _bones(text):
    """The script with its fixed texts taken out: what is left of a statement are the values and the calls."""
    out, at = [], 0
    for kind, a, b in _tokens(text):
        out.append(text[at:a])
        out.append(re.sub(r"[^\n]", "", text[a:b]) if kind == "template" else "''")
        at = b
    return "".join(out) + text[at:]


def _without_esc(e):
    while True:
        m = re.search(r"(?<![\w.$])esc\(", e)
        if not m:
            return e
        depth, j = 1, m.end()
        while j < len(e) and depth:
            depth += {"(": 1, ")": -1}.get(e[j], 0)
            j += 1
        e = e[:m.start()] + "E" + e[j:]


def _origins(text):
    """0.9.8: a name written into the page without esc() (`${sub}`) is as safe as what it is given: each of its
    assignments that reads a value is listed too, without the fixed texts and what is inside esc(). Changing where it
    comes from is seen by the test. Names of one or two letters (counters, sizes, elements) are left out."""
    names = {e for e in (_norm(x) for x in _interpolations(text)) if re.fullmatch(r"[A-Za-z_$][\w$]{2,}", e)}
    bones = _bones(text)
    for name in sorted(names):
        for m in re.finditer(r"(?<![\w.$])%s\s*(?:\+|\|\||\?\?|&&)?=(?![=>])" % re.escape(name), bones):
            said = _without_esc(re.sub(r"\s+", " ", _statement(bones, m.start())).strip())
            if re.search(r"[\w$)\]]\.[A-Za-z_$]|=\s*[A-Za-z_$][\w$]*\s*$", said.replace("Math.", "").replace(".join(", "")):   # a property, or another name
                yield said


def current():
    c = Counter()
    for folder, _dirs, files in os.walk(STATIC):
        for path in sorted(os.path.join(folder, n) for n in files if n.endswith(".js")):   # subfolders too
            name = os.path.relpath(path, STATIC).replace(os.sep, "/")
            with open(path, encoding="utf-8") as f:
                text = f.read()
            for expr in _interpolations(text):
                e = _norm(expr)
                if not any(_single_call(e, s) for s in SAFE_CALLS):
                    c["%s | %s" % (name, e)] += 1
            for line in _sinks(text):
                c["sink: %s | %s" % (name, line)] += 1
            for m in MORE.finditer(text):
                c["more: %s | %s" % (name, _norm(_statement(text, m.start())))] += 1
            for m in GLUED.finditer(text):
                a = text.rfind("\n", 0, m.start()) + 1
                c["glued: %s | %s" % (name, _norm(text[a:text.find("\n", m.end())]))] += 1
            for a in _attributes(text):
                c["attr: %s | %s" % (name, a)] += 1
            for a in _origins(text):
                c["from: %s | %s" % (name, _norm(a))] += 1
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


def test_the_ways_this_app_never_uses_stay_unused():
    found = []
    for folder, _dirs, files in os.walk(STATIC):
        for n in files:
            if n.endswith(".js"):
                with open(os.path.join(folder, n), encoding="utf-8") as f:
                    text = re.sub(r"/\*.*?\*/|(?<!:)//[^\n]*", "", f.read(), flags=re.S)
                found += [(n, m.group(0)) for m in NEVER.finditer(text)]
                if n != "app.js":   # one esc() for the whole app: another one with its name would hide it
                    found += [(n, m.group(0)) for m in re.finditer(r"(?:function|const|let|var)\s+(?:esc|safeHref)\b", text)]
    assert not found


def test_the_scanner_sees_what_it_missed_before_098():
    two = list(_sinks("el.innerHTML = `<b>` +\n  raw;"))
    assert two == list(_sinks("el.innerHTML = `<b>` +\n  raw;")) != list(_sinks("el.innerHTML = `<b>` +\n  esc(raw);"))
    assert list(_sinks("el.innerHTML = `" + "a" * 300 + "${x}`")) != list(_sinks("el.innerHTML = `" + "a" * 300 + "${y}`"))
    for bad in ('el["innerHTML"] = x', "Object.assign(el, {innerHTML: x})", "r.createContextualFragment(x)", "el.setHTMLUnsafe(x)", "new DOMParser()", "f.srcdoc = x", "f.action = x"):
        assert NEVER.search(bad), bad
    for bad in ("el.setAttribute(name, x)", "el.setAttribute(`href`, x)", "el.style.cssText = x", "open(x)", "location.hash = x", "modal(r.msg)"):
        assert MORE.search(bad), bad
    assert GLUED.search("'<b>' + raw + '</b>'") and GLUED.search('x + "<br>"') and not GLUED.search("a + b")
    assert len(list(_attributes('<a href="${x}" onclick="go(${esc(y)})">'))) == 2 and list(_attributes("<i title=${esc(x)}>"))
    assert not list(_attributes('<a href="${esc(safeHref(x))}" title="${esc(y)}">'))


def _scripts():
    for folder, _dirs, files in os.walk(STATIC):
        for n in sorted(files):
            if n.endswith((".js", ".html")):
                with open(os.path.join(folder, n), encoding="utf-8") as f:
                    yield n, f.read()


def test_a_value_is_never_written_in_an_ordinary_string():
    """'...${x}...' between plain quotes shows its letters on the page: it was meant to be a template."""
    assert [text for kind, a, b in _tokens("a = 'x ${y}'; b = `${c ? 'd' : \"e\"}`;") for text in ["a = 'x ${y}'; b = `${c ? 'd' : \"e\"}`;"[a:b]] if kind == "quoted" and "${" in text] == ["'x ${y}'"]
    assert not [(n, text[a:b][:100]) for n, text in _scripts() if n.endswith(".js") for kind, a, b in _tokens(text) if kind == "quoted" and "${" in text[a:b]]


def test_the_scanner_follows_a_value_to_where_it_comes_from():
    page = "const sub = %s;\nel.innerHTML = `<b>${sub}</b>`;"
    assert set(_origins(page % "`<i>${esc(x)}</i>`")) != set(_origins(page % "x.name")) and list(_origins(page % "x.name")) == ["sub = x.name"]
    assert not list(_origins(page % "'<i>fixed</i>'"))
    for bad in ("srow('a', x.name)", "showTip(el, x.name)"):
        assert MORE.search(bad), bad
    for bad in ("a.href ||= x", "a.src ??= x", "el.outerHTML += x", "el.innerHTML ||= x"):
        assert SINKS.search(bad), bad
    assert list(_attributes("""'<a href="' + esc(x.link) + '">'""")) and not list(_attributes("""'<a href="' + esc(safeHref(x.link)) + '">'"""))


def test_the_pages_hold_no_script_of_their_own():
    for n, text in _scripts():
        if n.endswith(".html"):
            assert not re.search(r"<script(?![^>]*\ssrc=)[^>]*>|<[a-z][^>]*\son[a-z]+\s*=|(?:href|src)\s*=\s*[\"']?\s*(?:javascript|data:text)", text, re.I), n
