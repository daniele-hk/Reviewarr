/* ======================================================================
   SPOTLIGHT (moved out of app.js in 0.8.7): Lists (Your shows, today's lists, trending, this anime season),
   Headlines (RSS / Atom feeds) and the reader. Uses app.js helpers at call time (api, esc, poster, modal...), so it
   loads before app.js.
   0.8.7 Your shows is a status board: one table of 7 rows, newest first; every 10 s
   the board turns to the next 7 (the last page only fills the rows it has) and each row's letters turn in a wave from its left end to its right end, the rows one
   after the other from the top, each starting from its poster. Until the wave reaches a letter it still shows the old one. ‹ › by hand, the mouse
   on top holds it, "All N ›" lists everything in a window. Each visit starts from an empty board that fills.
   ====================================================================== */
const YS_KINDS = { renewed: ["Renewed", "g"], cancelled: ["Cancelled", "rd"], ended: ["Ended", "w"], dated: ["New date", "c"] };
const YS_ROWS = 7, YS_EVERY = 10000, YS_BLANK = [["", "st w"], ["", ""], ["", "dt"], ["", "ag"]], YS_ROW_MS = 300, YS_POSTER_MS = 220, YS_GLYPHS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789";
function ysWhen(at) {   // "2 h", "5 d", "3 w": short, the board has no room for "ago"
  const m = Math.max(0, Math.round((Date.now() - new Date(at)) / 60000));
  if (!isFinite(m)) return "";
  if (m < 60) return m + " m";
  const h = Math.round(m / 60); if (h < 24) return h + " h";
  const d = Math.round(h / 24); return d < 14 ? d + " d" : d < 60 ? Math.round(d / 7) + " w" : Math.round(d / 30) + " mo";
}
const ysKind = n => YS_KINDS[n.kind] || [String(n.kind || ""), "w"];
const ysVals = n => [[ysKind(n)[0], "st " + ysKind(n)[1]], [n.title || "", ""], [n.body || "", "dt"], [ysWhen(n.at), "ag"]];
const ysLetters = t => [...t].map(c => '<span class="ch">' + esc(c) + "</span>").join("");
function ysRow(n) {   // n = null: a dark row (the board starts empty and fills, the last page has dark rows)
  return (n ? '<a class="ysr" href="' + esc(safeHref(n.link || "")) + '"><span class="ysp">' + poster(n.poster, n.title) + "</span>" : '<a class="ysr ysr0"><span class="ysp"></span>') +
    (n ? ysVals(n) : YS_BLANK).map(([v, c]) => '<span class="ysf ' + esc(c) + '" title="' + esc(v) + '"><span>' + ysLetters(v) + "</span></span>").join("") + "</a>";
}
/* one field: every letter keeps the old one (in the layout too) until the wave reaches it, flips a few random
   letters, then lands on the new one; the field's colour changes when its wave starts. A newer turn cancels an older one. */
