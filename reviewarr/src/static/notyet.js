/* ======================================================================
   TITLE PAGE › NOT ON THE SERVER YET (0.9.1): the page of a movie or show that is not on the media
   server (Discover, Ctrl+K, Soon in theaters, a title in Radarr / Sonarr without its file) has one row of buttons:
   Request / Add to Radarr (when there is one), ＋ Add to my library, Review on ▾ (a title already in Radarr / Sonarr),
   Trailer, Note, Mark watched, ⋯ (Not interested, and the Blocklist for admins).
   Note, Write and Mark watched make the title the user's own first (the same record as + Add a title, only for them),
   then go on on its own page. Requested / Downloading / In Radarr are a chip in the line under the title.
   Uses dschide.js (dscMineOf), requests.js (rqButtonHTML, wireReq), titlebuttons.js, manual.js (maToday) at call time.
   ====================================================================== */
let NY_NEXT = null;   // what to do once the title's own page opens: { key, act: "note" | "edit" }
const nyIsChip = h => /^<span class="rqst/.test(h || "");
const nyInArr = j => !!(j && j.dsc && j.dsc.req && j.dsc.req.state === "in_arr");

/* the request state as a chip in the line under the title (inside the slot, so that it can change in place) */
function dscChipHTML(j) {
  const h = j.dsc ? rqButtonHTML(j) : "";
  return nyIsChip(h) ? '<span class="rqslot" id="rqslot">' + h + "</span>" : "";
}

function nyMenuHTML(d) {
  const hide = `<button type="button" class="nyit" role="menuitem" id="dsc-hide">${esc(d.hidden ? "✓ Not interested" : "Not interested")}<small>${esc(d.hidden ? "Hidden from Discover for you: click to show it again" : "Hidden from Discover, only for you")}</small></button>`;
  const block = d.can_block ? `<button type="button" class="nyit" role="menuitem" id="dsc-block">${d.blocked ? "✓ On the blocklist" : ico("ban") + " Blocklist"}<small>${esc(d.blocked ? "Hidden for every user: click to remove it" : "Hidden from Discover for every user")}</small></button>` : "";
  return refreshItem() + hide + block;   // ratings.js
}

function dscButtonsHTML(j) {
  const d = j.dsc; if (!d) return "";
  const req = rqButtonHTML(j), mine = dscMineOf(j);
  let h = req && !nyIsChip(req) ? '<span class="rqslot" id="rqslot">' + req + "</span>" : "";
  if (mine) h += '<button type="button" class="btn" id="dsc-mine" title="Only in Reviewarr, only for you: nothing is downloaded">＋ Add to my library</button>';
  if (nyInArr(j)) h += reviewSplit(j);   // titlebuttons.js: already yours to review
  const tl = (j.links || []).find(l => trailerOf(l));
  if (tl) h += trailerBtn(tl, j);
  if (mine) h += '<button type="button" class="btn qnb" id="ny-note" title="Quick notes: the title becomes yours, only for you">' + ico("note") + " Note</button>" +
    '<button type="button" class="btn" id="ny-watch" aria-haspopup="dialog" aria-expanded="false" title="Watched at the cinema or anywhere else: the title becomes yours, only for you">✓ Mark watched</button>';
  return h + '<span class="rsplit nymore"><button type="button" class="btn caret" id="ny-more" aria-haspopup="menu" aria-label="More">⋯</button><span class="rmenu" role="menu" id="ny-menu" hidden>' + nyMenuHTML(d) + "</span></span>";
}

/* ＋ Add to my library, or the first gesture: the record of + Add a title, then its page (where the gesture goes on) */
async function nyAdopt(j, watched, act) {
  const t = dscMineOf(j); if (!t) return;
  const still = pageStill(), r = await api("/api/manual/add", { kind: t.kind, tmdb: t.tmdb, watched: watched || "" });
  if (!r.ok) { toast(r.msg || "Not added", true); return; }
  if (typeof libCache !== "undefined") libCache = { cat: null, items: [] };
  toast(watched ? "Watched on " + fmtDate(watched + "T12:00:00") + " · in your Diary" : "In your library, only for you");
  if (!still()) return;   // another page is open now: it stays
  NY_NEXT = act ? { key: r.key, act } : null;
  trailMoved(r.key);   // jumpback.js: the same title at its own address, with the same way back
}

