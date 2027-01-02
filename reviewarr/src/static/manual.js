/* ======================================================================
   TITLES ADDED BY HAND (0.8.3). "+ Add a title" (on the row of the page title of
   Movies / Shows / Anime) opens a pop-up (0.8.8: Ctrl+K leads to Discover instead): search TMDB, choose, say whether you watched
   it (a date), add. The title is personal; when the same title reaches the media server it takes its place (the
   server moves the reviews, notes and tags). On its pages: "Added by hand", Mark watched on a day
   (movie, episode), ⋯ with Remove from my library (0.9.1), and a switch per episode on a season. Uses app.js helpers at call time.
   ====================================================================== */
let MA = null;   // the pop-up: {q, results, pick, at, busy}
const maToday = () => isoDay(new Date());   // 0.9.1: the user's own day (it was still yesterday after midnight)

function maOpen(q, pick) {
  maClose();
  MA = { q: q || "", results: [], pick: pick || null, at: maToday(), watched: true, busy: false, msg: "" };
  const v = document.createElement("div");
  v.id = "maveil"; v.className = "lfveil";
  v.innerHTML = '<div class="lfdlg madlg" role="dialog" aria-modal="true" aria-label="Add a title"></div>';
  document.body.appendChild(v);
  v.onmousedown = e => { if (e.target === v) maClose(); };
  v.addEventListener("click", maClick);
  requestAnimationFrame(() => v.classList.add("on"));
  maDraw();
  if (MA.q && !MA.pick) maSearch();
}
function maClose() { const v = $("maveil"); if (v) v.remove(); MA = null; }
document.addEventListener("keydown", e => { if (e.key === "Escape" && $("maveil")) { e.preventDefault(); maClose(); } });

function maDraw() {
  const d = document.querySelector("#maveil .madlg"); if (!d || !MA) return;
  const kind = r => (r.kind === "movie" ? "Movie" : "Show") + (r.anime ? " · Anime" : "");
  if (MA.pick) {
    const r = MA.pick;
    d.innerHTML = `<h3>${esc(r.title)}</h3><div class="sub">${esc([kind(r), r.year].filter(Boolean).join(" · "))} (from TMDB)${r.kind === "show" ? ". Its seasons and episodes arrive a moment after you add it." : ""}</div>
      <div class="mastep"><label class="maradio"><input type="radio" name="maw" value="1" ${MA.watched ? "checked" : ""}> Watched on</label>
        <span class="dpick" id="madp"><input type="hidden" value="${esc(MA.at)}"><button type="button" class="dpbtn"></button></span>
        <label class="maradio"><input type="radio" name="maw" value="0" ${MA.watched ? "" : "checked"}> Not watched yet</label>
        <span class="sp"></span><button type="button" class="btn" data-ma="back">Back</button>
        <button type="button" class="btn-p" data-ma="add" ${MA.busy ? "disabled" : ""}>Add to ${esc(r.anime ? "Anime" : r.kind === "movie" ? "Movies" : "Shows")}</button></div>
      ${MA.msg ? `<div class="msg">${esc(MA.msg)}</div>` : ""}`;
    d.querySelectorAll('input[name="maw"]').forEach(x => { x.onchange = () => { MA.watched = x.value === "1" && x.checked; }; });
    datePicker($("madp"), maToday(), v => { MA.at = v; }, { float: true });   // datepick.js
    return;
  }
  d.innerHTML = `<h3>Add a title</h3><div class="sub">From TMDB. Only you see the titles you add; when the same title reaches your media server, it takes its place (your review, notes and tags follow).</div>
    <input type="search" id="maq" maxlength="100" placeholder="Title of a movie or a show" value="${esc(MA.q)}" style="width:100%">
    <div class="mares" id="mares">${MA.need === "tmdb" ? needBox("Adding a title", "tmdb", "Titles are looked up there.") : MA.msg ? `<div class="small muted">${esc(MA.msg)}</div>` : MA.results.map((r, n) => `<button type="button" class="mar ${r.have ? "have" : ""}" data-mp="${esc(n)}" ${r.have ? "disabled" : ""}>
        ${r.poster ? `<img src="${esc(r.poster)}" alt="" loading="lazy">` : '<span class="maph"></span>'}<span class="mat"><b>${esc(r.title)}</b><small>${esc([kind(r), r.year].filter(Boolean).join(" · "))}</small></span>
        <span class="matag">${esc(r.have ? "✓ In your library" : "Choose")}</span></button>`).join("")}</div>`;
  const q = $("maq");
  q.oninput = debounce(() => { MA.q = q.value; maSearch(); }, 350);
  q.focus(); q.setSelectionRange(q.value.length, q.value.length);
}
async function maSearch() {
  if (!MA) return;
  const q = MA.q.trim();
  if (q.length < 2) { MA.results = []; MA.msg = ""; maDraw(); return; }
  const r = await api("/api/manual/search?q=" + encodeURIComponent(q));
  if (!MA || MA.q.trim() !== q) return;
  MA.need = r.need || ""; MA.results = r.results || []; MA.msg = r.msg || (MA.results.length ? "" : "Nothing found on TMDB.");
  maDraw();
}
async function maClick(e) {
  if (!MA) return;
  const p = e.target.closest("[data-mp]");
  if (p) { MA.pick = MA.results[Number(p.dataset.mp)]; MA.msg = ""; maDraw(); return; }
  const b = e.target.closest("[data-ma]"); if (!b) return;
  if (b.dataset.ma === "back") { MA.pick = null; MA.msg = ""; maDraw(); return; }
  if (b.dataset.ma !== "add" || MA.busy) return;
  if (MA.watched && !/^\d{4}-\d{2}-\d{2}$/.test(MA.at || "")) { MA.msg = "Pick the date you watched it"; maDraw(); return; }
  MA.busy = true; maDraw();
  const r = await api("/api/manual/add", { kind: MA.pick.kind, tmdb: MA.pick.tmdb, watched: MA.watched ? MA.at : "" });
  if (!MA) return;
  MA.busy = false;
  if (!r.ok) { MA.msg = r.msg || "Could not add it"; maDraw(); return; }
  toast("Added: " + MA.pick.title);
  refreshQueueCount();   // app.js
  maClose();
  libCache = { cat: null, items: [] };   // the library lists it at once
  go("title/" + encodeURIComponent(r.key));
}

