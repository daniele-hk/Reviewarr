"""More about a title or a person: awards and facts from Wikidata, budget and gross from TMDB, a full filmography.

Wikidata is free and needs no key; IMDb has no API (and its terms forbid copying its pages), so "Did you know"
is built from facts, not copied trivia. Everything is cached: the facts for 30 days, a filmography for 7.
"""
import json
import re
import threading
import time
import urllib.parse
import urllib.request

from . import netguard, tmdb
from .util import urlopen

UA = "Reviewarr/0.5 (self-hosted review journal)"
SPARQL = "https://query.wikidata.org/sparql"
# award received, nominated for, based on, filming location, narrative location, composer
PROPS = {"P166": "won", "P1411": "nominated", "P144": "based", "P915": "filmed", "P840": "set", "P86": "music"}


_wd_lock = threading.Lock()
_wd_last = [0.0]


def _sparql(q):
    """One query at a time, a little apart: the Wikidata query service throttles clients that hurry."""
    url = SPARQL + "?" + urllib.parse.urlencode({"query": q, "format": "json"})
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/sparql-results+json"})
    netguard.waits()
    with _wd_lock:
        wait = 1.5 - (time.time() - _wd_last[0])
        if wait > 0:
            time.sleep(wait)
        try:
            with urlopen(req, timeout=20) as r:
                return json.loads(r.read(4 * 1024 * 1024).decode("utf-8"))
        finally:
            _wd_last[0] = time.time()


def wikidata(imdb):
    """{'won': [...], 'nominated': [...], 'based': [...], 'filmed': [...], 'set': [...], 'music': [...]} for an IMDb id."""
    if not re.fullmatch(r"tt\d{5,12}", imdb or ""):
        return {}
    ck = "wd3:%s" % imdb   # 3: also the English Wikipedia article (0.5.4), for the trivia
    hit = tmdb._meta_get(ck, 30 * 86400)
    if hit is not None and "f" in hit:
        return hit["f"]
    # the regular Wikidata API (the query service throttles hard): find the item by its IMDb id, read its claims, then the names
    try:
        hits = _wapi(action="query", list="search", srsearch="haswbstatement:P345=%s" % imdb, srlimit=1).get("query", {}).get("search") or []
        if not hits:
            tmdb._meta_put(ck, {"f": {}})
            return {}
        qid = hits[0]["title"]
        ent = _wapi(action="wbgetentities", ids=qid, props="claims|sitelinks", sitefilter="enwiki").get("entities", {}).get(qid) or {}
        claims = ent.get("claims") or {}
        wiki = ((ent.get("sitelinks") or {}).get("enwiki") or {}).get("title") or ""
        vals = {}
        for p in PROPS:
            for c in claims.get(p) or []:
                v = ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value") or {}
                if isinstance(v, dict) and v.get("id"):
                    vals.setdefault(p, []).append(v["id"])
        # what the adaptation is based on: its kind (novel, comic...) and its authors
        src = {}
        if vals.get("P144"):
            ents = _wapi(action="wbgetentities", ids="|".join(vals["P144"][:3]), props="claims").get("entities") or {}
            for k, e in ents.items():
                cl = e.get("claims") or {}
                src[k] = {"kind": _item_ids(cl, "P31")[:3], "by": (_item_ids(cl, "P50") + _item_ids(cl, "P170"))[:3]}
        ids = list(dict.fromkeys([x for v in vals.values() for x in v] + [x for s in src.values() for x in s["kind"] + s["by"]]))[:50]
        labels = {}
        if ids:
            ents = _wapi(action="wbgetentities", ids="|".join(ids), props="labels", languages="en").get("entities") or {}
            labels = {k: ((e.get("labels") or {}).get("en") or {}).get("value") or "" for k, e in ents.items()}
    except Exception:  # noqa: BLE001
        return {}
    out = {}
    for p, lst in vals.items():
        names = [labels.get(x) for x in lst if labels.get(x)]
        if names:
            out[PROPS[p]] = list(dict.fromkeys(names))
    if wiki:
        out["wiki"] = wiki
    if src:
        out["sources"] = [{"name": labels.get(k, ""), "kind": [labels.get(x, "") for x in s["kind"]], "by": [labels.get(x) for x in s["by"] if labels.get(x)]}
                          for k, s in src.items() if labels.get(k)]
    tmdb._meta_put(ck, {"f": out})
    return out


