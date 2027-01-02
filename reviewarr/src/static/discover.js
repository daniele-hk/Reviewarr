/* ======================================================================
   DISCOVER (0.8.6): titles from outside the library, in rows as in Seerr. One page for everything; the big
   switch All · Movies · Shows · Anime narrows it, "Hide what is on the servers" works for the whole page (both remembered
   per user). Posters 170 px; hovering one shows its plot. Marks: in the library, waiting in Radarr / Sonarr (requested
   comes with 0.8.7). Rows from /api/discover (discover.py); poster, rowHTML, syncArrows, pref from app.js.
   ====================================================================== */
const DSC_KINDS = [["all", "All"], ["movie", "Movies"], ["show", "Shows"], ["anime", "Anime"]];
const DSC_KIND_NAMES = { movie: "Movie", show: "Show", anime: "Anime" };
/* 0.8.7: a ring with its icon in the poster's corner, the words slide out on hover. part / dl / dec / blk
   are ready for Requests (partly in the library, downloading, declined, not requestable). */
const DSC_MARKS = {   // [class, icon, short words on the poster, full sentence (tooltip)]
  lib: ["lib", "m-check", "On the servers", "On the servers"],
  part: ["part", "m-check", "Partly here", "Partly on the servers"],
  wait: ["apv", "f-clock", "Approved", "Approved: in Radarr / Sonarr, waiting for the download"],
  dl: ["dl", "m-down", "Downloading", "Downloading"],
  req: ["req", "b-send", "Requested", "Requested, waiting for an admin"],
  dec: ["dec", "m-x", "Declined", "Declined"],
  blk: ["blk", "m-block", "Blocked", "Not requestable"],
};
let dscSeq = 0, dscLast = null, dscFrom = null;   // dscFrom: the poster opened last ({key, row, kind}), for the title page's crumb

function dscMark(m) {
  const d = DSC_MARKS[m];
  return d ? '<span class="dscb ' + d[0] + '" title="' + esc(d[3]) + '"><svg><use href="#' + d[1] + '"/></svg><span><span>' + esc(d[2]) + "</span></span></span>" : "";
}
function dscCard(it, row) {
  const extra = dscMark(it.mark) + (it.plot ? '<div class="dsch"><p>' + esc(it.plot) + "</p></div>" : "");
  return '<a class="card" href="' + esc(safeHref(it.link)) + '" data-row="' + esc(row || "") + '">' + poster(it.poster, it.title, extra) +
    '<div class="t" title="' + esc(it.title) + '">' + esc(it.title) + '</div><div class="m"><span>' +
    esc([it.year, DSC_KIND_NAMES[it.kind]].filter(Boolean).join(" · ")) + "</span></div></a>";
}
/* 0.8.6 delivery 5: where a card or "See all ›" leads (dsclist.js); "" = no list */
const DSC_TILE = { "movie:genres": ["movie", "genre"], "show:genres": ["show", "genre"], "anime:genres": ["anime", "genre"],
  "movie:studios": ["movie", "company"], "show:networks": ["show", "network"], "anime:studios": ["anime", "studio"] };
