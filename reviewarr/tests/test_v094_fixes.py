"""0.9.4: the Diary and the year in review are not drawn over the page opened while they load; a Home line."""
import os
import re
import shutil
import subprocess  # nosec B404 (node runs our own file)

import pytest

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "static")


def _read(name):
    return open(os.path.join(STATIC, name), encoding="utf-8").read()


def _run(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    out = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)  # nosec B603
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


VIEW = re.search(r"async function viewDiary\(at\) \{.*?\n\}\n", _read("diary.js"), re.S).group(0)


@pytest.mark.parametrize("fails", [False, True])
def test_leaving_the_diary_while_it_loads_draws_nothing(fails):
    js = """let current = "diary"; const page = { innerHTML: "settings" }; const drawn = [];
      const diaryLoad = async () => { current = "settings"; if (%s) throw new Error("x"); };
      const DY = { view: async () => { drawn.push(1); page.innerHTML = "diary"; } };
      %s viewDiary("").then(() => console.log(page.innerHTML + "," + drawn.length));""" % ("true" if fails else "false", VIEW)
    assert _run(js) == "settings,0"


def test_the_diary_is_drawn_when_the_user_stays():
    js = """let current = "diary/2026-12"; const page = { innerHTML: "" }; let got = null;
      const diaryLoad = async () => {};
      const DY = { view: async (at, still) => { got = at + "," + still(); } };
      %s viewDiary("2026-12").then(() => console.log(got));""" % VIEW
    assert _run(js) == "2026-12,true"


def test_the_book_checks_the_page_after_reading_the_days():
    body = re.search(r"DY\.view = async \(arg, still = \(\) => true\) => \{(.*?)\n\};", _read("diarybook.js"), re.S).group(1)
    assert body.index("if (!still()) return;") < body.index("page.innerHTML")
    assert body.index('await api("/api/diary/days")') < body.index("if (!still()) return;")


def test_the_year_in_review_checks_the_page_before_any_message():
    body = re.search(r"async function viewRecap\(arg\) \{(.*?)\n\}", _read("recap.js"), re.S).group(1)
    check = body.index('current !== "recap/" + year')
    assert check < body.index("sorry(j.msg")
    assert check < body.index('sorry("The page could not be loaded')


def test_no_home_line_names_an_assistant():
    quotes = re.search(r"const QUOTES = \[(.*?)\];", _read("app.js"), re.S).group(1)
    assert "Claude" not in quotes
    assert "the reviews won't write themselves.\"" in quotes


def test_watched_is_said_once_on_the_title_page():
    line = next(x for x in _read("app.js").splitlines() if '"Not watched on the server"' in x)
    assert '!(j.plays && (j.manual || j.status === "watched"))' in line   # "Watched N times" (playsMeta) says it


def test_the_sidebar_version_has_no_build_code():
    line = next(x for x in _read("app.js").splitlines() if '$("ver").textContent' in x)
    assert "commit" not in line and '" · develop"' in line and "beta" not in line
    assert "u.commit" in _read("updates.js")   # still in Settings › System


def test_a_title_seen_then_marked_unwatched_does_not_say_not_watched_yet():
    line = next(x for x in _read("app.js").splitlines() if '"Not watched on the server"' in x)
    assert line.index('j.plays && j.plays.count ? "Marked unwatched"') < line.index('"Not watched yet"')