function ysTurn(f, v, delay, cls) {
  const s = f.firstElementChild, gen = (f._gen = (f._gen || 0) + 1);
  const before = [...s.querySelectorAll(".ch")].map(c => c.textContent).join("").replace(/\s+$/, "");
  s.innerHTML = ysLetters(before.padEnd(v.length));
  setTimeout(() => { if (f._gen === gen) { f.className = cls; f.title = v; } }, delay);
  [...s.querySelectorAll(".ch")].forEach((c, n) => {
    const to = v[n] || " ";
    if (to === c.textContent) return;
    let k = 2 + Math.floor(Math.random() * 2);
    const go = () => {
      if (f._gen !== gen) return;
      c.classList.remove("k"); void c.offsetWidth;
      if (k-- > 0) { c.textContent = YS_GLYPHS[Math.floor(Math.random() * YS_GLYPHS.length)]; c.classList.add("k"); setTimeout(go, 62); }
      else c.textContent = to;
    };
    setTimeout(go, delay + n * 17);
  });
}
function ysAll(items) {
  modal(`<h3 style="margin-top:0">Your shows · ${esc(items.length)}</h3><div class="panel nwl ysallist">${items.map(n =>
    `<a class="nwr" href="${esc(safeHref(n.link))}">${poster(n.poster, n.title)}<div><span class="nk2 ys${esc(ysKind(n)[1])}">${esc(ysKind(n)[0])}</span><b>${esc(n.title)}</b><small>${esc(n.body)}</small></div><i>${esc(ago(n.at))}</i></a>`).join("")}</div>
    <div class="row" style="justify-content:flex-end;margin-top:12px"><button type="button" class="btn" id="ysclose">Close</button></div>`);
  $("ysclose").onclick = closeModal;
  $("modalbox").querySelectorAll(".nwr").forEach(a => { a.addEventListener("click", closeModal); });
}
function ysBoard(box, items) {
  let page = 0, paused = false, last = Date.now();
  const many = items.length > YS_ROWS, pages = Math.ceil(items.length / YS_ROWS);
  // one page of 7 at a time; the last (oldest) page fills only the rows it has, the others stay dark
  const shown = () => Array.from({ length: Math.min(items.length, YS_ROWS) }, (_, i) => items[page * YS_ROWS + i] || null);
  const col = list => '<div class="yscol"><div class="ysh"><span></span><span>Status</span><span>Show</span><span>Detail</span><span>When</span></div>' + list.map(ysRow).join("") + "</div>";
  const clock = () => new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const rows = shown().map(() => null);   // every visit starts from an empty board that fills with the wave
  box.innerHTML = '<div class="ysb"><div class="ysbar"><span>✈ Your shows</span><span class="ysclock" id="ysclock">' + esc(clock()) + '</span><span class="sp"></span>' +
    (many ? '<button type="button" class="ysarr" data-d="-1" aria-label="Back">‹</button><button type="button" class="ysarr" data-d="1" aria-label="Next">›</button>' : "") +
    '<button type="button" class="ysall" id="ysall">All ' + esc(items.length) + " ›</button></div>" +
    '<div class="yscols">' + col(rows) + "</div></div>";
  const b = box.querySelector(".ysb");
  const step = d => {
    page = (page + d + pages) % pages; last = Date.now();
    const now = shown();
    b.querySelectorAll(".ysr").forEach((a, i) => {
      const n = now[i];
      const at = i * YS_ROW_MS, p = a.querySelector(".ysp"), pg = (p._gen = (p._gen || 0) + 1);
      setTimeout(() => {   // the row starts from its poster, then its words turn left to right
        if (p._gen !== pg) return;
        a.classList.toggle("ysr0", !n);
        if (n) a.href = safeHref(n.link || ""); else a.removeAttribute("href");
        p.innerHTML = n ? poster(n.poster, n.title) : ""; p.classList.remove("k"); void p.offsetWidth; p.classList.add("k");
      }, at);
      let left = 0;
      (n ? ysVals(n) : YS_BLANK).forEach(([v, c], j) => {
        const f = a.querySelectorAll(".ysf")[j];
        if (f.firstElementChild.textContent.replace(/\s+$/, "") !== v || f.className !== "ysf " + c) ysTurn(f, v, at + YS_POSTER_MS + left * 17, "ysf " + c);
        left += v.length;
      });
    });
  };
  b.onmouseenter = () => { paused = true; }; b.onmouseleave = () => { paused = false; };
  b.querySelectorAll(".ysarr").forEach(x => { x.onclick = () => step(Number(x.dataset.d)); });
  $("ysall").onclick = () => ysAll(items);
  step(0);
  // every 10 s the whole page turns, top to bottom; the mouse on the board holds it, ‹ › start the 10 s again
  if (many) statTimers.push(setInterval(() => { if (!paused && !document.hidden && document.body.contains(b) && Date.now() - last >= YS_EVERY) step(1); }, 1000));
  statTimers.push(setInterval(() => { const c = $("ysclock"); if (c) c.textContent = clock(); }, 15000));
}

