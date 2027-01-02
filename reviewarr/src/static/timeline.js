/* ======================================================================
   TIMELINE / FRANCHISE PAGE (#/collection/<id>), moved out of app.js in 0.8.16: a collection (TMDB) or a franchise
   (MyAnimeList) in release order, your journey and your place in it, what comes next, the franchise in numbers, and
   Replay your journey. Loaded before app.js; uses its helpers ($, api, esc, plural, fmtN, datePicker, isoDay, ZF...)
   only when called.
   ====================================================================== */
"use strict";
/* a collection (movies, TMDB) or a franchise (anime, MyAnimeList): a timeline in release order */
async function viewCollection(id) {
  const j = await pageApi("/api/collection?id=" + encodeURIComponent(id || ""));
  if (!j.found && j.found !== false) return void notRead(false, j);
  if (!j.found) { page.innerHTML = jumpBackHTML() + `<div class="empty">This collection is not known yet. <a class="score" href="#/library/movie">Back to the library</a></div>`; return; }
  const still = pageStill(), again = () => { if (still()) viewCollection(id); };   // 0.9.9: never over the page opened meanwhile
  const today = isoDay(new Date());
  const typeCls = k => ({ TV: "tv", Season: "tv", Movie: "mv", OVA: "ova", ONA: "ova", Special: "ova" }[k] || "");
  const part = p => {
    const owned = !!p.key, ext = p.link && p.link.startsWith("http");
    const state = owned ? (p.status === "watched" ? `<small class="ok">✓ Watched${p.reviewed ? " · reviewed" : ""}</small>` : `<small class="muted">${esc(p.seen || "In library · unwatched")}</small>`)
      : `<small class="muted">${p.date && p.date > today ? "Out " + esc(fmtDate(p.date + "T12:00:00")) : p.status_mal === "not_yet_aired" ? "Announced" : "Not in library"}</small>`;
    const meta = [p.episodes ? plural(p.episodes, "episode") : p.aired ? p.aired + " episodes aired" : "", p.seasons_n > 1 ? p.seasons_n + " seasons" : "", p.minutes && p.kind === "Movie" ? Math.floor(p.minutes / 60) + " h " + String(p.minutes % 60).padStart(2, "0") + " min" : ""].filter(Boolean).join(" · ");
    const ca = j.can_add_arr || {};
    const act = owned && !p.by_hand ? "" : p.tmdb ? (p.in_radarr ? '<span class="tstate ok">✓ In Radarr</span>' : ca.radarr ? `<button class="btn-s radd" data-arr="radarr" data-id="${esc(p.tmdb)}" data-t="${esc(p.title)}">+ Add to Radarr</button>` : "")
      : p.arr ? (p.arr.have ? `<span class="tstate ok">✓ In ${esc(p.arr.app === "sonarr" ? "Sonarr" : "Radarr")}${p.arr.monitored === false ? " · not monitored" : ""}</span>` : ca[p.arr.app] ? `<button class="btn-s radd" data-arr="${esc(p.arr.app)}" data-id="${esc(p.arr.id || "")}" data-term="${esc(p.arr.term || "")}" data-t="${esc(p.title)}" data-anime="${esc(j.source === "MyAnimeList" ? 1 : "")}">+ ${esc(p.arr.label || "Add to " + (p.arr.app === "sonarr" ? "Sonarr" : "Radarr"))}</button>` : "") : "";
    // no rating on the covers here: the ratings are in "Your rating, chapter by chapter"
    const cover = `${poster(p.poster, p.title, watchedMark(owned && p.status === "watched"))}`;
    const upcoming = p.date && p.date > today;
    const follow = !owned && p.tmdb && upcoming ? followBtn({ kind: "movie", tmdb: p.tmdb, title: p.title, on: !!p.followed }, true) : "";
    // a page to open only for what is in the library (or in Radarr, with its TMDB page); the rest has its IMDb / MAL button
    const href = owned || p.in_radarr ? p.link : "";
    const open = inner => href && !ext ? `<a class="tic" href="${esc(safeHref(href))}">${inner}</a>` : `<span class="tic">${inner}</span>`;
    const outBtn = p.mal_url ? `<a class="btn btn-s thx" href="${esc(safeHref(p.mal_url))}" target="_blank" rel="noopener noreferrer">MAL ↗</a>`
      : p.imdb ? `<a class="btn btn-s thx" href="https://www.imdb.com/title/${esc(p.imdb)}/" target="_blank" rel="noopener noreferrer">IMDb ↗</a>` : "";
    const special = !owned && p.arr && p.arr.open ? `<a class="btn btn-s thx" href="${esc(safeHref(p.arr.open.url))}" target="_blank" rel="noopener noreferrer" title="Specials and OVAs are inside the series page in Sonarr">${esc(p.arr.open.label)} ↗</a>` : "";
    // one card of the zigzag: cover, type, title, length and score, your state, add / follow, IMDb / MAL
    // admins: a wrong library match, or an entry that does not belong here (MAL relations are sometimes loose)
    const fix = j.admin_fix && isAdmin() ? `<span class="zfix">${owned ? `<a href="#" data-mfix="${esc(p.key)}" title="This library title is matched to the wrong MyAnimeList entry">Wrong match?</a>` : ""}<a href="#" data-mx="${esc(p.mal)}" title="Remove this entry from the franchise (for everybody)">Remove</a></span>` : "";
    return `<div class="zcard">${open(cover)}<div class="zt"><span class="type ${typeCls(p.kind)}">${esc(p.kind || "Movie")}</span>${fix}${open(`<b>${esc(p.title)}</b>`)}
      <small class="zm">${esc(meta)}${p.score ? ` <span class="mals">${Number(p.score).toFixed(2)}</span>` : ""}</small>${state}${p.arc ? `<span class="tlarc b${p.arc.band % 4}">${esc(p.arc.text)}</span>` : ""}<div class="za">${p.arr && p.arr.open ? special : act}${follow}${outBtn}</div></div></div>`;
  };
  // the type chips (franchises mix series, movies, specials): hide what you do not care about
  const kinds = [...new Set(j.parts.map(p => p.kind || "Movie"))];
  const hidden = pref("tlHide", []);
  const shown = j.parts.filter(p => !hidden.includes(p.kind || "Movie"));
  const owned = j.parts.filter(p => p.key), next = j.parts.find(p => !p.key && p.date && p.date > today);
  // the banner: a real wide picture (TMDB backdrop, AniList banner); never a stretched poster
  const info = j.info || {}, pic = info.picture || (owned[0] || {}).poster || "", bg = j.backdrop || "";
  // no wide picture: a slanted strip of the entries' own covers (never a blurred, stretched image)
  const covers = [...new Set(j.parts.map(p => p.poster).filter(Boolean))].filter(c => c !== pic).slice(0, 7);
  const comingParts = j.parts.filter(p => !p.key && p.tmdb && (!p.date || p.date > today));
  const syn = j.overview || "";
  page.innerHTML = jumpBackHTML() + `<div class="tlpage">${bg ? `<div class="tlbg" aria-hidden="true"><img src="${esc(bg)}" alt=""></div>` : ""}
    <div class="chero2 ${esc(bg ? "hasbg" : "")}">${bg ? `<div class="chbg"><img src="${esc(bg)}" alt=""></div>`
      : covers.length >= 3 ? `<div class="chbg strip" aria-hidden="true">${covers.map(c => `<img src="${esc(c)}" alt="" loading="lazy">`).join("")}</div>`
      : `<div class="chbg" style="${grad(j.name + " bd", 110)}"></div>`}
      <div class="chin">${pic ? `<div class="chpo">${poster(pic, j.name)}</div>` : ""}<div style="min-width:0">
        <span class="small muted">${esc(j.kind === "series" ? "Series" : j.source === "MyAnimeList" ? "Franchise" : "Collection")} · ${j.kind === "series" ? plural(j.parts.length, "season") : plural(j.parts.length, "entry", "entries")}${info.years ? " · " + esc(info.years) : ""} · ${esc(j.source)}</span>
        <h1 class="ttl">${esc(j.name)}</h1>
        <div class="cmeta"><span><b>${esc(owned.length)}</b> of ${esc(j.parts.length)} in your library</span><span><b>${owned.filter(p => p.status === "watched").length}</b> watched</span>
          <span><b>${owned.filter(p => p.reviewed).length}</b> reviewed</span>${info.score ? `<span>MAL average <b>${esc(info.score)}</b></span>` : ""}${info.episodes ? `<span><b>${esc(info.episodes)}</b> episodes in all</span>` : ""}
          ${next ? `<span>next: <b>${esc(next.title)}</b>, ${esc(fmtDate(next.date + "T12:00:00"))}</span>` : ""}</div>
        ${syn ? `<p class="plot chsyn ${syn.length > 420 ? "clamp" : ""}" id="chsyn">${esc(syn)}</p>${syn.length > 420 ? '<a class="score small" href="#" id="chmore">More</a>' : ""}` : ""}
        ${(info.genres || []).length || (info.studios || []).length ? `<div class="meta">${(info.genres || []).map(g => `<span class="g">${esc(g)}</span>`).join("")}${(info.studios || []).map(s => `<span>${esc(s)}</span>`).join(" · ")}</div>` : ""}
        <div class="acts" style="margin-top:12px">${comingParts.length ? `<button type="button" class="fbell ${comingParts.every(p => p.followed) ? "on" : ""}" id="fall" title="Follow every movie of this collection that is not out yet">${BELL}<span>${comingParts.every(p => p.followed) ? "Following all" : "Follow all coming (" + comingParts.length + ")"}</span></button>` : ""}<a class="btn" href="${esc(safeHref(j.link))}" target="_blank" rel="noopener noreferrer">${esc(j.source === "MyAnimeList" ? "MAL" : "TMDB")} ↗</a></div></div></div></div>
    <div class="tl3"><aside class="tlside" id="tlleft">${journeyHTML(j.parts, today)}</aside><div class="tlmid">
    ${kinds.length > 1 ? `<div class="chips tlk" id="tlk">${kinds.map(k => `<span class="chip ${hidden.includes(k) ? "" : "on"}" data-k="${esc(k)}">${esc(k)}<b>${j.parts.filter(p => (p.kind || "Movie") === k).length}</b></span>`).join("")}</div>` : ""}
    <div class="zig2 ${shown.some(p => p.band_info) ? "wide" : ""}" id="zig">${shown.map((p, i) => gapRow(shown[i - 1], p) + `<div class="zg2 ${i % 2 ? "r" : "l"} ${p.key ? "" : "miss"} ${p.key || p.in_radarr || (p.arr && p.arr.have) ? "lit" : ""}" data-i="${i}"><span class="zy">${esc(p.year || "TBA")}</span>${part(p)}</div>`).join("") || '<div class="empty">Nothing to show with these types.</div>'}</div></div>
    <aside class="tlside" id="tlright">${nextHTML(j, today)}</aside></div></div>`;
  startCountdown();
  tlDecorate(j, shown, id, today);
  balanceSides();
  // Replay your journey: offered when there are a few plays to show
  api("/api/collection/replay?id=" + encodeURIComponent(id)).then(r => {
    if (!still() || !r || (r.plays || []).length < 3 || !$("tlleft")) return;
    const first = $("tlleft").querySelector(".tlc"); if (!first) return;
    first.insertAdjacentHTML("beforeend", `<button class="rpgo" id="rpgo">${RP_ICON.play}<span>Replay your journey</span></button>`);
    $("tlleft")._launch = () => startReplay(j, shown, r);
    $("rpgo").onclick = $("tlleft")._launch;
  });
  if (j.source !== "MyAnimeList") api("/api/collection/faces?id=" + encodeURIComponent(id)).then(f => {
    const box = $("tlfaces"); if (!box || !still()) return;
    if (!(f.items || []).length) { box.remove(); return; }
    box.innerHTML = `<h4>${esc(j.kind === "series" ? "Faces of the series" : "Faces of the saga")}</h4><div class="tlfc">${f.items.map(x => `<a href="#/person/${encodeURIComponent(x.name)}"><span class="tlph" style="${grad(x.name)}">${x.photo ? `<img loading="lazy" src="${esc(x.photo)}" alt="">` : esc(x.name.slice(0, 1))}</span><b>${esc(x.name)}</b><small>${esc(x.role)} · ${esc(x.n)}</small></a>`).join("")}</div>`;
    balanceSides();
  });
  if ($("fall")) $("fall").onclick = async ev => {
    ev.stopPropagation();
    const on = !comingParts.every(p => p.followed);
    let done = 0, bad = null;   // 0.9.9: what the server really took is what is said
    for (const p of comingParts) {
      const r = await api("/api/follow", { kind: "movie", tmdb: p.tmdb, title: p.title, year: p.year, on });
      if (r.ok) done++; else { bad = r; if (r.away) break; }
    }
    if (bad) toast((bad.msg || "Could not change it") + (done ? " · " + done + " of " + plural(comingParts.length, "movie") + " done" : ""), true);
    else toast(on ? "Following " + plural(done, "movie") + " of " + j.name : "You stopped following them");
    if (done) again();
  };
  // the synopsis opens downwards smoothly; the poster stays where it is
  if ($("chmore")) $("chmore").onclick = e => { e.preventDefault(); const s = $("chsyn"), open = !s.classList.contains("open");
    s.style.maxHeight = (open ? s.scrollHeight : 110) + "px"; s.classList.toggle("open", open); e.target.textContent = open ? "Less" : "More"; };
  if ($("tlk")) $("tlk").onclick = e => { const c = e.target.closest("[data-k]"); if (!c) return; const h = pref("tlHide", []), k = c.dataset.k;
    setPref("tlHide", h.includes(k) ? h.filter(x => x !== k) : h.concat(k)); viewCollection(id); };
  page.querySelectorAll("[data-arr]").forEach(b => { b.onclick = () => addToArr(b.dataset.arr, { id: Number(b.dataset.id) || null, term: b.dataset.term, title: b.dataset.t, anime: !!b.dataset.anime }); });
  page.querySelectorAll("[data-mx]").forEach(a => { a.onclick = async e => {
    e.preventDefault();
    if (!await ask("Remove this entry from the franchise? It stays out for everybody (MyAnimeList relations are sometimes loose).", "Remove", true)) return;
    const r = await api("/api/franchise/exclude", { fid: id.slice(1), mal: Number(a.dataset.mx), on: true });
    if (!r.ok) { toast(r.msg || "Could not remove it", true); return; }
    toast("Removed from the franchise"); again();
  }; });
  page.querySelectorAll("[data-mfix]").forEach(a => { a.onclick = async e => {
    e.preventDefault();
    const it = await api("/api/item?key=" + encodeURIComponent(a.dataset.mfix));
    if (!still()) return;
    if (it.found) malFixModal(it, again); else toast(it.msg || "This title could not be opened", true);
  }; });
}

