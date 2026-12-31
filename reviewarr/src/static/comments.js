/* ======================================================================
   COMMENTS UNDER A SHARED REVIEW (0.9.7, mockups v127 and v129): on its own page (#/review/<id>), under the text. Whoever
   can read the review reads them and answers; a covered review shows them once its text is opened. An answer goes under the
   comment it answers, as a tree: a click on a line or on − folds that branch, Fold all every one. Who wrote a comment can
   change it, mark it as a spoiler (covered for the others; a click uncovers it, another covers it again) and delete it; an admin can delete
   any. Their number is on the card of the review and beside "Shared here". Server side in comments.py. Uses app.js and
   sharedreviews.js helpers at call time.
   ====================================================================== */
const CM_MAX = 1000, CM_DEEP = 3;   // after four levels the answers go on straight down, with the name they answer
/* 0.9.9: a comment written and not sent yet stays in the memory of the page: another page can be opened, it is here on the way back */
const cmKept = new Map();   // where it goes -> { text, sp, told }
window.addEventListener("hashchange", () => {
  const x = [...cmKept.values()].filter(k => !k.told);
  if (x.length) toast("Your comment is not sent yet: it stays under that review while Reviewarr is open");
  x.forEach(k => { k.told = true; });
});
let CM = null;   // the page open now: { url, items, form: { edit | reply: id }, flip: spoilers turned over by a click, shut: folded ones }
const cmCount = n => ico("say") + " " + esc(n ? plural(n, "comment") : "Comment");
const cmBoxHTML = () => '<section class="cm-box" id="cmbox"></section>';
/* one form for a new comment (kind "new": a single line until it is used), an answer ("reply") and a change ("edit") */
const CM_SAY = { new: ["Write a comment…", "Comment"], reply: ["Write a reply…", "Reply"], edit: ["Change your comment", "Save"] };
const cmForm = (kind, text, spoiler) => `<div class="cm-form${esc(kind === "new" ? "" : " on")}${esc(spoiler ? " sp" : "")}"><div class="cm-tx"><textarea rows="1" maxlength="${esc(CM_MAX)}" placeholder="${esc(CM_SAY[kind][0])}" aria-label="${esc(CM_SAY[kind][0])}">${esc(text)}</textarea>
  <button type="button" class="cm-pill" data-csp aria-pressed="${esc(String(!!spoiler))}" title="The others see it covered until they choose to read it">${ico("eye")} Spoiler</button></div>
  <div class="cm-go"><small class="cm-say">The others see it covered</small><span class="msg"></span><small class="muted"></small>${
  kind === "new" ? "" : '<button type="button" class="linkbtn cm-x" data-cx>Cancel</button>'}<button type="button" class="btn-p" data-cgo>${esc(CM_SAY[kind][1])}</button></div></div>`;
/* a spoiler: covered for the others, open for who wrote it, until a click on it or on its badge turns it over */
/* 0.9.8: the server sends the words of the others' spoilers only when one is uncovered (cmWords); kept as long as they are the same */
const cmKey = c => c.id + "|" + c.edited;
const cmSaid = c => c.body == null ? CM.words.get(cmKey(c)) : c.body;
const cmHid = c => c.spoiler && (cmSaid(c) == null || !c.mine !== CM.flip.has(c.id));
const cmText = c => !c.spoiler ? `<p>${esc(c.body)}</p>` : cmHid(c) ? `<p class="cm-cov cm-sp" data-cshow="${esc(c.id)}" title="Click to read it">${ico("eye")} Contains spoilers</p>`
  : `<p class="cm-sp" data-cshow="${esc(c.id)}" title="Click to cover it again">${esc(cmSaid(c))}</p>`;
async function cmWords(id) {   // false: they could not be read
  const page0 = CM, c = CM.items.find(x => x.id === id);
  if (!c || !c.spoiler || cmSaid(c) != null) return true;
  const r = await api(CM.url + "/" + encodeURIComponent(id) + "/words");
  if (CM !== page0) return false;
  if (!r.ok) { toast(r.msg || "Could not read it", true); return false; }
  CM.flip.delete(id); CM.words.set(cmKey(c), r.body);   // the click that follows turns it over
  return true;
}