/* called by renderTitle: the gesture that made the title yours goes on, on its own page */
function nyAfterOpen() {
  const n = NY_NEXT; if (!n || !T || T.key !== n.key) return;
  NY_NEXT = null;
  if (n.act === "note") { const b = $("qnbtn"); if (b) b.click(); }
  else if (n.act === "edit") E.tab = "edit";   // renderTitle draws the tab right after
}

/* Mark watched: the day (today first), then the title is yours with that date. 0.9.1: the app's own calendar
   (datepick.js); manual.js opens it too, on the page of a title already yours */
function nyWatchClose() { const p = $("ny-wpop"); if (p) p.remove(); const b = $("ny-watch") || $("mawatch"); if (b) b.setAttribute("aria-expanded", "false"); }
function nyWatchOpen(btn, onPick) {
  if ($("ny-wpop")) { nyWatchClose(); return; }
  const today = maToday(), r = btn.rvRect();
  const p = document.createElement("div");
  p.id = "ny-wpop"; p.className = "nypop"; p.setAttribute("role", "dialog"); p.setAttribute("aria-label", "When did you watch it?");
  p.style.top = (r.bottom + 6) + "px"; p.style.left = Math.max(8, Math.min(r.left, zW() - 300)) + "px";
  p.innerHTML = `<div class="nyph">When did you watch it?</div><span class="dpick" id="ny-dp"><input type="hidden" id="ny-wd" value="${esc(today)}"><button type="button" class="dpbtn"></button></span>
    <div class="small muted">It counts in your Diary and Stats now, and stays there when the file arrives.</div>
    <div><button type="button" class="btn-p" id="ny-wgo">Mark watched</button></div>`;
  document.body.appendChild(p);
  btn.setAttribute("aria-expanded", "true");
  datePicker($("ny-dp"), today, () => {}, { float: true });
  $("ny-wgo").focus();
  $("ny-wgo").onclick = () => {
    const v = $("ny-wd").value;
    if (!/^\d{4}-\d{2}-\d{2}$/.test(v) || v > today) { toast("Pick a day up to today", true); return; }
    nyWatchClose(); onPick(v);
  };
}

function wireNotYet(j) {
  const d = j.dsc; if (!d) return;
  const mine = $("dsc-mine"), note = $("ny-note"), watch = $("ny-watch");
  if (mine) mine.onclick = () => { mine.disabled = true; nyAdopt(j, "", "").finally(() => { if ($("dsc-mine")) mine.disabled = false; }); };
  if (note) note.onclick = () => nyAdopt(j, "", "note");
  if (watch) watch.onclick = e => { e.stopPropagation(); nyWatchOpen(watch, v => nyAdopt(j, v, "")); };
  const menu = $("ny-menu"); if (!menu) return;
  menu.onclick = async e => {
    const b = e.target.closest(".nyit"); if (!b || b.hasAttribute("data-trefresh")) return;
    const block = b.id === "dsc-block";
    const r = await api(block ? "/api/discover/block" : "/api/discover/hide", { key: j.key, on: block ? !d.blocked : !d.hidden });
    if (!r.ok) { toast(r.msg || "Not saved", true); return; }
    if (block) d.blocked = r.blocked; else d.hidden = r.hidden;
    if (typeof dscLast !== "undefined") dscLast = null;   // Discover asks again next time
    menu.innerHTML = nyMenuHTML(d);
    toast(block ? (d.blocked ? "On the blocklist: hidden from Discover for every user" : "Removed from the blocklist")
      : (d.hidden ? "Hidden from Discover. Not interested on the Discover page puts it back." : "Back in Discover"));
  };
}

/* Write (the tab, or Write a review) on a title that is not yours yet: it becomes yours, then the editor opens on its
   page. A title already in Radarr / Sonarr is reviewed where it is, as before. */
document.addEventListener("click", e => {
  if (!T || !T.external || !dscMineOf(T) || nyInArr(T)) return;
  if (!e.target.closest('#goedit, #ttabs [data-t="edit"]')) return;
  e.preventDefault(); e.stopImmediatePropagation();
  nyAdopt(T, "", "edit");
}, true);
document.addEventListener("click", e => { if ($("ny-wpop") && e.target.isConnected && !e.target.closest("#ny-wpop, #ny-watch, #mawatch")) nyWatchClose(); });   // isConnected: the calendar draws itself again under the click
document.addEventListener("keydown", e => { if (e.key === "Escape" && $("ny-wpop")) nyWatchClose(); });
window.addEventListener("scroll", () => { if ($("ny-wpop")) nyWatchClose(); }, { passive: true });