/* News: what happened to your shows, what is out this week, trending, this anime season */
async function viewNews() {
  const tab = pref("newsTab", "overview");
  page.innerHTML = `<h1 class="h1">Spotlight</h1>
    <div class="bar"><div class="bigtabs" id="nwtab" role="tablist"><span role="tab" data-t="overview" class="${esc(tab === "overview" ? "on" : "")}">${ico("list")} Lists</span><span role="tab" data-t="headlines" class="${esc(tab === "headlines" ? "on" : "")}">${ico("news")} Headlines${tab === "headlines" ? ' <em id="nwcount"></em>' : ""}</span></div><span class="sp"></span><span id="nwtools"></span></div>
    <div id="nwbody"></div>`;
  $("nwtab").onclick = e => { const t = e.target.closest("[data-t]"); if (t) { setPref("newsTab", t.dataset.t); viewNews(); } };
  if (tab === "headlines") return viewHeadlines();
  $("nwbody").innerHTML = `<p class="sub">Worked out from your library, TMDB and MyAnimeList: what changed, what people watch, what to watch next.</p>
    <div id="nw-mine" class="small muted">Loading…</div>
    <div id="nw-daily"></div><div id="nw-leave"></div><div id="nw-srv"></div>
    <div class="h2">Trending this week</div><div id="nw-trend" class="small muted">Loading…</div>
    <div class="h2" id="nw-anime-h">This anime season</div><div id="nw-anime" class="small muted">Loading…</div>`;
  const HAVE = { library: ["In library", "l"], radarr: ["In Radarr", "r"], sonarr: ["In Sonarr", "s"] };
  const tile = m => `<div class="nwc">${m.link ? `<a href="${esc(safeHref(m.link))}"${/^(https?:|\/go\/)/.test(m.link) ? ' target="_blank" rel="noopener noreferrer"' : ""}>${poster(m.poster, m.title)}</a>` : poster(m.poster, m.title)}
    <b title="${esc(m.title)}">${esc(m.title)}</b><small>${esc([m.note, m.award_year ? "Winner " + m.award_year : "", m.kind === "tv" ? "Show" : m.kind === "movie" ? "Movie" : m.kind, m.award_year ? "" : m.date ? fmtDate(m.date + "T12:00:00") : m.year, m.episodes ? plural(m.episodes, "episode") : "", m.minutes && m.kind === "movie" ? hmin(m.minutes) : ""].filter(Boolean).join(" · "))}</small>
    <div class="nwrow">${m.score ? `<span class="mals">${Number(m.score).toFixed(2)}</span>` : m.vote ? `<span class="rb3 tmdb" style="position:static" title="TMDB rating (IMDb ratings need OMDb)">${Number(m.vote).toFixed(1)}</span>`
      : m.rate != null ? `<span class="rb3 ${esc(m.rate_src)} ${esc(m.rate_src === "me" ? mrc(m.rate) : "")}" style="position:static" title="${m.rate_src === "me" ? "Your rating" : esc((m.rate_src || "").toUpperCase()) + " rating"}">${fmtN(m.rate)}</span>` : ""}
      ${m.tmdb && (m.kind || "movie") === "movie" && (!m.date || m.date >= isoDay(new Date())) && !m.award_year ? followBtn({ kind: "movie", tmdb: m.tmdb, title: m.title, on: !!m.followed }, true) : ""}
      <span class="sp"></span>${m.have ? `<span class="nwhave ${HAVE[m.have][1]}">✓ ${HAVE[m.have][0]}</span>` : ""}</div></div>`;
  const grid = (id, d, empty) => { const b = $(id); if (!b) return; b.className = "";
    b.innerHTML = (d.items || []).length ? rowHTML(d.items.map(tile).join(""), "nwrow") : `<div class="empty small">${esc(d.error || (d.items ? empty : "This could not be read. Open the page again in a moment."))}</div>`; syncArrows(b); };
  api("/api/news?part=mine").then(d => { const b = $("nw-mine"); if (!b) return; b.className = "";
    if ((d.items || []).length) { ysBoard(b, d.items); return; }   // 0.8.7: the status board
    if (!d.items) { b.innerHTML = '<div class="h2">Your shows</div><div class="empty small">Your shows could not be read. Open the page again in a moment.</div>'; return; }
    if (d.tmdb === false) { b.innerHTML = '<div class="h2">Your shows</div>' + needBox("Spotlight", "tmdb", "What changed in your shows, and what people watch, comes from TMDB."); return; }
    b.innerHTML = '<div class="h2">Your shows</div><div class="empty small">Nothing yet. Reviewarr compares the status of your shows on TMDB at every refresh: renewals, cancellations, endings and new dates appear here (the first check only takes a picture).</div>'; });
  // lists that change with time: today's theme, anniversaries of the week, something different
  api("/api/news?part=daily").then(d => { const b = $("nw-daily"); if (!b) return;
    b.innerHTML = (d.sections || []).map(s => `<div class="h2 ${esc(s.seasonal ? "seas" : "")}">${s.seasonal ? "✦ " : ""}${esc(s.title)}</div><p class="sub" style="margin:-6px 0 12px">${esc(s.sub)}</p>${rowHTML(s.items.map(tile).join(""), "nwrow")}`).join(""); syncArrows(b); carePlaceLeaving(); });
  careLeaving($("nw-leave")).then(carePlaceLeaving);   // care.js (0.8.9): Leaving soon, second row after the seasonal one
  // 0.8.17: Most watched on the servers this week, for everyone; counts only, never who
  api("/api/news?part=servers").then(d => { const b = $("nw-srv"); if (!b || !(d.items || []).length) return;
    b.innerHTML = `<div class="h2">Most watched on the servers</div><p class="sub" style="margin:-6px 0 12px">${esc("This week, every server together · " + plural(d.people || 0, "person", "people") + " watched something")}</p>${rowHTML(d.items.map(tile).join(""), "nwrow")}`;
    syncArrows(b); });
  api("/api/news?part=trending").then(d => grid("nw-trend", d, "This needs TMDB too."));
  api("/api/news?part=anime").then(d => { if (d.season && $("nw-anime-h")) $("nw-anime-h").textContent = "This anime season · " + d.season; grid("nw-anime", d, "MyAnimeList cannot be reached."); });}