/* timeline page, left: your journey through the saga and your ratings chapter by chapter */
function hmin(m) { m = Math.round(m || 0); return m >= 60 ? Math.floor(m / 60) + " h " + String(m % 60).padStart(2, "0") + " min" : m + " min"; }
function journeyHTML(parts, today) {
  const owned = parts.filter(p => p.key), watched = owned.filter(p => p.status === "watched");
  const len = p => p.kind === "Movie" || !p.eps_total ? (p.minutes || p.lib_minutes || 0) : 0;
  let seen = 0, left = 0;
  parts.forEach(p => {
    if (p.eps_total) { seen += (p.eps_seen || 0) * (p.minutes || 24); left += (p.eps_total - (p.eps_seen || 0)) * (p.minutes || 24); return; }
    if (p.status === "watched") seen += len(p);
    else if (!p.date || p.date <= today) left += len(p) || (p.episodes || 0) * (p.minutes || 0);
  });
  const mine = parts.filter(p => p.my_rating != null), aud = parts.filter(p => p.aud != null);
  const avg = xs => xs.length ? (xs.reduce((a, b) => a + b, 0) / xs.length).toFixed(1) : "–";
  const pct = owned.length ? Math.round(100 * watched.length / parts.length) : 0;
  const src = (aud.find(p => p.aud_src) || {}).aud_src;
  const audName = { imdb: "IMDb", mal: "MAL", tmdb: "TMDB" }[src] || "Audience";
  const chart = parts.filter(p => p.my_rating != null || p.aud != null);
  return `<div class="panel tlc"><h4>Your journey</h4>
      <div class="tlring" style="--p:${pct}"><span>${esc(watched.length)}/${esc(parts.length)}<small>watched</small></span></div>
      <div class="kv"><span>Reviewed</span><b>${owned.filter(p => p.reviewed).length}</b><span>Time watched</span><b>${seen ? hmin(seen) : "–"}</b>
        <span>Still to watch</span><b>${left ? hmin(left) : "–"}</b><span>Your average</span><b>${avg(mine.map(p => p.my_rating))}</b><span>${esc(audName)} average</span><b>${avg(aud.map(p => Number(p.aud)))}</b></div></div>
    ${chart.length ? `<div class="panel tlc"><h4>Your rating, chapter by chapter</h4><div class="tlbw ${chart.length > 12 ? "many" : ""}">${chart.length > 12 ? `<button class="tlba l" data-tlb="-1" aria-label="Earlier">‹</button><button class="tlba r" data-tlb="1" aria-label="Later">›</button>` : ""}<div class="tlbars ${chart.length > 12 ? "many" : ""}">${chart.map(p => `<u title="${esc(p.title)}: you ${p.my_rating != null ? fmtN(p.my_rating) : "–"} · ${esc(audName)} ${p.aud != null ? Number(p.aud).toFixed(1) : "–"}">
      <i style="height:${(p.my_rating || 0) * 10}%"></i><i class="a" style="height:${(Number(p.aud) || 0) * 10}%"></i></u>`).join("")}</div></div>
      <div class="tllg"><span><i></i>you</span><span><i class="a"></i>${esc(audName)}</span><span class="dim">point at a bar for the title</span></div></div>` : ""}`;
}
/* timeline page, right: what to watch next, a real countdown to the next release, the people who come back */
function nextHTML(j, today) {
  const parts = j.parts;
  const up = parts.find(p => p.key && p.status !== "watched") || parts.find(p => !p.key && p.date && p.date <= today) || parts.find(p => !p.key);
  const rel = parts.find(p => p.date && p.date > today) || (j.next_ep && j.next_ep.date > today ? j.next_ep : null);
  const upState = p => p.key ? (p.seen || "In your library · not watched yet") : p.in_radarr || (p.arr && p.arr.have) ? "Not out or not downloaded · in " + (p.in_radarr ? "Radarr" : "Sonarr") : p.date && p.date > today ? "Out " + fmtDate(p.date + "T12:00:00") : "Not in your library";
  const place = yourPlace(j, today);
  return `${place || (up ? `<div class="panel tlc"><h4>Up next</h4><a class="tlnext" ${up.link && !up.link.startsWith("http") ? `href="${esc(safeHref(up.link))}"` : ""}>${poster(up.poster, up.title)}<div><b>${esc(up.title)}</b><small>${esc(upState(up))}</small></div></a></div>` : "")}
    <div class="panel tlc"><h4>Next release</h4>${rel ? `<div class="tlcd" data-at="${esc(rel.date)}T00:00:00"></div><div class="small muted" style="margin-top:6px"><b style="color:var(--text)">${esc(rel.title)}</b> · ${esc(fmtDate(rel.date + "T12:00:00"))}</div>`
      : `<div class="small muted">No release date announced${parts.some(p => !p.date) ? ": you will see the countdown as soon as there is one" : ""}.</div>`}</div>
    ${j.source === "MyAnimeList" ? aboutFranchise(j, today)
      : '<div class="panel tlc" id="tlfaces"><h4>Faces of the saga</h4><div class="small muted">Loading…</div></div>'}`;
}
/* "Your place": where you stopped, what comes next, what you skipped before that point (Plex / Tautulli say what you watched) */
function placeOf(j, today) {
  const parts = j.parts, band = parts.map(p => p.band_info).find(b => b && b.place);
  if (j.place) {   // a TV show: the last episode you watched, inside its season
    const row = parts.find(p => p.season === j.place.s) || parts[0];
    return { kind: "part", last: row, i: parts.indexOf(row), date: row.date || String(row.year), tag: `S${esc(j.place.s)} E${esc(j.place.e)}`, show: j.place,
      next: null, skipped: parts.filter(p => p.season < j.place.s && p.key && p.status !== "watched") };
  }
  if (band) {   // inside a long series: the last episode you watched
    const row = parts.find(p => p.band_info === band);
    return { kind: "band", band, row, date: band.place.date, tag: `S${esc(band.place.s)} E${esc(band.place.e)}`,
      skipped: parts.filter(p => !p.band_info && p.kind !== "TV" && p.status !== "watched" && p.date && p.date < band.place.date && p.date <= today) };
  }
  const order = parts.filter(p => p.date || p.year);
  const lastI = order.map(p => p.status === "watched").lastIndexOf(true);
  if (lastI < 0) return null;
  const last = order[lastI];
  return { kind: "part", last, i: parts.indexOf(last), date: last.date || String(last.year), tag: "Last watched",
    next: order.slice(lastI + 1).find(p => p.status !== "watched" && (!p.date || p.date <= today)),
    skipped: order.slice(0, lastI).filter(p => p.status !== "watched" && (!p.date || p.date <= today)) };
}
const parts_of = (j, s) => j.parts.find(p => p.season === s);
function yourPlace(j, today) {
  const pl = placeOf(j, today); if (!pl) return "";
  const step = (cls, label, p, sub, href) => `<div class="tpl-l ${cls}">${label}</div><a class="tlnext" ${href ? `href="${esc(safeHref(href))}"` : ""}>${poster(p.poster, p.title)}<div><b>${esc(p.title)}</b><small>${esc(sub)}</small></div></a>`;
  let h = "";
  if (pl.kind === "band") {
    const b = pl.band;
    h += step("me", "You stopped at", pl.row, `${pl.tag}${b.place.at ? " · watched " + ago(b.place.at) : ""}`, pl.row.link);
    if (b.next) h += step("nx", "Next", pl.row, `S${esc(b.next.s)} E${esc(b.next.e)} · in your library`, "#/title/" + b.next.key);
  } else if (pl.show) {   // a TV show: episode by episode
    h += step("me", "You stopped at", pl.last, `${pl.tag}${pl.show.at ? " · watched " + ago(pl.show.at) : ""}`, pl.last.link);
    if (pl.show.next) h += step("nx", "Next", parts_of(j, pl.show.next.s) || pl.last, `S${esc(pl.show.next.s)} E${esc(pl.show.next.e)} · in your library`, "#/title/" + pl.show.next.key);
  } else {
    h += step("me", "You stopped at", pl.last, pl.last.watched_at ? "watched " + ago(pl.last.watched_at) : (pl.last.year || ""), pl.last.link && !pl.last.link.startsWith("http") ? pl.last.link : "");
    if (pl.next) h += step("nx", "Next", pl.next, pl.next.key ? "in your library" : pl.next.in_radarr ? "in Radarr" : "not in your library", pl.next.key ? pl.next.link : "");
  }
  if (pl.skipped.length) h += `<div class="tpl-miss"><div class="tpl-l ms">Catch up · came out before your point</div>${pl.skipped.slice(0, 3).map(p =>
    `<a class="tlnext" ${p.key ? `href="${esc(safeHref(p.link))}"` : ""}>${poster(p.poster, p.title)}<div><b>${esc(p.title)}</b><small>${esc([p.year, p.key ? "in your library" : "not in your library"].filter(Boolean).join(" · "))}</small></div></a>`).join("")}</div>`;
  return `<div class="panel tlc tplace"><h4>Your place</h4>${h}</div>`;
}
/* a gap of several years between two entries says so, instead of looking like the next year */
function gapRow(prev, p) {
  const a = Number((prev || {}).year), b = Number((p || {}).year);
  return a && b && b - a >= 10 ? `<div class="tlgap" data-gap="${b - a}"><span>· · · ${b - a} years later · · ·</span></div>` : "";
}
const YEAR_PX = 55;   // a year at the end of a long series, inside a gap of years
/* after the page is drawn: room for the gaps of years, the bars of long series, the "you are here" dot, a glow from the banner */
function tlDecorate(j, shown, id, today) {
  const zig = $("zig"); if (!zig) return;
  const day = s => Date.parse(s + "T12:00:00") || null;
  const dateOf = p => p.date || (p.year ? p.year + "-07-01" : "");
  const bands = [...new Set(shown.map(p => p.band_info).filter(Boolean))];
  const rel = (el, zr) => { const r = el.rvRect(); return { top: r.top - zr.top, bottom: r.bottom - zr.top, mid: r.top - zr.top + r.height / 2 }; };
  // 1. a gap of years gets the room it needs: no card over its label, and the end of a long series fits before the label
  zig.querySelectorAll(".tlgap").forEach(g => {
    const prev = g.previousElementSibling, next = g.nextElementSibling; if (!prev || !next) return;
    const pp = shown[Number(prev.dataset.i)], np = shown[Number(next.dataset.i)];
    const t0 = day(dateOf(pp)), tail = Math.max(0, ...bands.map(b => day(b.end)).filter(t => t > t0 && t < day(dateOf(np))).map(t => (t - t0) / 864e5 / 365));
    g.dataset.tail = tail;
    const zr = zig.rvRect(), pc = rel(prev.querySelector(".zcard"), zr), nc = rel(next.querySelector(".zcard"), zr);
    const py = rel(prev.querySelector(".zy"), zr).mid, ny = rel(next.querySelector(".zy"), zr).mid;
    const needFree = 96 - (nc.top - pc.bottom), needTail = tail ? (py + tail * YEAR_PX + 70) - ny : 0;
    const extra = Math.max(0, needFree, needTail);
    if (extra > 0) g.style.height = (g.offsetHeight + extra) + "px";
  });
  const zr = zig.rvRect(), cx = zr.width / 2;
  // the line ends where the last card ends, not below it
  const lastCard = [...zig.querySelectorAll(".zcard")].pop();
  if (lastCard) zig.style.setProperty("--tl-end", Math.max(0, zr.bottom - lastCard.rvRect().bottom) + "px");
  zig.querySelectorAll(".tlgap").forEach(g => {   // the label in the middle of the free stretch of line
    const prev = g.previousElementSibling, next = g.nextElementSibling; if (!prev || !next) return;
    const top = rel(prev.querySelector(".zcard"), zr).bottom, bottom = rel(next.querySelector(".zcard"), zr).top, gt = rel(g, zr).top;
    const tail = Number(g.dataset.tail) || 0, from = tail ? Math.max(top, rel(prev.querySelector(".zy"), zr).mid + tail * YEAR_PX + 14) : top;
    g.querySelector("span").style.top = ((from + bottom) / 2 - gt) + "px";
  });
  // 2. a date → a height on the line: straight between two entries; inside a gap, a series' last years first, then a jump
  const rows = [...zig.querySelectorAll(".zg2")].map(el => {
    const p = shown[Number(el.dataset.i)], zy = rel(el.querySelector(".zy"), zr), card = rel(el.querySelector(".zcard"), zr);
    const g = el.nextElementSibling && el.nextElementSibling.classList.contains("tlgap") ? el.nextElementSibling : null;
    return { p, y: zy.mid, t: day(dateOf(p)), side: el.classList.contains("l") ? "l" : "r", top: card.top - 8, bottom: card.bottom + 8, tail: g ? Number(g.dataset.tail) || 0 : null };
  }).filter(r => r.t);
  if (!rows.length) return;
  const yOf = iso => {
    const t = day(iso); if (!t) return null;
    if (t <= rows[0].t) return rows[0].y - Math.min(40, (rows[0].t - t) / 864e5 / 365 * YEAR_PX);
    for (let k = 0; k < rows.length - 1; k++) {
      const a = rows[k], b = rows[k + 1]; if (t > b.t) continue;
      if (a.tail != null) {   // a gap of years
        const yrs = (t - a.t) / 864e5 / 365, tailY = a.y + a.tail * YEAR_PX;
        if (yrs <= a.tail) return a.y + yrs * YEAR_PX;
        const tEnd = a.t + a.tail * 365 * 864e5;
        return tailY + (b.y - tailY) * ((t - tEnd) / Math.max(1, b.t - tEnd));
      }
      return a.y + (b.y - a.y) * ((t - a.t) / Math.max(1, b.t - a.t));
    }
    const last = rows[rows.length - 1]; return last.y + Math.min(90, (t - last.t) / 864e5 / 365 * YEAR_PX);
  };
  const busy = (side, y, pad = 0) => rows.some(r => r.side === side && y >= r.top - pad && y <= r.bottom + pad);
  const yearAt = y => rows.find(r => Math.abs(r.y - y) < 24);
  const add = (cls, css, html = "") => { const d = document.createElement("div"); d.className = cls; Object.assign(d.style, css); d.innerHTML = html; zig.appendChild(d); return d; };
  // the connectors between each year and its card (drawn by CSS, so measured here): labels keep off them too
  const cons = [...zig.querySelectorAll(".zg2")].map(el => {
    const zy = el.querySelector(".zy").rvRect(), card = el.querySelector(".zcard").rvRect(), y = zy.top + zy.height / 2;
    return el.classList.contains("l") ? { left: card.right, right: zy.left, top: y - 2, bottom: y + 2 } : { left: zy.right, right: card.left, top: y - 2, bottom: y + 2 };
  });
  // 3. long series: a bar beside the line (first on the right, next on the left...), from just above its first year to just below its end
  const barX = {};
  bands.forEach((b, k) => {
    const off = k % 2 ? -26 : 16, y1 = yOf(b.start), y2 = yOf(b.end); if (y1 == null || y2 == null) return;
    barX[k] = off;
    add(`tlbar b${k % 4}${b.ongoing ? " ongo" : ""}`, { left: (cx + off) + "px", top: (y1 - 16) + "px", height: Math.max(24, y2 - y1 + 32) + "px" }).title = b.title;
    let flip = 0;
    b.seasons.forEach(s => {
      const y0 = yOf(s.start); if (y0 == null) return;
      // the label never touches a card, a year, another label or the main line. With two or more series each keeps all
      // its labels on its own outer side (the bars mirror each other); a single series uses the free side, alternating.
      const own = off > 0 ? "r" : "l", other = own === "r" ? "l" : "r", txt = esc(`S${esc(s.n)} · ${String(s.start).slice(0, 4)}`);
      const lab = add(`tllb b${k % 4}`, { top: y0 + "px" }, txt), tick = add(`tltk b${k % 4}`, { top: y0 + "px" });
      const place = (side, y) => {
        lab.style.top = tick.style.top = y + "px";
        // the tick always leaves from the season bar; the label may cross the thin main line, nothing else
        if (side === "r") { tick.style.left = (cx + off + 10) + "px"; lab.style.right = ""; lab.style.left = (cx + off + 21) + "px"; }
        else { tick.style.left = (cx + off - 9) + "px"; lab.style.left = ""; lab.style.right = (zr.width - (cx + off - 11)) + "px"; }
        const r = lab.rvRect();
        if (cons.some(c => !(r.right + 2 <= c.left || r.left - 2 >= c.right || r.bottom + 4 <= c.top || r.top - 4 >= c.bottom))) return false;   // nor on a connector
        const hits = (q, pad = 2) => [...zig.querySelectorAll(q)].some(e => { if (e === lab) return false; const c = e.rvRect();
          return !(r.right + 3 <= c.left || r.left - 3 >= c.right || r.bottom + pad <= c.top || r.top - pad >= c.bottom); });
        return !hits(".zcard") && !hits(".zy", 7) && !hits(".tllb") && !hits(".tlgap span") && !hits(".tlbar:not(.b" + (k % 4) + ")");
      };
      const sides = bands.length > 1 ? [own] : (flip++ % 2 ? [other, own] : [own, other]);
      const tries = [];
      for (const side of sides) for (const dy of [0, 8, 16, 24, 32, -8, 40]) tries.push([side, y0 + dy]);
      if (!tries.find(([side, y]) => place(side, y))) { lab.remove(); tick.remove(); }   // no room at all: nothing, not a lonely tick
    });
  });
  // 4. "you are here": on the bar of the series you are watching, or just below the last entry you watched;
  //    its tag on the free side (opposite the card), never on a card
  // what the replay needs to draw on this timeline
  Object.assign(zig, { _yOf: yOf, _barX: barX, _bands: bands, _cx: cx });
  const pl = placeOf(j, today);
  if (pl) {
    const k = pl.kind === "band" ? bands.indexOf(pl.band) : -1, row = pl.kind === "part" ? rows.find(r => r.p === pl.last) : null;
    const at = pl.kind === "band" ? yOf(pl.date) : row ? row.y + 26 : null;
    if (at != null) {
      const x = k >= 0 && barX[k] != null ? cx + barX[k] - 2 : cx - 6;
      const side = row ? (row.side === "l" ? "r" : "l") : (!busy(barX[k] > 0 ? "r" : "l", at, 10) ? (barX[k] > 0 ? "r" : "l") : (barX[k] > 0 ? "l" : "r"));
      const key = "tldot:" + id, before = (() => { try { return localStorage.getItem(key); } catch (e) { return null; } })();
      let from = null;
      if (before && before !== pl.date + "|" + pl.tag) {
        const d0 = before.split("|")[0];
        if (pl.kind === "band") from = yOf(d0); else { const r0 = rows.find(r => dateOf(r.p) === d0 || String(r.p.year) === d0); from = r0 ? r0.y + 26 : null; }
      }
      const dot = add("tldot", { top: at + "px" }, `<i></i><span>${esc(pl.tag)}</span>`);
      const put = sd => { dot.classList.toggle("left", sd === "l"); if (sd === "l") { dot.style.left = ""; dot.style.right = (zr.width - x - 13) + "px"; } else { dot.style.right = ""; dot.style.left = x + "px"; } };
      const clash = () => { const r = dot.querySelector("span").rvRect();
        return [...zig.querySelectorAll(".tllb,.zcard,.zy")].filter(e => { const c = e.rvRect(); return !(r.right <= c.left || r.left >= c.right || r.bottom <= c.top || r.top >= c.bottom); }); };
      put(side);
      if (clash().length) { put(side === "l" ? "r" : "l"); if (clash().some(e => !e.classList.contains("tllb"))) put(side); }
      clash().forEach(e => { if (e.classList.contains("tllb")) e.style.visibility = "hidden"; });   // the dot's tag wins over a season label
      dot.style.top = (from != null ? from : at) + "px";
      if (from != null && Math.abs(from - at) > 1) setTimeout(() => { dot.classList.add("go"); dot.style.top = at + "px"; }, 500);   // wait, then glide slowly
      try { localStorage.setItem(key, pl.date + "|" + pl.tag); } catch (e) { /* private window */ }
    }
  }
  // 5. the background (0.8.16): the banner stays sharp on top, then goes
  //    on below it blurred and fading (.tlbg), into a night sky that gets darker down the page, with a few still stars.
  //    The artwork's colours are never spread over the page; no year lines (the years are on the timeline).
  const pg = document.querySelector(".tlpage"), hero = document.querySelector(".chero2"), fade = document.querySelector(".tlbg");
  if (pg) pg.classList.add("sky");
  if (pg && hero && fade) fade.style.top = Math.max(0, hero.offsetTop + hero.offsetHeight - 60) + "px";
  // 6. many chapters: the chart scrolls sideways, with arrows
  const bars = document.querySelector(".tlbars.many");
  if (bars) {   // one chapter per click; an arrow fades at its end
    const step = () => { const u = bars.querySelector("u"); return u ? u.offsetWidth + parseFloat(getComputedStyle(bars).columnGap || 8) : 22; };
    const sync = () => document.querySelectorAll("[data-tlb]").forEach(b => { b.disabled = Number(b.dataset.tlb) < 0 ? bars.scrollLeft < 2 : bars.scrollLeft + bars.clientWidth >= bars.scrollWidth - 2; });
    document.querySelectorAll("[data-tlb]").forEach(b => { b.onclick = () => smoothScroll(bars, Number(b.dataset.tlb) * step(), 380); });
    bars.addEventListener("scroll", debounce(sync, 60)); sync();
  }
}
/* the franchise in numbers: when it was on air, what it is made of, how long it takes, the best rated, the studios */
function aboutFranchise(j, today) {
  const parts = j.parts, info = j.info || {};
  const n = k => parts.filter(p => (p.kind || "Movie") === k).length;
  const made = [["TV", "series", "series"], ["ONA", "web series", "web series"], ["Movie", "movie"], ["OVA", "OVA"], ["Special", "special"]].map(([k, w, ws]) => n(k) ? plural(n(k), w, ws) : "").filter(Boolean).join(" · ");
  // from the first entry out to the last one out (a long series counts until its last episode)
  const years = parts.flatMap(p => [Number((p.date || "").slice(0, 4)), p.band_info ? Number(p.band_info.end.slice(0, 4)) : 0])
    .filter(y => y && y <= new Date().getFullYear());
  const eps = parts.reduce((a, p) => a + (p.episodes || p.aired || 0), 0);
  const mins = parts.reduce((a, p) => a + (p.episodes || p.aired || 0) * (p.minutes || (p.kind === "Movie" ? 100 : 24)), 0);
  const scored = parts.filter(p => p.score), avgScore = scored.length ? scored.reduce((a, p) => a + Number(p.score), 0) / scored.length : 0;
  const airing = parts.some(p => p.status_mal === "currently_airing"), coming = parts.find(p => p.status_mal === "not_yet_aired" || (p.date && p.date > today));
  const rows = [["On air", years.length ? Math.min(...years) + "–" + (airing ? "today" : Math.max(...years)) : ""], ["Made of", made], ["Episodes", eps ? eps.toLocaleString() + (airing ? " so far" : "") : ""],
    ["To watch it all", mins ? hmin(mins) : ""], ["Average score", avgScore ? avgScore.toFixed(2) + " on MyAnimeList" : ""],
    ["Status", airing ? "Still on air" : coming ? "More announced" : "Finished"], [(info.studios || []).length > 1 ? "Studios" : "Studio", (info.studios || []).join(", ")]].filter(r => r[1]);
  return `<div class="panel tlc tlab"><h4>About the franchise</h4><div class="tlabkv">${rows.map(([k, v]) => `<span>${esc(k)}</span><b>${esc(v)}</b>`).join("")}</div></div>`;
}
/* the two side columns about as long as each other: the last boxes of the longer one move to the shorter one while
   that brings them closer (the first box of each column stays where it is) */