function dscMore(r, kind) {
  const id = r.more || r.id || "";
  if (id === "foryou") return "#/" + dlRoute(kind === "movie" || kind === "show" ? kind : "all", { src: "foryou" });
  if (id === "trending") return "#/" + dlRoute("all", { src: "trending" });
  const m = id.match(/^(movie|show|anime):(trending|popular|upcoming|season|next)$/);
  if (!m) return "";
  return "#/" + dlRoute(m[1], m[1] === "anime" && m[2] === "popular" ? {} : { src: m[2] });
}
function dscTiles(r) {
  const t2 = DSC_TILE[r.id];
  return rowHTML(r.items.map(t =>
    '<a class="dsct ' + (r.kind === "genre" ? "" : "dsclogo") + '" style="' + (r.kind === "genre" ? grad(t.name + "g", 120) : "") + '"' +
    (t2 ? ' href="#/' + esc(dlRoute(t2[0], { [t2[1]]: t.id })) + '"' : "") + "><span>" + esc(t.name) + "</span></a>").join(""), "dsctl");
}
function dscRegion(code) {
  try { return new Intl.DisplayNames(["en"], { type: "region" }).of(code) || code; } catch (e) { return code; }
}
function dscRows(j, hide) {
  let h = "";
  for (const r of j.rows || []) {
    const note = r.id === "movie:upcoming" && j.region ? "in " + dscRegion(j.region) : r.note;
    const more = r.seeall ? r.seeall : r.type !== "posters" ? "" : r.list ? "#/discover/" + r.list : dscMore(r, j.kind);   // seeall: Collections, People (dscedit.js)   // 0.8.17: an admin's own row opens its filter
    const head = '<div class="h2 dsch2">' + esc(r.title) + (note ? ' <span class="small muted dscnote">' + esc(note) + "</span>" : "") +
      (more ? ' <a class="score dscall" href="' + esc(safeHref(more)) + '">See all ›</a>' : "") + "</div>";
    if (r.type === "tiles") { h += head + dscTiles(r); continue; }
    if (r.type === "piles") { h += head + dscPiles(r); continue; }   // dscedit.js (0.8.17): Collections / Franchises
    if (r.type === "people") { h += head + dscPeople(r); continue; }   // and People
    const items = (hide ? r.items.filter(i => i.mark !== "lib") : r.items).slice(0, 20);   // 0.8.7: 40 come, 20 are shown
    if (!items.length) continue;
    h += head + rowHTML(items.map(i => dscCard(i, r.title)).join(""), "dsc");
  }
  return h;
}

