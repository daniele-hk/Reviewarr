/* ======================================================================
   COMMENTS UNDER A SHARED REVIEW (0.9.7, mockup v127): on its own page (#/review/<id>), under the text. Whoever can read
   the review reads them and answers; a covered review shows them once its text is opened. Who wrote a comment can change
   it, mark it as a spoiler (the others see it covered until they press Read it) and delete it; an admin can delete any.
   Their number is on the card of the review and beside "Shared here". Server side in comments.py. Uses app.js and
   sharedreviews.js helpers at call time.
   ====================================================================== */
const CM_MAX = 1000;
let CM = null;   // the page open now: { url, items, edit: id being changed, open: covered ones the reader opened }
const cmCount = n => ico("say") + " " + esc(n ? plural(n, "comment") : "Comment");
const cmBoxHTML = () => '<section class="cm-box" id="cmbox"></section>';
/* the same form writes a comment and changes one */
const cmForm = (text, spoiler, change) => `<div class="cm-form"><textarea rows="2" maxlength="${esc(CM_MAX)}" placeholder="Write a comment…" aria-label="${esc(change ? "Change your comment" : "Write a comment")}">${esc(text)}</textarea>
  <div class="row cm-go"><label class="cm-sp"><input type="checkbox" ${esc(spoiler ? "checked" : "")}> Contains spoilers</label><span class="msg"></span><small class="muted"></small>${
  change ? '<button type="button" class="btn-g" data-cx>Cancel</button>' : ""}<button type="button" class="btn-p" data-cgo>${esc(change ? "Save" : "Comment")}</button></div></div>`;
const cmText = c => c.spoiler && !c.mine && !CM.open.has(c.id)
  ? `<p class="cm-cov">${ico("eye")} Contains spoilers.<button type="button" class="linkbtn" data-cshow="${esc(c.id)}">Read it</button></p>` : `<p>${esc(c.body)}</p>`;
const cmRow = c => `<div class="cm" data-cid="${esc(c.id)}">${shFace(c)}<div class="cm-in"><div class="cm-by"><b>${esc(c.name)}</b>${c.author ? '<span class="cm-au">author</span>' : ""}${c.spoiler ? '<span class="cm-au">spoiler</span>' : ""}<small>${esc(ago(c.at) + (c.edited ? " · edited" : ""))}</small>${
  CM.edit === c.id ? "" : `<span class="cm-acts">${c.mine ? `<button type="button" class="linkbtn" data-cedit="${esc(c.id)}">Edit</button>` : ""}${c.can_delete ? `<button type="button" class="linkbtn" data-cdel="${esc(c.id)}">Delete</button>` : ""}</span>`}</div>${
  CM.edit === c.id ? cmForm(c.body, c.spoiler, true) : cmText(c)}</div></div>`;

function cmDraw() {
  const was = $("cmlist").querySelector(".cm-form"), kept = was && [was.closest("[data-cid]").dataset.cid, was.querySelector("textarea").value, was.querySelector("input").checked];
  $("cmn").textContent = CM.items.length; $("cmn").hidden = !CM.items.length;
  $("cmlist").innerHTML = CM.items.length ? CM.items.map(cmRow).join("") : '<p class="small muted">No comments yet.</p>';
  const f = $("cmlist").querySelector(".cm-form"); if (!f) return;
  if (kept && kept[0] === String(CM.edit)) { f.querySelector("textarea").value = kept[1]; f.querySelector("input").checked = kept[2]; }   // the list was drawn again: the change being written stays
  cmWire(f, CM.url + "/" + encodeURIComponent(CM.edit), () => { CM.edit = 0; });
}
/* a form that sends to `url`; done() once the server has taken it, before the list is drawn again */
function cmWire(form, url, done) {
  const page0 = CM, text = form.querySelector("textarea"), mark = form.querySelector("input"), send = form.querySelector("[data-cgo]"), msg = form.querySelector(".msg"), count = form.querySelector("small");
  const size = () => {   // the box grows with the words; the count shows only near the end
    text.style.height = "auto"; text.style.height = Math.min(320, text.scrollHeight + 2) + "px";
    const left = CM_MAX - text.value.length;
    count.textContent = left <= 150 ? left + " left" : "";
    if (text.value.trim()) { text.classList.remove("ed-miss"); msg.textContent = ""; }
  };
  text.oninput = size; size();
  send.onclick = async () => {
    if (!text.value.trim()) { text.classList.add("ed-miss"); msg.textContent = "Write something first."; text.focus(); return; }
    send.disabled = true;
    const r = await api(url, { text: text.value, spoiler: mark.checked });
    if (CM !== page0 || !$("cmlist")) return;
    send.disabled = false;
    if (!r.ok) { msg.textContent = r.msg || "Could not send it"; return; }   // the words stay in the box
    done(form); size();
    CM.items = r.items; cmDraw();
  };
}
/* the comments of the review open on this page (the box is there already) */
async function cmStart(sid) {
  const box = $("cmbox"); if (!box) return;
  const url = "/api/shared/" + encodeURIComponent(sid) + "/comments", r = await api(url);
  if (!box.isConnected) return;
  if (!r.ok) { box.innerHTML = `<p class="small muted">${esc(r.msg || "The comments could not be loaded.")}</p>`; return; }
  CM = { url, items: r.items, edit: 0, open: new Set() };
  box.innerHTML = `<div class="h2">Comments <span class="pill" id="cmn"></span></div><div id="cmlist"></div><div class="cm" id="cmnew"><div class="cm-in">${cmForm("", false, false)}</div></div>`;
  cmDraw();
  cmWire($("cmnew").querySelector(".cm-form"), url, f => { f.querySelector("textarea").value = ""; f.querySelector("input").checked = false; });
  $("cmlist").onclick = async e => {
    const b = e.target.closest("[data-cedit],[data-cdel],[data-cshow],[data-cx]"); if (!b) return;
    if (b.dataset.cshow) { CM.open.add(Number(b.dataset.cshow)); cmDraw(); return; }
    if (b.hasAttribute("data-cx")) { CM.edit = 0; cmDraw(); return; }
    if (b.dataset.cedit) { CM.edit = Number(b.dataset.cedit); cmDraw(); const t = $("cmlist").querySelector("textarea"); t.focus(); t.setSelectionRange(t.value.length, t.value.length); return; }
    if (!await ask("Delete this comment? It cannot be brought back.", "Delete", true)) return;
    const d = await api(url + "/" + encodeURIComponent(b.dataset.cdel) + "/delete", {});
    if (!box.isConnected) return;
    if (!d.ok) { toast(d.msg || "Could not delete it", true); return; }
    CM.items = d.items; cmDraw();
  };
}
