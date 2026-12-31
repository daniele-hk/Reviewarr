/* ======================================================================
   WORDS THAT ARE NOT SAVED YET (0.9.9): a draft of a review or a quick note the server could not take (no connection, an
   update under way) stays in the memory of the open page and is sent again by itself until it is taken, also from another
   page. Meanwhile the editor says so, and closing the tab asks first. Nothing is written on the device, and signing out
   forgets it, like everything else of the page.
   Uses app.js / review.js helpers at call time (api, T, E, ME, toast, rvKeepDraft...), so it loads before them.
   ====================================================================== */
const UNSENT = new Map();   // key -> { path, data (or send), name, sent (what to do once it is saved), refused, d + ref + target for a draft }
let unsentT = 0, unsentWait = 0, unsentRun = null;
const draftKey = (ref, t) => "draft|" + ref + "|" + (t ? rvDraftKey(t) : "");   // reviewstack.js
const noteKey = (ref, id) => "note|" + ref + "|" + (id == null ? "" : id);

/* somebody signed out, or somebody else signed in: nothing is sent in another name */
function forgetWords() { UNSENT.clear(); cmKept.clear(); asKept = null; }   // comments.js, assistant.js
function unsentWhat(x, first) {   // first: at the start of a sentence
  const s = x.what || "what you wrote about " + x.name;
  return first ? s[0].toUpperCase() + s.slice(1) : s;
}
function keepUnsent(key, x) {
  UNSENT.set(key, x);
  if (!x.refused) unsentSoon();
}
/* a newer text, a saved review or a draft thrown away takes its place: the one on its way is waited for, never sent after it */
async function dropUnsent(key) {
  UNSENT.delete(key);
  if (unsentRun) await unsentRun;
}
function unsentSoon() {
  clearTimeout(unsentT);
  unsentWait = Math.min(30, unsentWait ? unsentWait * 2 : 4);   // 4 seconds, then 8, 16, 30
  unsentT = setTimeout(unsentTry, unsentWait * 1000);
}
function unsentTry() {
  clearTimeout(unsentT);
  if (!unsentRun) unsentRun = unsentSend().finally(() => { unsentRun = null; });
  return unsentRun;
}
async function unsentSend() {
  for (const [key, x] of [...UNSENT]) {
    if (!ME.user || x.refused || UNSENT.get(key) !== x) continue;
    const r = await (x.send ? x.send() : api(x.path, x.data));
    if (UNSENT.get(key) !== x) continue;   // replaced or thrown away meanwhile
    if (r.ok) { UNSENT.delete(key); unsentWait = 0; if (x.sent) x.sent(r); if (!x.quiet) toast("Saved: " + unsentWhat(x)); }
    else if (r.away) { unsentSoon(); break; }
    else { x.refused = r.msg || "refused"; if (r.need === "newer" && E && T && key === draftKey(T.ref, E.target)) E.clash = r.draft; toast(unsentWhat(x, true) + " was not saved: " + x.refused, true); }
  }
  unsentShow();
}
/* the line under the text of the review */
function unsentShow() {
  const s = $("e-saved"), x = s && T && E && UNSENT.get(draftKey(T.ref, E.target));
  if (!s) return;
  if (!x && s.classList.contains("off")) s.textContent = "● Draft saved automatically · " + new Date().toLocaleTimeString();
  s.classList.toggle("off", !!x);
  if (x && E.clash) { s.innerHTML = '● Not saved: there is a newer draft. <button type="button" class="linkbtn" id="op-choose">Choose which one to keep</button>'; return; }
  if (x) s.textContent = x.refused ? "● Not saved: " + x.refused : "● Not saved yet, trying again…";
}
/* a title opened again before its words were saved: they are in the editor, as a draft */
function unsentInto(title) {
  UNSENT.forEach(x => { if (x.d && x.ref === title.ref) rvKeepDraft(title, x.target, x.d); });
}
/* another page is opened: said once, so nobody closes the tab */
function unsentTell(key) {
  const x = UNSENT.get(key);
  if (x) toast(x.refused ? unsentWhat(x, true) + " was not saved: " + x.refused : unsentWhat(x, true) + " is not saved yet: keep Reviewarr open, it tries again by itself", true);
}
window.addEventListener("online", () => { if (UNSENT.size) { unsentWait = 0; unsentTry(); } });
window.addEventListener("beforeunload", e => { if (cmKept.size || asKept != null || [...UNSENT.values()].some(x => !x.quiet)) { e.preventDefault(); e.returnValue = ""; } });
/* the tab is left or closed in the second before a draft goes out by itself */
document.addEventListener("visibilitychange", () => { if (!document.hidden) return; if (E && E.fresh) saveDraft(true); if (prefsFresh) sendPrefs(true); });
