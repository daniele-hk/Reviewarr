"""News, part B: headlines from RSS / Atom feeds.

- A default list of English feeds; each user turns them on or off and can add their own (with a language).
- Fetched every 30 minutes on the server: only public http(s) addresses (never the local network, so a feed address cannot
  be used to reach Plex, the router or other machines), at most 2 MB, parsed with defusedxml (no entity tricks).
- "About you": a headline that names a title of your library, or a title / person you follow; for what you follow a
  notification can go out (rule "In the news").
"""
import hashlib
import re
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from collections import deque
from html.parser import HTMLParser

from defusedxml import ElementTree as ET

from . import netguard
from .db import change_prefs, db, get_prefs
from .netguard import NetError as FeedError
from .util import listing, mapping, now, safe_error

UA = "Reviewarr/0.5 (self-hosted review journal; feed reader)"
MAX_BYTES = 2 * 1024 * 1024
# the encodings of web pages; the others Python knows are no web text, and some take minutes on a page made for it
WEB_TEXT = re.compile(r"(?i)utf-?8|utf-16(le|be)?|(us-)?ascii|iso-8859-(\d|1[013-6])|latin-?1|windows-125\d|cp(874|125\d)|koi8-[ru]|"
                      r"shift-jis|euc-(jp|kr)|iso-2022-jp|gb2312|gbk|gb18030|big5")
MAX_CUSTOM = 20
MAX_ROUND = 60     # addresses read in one round, the ones waiting longest first
MAX_KEPT = 1500    # headlines kept of one feed, the newest
MAX_ALERTS = 8     # "In the news" notices one feed can give a user in a day
KEEP_DAYS = 7      # headlines kept (for "About you" and the In the news notifications)
SHOW_DAYS = 3      # headlines looked at for the notifications (the page goes back as far as they are kept)
DEFAULT_FEEDS = [
    {"id": "variety", "name": "Variety", "url": "https://variety.com/feed/", "lang": "en", "topic": "Movies & TV"},
    {"id": "deadline", "name": "Deadline", "url": "https://deadline.com/feed/", "lang": "en", "topic": "Movies & TV"},
    {"id": "thr", "name": "The Hollywood Reporter", "url": "https://www.hollywoodreporter.com/feed/", "lang": "en", "topic": "Movies & TV"},
    {"id": "indiewire", "name": "IndieWire", "url": "https://www.indiewire.com/feed/", "lang": "en", "topic": "Movies & TV"},
    {"id": "slashfilm", "name": "/Film", "url": "https://www.slashfilm.com/feed/", "lang": "en", "topic": "Movies & TV"},
    {"id": "collider", "name": "Collider", "url": "https://collider.com/feed/", "lang": "en", "topic": "Movies & TV"},
    {"id": "ann", "name": "Anime News Network", "url": "https://www.animenewsnetwork.com/all/rss.xml?ann-edition=w", "lang": "en", "topic": "Anime"},
]
_state = {"at": 0.0, "feeds": {}}   # url → {"ok", "error", "at", "count", "title"}
_lock = threading.Lock()
_wanted, _wanted_lock = set(), threading.Lock()   # addresses just added by somebody: read at once
_ahead_lock = threading.Lock()                    # one read-ahead at a time
_match_cache = {}


def fid(url):
    return hashlib.sha256(url.encode()).hexdigest()[:16]


# --------------------------------------------------------------------------
# Safe fetching
# --------------------------------------------------------------------------
def check_url(url, allow_local=None):
    """Public http(s) addresses only (an admin's local feed: its exact host and port, see netguard)."""
    return netguard.check_url(url, allow_local)


def own_origin(url):
    """{(host, port)} of an address an admin typed on purpose: only that origin may be local."""
    o = netguard.origin(url)
    return {o} if o else None


def fetch(url, allow_local=None):
    try:
        with netguard.open_url(url, {"User-Agent": UA, "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml"},
                               20, allow_local, max_bytes=MAX_BYTES, total=60) as r:   # 0.8.13: a whole feed within a minute
            return r.read()
    except FeedError as e:
        if "too large" in str(e):
            raise FeedError("The feed is too big (over 2 MB)") from None
        raise


def local_feeds():
    """{feed id: (host, port)} for the feeds on a local address that an admin added. Only that exact origin may be
    local: articles and pictures of such a feed elsewhere on the local network are refused (other ports included)."""
    from .auth import users_list
    out = {}
    for u in users_list():
        if u["role"] == "admin":
            for f in _chosen(u["username"])["custom"]:
                o = netguard.origin(f.get("url")) if f.get("local") else None
                if o:
                    out[fid(f["url"])] = o
    return out


def _local_host(feed_id, local=None):
    o = (local if local is not None else local_feeds()).get(feed_id)
    return {o} if o else None

# --------------------------------------------------------------------------
# Parsing (RSS 2.0 and Atom)
# --------------------------------------------------------------------------
_TXT_IN = 20000   # characters looked at: plenty for a title or a summary


def _txt(s, n):
    # cut before any regex, and tags that cannot run into the next "<": a crafted feed made these regexes quadratic
    # (2 MB of "<" froze the app for minutes; audit 0.7.0)
    s = re.sub(r"<[^<>]*>", " ", unescape((s or "")[:max(_TXT_IN, n * 20)]))
    return re.sub(r"\s+", " ", s).strip()[:n]