function balanceSides() {
  const L = $("tlleft"), R = $("tlright"); if (!L || !R || getComputedStyle(L).position === "static") return;
  for (let k = 0; k < 4; k++) {
    const diff = R.offsetHeight - L.offsetHeight, from = diff > 0 ? R : L, to = diff > 0 ? L : R;
    const box = from.children.length > 1 ? from.lastElementChild : null;
    if (!box || box.offsetHeight + 16 >= Math.abs(diff)) break;   // moving it would not make them closer
    to.appendChild(box);
  }
}
/* ---------- Replay your journey: your plays, in time, along the timeline ---------- */
const RP_ICON = {
  play: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14l11-7z" fill="currentColor"/></svg>',
  pause: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 5h4v14H7zM13 5h4v14h-4z" fill="currentColor"/></svg>',
  back: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M11 6v12l-8-6zM20 6v12l-8-6z" fill="currentColor"/></svg>',
  fwd: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M13 6v12l8-6zM4 6v12l8-6z" fill="currentColor"/></svg>'
};
function rpSmooth(pts) {
  let d = `M${pts[0][0]},${pts[0][1]}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const [x0, y0] = pts[Math.max(0, i - 1)], [x1, y1] = pts[i], [x2, y2] = pts[i + 1], [x3, y3] = pts[Math.min(pts.length - 1, i + 2)];
    d += ` C${(x1 + (x2 - x0) / 6).toFixed(1)},${(y1 + (y2 - y0) / 6).toFixed(1)} ${(x2 - (x3 - x1) / 6).toFixed(1)},${(y2 - (y3 - y1) / 6).toFixed(1)} ${x2.toFixed(1)},${y2.toFixed(1)}`;
  }
  return d;
}
function startReplay(j, shown, data) {
  const zig = $("zig"), left = $("tlleft"); if (!zig || !zig._yOf || !left) return;
  stopReplay();
  const DAY = 864e5, plays = data.plays, P = j.parts;
  const t0 = plays[0].t - DAY / 2, t1 = plays[plays.length - 1].t + DAY / 2;
  const dayKey = t => new Date(t).toDateString(), perDay = {};
  plays.forEach(p => { perDay[dayKey(p.t)] = (perDay[dayKey(p.t)] || 0) + 1; });
  // where each play sits: its date on the timeline, on the bar of its series (or on the main line)
  const zr = zig.rvRect();
  const laneOf = p => { const b = P[p.p] && P[p.p].band_info, k = b ? zig._bands.indexOf(b) : -1; return k >= 0 && zig._barX[k] != null ? k : -1; };
  const xOf = lane => lane >= 0 ? zig._cx + zig._barX[lane] + 5 : zig._cx;
  plays.forEach(p => { p.y = zig._yOf(p.d); p.lane = laneOf(p); p.x = xOf(p.lane); });
  const ok = plays.filter(p => p.y != null); if (ok.length < 3) return;
  // what each play is (an episode, or the kind of its entry: Movie, OVA...), and the time watched so far (the real
  // length of each play when the viewing history knows it, else the usual length)
  const kindOf = p => /^S\d/.test(p.l) ? "episode" : ((P[p.p] || {}).kind || "Movie");
  let secs = 0; ok.forEach(p => { secs += p.s > 60 ? p.s : (kindOf(p) === "episode" ? 24 * 60 : 105 * 60); p.cs = secs; });
  // the gold trail: one continuous line per lane, one even gold (0.8.16: no lighter and darker pieces)
  const lanes = [...new Set(ok.map(p => p.lane))], trails = {};
  lanes.forEach(l => {
    const ps = ok.filter(p => p.lane === l), y0 = Math.min(...ps.map(p => p.y)), y1 = Math.max(...ps.map(p => p.y)), h = Math.max(6, y1 - y0 + 6);
    const w = l >= 0 ? 10 : 5, id = "rpg" + (l + 1);
    const el = document.createElement("div"); el.className = "rptrail";
    Object.assign(el.style, { left: (xOf(l) - w / 2) + "px", top: (y0 - 3) + "px", width: w + "px", height: h + "px" });
    el.innerHTML = `<svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#f5c518"/><stop offset="1" stop-color="#f5b418"/></linearGradient>
      <clipPath id="${id}c"><rect x="0" y="0" width="${w}" height="0" rx="${w / 2}"/></clipPath></defs>
      <rect width="${w}" height="${h}" rx="${w / 2}" fill="url(#${id})" clip-path="url(#${id}c)"/></svg>`;
    zig.appendChild(el);
    trails[l] = { y0: y0 - 3, h, clip: el.querySelector("clipPath rect"), max: 0 };
  });
  const dot = document.createElement("div"); dot.className = "rpdot"; dot.innerHTML = "<i></i><span></span>"; zig.appendChild(dot);
  const toast = document.createElement("div"); toast.className = "rptoast"; zig.appendChild(toast);
  zig.classList.add("replaying");
  // moments: binges, long breaks, a season done, a movie or OVA watched in between
  const moments = [], seasonPlays = {};
  ok.forEach((p, k) => {
    const s = /^S(\d+)/.exec(p.l), key = p.p + ":" + (s ? s[1] : "");
    (seasonPlays[key] = seasonPlays[key] || []).push(p);
    const prev = ok[k - 1];
    if (prev && p.t - prev.t > 45 * DAY) moments.push({ t: prev.t + DAY, y: prev.y, text: `<b>Break</b>: ${Math.round((p.t - prev.t) / DAY)} days without it` });
    if (perDay[dayKey(p.t)] >= 6 && (!prev || dayKey(prev.t) !== dayKey(p.t))) moments.push({ t: p.t, y: p.y, text: `<b>Binge!</b> ${esc(rpTally(ok.filter(q => dayKey(q.t) === dayKey(p.t)), kindOf))} on ${esc(new Date(p.t).toLocaleDateString(undefined, { day: "numeric", month: "long" }))}` });
    const kind = (P[p.p] || {}).kind || "";
    if (!/^S\d/.test(p.l) && !(prev && prev.p === p.p)) moments.push({ t: p.t, y: p.y, part: p.p, text: `<b>${esc((P[p.p] || {}).title || "")}</b>${ok.some(q => q.lane >= 0) ? ", watched in between" : ""}` });
    const next = ok[k + 1], ns = next && /^S(\d+)/.exec(next.l);
    if (s && seasonPlays[key].length >= 5 && (!next || next.p !== p.p || (ns && ns[1] !== s[1])) && kind !== "Movie") {
      const d = Math.max(1, Math.round((p.t - seasonPlays[key][0].t) / DAY));
      moments.push({ t: p.t, y: p.y, text: `<b>Season ${esc(s[1])} done</b> in ${plural(d, "day")}` });
    }
  });
  moments.sort((a, b) => a.t - b.t);
  // the replay's own clock (0.8.16): the dot moves at ONE speed along the line (GLIDE pixels per unit
  // of the clock), whatever the dates. Plays of one evening in the same spot go by with the dot still and the counter
  // running; a break of more than 45 days is one short wait (BREAK) while the date runs on. Nothing else stops it.
  const GLIDE = 25, BREAK = 1.6;   // one unit is about 0.45 s at 1×: a long break waits about 0.7 s
  ok.forEach((p, k) => {
    if (!k) { p.v = 0; p.wait = 0; return; }
    const a = ok[k - 1], dist = Math.hypot(p.x - a.x, p.y - a.y);
    p.wait = p.t - a.t > 45 * DAY ? BREAK : 0;
    p.v = a.v + p.wait + Math.max(dist / GLIDE, 0.06);
  });
  const V = ok[ok.length - 1].v + 0.5;
  const vOfT = t => {   // a real date -> the replay's clock (for the moments)
    if (t <= ok[0].t) return 0;
    for (let k = 1; k < ok.length; k++) if (t <= ok[k].t) { const a = ok[k - 1], b = ok[k]; return a.v + (b.v - a.v) * (b.t > a.t ? (t - a.t) / (b.t - a.t) : 1); }
    return ok[ok.length - 1].v;
  };
  moments.forEach(m => { m.v = vOfT(m.t); });
  // weekly curve
  const weeks = []; for (let t = t0; t <= t1 + 7 * DAY; t += 7 * DAY) weeks.push(ok.filter(p => p.t >= t && p.t < t + 7 * DAY).length);
  const W = 270, H = 70, wmax = Math.max(1, ...weeks), wx = k => weeks.length > 1 ? k * W / (weeks.length - 1) : 0, wy = w => H - 5 - (H - 12) * w / wmax;
  const wave = rpSmooth(weeks.length > 1 ? weeks.map((w, k) => [wx(k), wy(w)]) : [[0, wy(weeks[0])], [W, wy(weeks[0])]]);
  const unit = P.some(p => /^S\d/.test((ok.find(q => q.p === P.indexOf(p)) || {}).l || "")) ? "episodes" : "watched";
  const total = data.total || ok.length;
  left._old = left.innerHTML;
  left.innerHTML = `<div class="panel tlc rppanel"><div class="rphead"><h4>Replay your journey</h4><button class="rpx" id="rpx" title="Close the replay" aria-label="Close">✕</button></div>
    <div class="rpring"><svg viewBox="0 0 100 100"><defs><linearGradient id="rprg" x1="0" x2="1"><stop offset="0" stop-color="#c084fc"/><stop offset="1" stop-color="#f5c518"/></linearGradient></defs>
      <circle cx="50" cy="50" r="45" fill="none" stroke="var(--line)" stroke-width="6"/><circle id="rprc" cx="50" cy="50" r="45" fill="none" stroke="url(#rprg)" stroke-width="6" stroke-linecap="round" stroke-dasharray="282.7" stroke-dashoffset="282.7"/></svg>
      <div class="rpin"><b id="rpn">0</b><small>${unit}</small><span id="rpd"></span></div></div>
    <div class="rpchips"><span>that day <b id="rpday">0</b></span><span id="rpwhat"></span><span><b id="rph">0 h</b></span></div>
    <div class="rpctr"><button class="rprnd" data-j="-.05" title="Back" aria-label="Back">${RP_ICON.back}</button><button class="rpplay" id="rppl" aria-label="Play">${RP_ICON.play}</button>
      <button class="rprnd" data-j=".05" title="Forward" aria-label="Forward">${RP_ICON.fwd}</button><span class="rpspeed" id="rpsp"><span data-s="1" class="on">1×</span><span data-s="2">2×</span><span data-s="4">4×</span></span></div>
    <div class="rpscrub" id="rpsc"><div class="tk"></div><div class="fl" id="rpsf"></div><div class="th" id="rpst"></div></div>
    <div class="rpfrom small muted">Start from <span class="dpick" id="rpfrom"><input type="hidden" value="${esc(isoDay(new Date(ok[0].t)))}"><button type="button" class="dpbtn"></button></span></div>
    <svg class="rpwave" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none"><defs><linearGradient id="rpwa" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#f5c518" stop-opacity=".45"/><stop offset="1" stop-color="#f5c518" stop-opacity="0"/></linearGradient></defs>
      <path d="${wave} L${W},${H} L0,${H} Z" fill="url(#rpwa)"/><path d="${wave}" fill="none" stroke="#f5c518" stroke-width="2" vector-effect="non-scaling-stroke"/><circle id="rpwp" r="4.5" fill="#f5c518"/></svg>
    <div class="small dim">${data.source === "tautulli" ? "Every play, from " + esc(data.history || "Tautulli") : "Last plays seen by your media server (Tautulli or Tracearr give every play)"} · week by week</div></div>`;
  // replay clock → where the dot is: always moving, at an even pace, from one play to the next
  const at = v => { let i = 0; while (i < ok.length && ok[i].v <= v) i++; if (!i) return { i: 0, f: 0 }; if (i >= ok.length) return { i: ok.length - 1, f: 0 };
    const a = ok[i - 1], b = ok[i]; return { i: i - 1, f: Math.min(1, (v - a.v) / (b.v - a.v)) }; };
  const DUR = Math.min(150000, Math.max(45000, V * 450));   // 1×: between 45 s and 2½ min, slow enough to read the moments
  const R = { pos: 0, playing: false, speed: 1, last: 0, dt: 16, hold: 0, sx: null, sy: null, done: false, raf: 0 };
  replayState = R;
  const draw = () => {
    const v = V * R.pos, { i, f } = at(v), a = ok[i], b = ok[Math.min(ok.length - 1, i + 1)];
    const t = R.pos >= 1 ? t1 : a.t + (b.t - a.t) * f;   // the date shown runs quickly through the breaks
    const span = b.v - a.v, w = Math.min(b.wait || 0, span), fp = span > w ? Math.max(0, (f * span - w) / (span - w)) : 0;   // still while it waits
    const tx = a.x + (b.x - a.x) * fp, ty = a.y + (b.y - a.y) * fp;   // also between a bar and the line: a straight glide
    const kf = 1 - Math.exp(-(R.dt || 16) / 70);   // a soft follow, the same at any frame rate
    R.sx = R.sx == null ? tx : R.sx + (tx - R.sx) * kf; R.sy = R.sy == null ? ty : R.sy + (ty - R.sy) * kf;
    dot.style.left = R.sx + "px"; dot.style.top = R.sy + "px";
    const n = ok.filter(p => p.v <= v).length, cur = n ? ok[n - 1] : null;
    dot.querySelector("span").textContent = cur ? cur.l.slice(0, 26) : "";
    // 0.8.16: the gold follows the dot itself on its line, not only the plays it reached (it went grey
    // behind the dot until the next play, then came back)
    const lane = a.lane === b.lane ? a.lane : (fp < .5 ? a.lane : b.lane);
    lanes.forEach(l => { const tr = trails[l], reach = ok.filter(p => p.lane === l && p.v <= v).reduce((m, p) => Math.max(m, p.y), -1e9);
      const to = l === lane ? Math.max(reach, R.sy) : reach;
      tr.max = Math.max(0, to - tr.y0 + 4); tr.clip.setAttribute("height", Math.min(tr.h, tr.max)); });
    $("rpn").textContent = n.toLocaleString(); $("rpd").textContent = new Date(t).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
    $("rpday").textContent = perDay[dayKey(t)] || 0; $("rph").textContent = Math.round((cur ? cur.cs : 0) / 3600) + " h";
    $("rpwhat").textContent = cur ? ((P[cur.p] || {}).title || "").slice(0, 22) : "";
    $("rprc").setAttribute("stroke-dashoffset", 282.7 * (1 - Math.min(1, n / total)));
    $("rpsf").style.width = R.pos * 100 + "%"; $("rpst").style.left = R.pos * 100 + "%";
    const wk = Math.min(weeks.length - 1, (t - t0) / (7 * DAY)), k0 = Math.floor(wk), fr = wk - k0;
    $("rpwp").setAttribute("cx", wx(wk)); $("rpwp").setAttribute("cy", wy(weeks[k0] + ((weeks[k0 + 1] ?? weeks[k0]) - weeks[k0]) * fr));
    const mo = R.playing && moments.find(m => !m.shown && m.v <= v);
    if (mo) {
      moments.filter(m => m.v <= v).forEach(m => { m.shown = true; });
      // 0.8.16: the dot stops for a moment beside the note so it can be read; the note goes when it moves on
      toast.innerHTML = mo.text; toast.style.top = R.sy + "px"; toast.classList.add("show");
      zig.querySelectorAll(".zg2").forEach(el => el.classList.toggle("rplit", mo.part != null && shown[Number(el.dataset.i)] === P[mo.part]));
      R.hold = 1400 / Math.min(2, R.speed); clearTimeout(R.tt);
    }
    if (R.pos >= 1 && R.playing) { R.playing = false; $("rppl").innerHTML = RP_ICON.play; summary(); }
  };
  const loop = now => {
    if (!R.playing) return;
    const dt = Math.min(60, now - (R.last || now)); R.last = now;
    R.dt = dt;
    if (R.hold > 0) { R.hold -= dt; if (R.hold <= 0) toast.classList.remove("show"); }   // reading a moment: the dot waits
    else R.pos = Math.min(1, R.pos + dt * R.speed * Math.min(1, .35 + R.pos * 30) / DUR);   // a soft start, then one pace
    draw(); R.raf = requestAnimationFrame(loop);
  };
  const settle = () => { if (!R.playing && $("rpsc")) { draw(); R.raf = requestAnimationFrame(settle); } };
  const toggle = () => {
    if (R.pos >= 1) { R.pos = 0; moments.forEach(m => { m.shown = false; }); rpCloseSum(); }
    R.playing = !R.playing; R.last = 0; $("rppl").innerHTML = R.playing ? RP_ICON.pause : RP_ICON.play;
    cancelAnimationFrame(R.raf); R.raf = requestAnimationFrame(R.playing ? loop : settle);
  };
  const summary = () => rpSummary(j, data, ok, P, seasonPlays, kindOf, () => { R.pos = 1; toggle(); });
  $("rppl").onclick = toggle;
  $("rpx").onclick = stopReplay;
  R.toggle = toggle;   // the spacebar plays and pauses
  datePicker($("rpfrom"), isoDay(new Date(ok[ok.length - 1].t)), day => {   // start from a chosen date: the replay's clock at that day
    const t = Date.parse(day + "T00:00:00"); if (!t) return;
    R.pos = Math.max(0, Math.min(1, vOfT(t) / V)); moments.forEach(m => { m.shown = m.v <= V * R.pos; });
    rpCloseSum();
    if (!R.playing) toggle();
  }, { min: isoDay(new Date(ok[0].t)), end: "Last play" });
  left.querySelectorAll("[data-s]").forEach(b => { b.onclick = () => { R.speed = +b.dataset.s; left.querySelectorAll("[data-s]").forEach(x => x.classList.toggle("on", x === b)); }; });
  left.querySelectorAll("[data-j]").forEach(b => { b.onclick = () => { R.pos = Math.max(0, Math.min(1, R.pos + +b.dataset.j)); moments.forEach(m => { m.shown = m.v <= V * R.pos; }); if (!R.playing) { cancelAnimationFrame(R.raf); R.raf = requestAnimationFrame(settle); } }; });
  const sc = $("rpsc");
  sc.onpointerdown = e => {
    const set = ev => { const r = sc.rvRect(); R.pos = Math.max(0, Math.min(1, (ev.clientX / ZF() - r.left) / r.width)); moments.forEach(m => { m.shown = m.v <= V * R.pos; }); };
    set(e); if (!R.playing) { cancelAnimationFrame(R.raf); R.raf = requestAnimationFrame(settle); }
    const mv = ev => set(ev), up = () => { removeEventListener("pointermove", mv); removeEventListener("pointerup", up); };
    addEventListener("pointermove", mv); addEventListener("pointerup", up);
  };
  draw(); toggle();   // it starts right away
}
/* ---------- Your journey, in numbers (0.8.16): in the middle of the screen wherever you scrolled,
   closed by ✕, Close, a click outside or Esc; every number says what it counts; curiosities that are true for you ---------- */
const RP_NOUN = { episode: ["episode", "episodes"], Movie: ["movie", "movies"], OVA: ["OVA", "OVAs"], ONA: ["ONA", "ONAs"],
  Special: ["special", "specials"], Music: ["music video", "music videos"], TV: ["episode", "episodes"] };
function rpNoun(k, n) { const w = RP_NOUN[k] || [String(k).toLowerCase(), String(k).toLowerCase() + "s"]; return n.toLocaleString() + " " + w[n === 1 ? 0 : 1]; }
/* "17 episodes", "80 episodes, 2 movies and 1 OVA" */
function rpTally(ps, kindOf) {
  const c = {}; ps.forEach(p => { const k = kindOf(p); c[k] = (c[k] || 0) + 1; });
  const xs = Object.entries(c).sort((a, b) => (b[0] === "episode") - (a[0] === "episode") || b[1] - a[1]).map(([k, n]) => rpNoun(k, n));
  return xs.length > 1 ? xs.slice(0, -1).join(", ") + " and " + xs[xs.length - 1] : (xs[0] || "");
}
function rpCloseSum() { document.querySelectorAll(".rpsumbg").forEach(e => e.remove()); }
function rpSummary(j, data, ok, P, seasonPlays, kindOf, again) {
  rpCloseSum();
  const DAY = 864e5, first = ok[0], last = ok[ok.length - 1];
  const day = (t, o) => new Date(t).toLocaleDateString(undefined, o || { day: "numeric", month: "short", year: "numeric" });
  const month = t => day(t, { month: "short", year: "numeric" });
  const one = k => (RP_NOUN[k] || [String(k).toLowerCase()])[0];
  const span = Math.round((last.t - first.t) / DAY);
  const airing = P.filter(p => p.date).map(p => p.date).sort(), airYears = airing.length ? (+airing[airing.length - 1].slice(0, 4)) - (+airing[0].slice(0, 4)) : 0;
  const hours = Math.round(last.cs / 3600), real = ok.some(p => p.s > 60);
  const key = p => p.k || p.p + "|" + p.l, keys = new Set(ok.map(key)), total = Math.max(data.total || 0, keys.size);
  const left = total - keys.size, recent = ok.filter(p => p.t > Date.now() - 90 * DAY).length / 90;
  const eta = left && recent ? new Date(Date.now() + left / recent * DAY) : null;
  const heroes = [
    [span >= 60 ? Math.round(span / 30.4) + " months" : plural(Math.max(1, span), "day"),
      `from your first ${one(kindOf(first))} (${day(first.t)}) to your last (${day(last.t)})${airYears ? `. It took ${plural(airYears, "year")} to come out` : ""}`],
    [plural(hours, "hour"), "spent watching it" + (real ? "" : " (from the usual length of each)") + (hours >= 24 ? `, about ${plural(Math.round(hours / 24 * 10) / 10, "day")} without sleep` : "")],
    // 0.8.16: plainer words
    [`${keys.size.toLocaleString()} of ${total.toLocaleString()}`, `watched so far: ${Math.round(100 * keys.size / total)}% of the whole ${j.kind === "series" ? "series" : j.source === "MyAnimeList" ? "franchise" : "collection"}`
      + (eta ? `. At your pace of the last 3 months, you finish around ${month(eta)}` : "")]];
  const cur = [];   // [icon, bold, the rest]
  const seas = Object.values(seasonPlays).filter(v => v.length >= 5 && /^S\d/.test(v[0].l))
    .map(v => ({ n: v[0].l.split(" ")[0].slice(1), eps: v.length, d: Math.max(1, Math.round((v[v.length - 1].t - v[0].t) / DAY)) })).sort((a, b) => a.d - b.d);
  if (seas.length) cur.push(["⚡", plural(seas[0].d, "day"), `for Season ${esc(seas[0].n)} (${rpNoun("episode", seas[0].eps)})${seas.length > 1 ? ", your fastest season" : ""}`]);
  const byDay = {}; ok.forEach(p => { const d = new Date(p.t).toDateString(); (byDay[d] = byDay[d] || []).push(p); });
  const days = Object.values(byDay), best = days.slice().sort((a, b) => b.length - a.length)[0];
  if (best && best.length >= 3) cur.push(["🔥", rpTally(best, kindOf), `on ${day(best[0].t)}, your best day`]);
  if (days.length >= 3) {
    const kinds = {}; ok.forEach(p => { kinds[kindOf(p)] = (kinds[kindOf(p)] || 0) + 1; });
    const top = Object.entries(kinds).sort((a, b) => b[1] - a[1])[0], avg = ok.length / days.length;
    const what = top[1] >= .8 * ok.length ? (RP_NOUN[top[0]] || [top[0], top[0] + "s"])[1] : "plays";
    cur.push(["📅", `${avg >= 10 ? Math.round(avg) : String(Math.round(avg * 10) / 10)} ${what} a day`, `on average, on the ${days.length} days you watched`]);
  }
  let gap = null; ok.forEach((p, k) => { if (k && (!gap || p.t - ok[k - 1].t > gap[1].t - gap[0].t)) gap = [ok[k - 1], p]; });
  if (gap && gap[1].t - gap[0].t > 20 * DAY) cur.push(["⏸", plural(Math.round((gap[1].t - gap[0].t) / DAY), "day"), `without it, from ${month(gap[0].t)} to ${month(gap[1].t)}, your longest break`]);
  const ds = [...new Set(ok.map(p => { const d = new Date(p.t); return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime(); }))].sort((a, b) => a - b);
  let run = 1, streak = 1; ds.forEach((d, k) => { if (k) { run = Math.round((d - ds[k - 1]) / DAY) === 1 ? run + 1 : 1; streak = Math.max(streak, run); } });
  if (streak >= 3) cur.push(["📆", `${streak} days in a row`, "watching it, your longest streak"]);
  if (ok.length >= 10) {
    const share = f => Math.round(100 * ok.filter(p => f(new Date(p.t).getHours())).length / ok.length);
    const night = share(h => h >= 22 || h < 5), morning = share(h => h >= 5 && h < 12);
    if (night >= 50) cur.push(["🌙", "Mostly at night", `: ${night}% after 22:00`]);
    else if (morning >= 50) cur.push(["🌅", "Mostly in the morning", `: ${morning}% before noon`]);
  }
  const label = p => { const t = (P[p.p] || {}).title || "";   // "Frieren S2 E5"; a season's own entry is only "S2 E5"
    return kindOf(p) !== "episode" ? (t || p.l) : (!t || /^season \d+$/i.test(t) ? p.l : t + " " + p.l); };
  const seen = new Set(), soon = [];
  ok.forEach(p => { const k = key(p); if (seen.has(k)) return; seen.add(k);
    if (/^\d{4}-\d{2}-\d{2}$/.test(p.d || "")) { const lag = Math.floor((p.t - Date.parse(p.d + "T00:00:00")) / DAY); if (lag >= 0 && lag <= 3) soon.push([lag, p]); } });
  if (soon.length) { const [lag, p] = soon.sort((a, b) => a[0] - b[0] || b[1].t - a[1].t)[0];
    cur.push(["🚀", lag ? `${plural(lag, "day")} after it came out` : "The day it came out", `: ${label(p)}${soon.length > 1 ? ` (and ${soon.length - 1} more within 3 days)` : ""}`]); }
  const times = {}; ok.forEach(p => { times[key(p)] = (times[key(p)] || 0) + 1; });
  const re = Object.entries(times).filter(([, n]) => n >= 2).sort((a, b) => b[1] - a[1]);
  if (re.length) { const p = ok.find(q => key(q) === re[0][0]); cur.push(["↺", re[0][1] === 2 ? "Watched twice" : `Watched ${re[0][1]} times`, `: ${label(p)}${re.length > 1 ? ` (${re.length - 1} more you watched again)` : ""}`]); }
  const rated = P.filter((p, i) => p.my_rating != null && ok.some(q => q.p === i)).sort((a, b) => b.my_rating - a.my_rating);
  if (rated.length >= 2) cur.push(["⭐", rated[0].title, `is your favourite (your rating ${fmtN(rated[0].my_rating)})`]);
  if (kindOf(first) !== "episode" && ok.some(p => kindOf(p) === "episode")) cur.push(["🎬", `You started with the ${one(kindOf(first))}`, `: ${label(first)}, then the rest`]);
  const box = document.createElement("div"); box.className = "rpsumbg";
  box.innerHTML = `<div class="rpsum" role="dialog" aria-modal="true" aria-labelledby="rpsh"><button type="button" class="rpsx" id="rpsx" aria-label="Close">✕</button>
    <h3 id="rpsh">Your journey, in numbers</h3><div class="rpsub">${esc([j.name, rpTally([...new Map(ok.map(p => [key(p), p])).values()], kindOf) + " watched"].filter(Boolean).join(" · "))}</div>
    <div class="rpsg">${heroes.map(([a, b]) => `<div><b>${esc(a)}</b><small>${esc(b)}</small></div>`).join("")}</div>
    ${cur.length ? `<h4 class="rpch">Curiosities</h4><ul class="rpcur">${cur.slice(0, 8).map(([i, b, t]) => `<li><span aria-hidden="true">${esc(i)}</span><span><b>${esc(b)}</b>${esc(t.startsWith(":") ? t : " " + t)}</span></li>`).join("")}</ul>` : ""}
    <div class="row" style="margin-top:16px"><button class="btn-g" id="rpagain">↺ Replay again</button><button class="btn-g" id="rpclose">Close</button></div></div>`;
  document.body.appendChild(box);
  box.onclick = e => { if (e.target === box) stopReplay(); };   // a click outside closes it
  $("rpsx").onclick = stopReplay; $("rpclose").onclick = stopReplay;
  $("rpagain").onclick = () => { rpCloseSum(); again(); };
  $("rpclose").focus({ preventScroll: true });
}
let replayState = null;
document.addEventListener("keydown", e => {   // spacebar: play / pause the replay (not while typing)
  const el = e.target && e.target.closest ? e.target : null;
  if (e.key !== " " || !replayState || !replayState.toggle || (el && el.closest("input,textarea,select,button,[contenteditable]"))) return;
  e.preventDefault(); replayState.toggle();
});
function stopReplay() {
  const R = replayState; if (R) { R.playing = false; cancelAnimationFrame(R.raf); clearTimeout(R.tt); }
  replayState = null;
  const zig = $("zig"), left = $("tlleft");
  rpCloseSum();
  if (zig) { zig.querySelectorAll(".rptrail,.rpdot,.rptoast,.rpsum").forEach(e => e.remove()); zig.classList.remove("replaying"); zig.querySelectorAll(".rplit").forEach(e => e.classList.remove("rplit")); }
  if (left && left._old != null) { left.innerHTML = left._old; left._old = null; const b = $("rpgo"); if (b && left._launch) b.onclick = left._launch; }
}
window.addEventListener("hashchange", () => { if (replayState) stopReplay(); });
document.addEventListener("keydown", e => { if (e.key === "Escape" && document.querySelector(".rpsumbg")) stopReplay(); });   // 0.8.16: Esc closes the numbers
/* the countdown to the next release (timeline page, right) */
function startCountdown() {
  clearInterval(startCountdown.t);
  const tick = () => document.querySelectorAll(".tlcd[data-at]").forEach(el => {
    const ms = new Date(el.dataset.at) - new Date();
    if (ms <= 0) { el.innerHTML = '<b class="ok">Out now</b>'; return; }
    const d = Math.floor(ms / 864e5), h = Math.floor(ms / 36e5) % 24, m = Math.floor(ms / 6e4) % 60, s = Math.floor(ms / 1e3) % 60;
    el.innerHTML = [[d, "days"], [h, "hours"], [m, "min"], [s, "sec"]].map(([v, l]) => `<span><b>${String(v).padStart(l === "days" ? 1 : 2, "0")}</b><small>${l}</small></span>`).join("");
  });
  tick();
  if (document.querySelector(".tlcd[data-at]")) startCountdown.t = setInterval(() => { if (!document.querySelector(".tlcd[data-at]")) clearInterval(startCountdown.t); else tick(); }, 1000);
}
/* 0.9.6: the marks on the line are placed by measure: with another window width the page is drawn again, where it was.
   Not during a replay, nor with a window open over the page */
let tlWidth = window.innerWidth, tlTimer = null;
window.addEventListener("resize", () => { clearTimeout(tlTimer); tlTimer = setTimeout(tlResized, 300); });
async function tlResized() {
  if (window.innerWidth === tlWidth) return;
  tlWidth = window.innerWidth;
  const at = current;
  if (!/^collection\//.test(at) || !$("zig") || $("rpx") || document.querySelector(".rpsum") || !$("modal").hidden) return;
  const y = window.scrollY;
  await viewCollection(at.split("/")[1]);
  if (current === at) window.scrollTo(0, y);
}
