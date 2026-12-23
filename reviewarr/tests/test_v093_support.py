"""0.9.3: the Support page is only links: a heart that never insists, and no site is contacted by the app."""
import os
import re

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "static")
ALLOWED = ("https://ko-fi.com/", "https://github.com/")


def _read(name):
    return open(os.path.join(STATIC, name), encoding="utf-8").read()


def test_only_known_addresses_are_linked():
    js = _read("support.js")
    urls = [u for u in re.findall(r'"(https?://[^"]*)"', js)]
    assert urls and all(u.startswith(ALLOWED) for u in urls)
    assert all(not u or u.startswith(ALLOWED) for u in re.findall(r'url: "([^"]*)"', js))


def test_the_page_asks_nothing_to_any_site_and_opens_links_safely():
    js = _read("support.js")
    assert "fetch(" not in js and "api(" not in js and "<iframe" not in js and "<script" not in js
    assert 'target="_blank" rel="noopener noreferrer"' in js and "safeHref(" in js


def test_the_heart_hides_without_an_address():
    html = _read("index.html")
    links = re.findall(r'<a [^>]*href="#/support"[^>]*>', html)
    assert len(links) == 2 and all(" hidden" in a and "data-support" in a for a in links)


def test_nothing_about_donations_is_sent_as_a_notification():
    src = os.path.join(os.path.dirname(STATIC), "reviewarr")
    for f in os.listdir(src):
        if f.endswith(".py"):
            text = open(os.path.join(src, f), encoding="utf-8").read()
            assert "ko-fi" not in text and "github.com/sponsors" not in text, f


def test_the_same_address_everywhere():
    repo = os.path.dirname(os.path.dirname(os.path.dirname(STATIC)))
    assert 'url: "https://ko-fi.com/reviewarr"' in _read("support.js")
    funding = open(os.path.join(repo, ".github", "FUNDING.yml"), encoding="utf-8").read()
    assert "ko_fi: reviewarr" in funding and "github: daniele-hk" in funding
    assert 'url: "https://github.com/sponsors/daniele-hk"' in _read("support.js")
    assert "<DonateLink>https://ko-fi.com/reviewarr</DonateLink>" in open(os.path.join(repo, "ca_profile.xml"), encoding="utf-8").read()