def _date(s):
    s = (s or "").strip()
    if not s:
        return ""
    try:
        d = parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return ""
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).isoformat(timespec="seconds")


_MEDIA = "{http://search.yahoo.com/mrss/}"
_CONTENT = "{http://purl.org/rss/1.0/modules/content/}encoded"


def _image(el, html=""):
    """The picture of a headline: media:content / media:thumbnail, an image enclosure, or the first <img> of the text."""
    for x in el.iter():
        tag = x.tag if isinstance(x.tag, str) else ""
        url = x.get("url") or x.get("href") or ""
        if tag in (_MEDIA + "content", _MEDIA + "thumbnail") and url and (x.get("medium") in (None, "image") or tag.endswith("thumbnail")):
            if not re.search(r"\.(mp4|mp3|m3u8)(\?|$)", url):
                return url
        if tag.split("}")[-1] in ("enclosure", "link") and (x.get("type") or "").startswith("image/") and url:
            return url
    m = re.search(r"<img\b[^<>]{0,2000}?\bsrc=[\"']([^\"'<>]{1,2000})", (html or "")[:200000])
    return unescape(m.group(1)) if m else ""


def parse(data):
    """{'title', 'lang', 'items': [{'guid', 'title', 'link', 'at', 'summary', 'image'}]}"""
    try:
        root = ET.fromstring(data)
    except Exception:  # noqa: BLE001
        raise FeedError("This is not an RSS or Atom feed")
    strip = lambda t: t.split("}", 1)[-1]   # noqa: E731
    items, title, lang = [], "", ""
    if strip(root.tag) == "rss" or root.find("channel") is not None:
        ch = root.find("channel")
        if ch is None:
            raise FeedError("This is not an RSS or Atom feed")
        title, lang = (ch.findtext("title") or "").strip(), (ch.findtext("language") or "").strip()
        for it in ch.findall("item"):
            link = (it.findtext("link") or "").strip()
            items.append({"guid": (it.findtext("guid") or link or it.findtext("title") or "").strip(), "title": _txt(it.findtext("title"), 300),
                          "link": link, "at": _date(it.findtext("pubDate")), "summary": _txt(it.findtext("description"), 400),
                          "image": _image(it, (it.findtext(_CONTENT) or "") + (it.findtext("description") or ""))})
    elif strip(root.tag) == "feed":
        lang = root.get("{http://www.w3.org/XML/1998/namespace}lang") or ""
        for el in root:
            t = strip(el.tag)
            if t == "title":
                title = (el.text or "").strip()
            if t != "entry":
                continue
            e = {strip(x.tag): x for x in el}
            link = ""
            for x in el:
                if strip(x.tag) == "link" and x.get("rel", "alternate") == "alternate":
                    link = x.get("href") or ""
                    break
            items.append({"guid": ((e.get("id").text if e.get("id") is not None else "") or link).strip(),
                          "title": _txt(e["title"].text if "title" in e else "", 300), "link": link,
                          "at": _date((e["published"].text if "published" in e else "") or (e["updated"].text if "updated" in e else "")),
                          "summary": _txt((e["summary"].text if "summary" in e else "") or (e["content"].text if "content" in e else ""), 400),
                          "image": _image(el, (e["content"].text if "content" in e else "") or (e["summary"].text if "summary" in e else ""))})
    else:
        raise FeedError("This is not an RSS or Atom feed")
    items = [i for i in items if i["title"] and re.match(r"https?://", i["link"] or "")]
    for i in items:   # only https pictures, shown through the server (CSP)
        if not re.match(r"https://", i.get("image") or "") or len(i["image"]) > 500:
            i["image"] = ""
    for i in items:
        if not re.match(r"https://", i["image"] or "") or len(i["image"]) > 500:
            i["image"] = ""
    return {"title": title[:120], "lang": (lang[:2] or "").lower(), "items": items[:60]}


def test(url, admin=False):
    """For the feed checker: works, what it is called, its language, the latest headlines. Errors are generic."""
    if not admin:
        try:
            check_url(url)
        except FeedError:
            return {"ok": False, "msg": "This address cannot be used: only public internet feeds (an admin can add local ones)"}
    try:
        d = parse(fetch(url, allow_local=own_origin(url) if admin else None))
    except FeedError as e:
        msg = str(e)
        return {"ok": False, "msg": msg if msg.startswith(("This is not", "The feed is too big", "Use an http")) else "Could not read this feed"}
    except Exception as e:  # noqa: BLE001
        from .logs import log
        log("app", "Feed check failed: %s" % safe_error(e), "warn")
        return {"ok": False, "msg": "Could not read this feed (the address does not answer or is not a feed)"}
    if not d["items"]:
        return {"ok": False, "msg": "The feed has no headlines with a link"}
    newest = max((i["at"] for i in d["items"] if i["at"]), default="")
    return {"ok": True, "title": d["title"], "lang": d["lang"], "count": len(d["items"]), "newest": newest,
            "latest": [i["title"] for i in d["items"][:3]]}


# --------------------------------------------------------------------------
# Per-user choice of feeds
# --------------------------------------------------------------------------
def _chosen(who):
    """{off, custom} of a user, whatever is in the row: one that is damaged must not stop the feeds of the others."""
    p = mapping(get_prefs(who).get("feeds"))
    return {"off": [x for x in listing(p.get("off")) if isinstance(x, str)],
            "custom": [f for f in listing(p.get("custom")) if isinstance(f, dict) and all(isinstance(f.get(k), str) for k in ("id", "url", "name"))]}


