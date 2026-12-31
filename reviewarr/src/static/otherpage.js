/* ======================================================================
   THE SAME REVIEW ON TWO PAGES (0.9.9): a title left open on the computer while its review, or its draft, is written on the
   phone. The page says which version it was opened with (seen); when the server has newer words, nothing is replaced: the
   user reads the other text and chooses which one stays. Words this page showed or sent itself are not "another version".
   Uses app.js / review.js / reviewstack.js helpers at call time (T, E, modal, rvDraft, rvAfter...), so it loads before them.
   ====================================================================== */
const opWords = x => JSON.stringify([x && x.title, x && x.body, x && x.notes].map(s => String(s || "").trim()));
/* the editor was filled: what it started from (app.js resetEditorFromSource) */
function opStart() {
  const t = E.target, d = rvDraft(t), x = t && t.mode === "again" ? null : t ? rvList().find(r => r.id === t.id) : T.review;
  E.seenDraft = d ? (d.seen != null ? d.seen : d.updated || "") : "";   // d.seen: words kept while the server did not answer (unsaved.js)
  E.seenReview = x ? x.updated || "" : "";
  E.wasRating = x ? x.rating : null;
  E.known = new Set([opWords(null), opWords(x), opWords(d)].concat((d && d.known) || []));
  E.clash = null;
}
/* the server has another version: true when its words are known here, so it is only a matter of sending ours again */
function opAgain(e, data, other) {
  if (!other || !e.known.has(opWords(other))) return false;
  data.seen = other.updated || "";
  return true;
}
/* sends a draft; r.need === "newer" is left only for words this page never had */
async function opDraft(e, data, keep) {
  e.known.add(opWords(data));
  data.seen = e.seenDraft;
  let r = await api("/api/drafts", data, { keep });
  if (r.need === "newer" && opAgain(e, data, r.draft)) r = await api("/api/drafts", data, { keep });
  if (r.ok) e.seenDraft = r.at;
  return r;
}
async function opReview(e, data) {
  if (!data.again) data.seen = e.seenReview;
  let r = await api("/api/reviews", data);
  if (r.need === "newer" && opAgain(e, data, r.newer)) {
    if (data.rating === e.wasRating) data.rating = r.newer.rating;   // only the rating changed meanwhile, and not here
    r = await api("/api/reviews", data);
  }
  e.known.add(opWords(data));
  return r;
}
/* the window: the other text, and which one stays. "here", "other", or nothing when it is closed */
function opAsk(x, what) {
  return new Promise(resolve => {
    modal(`<h3>${esc("There is a newer " + what)}</h3><p class="small muted">${esc("It was saved on another page or device" + (x.updated ? ", " + fmtWhen(x.updated) : "") + ". Which one do you want to keep?")}</p>
      <div class="opold">${x.rating != null ? `<b class="${esc("score " + mrc(x.rating))}">${esc(fmtN(x.rating))}</b>` : ""}${x.title ? `<strong>${esc(x.title)}</strong>` : ""}<p>${esc(x.body || x.notes || "")}</p></div>
      <div class="row opbtns"><button type="button" class="btn-g" id="op-back">Back</button><span class="sp"></span><button type="button" class="btn-g" id="op-here">Keep what is on this page</button><button type="button" class="btn-p" id="op-other">Use the newer one</button></div>`);
    modalCancel = () => resolve("");
    const end = v => { modalCancel = null; closeModal(); resolve(v); };
    $("op-back").onclick = () => closeModal();
    $("op-here").onclick = () => end("here");
    $("op-other").onclick = () => end("other");
  });
}
/* a newer draft: true when the editor can go on */
async function opDraftAsk() {
  const e = E, t = T, x = e.clash;
  if (!x) return true;
  const v = await opAsk(x, "draft");
  if (!v || E !== e || T !== t) return false;
  const slot = draftKey(t.ref, e.target);
  await dropUnsent(slot);   // unsaved.js
  e.clash = null;
  if (v === "here") { e.seenDraft = x.updated || ""; e.dirty = true; unsentShow(); await saveDraft(); return !e.clash; }
  e.dirty = e.fresh = false;
  rvKeepDraft(t, e.target, x);
  resetEditorFromSource(); renderTab();
  return false;
}
/* a newer review: ours goes over it, or our words are thrown away and the newer one is shown */
async function opReviewAsk(r) {
  const e = E, t = T, v = await opAsk(r.newer, "review");
  if (!v || E !== e || T !== t) return;
  if (v === "here") { e.seenReview = r.newer.updated || ""; saveReview(null, true); return; }
  e.dirty = e.fresh = false;
  await dropUnsent(draftKey(t.ref, e.target));
  const d = await api("/api/drafts/delete", { ref: t.ref, ...rvSaveArgs() });
  if (!d.ok) { toast(d.msg || "Could not delete the draft", true); return; }
  if (E !== e || T !== t) return;
  rvKeepDraft(t, e.target, null);
  rvAfter(r, r.newer.body);
  resetEditorFromSource(); E.tab = "review"; leaveHook = null; renderTitle();
}
document.addEventListener("click", ev => { if (ev.target.closest("#op-choose")) opDraftAsk(); });