/* the tree: every comment with the ones that answer it; an answer to something that is not there stands on its own */
function cmTree(items) {
  const by = new Map(items.map(c => [c.id, Object.assign({}, c, { kids: [] })])), top = [];
  by.forEach(c => { const up = c.parent && c.parent < c.id ? by.get(c.parent) : null; (up ? up.kids : top).push(c); });
  return top;
}
const cmUnder = c => c.kids.reduce((n, k) => n + (k.gone ? 0 : 1) + cmUnder(k), 0);
function cmRow(c, deep, to) {
  const inside = c.kids.length && deep < CM_DEEP, shut = inside && CM.shut.has(c.id), n = inside ? cmUnder(c) : 0;
  const acts = `<div class="cm-acts"><button type="button" class="linkbtn" data-crep="${esc(c.id)}">Reply</button>${c.mine ? `<button type="button" class="linkbtn" data-cedit="${esc(c.id)}">Edit</button>` : ""}${c.can_delete ? `<button type="button" class="linkbtn" data-cdel="${esc(c.id)}">Delete</button>` : ""}</div>`;
  const words = c.gone ? "" : CM.form.edit === c.id ? cmForm("edit", c.body, c.spoiler) : cmText(c) + acts + (CM.form.reply === c.id ? cmForm("reply", "", false) : "");
  const row = `<div class="cm${esc(shut ? " shut" : "")}" data-cid="${esc(c.id)}"><div class="cm-rail">${c.gone ? '<i class="sh-av cm-none"></i>' : shFace(c)}${inside ? `<button type="button" class="cm-line" data-cfold="${esc(c.id)}" tabindex="-1" aria-hidden="true"></button>` : ""}</div><div class="cm-in">
    <div class="cm-w"><div class="cm-by">${c.gone ? '<span class="cm-cov">Comment deleted</span>' : `<b>${esc(c.name)}</b>${c.author ? '<span class="cm-au">author</span>' : ""}${c.spoiler ? `<button type="button" class="cm-au sp" data-cshow="${esc(c.id)}" aria-expanded="${esc(String(!cmHid(c)))}" title="${esc(cmHid(c) ? "Click to read it" : "Click to cover it again")}">spoiler</button>` : ""}${to ? `<small>${esc("to " + to)}</small>` : ""}<small>${esc(ago(c.at) + (c.edited ? " · edited" : ""))}</small>`}${
    inside ? `<button type="button" class="linkbtn cm-fold" data-cfold="${esc(c.id)}" aria-expanded="${esc(String(!shut))}" title="${esc(shut ? "Open" : "Fold")}">${esc(shut ? "＋ " + (n === 1 ? "1 reply" : n + " replies") : "−")}</button>` : ""}</div>${
    shut ? "" : words}</div>${inside && !shut ? c.kids.map(k => cmRow(k, deep + 1)).join("") : ""}</div></div>`;
  return row + (c.kids.length && !inside ? c.kids.map(k => cmRow(k, deep, c.gone ? "" : c.name)).join("") : "");
}