def user_feeds(who, known=None):
    """known: the addresses this user had before a save; of a new one nothing is said until it is read for them."""
    p = _chosen(who)
    off = set(p["off"])
    out = [dict(f, builtin=True, on=f["id"] not in off) for f in DEFAULT_FEEDS]
    out += [dict(f, builtin=False, on=f.get("on", True), topic=f.get("topic") or "Custom") for f in p.get("custom") or []]
    for f in out:
        st = _state["feeds"].get(f["url"]) or {} if known is None or f["builtin"] or f["url"] in known else {}
        f.update(ok=st.get("ok"), error=st.get("error", ""), checked=st.get("at", ""))
    return out


def save_user_feeds(who, data, admin=False):
    cur, new = _chosen(who), {}
    if "off" in data:
        new["off"] = [x for x in listing(data["off"]) if isinstance(x, str) and any(f["id"] == x for f in DEFAULT_FEEDS)]
    if "custom" in data:
        custom = []
        had = {c.get("url"): c for c in cur.get("custom") or []}
        for c in map(mapping, listing(data["custom"])[:MAX_CUSTOM]):
            url, local = str(c.get("url") or "").strip(), False
            old = had.get(url)
            try:
                if old and not (old.get("local") and not admin):
                    local = bool(old.get("local"))   # saved before, its address checked then (and again at every read)
                else:
                    check_url(url)
            except FeedError:
                if not admin:   # same message whatever the reason: no hints about the local network
                    raise FeedError("This address cannot be used: only public internet feeds (an admin can add local ones)") from None
                check_url(url, allow_local=own_origin(url))
                local = True    # an admin's feed on the local network or Tailscale
            name = re.sub(r"\s+", " ", str(c.get("name") or "")).strip()[:40] or urllib.parse.urlparse(url).hostname
            lang = str(c.get("lang") or "en").lower()[:2]
            if not re.fullmatch(r"[a-z]{2}", lang):
                lang = "en"
            custom.append({"id": "c" + fid(url), "name": name, "url": url, "lang": lang, "on": bool(c.get("on", True)), "local": local})
        new["custom"] = custom

    def change(p):   # the names were looked up before: meanwhile another choice may have been saved
        p["feeds"] = dict(mapping(p.get("feeds")), **new)
    change_prefs(who, change)
    soon({c["url"] for c in new.get("custom") or [] if c["on"] and c["url"] not in _state["feeds"]})
    return user_feeds(who, known={c["url"] for c in cur["custom"]})


# --------------------------------------------------------------------------
# Background fetch
# --------------------------------------------------------------------------
def _all_urls(off=False):
    """Every feed somebody reads (off: also the ones switched off), the one read longest ago first: with many users
    everyone's turn comes, whoever is first in the list."""
    from .auth import users_list
    urls = {}
    whos = [u["username"] for u in users_list()] or [""]
    for who in whos:
        try:
            for f in user_feeds(who):
                if f["on"] or off:
                    urls[f["url"]] = f
        except Exception as e:  # noqa: BLE001  one user's choice, not everybody's news
            from .logs import log
            log("app", "The feeds of %s could not be read: %s" % (who, type(e).__name__), "error", user="", ip="")
    return dict(sorted(urls.items(), key=lambda x: _state["feeds"].get(x[0], {}).get("at", "")))


def _when(at):
    """The time a headline is kept under: never later than now, or it would stay on top (and in the database) for ever."""
    return min(at, now()) if at else now()


def store(url, items):
    with db() as c:
        for i in items:
            g = hashlib.sha256(i["guid"].encode()).hexdigest()[:24]
            c.execute("""INSERT OR IGNORE INTO feed_items (feed, guid, title, link, at, summary, seen, image) VALUES (?,?,?,?,?,?,?,?)""",
                      (fid(url), g, i["title"], i["link"][:500], _when(i["at"]), i["summary"], now(), i.get("image") or ""))
            if i.get("image"):
                c.execute("UPDATE feed_items SET image = ? WHERE feed = ? AND guid = ? AND image = ''", (i["image"], fid(url), g))
        c.execute("DELETE FROM feed_items WHERE at < ?", ((datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).isoformat(timespec="seconds"),))
        c.execute("DELETE FROM feed_items WHERE feed = ? AND guid NOT IN (SELECT guid FROM feed_items WHERE feed = ? ORDER BY at DESC LIMIT ?)",
                  (fid(url), fid(url), MAX_KEPT))
        c.commit()


def _sweep():
    """The headlines of a feed nobody has any more go with it, and so does what is remembered of it."""
    urls = _all_urls(off=True)
    ids = [fid(u) for u in urls]
    with db() as c:
        c.execute("DELETE FROM feed_items WHERE feed NOT IN (%s)" % ",".join("?" * len(ids)), ids)  # nosec B608 (placeholders)
        c.commit()
    for u in [u for u in list(_state["feeds"]) if u not in urls]:
        _state["feeds"].pop(u, None)


def _read_feed(url, local):
    try:
        d = parse(fetch(url, allow_local=_local_host(fid(url), local)))
        store(url, d["items"])
        _state["feeds"][url] = {"ok": True, "error": "", "at": now(), "count": len(d["items"]), "title": d["title"]}
        return 1
    except Exception as e:  # noqa: BLE001   the page shows a plain reason; the details stay in the log
        _state["feeds"][url] = {"ok": False, "error": "not a feed" if "not an RSS" in str(e) else "not reachable", "at": now()}
        return 0


