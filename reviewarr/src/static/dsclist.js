/* ======================================================================
   DISCOVER LISTS (0.8.6): the endless grid behind "See all ›" and the genre / studio / network
   cards. Route #/discover/<kind>/list/<query> (kind movie, show, anime; "all" only for Trending and For you).
   Sort and filters on TMDB data (AniList for anime): genre, year, runtime, language, country, TMDB rating,
   certification, available on (your country), keywords (TMDB search), studio / network. Your saved filters are chips
   ("Save as…"; /api/discover/sets, per user). Posters, marks and hover as on the Discover page (dscCard, dscMark).
   ====================================================================== */
const DL_SORTS = [["popularity", "Popularity"], ["date", "Release date"], ["rating", "TMDB rating"], ["title", "Title"]];
const DL_LANGS = [["en", "English"], ["ja", "Japanese"], ["ko", "Korean"], ["fr", "French"], ["es", "Spanish"], ["it", "Italian"], ["de", "German"],
  ["zh", "Chinese"], ["hi", "Hindi"], ["pt", "Portuguese"], ["sv", "Swedish"], ["da", "Danish"], ["no", "Norwegian"], ["tr", "Turkish"]];
const DL_COUNTRIES = [["US", "United States"], ["GB", "United Kingdom"], ["JP", "Japan"], ["KR", "South Korea"], ["FR", "France"], ["IT", "Italy"],
  ["ES", "Spain"], ["DE", "Germany"], ["CA", "Canada"], ["AU", "Australia"], ["IN", "India"], ["CN", "China"], ["SE", "Sweden"], ["DK", "Denmark"]];
const DL_CERTS = ["G", "PG", "PG-13", "R", "NC-17"];
// TMDB provider ids (the same everywhere; the country is yours, Settings › Profile & look)
const DL_PROVIDERS = [[8, "Netflix"], [9, "Prime Video"], [337, "Disney+"], [350, "Apple TV+"], [1899, "Max"], [531, "Paramount+"], [15, "Hulu"],
  [386, "Peacock"], [39, "NOW"], [283, "Crunchyroll"], [2, "Apple TV"], [3, "Google Play"]];
const DL_FILTERS = { // name, kinds it applies to
  genre: ["Genre", "movie show anime"], year: ["Year", "movie show anime"], runtime: ["Runtime", "movie show anime"],
  lang: ["Language", "movie show"], country: ["Country", "movie show"], rating: ["TMDB rating", "movie show anime"],
  cert: ["Certification", "movie"], provider: ["Available on", "movie show"], keywords: ["Keywords", "movie show"] };
let dlSeq = 0, dlObs = null;

function dlRoute(kind, params) {
  const q = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => { if (v !== "" && v != null && !(Array.isArray(v) && !v.length)) q.set(k, Array.isArray(v) ? v.join(",") : v); });
  return "discover/" + kind + "/list/" + q.toString();
}
function dlParams(qs) { const o = {}; new URLSearchParams(qs || "").forEach((v, k) => { o[k] = v; }); return o; }

