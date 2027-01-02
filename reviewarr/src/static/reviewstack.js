/* ======================================================================
   SEVERAL REVIEWS OF ONE TITLE (0.8.19: the A2 fan was tried and dropped
   for the plain stack A1). The title page shows the review in front whole, as before; behind it the edges of the other
   reviews of the title are stacked, each with its date and rating. A click on an edge slides that review out of the deck and puts it in front.
   "Review it again" writes a new review (the one in front moves behind it); Edit and Delete act on the review in
   front. A second review is not a rewatch: the plays say that (the hero's "Watched N times").
   The server (reviewstack.py) keeps the newest review in `reviews` and refuses the same text twice on one title.
   Uses app.js / review.js state and helpers at call time (T, E, api, esc, fmtDate, fmtN, renderRead, renderTab...),
   so it loads before them.
   ====================================================================== */
let RV_AT = 0, RV_T = null, RV_BUSY = false;
const RV_CHEV = d => '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="' + d + '" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const RV_CHEV_L = RV_CHEV("M15 5l-7 7 7 7"), RV_CHEV_R = RV_CHEV("M9 5l7 7-7 7");   // fixed markup, no data

function rvList() { return (T && T.reviews) || []; }
function rvAt() {
  if (RV_T !== T) { RV_T = T; RV_AT = 0; }   // another title page: the newest in front
  return Math.min(RV_AT, Math.max(0, rvList().length - 1));
}
/* the review in front: the current one as the page knows it (posted sites included), else an earlier one */
function rvShown() {
  const l = rvList(), x = l[rvAt()];
  return !x || x.id === 0 ? (T && T.review) : x;   // no title opened yet: the Diary has a menu of the same kind (Year in review)
}
/* 0.9.9: which review the page is about: its id (0 the newest), or "again" for a new one being written. Posted on and Review on… act on it */
function rvOf() {
  if (E && E.tab === "edit") return !E.target ? 0 : E.target.mode === "again" ? "again" : E.target.id;
  return (rvList()[rvAt()] || {}).id || 0;
}
/* the marks of one saved review as the server has them now */
function rvSetPosted(t, id, posted) {
  const x = (t.reviews || []).find(r => r.id === id);
  if (x) x.posted = posted;
  if (!id && t.review) t.review.posted = posted;
}
function rvCountText() { return ""; }   // the arrows say "2 of 3" (below)
/* the review card wrapped in the fan, with up to three edges behind it (n1, n2, n3: the room above it) */
function rvWrap(cardHTML) {
  const l = rvList();
  if (l.length < 2) return cardHTML;
  const at = rvAt();
  const edges = l.map((x, i) => [x, i]).filter(([, i]) => i !== at).slice(0, 3).map(([x, i], n) =>
    `<button type="button" class="rvedge e${esc(n)}" data-rvi="${esc(i)}" title="${esc("Bring this review to the front")}"><span>${esc(fmtDate(x.created) + (x.rating != null ? " · " + fmtN(x.rating) + "/10" : ""))}</span><i>${esc(x.title || "")}</i></button>`).join("");
  // 0.8.19: arrows to step through them, big enough for a finger (a phone's edges are too thin to tap)
  // drawn chevrons, centred in their buttons (the ‹ › characters sat off-centre)
  const nav = `<div class="rvnav"><button type="button" data-rvgo="${esc(at - 1)}" ${esc(at ? "" : "disabled")} aria-label="${esc("Newer review")}" title="${esc("Newer review")}">${RV_CHEV_L}</button>`
    + `<span>${esc((at + 1) + " of " + l.length)}</span><button type="button" data-rvgo="${esc(at + 1)}" ${esc(at < l.length - 1 ? "" : "disabled")} aria-label="${esc("Older review")}" title="${esc("Older review")}">${RV_CHEV_R}</button></div>`;
  return `<div class="rvfan ${esc("n" + Math.min(3, l.length - 1))}">${edges}<div class="rvfront">${nav}${cardHTML}</div></div>`;
}
/* the swap, in two short steps that only move and fade (no jump): the card in front sinks and fades while the edge
   clicked lifts; then the new one comes down into place, its height easing from the old one to its own */
function rvWire(box) {
  box.querySelectorAll("[data-rvi],[data-rvgo]").forEach(b => b.onclick = async () => {
    if (RV_BUSY) return;
    const to = Number(b.dataset.rvi != null ? b.dataset.rvi : b.dataset.rvgo), front = box.querySelector(".rvfront");
    if (!(to >= 0 && to < rvList().length)) return;
    const calm = !front || !front.animate || matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (calm) { RV_AT = to; renderRead(); return; }
    RV_BUSY = true;
    const h0 = front.offsetHeight;
    const lift = b.dataset.rvi != null ? b : box.querySelector(".rvedge");   // an arrow: the nearest edge lifts
    if (lift) lift.animate([{ transform: "translateY(0)" }, { transform: "translateY(-16px)" }], { duration: 170, easing: "ease-out", fill: "forwards" });
    front.animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: "translateY(12px) scale(.985)" }],
      { duration: 170, easing: "ease-in", fill: "forwards" });
    await new Promise(r => setTimeout(r, 170));   // a timer, not .finished: a page in the background may never finish it
    RV_AT = to;
    renderRead();
    const nf = box.querySelector(".rvfront");
    if (!nf) { RV_BUSY = false; return; }
    const h1 = nf.offsetHeight;
    nf.style.overflow = "hidden";
    const a = nf.animate([{ opacity: 0, transform: "translateY(-18px) scale(.985)", height: h0 + "px" },
      { opacity: 1, transform: "none", height: h1 + "px" }], { duration: 280, easing: "cubic-bezier(.2,.8,.2,1)" });
    box.querySelectorAll(".rvedge").forEach(e => e.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 240, easing: "ease-out" }));
    RV_BUSY = false;
    setTimeout(() => { nf.style.overflow = ""; if (a.playState === "running") a.cancel(); }, 420);   // never left half-shown
    a.onfinish = () => { nf.style.overflow = ""; };
  });
}

