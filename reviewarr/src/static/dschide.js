/* ======================================================================
   DISCOVER ON TITLE PAGES (0.8.6): on the page of any title outside the library,
   Not interested (each user), ⛔ Blocklist (admins: the title leaves Discover for everyone), ＋ Add to Radarr / Sonarr
   (the Calendar's dialog, addToArr in app.js) and Where to watch (the user's country).
   The two lists (title · year · kind, search, Movies / Shows / Anime, sort, 20 a page): Not interested opens from the
   Discover page and the full lists, and so is the Blocklist for admins (0.8.7; it was Settings › Discover). Data from /api/item (j.dsc) and /api/discover/* (routes_media).
   ====================================================================== */
const DH_KIND_NAMES = { movie: "Movie", show: "Show", anime: "Anime" };

/* 0.9.1: the buttons of these pages (one row, ⋯ for Not interested and the Blocklist) are in notyet.js */
/* 0.8.9: + Add to my library on a TMDB movie or show that is not yours: the same record as + Add a title
   (not watched), then its own page opens with Review / Write */
function dscMineOf(j) {
  const m = /^tmdb:(movie|tv):(\d{1,9})$/.exec(j.key || "");
  return m && ["movie", "show"].includes(j.level) ? { kind: m[1] === "movie" ? "movie" : "show", tmdb: Number(m[2]) } : null;
}
function wireDsc(j) {
  const d = j.dsc; if (!d) return;
  wireNotYet(j);   // notyet.js (0.9.1): ＋ Add to my library, Note, Mark watched, ⋯
  const add = $("dsc-arr");
  if (add) add.onclick = () => addToArr(d.arr.app, { id: d.arr.id || null, term: d.arr.term, title: j.title || j.label, anime: d.arr.anime });
  wireReq(j);   // requests.js
}

/* Where to watch, under the review (the same place as the Cast on library pages) */
async function loadWatch(j) {
  const box = $("dscwatch"); if (!box) return;
  const w = await api("/api/discover/watch?key=" + encodeURIComponent(j.key)).catch(() => null);
  if (!w || !w.ok || !T || T.key !== j.key || !$("dscwatch")) return;
  const where = w.region ? (typeof dscRegion === "function" ? dscRegion(w.region) : w.region) : "";
  // 0.9.1: only the country, no source; the cinema while it is still to come ("soon") and while it is on ("now")
  const head = `<div class="h2" style="margin-top:34px">Where to watch${where ? ` <span class="small muted">in ${esc(where)}</span>` : ""}</div>`;
  const streams = (w.groups || []).length > 0;
  const cinWord = w.cinema_state === "now" ? (streams ? "Still in cinemas" : "In cinemas now") : "In cinemas";
  const cinWhere = w.cinema && w.cinema !== w.region && typeof dscRegion === "function" ? " in " + dscRegion(w.cinema) : "";
  const cinPre = w.cinema_state === "now" ? "since " : "from ";
  const cin = w.cinema_day ? `<span class="dhprov dhcin"><span class="dhtk">${ico("ticket")}</span><span><small>${esc(cinWord + cinWhere)}</small>${esc(cinPre)}${esc(fmtDate(w.cinema_day + "T12:00:00"))}</span></span>` : "";
  if (!w.region) { box.innerHTML = head + (cin ? `<div class="dhwatch">${cin}</div>` : "") + `<div class="small muted">Choose your country in <a class="score" href="#/settings/look/country">Settings › Profile &amp; look</a> to see where it streams.</div>`; return; }
  if (!streams) { box.innerHTML = head + (cin ? `<div class="dhwatch">${cin}</div><div class="small muted">Not on streaming, rent or buy in ${esc(where)} yet.</div>` : `<div class="small muted">Not in cinemas and not on streaming, rent or buy in ${esc(where)} yet.</div>`); return; }
  box.innerHTML = head + `<div class="dhwatch">` + cin + w.groups.map(g => g.items.map(p =>
    `<span class="dhprov" title="${esc(g.label + " · " + p.name)}">${p.logo ? `<img src="${esc(p.logo)}" alt="" loading="lazy">` : ""}<span><small>${esc(g.label)}</small>${esc(p.name)}</span></span>`).join("")).join("") + `</div>`;
}

