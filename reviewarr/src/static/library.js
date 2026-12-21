/* ======================================================================
   LIBRARY (moved out of app.js in 0.8.3): Movies, Shows and Anime. Top row: status, genre, Sort and the view;
   second row: the custom filter (filters.js) and the text filter. 0.8.3: Audience rating uses the
   source chosen in Preferences, Metascore is its own sort, titles without the rating sorted on stay at the end.
   Uses app.js / filters.js helpers at call time (api, card, listRow, bannerCard, pref, lf*...), so it loads before app.js.
   ====================================================================== */
let libCache = { cat: null, items: [] }, libLimit = 120;
const CAT_NAMES = { movie: "Movies", show: "Shows", anime: "Anime" };

/* the rating shown small on the posters when sorting by a rating: {src (its colour), txt} */
function rateOf(it, sort) {
  if (sort === "rating") return { src: "me", txt: it.my_rating != null ? fmtN(it.my_rating) : "" };
  if (sort === "aud") return audOf(it);
  if (sort === "meta") { const v = ratingOf(it, "meta"); return { src: "meta", txt: v == null ? "" : fmtRating("meta", v) }; }
  return null;
}
function rateLegend(list, sort) {
  const used = [...new Set(list.map(i => (rateOf(i, sort) || {})).filter(r => r.txt).map(r => r.src))];
  return used.length ? `<span class="leg3">${used.map(s => `<span><i class="${esc(s)}"></i>${esc(RSRC_SHORT[s] || s)}</span>`).join("")}</span>` : "";
}
const RATING_SORTS = new Set(["rating", "aud", "meta"]);

