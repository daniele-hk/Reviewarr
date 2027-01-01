/* ======================================================================
   THE LIBRARY ON THE COMPUTER (0.9.6, mockup v115 A1) of Movies / Shows / Anime: the views as icons, Select and Add a
   title beside the name; the cover size under them; one row to look for titles (status, search, ★ Ratings, sort) and
   the rest under "Filters". The panel is the one of libphone.js, opened under its button. The controls keep the ids
   library.js wires. Uses libphone.js / filters.js helpers at call time; loads before library.js.
   ====================================================================== */
/* p: title, sub, views, add, coll, legend, slider (html made with esc by library.js) */
function ldHead(p) {
  return `<div class="lhead"><h1 class="h1">${esc(p.title)}</h1><span class="sp"></span>${p.views}${p.coll ? "" : `<button type="button" class="${esc(LS.on ? "btn-p" : "")}" id="lsel" title="Pick titles and change them together">${esc(LS.on ? "Done" : "Select")}</button>`}${p.add}</div>
    <div class="ldl2">${p.sub}<span class="sp"></span>${p.legend}${p.slider}</div>`;
}
/* p: st, stats, manual, genreSel, sortSel, dirBtn, search, filter, name, rate, count */
/* 0.9.9: the same "Filters" button for every list (the Library, To review, My reviews). n: how many are in use; rows: html made with esc */
function ldFilters(n, rows) {
  return `<span class="ldf"><button type="button" id="lpopen" aria-haspopup="dialog">${ico("filter")} Filters${n ? `<em>${esc(n)}</em>` : ""}</button>
    ${lpPanel(rows)}</span>`;
}
/* the filters in use, under the row: [[label, key]]; a click takes one away */
function ldTags(tags, id = "") {
  return tags.length ? `<div class="chips lptags" id="${esc(id)}">${tags.map(([label, k]) => `<button type="button" class="chip on" data-off="${esc(k)}" aria-label="${esc("Remove the filter " + label)}">${esc(label)} ✕</button>`).join("")}</div>` : "";
}
function ldBar(p) {
  const st = p.st, tags = [[st.manual ? "Added by hand" : "", "manual"], [st.genre, "genre"], [p.name, "cf"]].filter(x => x[0]);
  return `<div class="bar ldbar"><div class="chips" id="lstat">${lpStats(p)}</div>${p.search}<span class="ldr">${p.rate}<span class="row">${p.sortSel}${p.dirBtn}</span>
    ${ldFilters(tags.length, `${p.genreSel ? lpLine("Genre", p.genreSel) : ""}${lpLine("Custom filter", p.filter)}
      ${lpLine("Show only", `<div class="chips"><button type="button" class="chip ${esc(st.manual ? "on" : "")}" id="lman" title="Only the titles you added by hand">Added by hand<b>${esc(p.manual)}</b></button></div>`)}`)}</span></div>
    ${ldTags(tags)}`;
}