function cmDraw() {
  const was = $("cmlist").querySelector(".cm-form"), mine = JSON.stringify(CM.form);
  const kept = was && was.dataset.of === mine && [was.querySelector("textarea").value, was.classList.contains("sp")];
  const top = cmTree(CM.items), branches = top.filter(c => c.kids.length), n = CM.items.filter(c => !c.gone).length;
  $("cmn").textContent = n; $("cmn").hidden = !n;
  $("cmall").hidden = !branches.length; $("cmall").textContent = branches.length && branches.every(c => CM.shut.has(c.id)) ? "Open all" : "Fold all";
  $("cmlist").innerHTML = top.length ? top.map(c => cmRow(c, 0)).join("") : '<p class="small muted">No comments yet.</p>';
  const f = $("cmlist").querySelector(".cm-form"); if (!f) return;
  f.dataset.of = mine;
  if (kept) { f.querySelector("textarea").value = kept[0]; cmMark(f, kept[1]); }   // the list was drawn again: what is being written stays
  const id = CM.form.edit || CM.form.reply;
  cmWire(f, CM.form.edit ? CM.url + "/" + encodeURIComponent(id) : CM.url, CM.form.reply ? { parent: id } : {}, () => { CM.form = {}; });
}
function cmMark(form, on) { form.classList.toggle("sp", on); form.querySelector("[data-csp]").setAttribute("aria-pressed", String(on)); }
function cmSize(form) {   // the box grows with the words; the count shows only near the end
  const text = form.querySelector("textarea"), left = CM_MAX - text.value.length;
  text.style.height = "auto"; text.style.height = Math.min(320, text.scrollHeight + 2) + "px";
  form.querySelector(".cm-go .muted").textContent = left <= 150 ? left + " left" : "";
}
/* the page glides until all of `el` is in view (mid: in the middle), clear of the bars; the wheel or a finger stops it */
function cmGlide(el, mid) {
  const y0 = window.scrollY;
  el.scrollIntoView({ block: mid ? "center" : "nearest" });   // where the page has to be (the margins are in app.css)...
  const y1 = window.scrollY;
  if (y1 === y0 || matchMedia("(prefers-reduced-motion:reduce)").matches) return;
  window.scrollTo(0, y0);                                       // ...and back, before anything is painted
  let from = 0, free = false;
  const hand = () => { free = true; }, off = () => ["wheel", "touchmove"].forEach(t => window.removeEventListener(t, hand));
  ["wheel", "touchmove"].forEach(t => window.addEventListener(t, hand, { passive: true, once: true }));
  const step = now => {
    from = from || now;
    const t = Math.min(1, (now - from) / 350);
    if (free || !el.isConnected) { off(); return; }
    window.scrollTo(0, y0 + (y1 - y0) * (1 - Math.cos(Math.PI * t)) / 2);
    if (t < 1) requestAnimationFrame(step); else off();
  };
  requestAnimationFrame(step);
}
/* a form that sends to `url`; done() once the server has taken it, before the list is drawn again */
function cmWire(form, url, more, done) {
  const page0 = CM, text = form.querySelector("textarea"), send = form.querySelector("[data-cgo]"), msg = form.querySelector(".msg");
  const slot = url + "|" + (more.parent || ""), kept = cmKept.get(slot), first = text.value;
  if (kept) { text.value = kept.text; cmMark(form, kept.sp); form.classList.add("on"); }
  const keep = () => { if (text.value.trim() && text.value !== first) cmKept.set(slot, { text: text.value, sp: form.classList.contains("sp") }); else cmKept.delete(slot); };
  form._forget = () => cmKept.delete(slot);
  const say = m => { msg.textContent = m; form.classList.toggle("miss", !!m); };
  text.oninput = () => {
    const was = text.offsetHeight; cmSize(form);
    if (text.offsetHeight > was) form.scrollIntoView({ block: "nearest" });   // one more line: the button under it stays in view
    if (text.value.trim()) say("");
    keep();
  };
  cmSize(form);
  form.querySelector("[data-csp]").onclick = () => { cmMark(form, !form.classList.contains("sp")); keep(); text.focus(); };
  send.onclick = async () => {
    if (!text.value.trim()) { say("Write something first."); text.focus(); return; }
    send.disabled = true;
    const r = await api(url, Object.assign({ text: text.value, spoiler: form.classList.contains("sp") }, more));
    if (r.ok) cmKept.delete(slot);
    if (CM !== page0 || !$("cmlist")) return;
    send.disabled = false;
    if (!r.ok) { say(r.msg || "Could not send it"); return; }   // the words stay in the box
    done();
    CM.items = r.items; cmDraw();
  };
}
/* the line of a new comment: it opens when it is used, and closes again when it is left empty or the comment is sent */
function cmNewClose(force) {
  const f = $("cmnew") && $("cmnew").querySelector(".cm-form"), t = f && f.querySelector("textarea");
  if (!f || !f.classList.contains("on") || (!force && t.value.trim())) return;
  if (force) t.value = "";
  t.blur(); cmMark(f, false); f.classList.remove("on", "miss"); f.querySelector(".msg").textContent = ""; cmSize(f);
}
document.addEventListener("pointerdown", e => { if (!e.target.closest("#cmnew")) cmNewClose(false); });

