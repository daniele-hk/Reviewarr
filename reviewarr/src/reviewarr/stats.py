"""Statistics dashboard and the monthly summary on Home.

Plays come from Tautulli when available (every viewing), otherwise from the media server (last watch date only).
Anime movies count as movies and anime series as shows."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

from .db import review_rows
from .library import personal, plex_eps_seen, plex_watched, plex_watched_at, server_account  # whose viewing data: see library._view
from .library import genres_of, img_url, lib, status_of
from .tautulli import NOBODY, plays_count, plays_rows, tautulli_users

PARTS = (("Morning", 6, 12), ("Afternoon", 12, 18), ("Evening", 18, 24), ("Night", 0, 6))


def score_fn(reviews):
    sa = server_account()   # 0.8.14: once per page, not once per title (52k calls on a big history)

    def score(i):
        r = reviews.get(i["ref"]) if i else None
        # the library's rating is the Plex account of the server (the admin's): only for those who may see it (audit 0.7.0)
        v = r["rating"] if r and r["rating"] is not None else (i.get("rating") if i and sa else None)
        return float(v) if v is not None else None
    return score


_plays_cache = {"hit": (None, None)}   # (key, plays) in ONE value: two requests never mix a key and plays


def _plays_stamp():
    """What changes when the viewing history changes (a play added, removed, finished later, hidden as a copy)."""
    from contextlib import closing
    from .tautulli import hdb
    with closing(hdb()) as c:
        return tuple(c.execute("SELECT COUNT(*), MAX(row_id), MAX(started), TOTAL(watched), TOTAL(dup), TOTAL(part), TOTAL(duration), TOTAL(real) FROM plays").fetchone())


def _local(ts):
    return datetime.fromtimestamp(ts, timezone.utc).astimezone()


def collect_plays(uid="", since=0):
    """[{dt, kind (movie|show), top (key of the movie or show), ep, secs}] from the viewing history (0.8.13: the plays
    Reviewarr recorded itself, and Tracearr's or Tautulli's), else from the library's watched dates.
    since (0.9.9): the plays before that time are not needed (they may be there all the same)."""
    out = []
    use = bool(plays_count() and uid != NOBODY)
    ck = None
    if use:   # 0.8.14: the plays read and turned into dates once, until the history or the library changes
        try:
            ck = (uid, _plays_stamp(), id(lib.get("items")), len(lib.get("items") or {}), str(datetime.now().astimezone().tzinfo))
        except Exception:  # noqa: BLE001
            ck = None
        key, val = _plays_cache["hit"]
        if ck is not None and key == ck:
            return list(val), "tautulli"
    rows = plays_rows(uid, since) if use and since else []   # only a part: not kept for the other pages
    if rows:
        ck = None
    elif use:
        rows = plays_rows(uid)
    if rows:
        items = lib.get("items") or {}
        for r in rows:
            if not r["started"]:
                continue
            kind = "movie" if r["media_type"] == "movie" else "show"
            top = r["rating_key"] if kind == "movie" else r["grand_key"]
            if not top and kind == "show":   # 0.8.13: a play that came without its show: the library's, else its name
                top = (items.get(r["rating_key"]) or {}).get("show_key") or ("name:" + r["show_title"] if r["show_title"] else "")
            if not top and kind == "movie":
                top = "name:" + r["title"] if r["title"] else ""
            if top:
                out.append({"dt": _local(r["started"]), "kind": kind, "top": top, "ep": r["rating_key"], "secs": r["duration"] or 0,
                            "label": r["title"] if kind == "movie" else (r["show_title"] or r["title"]),
                            "device": r.get("device") or "", "server": r.get("server") or "",   # 0.8.10: Tracearr only
                            "part": r.get("part") or 0})   # 0.9.0: goes on with a view already counted: its time counts, not a view more
        if ck is not None:
            _plays_cache["hit"] = (ck, out)
        return list(out), "tautulli"
    if not personal():   # the library's watched marks are the admin's account: nothing of theirs here
        return out, "none"
    for i in lib["items"].values():
        if not plex_watched(i) or not plex_watched_at(i) or i["level"] not in ("movie", "episode"):
            continue
        try:
            dt = datetime.fromisoformat(plex_watched_at(i)).astimezone()
        except ValueError:
            continue
        if i["level"] == "movie":
            out.append({"dt": dt, "kind": "movie", "top": i["key"], "ep": i["key"], "secs": (i.get("minutes") or 0) * 60, "label": i["title"]})
        elif i.get("show_key"):
            out.append({"dt": dt, "kind": "show", "top": i["show_key"], "ep": i["key"], "secs": 0, "label": i.get("show_title", "")})
    with_eps = {p["top"] for p in out if p["kind"] == "show"}
    for i in lib["items"].values():   # library scanned without episodes: the show's own last watch date
        if i["level"] == "show" and i["key"] not in with_eps and plex_watched_at(i) and (plex_eps_seen(i) or plex_watched(i)):
            try:
                dt = datetime.fromisoformat(plex_watched_at(i)).astimezone()
            except ValueError:
                continue
            out.append({"dt": dt, "kind": "show", "top": i["key"], "ep": i["key"], "secs": 0, "label": i["title"]})
    return out, "plex"


def _label(top, plays):
    i = lib["items"].get(top)
    return i["label"] if i else plays[0]["label"]


def _streak_now(days, today=None):
    """0.8.10: the days in a row up to today (or up to yesterday, while today has no play yet); 0 when broken."""
    today = today or date.today()
    have = set(days)
    d = today if today in have else today - timedelta(days=1)
    n = 0
    while d in have:
        n, d = n + 1, d - timedelta(days=1)
    return n


def _streak(days):
    best = cur = 0
    prev = None
    for d in sorted(days):
        cur = cur + 1 if prev and (d - prev).days == 1 else 1
        best = max(best, cur)
        prev = d
    return best


def _fmt_dur(secs):
    m = int(round(secs / 60))
    return "%d h %02d min" % (m // 60, m % 60) if m >= 60 else "%d min" % m


def _in(period, dt):
    return period == "all" or dt.year == int(period)


def _watched_titles(tops, period):
    """0.8.14: the titles of the period for Your people: those with plays, and those you marked watched (on your
    servers or in Reviewarr) without a play read, by the date of the mark (no date: only in All)."""
    from .library import plex_watched_at, status_of
    out = dict(tops)
    for k, i in lib["items"].items():
        if k in out or i.get("level") not in ("movie", "show") or i.get("external") or status_of(i) == "unwatched":
            continue
        if period == "all" or (plex_watched_at(i) or "")[:4] == period:
            out[k] = i
    return out


def dashboard(who, period="", uid=""):
    reviews = {r["ref"]: r for r in review_rows(who)}
    score = score_fn(reviews)
    plays, source = collect_plays(uid)
    from .diary import own_plays
    plays = own_plays(plays, who, uid)   # 0.9.1: the views marked by hand (the cinema) count too
    years = sorted({p["dt"].year for p in plays}, reverse=True)
    if period != "all" and (not period or not period.isdigit()):
        period = str(years[0]) if years else str(date.today().year)   # opens on the last year with something watched
    if years and date.today().year not in years:   # 0.9.9: the new year has its pill from the first of January, before the first play
        years = sorted(years + [date.today().year], reverse=True)
    sel = [p for p in plays if _in(period, p["dt"])]
    by_top = defaultdict(list)
    for p in sel:
        by_top[p["top"]].append(p)
    from . import manual
    mine = manual.items(who)
    tops = {k: lib["items"].get(k) or (mine.get(k) if manual.KEY_RE.fullmatch(str(k)) else None) for k in by_top}
    movies = [k for k, v in by_top.items() if v[0]["kind"] == "movie"]
    shows = [k for k, v in by_top.items() if v[0]["kind"] == "show"]
    days = {p["dt"].date() for p in sel}
    secs = sum(p["secs"] for p in sel)
    told = {k: r for k, r in reviews.items() if r["told"]}   # 0.9.6: ratings count in the averages, only words count as reviews
    rv_period = [r for r in told.values() if r["created"] and (period == "all" or r["created"][:4] == period)]
    scored = [(k, score(i)) for k, i in tops.items() if i and score(i) is not None]

    def of(rows):
        return {"titles": len({p["top"] for p in rows}), "hours": round(sum(p["secs"] for p in rows) / 3600, 1),
                "episodes": len({p["ep"] for p in rows if p["kind"] == "show"})}
    prev = same = None
    if period != "all":
        before = [p for p in plays if p["dt"].year == int(period) - 1]
        prev, today = of(before), date.today()
        if period == str(today.year) and before:   # 0.9.9: the running year also against the same days of the year before, from 1 January to today
            same = dict(of([p for p in before if (p["dt"].month, p["dt"].day) <= (today.month, today.day)]),
                        day="%d-%02d-%02d" % (today.year - 1, today.month, 28 if (today.month, today.day) == (2, 29) else today.day))
    kpis = {"titles": len(by_top), "movies": len(movies), "shows": len(shows), "hours": round(secs / 3600, 1),
            "episodes": len({p["ep"] for p in sel if p["kind"] == "show"}), "reviews": len(rv_period),
            "avg": round(sum(s for _, s in scored) / len(scored), 1) if scored else None, "streak": _streak(days), "streak_now": _streak_now(days) if period in ("all", str(date.today().year)) else None,   # 0.9.9: a year counts from its own 1 January; a year that is over has no streak of today
            "prev": prev, "same": same}

    # heatmap: one cell per day of the year (or the last 365 days for "all time")
    if period == "all":
        end = date.today(); start = end - timedelta(days=364)
        heat_src = [p for p in plays if start <= p["dt"].date() <= end]
    else:
        start, end = date(int(period), 1, 1), date(int(period), 12, 31)
        heat_src = sel
    per_day = defaultdict(lambda: {"m": set(), "s": set()})
    for p in heat_src:
        per_day[p["dt"].date()]["m" if p["kind"] == "movie" else "s"].add(p["top"])
    heat = []
    for d, v in sorted(per_day.items()):
        names = [_label(k, by_top.get(k) or [{"label": "?"}]) for k in sorted(v["m"]) + sorted(v["s"])]   # sorted: the same order after a restart
        heat.append({"d": d.isoformat(), "m": len(v["m"]), "s": len(v["s"]), "t": names[:6]})

    # watch time per month (a year) or per year (all time)
    buckets = {}
    for p in sel:
        b = p["dt"].year if period == "all" else p["dt"].month
        t = buckets.setdefault(b, {"ms": 0, "ss": 0, "movies": set(), "eps": set()})
        if p["kind"] == "movie":
            t["ms"] += p["secs"]; t["movies"].add(p["top"])
        else:
            t["ss"] += p["secs"]; t["eps"].add(p["ep"])
    keys = sorted(buckets) if period == "all" else range(1, 13)
    months = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
    timeline = []
    for b in keys:
        t = buckets.get(b) or {"ms": 0, "ss": 0, "movies": set(), "eps": set()}
        timeline.append({"label": str(b) if period == "all" else "JFMAMJJASOND"[b - 1], "name": str(b) if period == "all" else months[b - 1],
                         "hours": round((t["ms"] + t["ss"]) / 3600, 1), "movies": len(t["movies"]), "episodes": len(t["eps"]),
                         "movie_hours": round(t["ms"] / 3600, 1), "episode_hours": round(t["ss"] / 3600, 1)})

    watch = _watch_series(plays, told, period)   # 0.8.10: Watch time with its own range

    # your ratings vs the IMDb audience, hot takes
    pairs = []
    for k, i in tops.items():
        s = score(i) if i else None
        aud = ((i or {}).get("aud") or {}).get("imdb")
        if s is not None and aud is not None:
            pairs.append((k, s, float(aud)))
    mine, imdb = [0] * 10, [0] * 10
    for _, s, a in pairs:
        mine[min(10, max(1, int(s + .5))) - 1] += 1
        imdb[min(10, max(1, int(a + .5))) - 1] += 1
    vs = {"mine": mine, "imdb": imdb, "n": len(pairs), "diff": round(sum(s - a for _, s, a in pairs) / len(pairs), 1) if pairs else None}
    hot = sorted(pairs, key=lambda x: -abs(x[1] - x[2]))[:20]
    hot_takes = [{"key": k, "label": lib["items"][k]["label"], "poster": img_url(lib["items"][k]), "mine": s, "imdb": a,
                  "rtitle": (reviews.get(lib["items"][k]["ref"]) or {}).get("title") or ""} for k, s, a in hot if abs(s - a) >= 1]

    # genres: how much and how you rate them
    gcount, gscore = Counter(), defaultdict(list)
    for k, i in tops.items():
        if not i:
            continue
        for g in genres_of(i):
            gcount[g] += 1
            if score(i) is not None:
                gscore[g].append(score(i))
    genres = [{"name": g, "n": n, "avg": round(sum(gscore[g]) / len(gscore[g]), 1) if gscore[g] else None} for g, n in gcount.most_common(8)]

    # habits: part of the day, weekdays (for the sentence)
    parts = Counter()
    week = [0] * 7
    for p in sel:
        h = p["dt"].hour
        if not p.get("dateonly"):
            parts[next(n for n, a, b in PARTS if a <= h < b)] += 1
        week[p["dt"].weekday()] += 1
    total = sum(parts.values()) or 1
    pct = {n: round(100 * parts[n] / total) for n, _, _ in PARTS}
    top_part = max(pct, key=pct.get) if sel else ""
    habits = {"parts": [{"name": n, "pct": pct[n], "n": parts[n]} for n, _, _ in PARTS], "week": week, "precise": source == "tautulli",
              "top_part": top_part, "best_day": WEEKDAYS[week.index(max(week))] if sel else "", "best_day_n": max(week) if sel else 0,
              "quiet_day": WEEKDAYS[week.index(min(week))] if sel else "", "weekend": round(100 * (week[5] + week[6]) / (sum(week) or 1))}

    servers = _shares(sel, "server")   # 0.8.10 (Tracearr): the servers of the period (devices: not shown)
    facts = _facts(sel, by_top, tops, gcount, gscore, period, source, score, reviews, plays, pairs)

    def poster_row(rows):
        return [{"key": k, "label": tops[k]["label"], "title": tops[k]["title"], "poster": img_url(tops[k]), "score": s,
                 "reviewed": tops[k]["ref"] in told} for k, s in rows]
    aud = lambda k: float(((tops[k] or {}).get("aud") or {}).get("imdb") or 0)  # noqa: E731
    top_rated = poster_row(sorted(scored, key=lambda x: (-x[1], -aud(x[0])))[:30])
    lowest = poster_row([x for x in sorted(scored, key=lambda x: (x[1], aud(x[0]))) if x[0] not in {t["key"] for t in top_rated[:10]}][:15])

    # review habits (four gauges and a few numbers)
    from .ai import ai_prefs
    pr = ai_prefs(who)
    reviewed_tops = [k for k, i in tops.items() if i and i["ref"] in told]
    lengths = [len(r["body"] or "") for r in rv_period]
    per_rday = Counter((r["created"] or "")[:10] for r in rv_period)
    in_target = [n for n in lengths if pr["min_chars"] <= n <= pr["max_chars"]]
    delays = []
    for k in reviewed_tops:
        r = reviews[tops[k]["ref"]]
        try:
            created = datetime.fromisoformat(r["created"])
        except (TypeError, ValueError):
            continue
        before = [p["dt"] for p in by_top[k] if p["dt"] <= created]
        if before:
            delays.append((created - max(before)).total_seconds() / 86400)
    review_habits = {"coverage": round(100 * len(reviewed_tops) / len(by_top)) if by_top else 0, "count": len(rv_period),
                     "avg_len": round(sum(lengths) / len(lengths)) if lengths else 0,
                     "words": sum(len((r["body"] or "").split()) for r in rv_period), "best_day": max(per_rday.values()) if per_rday else 0,
                     "in_target": round(100 * len(in_target) / len(lengths)) if lengths else 0,
                     "delay": round(sum(delays) / len(delays), 1) if delays else None,
                     "rated": round(100 * len(scored) / len(by_top)) if by_top else 0}

    people = {"Director": Counter(), "Actor": Counter()}
    pscore, ptitles = defaultdict(list), defaultdict(list)
    seen = _watched_titles(tops, period) if not uid else tops   # 0.8.14: your marks count too, not only the plays
    for k, i in seen.items():
        if not i:
            continue
        for role, names in (("Director", i.get("directors") or []), ("Actor", i.get("actors") or [])):
            for n in names:
                people[role][n] += 1
                ptitles[(n, role)].append(k)
                if score(i) is not None:
                    pscore[(n, role)].append(score(i))

    def person(n, role, c):
        ks = ptitles[(n, role)]
        best = max(ks, key=lambda k: (score(seen[k]) or 0))
        return {"name": n, "role": role, "n": c, "avg": round(sum(pscore[(n, role)]) / len(pscore[(n, role)]), 1) if pscore[(n, role)] else None,
                "best": seen[best]["title"], "best_score": score(seen[best]), "best_key": best,
                "backdrop": img_url(seen[best], "backdrop"),
                "titles": [{"key": k, "title": seen[k]["title"], "poster": img_url(seen[k])} for k in ks[:5]]}
    your_people = {role: [person(n, role, c) for n, c in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0])) if c >= 2][:6]
                   for role, cnt in people.items()}

    about = merge_curiosities(_about_cached(who, uid, plays, reviews, score, source) + _own_cards(who) + _tracearr_cards(uid), facts)
    habits["finish"] = _finish(uid, period) if uid != NOBODY else None   # 0.8.10 v55 B1 (Tracearr)
    hours = [0] * 24
    for p in sel:
        hours[p["dt"].hour] += 0 if p.get("dateonly") else 1
    habits["hours"] = hours if any(hours) else []
    return dict(period=period, years=years, source=source, kpis=kpis, about=about, heat={"start": start.isoformat(), "end": end.isoformat(), "days": heat},
                timeline=timeline, vs=vs, hot_takes=hot_takes, genres=genres, habits=habits, facts=facts, top_rated=top_rated,
                lowest=lowest, review_habits=review_habits, people=your_people, users=tautulli_users() if source == "tautulli" else [],
                user=uid, today=date.today().isoformat(), servers=servers, watch=watch, history=_history_name() if source == "tautulli" else "")


def _watch_series(plays, reviews, period):
    """The days of Watch time: [{d, m, s, a (hours of movies, shows, anime), mt, st, at (a few titles), mk (movie keys),
    ne, na (episodes), r (titles reviewed that day)}] for the last 371 days (or the chosen past year), and the hours of
    every month of all time. A play without a duration counts as the movie's length, or 45 minutes an episode."""
    today = date.today()
    past = period.isdigit() and int(period) < today.year
    lo, hi = (date(int(period), 1, 1), date(int(period), 12, 31)) if past else (today - timedelta(days=370), today)
    items = lib["items"]
    days, months, weeks = {}, {}, {}
    all_movies, tot = set(), {"ne": 0, "na": 0, "r": 0}

    def bucket(store, k):
        return store.setdefault(k, {"k": k, "m": 0.0, "s": 0.0, "a": 0.0, "mk": set(), "ne": 0, "na": 0, "r": 0})
    for p in plays:
        top = items.get(p["top"]) or {}
        kind = "a" if top.get("anime") else "m" if p["kind"] == "movie" else "s"
        secs = p["secs"] or ((top.get("minutes") or 0) * 60 if p["kind"] == "movie" else 2700)
        wk = (p["dt"].date() - timedelta(days=p["dt"].weekday())).isoformat()   # the Monday of its week
        for b in (bucket(months, "%04d-%02d" % (p["dt"].year, p["dt"].month)), bucket(weeks, wk)):
            b[kind] += secs / 3600
            if p["kind"] == "movie":
                b["mk"].add(p["top"])
            else:
                b["na" if kind == "a" else "ne"] += 1
        if p["kind"] == "movie":
            all_movies.add(p["top"])
        else:
            tot["na" if kind == "a" else "ne"] += 1
        d = p["dt"].date()
        if not lo <= d <= hi:
            continue
        x = days.setdefault(d, {"d": d.isoformat(), "m": 0.0, "s": 0.0, "a": 0.0, "mt": [], "st": [], "at": [], "mk": [], "ne": 0, "na": 0, "r": []})
        x[kind] += secs / 3600
        label = p.get("label") or top.get("title") or ""
        if label and label not in x[kind + "t"] and len(x[kind + "t"]) < 4:
            x[kind + "t"].append(label)
        if p["kind"] == "movie":
            if p["top"] not in x["mk"]:
                x["mk"].append(p["top"])
        elif kind == "a":
            x["na"] += 1
        else:
            x["ne"] += 1
    by_ref = {i["ref"]: i for i in items.values() if i.get("ref")}
    for r in reviews.values():
        try:
            d = datetime.fromisoformat(r["created"]).date()
        except (TypeError, ValueError, KeyError):
            continue
        tot["r"] += 1
        bucket(months, d.strftime("%Y-%m"))["r"] += 1
        bucket(weeks, (d - timedelta(days=d.weekday())).isoformat())["r"] += 1
        if lo <= d <= hi:
            x = days.setdefault(d, {"d": d.isoformat(), "m": 0.0, "s": 0.0, "a": 0.0, "mt": [], "st": [], "at": [], "mk": [], "ne": 0, "na": 0, "r": []})
            name = (by_ref.get(r["ref"]) or {}).get("title") or r.get("title") or ""
            if name and len(x["r"]) < 4:
                x["r"].append(name)
    for x in list(days.values()) + list(months.values()) + list(weeks.values()):
        for k in "msa":
            x[k] = round(x[k], 2)
        if isinstance(x.get("mk"), set):
            x["mk"] = len(x["mk"])   # weeks and months: how many movies
    return {"days": [days[d] for d in sorted(days)], "months": [months[m] for m in sorted(months)], "weeks": [weeks[w] for w in sorted(weeks)],
            "totals": dict(tot, movies=len(all_movies)), "from": lo.isoformat(), "to": hi.isoformat(), "past": past}


