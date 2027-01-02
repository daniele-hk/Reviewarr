/* ======================================================================
   QUICK NOTE (0.8.2): "✎ Note" at the end of the title page buttons, a box that drops
   down under them and saves as you type (Esc closes), earlier notes with date and time (edit, delete), "Use in
   review". Also the "Your notes" panel of the editor and the pencil of the search results.
   Private: the server reads and writes only the signed-in user's notes. Uses app.js state and helpers at call time
   (T, E, api, esc, ask, toast, renderTab...), so it loads before app.js.
   ====================================================================== */
let QN = { key: null, open: false, id: null, text: "" };   // the note in the box: id null = a new one
let qnOpenNext = null;                                       // a search pencil: open the box once that title is shown
let qnChain = Promise.resolve(), qnTimer = 0, qnDirty = false;

const qnCount = () => (T && T.notes ? T.notes.length : 0);
function qnWhen(iso) {
  const d = new Date(iso); if (isNaN(d)) return "";
  const day = x => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(new Date()) - day(d)) / 864e5);
  const time = d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  return (diff === 0 ? "Today" : diff === 1 ? "Yesterday" : fmtDate(iso)) + " " + time;
}

/* the button, last in the row of the title page (only for titles of the library) */
function qnButton(j) {
  if (!j.in_library || j.external || !j.ref) return "";
  const n = (j.notes || []).length;
  return `<button type="button" class="btn qnb" id="qnbtn" aria-expanded="false" title="Quick notes">${ico("note")} Note${n ? `<span class="cnt">${esc(n)}</span>` : ""}</button>`;
}

function wireQuickNote() {
  const btn = $("qnbtn"); if (!btn) return;
  if (QN.key !== T.key) QN = { key: T.key, open: false, id: null, text: "" };
  const fromSearch = qnOpenNext === T.key;   // the search pencil: open, ready to type
  if (fromSearch) { QN.open = true; qnOpenNext = null; }
  btn.onclick = () => (QN.open ? qnClose() : qnOpen(true));
  if (QN.open) qnOpen(fromSearch);
}
function qnOpen(focus) {
  const box = $("qnbox"); if (!box) return;
  QN.open = true; $("qnbtn").classList.add("on"); $("qnbtn").setAttribute("aria-expanded", "true");
  const was = !box.hidden;
  box.hidden = false;
  box.innerHTML = `<textarea id="qnta" rows="3" maxlength="5000" placeholder="A thought while watching…" aria-label="Quick note">${esc(QN.text)}</textarea>
    <div class="qnbar"><span id="qnst">${esc(qnStatus())}</span><span class="sp"></span><button type="button" class="qnlink" id="qnnew" ${esc(QN.id ? "" : "hidden")}>New note</button><button type="button" class="qnlink acc" id="qnuse">Use in review →</button></div>
    <div class="qnl" id="qnl"></div><div class="qnfoot" id="qnfoot"></div>`;
  qnList(); qnFoot(); qnPlaceBox();
  if (!was) { box.classList.remove("in"); void box.offsetWidth; box.classList.add("in"); }   // a short fade only when it opens
  const ta = $("qnta");
  ta.oninput = () => { QN.text = ta.value; qnDirty = true; $("qnst").textContent = "Saving…"; clearTimeout(qnTimer); qnTimer = setTimeout(qnFlush, 700); };
  box.onkeydown = e => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); qnClose(); $("qnbtn").focus(); } };
  $("qnuse").onclick = qnUse;
  $("qnnew").onclick = async () => { await qnFlush(); QN.id = null; QN.text = ""; qnOpen(true); };
  if (focus) { ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); }
}
/* 0.8.3: the box drops down over the page, under ✎ Note (it lives outside the hero, which clips): nothing moves */
function qnPlaceBox() {
  const box = $("qnbox"), b = $("qnbtn"); if (!box || box.hidden || !b) return;
  const a = box.parentElement.rvRect(), r = b.rvRect();
  const w = Math.min(440, zW() - 24);
  box.style.width = w + "px";
  box.style.top = (r.bottom - a.top + 8) + "px";
  box.style.left = Math.max(12 - a.left, Math.min(r.right - w, zW() - 12 - w) - a.left) + "px";
}
window.addEventListener("resize", () => qnPlaceBox());
/* 0.8.3 Erase all notes of this title, in the box and in the editor's panel; asked again on the same line */
let qnAsk = "";   // "box" or "ed": where the question is shown
const qnEraseHTML = where => !qnCount() ? "" : qnAsk === where
  ? `<span class="qnconf">Erase all ${esc(plural(qnCount(), "note"))} of this title? <button type="button" class="qnlink bad" data-qz="yes">Erase</button><button type="button" class="qnlink" data-qz="no">Cancel</button></span>`
  : '<button type="button" class="qnlink bad" data-qz="ask">Erase all notes</button>';