def _item_ids(claims, p):
    out = []
    for c in claims.get(p) or []:
        v = ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if isinstance(v, dict) and v.get("id"):
            out.append(v["id"])
    return out


# the kind of a source, as Wikidata names it → how a sentence says it
_KIND = [("manga", "manga"), ("light novel", "light novel"), ("graphic novel", "graphic novel"), ("comic", "comic"), ("storyline", "comic storyline"),
         ("story arc", "comic storyline"), ("novella", "novella"), ("novel", "novel"), ("short story", "short story"), ("video game", "video game"),
         ("television series", "TV series"), ("anime", "anime"), ("film", "film"), ("musical", "musical"), ("play", "play"), ("fairy tale", "fairy tale"),
         ("poem", "poem"), ("memoir", "memoir"), ("literary work", "book"), ("written work", "book"), ("biography", "biography"), ("article", "article"), ("book", "book"), ("character", "character"),
         ("superhero", "character"), ("toy", "toy line"), ("board game", "board game"), ("legend", "legend"), ("myth", "myth")]


def _kind(labels):
    for lab in labels:
        lab = (lab or "").lower()
        for k, say in _KIND:
            if k in lab:
                return say
    return ""


def _based(s, title):
    """'Based on the Marvel comic storyline “Spider-Man: Brand New Day”.' and the like."""
    kind, by = _kind(s.get("kind") or []), s.get("by") or []
    who = (" by " + _and(by[:2])) if by else ""
    if kind == "character":
        return "Built around the character %s%s." % (s["name"], (", created by " + _and(by[:2])) if by else "")
    if kind:
        return "Adapted from the %s “%s”%s." % (kind, s["name"], who)
    return "Based on an earlier work, “%s”%s." % (s["name"], who)


def _wapi(**params):
    url = "https://www.wikidata.org/w/api.php?" + urllib.parse.urlencode(dict(params, format="json"))
    with urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=15) as r:
        return json.loads(r.read(4 * 1024 * 1024).decode("utf-8"))


def _awards(names, word):
    return [n for n in names if word in n]


def _and(xs):
    xs = list(xs)
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


def _money(v):
    return "$%.3g B" % (v / 1e9) if v >= 1e9 else "$%.3g M" % (v / 1e6) if v >= 1e6 else "$%s" % "{:,}".format(v)


def awards_line(f, show=False):
    """'2 Oscars · 6 nominations' (or Emmys for shows), '' when nothing is known."""
    word = "Emmy" if show else "Academy Award"
    won = _awards(f.get("won") or [], word)
    nom = set(_awards(f.get("nominated") or [], word)) | set(won)   # a win was a nomination too
    if not won and not nom:
        return ""
    name = "Emmy" if show else "Oscar"
    bits = []
    if won:
        bits.append("%d %s%s" % (len(won), name, "" if len(won) == 1 else "s"))
    if len(nom) > len(won):
        bits.append("%d nomination%s" % (len(nom), "" if len(nom) == 1 else "s"))
    return " · ".join(bits)


def _when(iso):
    import calendar
    return "%s %s" % (calendar.month_abbr[int(iso[5:7])], iso[:4]) if re.match(r"\d{4}-\d{2}", iso or "") else (iso or "")[:4]


def _count(n):
    return "%.1f M" % (n / 1e6) if n >= 1e6 else "{:,}".format(n)


def _anime_details(i):
    """From MyAnimeList: studio, source, when it aired, season, episodes, rank and popularity, members, age rating."""
    from . import mal
    mid = mal.mal_of(i)
    d = mal.cached(mid) if mid else None
    if mid and d is not None and "members" not in d:   # cached before 0.5.7: read it once more for the new fields
        try:
            d = mal.get(mid, refresh=True) or d
        except Exception:  # noqa: BLE001
            pass
    if not d:
        return []
    out = []
    if d.get("studios"):
        out.append(["Studio" if len(d["studios"]) == 1 else "Studios", ", ".join(d["studios"])])
    if d.get("source"):
        out.append(["Source", d["source"].replace("_", " ").capitalize().replace("Light novel", "Light novel").replace("Web manga", "Web manga")])
    if d.get("start"):
        end = d.get("end") or ""
        out.append(["Aired", _when(d["start"]) + (" – " + _when(end) if end and end[:7] != d["start"][:7] else " – ongoing" if d.get("status") == "currently_airing" else "")])
    if d.get("season"):
        out.append(["Season", d["season"]])
    # the length of one episode (the number of episodes belongs to a season, not to the whole show)
    if d.get("minutes"):
        out.append(["Length" if d.get("type") == "Movie" else "Episode length", "%d min" % d["minutes"]])
    rank = " · ".join(x for x in (("#%s by score" % d["rank"]) if d.get("rank") else "", ("#%s by popularity" % d["popularity"]) if d.get("popularity") else "") if x)
    if rank:
        out.append(["MAL ranking", rank])
    if d.get("age"):
        out.append(["Rated", d["age"]])
    return out


