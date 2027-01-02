/* ======================================================================
   MOVIES › COLLECTIONS, ANIME › FRANCHISES (moved out of app.js in 0.9.5): piles of covers, how many you have, what
   comes next. library.js draws the page and the views; here are the controls of this view and its list. On the phone:
   the search, three groups and the same Filters panel as the titles (libphone.js). A pile opens timeline.js.
   Uses app.js helpers at call time (api, esc, pref, poster, plural, sizeSlider...), so it loads before app.js.
   ====================================================================== */
const CL = { data: null, cat: "", seq: 0, timer: 0 };
const CL_FILT = { all: ["All", () => true], missing: ["Missing some", c => c.owned < c.total], complete: ["Complete", c => c.owned >= c.total],
  coming: ["Coming soon", c => !!c.next], unwatched: ["Not all watched", c => c.watched < c.owned], watched: ["All watched", c => c.watched >= c.owned] };
const CL_SORT = { name: ["Name", (a, b) => a.name.localeCompare(b.name)], size: ["Size", (a, b) => b.total - a.total || a.name.localeCompare(b.name)],
  missing: ["Most missing", (a, b) => (b.total - b.owned) - (a.total - a.owned) || a.name.localeCompare(b.name)],
  year: ["First release", (a, b) => (a.year || "9999").localeCompare(b.year || "9999")] };
const CL_TOP = ["all", "missing", "complete"];   // the groups in view on the phone, the others are in the panel
/* the filter and the order of this view are remembered per device */
const clFilt = () => { const k = pref("collFilter", "all"); return CL_FILT[k] ? k : "all"; };
const clSort = () => { const k = pref("collSort", "name"); return CL_SORT[k] ? k : "name"; };

/* the controls above the list; p: what library.js knows of the page (phone, search, views) */
function clBar(p) {
  const sort = `<select id="csort" aria-label="Sort by">${Object.entries(CL_SORT).map(([k, [label]]) => `<option value="${esc(k)}" ${esc(clSort() === k ? "selected" : "")}>${esc((p.phone ? "" : "Sort: ") + label)}</option>`).join("")}</select>`;
  if (!p.phone) return `<div class="bar clbar"><div class="chips" id="clshow"></div><span class="sp"></span>${p.search}${sort}</div>`;   // the views and the cover size: libdesk.js
  const row = lpLine;
  return `<div class="lprow">${p.search}<button type="button" id="lpopen" aria-haspopup="dialog">${ico("filter")} Filters<em id="clnum" hidden>1</em></button></div>
    <div class="lpst" id="clst"></div><div class="chips lptags" id="cltag" hidden></div>
    ${lpPanel(`${row("Show", '<div class="chips" id="clshow"></div>')}${row("Sort by", sort)}${row("View", p.views)}${row("Cover size", sizeSlider())}
      <div class="lpgo"><button type="button" class="btn-p" id="lpgo">Show</button></div>`)}`;
}
function clWire(cat, st) {
  const pick = e => { const b = e.target.closest("[data-k]"); if (b) { setPref("collFilter", b.dataset.k); clDraw(st); } };
  ["clshow", "clst", "cltag"].forEach(id => { if ($(id)) $(id).onclick = pick; });
  $("csort").onchange = e => { setPref("collSort", e.target.value); clDraw(st); };
  $("lq").oninput = debounce(() => { if (!$("lq")) return; st.q = $("lq").value; libCache.q = Object.assign(libCache.q || {}, { [cat]: st.q }); clDraw(st); }, 200);
  if ($("lpsheet")) { lpPanelWire(); $("lpreset").onclick = () => { setPref("collFilter", "all"); clDraw(st); }; }
  if (CL.cat !== cat) CL.data = null;
  CL.cat = cat;
  clDraw(st);
  clLoad(cat, st);
}
async function clLoad(cat, st) {
  const seq = ++CL.seq;
  clearTimeout(CL.timer);
  const j = await api("/api/collections?cat=" + cat);
  if (seq !== CL.seq || !$("colbox")) return;   // another section or view was opened meanwhile
  if (!j.items && !CL.data) return boxFailed($("colbox"), j.msg, () => clLoad(cat, st));   // 0.9.9: not "none yet" when nobody knows
  if (j.items) { CL.data = j; clDraw(st); }   // one look that failed: what is there stays
  if (clBusy(CL.data, cat)) CL.timer = setTimeout(() => { if (seq === CL.seq && $("colbox")) clLoad(cat, st); }, 3000);
}
/* what is still being looked up: the list refreshes by itself meanwhile */
const clBusy = (j, cat) => { const s = j.stats || {}; return cat === "anime" ? s.todo > 0 || s.franchise_todo > 0 : !!(j.progress || {}).running || j.left > 0; };