def _read_wanted():
    """The feeds just added, while the lock is held. How many answered."""
    n = 0
    while True:
        with _wanted_lock:
            url = _wanted.pop() if _wanted else None
        if url is None:
            return n
        n += _read_feed(url, local_feeds())


def soon(urls):
    """0.9.8: a feed just added is read at once, only that one (every save used to read everybody's feeds again). A
    round going on reads it at its end."""
    with _wanted_lock:
        _wanted.update(list(urls)[:max(0, MAX_ROUND - len(_wanted))])
        if not _wanted:
            return
    threading.Thread(target=_soon, daemon=True, name="feeds").start()


def _soon():
    if not _lock.acquire(blocking=False):
        return
    try:
        if _read_wanted():
            _match_cache.clear()
    finally:
        _lock.release()
    if _wanted:   # added while this one was ending
        soon(())


def tick(force=False):
    if not force and time.time() - _state["at"] < 1800:
        return 0
    if not _lock.acquire(blocking=False):
        return 0
    try:
        _state["at"] = time.time()
        _sweep()
        local = local_feeds()
        n = sum(_read_feed(url, local) for url in list(_all_urls())[:MAX_ROUND])
        n += _read_wanted()
        _match_cache.clear()
        alert_all()
        threading.Thread(target=_prefetch, daemon=True).start()   # the newest pictures and articles are ready before anyone opens them
    finally:
        _lock.release()
    if _wanted:
        soon(())
    return n


# --------------------------------------------------------------------------
# "About you": names in a headline
# --------------------------------------------------------------------------
def _names(who):
    """(regex, {lower name: (label, followed, link)}) of what may interest this user, cached 10 minutes."""
    hit = _match_cache.get(who)
    if hit and time.time() - hit[0] < 600:
        return hit[1], hit[2]
    from .library import lib
    from .notify import follows
    names = {}
    for f in follows(who):
        t = (f.get("title") or "").strip()
        if len(t) >= 3:
            link = "#/person/" + urllib.parse.quote(t) if f["kind"] == "person" else ""
            names[t.lower()] = (t, True, link)
    for i in lib["items"].values():
        if i["level"] not in ("movie", "show"):
            continue
        t = (i.get("title") or "").strip()
        # short one-word titles ("Up", "Heat", "Flow") would match ordinary words: only titles of two words or 7+ letters
        if t and t.lower() not in names and (len(t) >= 7 or " " in t) and len(t) <= 80:
            names[t.lower()] = (t, False, "#/title/" + i["key"])
    if not names:
        rx = None
    else:
        alts = sorted((re.escape(n) for n in names), key=len, reverse=True)
        rx = re.compile(r"(?<!\w)(" + "|".join(alts) + r")(?!\w)", re.I)
    _match_cache[who] = (time.time(), rx, names)
    return rx, names


# words near a title that say it really is the film or the show ("FROM season 4", "the 'From' finale")
_CUE = re.compile(r"\b(season|series|show|episode|finale|premiere|film|movie|sequel|trailer|teaser|reboot|remake|spin-?off|renewed|cancell?ed)\b", re.I)
_QUOTES = "'\"‘’“”«»"


def _real_hit(m, text, person=False):
    """A title can also be ordinary words ("From", "Hancock", "Blood and Bone"). Rules:
    - never inside a longer name: "Children of Blood and Bone", "Hancock Whitney Stadium";
    - a short title (one word, or under 12 letters) counts only between quotes or next to a cue word (season, film, trailer...).
    People's names (two words with capitals) only need the first rule."""
    a, b = m.start(1), m.end(1)
    before, after = text[max(0, a - 40):a], text[b:b + 40]
    quoted = before[-1:] in _QUOTES and after[:1] in _QUOTES
    if quoted:
        return True
    if re.search(r"[A-Z][\w'’-]*\s+(?:of|the|and|de|von)\s+$", before):   # "Children of ...", "Lord of the ..."
        return False
    nxt = re.match(r"\s+([A-Z][\w'’-]*)", after)
    if nxt and nxt.group(1) not in _AFTER_OK:                           # "Hancock Whitney"
        return False
    name = m.group(1)
    if person or (len(name) >= 12 and " " in name.strip()):
        return True
    if not name[:1].isupper():   # "from" in a sentence is a word; "From" may be the show
        return False
    # a long single word with a capital in the middle of a sentence ("... meets Interstellar") is a name, not a word
    if len(name) >= 9 and before.strip() and not re.search(r"[.:!?]\s*$", before):
        return True
    return bool(_CUE.search(before[-25:] + " " + after[:25]))


_AFTER_OK = {"Season", "Series", "Part", "Trailer", "Teaser", "Finale", "Premiere", "Sequel", "Reboot", "Remake", "Is", "Gets", "Returns",
             "Star", "Stars", "Cast", "Creator", "Director", "Review", "Recap", "Ending", "Explained", "Renewed", "Cancelled", "Canceled"}


def about(who, text):
    rx, names = _names(who)
    if not rx:
        return []
    out, seen = [], set()
    text = text or ""
    for m in rx.finditer(text):
        k = m.group(1).lower()
        if k not in names or k in seen:
            continue
        label, followed, link = names[k]
        if not _real_hit(m, text, person=link.startswith("#/person/")):
            continue
        seen.add(k)
        out.append({"name": label, "followed": followed, "link": link})
    return out[:4]