function qnFoot() {
  const f = $("qnfoot"); if (!f) return;
  f.hidden = !qnCount(); f.innerHTML = qnEraseHTML("box");
  f.onclick = e => qnEraseClick(e, "box");
}
async function qnEraseClick(e, where) {
  const z = e.target.closest("[data-qz]"); if (!z) return;
  if (z.dataset.qz !== "yes") { qnAsk = z.dataset.qz === "ask" ? where : ""; qnRedraw(); return; }
  qnAsk = "";
  await qnFlush();
  const t = T, r = await api("/api/notes/clear", { ref: t.ref });
  if (T !== t) return;   // another title is open now: its notes are its own
  if (!r.ok) { toast(r.msg || "Could not erase the notes", true); qnRedraw(); return; }
  T.notes = []; QN.id = null; QN.text = ""; qnDirty = false;
  toast("Notes erased");
  qnCountUpdate(); qnRedraw();
}
function qnRedraw() {
  if (QN.open && $("qnbox") && !$("qnbox").hidden) {
    if ($("qnta")) $("qnta").value = QN.text;
    if ($("qnst")) $("qnst").textContent = qnStatus();
    if ($("qnnew")) $("qnnew").hidden = QN.id == null;
    qnList(); qnFoot();
  }
  if ($("qnyours")) { $("qnyours").outerHTML = qnEditorHTML(); qnPlace(); }
}
async function qnClose() {
  await qnFlush();
  QN.open = false; qnAsk = qnAsk === "box" ? "" : qnAsk;
  const box = $("qnbox"); if (box) { box.hidden = true; box.innerHTML = ""; }
  const b = $("qnbtn"); if (b) { b.classList.remove("on"); b.setAttribute("aria-expanded", "false"); }
}
function qnStatus() {
  if (QN.id) { const n = (T.notes || []).find(x => x.id === QN.id); return "Note of " + (n ? qnWhen(n.created) : "earlier"); }
  return QN.text.trim() ? "Saved" : "Saves as you type";
}
/* the earlier notes, newest first (the one in the box is left out) */
function qnList() {
  const box = $("qnl"); if (!box) return;
  const rest = (T.notes || []).filter(n => n.id !== QN.id);
  box.hidden = !rest.length;
  box.innerHTML = rest.map(n => `<div class="qni" data-id="${esc(n.id)}"><span class="qd">${esc(qnWhen(n.created))}</span><span class="qt" title="Edit this note">${esc(n.body)}</span>
    <span class="qa"><button type="button" class="qnlink" data-qe="${esc(n.id)}">Edit</button><button type="button" class="qnlink" data-qx="${esc(n.id)}">Delete</button></span></div>`).join("");
  box.onclick = async e => {
    const x = e.target.closest("[data-qx]"), ed = e.target.closest("[data-qe]") || e.target.closest(".qt");
    if (x) {
      if (!await ask("Delete this note? This cannot be undone.", "Delete", true)) return;
      const t = T, r = await api("/api/notes/delete", { id: Number(x.dataset.qx) });
      if (T !== t) return;
      if (!r.ok) { toast(r.msg || "Could not delete the note", true); return; }
      T.notes = T.notes.filter(n => n.id !== Number(x.dataset.qx)); qnCountUpdate(); qnList(); qnFoot();
    } else if (ed) {
      const id = Number(ed.closest("[data-id]").dataset.id), n = T.notes.find(z => z.id === id); if (!n) return;
      await qnFlush(); QN.id = id; QN.text = n.body; qnOpen(true);
    }
  };
}
function qnCountUpdate() {
  const b = $("qnbtn"); if (!b) return;
  const n = qnCount();
  b.innerHTML = ico("note") + " Note" + (n ? `<span class="cnt">${esc(n)}</span>` : "");
}
/* 0.9.9: one note open on two devices. A note that says something this page never had is left as it is, and what is written
   here becomes a note of its own: both are kept. The same when the note was deleted meanwhile. */
