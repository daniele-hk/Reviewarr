/* ======================================================================
   SEARCH PALETTE (Ctrl+K) (moved out of app.js in 0.8.2; loaded AFTER app.js: it wires the page at load and
   uses debounce, ACTIONS' helpers and go() from app.js). The pencil of a title opens its quick notes (notes.js).
   ====================================================================== */
const ACTIONS = () => [
  ["Home", "home"], ["Movies", "library/movie"], ["Shows", "library/show"], ["Anime", "library/anime"], ["To review", "queue"], ["My reviews", "reviews"],
  ["Diary", "diary"], ["Calendar", "calendar"], ["Soon in theaters", "theaters"], ["Spotlight (lists and news)", "news"], ["Stats", "stats"], ["Following", "following"], ["Settings", "settings"], ["Notifications", "settings/notifications"],
  ["Profile & look", "settings/look"], ["Review settings and assistant", "settings/reviews"], ["Sign-in & security", "settings/signin"], ["Help", "help"], ...(supportWays().length ? [["Support Reviewarr", "support"]] : []),
  ["Library sync", "tools"], ["Import reviews", "tools/reviews"], ["Watched, not rated", "tools/unrated"]
].concat(isAdmin() ? [["Integrations", "settings/integrations"], ["Backups", "settings/backups"], ["Library scans", "settings/library"], ["Artwork", "settings/artwork"], ["Security & log", "settings/security"], ["System", "settings/system"], ["Scan library now", "!scan"]] : []);
let palSel = 0, palItems = [];
/* 0.9.6: before you type, the last titles you opened. Kept in this browser, one list for each user, gone at sign-out */
const RECENT_MAX = 8, recentKey = () => "recent:" + ((ME && ME.user) || "");
function recentTitles() {
  try { const l = JSON.parse(localStorage.getItem(recentKey()) || "[]"); return Array.isArray(l) ? l.filter(t => t && typeof t.key === "string" && typeof t.label === "string").slice(0, RECENT_MAX) : []; } catch (e) { return []; }
}
function recentAdd(j) {
  if (!j || !j.key || j.external || !ME || !ME.user) return;
  const t = { key: String(j.key), label: String(j.label || j.title || ""), title: String(j.title || j.label || ""), level: j.level, anime: !!j.anime, poster: j.poster || "" };
  recentForget(recentKey());   // a session that ended by itself left its list: gone when somebody else uses this browser
  try { localStorage.setItem(recentKey(), JSON.stringify([t].concat(recentTitles().filter(x => x.key !== t.key)).slice(0, RECENT_MAX))); } catch (e) { /* private window */ }
}
function recentForget(keep) { try { Object.keys(localStorage).filter(k => k.startsWith("recent:") && k !== keep).forEach(k => localStorage.removeItem(k)); } catch (e) { /* private window */ } }
function openPal() { $("pal").hidden = false; $("palin").value = ""; renderPal([], []); $("palin").focus(); }
function closePal() { $("pal").hidden = true; }
function renderPal(titles, reviews, failed, people = []) {
  const q = $("palin").value.trim().toLowerCase();
  const last = q ? [] : recentTitles();   // the pages come up by typing; at rest only until there are a few titles
  const acts = ACTIONS().filter(a => !q || a[0].toLowerCase().includes(q)).slice(0, q ? 5 : last.length > 3 ? 0 : 10 - last.length);
  palItems = []; let h = "";
  if (last.length) {
    h += '<div class="grp">Last opened</div>';
    last.forEach(t => { palItems.push("title/" + encodeURIComponent(t.key)); h += `<div class="o" data-i="${esc(palItems.length - 1)}">${poster(t.poster, t.title)}<span class="lb">${esc(t.label)}</span><small>${esc((LEVEL[t.level] || "") + (t.anime ? " · Anime" : ""))}</small></div>`; });
  }
  if (titles.length) { h += '<div class="grp">Titles</div>'; titles.forEach(t => { palItems.push("title/" + encodeURIComponent(t.key)); h += `<div class="o" data-i="${palItems.length - 1}">${poster(t.poster, t.title)}<span class="lb">${esc(t.label)}</span><small>${qnPencil(t)}${esc(LEVEL[t.level])}${t.reviewed ? " · reviewed" : ""}</small></div>`; }); }
  if (people.length) {   // 0.9.9: directors and actors of the library; the photo is the one of their page, the initial until it is there
    h += '<div class="grp">People</div>';
    people.forEach(p => { palItems.push("person/" + encodeURIComponent(p.name)); h += `<div class="o" data-i="${esc(palItems.length - 1)}"><span class="palface"><span>${esc(p.name.slice(0, 1))}</span><img src="${esc(p.img)}" alt=""></span><span class="lb">${esc(p.name)}</span><small>${esc(p.role + " · " + plural(p.count, "title") + " here")}</small></div>`; });
  }
  if (reviews.length) { h += '<div class="grp">Reviews</div>'; reviews.forEach(r => { palItems.push(r.key ? "title/" + encodeURIComponent(r.key) : "ref/" + encodeURIComponent(r.ref)); h += `<div class="o" data-i="${palItems.length - 1}">${poster(r.poster, r.label)}<span class="lb">${esc(r.title || r.label)}</span><small>${esc(r.label)}</small></div>`; }); }
  if (acts.length) { h += '<div class="grp go">Go to</div>'; acts.forEach(a => { palItems.push(a[1]); h += `<div class="o" data-i="${palItems.length - 1}"><span class="lb">${esc(a[0])}</span><small>${esc(a[1] === "!scan" ? "Action" : "Page")}</small></div>`; }); }
  if (failed) h = '<div class="grp">The search could not be read. Type again in a moment.</div>' + h;
  else if (!h) h = '<div class="grp">No results</div>';
  $("palres").innerHTML = h; palSel = 0; markPal();
}
function markPal() { document.querySelectorAll("#palres .o").forEach((o, i) => o.classList.toggle("on", i === palSel)); const on = document.querySelector("#palres .o.on"); if (on) on.scrollIntoView({ block: "nearest" }); }
function pickPal(i) { const t = palItems[i]; if (t == null) return; closePal(); if (t === "!scan") startScan(); else go(t); }
const palSearch = debounce(async () => {
  const q = $("palin").value.trim();
  if (q.length < 2) { renderPal([], []); return; }
  const r = await api("/api/search?q=" + encodeURIComponent(q));
  if ($("palin").value.trim() === q) { renderPal(r.titles || [], r.reviews || [], !r.titles, r.people || []); if (r.titles) maPalette(q); }   // manual.js: TMDB, a moment later
}, 180);
$("palin").addEventListener("input", palSearch);
$("palin").addEventListener("keydown", e => {
  if (e.key === "ArrowDown") { e.preventDefault(); palSel = Math.min(palItems.length - 1, palSel + 1); markPal(); }
  else if (e.key === "ArrowUp") { e.preventDefault(); palSel = Math.max(0, palSel - 1); markPal(); }
  else if (e.key === "Enter") { e.preventDefault(); pickPal(palSel); }
});
$("palres").addEventListener("click", e => {
  const pen = e.target.closest("[data-qnk]");   // 0.8.2: the pencil opens the title with its quick notes
  if (pen) { qnOpenNext = pen.dataset.qnk; closePal(); go("title/" + encodeURIComponent(pen.dataset.qnk)); return; }
  const o = e.target.closest("[data-i]"); if (o) pickPal(Number(o.dataset.i));
});
$("pal").addEventListener("click", e => { if (e.target === $("pal")) closePal(); });
$("modal").addEventListener("click", e => { if (e.target === $("modal") && !$("modalbox").querySelector("#mk-ok,#mc-ok")) closeModal(); });
$("openSearch").onclick = openPal; $("openSearchM").onclick = openPal;
document.addEventListener("keydown", e => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); if ($("pal").hidden) openPal(); else closePal(); }
  else if (e.key === "Escape") { closePal(); closeSheet(); closeBell(); }
});

