/* ======================================================================
   LIBRARY (moved out of app.js in 0.8.3): Movies, Shows and Anime. Top row: status, genre, Sort and the view;
   second row: the custom filter (filters.js) and the text filter. 0.8.3: Audience rating uses the
   source chosen in Preferences, Metascore is its own sort, titles without the rating sorted on stay at the end.
   0.9.5: the audience rating beside the year (the button left of Select chooses which one, for the sort too) and
   Select (libselect.js). On the phone the rows become a search, the status and a Filters panel (libphone.js).
   The Collections / Franchises view is in collections.js.
   Uses app.js / filters.js helpers at call time (api, card, listRow, bannerCard, pref, lf*...), so it loads before app.js.
   ====================================================================== */
let libCache = { cat: null, items: [] }, libLimit = 120;
/* 0.9.5: the list comes without its empty values (slimlist.py) and, when nothing changed, does not come at all. The copies
   stay in the memory of the open page, for the user who is signed in, never on the device */
const libKept = {};
function libUnpack(j) {
  return j.items.map(p => {
    const d = Object.assign({}, j.base, p);
    ["genres", "tags"].forEach(k => { if (!p[k]) d[k] = []; });
    if (!p.f) d.f = {};
    const put = (k, v) => { if (!(k in p)) d[k] = v; };
    put("label", d.year ? d.title + " (" + d.year + ")" : d.title);
    put("short", d.label);
    put("released", d.year ? String(d.year) : "");
    put("aud_txt", d.aud == null ? "" : Number.isInteger(d.aud) ? d.aud + ".0" : String(d.aud));
    put("poster", "/api/img/" + d.key + "/poster?v=0");
    return d;
  });
}
async function libRead(cat) {
  const kept = libKept[cat], mine = kept && kept.user === ME.user ? kept : null;
  const j = await api("/api/library?slim=1&cat=" + cat + (mine ? "&have=" + mine.mark : ""));
  if (j.same && mine) return { items: libUnpack(mine) };
  if (!j.items) return j;
  libKept[cat] = { user: ME.user, mark: j.mark, items: j.items, base: j.base };
  return { items: libUnpack(j) };
}
/* 0.9.6 THE LIST: a row per title with the start of its plot. The plots are read for the rows on the page only (never on a
   phone, where they do not fit) and stay in the memory of the open page */
const libPlots = new Map();
const RSRC_ICON = { imdb: "rv-imdb", mal: "mal", tmdb: "tmdb", rt: "rv-rt", mdb: "mdblist", lb: "rv-letterboxd", trakt: "rv-trakt", al: "rv-anilist" };
const RSRC_TAG = { tvdb: "TVDB" };   // no icon in the app (only in Automatic, when the media server gives its rating)
const RSRC_MARK = { meta: "metacritic", popcorn: "popcorn" };   // drawn as on the title page (ratings.js)
const rsrcMark = s => RSRC_MARK[s] ? ratingMark(RSRC_MARK[s]) : RSRC_ICON[s] ? `<img class="lvi" src="/static/icons/${esc(RSRC_ICON[s])}.svg?v=${esc(VERSION)}" alt="${esc(RSRC_SHORT[s] || "")}">` : `<i class="rb3 ${esc(s)}">${esc(RSRC_TAG[s] || "★")}</i>`;
function libRow(i, aud) {
  const seen = statusText(i), at = i.status === "watched" && i.watched_at ? fmtDate(i.watched_at) : "";
  const theirs = aud && aud.txt ? `<span class="lva" title="${esc(RSRC[aud.src] || "")}">${rsrcMark(aud.src)}${esc(aud.txt)}</span>` : "";
  const mine = i.my_rating != null ? `<span class="lvm" title="Your rating"><small>You</small><i class="rb3 me ${esc(mrc(i.my_rating))}">${esc(fmtN(i.my_rating))}</i></span>` : "";
  return `<a class="row2" href="${titleHref(i)}">${poster(i.poster, i.title || i.label)}<div class="tx"><b>${esc(i.label)}</b><small>${esc([(i.genres || []).slice(0, 3).join(", "), i.minutes ? hmin(i.minutes) : "", i.air].filter(Boolean).join(" · "))}</small></div>
    <p class="lpl" data-plot="${esc(i.key)}">${esc(libPlots.get(i.key) || "")}</p>
    <span class="lst"><span class="${esc(i.status === "watched" ? "ok" : "")}">${esc((i.status === "watched" ? "✓ " : "") + seen)}</span><small>${esc([at, i.reviewed ? "reviewed" : ""].filter(Boolean).join(" · "))}</small></span>
    <span class="lv">${theirs}${theirs && mine ? '<i class="lvd" aria-hidden="true"></i>' : ""}${mine}</span></a>`;
}
async function libPlotsRead() {
  if (DEVICE === "mobile") return;
  const rows = [...document.querySelectorAll("#lbody [data-plot]")], keys = rows.map(r => r.dataset.plot).filter(k => !libPlots.has(k));
  for (let n = 0; n < keys.length; n += 400) {
    const r = await api("/api/library/plots", { keys: keys.slice(n, n + 400) });
    if (!r.ok) return;   // the rows stay as they are, without a plot
    keys.slice(n, n + 400).forEach(k => libPlots.set(k, r.plots[k] || ""));
  }
  rows.forEach(r => { r.textContent = libPlots.get(r.dataset.plot) || ""; });
}
const CAT_NAMES = { movie: "Movies", show: "Shows", anime: "Anime" };