const qnKnown = new Set(), qnSay = (id, body) => id + "|" + String(body || "").trim();
async function qnSend(data) {
  let r = await api("/api/notes", data);
  if (r.need === "newer" && qnKnown.has(qnSay(data.id, r.note.body))) { data.seen = r.note.updated; r = await api("/api/notes", data); }
  if (!r.ok && data.id != null && (r.need === "newer" || r.msg === "Note not found") && data.body.trim()) {
    data.id = null;
    const other = r.need === "newer";
    r = await api("/api/notes", data);
    if (r.ok) toast(other ? "This note was changed on another device: both are kept" : "This note was deleted on another device: what you wrote is a new one");
  }
  if (r.ok && r.note) qnKnown.add(qnSay(r.note.id, r.note.body));
  return r;
}
/* saves the box now (one save at a time: a new note is created once, then rewritten) */
function qnFlush() {
  clearTimeout(qnTimer);
  qnChain = qnChain.then(async () => {
    if (!qnDirty || !T || QN.key !== T.key) return;
    qnDirty = false;
    const sent = QN.text;
    if (!sent.trim() && QN.id == null) return;
    const t = T, slot = noteKey(t.ref, QN.id), data = { key: t.key, ref: t.ref, id: QN.id, body: sent }, was = (t.notes || []).find(n => n.id === QN.id), id0 = QN.id;
    if (was) { data.seen = was.updated; qnKnown.add(qnSay(was.id, was.body)); }
    if (id0 != null) qnKnown.add(qnSay(id0, sent));
    await dropUnsent(slot);
    const r = await qnSend(data);
    if (r.away) keepUnsent(slot, { send: () => qnSend(data), name: t.label || t.title || "this title", sent: a => {   // unsaved.js
      if (T !== t) return;
      T.notes = a.notes || [];
      if (QN.key === t.key && QN.text === sent && QN.id === id0) { QN.id = a.note ? a.note.id : null; qnDirty = false; }
      qnCountUpdate(); qnRedraw();
    } });
    if (!r.ok) { qnDirty = true; const s = $("qnst"); if (s) s.textContent = r.away ? "Not saved yet, trying again…" : r.msg || "Not saved"; return; }
    T.notes = r.notes || [];
    QN.id = r.note ? r.note.id : null;
    if (!r.note && !QN.text.trim()) QN.text = "";
    const s = $("qnst"); if (s) s.textContent = r.note ? "Saved" : "Saves as you type";
    qnCountUpdate(); qnList(); qnFoot();
    if ($("qnnew")) $("qnnew").hidden = QN.id == null;   // a note now exists: room for the next one
    if ($("qnyours")) { $("qnyours").outerHTML = qnEditorHTML(); qnPlace(); }
  }).catch(() => { /* the next keystroke tries again */ });
  return qnChain;
}
/* "Use in review": the note goes at the end of the review text, in the editor */
async function qnUse() {
  await qnFlush();
  const t = QN.text.trim();
  if (t) { E.body = (E.body.trim() ? E.body.replace(/\s+$/, "") + "\n\n" : "") + t; E.dirty = true; }
  await qnClose();
  E.tab = "edit"; renderTab();
  if (t) saveDraftSoon();
  const b = $("e-body"); if (b) { b.focus(); b.setSelectionRange(b.value.length, b.value.length); b.scrollIntoView({ block: "center" }); }
}

/* ---------- editor: "Your notes", a narrow panel on the left of the editor (in the page when there is no room) ----------
   It grows with the notes: a few are shown whole (a very long one is cut), many are all cut short; More opens one. */
