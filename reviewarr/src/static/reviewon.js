/* ======================================================================
   REVIEW ON… ASKS "POSTED?" (0.8.3). A click on a Review on entry (the button or
   the ▾ menu, Review on Plex included) copies the review's title and text to the clipboard and opens the site;
   back in the app, a small box under Review on asks "Posted on <site>?" and Yes marks Posted on in one click.
   Never asked when that site is already marked (saved, or only in the editor), nor for the plain IMDb / Plex /
   Jellyfin buttons (they carry no data-rv). What is remembered: the title, the site and the time of the click, in
   this tab only (sessionStorage), for 30 minutes; nothing reaches the server before Yes.
   Uses app.js / review.js state and helpers at call time (T, E, api, esc, toast, renderTab), so it loads before app.js.
   ====================================================================== */
const RV_KEY = "rvPending", RV_TTL = 30 * 60 * 1000;

function rvPending() {
  try {
    const p = JSON.parse(sessionStorage.getItem(RV_KEY) || "null");
    if (p && typeof p.key === "string" && typeof p.site === "string" && Date.now() - Number(p.at) < RV_TTL) return p;
  } catch (e) { /* a damaged entry: forgotten */ }
  sessionStorage.removeItem(RV_KEY);
  return null;
}
const rvForget = () => sessionStorage.removeItem(RV_KEY);
const rvSave = p => { try { sessionStorage.setItem(RV_KEY, JSON.stringify(p)); } catch (e) { /* private mode: no question */ } };

/* 0.9.9: what is on the page: the editor while writing (or when there are no words yet), else the review in front (reviewstack.js), not always the newest */
const rvWriting = () => !!E && (E.tab === "edit" || !(T.review && rvShown() && (rvShown().title || rvShown().body)));
/* the sites marked for it */
const rvMarked = () => (rvWriting() ? E : rvShown() || {}).posted || [];

/* the text copied: "Title", an empty line, the review (the editor's while writing, else the one in front) */
function rvText() {
  const src = (rvWriting() && (E.title || "").trim() + (E.body || "").trim() ? E : rvShown()) || {};
  return [(src.title || "").trim(), (src.body || "").trim()].filter(Boolean).join("\n\n");
}

/* the "posted" tags in the Review on ▾ menu, kept in step with the marks */
function rvTags() {
  const on = rvMarked();
  document.querySelectorAll(".rmenu a[data-rv]").forEach(a => {
    const t = a.querySelector(".pm2"), want = on.includes(a.dataset.rv);
    if (want && !t) a.insertAdjacentHTML("beforeend", '<span class="pm2">posted</span>');
    else if (!want && t) t.remove();
  });
}

document.addEventListener("click", e => {
  const a = e.target.closest("a[data-rv]"); if (!a || !T) return;
  // the link opens the site by itself (target _blank); the copy runs inside this click, as the clipboard asks
  const txt = rvText(), name = a.dataset.rvn || "the site";
  if (txt) copy(txt, "Title and review");   // app.js: the clipboard, or the old way on a plain http address
  const m = a.closest(".rmenu"); if (m) m.hidden = true;
  if (rvMarked().includes(a.dataset.rv)) { rvForget(); return; }   // already marked: nothing to ask
  rvSave({ key: T.key, site: a.dataset.rv, name, of: rvOf(), n: rvList().length, at: Date.now(), left: false });
  rvHide();
});

/* the user went to the site: from now on, coming back asks */
function rvLeft() { const p = rvPending(); if (p && !p.left) { p.left = true; rvSave(p); } }
document.addEventListener("visibilitychange", () => { if (document.hidden) rvLeft(); else rvMaybeAsk(); });
window.addEventListener("blur", rvLeft);
window.addEventListener("focus", () => rvMaybeAsk());
window.addEventListener("resize", () => rvPlace());

function rvHide() { const b = $("rvask"); if (b) { b.hidden = true; b.innerHTML = ""; } }
/* under the Review on button, over the page (the box lives outside the hero, which clips) */
function rvPlace() {
  const box = $("rvask"), btn = document.querySelector(".hero a.btn[data-rv]"); if (!box || box.hidden || !btn) return;
  const a = box.parentElement.rvRect(), r = btn.rvRect();
  box.style.top = (r.bottom - a.top + 8) + "px";
  box.style.left = Math.max(12 - a.left, r.left - a.left) + "px";
}
/* the review the question is about: the one that was copied, whatever is in front now. A new one: in the editor, or the newest once
   it is saved; null while it is only a draft that is not open (asked when it is) */
const rvAsked = p => p.of !== "again" ? p.of || 0 : rvOf() === "again" ? "again" : rvList().length > p.n ? 0 : null;
function rvMarksOf(p) {
  const of = rvAsked(p);
  if (of === "again" || !T.review || of === rvOf()) return rvMarked();
  return ((rvList().find(x => x.id === of) || (of ? {} : T.review)).posted) || [];
}
/* called on the way back to the app and each time a title page is drawn */
function rvMaybeAsk() {
  const p = rvPending(), box = $("rvask");
  if (!p || !p.left || !box || !T || T.key !== p.key) return;
  if (rvAsked(p) === null) { rvHide(); return; }
  if (rvMarksOf(p).includes(p.site)) { rvForget(); rvHide(); return; }
  if (!box.hidden) return;
  box.hidden = false;
  box.innerHTML = `<span>Posted on ${esc(p.name)}?</span><button type="button" class="rvy" data-rva="yes">Yes</button><button type="button" class="qnlink" data-rva="no">Not yet</button><button type="button" class="qnlink rvx" data-rva="no" aria-label="Close">×</button>`;
  box.classList.remove("in"); void box.offsetWidth; box.classList.add("in");
  rvPlace();
  box.onclick = ev => { const b = ev.target.closest("[data-rva]"); if (b) rvAnswer(b.dataset.rva === "yes", p); };
}
async function rvAnswer(yes, p) {
  rvForget(); rvHide();
  if (!yes || !T || T.key !== p.key || rvAsked(p) === null) return;
  const posted = rvMarksOf(p).filter(x => x !== p.site).concat(p.site), of = rvAsked(p), here = of === rvOf();
  if (T.review && of !== "again") {   // a saved review keeps it at once (its text and "edited" date stay)
    const t = T, r = await api("/api/reviews/posted", { ref: t.ref, posted, ...(of ? { older: of } : {}) });
    if (!r.ok) { toast(r.msg || "Could not save", true); return; }
    rvSetPosted(t, of, r.posted);
    if (T !== t) { toast("Marked as posted on " + p.name); return; }   // another title is open now: its editor is not touched
    if (E && (E.target ? E.target.id : 0) === of) E.posted = r.posted.slice();
    toast("Marked as posted on " + p.name);
  } else {          // a draft: marked in the editor, saved with the review
    E.posted = posted;
    toast("Marked in the editor: saved with your review");
  }
  rvTags();
  const pill = document.querySelector(`#e-posted [data-site="${CSS.escape(p.site)}"]`);
  if (pill && here) { pill.classList.add("on"); pill.setAttribute("aria-pressed", "true"); }
  if (E && E.tab === "review") renderTab();   // the marks on the review
}