/* the lists: Not interested (which = "hidden") and the Blocklist (which = "blocklist") */
function dhList(box, which) {
  const st = { q: "", kind: "", sort: "new", page: 1 };
  const isBlock = which === "blocklist";
  box.innerHTML = `<div class="dhbar"><input type="search" class="dhq" placeholder="Search in the list" aria-label="Search in the list">
      <span class="seg dhk">${[["", "All"], ["movie", "Movies"], ["show", "Shows"], ["anime", "Anime"]].map(([k, l]) => `<span data-k="${esc(k)}" class="${esc(k ? "" : "on")}">${esc(l)}</span>`).join("")}</span>
      <select class="dhs" aria-label="Sort"><option value="new">Newest first</option><option value="old">Oldest first</option><option value="title">Title A–Z</option></select></div>
    <div class="dhrows"></div><div class="dhpg"></div>`;
  const rows = box.querySelector(".dhrows"), pg = box.querySelector(".dhpg");
  let seq = 0;
  const load = async () => {
    const n = ++seq;
    const r = await api("/api/discover/" + which + "?" + new URLSearchParams({ q: st.q, kind: st.kind, sort: st.sort, page: st.page }));
    if (n !== seq) return;
    if (!r.ok) { rows.innerHTML = `<div class="small bad">${esc(r.msg || "Not loaded")}</div>`; pg.innerHTML = ""; return; }
    st.page = r.page;
    rows.innerHTML = r.items.length ? r.items.map(x => `<div class="dhrow"><a href="#/title/${esc(encodeURIComponent(x.key))}">${esc(x.title)}</a>
        <span class="small muted">${esc([x.year, DH_KIND_NAMES[x.kind]].filter(Boolean).join(" · "))}</span><span class="sp"></span>
        <button type="button" class="btn-g" data-kind="${esc(x.kind)}" data-id="${esc(x.id)}">${esc(isBlock ? "Remove" : "Show again")}</button></div>`).join("")
      : `<div class="empty small">${esc(st.q || st.kind ? "Nothing matches." : isBlock ? "The blocklist is empty. Add a title with Blocklist on its page." : "Nothing hidden. Not interested on a title's page hides it from Discover.")}</div>`;
    pg.innerHTML = r.total > 20 ? `<button type="button" class="btn-g" data-p="${esc(r.page - 1)}" ${esc(r.page > 1 ? "" : "disabled")}>‹</button>
        <span class="small muted">${esc((r.page - 1) * 20 + 1)}–${esc(Math.min(r.page * 20, r.total))} of ${esc(r.total)}</span>
        <button type="button" class="btn-g" data-p="${esc(r.page + 1)}" ${esc(r.page < r.pages ? "" : "disabled")}>›</button>` : "";
  };
  let t = 0;
  box.querySelector(".dhq").oninput = e => { clearTimeout(t); t = setTimeout(() => { st.q = e.target.value; st.page = 1; load(); }, 250); };
  box.querySelector(".dhk").onclick = e => { const s = e.target.closest("[data-k]"); if (!s) return;
    box.querySelectorAll(".dhk span").forEach(x => x.classList.toggle("on", x === s)); st.kind = s.dataset.k; st.page = 1; load(); };
  box.querySelector(".dhs").onchange = e => { st.sort = e.target.value; st.page = 1; load(); };
  pg.onclick = e => { const b = e.target.closest("[data-p]"); if (b && !b.disabled) { st.page = Number(b.dataset.p); load(); } };
  rows.onclick = async e => {
    const b = e.target.closest("button[data-id]"); if (!b) return;
    b.disabled = true;
    const r = await api("/api/discover/" + (isBlock ? "block" : "hide"), { kind: b.dataset.kind, id: Number(b.dataset.id), on: false });
    if (!r.ok) { b.disabled = false; toast(r.msg || "Not saved", true); return; }
    if (typeof dscLast !== "undefined") dscLast = null;
    load();
  };
  load();
}

/* the two lists open in a window from Discover and from its full lists (0.8.7: the Blocklist left Settings) */
const DH_POPUPS = {
  hidden: ["Not interested", "Hidden from Discover only for you. Show again puts the title back in the rows."],
  blocklist: ["Blocklist", "Titles hidden from Discover for every user (admins). Add one with Blocklist on its page; Remove brings it back."],
};
function dhPopup(which) {
  const [title, note] = DH_POPUPS[which];
  modal(`<h3 style="margin-top:0">${esc(title)}</h3><p class="note">${esc(note)}</p>
    <div id="dhbox"></div><div class="row" style="justify-content:flex-end;margin-top:14px"><button class="btn-g" id="dh-close">Close</button></div>`);
  dhList($("dhbox"), which);
  $("dh-close").onclick = () => { closeModal(); dhRedraw(); };
}
function dhRedraw() {   // what changed in the lists shows on the page you are on
  const p = current.split("/");
  if (p[0] !== "discover") return;
  if (p[1] === "requests") return;
  if (p[2] === "list") viewDiscoverList(p[1], p.slice(3).join("/")); else viewDiscover(p[1]);
}
const dhNotInterested = () => dhPopup("hidden");
const dhBlocklist = () => dhPopup("blocklist");
/* the buttons on the right of a Discover bar, always there (0 included) so that everyone knows where the lists are.
   0.8.7 step 3: Requests · N first (the number: requests waiting for managers, your own on the way for
   the others, kept up to date by setReqWaiting in requests.js); j null (the Request center) = no counts */
function dhButtons(j, idPrefix) {   // 0.8.15: the Media hub has its own place in the menu: no button for it here
  return `<button type="button" class="btn-g" id="${esc(idPrefix)}-ni">Not interested${esc(j ? " · " + (j.hidden_n || 0) : "")}</button>` +
    (isAdmin() ? `<button type="button" class="btn-g" id="${esc(idPrefix)}-bl">${ico("ban")} Blocklist${esc(j ? " · " + (j.blocked_n || 0) : "")}</button>` : "");
}
function dhWireButtons(idPrefix) {
  if ($(idPrefix + "-ni")) $(idPrefix + "-ni").onclick = dhNotInterested;
  if ($(idPrefix + "-bl")) $(idPrefix + "-bl").onclick = dhBlocklist;
}
