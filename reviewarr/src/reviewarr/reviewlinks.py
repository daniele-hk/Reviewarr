"""Review buttons: where each user writes reviews (IMDb, MyAnimeList, Letterboxd... or any site), with a default per section."""
import re
import secrets
import urllib.parse

from .util import listing, text

SECTIONS = ("movie", "show", "anime")
PLACEHOLDERS = ("imdb", "tmdb", "mal", "anilist", "title", "year")
# the most used sites; each user picks the sections, adds others and chooses the default per section
BUILTIN = [
    {"id": "imdb", "name": "IMDb", "url": "https://www.imdb.com/contribute/review/{imdb}/add/", "sections": ["movie", "show", "anime"], "color": "#f5c518", "icon": "rv-imdb"},
    {"id": "mal", "name": "MyAnimeList", "url": "https://myanimelist.net/myreviews.php?seriesid={mal}&go=write", "sections": ["anime"], "color": "#2e51a2", "icon": "mal"},
    # "films": in the anime section the site takes only anime movies (Letterboxd and Rotten Tomatoes have no anime series)
    {"id": "letterboxd", "name": "Letterboxd", "url": "https://letterboxd.com/tmdb/{tmdb}/", "sections": ["movie", "anime"], "color": "#40bcf4", "icon": "rv-letterboxd", "films": True},
    # the IMDb id works as Trakt's slug; {kind} and {show_imdb} are built-in only: movies/... or shows/... (a season or an
    # episode opens its show, the level the review form starts from)
    {"id": "trakt", "name": "Trakt", "url": "https://app.trakt.tv/{kind}/{show_imdb}", "sections": ["movie", "show", "anime"], "color": "#9f42c6", "icon": "rv-trakt"},
    # Plex: only a Posted on mark, no Review on… link (the title page's own Plex button already opens the media on the
    # user's server, where the review is written; with Jellyfin that button will be Jellyfin's)
    {"id": "plex", "name": "Plex", "url": "", "posted_only": True, "sections": ["movie", "show", "anime"], "color": "#e5a00d", "icon": "rv-plex"},
    {"id": "rt", "name": "Rotten Tomatoes", "url": "https://www.rottentomatoes.com/search?search={title}", "sections": ["movie", "show", "anime"], "color": "#fa320a", "icon": "rv-rt", "films": True},
    {"id": "anilist", "name": "AniList", "url": "https://anilist.co/review/editor/{anilist}", "sections": ["anime"], "color": "#02a9ff", "icon": "rv-anilist"},
]
DEFAULTS = {"movie": "imdb", "show": "imdb", "anime": "mal"}
MAX_CUSTOM = 12


def prefs(p):
    """The user's review buttons (from their preferences): every site with its sections, and the defaults."""
    r = (p or {}).get("review_buttons") or {}
    sec = r.get("sections") or {}
    out = []
    for b in BUILTIN:
        out.append(dict(b, builtin=True, sections=[s for s in sec.get(b["id"], b["sections"]) if s in SECTIONS]))
    for c in r.get("custom") or []:
        out.append(dict(c, builtin=False, color=c.get("color") or "#64748b"))
    marks = {b["id"] for b in BUILTIN if b.get("posted_only")}
    defaults = dict(DEFAULTS, **{k: v for k, v in (r.get("defaults") or {}).items() if k in SECTIONS and v not in marks})
    return {"buttons": out, "defaults": defaults}


def check_url(url):
    url = text(url).strip()
    if len(url) > 300 or not re.fullmatch(r"https?://[^\s\"'<>]+", url):
        raise ValueError("Use an address that starts with https:// (or http://)")
    bad = set(re.findall(r"\{([^}]*)\}", url)) - set(PLACEHOLDERS)
    if bad:
        raise ValueError("Unknown placeholder: {%s}. Use %s" % (sorted(bad)[0], ", ".join("{%s}" % x for x in PLACEHOLDERS)))
    return url


