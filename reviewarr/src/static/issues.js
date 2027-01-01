/* ======================================================================
   ⋯ on the page of a library title (issueButton): Refresh ratings and info (0.9.7, ratings.js) and the reports.
   0.8.8 ISSUE REPORTS (Discovery part 3): ⋯ › "Report a problem" on the page of a library title (users with
   "Report issues"; admins always) opens a small window: what is wrong (video, audio, subtitles, missing episodes,
   other) and a few words. Discover › Requests › Issues: your reports; admins and users who manage requests see the
   open and fixed ones of everybody, mark them fixed (with a reply) or open again. Notices both ways.
   Uses app.js helpers at call time (api, esc, toast, modal, closeModal, ago, $, STATE, T), so it loads before app.js.
   ====================================================================== */
const IS_WHAT = [["video", "Video"], ["audio", "Audio"], ["subtitles", "Subtitles"], ["missing", "Missing episodes"], ["other", "Other"]];
let isScope = null;   // managers start on Open, the others on their own

function issueButton(j) {
  if (!j || j.dsc || j.manual || !j.in_library) return "";
  return '<span class="rsplit nymore"><button type="button" class="btn caret" aria-haspopup="menu" aria-label="More" title="More">⋯</button><span class="rmenu" role="menu" hidden>' + refreshItem() +
    (STATE.may_issue ? '<button type="button" class="nyit" role="menuitem" id="isbtn" title="Tell the admins something is wrong with this title">' + ico("flag") + " Report a problem</button>" : "") + "</span></span>";
}

function wireIssue() {
  const b = $("isbtn"); if (!b || !T) return;
  b.onclick = () => issueDialog(T.key, T.label || T.title || "", T.level);
}

function issueDialog(key, title, level) {
  const kinds = IS_WHAT.filter(([k]) => k !== "missing" || level !== "movie");   // a movie has no episodes
  modal(`<h3 style="margin-top:0">${esc("Report a problem · " + title)}</h3>
    <p class="small muted" style="margin-top:0">${esc("The admins get a notice; you get one when it is fixed.")}</p>
    <div class="isseg" id="is-what">${kinds.map(([k, l], n) => `<label><input type="radio" name="is-what" value="${esc(k)}" ${esc(n ? "" : "checked")}> ${esc(l)}</label>`).join("")}</div>
    <textarea id="is-text" maxlength="500" rows="3" placeholder="What happens? e.g. no sound after 20 minutes, wrong language, episode 4 missing (optional)" style="width:100%;margin-top:10px"></textarea>
    <div class="row" style="margin-top:12px"><span class="sp"></span><button type="button" class="btn-g" id="is-no">Cancel</button><button type="button" class="btn-p" id="is-go">Send</button></div>`);
  $("is-no").onclick = closeModal;
  $("is-go").onclick = async () => {
    const what = (document.querySelector("input[name=is-what]:checked") || {}).value || "other";
    $("is-go").disabled = true;
    const r = await api("/api/issues", { key, what, text: $("is-text").value });
    if (!$("is-go")) return;
    $("is-go").disabled = false;
    if (!r.ok) { toast(r.msg || "Not sent", true); return; }
    closeModal(); toast("Sent to the admins");
  };
}

/* Discover › Requests › Issues */
async function issuesBody(manage) {
  if (isScope == null) isScope = manage ? "open" : "mine";
  if (!manage && isScope !== "mine") isScope = "mine";
  const j = await api("/api/issues?scope=" + encodeURIComponent(isScope));
  if (!j.ok) return hubFailed(j, "Reports could not be loaded.");
  const chips = manage ? `<div class="fchips rcchips" id="is-chips">${[["open", "Open"], ["fixed", "Fixed"], ["mine", "Mine"]].map(([k, l]) =>
    `<button type="button" class="${esc(k === isScope ? "on" : "")}" data-s="${esc(k)}">${esc(l)}</button>`).join("")}</div>` : "";
  const row = x => `<div class="isrow" data-id="${esc(x.id)}"><div class="isl"><a href="#/title/${esc(encodeURIComponent(x.item_key))}"><b>${esc(x.title)}</b></a>
      <div class="small muted">${esc(x.what_label + " · " + (isScope === "mine" ? "" : x.owner + " · ") + ago(x.at))}</div>
      ${x.text ? `<div class="small">${esc("“" + x.text + "”")}</div>` : ""}
      ${x.state === "fixed" ? `<div class="small ok">${esc("Fixed by " + x.fixed_by + " " + ago(x.fixed_at) + (x.reply ? ": " + x.reply : ""))}</div>` : ""}</div>
    <div class="isa">${x.state === "open" ? '<span class="isst open">Open</span>' : '<span class="isst fixed">Fixed</span>'}
      ${manage && x.state === "open" ? '<input type="text" maxlength="500" data-reply placeholder="Reply (optional)"><button type="button" class="btn-g btn-s" data-a="fix">Mark fixed</button>' : ""}
      ${manage && x.state === "fixed" ? '<button type="button" class="btn-g btn-s" data-a="reopen">Open again</button>' : ""}
      ${x.state === "open" || manage ? `<button type="button" class="btn-g btn-s btn-d" data-a="del">${esc(manage ? "Remove" : "Take back")}</button>` : ""}</div></div>`;
  return `<div class="rchead"><h3>Issues</h3><span class="small muted">${esc(manage ? "Problems users reported on library titles. Mark them fixed: the reporter gets a notice." : "Problems you reported on library titles (⋯ › Report a problem on a title page).")}</span></div>
    ${chips}<div class="panel isl-panel">${j.items.length ? j.items.map(row).join("") : `<div class="empty small">${esc(isScope === "open" ? "No open reports." : "Nothing here.")}</div>`}</div>`;
}

function issuesWire(manage) {
  const box = $("rcmain"); if (!box) return;
  const again = () => hubAgain("issues");
  box.onclick = async e => {
    const s = e.target.closest("#is-chips [data-s]");
    if (s) { isScope = s.dataset.s; again(); return; }
    const b = e.target.closest("[data-a]"); if (!b) return;
    await rqOnce(b, () => issuePress(b, again));
  };
}
async function issuePress(b, again) {
  const id = Number(b.closest("[data-id]").dataset.id), a = b.dataset.a;
  let r;
  if (a === "fix") r = await api("/api/issues/" + encodeURIComponent(id) + "/fix", { reply: (b.closest("[data-id]").querySelector("[data-reply]") || {}).value || "" });
  else if (a === "reopen") r = await api("/api/issues/" + encodeURIComponent(id) + "/fix", { on: false });
  else if (a === "del") r = await api("/api/issues/" + encodeURIComponent(id) + "/delete", {});
  if (!r || !r.ok) { toast((r && r.msg) || "Not saved", true); return; }
  toast(a === "fix" ? "Marked fixed: the reporter gets a notice" : a === "reopen" ? "Open again" : "Removed");
  await again();
}