/* ---------- the editor's target: the review in front, an earlier one, or a new one ---------- */
/* 0.9.6: the draft of what is in the editor: the review in front has the title's (T.draft), a second or an earlier one its own */
const rvDraftKey = t => t.mode === "again" ? "again" : String(t.id);
function rvDraft(t = E.target) { return (t ? (T.more_drafts || {})[rvDraftKey(t)] : T.draft) || null; }
function rvKeepDraft(title, t, d) {
  if (!t) { title.draft = d; return; }
  title.more_drafts = title.more_drafts || {};
  if (d) title.more_drafts[rvDraftKey(t)] = d; else delete title.more_drafts[rvDraftKey(t)];
}
function rvEdit(again) {
  if (E.dirty) saveDraft();   // what was being written on another review of this title
  const x = rvList()[rvAt()];
  E.target = again ? { mode: "again" } : x && x.id ? { mode: "older", id: x.id } : null;
  resetEditorFromSource();
  E.tab = "edit";
  renderTab();
}
/* the Edit tab (0.9.6 the only Edit): an earlier review in front opens that one, unless it is already being written */
function rvEditTab() {
  const x = rvList()[rvAt()];
  if (x && x.id && !(E.dirty && E.target && E.target.id === x.id)) { rvEdit(false); return; }
  E.tab = "edit"; renderTab();
}
/* fills the editor for an earlier review or a new one; false: the review in front as before (its draft included) */
function rvEditInto(e) {
  const t = e.target;
  if (!t) return false;
  const x = t.mode === "older" ? rvList().find(r => r.id === t.id) : null;
  if (t.mode === "older" && !x) { e.target = null; return false; }
  e.rating = x ? x.rating : null; e.title = x ? x.title : ""; e.body = x ? x.body : ""; e.notes = "";
  e.written = x ? (x.created || "").slice(0, 10) : isoDay(new Date());
  const d = rvDraft(t);
  if (d) { e.rating = d.rating; e.title = d.title || ""; e.body = d.body || ""; e.notes = d.notes || ""; if (x && d.written) e.written = d.written; }   // a new review is dated the day it is saved
  e.posted = ((x && x.posted) || []).slice(); e.dirty = false;
  shInto(e, d, x);   // sharedreviews.js
  return true;
}
function rvEditorNote() {
  const t = E.target, l = rvList();
  if (!t) return l.length > 1 ? "Editing the newest of your " + l.length + " reviews of this title." : "";
  if (t.mode === "again") return "A new review of this title: the one you wrote " + fmtDate((T.review || {}).created) + " stays, behind it.";
  const x = l.find(r => r.id === t.id);
  return "Editing your review of " + fmtDate(x ? x.created : "") + ".";
}
function rvSaveArgs() {
  const t = E.target;
  return !t ? {} : t.mode === "again" ? { again: true } : { older: t.id };
}
/* after a save or a delete: the reviews as the server has them, the one just written in front */
function rvAfter(r, body) {
  T.review = r.review || null;
  T.reviews = r.stack || [];
  T.more_drafts = r.more_drafts || {};
  if ("draft" in r) T.draft = r.draft;   // after a delete: an earlier review in front brings its draft
  const i = body != null ? T.reviews.findIndex(x => x.body === body) : -1;
  RV_AT = i >= 0 ? i : 0;
  E.target = null;
  refreshQueueCount();   // app.js
}
/* the server refused the same text twice: say which review has it, and offer to open it */
function rvSame(r, msgBox) {
  const i = rvList().findIndex(x => x.id === r.same.id);
  msgBox.innerHTML = `${esc(r.msg)} ${i >= 0 ? `<button type="button" class="linkbtn" id="rv-open">${esc("Open that review")}</button>` : ""}`;
  if ($("rv-open")) $("rv-open").onclick = () => { RV_AT = i; E.target = null; resetEditorFromSource(); E.tab = "review"; renderTitle(); };
}
async function rvDelete() {
  const t = E.target, e = E, page0 = T, still = pageStill();
  const only = T.review && !T.review.told;   // a rating alone
  const x = t && t.mode === "older" ? rvList().find(v => v.id === t.id) : T.review;   // the review on the page: the server refuses when it is another by now
  await dropUnsent(draftKey(T.ref, t));   // unsaved.js
  const r = await api("/api/reviews/delete", Object.assign({ ref: T.ref, seen: (x || {}).updated || "" }, t && t.mode === "older" ? { older: t.id } : {}));
  if (!r.ok) { toast(r.msg || "Could not delete", true); return; }
  if (!still() || T !== page0 || E !== e) { toast("Review deleted"); return; }   // another page is open
  rvAfter(r, null);
  resetEditorFromSource();
  toast(r.left ? "Review deleted · " + plural(r.left, "review") + " left" : only ? "Rating removed" : "Review deleted");
  E.tab = T.review ? "review" : "edit";
  renderTitle();
}

/* My reviews keeps one row per title (B1): the newest review stands for it, with how many there are */
const rvMany = r => r.count > 1 ? " · " + r.count + " reviews" : "";