# the trade sites also write about sport, gadgets and shopping: those headlines are left out
_OFF = re.compile(r"\b(football|soccer|nfl|nba|wnba|mlb|nhl|nascar|super bowl|world cup|olympics?|tennis|golf|ufc|boxing match|"
                  r"gift guide|gifts? for|holiday gifts?|deals?|black friday|cyber monday|prime day|on sale|discount|coupon|"
                  r"gadgets?|headphones|earbuds|laptops?|iphone|ipad|android|smartphone|smart tv deals|best .{0,40} to buy|"
                  r"recipes?|skincare|makeup|fashion week|real estate|stocks?|earnings call|game live online|live stream the game)\b", re.I)
_ON = re.compile(r"\b(film|films|movie|movies|series|tv|season|episode|trailer|box office|actor|actress|director|anime|manga|"
                 r"screenplay|premiere|cast|casting|oscar|emmy|golden globe|festival|streaming|netflix|hbo|disney|studio)\b", re.I)


# shopping and sponsored pieces: never news, whatever they mention
_SHOP = re.compile(r"\b(sponsored|partner content|paid content|advertorial|affiliate|deals?|discount\w*|coupons?|sale|on sale|price (drop|cut)|"
                   r"save \$|\d+% off|\$\d+ off|bundles?|pre-?orders?|in stock|restock\w*|buy now|black friday|cyber monday|prime day|gift guides?|"
                   r"gifts? for|stocking stuffers?)\b", re.I)
# hardware and video games: out, unless the headline is about a film or a show made from them
_GEAR = re.compile(r"\b(playstation|ps5|ps4|xbox|nintendo|switch 2|steam deck|consoles?|controllers?|headsets?|gpus?|graphics cards?|monitors?|"
                   r"soundbars?|oled|4k tvs?|projectors?|video games?|gaming)\b", re.I)


def on_topic(title, summary=""):
    """Film, TV and anime news only. Shopping and sponsored pieces are never shown (a gift guide or a PS5 offer is not
    news, even when it names Netflix); sport and gadgets only when the headline is clearly about a film or a show."""
    text = "%s %s" % (title, summary)
    if _SHOP.search(text):
        return False
    if _GEAR.search(title) and not re.search(r"(?i)\b(film|movie|series|adaptation|trailer|cast|casting|anime)\b", title):
        return False
    return not _OFF.search(title) or bool(_ON.search(title))


def headlines(who, lang="", mine=False, limit=120):
    return page(who, lang, mine, limit=limit, days=SHOW_DAYS)[0]


CURSOR = re.compile(r"([0-9T:.+-]{19,40})~([0-9a-f]{24})")


def page(who, lang="", mine=False, before="", limit=60, days=KEEP_DAYS):
    """(headlines, cursor): the newest ones, or those after the cursor of the page before; no cursor = nothing older."""
    feeds = {fid(f["url"]): f for f in user_feeds(who) if f["on"]}
    if not feeds:
        return [], ""
    cur = CURSOR.fullmatch(before)
    at0, guid0 = cur.groups() if cur else ("9999", "")
    with db() as c:
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
        q = "SELECT feed, guid, title, link, at, summary, image FROM feed_items WHERE feed IN (%s) AND at >= ? AND (at < ? OR (at = ? AND guid > ?)) ORDER BY at DESC, guid LIMIT 600" % ",".join("?" * len(feeds))  # nosec B608 (placeholders only)
        rows = c.execute(q, list(feeds) + [since, at0, at0, guid0]).fetchall()
    out, last = [], ""
    for n, (feed, guid, title, link, at, summary, image) in enumerate(rows, 1):
        last = "%s~%s" % (at, guid) if n < len(rows) or len(rows) == 600 else ""
        f = feeds[feed]
        if (lang and f["lang"] != lang) or not on_topic(title, summary):
            continue
        ab = about(who, title + " " + summary)
        if mine and not ab:
            continue
        out.append({"id": guid, "feed": feed, "title": title, "link": link, "at": at, "summary": summary[:260], "source": f["name"], "lang": f["lang"],
                    "topic": f.get("topic") or "", "about": ab, "image": bool(image)})
        if len(out) >= limit:
            break
    return out, last


# --------------------------------------------------------------------------
# Reading a headline inside the app: picture, lede and the first paragraphs (plain text only)
# --------------------------------------------------------------------------
_read_cache = {}   # (feed, guid) → (time, result)


def visible(who, guid):
    """The feed of this headline among the feeds this user has turned on, else None. A headline is always read from
    that feed's own row: the same guid in another feed (someone else's, maybe local) is never used."""
    mine = {fid(f["url"]) for f in user_feeds(who) if f["on"]}
    with db() as c:
        rows = c.execute("SELECT feed FROM feed_items WHERE guid = ?", (str(guid)[:40],)).fetchall()
    return next((r[0] for r in rows if r[0] in mine), None)


def item(guid, feed):
    with db() as c:
        r = c.execute("SELECT feed, title, link, at, summary, image FROM feed_items WHERE feed = ? AND guid = ?",
                      (str(feed)[:40], str(guid)[:40])).fetchone()
    return dict(zip(("feed", "title", "link", "at", "summary", "image"), r)) if r else None