def _tv_details(i):
    """From TMDB: who created the show, its network, seasons and episodes, its status."""
    t = tmdb.tv_info(i.get("tmdb")) if i.get("tmdb") else {}
    out = []
    if t.get("created"):
        out.append(["Created by", ", ".join(t["created"])])
    if t.get("networks"):
        out.append(["Network", ", ".join(t["networks"])])
    if t.get("seasons"):
        out.append(["Seasons", "%d · %d episodes" % (t["seasons"], t.get("episodes") or 0) if t.get("episodes") else str(t["seasons"])])
    if t.get("first"):
        ended = t.get("status") in ("Ended", "Canceled")
        out.append(["Aired", _when(t["first"]) + (" – " + _when(t["last"]) if ended and t.get("last") else " – ongoing")])
    if t.get("status"):
        out.append(["Status", {"Returning Series": "Still running", "Canceled": "Cancelled"}.get(t["status"], t["status"])])
    return out


def _rated(cert, cs):
    return {"cert": cert, "cs": cs} if cert or cs else None


def made_rows(item, t, has_rated=False):
    """0.8.2 Details: Rated (US certification, Common Sense age from MDBList), Country, Language, Production.
    The certification and the age come from MDBList when it has them, else from TMDB; names from TMDB, else MDBList."""
    from . import mdblist, omdb
    mx = mdblist.facts_for(item) if mdblist.key() else {}
    out = []
    r = _rated(mx.get("cert") or t.get("cert_us") or t.get("rating_us") or omdb.entry(item).get("cert") or "", mx.get("cs"))
    if r and not has_rated:
        out.append(["Rated", r])
    countries = [c["name"] for c in t.get("countries") or [] if c.get("name")] or         [c.upper() if len(c) == 2 else c for c in mx.get("countries") or []]
    if countries:
        out.append(["Country", ", ".join(countries[:3])])
    langs = t.get("languages") or [c for c in mx.get("languages") or [] if len(c) > 2]
    if langs:
        out.append(["Language", ", ".join(langs[:3])])
    comp = t.get("companies") or mx.get("companies") or []
    if comp:
        out.append(["Production", ", ".join(comp[:3])])
    return out


REL_TYPES = (("Cinema", ("3", "2"), "cinema"), ("Digital", ("4",), "digital"), ("Disc", ("5",), "digital"))


def releases_row(item, regions):
    """["Releases", {"rel": [[label, day, country], ...]}] for a movie: each release in the user's country
    (Settings › Release dates), else in the movie's country of origin."""
    if item.get("level") != "movie" or not item.get("tmdb"):
        return None
    rel = tmdb.release_dates(item["tmdb"]) or {}
    origin = [c["iso"] for c in (tmdb.movie_info(item["tmdb"]) or {}).get("countries") or [] if c.get("iso")]
    lines = []
    for label, types, which in REL_TYPES:
        mine = (regions.get(which) or "").upper()
        for c in ([mine] if mine else []) + [o for o in origin if o != mine]:
            day = next((rel.get(c, {}).get(t) for t in types if rel.get(c, {}).get(t)), None)
            if day:
                lines.append([label, day, c])
                break
    return ["Releases", {"rel": lines}] if lines else None