def save(p, data):
    """Validates and stores what Settings › Reviews sends: sections of each site, custom sites, defaults."""
    data = data if isinstance(data, dict) else {}
    cur = (p or {}).get("review_buttons") or {}
    out = {"sections": {}, "custom": [], "defaults": {}}
    custom = []
    for c in listing(data.get("custom") if "custom" in data else cur.get("custom"))[:MAX_CUSTOM]:
        if not isinstance(c, dict):
            continue
        name = str(c.get("name") or "").strip()[:30]
        if not name:
            raise ValueError("Give the site a name")
        custom.append({"id": c.get("id") if re.fullmatch(r"c[0-9a-f]{8}", str(c.get("id") or "")) else "c" + secrets.token_hex(4),
                       "name": name, "url": check_url(c.get("url")),
                       "sections": [s for s in listing(c.get("sections")) if isinstance(s, str) and s in SECTIONS]})
    out["custom"] = custom
    ids = {b["id"] for b in BUILTIN if not b.get("posted_only")} | {c["id"] for c in custom}
    sec = data.get("sections") if "sections" in data else cur.get("sections") or {}
    sec = sec if isinstance(sec, dict) else {}   # 0.8.7: a list or a number is no object (no server error)
    out["sections"] = {k: [s for s in v if isinstance(s, str) and s in SECTIONS] for k, v in sec.items() if k in {b["id"] for b in BUILTIN} and isinstance(v, list)}
    d = data.get("defaults") if "defaults" in data else cur.get("defaults") or {}
    d = d if isinstance(d, dict) else {}
    out["defaults"] = {k: v for k, v in d.items() if k in SECTIONS and isinstance(v, str) and v in ids}
    p["review_buttons"] = out
    return p


def section_of(item, show=None):
    if item.get("anime") or (show or {}).get("anime"):
        return "anime"
    return "movie" if item["level"] == "movie" else "show"


def fits(b, sec, level):
    """A site belongs to this title: its section is on, and a films-only site sees no anime series."""
    return sec in b["sections"] and not (sec == "anime" and b.get("films") and level != "movie")


def posted_sites(p, item=None, show=None):
    """The sites a review of this title can be marked as posted on (no address needed: only the name and the colour).
    Without a title: every site of the user, to read back marks already stored."""
    sec = section_of(item, show) if item else None
    return [{"id": b["id"], "name": b["name"], "color": b.get("color") or "#64748b"}
            for b in prefs(p)["buttons"] if sec is None or fits(b, sec, item["level"])]


def clean_posted(p, ids, item=None, show=None):
    """Only ids of the user's own sites that fit the title, each once, in the sites' order."""
    if not isinstance(ids, list):
        raise ValueError("Invalid sites")
    want = {str(x) for x in ids[:40]}
    return [s["id"] for s in posted_sites(p, item, show) if s["id"] in want]


def for_item(p, item, show=None, mal_id=0):
    """The review buttons of one title, the default first. A site is left out when its address needs an id the title lacks."""
    if item["level"] == "episode" and section_of(item, show) == "anime":
        mal_id = 0
    sec = section_of(item, show)
    conf = prefs(p)
    al = ""
    if mal_id:
        from .mal import load_ids
        al = str(load_ids(download=False).get("mal2al", {}).get(int(mal_id)) or "")
    vals = {"imdb": item.get("imdb") or ((show or {}).get("imdb") if item["level"] == "season" else ""),
            "tmdb": str(item.get("tmdb") or (show or {}).get("tmdb") or ""), "mal": str(mal_id or ""), "anilist": al,
            "title": item.get("show_title") or item.get("title") or "", "year": str(item.get("year") or ""),
            # built-in only (not in PLACEHOLDERS, so a custom address cannot use them)
            "kind": "movies" if item["level"] == "movie" else "shows",
            "show_imdb": item.get("imdb") if item["level"] in ("movie", "show") else (show or {}).get("imdb") or ""}
    out = []
    for b in conf["buttons"]:
        if b.get("posted_only") or not fits(b, sec, item["level"]):
            continue
        need = re.findall(r"\{(\w+)\}", b["url"])
        if any(not vals.get(n) for n in need):
            continue
        url = re.sub(r"\{(\w+)\}", lambda m: urllib.parse.quote(vals[m.group(1)], safe=""), b["url"])
        out.append({"id": b["id"], "name": b["name"], "url": url, "color": b.get("color") or "#64748b", "icon": b.get("icon") or ""})
    default = conf["defaults"].get(sec)
    if default not in {b["id"] for b in out}:   # a default stored before it became a Posted on mark only
        default = DEFAULTS.get(sec)
    out.sort(key=lambda b: b["id"] != default)
    return {"section": sec, "buttons": out}