/* ---------- Ctrl+K (0.8.8): under the library's own results at most 3 titles that are not in it (TMDB);
   a click opens the title's page (Request / Add there), "More in Discover…" opens Discover with the same words ---------- */
async function maPalette(q) {
  const box = $("palres"); if (!box || q.length < 3) return;
  const r = await api("/api/manual/search?n=3&q=" + encodeURIComponent(q));
  if ($("palin").value.trim() !== q || !(r.results || []).length) return;
  const old = $("paltmdb"); if (old) old.remove();
  const rows = r.results.filter(x => !x.have);
  if (!rows.length) return;
  const at = box.querySelector(".grp.go");   // before "Go to"
  const key = x => (x.kind === "movie" ? "tmdb:movie:" : "tmdb:tv:") + x.tmdb;
  const html = `<div id="paltmdb"><div class="grp">Not in your library</div>${rows.map(x => `<div class="o" data-mak="${esc(key(x))}">${x.poster ? `<img src="${esc(x.poster)}" alt="" class="mapimg">` : '<span class="mapimg"></span>'}<span class="lb">${esc(x.title)}${x.year ? " (" + esc(x.year) + ")" : ""}</span><small>${esc(x.kind === "movie" ? "Movie" : "Show")}</small></div>`).join("")}
    <div class="o" data-mamore="${esc(q)}"><span class="lb score">More in Discover…</span><small>${esc("“" + q + "”")}</small></div></div>`;
  if (at) at.insertAdjacentHTML("beforebegin", html); else box.insertAdjacentHTML("beforeend", html);
}
document.addEventListener("click", e => {
  const t = e.target.closest("#paltmdb [data-mak], #paltmdb [data-mamore]"); if (!t) return;
  e.stopPropagation();
  closePal();
  if (t.dataset.mamore != null) go(dlRoute("all", { src: "search", q: t.dataset.mamore }));
  else go("title/" + encodeURIComponent(t.dataset.mak));
}, true);

/* ---------- the title page of a title added by hand ---------- */
function manualMeta(j) { return j.manual ? '<span class="mchip">Added by hand</span>' : ""; }
/* "Watched 2 times · first 17 Dec 2026" under the title. 0.9.1: a view made away from the servers (the
   cinema) counts too, and a small calendar icon beside it, only the icon, changes its day */