/* News › Headlines: RSS / Atom feeds, "About you" first, your own feeds and languages */
let hlAsked = 0;
async function viewHeadlines() {
  const mine = pref("hlMine", false), lang = pref("hlLang", "");
  const box0 = $("nwbody"), n = ++hlAsked;
  if (!box0) return;   // the feeds were read while another page was opened
  box0.innerHTML = '<div class="small muted">Loading…</div>';
  const j = await hlFetch(mine, lang);
  if (n !== hlAsked || !box0.isConnected) return;   // the other tab of Spotlight, another page, or another choice meanwhile
  const langs = [...new Set((j.feeds || []).filter(f => f.on).map(f => f.lang))];
  $("nwtools").innerHTML = `<span class="chips"><span class="chip ${esc(mine ? "on" : "")}" id="hlmine" title="Headlines that name a title of your library or something you follow">About you</span>
    ${langs.length > 1 ? `<select id="hllang"><option value="">All languages</option>${langs.map(l => `<option value="${esc(l)}" ${l === lang ? "selected" : ""}>${esc(l.toUpperCase())}</option>`).join("")}</select>` : ""}
    <button class="btn-g btn-s" id="hlref" title="Read the feeds now (they are also read every 30 minutes)">${ico("scan")}</button><button class="btn-g btn-s" id="hlfeeds">Feeds…</button></span>`;
  const items = (j.items || []).slice();   // the newest first; older ones are added while you scroll (hlpage.js)
  const count = more => { if ($("nwcount")) $("nwcount").textContent = items.length ? items.length + (more ? "+" : "") : ""; };
  count(j.next);
  // a colour per source (the same source always gets the same one)
  const tint = s => "t" + ([...(s || "")].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7) % 6);
  const side = { left: false };   // hlpage.js: the short list starts at the right
  $("nwbody").innerHTML = items.length ? `<div class="hltip">Click a headline to read it here · <kbd>Ctrl</kbd>+click opens the site</div><div class="hlpage" id="hmos">${hlPage(items, tint, side)}</div>`
    : `<div class="empty">${mine ? "No headline names your titles or what you follow yet." : (j.feeds || []).some(f => f.on) ? "No headlines yet: feeds are read every 30 minutes (the first time a minute after start)." : "All feeds are off. Turn some on in Feeds…"}</div>`;
  if ($("hmos")) {
    // pictures load a few at a time, as they come into view: the browser keeps room for the article you open
    imgQ.list = []; imgQ.paused = false;
    const io = new IntersectionObserver(es => es.forEach(x => { if (x.isIntersecting) { io.unobserve(x.target); imgQ.list.push(x.target); qPump(); } }), { rootMargin: "1200px" });
    const box = $("hmos"), watch = () => box.querySelectorAll("img[data-qsrc]:not([data-w])").forEach(im => { im.dataset.w = 1; io.observe(im); });
    watch();
    box.addEventListener("hlmore", e => {
      const fresh = e.detail.fresh, day = hlDay(items[items.length - 1].at);
      items.push(...fresh); box.insertAdjacentHTML("beforeend", hlPage(fresh, tint, side, day)); watch(); count(e.detail.next);
    });
    hlEndless(box, items, j.next, before => hlFetch(mine, lang, before));
    $("hmos").addEventListener("error", e => { if (e.target.tagName === "IMG") { const b = e.target.closest(".hlc"); e.target.parentNode.remove(); if (b) b.classList.add("noim"); } }, true);
    // pointing at a headline already asks the server to read it: by the click it is often ready
    const warm = new Set();
    $("hmos").addEventListener("mouseover", debounce(e => { const a = e.target.closest && e.target.closest("[data-hid]"); if (!a || warm.has(a.dataset.hid)) return;
      warm.add(a.dataset.hid); fetch("/api/headlines/read?id=" + encodeURIComponent(a.dataset.hid), { credentials: "same-origin" }).catch(() => {}); }, 180));
    $("hmos").onclick = e => {
      const a = e.target.closest("[data-hid]"); if (!a || e.ctrlKey || e.metaKey || e.shiftKey) return;   // Ctrl+click still opens the site
      e.preventDefault();
      document.querySelectorAll(".hlc.sel").forEach(x => x.classList.remove("sel")); a.classList.add("sel");
      readHeadline(items.find(h => h.id === a.dataset.hid), tint);
    };
  }
  $("hlmine").onclick = () => { setPref("hlMine", !mine); viewHeadlines(); };
  if ($("hllang")) $("hllang").onchange = e => { setPref("hlLang", e.target.value); viewHeadlines(); };
  $("hlfeeds").onclick = feedsModal;
  $("hlref").onclick = async () => { const b = $("hlref"); b.disabled = true; b.classList.add("spin"); const r = await api("/api/headlines/refresh", {}); toast(!r.ok ? r.msg || "Could not read the feeds" : r.fresh ? "Already up to date" : "Feeds read", !r.ok); if (b.isConnected) viewHeadlines(); };
}
document.addEventListener("error", e => { const b = e.target && e.target.closest && e.target.closest(".hrim"); if (b) b.remove(); }, true);
/* the reader: on wide screens the panel on the right, on phones a window */
/* a small queue for the page's pictures (three at a time); it pauses while an article is being opened */
const imgQ = { active: 0, max: 3, list: [], paused: false };
function qPump() {
  while (!imgQ.paused && imgQ.active < imgQ.max && imgQ.list.length) {
    const im = imgQ.list.shift(); if (!im.isConnected || !im.dataset.qsrc) continue;
    imgQ.active++;
    const done = () => { imgQ.active--; qPump(); };
    im.addEventListener("load", done, { once: true }); im.addEventListener("error", done, { once: true });
    im.decoding = "async";   // large pictures are decoded aside: scrolling stays smooth
    im.src = im.dataset.qsrc; delete im.dataset.qsrc;
  }
}
async function readHeadline(h, tint) {
  if (!h) return;
  imgQ.paused = true;   // the article first, the pictures behind it after
  const close = `<button class="hrclose" id="hrclose" title="Close (Esc)" aria-label="Close">✕</button>`;
  const head = `${close}${h.image ? `<div class="hrim"><img src="/api/headlines/img?id=${esc(h.id)}" alt=""></div>` : ""}<div class="hrx"><div class="hbm"><span class="hsrc ${tint(h.source)}">${esc(h.source)}</span><span class="dim" id="hrmeta">${esc(ago(h.at))}</span></div><h3>${esc(h.title)}</h3>`;
  // the reader opens in the middle, over the page (which is blurred behind it): nothing moves underneath
  const out = html => {
    let ov = $("hrov");
    if (!ov) {
      ov = document.createElement("div"); ov.id = "hrov"; ov.className = "hrov";
      ov.innerHTML = `<div class="hread" id="hread" role="dialog" aria-modal="true"></div>`;
      document.body.appendChild(ov);
      ov.addEventListener("click", e => { if (e.target === ov) closeReader(); });
      requestAnimationFrame(() => requestAnimationFrame(() => ov.classList.add("open")));
      document.body.classList.add("noscroll");
    }
    const b = $("hread"); b.innerHTML = html; b.scrollTop = 0;
    $("hrclose").onclick = closeReader;
  };
  // while the site answers: the feed's summary right away, and a soft placeholder for the rest
  out(head + `${h.summary ? `<p class="hrlede">${esc(h.summary)}</p>` : ""}<div class="hrwait"><i></i><i></i><i style="width:70%"></i><span>Reading the article on ${esc(h.source)}…</span></div></div>`);
  const r = await api("/api/headlines/read?id=" + encodeURIComponent(h.id));
  imgQ.paused = false; setTimeout(qPump, 400);
  if (!$("hrov") || !document.querySelector(`.hlc.sel[data-hid="${CSS.escape(h.id)}"]`)) return;   // closed, or another headline was picked meanwhile
  const site = esc(h.source);
  const blk = b => b.t === "h" ? `<h4>${esc(b.x)}</h4>` : b.t === "li" ? `<p class="hrli">${esc(b.x)}</p>` : b.t === "q" ? `<blockquote>${esc(b.x)}</blockquote>` : b.t === "more" ? `<p class="small muted">… the article goes on.</p>` : `<p>${esc(b.x)}</p>`;
  const body = r.ok ? `${r.lede ? `<p class="hrlede">${esc(r.lede)}</p>` : ""}${(r.blocks || []).map(blk).join("")}
      ${r.full ? "" : `<p class="small muted">${site} does not let apps read its pages: here is the summary from its feed.</p>`}`
    : `<p class="small muted">${esc(r.msg || "Could not read it")}</p>`;
  const meta = [r.author ? "by " + r.author : "", r.words ? Math.max(1, Math.round(r.words / 230)) + " min read" : ""].filter(Boolean).join(" · ");
  out(head.replace(`id="hrmeta">${esc(ago(h.at))}`, () => `id="hrmeta">${esc([ago(h.at), meta].filter(Boolean).join(" · "))}`) + body +
    `<a class="btn hrgo" href="${esc(safeHref(h.link))}" target="_blank" rel="noopener noreferrer">${(r.blocks || []).some(b => b.t === "more") || !r.full ? "Continue" : "Open the article"} on ${site} ↗</a></div>`);
}
document.addEventListener("keydown", e => { if (e.key === "Escape" && $("hrov")) closeReader(); });
window.addEventListener("hashchange", () => { if ($("hrov")) closeReader(); });
/* the reader slides away */
function closeReader() {
  const ov = $("hrov"); if (!ov) return;
  ov.classList.remove("open"); ov.id = "";
  imgQ.paused = false; qPump();   // closed before the site answered: the pictures of the page go on
  document.body.classList.remove("noscroll");
  document.querySelectorAll(".hlc.sel").forEach(x => x.classList.remove("sel"));
  setTimeout(() => ov.remove(), 420);
}
async function feedsModal(typed) {   // typed: a feed being added, kept while another one is switched
  const j = await api("/api/me/feeds");
  if (!j.items) { toast("Your feeds could not be read. " + (j.msg || ""), true); return; }   // 0.9.9: an empty list here took the place of the saved one
  let items = j.items;
  const custom = () => items.filter(f => !f.builtin).map(f => ({ name: f.name, url: f.url, lang: f.lang, on: f.on }));
  // the change is made on what is saved now: a feed added on another device stays
  const save = make => inLine(async () => { const now = await api("/api/me/feeds"); if (now.items) items = now.items; const r = now.items ? await api("/api/me/feeds", make()) : now; if (!r.ok) { if (!$("fd-msg")) { toast(r.msg || "Could not save", true); return false; } $("fd-msg").textContent = r.msg || "Could not save"; $("modalbox").querySelectorAll("[data-fon]").forEach(c => { const f = items.find(x => x.id === c.dataset.fon); if (f) c.checked = !!f.on; }); return false; } toast("Feeds saved");
    if ($("fd-url") && $("modalbox").querySelector(".fdl")) feedsModal(make.add ? null : ["fd-url", "fd-name", "fd-lang"].map(i => $(i).value));   // closed meanwhile: it stays closed
    return true; });
  modal(`<h3 style="margin-top:0">Feeds</h3><p class="note">Headlines come from these feeds (English by default). Add your own: any RSS or Atom address on the internet. Your choice is personal.</p>
    <div class="fdl">${items.map(f => `<div class="fdr"><label class="tog"><input type="checkbox" data-fon="${esc(f.id)}" ${f.on ? "checked" : ""}><i></i></label>
      <div><b>${esc(f.name)}</b><small>${esc(f.lang.toUpperCase())} · ${esc(f.topic || "")}${f.ok === false ? ` · <span class="bad">${esc(f.error || "not working")}</span>` : f.ok ? " · ✓ working" : ""}</small></div>
      ${f.builtin ? "" : `<button class="btn-g btn-s btn-d" data-fdel="${esc(f.id)}" title="Remove">×</button>`}</div>`).join("")}</div>
    <h4>Add a feed</h4><div class="form"><input id="fd-url" placeholder="https://… (RSS or Atom)"><div class="row"><input id="fd-name" placeholder="Name (optional)" style="flex:1" maxlength="40">
      <input id="fd-lang" placeholder="Language, e.g. en" style="width:150px" maxlength="2"><button id="fd-test">Check</button><button class="btn-p" id="fd-add">Add</button></div>
      <div class="small muted">Public internet addresses only${isAdmin() ? "; as an admin you can also add a feed from your home network or Tailscale (for example FreshRSS)" : ""}.</div>
      <div id="fd-res" class="small"></div><div class="msg" id="fd-msg"></div></div>
    <div class="row" style="margin-top:12px"><span class="sp"></span><button class="btn-g" id="fd-close">Close</button></div>`);
  if (typed) ["fd-url", "fd-name", "fd-lang"].forEach((i, k) => { $(i).value = typed[k]; });
  $("fd-close").onclick = () => { closeModal(); viewHeadlines(); };
  $("modalbox").querySelectorAll("[data-fon]").forEach(c => { c.onchange = () => {
    const on = c.checked, id = c.dataset.fon, builtin = items.some(x => x.id === id && x.builtin);
    save(() => {
      const rows = items.map(x => x.id === id ? Object.assign({}, x, { on }) : x);
      return builtin ? { off: rows.filter(x => x.builtin && !x.on).map(x => x.id) } : { custom: custom().map((x, i) => Object.assign(x, { on: rows.filter(y => !y.builtin)[i].on })) };
    });
  }; });
  $("modalbox").querySelectorAll("[data-fdel]").forEach(b => { b.onclick = () => save(() => { const gone = items.find(x => x.id === b.dataset.fdel); return { custom: custom().filter(x => !gone || x.url !== gone.url) }; }); });
  $("fd-test").onclick = async () => {
    $("fd-res").textContent = "Checking…";
    const r = await api("/api/feeds/test", { url: $("fd-url").value });
    if (!r.ok) { $("fd-res").innerHTML = `<span class="bad">✗ ${esc(r.msg)}</span>`; return; }
    if (!$("fd-name").value) $("fd-name").value = (r.title || "").slice(0, 40);
    if (!$("fd-lang").value && r.lang) $("fd-lang").value = r.lang;
    $("fd-res").innerHTML = `<span class="ok">✓ ${esc(r.title || "Feed")}</span> · ${plural(r.count, "headline")}${r.newest ? " · newest " + esc(ago(r.newest)) : ""}${r.lang ? " · language " + esc(r.lang.toUpperCase()) : ""}<ul class="fdlat">${(r.latest || []).map(t => `<li>${esc(t)}</li>`).join("")}</ul>`;
  };
  $("fd-add").onclick = () => { $("fd-add").disabled = true; const one = { url: $("fd-url").value, name: $("fd-name").value, lang: $("fd-lang").value || "en" }; save(Object.assign(() => ({ custom: custom().concat(one) }), { add: true })).then(ok => { if (!ok && $("fd-add")) $("fd-add").disabled = false; }); };
}

