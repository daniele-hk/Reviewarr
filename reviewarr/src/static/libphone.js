/* ======================================================================
   THE PHONE LAYOUT (0.9.5) of Movies / Shows / Anime, and the panel from the bottom shared with Collections, My
   reviews, Discover and Settings (lpPanel, lpPanelWire, lpLine, lpRedraw). In the library: one row with the search and "Filters", the status under it, everything else in a
   panel that rises from the bottom. The controls keep the ids library.js wires; here is only what the phone adds.
   Uses app.js / filters.js helpers at call time; loads before library.js.
   ====================================================================== */
const LP = { q: window.matchMedia("(max-width: 820px)"), open: false, rise: false, redraw: null };
const lpOn = () => LP.q.matches;
/* turning the phone or resizing the window across the limit draws the other layout */
LP.q.addEventListener("change", () => {
  LP.open = false;
  if ($("lbody") && libCache.cat) viewLibrary(libCache.cat, true);
  else if (LP.redraw && $(LP.redraw.id)) LP.redraw.run();
});
/* the other pages: run draws the page again while the element id is on it */
function lpRedraw(id, run) { LP.redraw = { id, run }; }
/* going to another page closes the panel at once, also while that page is still being read */
window.addEventListener("hashchange", () => { LP.open = false; if ($("lpsheet")) $("lpsheet").classList.remove("open", "rise"); });
document.addEventListener("keydown", e => { if (e.key === "Escape" && LP.open && !$("lfveil")) lpClose(); });

/* p: what library.js knows of the page (st, stats, manual, genreSel, sortSel, dirBtn, views, filter, name, rates, now, forced, slider, search, legend, count) */
function lpBar(p) {
  const st = p.st, tags = [[st.manual ? "Added by hand" : "", "manual"], [st.genre, "genre"], [p.name, "cf"]].filter(x => x[0]);
  return `<div class="lprow">${p.search}<button type="button" id="lpopen" aria-haspopup="dialog">${ico("filter")} Filters${tags.length ? `<em>${esc(tags.length)}</em>` : ""}</button>${LS.on ? '<button type="button" class="btn-p" id="lsel">Done</button>' : ""}</div>
    <div class="lpst ${esc(p.stats.length > 3 ? "four" : "")}" id="lstat">${lpStats(p)}</div>
    ${tags.length ? `<div class="chips lptags">${tags.map(([label, k]) => `<button type="button" class="chip on" data-off="${esc(k)}" aria-label="${esc("Remove the filter " + label)}">${esc(label)} ✕</button>`).join("")}</div>` : ""}
    ${p.legend ? `<div class="lpleg">${p.legend}</div>` : ""}${lpSheet(p)}`;
}
const lpStats = p => p.stats.map(([k, label, n]) => `<button type="button" class="chip ${esc(p.st.status === k ? "on" : "")}" data-s="${esc(k)}">${esc(label)}<b>${esc(n)}</b></button>`).join("");

function lpSheet(p) {
  const row = lpLine;
  const rates = [["", "Off"]].concat(p.rates.map(s => [s, s === "auto" ? "Automatic" : RSRC_SHORT[s] || s]));
  return lpPanel(`${row("Show", `<div class="chips" id="lpstat">${lpStats(p)}<button type="button" class="chip ${esc(p.st.manual ? "on" : "")}" id="lman">Added by hand<b>${esc(p.manual)}</b></button></div>`)}
    ${p.genreSel ? row("Genre", p.genreSel) : ""}
    ${row("Custom filter", p.filter)}
    ${row("Sort by", `<div class="lpsort">${p.sortSel}${p.dirBtn}</div>`)}
    ${row("View", p.views)}
    ${row("★ Ratings", `<div class="chips" id="lprate">${rates.map(([s, label]) => `<button type="button" class="chip ${esc(p.now === s ? "on" : "")}" data-rate="${esc(s)}" ${!s && p.forced ? "disabled" : ""}>${esc(label)}</button>`).join("")}</div>`)}
    ${p.slider ? row("Cover size", p.slider) : ""}
    <div class="lpgo">${LS.on ? "" : '<button type="button" id="lsel">Select titles</button>'}<button type="button" class="btn-p" id="lpgo">Show ${esc(plural(p.count, "title"))}</button></div>`);
}
/* one line of the panel; html made with esc */
function lpLine(label, html) { return `<div class="lpf"><span>${esc(label)}</span>${html}</div>`; }
/* the panel itself; rows: html made with esc; reset: the link at the top */
function lpPanel(rows, title = "Filters", reset = true) {
  return `<div id="lpsheet" class="${esc((LP.open ? "open" : "") + (LP.rise ? " rise" : ""))}"><div class="lpshade" id="lpshade"></div>
    <div class="lpbox" id="lpbox" role="dialog" aria-label="${esc(title)}" tabindex="-1"><div class="lph"><b>${esc(title)}</b>${reset ? '<button type="button" class="qnlink" id="lpreset">Reset</button>' : ""}</div>
    ${rows}</div></div>`;
}
function lpPanelWire() {
  LP.rise = false;
  $("lpopen").onclick = () => { LP.open = true; $("lpsheet").classList.add("open", "rise"); $("lpbox").focus({ preventScroll: true }); };
  $("lpshade").onclick = lpClose;
  if ($("lpgo")) $("lpgo").onclick = lpClose;
}
function lpClose() { LP.open = false; const s = $("lpsheet"); if (s) s.classList.remove("open", "rise"); if ($("lpopen")) $("lpopen").focus({ preventScroll: true }); }

/* c: { st, change(fn), rate(src) } of library.js */
function lpWire(c) {
  if (!$("lpsheet")) return;
  lpPanelWire();
  if ($("lpstat")) $("lpstat").onclick = e => { const b = e.target.closest("[data-s]"); if (b) c.change(() => { c.st.status = b.dataset.s; }); };
  if ($("lprate")) $("lprate").onclick = e => { const b = e.target.closest("[data-rate]"); if (b) c.rate(b.dataset.rate); };
  $("lpreset").onclick = () => c.change(() => Object.assign(c.st, lpOn() ? { status: "all" } : {}, { genre: "", manual: false, cf: "" }));
  document.querySelectorAll(".lptags [data-off]").forEach(b => { b.onclick = () => c.change(() => { const k = b.dataset.off; c.st[k] = k === "manual" ? false : ""; }); });
}