/* two covers for a pair, three for anything bigger, never the same picture twice */
function clPile(c) {
  const n = Math.min(c.total >= 3 ? 3 : 2, c.posters.length) || 1;
  const slots = n === 3 ? ["b2", "b1", "f"] : n === 2 ? ["b1", "f"] : ["f"];
  const pics = n === 3 ? [c.posters[2], c.posters[1], c.posters[0]] : n === 2 ? [c.posters[1], c.posters[0]] : [c.posters[0] || ""];
  const next = c.next ? " · next: " + c.next.title + (c.next.date ? ", " + fmtDate(c.next.date + "T12:00:00") : "") : "";
  return `<a class="coll n${esc(n)}" href="#/collection/${esc(c.id)}"><div class="stack3">${slots.map((s, k) => `<div class="pl ${esc(s)}">${poster(pics[k], c.name)}</div>`).join("")}</div>
    <b>${c.name.split("/").map(esc).join("/<wbr>")}</b><small>${esc((c.owned >= c.total ? `${esc(c.total)} of ${esc(c.total)} · complete ✓` : `${esc(c.owned)} of ${esc(c.total)} in library`) + next)}</small></a>`;
}
function clNote(j, cat, busy) {
  const s = j.stats || {}, pr = j.progress || {};
  if (cat === "anime") return s.todo > 0 ? `Matching your anime on MyAnimeList: ${s.matched + s.missing} of ${esc(s.total)} done. Franchises are built right after.`
    : busy ? `Building franchises from MyAnimeList relations: ${esc(s.franchise_todo)} entries left. They appear as they are ready.` : s.error || "";
  return !j.tmdb ? "" : busy ? `Looking up collections on TMDB, only the first time: ${pr.done || 0} of ${pr.total || j.left} movies.` : pr.error || "";
}
function clPercent(j, cat) {
  const s = j.stats || {}, pr = j.progress || {}, of = (a, b) => b ? Math.round(100 * a / b) : 0;
  if (cat !== "anime") return of(pr.done, pr.total);
  return s.todo > 0 ? of(s.matched + s.missing, s.total) : of(s.franchise_todo != null ? Math.max(0, (s.matched || 0) - s.franchise_todo) : 0, s.matched);
}
function clDraw(st) {
  const box = $("colbox"), j = CL.data, cat = CL.cat;
  if (!box || !j) return;
  const cf = clFilt(), items = j.items || [], q = (st.q || "").trim().toLowerCase(), all = items.filter(c => !q || c.name.toLowerCase().includes(q));
  const list = all.filter(CL_FILT[cf][1]).sort(CL_SORT[clSort()][1]), one = cat === "anime" ? "franchise" : "collection";
  const chips = keys => keys.map(k => `<button type="button" class="chip ${esc(cf === k ? "on" : "")}" data-k="${esc(k)}">${esc(CL_FILT[k][0])}<b>${esc(all.filter(CL_FILT[k][1]).length)}</b></button>`).join("");
  $("lsub").textContent = (cat === "anime" ? "Franchises from MyAnimeList" : "Collections from TMDB") + " · " + plural(list.length, one);
  $("clshow").innerHTML = chips(Object.keys(CL_FILT));
  if ($("clst")) {
    const other = !CL_TOP.includes(cf);
    $("clst").innerHTML = chips(CL_TOP);
    $("clnum").hidden = $("cltag").hidden = !other;
    $("cltag").innerHTML = other ? `<button type="button" class="chip on" data-k="all" aria-label="${esc("Remove the filter " + CL_FILT[cf][0])}">${esc(CL_FILT[cf][0])} ✕</button>` : "";
    $("lpgo").textContent = "Show " + plural(list.length, one);
  }
  const busy = clBusy(j, cat), note = clNote(j, cat, busy);
  box.innerHTML = `${busy ? `<div class="cbusy"><div class="mprog"><i style="width:${esc(clPercent(j, cat))}%"></i></div><small class="muted">${esc(note)}</small></div>` : note ? `<div class="small muted" style="margin-bottom:12px">${esc(note)}</div>` : ""}
    ${list.length ? `<div class="cgrid2">${list.map(clPile).join("")}</div>` : `<div class="empty">${esc(all.length ? "Nothing in this group." : items.length ? "Nothing matches this search." : `No ${one}s yet.`)}</div>`}`;
  if (cat !== "anime" && !j.tmdb && !items.length) box.innerHTML = needBox("Collections", "tmdb", "TMDB knows which movies belong together.");   // integmap.js
}