class _Enough(Exception):
    """The rest of a page is not read (_Article.full)."""


class _Article(HTMLParser):
    """Reads a page like a reader view: the meta tags (og:image, description, author) and the blocks of text (headings,
    paragraphs, list items, quotes) in their order, each with the elements around it. Then the element that holds the
    most paragraph text is the body of the article: only its blocks are kept (no related stories, menus or ads)."""
    SKIP = {"script", "style", "nav", "aside", "footer", "form", "figure", "figcaption", "noscript", "header", "button", "svg", "iframe", "template"}
    VOID = {"br", "img", "hr", "input", "meta", "link", "source", "wbr", "area", "base", "col", "embed", "param", "track"}
    BLOCK = {"p": "p", "h2": "h", "h3": "h", "h4": "h", "li": "li", "blockquote": "q"}
    JUNK = re.compile(r"related|newsletter|promo|advert|sponsor|share|social|comment|subscribe|recirc|widget|sidebar|outbrain|taboola|"
                      r"display-card|embed|quiz|poll|affiliate|trending|popular|next-article|read-more|breadcrumb|tags", re.I)
    MAX_DEPTH, MAX_BLOCKS, MAX_TAGS = 200, 2000, 120000   # far above a real article: each block keeps the elements around it
    KEEP = re.compile(r"article|content|body|entry|post|main|story", re.I)   # "article-with-sidebar" is the article, not a sidebar

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta, self.blocks, self.stack, self.skip, self.cur, self.n = {}, [], [], 0, None, 0
        self.ld, self.inld = [], False   # JSON-LD: pages built by scripts often carry the article text there

    def full(self):
        """The page is deeper or longer than any article: what was read so far is kept, the rest is not looked at (a
        page made of open tags took memory with the square of its size)."""
        return len(self.stack) >= self.MAX_DEPTH or len(self.blocks) >= self.MAX_BLOCKS or self.n >= self.MAX_TAGS

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            k = (a.get("property") or a.get("name") or "").lower()
            if k in ("og:image", "og:description", "description", "og:title", "twitter:image", "article:author", "author") and a.get("content"):
                self.meta.setdefault(k, a["content"])
            return
        if tag in self.VOID:
            return
        if self.full():
            raise _Enough()
        if tag == "script" and (a.get("type") or "").lower() == "application/ld+json":
            self.inld = True
            self.ld.append([])
        self.n += 1
        # a box of related stories, ads, sharing... (never the page itself: <body> classes often say "has-sidebar")
        junk = tag in self.SKIP or (tag in ("div", "section", "ul", "ol", "span", "p") and any(self.JUNK.search(c) and not self.KEEP.search(c) for c in ((a.get("class") or "") + " " + (a.get("id") or "")).split()))
        self.stack.append((tag, self.n, junk))
        if junk:
            self.skip += 1
        if tag in self.BLOCK and not self.skip and self.cur is None:
            self.cur = (tag, [], tuple(x[1] for x in self.stack[:-1]))

    def handle_endtag(self, tag):
        if tag == "script":
            self.inld = False
        self.n += 1   # a closing tag counts too: each one is looked for among the open ones
        if self.n >= self.MAX_TAGS:
            raise _Enough()
        if not any(t == tag for t, _, _ in self.stack):
            return
        while self.stack:
            t, _, junk = self.stack.pop()
            if junk:
                self.skip -= 1
            if self.cur and t == self.cur[0]:
                text = re.sub(r"\s+", " ", "".join(self.cur[1])).strip()
                if text:
                    self.blocks.append((self.BLOCK[t], text, self.cur[2]))
                self.cur = None
            if t == tag:
                break

    def handle_data(self, data):
        if self.inld:
            self.ld[-1].append(data)
        if self.cur is not None and not self.skip:
            self.cur[1].append(data)

    def ld_body(self):
        """articleBody from the JSON-LD of the page, cut in paragraphs."""
        import json
        for chunk in self.ld:
            try:
                data = json.loads("".join(chunk))
            except ValueError:
                continue
            todo, seen = deque(data if isinstance(data, list) else [data]), 0
            while todo and seen < 20000:
                d, seen = todo.popleft(), seen + 1
                if isinstance(d, dict):
                    if isinstance(d.get("articleBody"), str) and len(d["articleBody"]) > 200:
                        paras = [re.sub(r"\s+", " ", x).strip() for x in re.split(r"\n\s*\n|\n|\r", unescape(d["articleBody"]))]
                        if len(paras) == 1 and len(paras[0]) > 700:   # one long block: paragraphs of about three sentences
                            s = re.split(r"(?<=[.!?][\u201d\"]?)\s+(?=[A-Z\u201c\"])", paras[0])
                            paras = [" ".join(s[k:k + 3]) for k in range(0, len(s), 3)]
                        return [{"t": "p", "x": x[:1500]} for x in paras if len(x) >= 40][:40]
                    todo += [v for v in d.values() if isinstance(v, (dict, list))]
                elif isinstance(d, list):
                    todo += d
        return []

    def body(self, max_words=1500):
        """The blocks of the main text, in order, up to about max_words words."""
        score = {}
        for kind, text, anc in self.blocks:
            if kind == "p" and len(text) >= 60:   # the paragraph's parent, grandparent, great-grandparent share its weight
                for w, a in zip((1, .75, .5), reversed(anc[-3:])):
                    score[a] = score.get(a, 0) + len(text) * w
        if not score:
            return []
        best = max(score, key=score.get)
        out, words = [], 0
        for kind, text, anc in self.blocks:
            if best not in anc or (kind == "li" and not any(b["t"] == "p" for b in out)):   # lists before the text are menus or tags
                continue
            if (kind == "p" and len(text) < 40) or (kind == "li" and len(text) < 15) or (kind == "h" and len(text) < 3):
                continue
            if re.match(r"(?i)(sign up|subscribe|advertisement|click here|read more|related:|recommended:|follow us)", text):
                continue
            out.append({"t": kind, "x": text[:1500]})
            words += len(text.split())
            if words >= max_words:
                out.append({"t": "more", "x": ""})
                break
        return out


