/* ======================================================================
   TO REVIEW (moved out of app.js in 0.8.2): everything finished and not reviewed yet; a ✎ mark on titles with
   quick notes. Uses app.js helpers at call time (api, card, listRow, bannerCard, pref...), so it loads before app.js.
   ====================================================================== */
async function viewQueue() {
  const j = await pageApi("/api/queue");
  const items = j.items || [];
  setQueueCount(items.length);
  const rated = items.filter(i => i.rated).length;   // 0.9.6: a rating (saved, or only in a draft) and no review yet
  const filter = pref("queueFilter", "all"), mode = pref("queueMode", "grid");
  const cats = { all: items.length, movie: items.filter(i => i.level === "movie" && !i.anime).length, show: items.filter(i => i.level === "show" && !i.anime).length, anime: items.filter(i => i.anime).length, rated };
  // 0.8.3: Last watched (latest first, as before) or Date added, either way round
  const sort = pref("queueSort", "watched") === "added" ? "added" : "watched", desc = pref("queueDesc", true) !== false;
  const sk = i => (sort === "added" ? i.added : i.watched_at) || "";
  const vis = items.filter(i => filter === "all" || (filter === "rated" ? i.rated : filter === "anime" ? i.anime : i.level === filter && !i.anime))
    .sort((a, b) => { const x = sk(a), y = sk(b); return (x < y ? -1 : x > y ? 1 : 0) * (desc ? -1 : 1); }).slice(0, 600);
  const when = i => (i.watched_at ? "watched " + fmtDate(i.watched_at) : "");
  // 0.8.2 quick notes (notes.js; off in Settings › Profile & look): banner after the date, list next to it, poster on the right
  const bnText = i => [when(i), qnMark(i)].filter(Boolean).join(" · ");
  let body;
  if (!items.length && j.start) body = startBox(j.start, "What you finish watching waits here for its review.");   // integmap.js
  else if (!vis.length) body = `<div class="empty">${esc(items.length ? filter === "rated" ? "No title with a rating and without a review. When you rate one and do not write about it yet, you find it here." : "Nothing in this group." : "Everything you finished has a review. Nice.")}</div>`;
  else if (mode === "list") body = `<div class="panel blist">${vis.map(i => listRow(i, [LEVEL[i.level] + (i.anime ? " · Anime" : ""), i.year, (i.genres || []).slice(0, 2).join(", ")].filter(Boolean).join(" · "), { status: when(i), noPill: true, note: qnMark(i) })).join("")}</div>`;
  else if (mode === "banner") body = `<div class="banners">${vis.map(i => bannerCard(i, [LEVEL[i.level] + (i.anime ? " · Anime" : ""), i.year, (i.genres || []).slice(0, 2).join(", ")].filter(Boolean).join(" · "), bnText(i),
    `<a class="btn btn-p btn-s" href="#/title/${encodeURIComponent(i.key)}/edit">Write review</a><a class="btn btn-g btn-s" href="#/title/${encodeURIComponent(i.key)}">Open</a>`)).join("")}</div>`;
  else body = `<div class="grid">${vis.map(i => card(i, when(i) || LEVEL[i.level], { metaRight: qnShort(i) })).join("")}</div>`;
  nextList("queue", vis);   // nexttitle.js: Next on the page of a title
  // 0.9.6: on the computer the same layout as the Library (libdesk.js): views beside the name, the cover size under them
  const phone = lpOn(), sub = "Everything you finished and have not reviewed yet", views = viewSwitch("qmode", mode);
  const chips = `<div class="chips" id="qf">${[["all", "All"], ["movie", "Movies"], ["show", "Shows"], ["anime", "Anime"], ["rated", "Rated"]].map(([k, l]) => `<span class="chip ${esc(filter === k ? "on" : "")}" data-k="${esc(k)}">${esc(l)}<b>${esc(cats[k])}</b></span>`).join("")}</div>`;
  const order = `<select id="qsort" aria-label="Sort">${[["watched", "Last watched"], ["added", "Date added"]].map(([k, l]) => `<option value="${esc(k)}" ${esc(k === sort ? "selected" : "")}>Sort: ${esc(l)}</option>`).join("")}</select><button id="qdir" title="Reverse the order">${esc(desc ? "↓" : "↑")}</button>`;
  page.innerHTML = phone ? `<h1 class="h1">To review</h1><p class="sub">${esc(sub)}</p><div class="bar">${chips}<span class="sp"></span>${order}${views}</div><div id="qbody">${body}</div>`
    : `<div class="lhead"><h1 class="h1">To review</h1><span class="sp"></span>${views}</div><div class="ldl2"><p class="sub">${esc(sub)}</p><span class="sp"></span>${mode === "grid" ? sizeSlider() : ""}</div>
      <div class="bar ldbar">${chips}<span class="ldr"><span class="row">${order}</span></span></div><div id="qbody" class="szd">${body}</div>`;
  wireSize();
  lpRedraw("qbody", viewQueue);
  $("qf").onclick = e => { const c = e.target.closest("[data-k]"); if (c) { setPref("queueFilter", c.dataset.k); viewQueue(); } };
  $("qsort").onchange = e => { setPref("queueSort", e.target.value); setPref("queueDesc", true); viewQueue(); };
  $("qdir").onclick = () => { setPref("queueDesc", !desc); viewQueue(); };
  $("qmode").onclick = e => { const m = e.target.closest("[data-m]"); if (m) { setPref("queueMode", m.dataset.m); viewQueue(); } };
}
