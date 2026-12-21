/* ======================================================================
   NEW SINCE THE LAST SCAN (0.8.7): Home › New since the last scan › See all. Every movie and show that reached
   the library in the last 30 days (a show also for a new season or episode), the last arrived first, Movies / Shows
   / Anime; NEW on the ones you have not opened yet. Not in the menu: reached from Home only.
   Uses app.js helpers at call time (api, card, pref, setPref), so it loads before app.js.
   ====================================================================== */
async function viewNew() {
  const j = await api("/api/new").catch(() => ({ items: [] }));
  const items = j.items || [];
  const filter = pref("newFilter", "all");
  const cats = { all: items.length, movie: items.filter(i => i.level === "movie" && !i.anime).length,
    show: items.filter(i => i.level === "show" && !i.anime).length, anime: items.filter(i => i.anime).length };
  const vis = items.filter(i => filter === "all" || (filter === "anime" ? i.anime : i.level === filter && !i.anime));
  const added = i => (i.arrived ? "added " + fmtDate(i.arrived) : "");
  const body = vis.length ? `<div class="grid">${vis.map(i => card(i, added(i))).join("")}</div>`
    : `<div class="empty">${esc(items.length ? "Nothing in this group." : "Nothing reached the library in the last " + (j.days || 30) + " days.")}</div>`;
  page.innerHTML = `<div class="crumb"><a href="#/">Home</a></div><h1 class="h1">New since the last scan</h1>
    <p class="sub">${esc(plural(items.length, "title") + " in the last " + (j.days || 30) + " days · the last arrived first · " + items.filter(i => i.new).length + " new for you")}</p>
    <div class="bar"><div class="chips" id="nwf">${[["all", "All"], ["movie", "Movies"], ["show", "Shows"], ["anime", "Anime"]].map(([k, l]) =>
      `<span class="chip ${esc(filter === k ? "on" : "")}" data-k="${esc(k)}">${esc(l)}<b>${esc(cats[k])}</b></span>`).join("")}</div></div>${body}`;
  $("nwf").onclick = e => { const c = e.target.closest("[data-k]"); if (c) { setPref("newFilter", c.dataset.k); viewNew(); } };
}
