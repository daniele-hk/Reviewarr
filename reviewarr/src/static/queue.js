/* ======================================================================
   TO REVIEW (moved out of app.js in 0.8.2): everything finished and not reviewed yet; a ✎ mark on titles with
   quick notes. Uses app.js helpers at call time (api, card, listRow, bannerCard, pref...), so it loads before app.js.
   ====================================================================== */
let queueQ = "", queueMax = 600;   // 0.9.9: the search, kept while the app is open; how many titles are drawn
async function viewQueue(soft) {
  const j = await pageApi("/api/queue"), items = j.items;
  if (notRead(items, j, soft)) return;
  setQueueCount(items.length);
  queueDraw(j, items);
}
function queueDraw(j, items) {
  const again = () => queueDraw(j, items), phone = lpOn();
  const rated = items.filter(i => i.rated).length;   // 0.9.6: a rating (saved, or only in a draft) and no review yet
  const filter = pref("queueFilter", "all"), mode = pref("queueMode", "grid"), q = queueQ.trim().toLowerCase();
  const cats = { all: items.length, movie: items.filter(i => i.level === "movie" && !i.anime).length, show: items.filter(i => i.level === "show" && !i.anime).length, anime: items.filter(i => i.anime).length, rated };
  // 0.8.3: Last watched (latest first, as before) or Date added, either way round
  const sort = pref("queueSort", "watched") === "added" ? "added" : "watched", desc = pref("queueDesc", true) !== false;
  const sk = i => (sort === "added" ? i.added : i.watched_at) || "";
  const found = items.filter(i => filter === "all" || (filter === "rated" ? i.rated : filter === "anime" ? i.anime : i.level === filter && !i.anime))
    .filter(i => !q || (i.label || i.title || "").toLowerCase().includes(q))
    .sort((a, b) => { const x = sk(a), y = sk(b); return (x < y ? -1 : x > y ? 1 : 0) * (desc ? -1 : 1); }), vis = found.slice(0, queueMax);
  const when = i => (i.watched_at ? "watched " + fmtDate(i.watched_at) : "");
  // 0.9.9: under a small cover only the day, with the year when it is not this one
  const day = i => { const d = i.watched_at ? new Date(i.watched_at) : null; return !d ? "" : d.getFullYear() === new Date().getFullYear() ? d.toLocaleDateString(undefined, { month: "short", day: "numeric" }) : fmtDate(i.watched_at); };
  // 0.8.2 quick notes (notes.js; off in Settings › Profile & look): banner after the date, list next to it, poster on the right
  const bnText = i => [when(i), qnMark(i)].filter(Boolean).join(" · ");
  let body;
  if (!items.length && j.start) body = startBox(j.start, "What you finish watching waits here for its review.");   // integmap.js
  else if (!vis.length) body = `<div class="empty">${esc(q ? "No title to review matches this search." : items.length ? filter === "rated" ? "No title with a rating and without a review. When you rate one and do not write about it yet, you find it here." : "Nothing in this group." : "Everything you finished has a review. Nice.")}</div>`;
  else if (mode === "list") body = `<div class="panel blist">${vis.map(i => listRow(i, [LEVEL[i.level] + (i.anime ? " · Anime" : ""), i.year, (i.genres || []).slice(0, 2).join(", ")].filter(Boolean).join(" · "), { status: when(i), noPill: true, note: qnMark(i) })).join("")}</div>`;
  else if (mode === "banner") body = `<div class="banners">${vis.map(i => bannerCard(i, [LEVEL[i.level] + (i.anime ? " · Anime" : ""), i.year, (i.genres || []).slice(0, 2).join(", ")].filter(Boolean).join(" · "), bnText(i),
    `<a class="btn btn-p btn-s" href="#/title/${encodeURIComponent(i.key)}/edit">Write review</a><a class="btn btn-g btn-s" href="#/title/${encodeURIComponent(i.key)}">Open</a>`)).join("")}</div>`;
  else body = `<div class="grid">${vis.map(i => card(i, (phone ? day(i) : when(i)) || LEVEL[i.level], { metaRight: qnShort(i) })).join("")}</div>`;
  if (found.length > vis.length) body += `<div style="text-align:center;margin-top:20px"><button type="button" id="qmore">Show more (${esc(found.length - vis.length)} left)</button></div>`;
  nextList("queue", found);   // nexttitle.js: Next on the page of a title
  // 0.9.6: on the computer the same layout as the Library (libdesk.js): views beside the name, the cover size under them
  // 0.9.9 (A of mockup v130): phone and tablet too: the search, four groups, the rest in the panel of libphone.js
  const sub = "Everything you finished and have not reviewed yet", views = viewSwitch("qmode", mode);
  const groups = [["all", "All"], ["movie", "Movies"], ["show", "Shows"], ["anime", "Anime"], ["rated", "Rated"]];
  const chip = ([k, l]) => `<button type="button" class="chip ${esc(filter === k ? "on" : "")}" data-k="${esc(k)}">${esc(l)}<b>${esc(cats[k])}</b></button>`;
  const chips = `<div class="chips" id="qf">${groups.map(chip).join("")}</div>`;
  const order = `<select id="qsort" aria-label="Sort">${[["watched", "Last watched"], ["added", "Date added"]].map(([k, l]) => `<option value="${esc(k)}" ${esc(k === sort ? "selected" : "")}>${esc(phone ? "" : "Sort: ")}${esc(l)}</option>`).join("")}</select><button type="button" id="qdir" title="Reverse the order">${esc(desc ? "↓" : "↑")}</button>`;
  const box = $("lpbox"), at = box ? box.scrollTop : 0;
  page.innerHTML = phone ? `<h1 class="h1">To review</h1><p class="sub">${esc(sub)}</p>
      <div class="lprow"><input type="search" id="qq" placeholder="Search…" value="${esc(queueQ)}"><button type="button" id="lpopen" aria-haspopup="dialog">${ico("filter")} Filters${filter === "rated" ? "<em>1</em>" : ""}</button></div>
      <div class="lpst four" id="qtop">${groups.slice(0, 4).map(chip).join("")}</div>
      ${filter === "rated" ? '<div class="chips lptags"><button type="button" class="chip on" id="qoff" aria-label="Remove the filter Rated">Rated ✕</button></div>' : ""}
      ${lpPanel(`${lpLine("Show", chips)}${lpLine("Sort by", `<div class="lpsort">${order}</div>`)}${lpLine("View", views)}${mode === "grid" ? lpLine("Cover size", sizeSlider()) : ""}
        <div class="lpgo"><button type="button" class="btn-p" id="lpgo">Show ${esc(plural(found.length, "title"))}</button></div>`)}
      <div id="qbody" class="szd">${body}</div>`
    : `<div class="lhead"><h1 class="h1">To review</h1><span class="sp"></span>${views}</div><div class="ldl2"><p class="sub">${esc(sub)}</p><span class="sp"></span>${mode === "grid" ? sizeSlider() : ""}</div>
      <div class="bar ldbar">${chips}<input type="search" id="qq" placeholder="Search…" value="${esc(queueQ)}"><span class="ldr"><span class="row">${order}</span></span></div><div id="qbody" class="szd">${body}</div>`;
  wireSize();
  if ($("lsize") && page.classList.contains("two") && matchMedia("(max-width:600px)").matches) { $("lsize").value = 75; $("lsize").style.setProperty("--p", 25 / 120); }   // three covers in a row until the slider is used
  lpRedraw("qbody", viewQueue);
  const pick = k => { setPref("queueFilter", k); again(); }, pickGroup = e => { const c = e.target.closest("[data-k]"); if (c) pick(c.dataset.k); };
  $("qf").onclick = pickGroup;
  if (phone) {
    lpPanelWire(); $("lpbox").scrollTop = at;
    $("qtop").onclick = pickGroup;
    if ($("qoff")) $("qoff").onclick = () => pick("all");
    $("lpreset").onclick = () => { queueQ = ""; pick("all"); };
  }
  $("qq").oninput = debounce(() => { if (!$("qq")) return; queueQ = $("qq").value; again(); const n = $("qq"); n.focus(); n.setSelectionRange(n.value.length, n.value.length); }, 200);
  if ($("qmore")) $("qmore").onclick = () => { queueMax += 600; again(); };
  $("qsort").onchange = e => { setPref("queueSort", e.target.value); setPref("queueDesc", true); again(); };
  $("qdir").onclick = () => { setPref("queueDesc", !desc); again(); };
  $("qmode").onclick = e => { const m = e.target.closest("[data-m]"); if (m) { setPref("queueMode", m.dataset.m); again(); } };
}