const qnOpenNotes = new Set();
function qnEditorHTML() {
  const ns = (T && T.notes) || [];
  if (!ns.length) return '<div id="qnyours" hidden></div>';
  const cut = ns.length <= 3 ? 600 : 140;
  const one = n => {
    const t = n.body.trim(), long = Array.from(t).length > cut, open = qnOpenNotes.has(n.id);
    const shown = long && !open ? Array.from(t).slice(0, cut).join("").replace(/\s+\S*$/, "") + "…" : t;
    return `<div class="qni2"><div class="qd">${esc(qnWhen(n.created))}</div><div class="qt">${esc(shown)}${long ? ` <button type="button" class="qnlink" data-qm="${esc(n.id)}">${esc(open ? "Less" : "More")}</button>` : ""}</div>
      <button type="button" class="qnlink acc" data-qi="${esc(n.id)}">Insert in your review</button></div>`;
  };
  return `<div class="qnyours" id="qnyours"><div class="qnyh">Your notes <span class="cnt">${esc(ns.length)}</span></div>
    ${ns.length > 1 ? '<button type="button" class="qnlink acc qnall" data-qi="all">Insert all in your review</button>' : ""}${ns.map(one).join("")}<div class="qnyfoot">${qnEraseHTML("ed")}</div></div>`;
}
/* on the left when the page leaves room for it (0.8.3: 240 px wide, as tall as its notes), else above Review title */
function qnPlace() {
  const p = $("qnyours"), body = $("tbody"); if (!p || p.hidden || !body) return;
  const area = ($("page") || document.body).rvRect().left;   // the free room left of the page, not of the screen (the menu is there)
  p.classList.toggle("qnside", body.rvRect().left - area >= 256);   // 240 px panel + 12 px gap + a little air
}
window.addEventListener("resize", () => qnPlace());
function qnInsert(text) {
  const ta = $("e-body"); if (!ta || !text) return;
  const at = ta.selectionStart != null && document.activeElement === ta ? ta.selectionStart : ta.value.length;
  const before = ta.value.slice(0, at), after = ta.value.slice(at);
  const piece = (before && !/\n\s*$/.test(before) ? "\n\n" : "") + text + (after && !/^\s*\n/.test(after) ? "\n\n" : "");
  ta.value = before + piece + after; ta.focus(); ta.setSelectionRange((before + piece).length, (before + piece).length);
  ta.dispatchEvent(new Event("input"));
}
function wireQnEditor() {
  qnPlace();
  const box = $("tbody"); if (!box || box.dataset.qnw) return;   // one listener per page (the editor is drawn again often)
  box.dataset.qnw = "1";
  box.addEventListener("click", e => {
    if (e.target.closest("#qnyours [data-qz]")) { qnEraseClick(e, "ed"); return; }
    const m = e.target.closest("[data-qm]");
    if (m) { const id = Number(m.dataset.qm); if (qnOpenNotes.has(id)) qnOpenNotes.delete(id); else qnOpenNotes.add(id); $("qnyours").outerHTML = qnEditorHTML(); qnPlace(); return; }
    const b = e.target.closest("[data-qi]"); if (!b) return;
    const ns = T.notes || [];
    if (b.dataset.qi === "all") { qnInsert(ns.slice().reverse().map(n => n.body.trim()).join("\n\n")); return; }   // oldest first, as written
    const n = ns.find(x => x.id === Number(b.dataset.qi)); if (n) qnInsert(n.body.trim());
  });
}
/* the switch of the AI step: the quick notes go to the assistant only when the user turns it on (never by default) */
function qnAiSwitch() {
  const n = qnCount(); if (!n) return "";
  return `<div style="margin-top:8px"><span class="switch ${esc(E.qnAi ? "on" : "")}" id="qnai" role="switch" aria-checked="${esc(E.qnAi ? "true" : "false")}" tabindex="0"><i></i>Also give the assistant my quick notes (${esc(n)})</span></div>`;
}
function wireQnAi() {
  const s = $("qnai"); if (!s) return;
  const flip = () => { E.qnAi = !E.qnAi; s.classList.toggle("on", E.qnAi); s.setAttribute("aria-checked", E.qnAi ? "true" : "false"); };
  s.onclick = flip; s.onkeydown = e => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); flip(); } };
}