def episode_rows(ep, show):
    """0.8.2 Details of an episode: when it aired, the network, the show's rating and status."""
    t = tmdb.tv_info(show.get("tmdb")) if show and show.get("tmdb") else {}
    out = []
    if ep.get("released"):
        aired = {"d": str(ep["released"])[:10]}
        from . import arr   # 0.8.19: with its time when Sonarr is connected and has the show
        at = arr.air_time(show, ep.get("season"), ep.get("episode"), aired["d"]) if show else ""
        if at:
            aired["t"] = at
        out.append(["Aired", aired])
    if t.get("networks"):
        out.append(["Network", ", ".join(t["networks"])])
    from . import mdblist
    mx = mdblist.facts_for(show) if show and mdblist.key() else {}
    r = _rated(mx.get("cert") or t.get("rating_us") or "", None)
    if r:
        out.append(["Rated", r])
    if t.get("status"):
        out.append(["Show status", {"Returning Series": "Still running", "Canceled": "Cancelled"}.get(t["status"], t["status"])])
    return out


def _warm(item):
    """0.8.18: a first visit asked TMDB, then Wikidata, then TMDB again, one after another (3 to 5 seconds in the
    0.8.17 performance report). Asked together, the page waits for the slowest only: every answer lands in the cache
    that item_extra and releases_row read right after. Errors are left to them (they ask again and handle them)."""
    tid, imdb = item.get("tmdb"), item.get("imdb") or ""
    jobs = []
    if tid:
        jobs += [(tmdb.tv_info, tid)] if item["level"] != "movie" else [(tmdb.movie_info, tid), (tmdb.release_dates, tid)]
    if imdb:
        jobs.append((wikidata, imdb))
    if len(jobs) < 2:
        return
    from concurrent.futures import ThreadPoolExecutor
    netguard.waits()
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        for fn, arg in jobs:
            pool.submit(fn, arg)


def item_extra(item, page=None):
    """Details and 'Did you know' facts for a title of the library (movie or show). page is the item whose page it is
    (a season of an anime has its own MyAnimeList entry)."""
    details, facts = [], []
    _warm(item)
    try:
        anime = bool(item.get("anime"))
        details += _anime_details(page or item) if anime else _tv_details(item) if item["level"] == "show" else []
    except Exception:  # noqa: BLE001  details are a bonus: never break the page
        pass
    show = item["level"] != "movie"
    info = {}
    if not show and item.get("tmdb"):
        try:
            info = tmdb.movie_info(item["tmdb"]) or {}
        except Exception:  # noqa: BLE001
            info = {}
    imdb = item.get("imdb") or info.get("imdb") or ""
    if info.get("writers"):
        details.append(["Writers", ", ".join(info["writers"][:3])])
    if info.get("actors"):
        details.append(["Stars", ", ".join(info["actors"][:3])])
    f = wikidata(imdb) if imdb else {}
    from . import omdb
    aw = omdb.awards_row(item) or awards_line(f, show)   # 0.8.19: OMDb when it has read the title, else Wikidata
    if aw:
        details.append(["Awards", "🏆 " + aw])
    try:
        details += made_rows(item, info if not show else (tmdb.tv_info(item.get("tmdb")) if item.get("tmdb") else {}),
                             has_rated=any(k == "Rated" for k, *_ in details))
    except Exception:  # noqa: BLE001  details are a bonus: never break the page
        pass
    b, g = info.get("budget"), info.get("revenue")
    if b:
        details.append(["Budget", _money(b) + " (estimated)"])
    if g:
        details.append(["Worldwide gross", _money(g)])
    # facts in plain sentences: the curious ones from Wikipedia first, then what Wikidata knows (3 to 5 in all);
    # budget and gross are not repeated here (they are in Details)
    word = "Emmy" if show else "Academy Award"
    won = _awards(f.get("won") or [], word)
    what = "show" if show else "film"
    head, tail = [], []
    if won:
        cats = [re.sub(r"^(Academy Award|Primetime Emmy Award) for ", "", w) for w in won]
        head.append("The %s won the %s for %s." % (what, "Emmy" if show else "Oscar", _and(cats[:4])) if len(cats) <= 4
                    else "The %s won %d %ss, among them %s." % (what, len(cats), "Emmy" if show else "Oscar", _and(cats[:3])))
    if f.get("sources"):
        head += [_based(s, item.get("title")) for s in f["sources"][:1]]
    elif f.get("based"):
        head.append("Based on an earlier work, “%s”." % "” and “".join(f["based"][:2]))
    others = [w for w in f.get("won") or [] if word not in w and any(k in w for k in ("Golden Globe", "BAFTA", "Palme", "Golden Lion", "Golden Bear", "César", "Saturn"))]
    if others:
        tail.append("It also won the %s." % _and(others[:3]))
    if f.get("filmed"):
        studios = [x for x in f["filmed"] if re.search(r"(?i)studio", x)][:2]
        places = [x for x in f["filmed"] if x not in studios][:3]
        tail.append("Shot on location in %s, and at %s." % (_and(places), _and(studios)) if places and studios
                    else "Shot on location in %s." % _and(places) if places else "Shot at %s." % _and(studios))
    # "set in Naruto World" says nothing: places named after the title, or made-up worlds, are left out
    title_words = {w for w in re.findall(r"[a-z]{4,}", (item.get("title") or "").lower())}
    places = [x for x in f.get("set") or [] if not (title_words & set(re.findall(r"[a-z]{4,}", x.lower())))
              and not re.search(r"(?i)\b(world|universe|fictional|realm|galaxy far)\b", x)]
    if places and places != f.get("filmed"):
        tail.append("The story is set in %s." % _and(places[:3]))
    if f.get("music"):
        tail.append("Music by %s." % _and(f["music"][:2]))
    wp = trivia(f.get("wiki"), imdb, skip={"music"} if f.get("music") else set()) if f.get("wiki") else []
    room = max(0, 5 - len(head))
    picked = wp[:max(0, room - min(len(tail), 2))] if wp else []
    facts = head + [{"x": s, "src": "Wikipedia"} for s in picked]
    facts += tail[:max(0, 5 - len(facts))]
    if len(facts) < 5 and len(picked) < len(wp):
        facts += [{"x": s, "src": "Wikipedia"} for s in wp[len(picked):len(picked) + 5 - len(facts)]]
    return {"details": details, "facts": facts[:5], "imdb": imdb, "wiki": f.get("wiki") or ""}