/* 0.8.7: All · Movies · Shows · Anime (Requests is its own button on the right of the bar, dhButtons in dschide.js) */
function dscSeg(active) {
  return '<span class="seg" id="dsckind">' + DSC_KINDS.map(([k, l]) =>
    '<span class="' + (k === active ? "on" : "") + '" data-k="' + esc(k) + '">' + esc(l) + "</span>").join("") + "</span>";
}
function dscWireSeg() {
  $("dsckind").onclick = e => {
    const b = e.target.closest("[data-k]"); if (!b) return;
    setPref("dscKind", b.dataset.k);
    go("discover/" + b.dataset.k);
  };
}
async function viewDiscover(kind) {
  if (!DSC_KINDS.some(k => k[0] === kind)) kind = pref("dscKind", "all");
  if (!DSC_KINDS.some(k => k[0] === kind)) kind = "all";
  const seq = ++dscSeq, hide = pref("dscHide", false);
  let j = !dscEditing && dscLast && dscLast.kind === kind && Date.now() - dscLast.at < 60000 ? dscLast.j : null;   // the switch redraws without asking again
  if (!j) {
    try { j = await pageApi("/api/discover?kind=" + encodeURIComponent(kind) + (dscEditing ? "&edit=1" : "")); } catch (e) { j = { ok: false }; }
    if (j && j.ok && !dscEditing) dscLast = { kind, j, at: Date.now() };
  }
  if (seq !== dscSeq || current.split("/")[0] !== "discover") return;
  const seg = dscSeg(kind);
  const legend = '<div class="dsclegend">' + dscMark("lib") + dscMark("wait") + '<span class="dim">· no mark: not here yet</span></div>';
  let body;
  if (!j || !j.ok) body = '<div class="empty">Discover could not be loaded. Try again in a moment.</div>';
  else {
    body = dscEditing ? dscEditHTML(j) : dscRows(j, hide);   // dscedit.js (0.8.17): Edit rows, admins
    if (!j.tmdb && kind !== "anime") body = needBox("Discover", "tmdb", "Movies and shows come from TMDB; anime work without it.") + body;   // integmap.js (0.8.17)
    if (!body) body = '<div class="empty">' + (hide ? "Everything here is already on the servers." : "Nothing to show right now. Try again later.") + "</div>";
  }
  const phone = lpOn(), hideSw = '<span class="switch ' + (hide ? "on" : "") + '" id="dschide" role="switch" tabindex="0" aria-checked="' + (hide ? "true" : "false") + '"><i></i>Hide what is on the servers</span>';
  // 0.9.5, the phone: the four kinds and ☰; the rest in the panel of libphone.js (while editing: ✓ Done in its place)
  const bar = !phone ? '<div class="dscbar">' + seg + hideSw + '<span class="sp"></span>' + dscEditBadge() + dhButtons(j, "dsc") + "</div>" + (dscEditing ? "" : legend)
    : '<div class="lprow dscp">' + seg + (dscEditing ? dscEditBadge() : '<button type="button" id="lpopen" aria-haspopup="dialog" aria-label="Options" title="Options">' + ico("filter") + (hide ? "<em>1</em>" : "") + "</button>") + "</div>" +
      (dscEditing ? "" : lpPanel(lpLine("Servers", hideSw) + lpLine("Left out", '<div class="lpbtns">' + dhButtons(j, "dsc") + "</div>") + (isAdmin() ? lpLine("Page", '<div class="lpbtns">' + dscEditBadge() + "</div>") : "") +
        lpLine("Marks", legend) + '<div class="lpgo"><button type="button" class="btn-p" id="lpgo">Done</button></div>', "Options", false));
  page.innerHTML = '<h1 class="h1">Discover</h1>' + bar + '<div id="dscbody">' + body + "</div>";   // dschide.js, dscedit.js
  syncArrows(page);
  page.querySelectorAll("a.card[data-row]").forEach(a => a.addEventListener("click", () => {
    const k = (a.getAttribute("href") || "").replace(/^#\/title\//, "");
    dscFrom = { key: decodeURIComponent(k), row: a.dataset.row, kind, back: "" };
  }));
  dscWireSeg();
  dhWireButtons("dsc");   // dschide.js
  if ($("lpsheet")) {
    lpPanelWire();
    ["dsc-ni", "dsc-bl", "dscedit"].forEach(id => { if ($(id)) $(id).addEventListener("click", lpClose, true); });   // they open their own window or page
  }
  lpRedraw("dsckind", () => viewDiscover(kind));
  const still = pageStill();
  dscEditWire(kind, () => { if (!still()) return; const y = window.scrollY; viewDiscover(kind).then(() => window.scrollTo(0, y)); });   // dscedit.js
  const sw = $("dschide"); if (!sw) return;
  sw.onclick = () => { const y = window.scrollY; setPref("dscHide", !hide); viewDiscover(kind).then(() => window.scrollTo(0, y)); };
  sw.onkeydown = e => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); sw.click(); } };
}

/* 0.8.6 delivery 3: the crumb of a title page opened from Discover ("Discover › Popular movies").
   Shows and anime from outside the library (j.discover) always lead back here; a movie from outside only when its
   poster was opened here (otherwise it keeps "Soon in theaters"). "" = not a Discover page. */
/* 0.8.7: also for a title of the library opened from Discover (its poster leads to the library's page): the crumb
   goes back to Discover, in the kind you were on, and to the full list when you came from one */
function dscCrumb(j) {
  if (!j) return "";
  const mine = dscFrom && dscFrom.key === j.key;
  if (!mine && !(j.external && j.discover)) return "";
  const kind = mine ? dscFrom.kind : pref("dscKind", "all");
  const back = mine && /^#\/discover\/[a-z]+\/list\//.test(dscFrom.back || "") ? dscFrom.back : "";
  return '<a href="#/discover/' + esc(encodeURIComponent(kind || "all")) + '">Discover</a>' +
    (mine && dscFrom.row ? " › " + (back ? '<a href="' + esc(safeHref(back)) + '">' + esc(dscFrom.row) + "</a>" : esc(dscFrom.row)) : "");
}