def read(guid, feed):
    """The article of a headline, for the reader: the body as written (headings, paragraphs, lists in their order, about
    1,500 words), then a link to the site for the rest. Only the address stored with the headline is fetched (never one
    sent by the browser), with the same rules as the feeds. Sites that refuse automated readers give the feed's summary."""
    hit = _read_cache.get((feed, guid))
    if hit and time.time() - hit[0] < 6 * 3600:
        return hit[1]
    it = item(guid, feed)
    if not it:
        return None
    out = {"title": it["title"], "link": it["link"], "at": it["at"], "lede": it["summary"], "blocks": [], "image": bool(it["image"]), "full": False}
    try:
        with netguard.open_url(it["link"], {"User-Agent": "Mozilla/5.0 (compatible; Reviewarr reader)", "Accept": "text/html"}, 10,
                               _local_host(it["feed"]), max_bytes=MAX_BYTES, total=30) as r:   # 0.8.13: the reader waits 30 s at most
            if "html" not in (r.headers.get("Content-Type") or ""):
                raise FeedError("not a page")
            raw = r.read(MAX_BYTES)
            cs = (r.headers.get_content_charset() or "").replace("_", "-")
            cs = cs if WEB_TEXT.fullmatch(cs) else "utf-8"
        p = _Article()
        try:
            p.feed(raw.decode(cs, "replace"))
        except _Enough:
            pass
        blocks = p.body() or p.ld_body()
        lede = _txt(p.meta.get("og:description") or p.meta.get("description") or "", 400)
        if blocks and blocks[0]["x"][:100] == lede[:100]:
            lede = ""
        out.update(blocks=blocks, full=bool(blocks), lede=lede if blocks else (lede or out["lede"]),
                   author=_txt(p.meta.get("author") or p.meta.get("article:author") or "", 80))
        img = p.meta.get("og:image") or p.meta.get("twitter:image") or ""
        if not it["image"] and re.match(r"https://", img) and len(img) <= 500:
            with db() as c:
                c.execute("UPDATE feed_items SET image = ? WHERE feed = ? AND guid = ?", (img, feed, guid))
                c.commit()
            out["image"] = True
        out["words"] = sum(len(b["x"].split()) for b in blocks)
    except Exception:  # noqa: BLE001  the site refused, timed out or is odd: the feed's summary is enough
        pass
    if len(_read_cache) > 800:   # the oldest half goes
        for k in sorted(_read_cache, key=lambda k: _read_cache[k][0])[:400]:
            _read_cache.pop(k, None)
    _read_cache[(feed, guid)] = (time.time(), out)
    return out


def preread(limit=40):
    """Reads the newest headlines in the background (four at a time), so the reader opens at once."""
    from concurrent.futures import ThreadPoolExecutor
    with db() as c:
        rows = [(r[0], r[1]) for r in c.execute("SELECT feed, guid FROM feed_items ORDER BY at DESC LIMIT ?", (limit,)).fetchall()]
    todo = [(f, g) for f, g in rows if (f, g) not in _read_cache]
    if todo:
        with ThreadPoolExecutor(max_workers=4) as ex:
            list(ex.map(lambda fg: _safe_read(fg[1], fg[0]), todo))


def _safe_read(guid, feed):
    try:
        read(guid, feed)
    except Exception:  # noqa: BLE001
        pass


IMG_MAGIC = ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"), (b"GIF8", "image/gif"))


def picture_type(data):
    """The real type of a picture from its first bytes (the Content-Type of another site is not trusted), else None."""
    for sig, kind in IMG_MAGIC:
        if data.startswith(sig):
            return kind
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[4:12] in (b"ftypavif", b"ftypavis"):
        return "image/avif"
    return None


IMG_EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif", "image/avif": "avif"}
_img_failed = {}   # (feed, guid) -> time of a failed download: not tried again for 6 hours (a refusing site cost up to 15 s each time)
# 0.8.13 (hardening): a picture arrives within IMG_TOTAL seconds or not at all, and a site whose picture failed only
# after IMG_SLOW seconds is skipped for 30 minutes, whatever the headline: a feed full of pictures on a slow site
# cannot keep the threads waiting one new picture after another
IMG_TOTAL, IMG_SLOW, IMG_SLOW_FOR = 20, 10, 1800
_img_slow = {}     # host -> time its picture was too slow


def _img_dir():
    import os
    from .util import CACHE_DIR
    return os.path.join(CACHE_DIR, "news_img")


