/* ======================================================================
   Reviewarr: the bell in the top bar (notifications panel), moved out of app.js in 0.6.8.
   Loaded before app.js; uses its globals ($, api, esc, safeHref, ago) only when called.
   ====================================================================== */
"use strict";
/* the bell in the top bar */
let noticeTimer = null;
const NKIND = { episode: "New episode", cinema: "Cinema", digital: "Digital", review: "Review", season: "Season", seasonrev: "Season", digest: "Weekly", update: "Update", recap: "Your year", comment: "Comment" };
async function pollNotices() {
  clearTimeout(noticeTimer);
  if (!ME.user) return;
  const r = await api("/api/notices?count=1");
  if (r && r.unread !== undefined) ["bellN", "bellNM"].forEach(id => { const n = $(id); if (!n) return; n.hidden = !r.unread; n.textContent = r.unread > 99 ? "99+" : r.unread; });
  noticeTimer = setTimeout(pollNotices, 60000);
}
function closeBell() { const p = $("npanel"); if (p) p.hidden = true; }
async function openBell(btn) {
  const p = $("npanel");
  if (!p.hidden) { closeBell(); return; }
  const b = btn.rvRect();
  p.style.top = (b.bottom + 8) + "px"; p.style.right = Math.max(8, Math.min(zW() - b.right - 6, zW() - Math.min(380, zW() - 16) - 8)) + "px";   // never past the left edge: the panel is min(380px, screen - 16px) wide
  p.hidden = false;
  $("ntabs").innerHTML = ""; $("nlist").innerHTML = '<div class="small muted" style="padding:14px">Loading…</div>';
  const r = await api("/api/notices");
  if (!r.items) { $("nlist").innerHTML = `<div class="nempty">${esc(r.msg || "The notifications could not be read.")}</div>`; $("nread").disabled = true; return; }
  nbItems = r.items; nbTab = "new";   // 0.8.16: it always opens on New, even with nothing new
  bellDraw();
}
/* 0.8.16: two tabs, New (the unread ones) and Read (the last 40 read); a notice opened or ticked goes to Read */
let nbItems = [], nbTab = "new";
function bellDraw() {
  const fresh = nbItems.filter(n => !n.read), old = nbItems.filter(n => n.read), list = nbTab === "new" ? fresh : old;
  $("ntabs").innerHTML = `<button type="button" role="tab" class="ntab${esc(nbTab === "new" ? " on" : "")}" data-ntab="new" aria-selected="${esc(String(nbTab === "new"))}">New${fresh.length ? `<span class="ntn">${esc(fresh.length > 99 ? "99+" : String(fresh.length))}</span>` : ""}</button>
    <button type="button" role="tab" class="ntab${esc(nbTab === "read" ? " on" : "")}" data-ntab="read" aria-selected="${esc(String(nbTab === "read"))}">Read</button>`;
  $("nread").disabled = !fresh.length;
  // 0.6.8: an unread notice has its own tick, to mark it as read without opening it
  $("nlist").innerHTML = list.length ? list.map(n => `<div class="nrow"><a class="nitem ${esc(n.read ? "" : "new")}" href="${esc(safeHref(n.kind === "digest" && n.link === "#/calendar" ? "#/calendar/week" : n.link || "#/home"))}" ${esc(/^https:/.test(n.link || "") ? "target=_blank rel=noopener" : "")} data-n="${esc(n.id)}">
      <span class="nk ${esc(n.kind)}">${esc(NKIND[n.kind] || n.kind)}</span><b>${esc(n.title)}</b><small>${esc(n.body)}</small><i>${esc(ago(n.at))}</i></a>${n.read ? "" :
      `<button type="button" class="ntick" data-n="${esc(n.id)}" title="Mark as read" aria-label="Mark as read">✓</button>`}${n.kind === "seasonrev" && !n.read ? seasonAsk(n) : ""}</div>`).join("")
    : !nbItems.length ? `<div class="nempty">Nothing yet.<br><span class="small muted">Follow movies and shows with the bell to hear when they come out.</span></div>`
    : nbTab === "new" ? `<div class="nempty"><b>All caught up</b><br><span class="small muted">Nothing new.</span> <button type="button" class="nlink" data-ntab="read">See what you read ›</button></div>`
    : `<div class="nempty">Nothing read yet.</div>`;
}
function bellRead(id) {   // the notice moves to Read, here and on the server
  const moved = nbItems.filter(n => !n.read && (id == null || n.id === id));
  moved.forEach(n => { n.read = 1; });
  return took("/api/notices/read", id == null ? {} : { id }, "Could not mark it as read").then(ok => {
    if (!ok) { moved.forEach(n => { n.read = 0; }); if (!$("npanel").hidden) bellDraw(); }   // back in New: it is still there
    pollNotices();
  });
}
/* 0.6.9 season finished, review already written: Update opens the editor, Keep as it is is remembered for that season */
function seasonAsk(n) {
  return `<div class="nask"><a class="btn btn-p btn-s" href="${esc(safeHref(n.link || "#/home"))}" data-upd="${esc(n.id)}">Update</a><button type="button" class="btn-s" data-keep="${esc(n.id)}">Keep as it is</button></div>`;
}
document.addEventListener("click", e => {
  const kp = e.target.closest("[data-keep]");
  if (kp) {
    e.preventDefault(); kp.disabled = true;
    took("/api/notices/keep", { id: Number(kp.dataset.keep) }).then(ok => { if (ok) { kp.closest(".nrow").remove(); toast("Kept as it is: you will not be asked again for this season"); } else kp.disabled = false; pollNotices(); });
    return;
  }
  const up = e.target.closest("[data-upd]");
  if (up) { bellRead(Number(up.dataset.upd)); closeBell(); return; }
  const tb = e.target.closest("[data-ntab]");
  if (tb) { nbTab = tb.dataset.ntab; bellDraw(); return; }
  const bb = e.target.closest("#bellBtn,#bellBtnM");
  if (bb) { openBell(bb); return; }
  const tk = e.target.closest(".ntick");
  if (tk) {
    e.preventDefault();
    const row = tk.closest(".nrow"); row.classList.add("going"); tk.disabled = true;   // it slides out of New, into Read
    bellRead(Number(tk.dataset.n));
    setTimeout(() => { if (!$("npanel").hidden) bellDraw(); }, 320);
    return;
  }
  const it = e.target.closest(".nitem");
  if (it) {
    bellRead(Number(it.dataset.n)); closeBell();
    const to = it.getAttribute("href");
    if (to.startsWith("#/review/")) { delete scrollMem[to.slice(2)]; if (location.hash === to) { e.preventDefault(); go(to.slice(2)); } }   // on its comment every time, also from that very page
    return;
  }
  if (e.target.closest("#nread")) { bellRead(null); bellDraw(); return; }
  if (e.target.closest(".nfoot")) { closeBell(); return; }
  if (!e.target.closest("#npanel")) closeBell();
});