# sentences worth a "did you know": they tell something unusual. 0.8.5: a strong word is enough, the common ones
# ("first", "only", "wrote the"...) count only two together, so "The film was first screened at..." no longer passes
_STRONG = re.compile(r"\b(originally|initially|record|improvis\w*|cameo|turned down|declined|replaced|recast|auditioned|inspired by|"
                     r"reshoot\w*|stunts?|practical effects|real-life|secret\w*|youngest|oldest|longest|largest|banned|uncredited|"
                     r"nicknamed|ad-libbed|in character|trained|learned|refused|almost|nearly|accident\w*|injur\w*|rejected|"
                     r"fired|walked off|rewr\w+|scrapped|cut from|deleted scene|method acting)\b", re.I)
_WEAK = re.compile(r"\b(at first|first|only|never|actually|lost|weight|wrote the|was cast|on set|inspired|practical|highest-grossing)\b", re.I)
# what is not a curiosity even with a curious word: critics' opinions, release logistics, TV ratings, credits
_DULL = re.compile(r"\b(critics?|critical|praised|reviews?|reviewers|rotten tomatoes|metacritic|cinemascore|audiences polled|"
                   r"nielsen|million viewers|viewership|ratings share|premiered (?:at|on)|world premiere|release date|was scheduled|"
                   r"delayed|postponed|pushed back|distribution rights|to distribute|streaming|serves? as (?:an? )?(?:executive )?producers?|"
                   r"served as (?:an? )?(?:executive )?producers?|produced by|executive[- ]produc\w*|co-wrote the screenplay with|"
                   r"signed on to (?:direct|produce|star)|joined the cast|was announced|were announced|in talks)\b", re.I)
# "Alex Saks, Marc Provissiero, Naomi Odenkirk, and..." is a list of credits, not a story
_NAME_LIST = re.compile(r"\b[A-Z][\w'.-]+ [A-Z][\w'.-]+(?:,| and\b)")


def _curious(s):
    """A strong word, or two different common ones."""
    return bool(_STRONG.search(s)) or len({m.lower() for m in _WEAK.findall(s)}) >= 2


def _dull(s):
    return bool(_DULL.search(s)) or len(_NAME_LIST.findall(s)) >= 3


_SECTIONS = re.compile(r"production|development|casting|filming|pre-production|post-production|writing|design|effects|music|"
                       r"soundtrack|release|marketing|legacy|themes|background", re.I)   # 0.8.5: no Reception (opinions)