def cached_image(guid, feed, fetch=True):
    """(bytes, type) of the picture of a headline: from the disk cache (Settings › System cleans it after 3 days),
    else downloaded once and kept. None when there is none or the site refuses (remembered for 6 hours)."""
    import os
    d, name = _img_dir(), "%s-%s" % (feed, guid)
    for mt, ext in IMG_EXT.items():
        f = os.path.join(d, "%s.%s" % (name, ext))
        if os.path.exists(f):
            with open(f, "rb") as fh:
                return fh.read(), mt
    for mt, ext in IMG_EXT.items():   # a picture saved by 0.6.1 or earlier (by guid only): kept when the guid has one feed
        old = os.path.join(d, "%s.%s" % (guid, ext))
        if os.path.exists(old):
            with db() as c:
                feeds_of = {r[0] for r in c.execute("SELECT feed FROM feed_items WHERE guid = ?", (guid,))}
            if feeds_of == {feed}:
                try:
                    os.replace(old, os.path.join(d, "%s.%s" % (name, ext)))
                    with open(os.path.join(d, "%s.%s" % (name, ext)), "rb") as fh:
                        return fh.read(), mt
                except OSError:
                    break
            break
    k = (feed, guid)
    if not fetch or time.time() - _img_failed.get(k, 0) < 6 * 3600:
        return None
    it = item(guid, feed)
    host = (urllib.parse.urlparse(it["image"]).hostname or "").lower() if it and it["image"] else ""
    if host and time.time() - _img_slow.get(host, 0) < IMG_SLOW_FOR:
        return None
    start = time.monotonic()
    try:
        got = image_bytes(guid, feed)
    except Exception:  # noqa: BLE001   the site refused, timed out, or it is not a picture
        got = None
        if host and time.monotonic() - start >= IMG_SLOW:
            if len(_img_slow) > 1000:
                for x in sorted(_img_slow, key=_img_slow.get)[:500]:
                    _img_slow.pop(x, None)
            _img_slow[host] = time.time()
    if not got:
        if len(_img_failed) > 5000:
            for x in sorted(_img_failed, key=_img_failed.get)[:2500]:
                _img_failed.pop(x, None)
        _img_failed[k] = time.time()
        return None
    try:
        os.makedirs(d, exist_ok=True)
        f = os.path.join(d, "%s.%s" % (name, IMG_EXT.get(got[1], "img")))
        from .util import write_file
        write_file(f, got[0])
    except OSError:
        pass
    return got


def preimages(limit=80):
    """Downloads the pictures of the newest headlines in the background (six at a time), so the mosaic opens at once."""
    from concurrent.futures import ThreadPoolExecutor
    with db() as c:
        rows = [(r[0], r[1]) for r in c.execute("SELECT feed, guid FROM feed_items WHERE image != '' ORDER BY at DESC LIMIT ?", (limit,))]
    with ThreadPoolExecutor(max_workers=6) as ex:
        list(ex.map(lambda fg: _safe_image(fg[1], fg[0]), rows))


def _safe_image(guid, feed):
    try:
        cached_image(guid, feed)
    except Exception:  # noqa: BLE001
        pass


def _prefetch():
    if not _ahead_lock.acquire(blocking=False):   # the one before is still at work
        return
    try:
        preimages()
        preread()
    finally:
        _ahead_lock.release()


def image_bytes(guid, feed):
    """(bytes, content type) of the picture stored with a headline; never an address chosen by the browser."""
    it = item(guid, feed)
    if not it or not it["image"]:
        return None
    with netguard.open_url(it["image"], {"User-Agent": "Mozilla/5.0 (compatible; Reviewarr reader)", "Accept": "image/*"}, 15,
                           _local_host(it["feed"]), max_bytes=4 * 1024 * 1024 + 1, total=IMG_TOTAL) as r:
        data = r.read(4 * 1024 * 1024 + 1)
    if len(data) > 4 * 1024 * 1024:
        raise FeedError("picture too big")
    ctype = picture_type(data)
    if not ctype:
        raise FeedError("not a picture")
    return data, ctype


def _told(who):
    """{feed: "In the news" notices of the last day}."""
    day = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
    with db() as c:
        return dict(c.execute("""SELECT f.feed, COUNT(*) FROM notices n JOIN feed_items f ON f.guid = substr(n.dkey, 10)
                                 WHERE n.owner = ? AND n.kind = 'headlines' AND n.at > ? GROUP BY f.feed""", (who, day)).fetchall())


def alert_all():
    """A notification for headlines that name a title or a person you follow (rule 'In the news')."""
    from .auth import users_list
    from . import notify
    since = (datetime.now(timezone.utc) - timedelta(hours=36)).isoformat(timespec="seconds")
    for who in [u["username"] for u in users_list()] or [""]:
        try:
            r = notify.rules(who)
            rule = r.get("headlines") or {}
            if not rule.get("on") or not notify.follows(who):
                continue
            chans, told = notify.channels(who), _told(who)
            for h in headlines(who, mine=True, limit=60):
                if h["at"] < since:
                    continue
                fol = [a for a in h["about"] if a["followed"]]
                if not fol or told.get(h["feed"], 0) >= MAX_ALERTS:   # the feed decides how many headlines there are
                    continue
                told[h["feed"]] = told.get(h["feed"], 0) + notify.add_notice(who, "headlines", "In the news: %s" % fol[0]["name"], "%s (%s)" % (h["title"], h["source"]), h["link"],
                                  "headline:%s" % h["id"], notify._targets(rule, chans), app=rule.get("app", True))
        except Exception:  # noqa: BLE001
            continue