async function viewLibrary(cat, soft) {
  if (!CAT_NAMES[cat]) cat = "movie";
  if (!soft || libCache.cat !== cat) {
    page.innerHTML = `<h1 class="h1">${esc(CAT_NAMES[cat])}</h1><p class="sub">Loading…</p>`;
    const j = await api("/api/library?cat=" + cat);
    libCache = { cat, items: j.items || [] };
    if (!soft) libLimit = 120;
  }
  const saved = pref("lib", {});
  const st = Object.assign({ status: "all", genre: "", sort: "added", desc: true, mode: "grid", cf: "", manual: false }, saved[cat] || {}, { q: (libCache.q && libCache.q[cat]) || "" });
  if (cat === "movie" && st.status === "progress") st.status = "all";
  if (st.cf && st.cf !== "draft" && !lfFind(st.cf)) st.cf = "";       // a filter deleted on another device
  if (st.cf === "draft" && !LF_DRAFT[cat]) st.cf = "";                 // a one-shot filter lives until the page is left
  const save = () => { const all = pref("lib", {}); all[cat] = Object.assign({}, st); delete all[cat].q; if (all[cat].cf === "draft") all[cat].cf = ""; setPref("lib", all); };
  const items = libCache.items;
  const genres = [...new Set(items.flatMap(i => i.genres || []))].sort((a, b) => a.localeCompare(b));
  const active = () => (st.cf === "draft" ? LF_DRAFT[cat] : lfFind(st.cf));
  const base = () => { const f = active();
    return items.filter(i => (!st.q || i.label.toLowerCase().includes(st.q.toLowerCase())) && (!st.genre || (i.genres || []).includes(st.genre)) &&
      (!st.manual || (i.f && i.f.manual)) && (!f || lfMatch(f.root, i))); };
  function sorted(list) {
    const keys = {
      name: i => i.label.toLowerCase(), year: i => i.released || String(i.year || "0000"), rating: i => i.my_rating,
      aud: i => audOf(i).v, meta: i => ratingOf(i, "meta"), watched: i => i.watched_at || "", runtime: i => i.minutes || 0, added: i => i.added || ""
    };
    const k = keys[st.sort] || keys.added, rated = RATING_SORTS.has(st.sort);
    return list.slice().sort((a, b) => {
      const x = k(a), y = k(b);
      if (rated && (x == null) !== (y == null)) return x == null ? 1 : -1;   // without that rating: always at the end
      let c = x == null && y == null ? 0 : x < y ? -1 : x > y ? 1 : 0;
      if (st.desc) c = -c;
      return c || (a.label.toLowerCase() < b.label.toLowerCase() ? -1 : 1);
    });
  }
  function sortName(k) {
    if (k !== "aud") return { added: "Date added", name: "Title", year: "Release date", rating: "My rating", meta: "Metascore", watched: "Last watched", runtime: "Runtime" }[k];
    const src = audSrc(cat);
    return "Audience rating" + (src !== "auto" && LF_SOURCES[src] ? " (" + LF_SOURCES[src].name + ")" : "");
  }
  function render(animate) {
    const b = base(), cnt = { all: b.length, watched: 0, progress: 0, unwatched: 0 };
    b.forEach(i => { cnt[i.status]++; });
    const vis = sorted(b.filter(i => st.status === "all" || i.status === st.status));
    const watched = items.filter(i => i.status === "watched").length, reviewed = items.filter(i => i.reviewed).length, nNew = items.filter(i => i.new).length;
    const coll = st.mode === "coll" && cat !== "show";
    const legend = st.mode === "grid" ? rateLegend(vis.slice(0, libLimit), st.sort) : "";
    const sorts = ["added", "name", "year", "rating", "aud", "meta", "watched"].concat(cat === "movie" ? ["runtime"] : []);
    page.innerHTML = `<div class="lhead"><h1 class="h1">${esc(CAT_NAMES[cat])}</h1><span class="sp"></span><button type="button" class="btn" id="madd" title="Add a movie or a show that is not on your media server">+ Add a title</button></div>
      <p class="sub" id="lsub">${coll ? (cat === "anime" ? "Franchises from MyAnimeList" : "Collections from TMDB") : `${plural(items.length, "title")} · ${watched} watched · ${reviewed} reviewed${nNew ? ` · <span class="score">${nNew} new</span>` : ""}`}</p>
      <div class="bar">${coll ? "" : `<div class="chips" id="lstat">${[["all", "All"], ["watched", "Watched"], ["progress", "In progress"], ["unwatched", "Unwatched"]].filter(x => !(cat === "movie" && x[0] === "progress")).map(([k, l]) => `<span class="chip ${st.status === k ? "on" : ""}" data-s="${k}">${l}<b>${cnt[k]}</b></span>`).join("")}<span class="chip ${st.manual ? "on" : ""}" id="lman" title="Only the titles you added by hand">Manual<b>${esc(items.filter(i => i.f && i.f.manual).length)}</b></span></div>`}
        <span class="sp"></span>
        ${coll ? "" : `${genres.length ? `<select id="lgenre"><option value="">All genres</option>${genres.map(g => `<option ${g === st.genre ? "selected" : ""}>${esc(g)}</option>`).join("")}</select>` : ""}
        <span class="sortbox"><span class="row" style="gap:8px;flex-wrap:nowrap"><select id="lsort">${sorts.map(k => `<option value="${k}" ${k === st.sort ? "selected" : ""}>Sort: ${esc(sortName(k))}</option>`).join("")}</select>
        <button id="ldir" title="Reverse the order">${st.desc ? "↓" : "↑"}</button></span>${legend}</span>`}${coll ? '<span id="csortslot"></span>' : ""}${viewSwitch("lmode", st.mode, cat === "show" ? ["grid", "list", "banner"] : ["grid", "list", "banner", "coll"], { coll: cat === "anime" ? "◫ Franchises" : "◫ Collections" })}</div>
      ${coll ? "" : `<div class="bar lfbar">${lfButton(active())}<input type="search" id="lq" placeholder="Search…" value="${esc(st.q)}"><span class="sp"></span>
        ${nNew ? `<span class="chip" id="lseen">Mark all as seen</span>` : ""}${st.mode === "grid" ? sizeSlider() : ""}</div>`}
      <div id="lbody">${body(vis)}</div>
      ${!coll && vis.length > libLimit ? `<div style="text-align:center;margin-top:20px"><button id="lmore">Show more (${vis.length - libLimit} left)</button></div>` : ""}`;
    wire();
    if (animate) lfAnimateIn($("lbody"));
  }
  function body(vis) {
    if (!items.length) return `<div class="empty">${esc(STATE.plex ? "Nothing here yet. Run a scan to read your library." : "Connect a media server first.")}${cat === "anime" ? '<div class="small" style="margin-top:8px">A title counts as anime when its library name contains "anime", it has the Anime genre, or it is Animation made in Japan.</div>' : ""}</div>`;
    if (st.mode === "coll" && cat !== "show") return '<div id="colbox"><div class="small muted">Loading…</div></div>';
    if (!vis.length) return `<div class="empty">Nothing matches these filters.</div>`;
    const part = vis.slice(0, libLimit);
    const score = i => { const r = rateOf(i, st.sort); return r && r.src !== "me" ? (r.txt || "–") : undefined; };   // the list shows the rating sorted on
    if (st.mode === "list") return `<div class="panel blist">${part.map(i => listRow(i, [i.year, (i.genres || []).slice(0, 3).join(", "), i.air].filter(Boolean).join(" · "), { scoreTxt: score(i) })).join("")}</div>`;
    if (st.mode === "banner") return `<div class="banners">${part.map(i => bannerCard(i, [LEVEL[i.level], i.year, (i.genres || []).slice(0, 2).join(", ")].filter(Boolean).join(" · "), statusText(i) + (i.air ? " · " + i.air : ""),
      `<a class="btn btn-p btn-s" href="#/title/${encodeURIComponent(i.key)}${i.reviewed ? "" : "/edit"}">${i.reviewed ? "Open" : "Write review"}</a>`)).join("")}</div>`;
    return `<div class="grid">${part.map(i => card(i, undefined, { rate: rateOf(i, st.sort) })).join("")}</div>`;
  }
  /* a custom filter chosen, cleared or applied: the page goes and comes back with the new covers (animation 3, v35) */
  function refilter(cf) {
    st.cf = cf; libLimit = 120; save();
    lfAnimateOut($("lbody"), () => render(true));
  }
  function wire() {
    if ($("lstat")) $("lstat").onclick = e => { const c = e.target.closest("[data-s]"); if (!c) return; st.status = c.dataset.s; libLimit = 120; save(); render(); };
    if ($("lman")) $("lman").onclick = () => { st.manual = !st.manual; libLimit = 120; save(); render(); };
    $("madd").onclick = () => maOpen("");   // manual.js
    if ($("lseen")) $("lseen").onclick = async () => { await api("/api/seen/all", {}); toast("NEW markers cleared"); viewLibrary(cat); };
    const q = $("lq");
    if (q) q.oninput = debounce(() => { st.q = q.value; libCache.q = Object.assign(libCache.q || {}, { [cat]: q.value }); libLimit = 120; render(); const n = $("lq"); n.focus(); n.setSelectionRange(n.value.length, n.value.length); }, 200);
    if ($("lgenre")) $("lgenre").onchange = e => { st.genre = e.target.value; save(); render(); };
    if ($("lsort")) $("lsort").onchange = e => { st.sort = e.target.value; st.desc = e.target.value !== "name"; save(); render(); };
    if ($("ldir")) $("ldir").onclick = () => { st.desc = !st.desc; save(); render(); };
    $("lmode").onclick = e => { const m = e.target.closest("[data-m]"); if (!m) return; st.mode = m.dataset.m; save(); render(); };
    if ($("lmore")) $("lmore").onclick = () => { libLimit += 240; render(); };
    if ($("colbox")) loadCollections(cat, st);
    lfWireButton({ cat, items, active: st.cf, choose: refilter, redraw: () => render() });
    wireSize();
  }
  render();
}