function playsMeta(j) {
  const p = j.plays, day = p.elsewhere;
  if (!day) return `<span>Watched ${esc(p.count > 1 ? plural(p.count, "time") + " · first" : "once ·")} ${esc(fmtDate(p.first))}</span>`;
  const at = fmtDate(day + "T12:00:00"), first = p.count > 1 && String(p.first).slice(0, 10) !== day;
  const words = "Watched " + (p.count > 1 ? plural(p.count, "time") : "once") + " · " + (p.count > 1 ? "first " : "") + (first ? fmtDate(p.first) + ", " + at : at) + (j.manual ? "" : " not on the server");
  return `<span class="mawatch">${esc(words)}<span class="dpick" id="mawd"><input type="hidden" value="${esc(day)}"><button type="button" class="dpic" title="Change the day" aria-label="Change the day"></button></span></span>`;
}
/* Mark watched / unwatched of a title added by hand, in the row of buttons, and ⋯ with Remove from my library */
function manualBtns(j) {
  if (!j.manual) return "";
  const one = j.level === "movie" || j.level === "episode";
  const mark = !one ? "" : j.manual.watched_at
    ? '<button type="button" class="btn on" id="maunw" title="Takes the day away from your Diary and Stats"><span class="tk">✓</span><span class="sep"> · </span>Mark unwatched</button>'
    : '<button type="button" class="btn" id="mawatch" aria-haspopup="dialog" aria-expanded="false" title="Watched at the cinema or anywhere else">Mark watched</button>';
  const more = j.manual.top ? '<span class="rsplit nymore"><button type="button" class="btn caret" aria-haspopup="menu" aria-label="More">⋯</button><span class="rmenu" role="menu" id="mamenu" hidden>' + refreshItem() + '<button type="button" class="nyit" role="menuitem" id="maremove">Remove from my library<small>Your reviews stay in My reviews</small></button></span></span>' : "";
  return mark + more;
}
function wireManual() {
  if (!T) return;
  const box = $("mawd"), key = T.key;
  if (box) datePicker(box, maToday(), v => maWatch(key, v), { icon: true, float: true, clear: T.manual ? null : { label: "Remove this day", run: () => maWatch(key, "") } });
  if (!T.manual) return;
  const un = $("maunw"), w = $("mawatch"), rm = $("maremove");
  if (un) un.onclick = () => maWatch(key, "");
  if (w) w.onclick = e => { e.stopPropagation(); nyWatchOpen(w, v => maWatch(key, v)); };   // notyet.js
  if (rm) rm.onclick = async () => {
    if (!await ask("Remove it from your library? Your reviews stay in My reviews.", "Remove", true)) return;
    const anime = T.anime, level = T.level, still = pageStill();
    const res = await api("/api/manual/remove", { key });
    if (!res.ok) { toast(res.msg || "Could not remove it", true); return; }
    toast("Removed from your library");
    refreshQueueCount();
    libCache = { cat: null, items: [] };
    if (still()) go("library/" + (anime ? "anime" : level === "movie" ? "movie" : "show"));
  };
  if (!T.manual.ready) setTimeout(() => { if (T && T.manual && !T.manual.ready && location.hash.includes(encodeURIComponent(T.key))) route(); }, 4000);   // the seasons are on their way
}
/* 0.9.1: a scan has just ended and this page is of a title added by hand: when its file arrived the page becomes the
   library's one by itself, with every button; not while something is being written */
async function maArrived() {
  if (!T || !T.manual || !/^#\/title\/m\d/.test(location.hash)) return;
  const key = T.key;
  for (const wait of [0, 5000]) {   // the titles move just after the scan says it is done
    if (wait) await new Promise(r => setTimeout(r, wait));
    if (!T || T.key !== key) return;
    const j = await api("/api/item?key=" + encodeURIComponent(key));
    if (!T || T.key !== key) return;
    if (!j.found || j.key === key) continue;
    if (titleBusy()) { toast("It is on your server now: open the page again when you finish writing"); return; }
    toast("It is on your server now");
    libCache = { cat: null, items: [] };
    route();
    return;
  }
}
async function maWatch(key, at) {
  const still = pageStill(), r = await api("/api/manual/watch", { key, watched: at });
  if (!r.ok) { toast(r.msg || "Could not save", true); return; }
  toast(at ? "Watched on " + fmtDate(at + "T12:00:00") : T && T.manual ? "Marked as not watched" : "Day removed");
  refreshQueueCount();
  libCache = { cat: null, items: [] };
  if (still()) route();
}
/* the seasons of a show added by hand, and the episodes of a season: a Watched switch on each row */
const maKidSwitch = k => `<span class="maksw ${k.watched || (k.eps_total && k.eps_seen >= k.eps_total) ? "on" : ""}" data-mk="${esc(k.key)}" role="switch" tabindex="0" aria-checked="${k.watched ? "true" : "false"}" title="Watched"><i></i></span>`;
document.addEventListener("click", e => {
  const s = e.target.closest("[data-mk]"); if (!s) return;
  e.stopPropagation();
  maWatch(s.dataset.mk, s.classList.contains("on") ? "" : maToday());
}, true);