/* the comments of the review open on this page (the box is there already) */
async function cmStart(sid, cid, opened) {   // opened: the review was covered, and has been uncovered here
  const box = $("cmbox"); if (!box) return;
  const url = "/api/shared/" + encodeURIComponent(sid) + "/comments", r = await api(url + (opened ? "?open=1" : ""));
  if (!box.isConnected) return;
  if (!r.ok) { box.innerHTML = `<p class="small muted">${esc(r.msg || "The comments could not be loaded.")}</p>`; return; }
  CM = { url, items: r.items, form: {}, flip: new Set(), shut: new Set(), words: new Map() };
  const me = HAS_AVATAR ? `<i class="sh-av"><img src="/api/avatar/${esc(encodeURIComponent(ME.user))}" alt=""></i>` : shFace({ name: ME.user });
  box.innerHTML = `<div class="h2">Comments <span class="pill" id="cmn"></span><button type="button" class="linkbtn cm-all" id="cmall"></button></div><div class="cm-new" id="cmnew">${me}${cmForm("new", "", false)}</div><div id="cmlist"></div>`;
  const open = [...cmKept.keys()].find(k => k.startsWith(url + "/") || (k.startsWith(url + "|") && k !== url + "|"));   // an answer or a change being written
  if (open) { const id = Number(open.startsWith(url + "|") ? open.slice(url.length + 1) : open.slice(url.length + 1, -1)); if (CM.items.some(c => c.id === id && !c.gone)) CM.form = open.startsWith(url + "|") ? { reply: id } : { edit: id }; }
  cmDraw();
  const f = $("cmnew").querySelector(".cm-form");
  cmWire(f, url, {}, () => cmNewClose(true));
  f.addEventListener("focusin", () => { if (f.classList.contains("on")) return; f.classList.add("on"); cmSize(f); cmGlide(f); });
  f.addEventListener("focusout", e => { if (e.relatedTarget && !f.contains(e.relatedTarget)) cmNewClose(false); });
  $("cmall").onclick = () => {
    const tops = cmTree(CM.items).filter(c => c.kids.length), fold = !tops.every(c => CM.shut.has(c.id));
    if (fold) tops.forEach(c => CM.shut.add(c.id)); else CM.shut.clear();
    cmDraw();
  };
  if (cid) {   // from a notice: on its comment, tinted for a moment
    const c = $("cmlist").querySelector(`[data-cid="${CSS.escape(cid)}"] > .cm-in > .cm-w`);
    box.classList.add("cm-room");   // the last one can come to the middle too
    if (c) { c.classList.add("cm-here"); c.scrollIntoView({ block: "center" }); } else box.scrollIntoView();
  }
  // words of an open spoiler can be selected: only a plain click covers it, not a selection, its end or a double click
  let had = false, wait = 0;
  $("cmlist").onmousedown = () => { had = !!String(getSelection()); };
  $("cmlist").onclick = async e => {
    clearTimeout(wait);
    const b = e.target.closest("[data-cedit],[data-crep],[data-cdel],[data-cshow],[data-cfold],[data-cx]"); if (!b) return;
    const d = b.dataset, id = Number(d.cedit || d.crep || d.cdel || d.cshow || d.cfold);
    if (d.cdel) {
      const has = CM.items.some(x => x.parent === id);
      if (!await ask(has ? "Delete this comment? It cannot be brought back. The answers under it stay." : "Delete this comment? It cannot be brought back.", "Delete", true)) return;
      const r2 = await api(url + "/" + encodeURIComponent(id) + "/delete", {});
      if (!box.isConnected) return;
      if (!r2.ok) { toast(r2.msg || "Could not delete it", true); return; }
      CM.items = r2.items; cmDraw(); return;
    }
    if (d.cshow) {
      const turn = () => { if (!CM.flip.delete(id)) CM.flip.add(id); cmDraw(); };
      if (!await cmWords(id) || !box.isConnected) return;
      if (b.tagName === "BUTTON") { turn(); const n = $("cmlist").querySelector(`button[data-cshow="${CSS.escape(String(id))}"]`); if (n) n.focus({ preventScroll: true }); }
      else if (b.classList.contains("cm-cov")) turn();
      else if (!had && e.detail < 2 && !String(getSelection())) wait = setTimeout(() => { if (b.isConnected && !String(getSelection())) turn(); }, 160);
      return;
    }
    if (d.cfold) { if (!CM.shut.delete(id)) CM.shut.add(id); }
    else { if ("cx" in d) { const w = b.closest(".cm-form"); if (w && w._forget) w._forget(); } CM.form = d.cedit ? { edit: id } : d.crep ? { reply: id } : {}; }
    cmDraw();
    if (d.cedit || d.crep) { const t = $("cmlist").querySelector("textarea"); t.focus({ preventScroll: true }); t.setSelectionRange(t.value.length, t.value.length); cmGlide(t.closest(".cm-form")); }
  };
}