function rateLegend(list, src) {
  const used = [...new Set(list.map(i => audOf(i, src)).filter(r => r.txt).map(r => r.src))];
  return used.length ? `<span class="leg3">${used.map(s => `<span><i class="${esc(s)}"></i>${esc(RSRC_SHORT[s] || s)}</span>`).join("")}</span>` : "";
}
const RATING_SORTS = new Set(["rating", "aud", "meta"]);

async function viewLibrary(cat, soft) {
  if (!CAT_NAMES[cat]) cat = "movie";
  if (!soft || libCache.cat !== cat) {
    page.innerHTML = `<h1 class="h1">${esc(CAT_NAMES[cat])}</h1><p class="sub">Loading…</p>`;
    const still = pageStill(), j = await libRead(cat);
    if (!still() || notRead(j.items, j, soft)) return;
    libCache = { cat, items: j.items };
    if (!soft) { libLimit = 120; LP.open = false; }
  }
  if (!soft || LS.cat !== cat) lsReset(cat);
  const saved = pref("lib", {});
  const st = Object.assign({ status: "all", genre: "", sort: "added", desc: true, mode: "grid", cf: "", manual: false, ron: false, rsrc: "" }, saved[cat] || {}, { q: (libCache.q && libCache.q[cat]) || "" });
  if (cat === "movie" && st.status === "progress") st.status = "all";
  if (st.cf && st.cf !== "draft" && !lfFind(st.cf)) st.cf = "";       // a filter deleted on another device
  if (st.cf === "draft" && !LF_DRAFT[cat]) st.cf = "";                 // a one-shot filter lives until the page is left
  const save = () => { const all = pref("lib", {}); all[cat] = Object.assign({}, st); delete all[cat].q; if (all[cat].cf === "draft") all[cat].cf = ""; setPref("lib", all); };
  const items = libCache.items;
  /* the audience ratings some title of the section has; the one chosen here, else the one of Preferences */
  const srcs = Object.keys(LF_SOURCES).filter(s => items.some(i => ratingOf(i, s) != null));
  const libSrc = () => st.rsrc === "auto" || srcs.includes(st.rsrc) ? st.rsrc : audSrc(cat);
  const shown = () => st.sort === "meta" ? "meta" : st.sort === "aud" || st.ron ? libSrc() : "";   // sorting by a rating always shows it
  const genres = [...new Set(items.flatMap(i => i.genres || []))].sort((a, b) => a.localeCompare(b));
  const active = () => (st.cf === "draft" ? LF_DRAFT[cat] : lfFind(st.cf));
  const base = () => { const f = active();
    return items.filter(i => (!st.q || i.label.toLowerCase().includes(st.q.toLowerCase())) && (!st.genre || (i.genres || []).includes(st.genre)) &&
      (!st.manual || (i.f && i.f.manual)) && (!f || lfMatch(f.root, i))); };
  function sorted(list) {
    const keys = {
      name: i => i.label.toLowerCase(), year: i => i.released || String(i.year || "0000"), rating: i => i.my_rating,
      aud: i => audOf(i, libSrc()).v, meta: i => ratingOf(i, "meta"), watched: i => i.watched_at || "", runtime: i => i.minutes || 0, added: i => i.added || ""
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
    const src = libSrc();
    return "Audience rating" + (src !== "auto" && LF_SOURCES[src] ? " (" + LF_SOURCES[src].name + ")" : "");
  }
  /* on / off on the left, which rating under ▾ */
  function rateButton() {
    const s = shown(), name = !s || s === "auto" ? "★ Ratings" : RSRC_SHORT[s] || s, forced = st.sort === "aud" || st.sort === "meta";
    return `<span class="lrate ${esc(s ? "on" : "")}" id="lrate"><button type="button" id="lrgo" aria-pressed="${esc(!!s)}" title="${esc(forced ? "Shown while you sort by it" : s ? "Hide the audience ratings" : "Show the audience rating beside the year")}">${s && s !== "auto" ? `<i class="${esc(s)}"></i>` : ""}${esc(name)}</button><button type="button" id="lrpick" aria-haspopup="menu" aria-label="Choose the rating" title="Choose the rating">▾</button></span>`;
  }
  function rateMenu() {
    if ($("lrmenu")) { $("lrmenu").remove(); return; }
    const now = libSrc();
    $("lrate").insertAdjacentHTML("beforeend", `<span class="lsmenu down" id="lrmenu" role="menu">${["auto"].concat(srcs).map(s => `<button type="button" role="menuitemradio" aria-checked="${esc(s === now)}" data-src="${esc(s)}" class="${esc(s === now ? "on" : "")}"><i class="${esc(s)}"></i>${esc(s === "auto" ? "Automatic" : RSRC_SHORT[s] || s)}</button>`).join("")}</span>`);
    $("lrmenu").onclick = e => { const b = e.target.closest("[data-src]"); if (!b) return; pickRate(b.dataset.src); };
  }
  function pickRate(s) {   // "" hides them
    if (s) { st.rsrc = s; if (st.sort === "meta") st.sort = "aud"; }
    st.ron = !!s; save(); render();
  }
  /* the section read again after a change, without leaving the page; the titles still there stay selected */
  async function reload() {
    const j = await libRead(cat);
    if (!j.items || !$("lbody") || LS.cat !== cat) return;
    libCache.items = j.items; items.splice(0, items.length, ...j.items);
    render();
  }
  function render(animate) {
    const b = base(), cnt = { all: b.length, watched: 0, progress: 0, unwatched: 0 };
    b.forEach(i => { cnt[i.status]++; });
    const vis = sorted(b.filter(i => st.status === "all" || i.status === st.status));
    const watched = items.filter(i => i.status === "watched").length, reviewed = items.filter(i => i.reviewed).length;
    const coll = st.mode === "coll" && cat !== "show";
    if (coll) { LS.on = false; LP.open = false; }
    const inView = new Set(vis.map(i => i.key));
    [...LS.sel].forEach(k => { if (!inView.has(k)) LS.sel.delete(k); });   // a change never reaches a title the filters hide
    const legend = shown() === "auto" && st.mode === "grid" ? rateLegend(vis.slice(0, libLimit), "auto") : "";
    const sorts = ["added", "name", "year", "rating", "aud", "meta", "watched"].concat(cat === "movie" ? ["runtime"] : []);
    const stats = [["all", "All"], ["watched", "Watched"], ["progress", "In progress"], ["unwatched", "Unwatched"]].filter(x => !(cat === "movie" && x[0] === "progress"));
    const nMan = items.filter(i => i.f && i.f.manual).length, phone = lpOn() && !coll, box = $("lpbox"), at = box ? box.scrollTop : 0;
    const genreSel = genres.length ? `<select id="lgenre" aria-label="Genre"><option value="">All genres</option>${genres.map(g => `<option ${g === st.genre ? "selected" : ""}>${esc(g)}</option>`).join("")}</select>` : "";
    const sortSel = `<select id="lsort" aria-label="Sort by">${sorts.map(k => `<option value="${k}" ${k === st.sort ? "selected" : ""}>${phone ? "" : "Sort: "}${esc(sortName(k))}</option>`).join("")}</select>`;
    const dirBtn = `<button id="ldir" title="Reverse the order">${st.desc ? "↓" : "↑"}</button>`, search = `<input type="search" id="lq" placeholder="Search…" value="${esc(st.q)}">`;
    const views = viewSwitch("lmode", st.mode, cat === "show" ? ["grid", "list", "banner"] : ["grid", "list", "banner", "coll"], { coll: cat === "anime" ? "Franchises" : "Collections" });
    const f = active();
    const bars = coll ? clBar({ phone: lpOn(), search, views }) : phone ? lpBar({ st, stats: stats.map(([k, l]) => [k, l, cnt[k]]), manual: nMan, genreSel, sortSel, dirBtn, search, views, legend, filter: lfButton(f), name: f ? f.name || "Custom filter" : "",
      rates: ["auto"].concat(srcs), now: shown(), forced: st.sort === "aud" || st.sort === "meta", slider: st.mode === "grid" ? sizeSlider() : "", count: vis.length })
      : ldBar({ st, stats: stats.map(([k, l]) => [k, l, cnt[k]]), manual: nMan, genreSel, sortSel, dirBtn, search, rate: rateButton(), filter: lfButton(f), name: f ? f.name || "Custom filter" : "" });   // libdesk.js
    const add = '<button type="button" class="btn" id="madd" title="Add a movie or a show that is not on your media server">+ Add a title</button>';
    const sub = `<p class="sub" id="lsub">${coll ? (cat === "anime" ? "Franchises from MyAnimeList" : "Collections from TMDB") : `${esc(plural(items.length, "title"))} · ${esc(watched)} watched · ${esc(reviewed)} reviewed`}</p>`;
    const head = lpOn() ? `<div class="lhead"><h1 class="h1">${esc(CAT_NAMES[cat])}</h1><span class="sp"></span>${add}</div>${sub}`
      : ldHead({ title: CAT_NAMES[cat], sub, views, add, coll, legend, slider: coll || st.mode === "grid" ? sizeSlider() : "" });
    page.innerHTML = `${head}
      ${bars}
      ${LS.on ? `<p class="small muted lshint">${phone ? "Tap the titles to pick them" : "Click the titles to pick them · Shift + click picks everything in between"}</p>` : ""}
      <div id="lbody" class="${esc(LS.on ? "selecting" : "")}">${body(vis)}</div>
      ${!coll && vis.length > libLimit ? `<div style="text-align:center;margin-top:20px"><button id="lmore">Show more (${vis.length - libLimit} left)</button></div>` : ""}${LS.on ? lsBar(vis) : ""}`;
    wire();
    if ($("lpbox")) $("lpbox").scrollTop = at;
    if (LS.on) lsWire(vis, items, reload);
    if (animate) lfAnimateIn($("lbody"));
  }
  function body(vis) {
    if (!items.length && !STATE.plex && isAdmin()) return emptyGo("Connect a media server to see your titles here, or add one by hand with + Add a title.", ["#/settings/integrations", "Connect a server"]);
    const any = Object.values(STATE.counts || {}).some(n => n > 0);   // 0.9.6: only this section is empty, or the whole library
    if (!items.length && STATE.plex && !any && isAdmin()) return emptyGo("The library has not been read yet: start the first scan.", ["#/settings/library", "Library scans"]);
    if (!items.length) return `<div class="empty">${esc(any ? "Nothing here yet. What arrives on the servers shows by itself, and you can add a title by hand with + Add a title."
      : (STATE.plex ? "The library has not been read yet: an admin starts the first scan." : "No media server is connected yet: an admin does it.") + " Meanwhile you can add titles by hand with + Add a title.")}${cat === "anime" ? '<div class="small" style="margin-top:8px">A title counts as anime when its library name contains "anime", it has the Anime genre, or it is Animation made in Japan.</div>' : ""}</div>`;
    if (st.mode === "coll" && cat !== "show") return '<div id="colbox"><div class="small muted">Loading…</div></div>';
    if (!vis.length) return `<div class="empty">Nothing matches these filters.</div>`;
    const part = vis.slice(0, libLimit), src = shown();
    const aud = i => src ? audOf(i, src) : null, pick = (html, i) => LS.on ? lsPick(html, i) : html;
    const audText = i => src && aud(i).txt ? " · " + (RSRC_SHORT[aud(i).src] || "") + " " + aud(i).txt : "";
    if (st.mode === "list") return `<div class="panel blist lib">${part.map(i => pick(libRow(i, aud(i)), i)).join("")}</div>`;
    if (st.mode === "banner") return `<div class="banners">${part.map(i => pick(bannerCard(i, [LEVEL[i.level], i.year, (i.genres || []).slice(0, 2).join(", ")].filter(Boolean).join(" · "), statusText(i) + audText(i) + (i.air ? " · " + i.air : ""),
      `<a class="btn btn-p btn-s" href="#/title/${encodeURIComponent(i.key)}${i.reviewed ? "" : "/edit"}">${i.reviewed ? "Open" : "Write review"}</a>`), i)).join("")}</div>`;
    return `<div class="grid">${part.map(i => pick(card(i, undefined, { rate: st.sort === "rating" ? { src: "me", txt: i.my_rating != null ? fmtN(i.my_rating) : "" } : null, aud: aud(i) }), i)).join("")}</div>`;
  }
  /* a custom filter chosen, cleared or applied: the page goes and comes back with the new covers (animation 3, v35) */
  function refilter(cf) {
    st.cf = cf; libLimit = 120; save();
    lfAnimateOut($("lbody"), () => render(true));
  }
  function wire() {
    const coll = st.mode === "coll" && cat !== "show";
    if ($("lstat")) $("lstat").onclick = e => { const c = e.target.closest("[data-s]"); if (!c) return; st.status = c.dataset.s; libLimit = 120; save(); render(); };
    if ($("lman")) $("lman").onclick = () => { st.manual = !st.manual; libLimit = 120; save(); render(); };
    $("madd").onclick = () => maOpen("");   // manual.js
    if ($("lrgo")) $("lrgo").onclick = () => { if (st.sort === "aud" || st.sort === "meta") { rateMenu(); return; } st.ron = !st.ron; save(); render(); };
    if ($("lrpick")) $("lrpick").onclick = rateMenu;
    if ($("lsel")) $("lsel").onclick = () => { const on = !LS.on; lsReset(cat); LS.on = on; LP.open = false; render(); };
    const q = $("lq");
    if (q && !coll) q.oninput = debounce(() => { st.q = q.value; libCache.q = Object.assign(libCache.q || {}, { [cat]: q.value }); libLimit = 120; render(); const n = $("lq"); n.focus(); n.setSelectionRange(n.value.length, n.value.length); }, 200);
    if ($("lgenre")) $("lgenre").onchange = e => { st.genre = e.target.value; save(); render(); };
    if ($("lsort")) $("lsort").onchange = e => { st.sort = e.target.value; st.desc = e.target.value !== "name"; save(); render(); };
    if ($("ldir")) $("ldir").onclick = () => { st.desc = !st.desc; save(); render(); };
    $("lmode").onclick = e => { const m = e.target.closest("[data-m]"); if (!m) return; st.mode = m.dataset.m; save(); render(); };
    if ($("lmore")) $("lmore").onclick = () => { libLimit += 240; render(); };
    lfWireButton({ cat, items, active: st.cf, choose: refilter, redraw: () => render() });
    wireSize();
    if (st.mode === "list") libPlotsRead();
    if (coll) { clWire(cat, st); return; }
    lpWire({ st, rate: pickRate, change: fn => { fn(); libLimit = 120; save(); render(); } });
  }
  render();
}