async function viewDiscoverList(kind, qs) {
  const seq = ++dlSeq;
  if (dlObs) { dlObs.disconnect(); dlObs = null; }
  const P = dlParams(qs);
  const hide = pref("dscHide", false);
  const still = pageStill(), first = await api("/api/discover/list?" + new URLSearchParams(Object.assign({ kind }, P, { page: 1 }))).catch(() => ({ ok: false }));
  const sets = kind === "all" ? { sets: [] } : await api("/api/discover/sets").catch(() => ({ sets: [] }));
  if (seq !== dlSeq || current.split("/")[0] !== "discover") return;
  if (!still()) return pageGone();
  if (!first.ok) { page.innerHTML = `<div class="crumb"><a href="#/discover/${esc(encodeURIComponent(kind))}">Discover</a></div><div class="empty">${esc(first.msg || "This list could not be loaded.")}</div>`; return; }
  const f = first.filters || {}, src = f.src || "discover";
  const fixed = ["trending", "foryou", "season", "next", "upcoming"].includes(src);   // a row's own list: sort and filters start a new search
  const search = src === "search";   // 0.8.8: "More in Discover…" from Ctrl+K: the words, All / Movies / Shows / Anime, no sort or filters
  const kinds = search ? [["all", "All"], ["movie", "Movies"], ["show", "Shows"], ["anime", "Anime"]] : kind === "all" ? [] : [["movie", "Movies"], ["show", "Shows"], ["anime", "Anime"]];
  const seg = kinds.length ? `<span class="seg" id="dlkind">${kinds.map(([k, l]) => `<span class="${esc(k === kind ? "on" : "")}" data-k="${esc(k)}">${esc(l)}</span>`).join("")}</span>` : "";
  const sortSeg = `<span class="seg" id="dlsort">${DL_SORTS.filter(s => kind !== "anime" || s[0] !== "rating").map(([k, l]) => `<span class="${esc(!fixed && f.sort === k ? "on" : "")}" data-k="${esc(k)}">${esc(l)}</span>`).join("")}</span>`;
  const chips = dlChips(kind, f, first);
  const add = Object.entries(DL_FILTERS).filter(([, d]) => d[1].split(" ").includes(kind)).map(([k, d]) => `<button type="button" class="btn-g dlf" data-f="${esc(k)}">＋ ${esc(dlLabel(k, kind))}</button>`).join("");
  const mine = (sets.sets || []).filter(s => s.kind === kind);
  const saved = kind === "all" ? "" : `<div class="dlsets"><span class="small muted">Your filters</span>${mine.map(s =>
    `<span class="chip dlset"><a href="#/${esc(dlRoute(kind, dlParams(s.q)))}">${esc(s.name)}</a><button type="button" data-del="${esc(s.name)}" title="Delete this filter" aria-label="Delete">✕</button></span>`).join("")}
    ${!fixed && Object.keys(P).some(k => !["src", "page"].includes(k)) ? '<button type="button" class="btn-g" id="dlsave">Save as…</button>' : '<span class="small muted">set filters, then Save as…</span>'}</div>`;
  const src_ = kind === "anime" ? "AniList" : search && kind === "all" ? "TMDB (anime too)" : "TMDB";
  page.innerHTML = `<div class="crumb"><a href="#/discover/${esc(encodeURIComponent(kind === "all" ? "all" : kind))}">Discover</a> › ${esc(first.title)}</div>
    <h1 class="ttl" style="font-size:28px;margin-bottom:6px">${esc(first.title)}</h1>
    <div class="dscbar">${seg}<span class="switch ${esc(hide ? "on" : "")}" id="dlhide" role="switch" tabindex="0" aria-checked="${esc(hide ? "true" : "false")}"><i></i>Hide what is on the servers</span><span class="sp"></span>${dhButtons(first, "dl")}</div>
    ${search ? `<form class="dscbar" id="dlqf"><input type="search" id="dlq" maxlength="100" value="${esc(f.q || "")}" placeholder="Search titles" style="flex:1;max-width:420px"><button type="submit" class="btn-g">Search</button></form>`
      : kind === "all" ? "" : `<div class="dscbar">${sortSeg}</div><div class="dlfilters">${chips}${add}</div>${saved}`}
    <div class="small muted dlcount">${esc(src_ + (first.total ? " · about " + Number(first.total).toLocaleString() + " titles" : "") + (first.pages > 1 ? " · more load as you scroll" : ""))}</div>
    <div class="dscgrid" id="dlgrid"></div><div id="dlmore" class="small muted dlmore"></div>`;
  const grid = $("dlgrid"), again = () => { if (still()) viewDiscoverList(kind, qs); };
  let pageN = 1, pages = first.pages || 1, busy = false, dry = 0;   // dry: pages in a row that added no poster
  const put = items => { const shown = hide ? items.filter(i => i.mark !== "lib") : items; dry = shown.length ? 0 : dry + 1;
    grid.insertAdjacentHTML("beforeend", shown.map(i => dscCard(i, first.title)).join("")); };
  put(first.items || []);
  if (!grid.children.length && pages <= 1) $("dlmore").textContent = hide ? "Everything here is already on the servers." : search ? "Nothing found for these words." : "Nothing matches these filters.";
  const more = async () => {
    if (busy || pageN >= pages || seq !== dlSeq) return;
    busy = true; $("dlmore").textContent = "Loading…";
    const r = await api("/api/discover/list?" + new URLSearchParams(Object.assign({ kind }, P, { page: pageN + 1 }))).catch(() => ({ ok: false }));
    busy = false;
    if (seq !== dlSeq || !$("dlmore")) return;   // another list, or another page
    if (!r.ok) { $("dlmore").textContent = r.msg || "Not loaded. Scroll again to retry."; return; }
    pageN = r.page; pages = r.pages; put(r.items || []); $("dlmore").textContent = pageN >= pages ? "That's all." : "";
    fill();
  };
  // 0.8.7: the observer only speaks when the end of the grid comes into view; on a big screen (or with the library
  // hidden) one page does not fill it, the end never "comes" and the list stopped after a page or two: keep asking
  // while the end of the grid is still on screen
  const fill = () => requestAnimationFrame(() => { const m = $("dlmore"); if (m && seq === dlSeq && dry < 8 && m.getBoundingClientRect().top < innerHeight + 600) more(); });
  dlObs = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) more(); }, { rootMargin: "600px" });
  dlObs.observe($("dlmore"));
  fill();
  grid.addEventListener("click", e => { const a = e.target.closest("a.card"); if (a) dscFrom = { key: decodeURIComponent((a.getAttribute("href") || "").replace(/^#\/title\//, "")), row: first.title, kind, back: location.hash }; });   // 0.8.7: the crumb leads back to this list
  // what changes the list: a new search with these parameters (a row's own list becomes a search of all titles)
  const goWith = ch => { const np = Object.assign({}, P, ch); delete np.page; if (fixed) delete np.src; Object.keys(np).forEach(k => { if (np[k] === "" || np[k] == null) delete np[k]; }); go(dlRoute(kind, np)); };
  if ($("dlkind")) $("dlkind").onclick = e => { const s = e.target.closest("[data-k]"); if (s && s.dataset.k !== kind) go(dlRoute(s.dataset.k, search ? { src: "search", q: f.q } : P.src && P.src !== "foryou" ? { src: P.src } : {})); };
  if ($("dlqf")) $("dlqf").onsubmit = e => { e.preventDefault(); const q = $("dlq").value.trim(); if (q.length >= 2) go(dlRoute(kind, { src: "search", q })); };
  if ($("dlsort")) $("dlsort").onclick = e => { const s = e.target.closest("[data-k]"); if (s) goWith({ sort: s.dataset.k }); };
  const sw = $("dlhide");
  sw.onclick = () => { setPref("dscHide", !hide); viewDiscoverList(kind, qs); };
  dhWireButtons("dl");   // 0.8.7: the same lists as on the Discover page (dschide.js)
  sw.onkeydown = e => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); sw.click(); } };
  page.querySelectorAll(".dlchip button").forEach(b => { b.onclick = () => goWith(Object.fromEntries(b.dataset.clear.split(",").map(k => [k, ""]))); });
  page.querySelectorAll(".dlf").forEach(b => { b.onclick = () => dlFilterDialog(b.dataset.f, kind, f, first, goWith); });
  page.querySelectorAll("[data-del]").forEach(b => { b.onclick = async () => { if (await took("/api/discover/sets/delete", { name: b.dataset.del }, "Could not delete it")) again(); }; });
  if ($("dlsave")) $("dlsave").onclick = () => dlSave(kind, P, again);
}

function dlLabel(which, kind) { return which === "rating" && kind === "anime" ? "AniList score" : DL_FILTERS[which][0]; }
function dlKwNames() { return pref("dscKw", {}) || {}; }
function dlChips(kind, f, j) {
  const out = [], chip = (label, keys) => out.push(`<span class="chip dlchip">${esc(label)}<button type="button" data-clear="${esc(keys)}" aria-label="Remove this filter">✕</button></span>`);
  const name = (list, v) => (list.find(x => String(x[0]) === String(v)) || [0, v])[1];
  if (f.genre) chip(f.genre.map(g => (j.genres || []).find(x => String(x.id) === String(g))?.name || g).join(" + "), "genre");
  if (f.year_from || f.year_to) chip(f.year_from && f.year_to ? (f.year_from === f.year_to ? f.year_from : f.year_from + "–" + f.year_to) : f.year_from ? "From " + f.year_from : "Until " + f.year_to, "year_from,year_to");
  if (f.rt_min != null || f.rt_max) chip((f.rt_min ? f.rt_min : 0) + "–" + (f.rt_max || "∞") + " min", "rt_min,rt_max");
  if (f.lang) chip(name(DL_LANGS, f.lang), "lang");
  if (f.country) chip(name(DL_COUNTRIES, f.country), "country");
  if (f.rating) chip((kind === "anime" ? "Score " : "TMDB ") + f.rating + "+", "rating");
  if (f.cert) chip("Rated " + f.cert, "cert");
  if (f.provider) chip("On " + f.provider.map(p => name(DL_PROVIDERS, p)).join(" or "), "provider");
  if (f.keywords) chip(f.keywords.map(k => dlKwNames()[k] || "keyword " + k).join(" or "), "keywords");
  if (f.company) chip(j.title.replace(/ movies$/, ""), "company");
  if (f.network) chip(j.title.replace(/ shows$/, ""), "network");
  if (f.studio) chip(j.title.replace(/ anime$/, ""), "studio");
  return out.join("");
}

function dlFilterDialog(which, kind, f, j, goWith) {
  const label = dlLabel(which, kind);
  const opts = (list, cur) => list.map(([v, l]) => `<option value="${esc(v)}" ${esc(String(cur) === String(v) ? "selected" : "")}>${esc(l)}</option>`).join("");
  const nums = (id, ph, v) => `<input type="number" id="${esc(id)}" placeholder="${esc(ph)}" value="${esc(v != null ? v : "")}" style="width:110px">`;
  let body = "";
  if (which === "genre") body = `<div class="dlpick">${(j.genres || []).map(g => `<label class="row small"><input type="checkbox" value="${esc(g.id)}" ${esc((f.genre || []).map(String).includes(String(g.id)) ? "checked" : "")}> ${esc(g.name)}</label>`).join("")}</div><p class="note">Up to three: titles with all of them.</p>`;
  else if (which === "year") body = `<div class="row">${nums("dl-a", "From", f.year_from)}${nums("dl-b", "Until", f.year_to)}</div>`;
  else if (which === "runtime") body = `<div class="row">${nums("dl-a", "Minutes, from", f.rt_min)}${nums("dl-b", "to", f.rt_max)}</div>`;
  else if (which === "lang") body = `<select id="dl-a"><option value="">Any</option>${opts(DL_LANGS, f.lang || "")}</select><p class="note">The original language.</p>`;
  else if (which === "country") body = `<select id="dl-a"><option value="">Any</option>${opts(DL_COUNTRIES, f.country || "")}</select><p class="note">Where it was made.</p>`;
  else if (which === "rating") body = `<select id="dl-a"><option value="">Any</option>${opts([1, 2, 3, 4, 5, 6, 7, 8, 9].map(n => [n, n + " or more"]), f.rating || "")}</select>`;
  else if (which === "cert") body = `<select id="dl-a"><option value="">Any</option>${opts(DL_CERTS.map(c => [c, c]), f.cert || "")}</select><p class="note">The US rating.</p>`;
  else if (which === "provider") body = `<div class="dlpick">${DL_PROVIDERS.map(([id, n]) => `<label class="row small"><input type="checkbox" value="${esc(id)}" ${esc((f.provider || []).map(String).includes(String(id)) ? "checked" : "")}> ${esc(n)}</label>`).join("")}</div><p class="note">${esc(j.region ? "Streaming, rent or buy in " + dscRegion(j.region) + "." : "Choose your country in Settings › Profile & look first.")}</p>`;
  else if (which === "keywords") body = `<input type="search" id="dl-kq" placeholder="Type a word: time loop, heist, based on a novel…" style="width:100%"><div id="dl-kr" class="dlpick"></div>
    <div id="dl-ks">${(f.keywords || []).map(k => `<label class="row small"><input type="checkbox" value="${esc(k)}" checked> ${esc(dlKwNames()[k] || "keyword " + k)}</label>`).join("")}</div><p class="note">Up to five: titles with any of them.</p>`;
  modal(`<h3 style="margin-top:0">${esc(label)}</h3><div class="form">${body}</div><div class="row" style="justify-content:flex-end;margin-top:14px"><button class="btn-g" id="dl-no">Cancel</button><button class="btn-p" id="dl-ok">Apply</button></div>`);
  $("dl-no").onclick = closeModal;
  const checked = sel => [...document.querySelectorAll(sel + " input[type=checkbox]:checked")].map(i => i.value);
  if (which === "keywords") {
    let t = 0, asked = 0;
    $("dl-kq").oninput = e => { clearTimeout(t); const n = ++asked; t = setTimeout(async () => {
      const r = await api("/api/discover/keywords?q=" + encodeURIComponent(e.target.value)).catch(() => null);
      if (n !== asked || !r || !r.ok || !$("dl-kr")) return;   // a newer word
      const have = checked("#dl-ks");
      $("dl-kr").innerHTML = r.items.filter(k => !have.includes(String(k.id))).map(k => `<label class="row small"><input type="checkbox" value="${esc(k.id)}" data-n="${esc(k.name)}"> ${esc(k.name)}</label>`).join("") || '<span class="small muted">No keyword like that.</span>';
    }, 300); };
  }
  $("dl-ok").onclick = () => {
    const v = id => ($(id) ? $(id).value.trim() : "");
    let ch = {};
    if (which === "genre") ch = { genre: checked(".dlpick").slice(0, 3).join(",") };
    else if (which === "year") ch = { year_from: v("dl-a"), year_to: v("dl-b") };
    else if (which === "runtime") ch = { rt_min: v("dl-a"), rt_max: v("dl-b") };
    else if (which === "provider") ch = { provider: checked(".dlpick").slice(0, 5).join(",") };
    else if (which === "keywords") {
      const names = Object.assign({}, dlKwNames());
      document.querySelectorAll("#dl-kr input:checked").forEach(i => { names[i.value] = i.dataset.n; });
      const ids = checked("#dl-ks").concat(checked("#dl-kr")).slice(0, 5);
      setPref("dscKw", Object.fromEntries(Object.entries(names).slice(-40)));
      ch = { keywords: ids.join(",") };
    } else ch = { [which]: v("dl-a") };
    closeModal(); goWith(ch);
  };
}

function dlSave(kind, P, after) {
  modal(`<h3 style="margin-top:0">Save these filters</h3><div class="form"><label class="fl">Name</label><input type="text" id="dl-name" maxlength="40" placeholder="Korean thrillers on Netflix">
    <p class="note">It becomes a chip here, only for you. Saving under a name you already have replaces it.</p></div>
    <div class="row" style="justify-content:flex-end;margin-top:14px"><button class="btn-g" id="dl-no">Cancel</button><button class="btn-p" id="dl-ok">Save</button></div><div class="msg" id="dl-msg"></div>`);
  $("dl-no").onclick = closeModal;
  $("dl-name").focus();
  $("dl-ok").onclick = async () => {
    const f = Object.assign({}, P), name = $("dl-name").value; delete f.page; delete f.src;
    const here = winStill(), r = await api("/api/discover/sets", { name, kind, filters: f });
    if (!here()) { toast(r.ok ? "Saved: " + name : r.msg || "Not saved", !r.ok); if (r.ok) after(); return; }
    if (!r.ok) { $("dl-msg").textContent = r.msg || "Not saved"; return; }
    closeModal(); toast("Saved: " + name); after();
  };
}
