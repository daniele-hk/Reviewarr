/* ======================================================================
   COMMENTS UNDER A SHARED REVIEW (0.9.7, mockup v127): on its own page (#/review/<id>), under the text. Whoever can read
   the review reads them and answers; a covered review shows them once its text is opened. Delete: who wrote the comment,
   the author of the review, an admin. Their number is on the card of the review and beside "Shared here". Server side in
   comments.py. Uses app.js and sharedreviews.js helpers at call time.
   ====================================================================== */
const CM_MAX = 1000;
const cmCount = n => ico("say") + " " + esc(n ? plural(n, "comment") : "Comment");
const cmBoxHTML = () => '<section class="cm-box" id="cmbox"></section>';
const cmRow = c => `<div class="cm">${shFace(c)}<div class="cm-in"><div class="cm-by"><b>${esc(c.name)}</b>${c.author ? '<span class="cm-au">author</span>' : ""}<small>${esc(ago(c.at))}</small>${
  c.can_delete ? `<button type="button" class="linkbtn cm-del" data-cdel="${esc(c.id)}">Delete</button>` : ""}</div><p>${esc(c.body)}</p></div></div>`;

function cmDraw(items) {
  $("cmn").textContent = items.length; $("cmn").hidden = !items.length;
  $("cmlist").innerHTML = items.length ? items.map(cmRow).join("") : '<p class="small muted">No comments yet.</p>';
}
/* the comments of the review open on this page (the box is there already) */
async function cmStart(sid) {
  const box = $("cmbox"); if (!box) return;
  const url = "/api/shared/" + encodeURIComponent(sid) + "/comments", r = await api(url);
  if (!box.isConnected) return;
  if (!r.ok) { box.innerHTML = `<p class="small muted">${esc(r.msg || "The comments could not be loaded.")}</p>`; return; }
  box.innerHTML = `<div class="h2">Comments <span class="pill" id="cmn"></span></div><div id="cmlist"></div>
    <div class="cm cm-new"><div class="cm-in"><textarea id="cmtext" rows="2" maxlength="${esc(CM_MAX)}" placeholder="Write a comment…" aria-label="Write a comment"></textarea>
      <div class="row cm-go"><span class="msg" id="cmmsg"></span><small class="muted" id="cmleft"></small><button type="button" class="btn-p" id="cmsend">Comment</button></div></div></div>`;
  cmDraw(r.items);
  const text = $("cmtext"), send = $("cmsend");
  const size = () => {   // the box grows with the words; the count shows only near the end
    text.style.height = "auto"; text.style.height = Math.min(320, text.scrollHeight + 2) + "px";
    const left = CM_MAX - text.value.length;
    $("cmleft").textContent = left <= 150 ? left + " left" : "";
    if (text.value.trim()) { text.classList.remove("ed-miss"); $("cmmsg").textContent = ""; }
  };
  text.oninput = size;
  send.onclick = async () => {
    if (!text.value.trim()) { text.classList.add("ed-miss"); $("cmmsg").textContent = "Write something first."; text.focus(); return; }
    send.disabled = true;
    const a = await api(url, { text: text.value });
    if (!box.isConnected) return;
    send.disabled = false;
    if (!a.ok) { $("cmmsg").textContent = a.msg || "Could not send it"; return; }   // the words stay in the box
    text.value = ""; size(); cmDraw(a.items);
  };
  $("cmlist").onclick = async e => {
    const b = e.target.closest("[data-cdel]"); if (!b) return;
    if (!await ask("Delete this comment? It cannot be brought back.", "Delete", true)) return;
    const d = await api(url + "/" + encodeURIComponent(b.dataset.cdel) + "/delete", {});
    if (!box.isConnected) return;
    if (!d.ok) { toast(d.msg || "Could not delete it", true); return; }
    cmDraw(d.items);
  };
}