def _tracearr_cards(uid):
    from . import tracearr
    if uid == NOBODY:
        return []
    try:
        return [{"group": GROUPS[1], "icon": "🎬", "title": t, "text": x} for t, x in tracearr.curiosities(uid)]
    except Exception:  # noqa: BLE001  never break the page for a curiosity
        return []


def _finish(uid, period):
    from . import tracearr
    since, until = 0, None
    if period and period.isdigit():
        since, until = int(datetime(int(period), 1, 1).timestamp()), int(datetime(int(period) + 1, 1, 1).timestamp())
    try:
        return tracearr.finish_split(uid, since, until)
    except Exception:  # noqa: BLE001
        return None


def _shares(sel, field, top=6):
    """[{name, n, pct}] of the plays by device or server, the biggest first (the rest as "Other"); [] without that data."""
    cnt = defaultdict(int)
    for p in sel:
        if p.get(field):
            cnt[p[field]] += 1
    total = sum(cnt.values())
    if not total:
        return []
    rows = sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))
    out = [{"name": n, "n": c, "pct": round(100 * c / total)} for n, c in rows[:top]]
    rest = sum(c for _, c in rows[top:])
    if rest:
        out.append({"name": "Other", "n": rest, "pct": round(100 * rest / total)})
    return out


def _history_name():
    from .tracearr import source
    ext = {"tracearr": "Tracearr", "tautulli": "Tautulli"}.get(source(), "")
    return "Reviewarr" + (" and " + ext if ext else "")   # 0.8.13: Reviewarr records plays itself (playlog.py)


WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _facts(sel, by_top, tops, gcount, gscore, period, source, score, reviews, plays, pairs):
    """A large pool of curiosities: the page shows three at a time, picked at random."""
    f = []
    if not sel:
        return f
    add = lambda icon, value, label: f.append({"icon": icon, "value": value, "label": label})  # noqa: E731
    yr = "on record" if period == "all" else "this year" if period == str(date.today().year) else "in %s" % period
    num = lambda n, word: "%d %s%s" % (n, word, "" if n == 1 else "s")  # noqa: E731
    # 0.9.9: on the first days of a year nothing is "the most" yet: a count of one tells nothing
    eps_day = Counter((p["top"], p["dt"].date()) for p in sel if p["kind"] == "show")
    if eps_day:
        (top, d), n = eps_day.most_common(1)[0]
        if n > 1:
            add("flame", "%d episodes" % n, "Binge record · %s, %s" % (_label(top, by_top[top]), d.strftime("%d %b")))
    timed = [p["secs"] for p in sel if p["secs"]]
    if timed and source == "tautulli":
        add("clock", _fmt_dur(sum(timed) / len(timed)), "Average time per play")
    re_movies = {k: n for k, n in ((k, sum(not p.get("part") for p in v)) for k, v in by_top.items() if v[0]["kind"] == "movie") if n > 1}
    if re_movies:
        k = max(re_movies, key=re_movies.get)
        add("repeat", "1 rewatch" if len(re_movies) == 1 else "%d rewatches" % len(re_movies), "Most: %s (%d×)" % (_label(k, by_top[k]), re_movies[k]))
    lengths = [(i["minutes"], i) for k, i in tops.items() if i and i.get("minutes")]
    if lengths:
        m, i = max(lengths, key=lambda x: x[0])
        add("film", _fmt_dur(m * 60), "Longest movie · %s" % i["title"])
        m, i = min(lengths, key=lambda x: x[0])
        add("bolt", _fmt_dur(m * 60), "Shortest movie · %s" % i["title"])
    per_day = Counter(p["dt"].date() for p in sel)
    d, n = per_day.most_common(1)[0]
    if n > 1:
        add("calendar", "%d plays" % n, "Busiest day · %s" % d.strftime("%d %b %Y"))
    if gcount:
        g, n = gcount.most_common(1)[0]
        if n > 1:
            add("tag", g, "Most watched genre · %d titles" % n)
        add("tag", num(len(gcount), "genre"), "Different genres you explored %s" % yr)
    first = min(sel, key=lambda p: p["dt"])
    add("spark", _label(first["top"], by_top[first["top"]]), "First watch %s · %s" % ("of the year" if period != "all" else "on record", first["dt"].strftime("%d %b %Y")))
    late = sum(1 for p in sel if p["dt"].hour < 6)
    if late:
        add("moon", num(late, "late night"), "Plays started after midnight")
    add("check", num(len(per_day), "day"), "With something on screen")
    months = Counter(p["dt"].month for p in sel)   # 0.8.14: the number, named once (strftime per play was slow)
    if months and period != "all":
        mo, n = months.most_common(1)[0]
        mo = date(2000, mo, 1).strftime("%B")
        if n > 1:
            add("chart", mo, "Most active month · %d plays" % n)
    rated = [(g, sum(v) / len(v)) for g, v in gscore.items() if len(v) >= 3]
    if rated:
        g, a = max(rated, key=lambda x: x[1])
        add("star", g, "Your best rated genre · %.1f average" % a)
        g, a = min(rated, key=lambda x: x[1])
        add("star", g, "The genre you rate lowest · %.1f average" % a)
    finished = [k for k, i in tops.items() if i and i["level"] == "show" and status_of(i) == "watched"]
    if finished:
        add("check", "%d show%s" % (len(finished), "" if len(finished) == 1 else "s"), "Watched to the last episode")
    years = [(int(i["year"]), i) for k, i in tops.items() if i and str(i.get("year") or "").isdigit()]
    if years:
        y, i = min(years, key=lambda x: x[0])
        add("clock", str(y), "Oldest title you watched · %s" % i["title"])
        add("calendar", str(round(sum(y for y, _ in years) / len(years))), "The average release year of what you watched")
        dec = Counter((y // 10) * 10 for y, _ in years).most_common(1)[0]
        if dec[1] > 1:
            add("chart", "The %ds" % dec[0], "Your favourite decade · %d titles" % dec[1])
    hours = sum(p["secs"] for p in sel) / 3600
    if hours >= 48:
        add("clock", "%d days" % round(hours / 24), "Of non-stop screen time (%d hours)" % hours)
    wk = Counter(p["dt"].weekday() for p in sel)
    weekend = round(100 * (wk[5] + wk[6]) / (sum(wk.values()) or 1))
    if len(sel) >= 10:
        add("calendar", "%d%%" % weekend, "Of your plays happen at the weekend")
    show_eps = Counter(p["top"] for p in sel if p["kind"] == "show")
    if show_eps:
        k, n = show_eps.most_common(1)[0]
        if n > 1:
            add("film", "%d episodes" % n, "Most watched show · %s" % _label(k, by_top[k]))
    days = sorted(per_day)
    gaps = [(b - a).days for a, b in zip(days, days[1:])]
    if gaps and max(gaps) > 3:
        add("moon", "%d days" % max(gaps), "Longest break without watching anything")
    movies = sum(1 for v in by_top.values() if v[0]["kind"] == "movie")
    if len(by_top) >= 5:
        add("chart", "%d%% movies" % round(100 * movies / len(by_top)), "And %d%% shows, of the titles you watched" % (100 - round(100 * movies / len(by_top))))
    anime = sum(1 for i in tops.values() if i and i.get("anime"))
    if anime:
        add("spark", "%d anime" % anime, "In what you watched %s" % yr)
    early = min(sel, key=lambda p: (p["dt"].hour - 5) % 24)
    if 5 <= early["dt"].hour < 10:
        add("spark", early["dt"].strftime("%H:%M"), "Earliest start · %s" % _label(early["top"], by_top[early["top"]]))
    scored = [(score(i), i) for i in tops.values() if i and score(i) is not None]
    if scored:
        tens = sum(1 for s, _ in scored if s >= 10)
        if tens:
            add("star", num(tens, "perfect 10"), "Titles you gave the top mark")
        common = Counter(int(s + .5) for s, _ in scored).most_common(1)[0]
        if common[1] > 1:
            add("star", "%d/10" % common[0], "Your most common rating · %d times" % common[1])
        s, i = max(scored, key=lambda x: x[0])
        add("star", i["title"], "Your favourite %s · %s/10" % (yr, ("%g" % s)))
    if pairs:
        diff = round(sum(s - a for _, s, a in pairs) / len(pairs), 1)
        if abs(diff) < 0.1:
            add("chart", "In tune", "You rate like the IMDb audience, on average")
        else:
            add("chart", "%+.1f" % diff, "You rate %s than the IMDb audience, on average" % ("higher" if diff > 0 else "lower"))
    rv = [r for r in reviews.values() if r["title"]]
    if rv:
        r = max(rv, key=lambda r: len(r["body"] or ""))
        add("spark", "%d characters" % len(r["body"] or ""), "Your longest review · %s" % (r["label"] or ""))
    return f


# --------------------------------------------------------------------------
# About you (0.6.3): one sentence each from your own data, a different handful at every visit
# --------------------------------------------------------------------------
GROUPS = ("When you watch", "How you watch", "What you watch", "How you review")
LANGS = {"en": "English", "ja": "Japanese", "ko": "Korean", "zh": "Chinese", "cn": "Cantonese", "fr": "French", "es": "Spanish", "it": "Italian",
         "de": "German", "pt": "Portuguese", "hi": "Hindi", "sv": "Swedish", "da": "Danish", "no": "Norwegian", "ru": "Russian", "tr": "Turkish",
         "nl": "Dutch", "pl": "Polish", "th": "Thai", "fi": "Finnish"}


def _human(secs):
    """3 days, 9 hours, 2 years 3 months..."""
    d = secs / 86400
    if d >= 365:
        y, m = int(d // 365), int((d % 365) // 30)
        return "%d year%s" % (y, "s" if y > 1 else "") + (" %d month%s" % (m, "s" if m > 1 else "") if m else "")
    if d >= 60:
        return "%d months" % round(d / 30)
    if d >= 2:
        return "%d days" % round(d)
    h = secs / 3600
    if h >= 2:
        return "%d hours" % round(h)
    return "%d minutes" % max(1, round(secs / 60))


_about_cache = {}   # 0.8.14: {(who, uid): (stamp, cards)}: the curiosities walk every play several times


def _about_cached(who, uid, plays, reviews, score, source):
    pk = _plays_cache["hit"][0]
    stamp = (pk, len(plays), len(reviews), max(((r.get("updated") or "") for r in reviews.values()), default=""),
             sum(float(r["rating"] or 0) for r in reviews.values()), server_account(), date.today(), id(lib["items"]), source)
    hit = _about_cache.get((who, uid))
    if pk is not None and hit and hit[0] == stamp:
        return [dict(c) for c in hit[1]]
    cards = about_you(plays, reviews, score, source)
    if pk is not None:
        if len(_about_cache) > 32:
            _about_cache.clear()
        _about_cache[(who, uid)] = (stamp, cards)
    return [dict(c) for c in cards]


def about_you(plays, reviews, score, source):
    """[{group, icon, title, text}] for every curiosity your data can tell (all time). Viewing data: your own plays only
    (Tautulli user linked to you, or the Plex account for admins); reviews: yours."""
    cards = []
    add = lambda g, icon, title, text: cards.append({"group": GROUPS[g], "icon": icon, "title": title, "text": text})  # noqa: E731
    items = lib["items"]
    timed = source == "tautulli" and any(p["secs"] for p in plays)
    weight = (lambda p: p["secs"]) if timed else (lambda p: 1)
    unit = "hours" if timed else "plays"
    now_y = date.today().year
    if plays:
        # ---- when you watch
        night = [p for p in plays if p["dt"].hour >= 22 or p["dt"].hour < 4]
        pct = round(100 * len(night) / len(plays))
        if pct >= 15:
            add(0, "🌙", "Night owl", "%d%% of your plays start after 22:00" % pct)
        else:
            morning = round(100 * sum(1 for p in plays if 6 <= p["dt"].hour < 12) / len(plays))
            if morning >= 20:
                add(0, "🌅", "Early bird", "%d%% of your plays start before noon" % morning)
        blocks = ((6, "mornings"), (12, "afternoons"), (18, "evenings"), (0, "nights"))
        slot = Counter((p["dt"].weekday(), next(b for b, _ in blocks if b <= p["dt"].hour < b + 6)) for p in plays).most_common(1)[0][0]
        name = dict(blocks)[slot[1]]
        add(0, "☀️" if slot[1] in (6, 12) else "🛋️", "%s %s" % (WEEKDAYS[slot[0]], name),
            "your cosiest slot, %s to %s" % ({0: "midnight"}.get(slot[1], "%d:00" % slot[1]), {24: "midnight"}.get(slot[1] + 6, "%d:00" % (slot[1] + 6))))
        total = sum(weight(p) for p in plays) or 1
        wend = round(100 * sum(weight(p) for p in plays if p["dt"].weekday() >= 5) / total)
        add(0, "📅", "Weekend warrior" if wend >= 40 else "Weekday viewer", "%d%% of your %s on Saturday and Sunday" % (wend, unit))
        xmas = [p for p in plays if p["dt"].month == 12 and p["dt"].day == 25]
        if xmas:
            films = sum(1 for p in xmas if p["kind"] == "movie")
            add(0, "🎄", "Christmas Day", "you watched %s on 25 December" % (
                "%d film%s" % (films, "s" if films > 1 else "") if films else "%d episode%s" % (len(xmas), "s" if len(xmas) > 1 else "")))
        # ---- how you watch
        per_day = Counter(p["dt"].date() for p in plays)
        d, n = per_day.most_common(1)[0]
        if n >= 3:
            top = Counter(p["label"] for p in plays if p["dt"].date() == d).most_common(1)[0][0]
            add(1, "🔥", "%d in a day" % n, "your binge record (%s, %s)" % (top, d.strftime("%d %B %Y").lstrip("0")))
        if timed:
            seq = sorted(plays, key=lambda p: p["dt"])
            best = cur = 0
            for a, b in zip([None] + seq, seq):
                gap = (b["dt"] - a["dt"]).total_seconds() - a["secs"] if a else None
                cur = cur + b["secs"] if a and gap is not None and gap <= 20 * 60 else b["secs"]
                best = max(best, cur)
            if best >= 2 * 3600:
                add(1, "🛋️", _fmt_dur(best), "your longest sitting without a break")
        eps = [(p, items.get(p["ep"])) for p in plays if p["kind"] == "show"]
        eps = [(p, i) for p, i in eps if i and i["level"] == "episode" and i.get("season")]
        last_ep = defaultdict(int)
        for i in items.values():
            if i["level"] == "episode" and i.get("season_key"):
                last_ep[i["season_key"]] = max(last_ep[i["season_key"]], int(i.get("episode") or 0))
        by_show = defaultdict(list)
        for p, i in sorted(eps, key=lambda x: x[0]["dt"]):
            by_show[i["show_key"]].append((p, i))
        waits = []
        for show, rows in by_show.items():
            for k, (p, i) in enumerate(rows):
                if int(i.get("episode") or 0) and int(i["episode"]) == last_ep.get(i.get("season_key")):
                    nxt = next((q for q, j in rows[k + 1:] if int(j["season"]) == int(i["season"]) + 1), None)
                    if nxt and (nxt["dt"] - p["dt"]).days < 60:
                        waits.append((nxt["dt"] - p["dt"]).total_seconds())
        if len(waits) >= 2:
            add(1, "🪝", _human(sum(waits) / len(waits)), "from a season finale to the next season")
        seasons = defaultdict(list)
        for p, i in eps:
            seasons[(i["show_key"], int(i["season"]))].append(p["dt"])
        fast = [(max(v) - min(v), k) for k, v in seasons.items() if len(v) >= 5]
        if fast:
            span, (show, s) = min(fast)
            title = (items.get(show) or {}).get("title") or ""
            add(1, "⚡", _human(max(span.total_seconds(), 3600)), "your fastest season (%s S%d)" % (title, s))
        pauses = []
        for show, rows in by_show.items():
            for (a, _), (b, _) in zip(rows, rows[1:]):
                pauses.append(((b["dt"] - a["dt"]).total_seconds(), show))
        if pauses:
            gap, show = max(pauses)
            if gap >= 60 * 86400:
                add(1, "⏳", _human(gap), "your longest pause: %s" % ((items.get(show) or {}).get("title") or ""))
        streak = _streak({p["dt"].date() for p in plays})
        if streak >= 3:
            add(1, "📆", "%d days in a row" % streak, "your longest streak")
        sessions = {}
        for show, rows in by_show.items():
            starts = [rows[0][0]["dt"]] + [b["dt"] for (a, _), (b, _) in zip(rows, rows[1:]) if (b["dt"] - a["dt"]).days > 30]
            if len(starts) >= 3:
                sessions[show] = starts
        if sessions:
            show = max(sessions, key=lambda k: len(sessions[k]))
            st = sessions[show]
            add(1, "🔁", "Comfort show", "%s, back every %s" % ((items.get(show) or {}).get("title") or "",
                                                                             _human((st[-1] - st[0]).total_seconds() / (len(st) - 1))))
        fresh = []
        firsts = {}
        for p in sorted((p for p in plays if p["kind"] == "movie"), key=lambda p: p["dt"]):
            firsts.setdefault(p["top"], p["dt"])
        for k, when in firsts.items():
            rel = (items.get(k) or {}).get("released") or ""
            try:
                gap = (when.date() - date.fromisoformat(rel[:10])).days
            except ValueError:
                continue
            if 0 <= gap <= 120:
                fresh.append(gap)
        if len(fresh) >= 2:
            add(1, "🎬", _human(max(1, sum(fresh) / len(fresh)) * 86400), "from a new film's release to your watch")
        # ---- what you watch
        def share(year):
            sel = [p for p in plays if p["dt"].year == year]
            tot = sum(weight(p) for p in sel)
            return round(100 * sum(weight(p) for p in sel if (items.get(p["top"]) or {}).get("anime")) / tot) if tot else None
        this, last = share(now_y), share(now_y - 1)
        if this:
            add(2, "🧭", "%d%% anime" % this, "of this year's %s%s" % (unit, " (last year %d%%)" % last if last is not None else ""))
        countries = Counter()
        for p in plays:
            for c in ((items.get(p["top"]) or {}).get("countries") or [])[:1]:
                countries[c] += weight(p)
        if countries:
            tot = sum(countries.values()) or 1
            top3 = countries.most_common(3)
            rest = 100 - sum(round(100 * v / tot) for _, v in top3)
            add(2, "🗺️", "%s %d%%" % (top3[0][0], round(100 * top3[0][1] / tot)),
                ", ".join("%s %d%%" % (c, round(100 * v / tot)) for c, v in top3[1:]) + (", others %d%%" % rest if rest > 0 and len(countries) > 3 else "") or "of what you watch")
        langs, known = Counter(), 0
        from .tmdb import cached_lang
        for p in plays:
            i = items.get(p["top"]) or {}
            lang = cached_lang("movie" if i.get("level") == "movie" else "tv", i.get("tmdb")) if i.get("tmdb") else ""
            if lang:
                langs[lang] += weight(p)
                known += weight(p)
        if langs and known >= 0.5 * (sum(weight(p) for p in plays) or 1):
            tot = sum(langs.values())
            top3 = langs.most_common(3)
            name = lambda c: LANGS.get(c, c.upper())  # noqa: E731
            rest = 100 - sum(round(100 * v / tot) for _, v in top3)
            add(2, "🗣️", "%s %d%%" % (name(top3[0][0]), round(100 * top3[0][1] / tot)),
                (", ".join("%s %d%%" % (name(c), round(100 * v / tot)) for c, v in top3[1:]) + (", others %d%%" % rest if rest > 0 and len(langs) > 3 else ""))
                or "the original language of what you watch")
        studios = Counter()
        for p in plays:
            s = (items.get(p["top"]) or {}).get("studio")
            if s:
                studios[s] += p["secs"] if timed else 1
        if studios:
            s, v = studios.most_common(1)[0]
            add(2, "🏆", s, "your most watched studio (%s)" % ("%d hours" % round(v / 3600) if timed else "%d plays" % v))
        decades = Counter()
        for p in plays:
            y = str((items.get(p["top"]) or {}).get("year") or "")
            if y.isdigit():
                decades[(int(y) // 10) * 10] += weight(p)
        if decades:
            dec = decades.most_common(1)[0][0]
            add(2, "📼", "The %ds" % dec, "the decade you watch most")
        films = [(items.get(k) or {}).get("minutes") or 0 for k in firsts]
        if films and max(films):
            k = max(firsts, key=lambda k: (items.get(k) or {}).get("minutes") or 0)
            add(2, "🎞️", _fmt_dur(items[k]["minutes"] * 60), "your longest film: %s" % items[k]["title"])
        sel = [p for p in plays if p["dt"].year == now_y]
        if len(sel) >= 5:
            new = sum(1 for p in sel if str((items.get(p["top"]) or {}).get("year") or "") == str(now_y))
            if new:
                add(2, "🆕", "%d%% new" % max(1, round(100 * new / len(sel))), "of this year's plays came out this year")
    # ---- how you review
    rv = [r for r in reviews.values() if (r["body"] or "").strip()]
    if rv:
        words = [(len(r["body"].split()), r) for r in rv]
        longest = max(words, key=lambda x: x[0])
        add(3, "✍️", "%d words" % round(sum(w for w, _ in words) / len(words)), "your average review, the longest has %d" % longest[0])
    by_month = defaultdict(list)
    for r in reviews.values():
        if r["rating"] is not None and (r["created"] or "")[5:7].isdigit():
            by_month[int(r["created"][5:7])].append(float(r["rating"]))
    months = [(sum(v) / len(v), m) for m, v in by_month.items() if len(v) >= 3]
    if len(months) >= 2:
        avg, m = min(months)
        add(3, "🧊", "Tough in %s" % date(2000, m, 1).strftime("%B"), "your lowest average month: %.1f" % avg)
    pairs = []
    by_ref = {x["ref"]: x for x in items.values() if x["level"] in ("movie", "show")}
    for r in reviews.values():
        i = by_ref.get(r["ref"]) if r["rating"] is not None else None
        aud = ((i or {}).get("aud") or {}).get("imdb")
        if aud:
            pairs.append((float(r["rating"]) - float(aud), float(r["rating"]), float(aud), i["title"]))
    if len(pairs) >= 3:
        diff = sum(p[0] for p in pairs) / len(pairs)
        far = max(pairs, key=lambda p: abs(p[0]))
        add(3, "🤝", "%+.1f vs IMDb" % diff, "furthest apart: %s (you %g, IMDb %.1f)" % (far[3], far[1], far[2]))
    last_play = {}
    for p in plays:
        i = items.get(p["top"])
        if i:
            last_play.setdefault(i["ref"], []).append(p["dt"])
    delays = []
    for r in reviews.values():
        if not r["told"]:
            continue
        try:
            created = datetime.fromisoformat(r["created"])
        except (TypeError, ValueError):
            continue
        before = [d for d in last_play.get(r["ref"], []) if d <= created]
        if before:
            delays.append((created - max(before)).total_seconds())
    if len(delays) >= 2:
        add(3, "🕰️", _human(sum(delays) / len(delays)), "from watching to the review, on average")
    from . import aboutyou   # 0.9.9
    for card in _quiet(aboutyou.from_plays, plays, items) + _quiet(aboutyou.from_reviews, reviews, items):
        add(*card)
    return cards


def _quiet(cards, *args):
    """The curiosities of cards(*args); [] when they fail, with a line in the event log: they never take the page away."""
    try:
        return cards(*args)
    except Exception as e:  # noqa: BLE001
        from .logs import log
        log("app", "About you: some curiosities were left out (%s in %s)" % (type(e).__name__, cards.__name__), "warn")
        return []


def _own_cards(who):
    from . import aboutyou
    from .routes import queue_items
    return [{"group": GROUPS[g], "icon": icon, "title": t, "text": x} for g, icon, t, x in _quiet(lambda: aboutyou.own(who, len(queue_items(who))))]


FACT_GROUP = {"calendar": 0, "moon": 0, "clock": 0, "flame": 1, "repeat": 1, "check": 1, "bolt": 2, "film": 2, "tag": 2, "spark": 2,
              "chart": 2, "star": 3}
FACT_EMOJI = {"flame": "🔥", "clock": "⏱️", "repeat": "🔁", "film": "🎞️", "bolt": "⚡", "calendar": "📅", "tag": "🏷️", "spark": "✨",
              "moon": "🌙", "check": "✅", "chart": "📊", "star": "⭐"}
SAME_AS_ABOUT = ("Binge record", "Longest movie", "Of your plays happen at the weekend", "Your favourite decade", "Plays started after midnight", "Your longest review")


def merge_curiosities(about, facts):
    """One pool for About you: its cards (all your history) and the curiosities of the period, in the same shape and
    in the same four groups, without the ones About you already tells. The page shows two per group and swaps them."""
    out = list(about)
    for f in facts:
        if any(f["label"].startswith(s) for s in SAME_AS_ABOUT):
            continue
        out.append({"group": GROUPS[FACT_GROUP.get(f["icon"], 2)], "icon": FACT_EMOJI.get(f["icon"], "✨"), "title": f["value"], "text": f["label"][:1].lower() + f["label"][1:]})
    return out


def month_summary(who, uid="", reviews=None):
    """This month so far and the whole of the previous one, for Home."""
    reviews = list(review_rows(who)) if reviews is None else reviews
    from .diary import own_plays
    today = date.today()
    this_m = (today.year, today.month)
    prev_d = today.replace(day=1) - timedelta(days=1)
    start = datetime(prev_d.year, prev_d.month, 1).astimezone() - timedelta(days=1)   # 0.9.9: nothing older is counted here
    plays = own_plays([p for p in collect_plays(uid, start.timestamp())[0] if p["dt"] >= start], who, uid)
    prev_m = (prev_d.year, prev_d.month)

    def part(ym):
        sel = [p for p in plays if (p["dt"].year, p["dt"].month) == ym]
        rv = [r for r in reviews if (r["created"] or "")[:7] == "%04d-%02d" % ym]
        rated = [r["rating"] for r in rv if r["rating"] is not None]
        return {"titles": len({p["top"] for p in sel}), "hours": round(sum(p["secs"] for p in sel) / 3600, 1), "reviews": sum(r["told"] for r in rv),
                "avg": round(sum(rated) / len(rated), 1) if rated else None}
    cur, prev = part(this_m), part(prev_m)   # 0.9.9: the whole month (it was the same days: "This month" reads as month against month)
    rdays = {(r["created"] or "")[:10] for r in reviews if r["told"]}
    streak, d = 0, today
    if d.isoformat() not in rdays:
        d -= timedelta(days=1)
    while d.isoformat() in rdays:
        streak += 1
        d -= timedelta(days=1)
    return {"month": today.strftime("%B"), "cur": cur, "prev": prev, "streak": streak}