# a sentence that leans on the one before it is not a "did you know"
_LEANS = re.compile(r"^(however|but|and|or|so|also|additionally|furthermore|moreover|meanwhile|instead|later|then|thus|therefore|"
                    r"as a result|in addition|in turn|despite|this|these|that|those|it|its|he|she|they|his|her|their|"
                    r"him|them|both|the two|the latter|the former|afterwards|afterward|subsequently|similarly|likewise|nevertheless|"
                    r"still|yet|although|though|consequently|here|there|such|another|other|other than|the same|again|eventually)\b", re.I)
_ABBR = re.compile(r"(\b[A-Z]|\b(?:Mr|Mrs|Ms|Dr|Jr|Sr|St|Mt|vs|etc|No|Vol|Inc|Ltd|Co|Corp|U\.S|U\.K))\.$")


def _sentences(text):
    """Sentences of a paragraph; "Mark L. Smith" or "Dr. Strange" do not end a sentence."""
    out = []
    for part in re.split(r"(?<=[.!?])\s+(?=[A-Z\"“])", text):
        if out and _ABBR.search(out[-1]):
            out[-1] += " " + part
        else:
            out.append(part)
    return [s.strip() for s in out if s.strip()]


def _standalone(s):
    """Starts with a capital, does not refer back to what came before, no half-sentences joined by a semicolon."""
    lead = " ".join(s.split()[:7])   # "...these comments", "the decision" early in a sentence point back at the one before
    if re.search(r"\b(these|those|this|that|such|the) (comments?|remarks?|reports?|changes?|decision|plans?|news|move|issues?|claims?)\b", lead, re.I):
        return False
    return s[:1].isupper() and not _LEANS.match(s) and ";" not in s and not re.match(r"^[A-Z][a-z]+ and [A-Z]", s) \
        and s.count("(") == s.count(")") and s.count("\"") % 2 == 0


# one curiosity per subject, so five facts are not five ways to say the same thing
_TOPICS = [("music", r"\b(score|soundtrack|music|composer|composed|song|theme song)\b"), ("cast", r"\b(cast|casting|role|actor|actress|audition\w*|played|voice)\b"),
           ("shoot", r"\b(filmed|filming|shot|shooting|location|set in|stunts?|on set|studio)\b"), ("story", r"\b(script|screenplay|written|wrote|novel|manga|adapt\w*|story)\b"),
           ("money", r"\b(box office|grossed|record|highest-grossing|opening weekend)\b"), ("effects", r"\b(effects|cgi|visual|animation|animated|design\w*)\b")]
# a product coming out is not a curiosity
_PRODUCT = re.compile(r"\b(soundtrack album|original soundtrack|tracks?\b|album|dvd|blu-ray|box set|available for sale|was released on|were released|merchandise|"
                      r"video game|trading cards?|light novel volumes?)\b", re.I)


def _topic(s):
    return next((k for k, rx in _TOPICS if re.search(rx, s, re.I)), "other")


def trivia(title, imdb="", skip=frozenset()):
    """Up to 5 curious sentences from the English Wikipedia article (production, casting, filming...), word for word.
    Wikipedia text is free to reuse (CC BY-SA) with its source. Cached 30 days."""
    ck = "wp4:%s" % (imdb or title)   # 3: one per subject, no products (0.5.6); 4: strong and common words, nothing dull (0.8.5)
    hit = tmdb._meta_get(ck, 30 * 86400)
    if hit is not None:
        return [x["s"] for x in hit.get("s") or [] if x["t"] not in skip]
    try:
        url = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode({"action": "query", "prop": "extracts", "explaintext": 1, "redirects": 1,
                                                                             "titles": title, "format": "json", "formatversion": 2})
        with urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=15) as r:
            pages = (json.loads(r.read(3 * 1024 * 1024).decode("utf-8")).get("query") or {}).get("pages") or []
        text = (pages[0] if pages else {}).get("extract") or ""
    except Exception:  # noqa: BLE001
        return []   # not cached: try again next time
    out, keep, bonus = [], False, 0
    for line in text.split("\n"):
        line = line.strip()
        # a heading is short, with 2 to 6 "=": a long run of "=" made this regex cubic (audit 0.7.0)
        m = re.match(r"^(={2,6})\s*([^=]{1,200}?)\s*={2,6}$", line) if len(line) <= 220 else None
        if m:
            keep = bool(_SECTIONS.search(m.group(2))) and not re.search(r"box office|accolades|awards|cast$", m.group(2), re.I)
            # what happened while making it is the best trivia; music and release sections the least
            bonus = 1 if re.search(r"production|development|casting|filming|writing|pre-production|effects", m.group(2), re.I) \
                else -1 if re.search(r"music|soundtrack|release|marketing|home media", m.group(2), re.I) else 0
            continue
        if not keep:
            continue
        for s in _sentences(line):
            if not (70 <= len(s) <= 260) or not _curious(s) or re.search(r"\bgrossed\b|\bbudget of\b|\$\d", s) or s.endswith(":") \
                    or not _standalone(s) or _PRODUCT.search(s) or _dull(s):
                continue
            score = 2 * len(_STRONG.findall(s)) + len(_WEAK.findall(s)) + (1 if re.search(r"\d", s) else 0) + bonus
            out.append((score, len(out), s))
    best, used = [], set()
    for score, pos, s in sorted(out, key=lambda x: (-x[0], x[1])):
        tp = _topic(s)
        if tp != "other" and tp in used:
            continue
        used.add(tp)
        best.append((score, pos, s))
        if len(best) >= 5:
            break
    sents = [{"s": s, "t": _topic(s)} for _, _, s in sorted(best, key=lambda x: x[1])]
    tmdb._meta_put(ck, {"s": sents})
    return [x["s"] for x in sents if x["t"] not in skip]