/* ---------- 0.9.1: the impressions typed for the assistant stay as a quick note ----------
   Saved when the prompt is copied, a draft is made or the review is saved. The same note is rewritten while the review is
   being written (which one is remembered on this device until Save), never one the user changed meanwhile. */
const impOn = () => pref("keepImpressions", true) !== false;
const impStore = ref => "rv-imp:" + (ME.user || "") + ":" + ref;
/* signing out: none of these words stay on the device (whoever signed in on it) */
function impForget() {
  try { Object.keys(localStorage).filter(k => k.startsWith("rv-imp:")).forEach(k => localStorage.removeItem(k)); } catch (e) { /* private window */ }
}
function impSwitchHTML() {
  if (!T || T.external) return "";
  return `<div style="margin-top:8px"><span class="switch ${esc(impOn() ? "on" : "")}" id="impkeep" role="switch" aria-checked="${esc(impOn() ? "true" : "false")}" tabindex="0" title="They go to your quick notes when you send the prompt or save the review"><i></i>Keep my impressions as a note</span></div>`;
}
function wireImpSwitch() {
  const s = $("impkeep"); if (!s) return;
  const flip = () => { const on = !impOn(); setPref("keepImpressions", on); s.classList.toggle("on", on); s.setAttribute("aria-checked", String(on)); };
  s.onclick = flip; s.onkeydown = e => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); flip(); } };
}
async function impKeep(done) {
  const t = T;
  if (!t || t.external) return;
  const body = (E.notes || "").slice(0, 5000), words = body.trim(), at = impStore(t.ref);
  let last = null;
  try { last = JSON.parse(localStorage.getItem(at) || "null"); if (done) localStorage.removeItem(at); } catch (e) { /* no storage: a new note each time */ }
  const ns = t.notes || [];
  if (!impOn() || !words || ns.some(n => n.body.trim() === words)) return;
  const mine = last && ns.find(n => n.id === last.id && n.body.trim() === last.text);
  const r = await api("/api/notes", { key: t.key, ref: t.ref, id: mine ? mine.id : null, body });
  if (!r.ok) { toast(r.msg || "Your impressions were not kept as a note", true); return; }
  t.notes = r.notes || ns;
  if (!done && r.note) { try { localStorage.setItem(at, JSON.stringify({ id: r.note.id, text: words })); } catch (e) { /* */ } }
  if (T !== t) return;
  qnCountUpdate();
  if (QN.open) qnList();
  if ($("qnyours")) { $("qnyours").outerHTML = qnEditorHTML(); qnPlace(); }
}

/* search results: the pencil (amber; with the number when the title has notes) opens the title with its notes */
function qnPencil(t) {
  if (!t.key) return "";
  return `<span class="qnpen ${esc(t.notes ? "has" : "")}" data-qnk="${esc(t.key)}" title="${esc(t.notes ? "Add note · " + plural(t.notes, "note") : "Add note")}"><i>✎</i>${esc(t.notes || "")}</span>`;
}
/* To review and My reviews: the notes of a title, unless turned off in Settings › Profile & look */
const qnShowMarks = () => pref("queueNotes", true) !== false;
const qnMark = i => (i.notes && qnShowMarks() ? "✎ " + plural(i.notes, "note") : "");
const qnShort = i => (i.notes && qnShowMarks() ? "✎ " + i.notes : "");
/* My reviews (0.9.9): the same as a small pill; the link around it opens the title, this one with the notes open */
const qnPill = i => (qnShort(i) ? `<span class="qnpill" ${i.key ? `data-qnopen="${esc(i.key)}"` : ""} title="${esc(plural(i.notes, "quick note"))}">${esc(qnShort(i))}</span>` : "");
document.addEventListener("click", e => { const p = e.target.closest("[data-qnopen]"); if (p && !p.closest(".selecting")) qnOpenNext = p.dataset.qnopen; });

/* a click outside the box closes it (as Esc does), saving first */
document.addEventListener("mousedown", e => {
  if (!QN.open || !$("qnbox") || $("qnbox").hidden) return;
  if (e.target.closest("#qnbox, #qnbtn, #modal")) return;
  qnClose();
});