# --------------------------------------------------------------------------
# A person's full filmography (TMDB)
# --------------------------------------------------------------------------
ROLES = (("Director", "Director"), ("Writer", "Writing"), ("Producer", "Production"))


def person_full(name):
    """{'id', 'name', 'photo', 'bio', 'born', 'place', 'dept', 'credits': {role: [...]}} or {} (cached 7 days)."""
    p = tmdb.person_search(name)
    if not p:
        return {}
    ck = "pfull:%s" % p["id"]
    hit = tmdb._meta_get(ck, 7 * 86400)
    if hit and hit.get("p"):
        return hit["p"]
    try:
        d = tmdb.tmdb_get("/person/%s" % int(p["id"]), language="en-US", append_to_response="combined_credits,external_ids")
    except Exception:  # noqa: BLE001
        return {}
    cc = d.get("combined_credits") or {}

    def row(c, role):
        mt = c.get("media_type")
        date = c.get("release_date") or c.get("first_air_date") or ""
        return {"tmdb": c.get("id"), "kind": "tv" if mt == "tv" else "movie", "title": c.get("title") or c.get("name") or "",
                "year": date[:4], "date": date, "poster": c.get("poster_path") or "", "role": role, "votes": c.get("vote_count") or 0}
    credits = {"Actor": []}
    seen = {"Actor": set()}
    for c in cc.get("cast") or []:
        if c.get("media_type") == "tv" and (c.get("episode_count") or 0) < 2 and not c.get("character"):
            continue
        if any(g in (c.get("genre_ids") or []) for g in (10763, 10767)):   # news and talk shows are not filmography
            continue
        if c.get("id") in seen["Actor"]:
            continue
        seen["Actor"].add(c.get("id"))
        credits["Actor"].append(row(c, c.get("character") or ""))
    for c in cc.get("crew") or []:
        for role, dept in ROLES:
            if (role == "Director" and c.get("job") == "Director") or (role != "Director" and c.get("department") == dept
                                                                      and (role != "Producer" or c.get("job") in ("Producer", "Executive Producer"))):
                lst, s = credits.setdefault(role, []), seen.setdefault(role, set())
                if c.get("id") not in s:
                    s.add(c.get("id"))
                    lst.append(row(c, c.get("job") or ""))
    for k in credits:
        credits[k].sort(key=lambda r: r["date"] or "9999", reverse=True)
    out = {"id": p["id"], "name": d.get("name") or p["name"], "photo": d.get("profile_path") or p.get("photo") or "",
           "bio": (d.get("biography") or "")[:1500], "born": d.get("birthday") or "", "died": d.get("deathday") or "",
           "place": d.get("place_of_birth") or "", "dept": d.get("known_for_department") or "",
           "imdb": (d.get("external_ids") or {}).get("imdb_id") or d.get("imdb_id") or "",
           "credits": {k: v for k, v in credits.items() if v}}
    tmdb._meta_put(ck, {"p": out})
    return out
