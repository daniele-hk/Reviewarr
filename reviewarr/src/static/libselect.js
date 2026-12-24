/* ======================================================================
   LIBRARY › SELECT (0.9.5): pick titles in Movies, Shows or Anime (click, Shift + click for everything in between, Select
   all) and change them together from the bar at the bottom: Watched, Tags, Watchlist, More (follow, NEW marks, the list
   as CSV; for admins Library care and the section). What reaches the media servers goes a few titles at a time, with the
   progress and a Stop. Uses app.js helpers at call time (api, esc, modal, toast, plural). library.js draws the page.
   ====================================================================== */
const LS = { on: false, cat: "", sel: new Set(), last: null };
function lsReset(cat) { LS.on = false; LS.cat = cat; LS.sel.clear(); LS.last = null; }

/* the card, row or banner of a title with its tick; opening tag only, so nothing of the title is touched */
function lsPick(html, i) {
  return html.trim().replace(/^<(a|div) class="(card|row2|bn)"([^>]*)>/, (m, tag, cls, rest) =>
    `<${tag} class="${cls}${LS.sel.has(i.key) ? " sel" : ""}" data-key="${esc(i.key)}"${rest}><span class="rcchk" aria-hidden="true">✓</span>`);
}
const LS_MENUS = {
  watched: () => [["watched-on", "✓ Mark watched"], ["watched-off", "○ Mark unwatched"]],
  watchlist: () => [["watchlist-on", "＋ Add to the watchlist"], ["watchlist-off", "− Take off the watchlist"]],
  more: () => [["follow-on", "🔔 Follow"], ["follow-off", "Stop following"], ["seen", "Clear the NEW mark"], ["export", "Export the list (CSV)"]]
    .concat(ME.role === "admin" ? [null, ["spare", "Keep from Library care"]].concat(LS.cat === "anime" ? [["kind-off", "Move to Movies / Shows"]] : [["kind-on", "Move to Anime"]]) : [])
};
function lsBar(vis) {
  const n = LS.sel.size, all = vis.length > 0 && n >= vis.length;
  const menu = (id, label) => `<span class="lsw"><button type="button" data-lsm="${esc(id)}" aria-haspopup="menu">${esc(label)} ▾</button></span>`;
  return `<div class="actbar" id="lsbar"><b id="rselc">${esc(n)} selected</b><button type="button" id="lsall">${esc(all ? "Deselect all" : "Select all " + vis.length)}</button><span class="sp" style="flex:1"></span>
    ${menu("watched", "Watched")}<button type="button" data-ls="tags">Tags</button>${menu("watchlist", "Watchlist")}${menu("more", "More")}</div>`;
}
function lsCloseMenu() { document.querySelectorAll(".lsmenu").forEach(m => m.remove()); }
document.addEventListener("click", e => { if (!e.target.closest || !e.target.closest(".lsw,.lrate")) lsCloseMenu(); });
document.addEventListener("keydown", e => { if (e.key === "Escape") lsCloseMenu(); });

/* wires the page while selecting: vis = the titles the filters show, items = every title of the section */
function lsWire(vis, items, reload) {
  const body = $("lbody"), keys = vis.map(i => i.key);
  const paint = () => {
    body.querySelectorAll("[data-key]").forEach(c => c.classList.toggle("sel", LS.sel.has(c.dataset.key)));
    $("lsbar").outerHTML = lsBar(vis); wireBar();
  };
  body.addEventListener("click", e => {
    const c = e.target.closest("[data-key]"); if (!c) return;
    e.preventDefault(); e.stopPropagation();
    const k = c.dataset.key, a = keys.indexOf(LS.last), z = keys.indexOf(k);
    if (e.shiftKey && a >= 0) keys.slice(Math.min(a, z), Math.max(a, z) + 1).forEach(x => LS.sel.add(x));
    else if (LS.sel.has(k)) LS.sel.delete(k); else LS.sel.add(k);
    LS.last = k; paint();
  }, true);
  function wireBar() {
    $("lsall").onclick = () => { if (LS.sel.size >= keys.length) LS.sel.clear(); else keys.forEach(k => LS.sel.add(k)); paint(); };
    $("lsbar").onclick = e => {
      const m = e.target.closest("[data-lsm]"), b = e.target.closest("[data-ls]");
      if (!m && !b) return;
      if (!LS.sel.size) { toast("Select some titles first", true); return; }
      if (b) { lsCloseMenu(); lsAct(b.dataset.ls, items.filter(i => LS.sel.has(i.key)), reload); return; }
      const open = m.parentElement.querySelector(".lsmenu"); lsCloseMenu(); if (open) return;
      m.insertAdjacentHTML("afterend", `<span class="lsmenu" role="menu">${LS_MENUS[m.dataset.lsm]().map(x => x ? `<button type="button" role="menuitem" data-ls="${esc(x[0])}">${esc(x[1])}</button>` : "<hr>").join("")}</span>`);
    };
  }
  wireBar();
}

/* ---------- the changes ---------- */
function lsAct(what, list, reload) {
  const [name, dir] = what.split("-"), on = dir === "on", n = plural(list.length, "title");
  if (name === "watched") return lsServers("watched", on, list, reload, (on ? "Mark watched · " : "Mark unwatched · ") + n,
    "The mark goes to the servers you linked, or stays in Reviewarr if you chose so in Settings › Reviews. A show is marked with all its episodes. " + (on ? "Titles already watched are left alone." : "Titles already unwatched are left alone."));
  if (name === "watchlist") return lsServers("watchlist", on, list, reload, (on ? "Add to the watchlist · " : "Take off the watchlist · ") + n, "On your own watchlists of the servers you linked.");
  if (name === "tags") return lsTags(list, reload);
  if (name === "export") return lsExport(list);
  if (name === "kind") return lsConfirm((on ? "Move to Anime · " : "Move to Movies / Shows · ") + n, "For every user of this Reviewarr. The files and the server libraries are not touched, and you can move them back the same way.", "Move",
    () => lsSend("/api/library/bulk/admin", { action: "kind", anime: on }, list, reload, c => plural(c, "title") + " moved"));
  if (name === "spare") return lsSend("/api/library/bulk/admin", { action: "spare" }, list, reload, c => plural(c, "title") + " will not be deleted", s => plural(s, "title") + " did not come through Reviewarr: Library care never touches them");
  if (name === "seen") return lsSend("/api/library/bulk", { action: "seen" }, list, reload, c => c ? "NEW mark cleared on " + plural(c, "title") : "None of them was NEW");
  if (name === "follow") return lsSend("/api/library/bulk", { action: "follow", on }, list, reload, c => on ? (c ? "Following " + plural(c, "more title") : "You follow them already") : (c ? "No longer following " + plural(c, "title") : "You did not follow any of them"), s => plural(s, "title") + " could not be followed");
}
async function lsSend(url, change, list, reload, said, left) {
  const r = await api(url, Object.assign({ keys: list.map(i => i.key) }, change));
  if (!r.ok) { toast(r.msg || "Could not change them", true); return false; }
  const rest = r.skipped && left ? left(r.skipped) : "";
  toast([r.changed || !rest ? said(r.changed) : "", rest].filter(Boolean).join(" · "));
  await reload();
  return true;
}
function lsConfirm(title, text, yes, go) {
  modal(`<h3>${esc(title)}</h3><p class="small muted">${esc(text)}</p><div class="row" style="margin-top:14px"><button class="btn-g" id="lsx">Cancel</button><span class="sp"></span><button class="btn-p" id="lsok">${esc(yes)}</button></div>`);
  $("lsx").onclick = closeModal; $("lsok").focus();
  $("lsok").onclick = () => { closeModal(); go(); };
}
/* a few titles at a time: the bar moves, Stop leaves what is done as it is */
function lsServers(action, on, list, reload, title, text) {
  lsConfirm(title, text, on ? (action === "watched" ? "Mark watched" : "Add") : (action === "watched" ? "Mark unwatched" : "Take off"), async () => {
    let stop = false, at = 0, changed = 0, same = 0, skipped = 0, fail = "";
    const keys = list.map(i => i.key), why = new Set();
    modal(`<h3>${esc(title)}</h3><p class="small muted" id="lsp">Starting…</p><div class="lsprog"><i id="lspb"></i></div><div class="row" style="margin-top:14px"><span class="sp"></span><button class="btn-g" id="lsstop">Stop</button></div>`);
    modalCancel = () => { stop = true; };   // closing the window stops too
    $("lsstop").onclick = () => { stop = true; $("lsstop").disabled = true; };
    while (at < keys.length && !stop) {
      const r = await api("/api/library/bulk/servers", { action, on, keys: keys.slice(at, at + 10) });
      if (!r.ok || !r.done) { fail = r.msg || "The server did not answer"; break; }
      at += r.done; changed += r.changed; same += r.same; skipped += r.skipped; (r.why || []).forEach(w => why.add(w));
      if ($("lsp")) { $("lsp").textContent = at + " of " + keys.length; $("lspb").style.width = Math.round(at / keys.length * 100) + "%"; }
    }
    modalCancel = null;
    const rest = keys.length - at, lines = [
      plural(changed, "title") + " changed" + (same ? ", " + same + " already so" : "") + (skipped ? ", " + skipped + " not possible" : "") + ".",
      rest ? plural(rest, "title") + " not done" + (fail ? ": " + fail : ": stopped") + "." : ""].concat([...why].slice(0, 3)).filter(Boolean);
    if (rest || skipped) {
      modal(`<h3>${esc(title)}</h3>${lines.map(l => `<p class="small">${esc(l)}</p>`).join("")}<div class="row" style="margin-top:14px"><span class="sp"></span><button class="btn-p" id="lsx">Close</button></div>`);
      $("lsx").onclick = closeModal;
    } else { closeModal(); toast(lines[0]); }
    if (action === "watched") refreshQueueCount();   // app.js
    await reload();
  });
}
function lsTags(list, reload) {
  const count = new Map();
  list.forEach(i => (i.tags || []).forEach(t => count.set(t, (count.get(t) || 0) + 1)));
  const have = [...count.keys()].sort((a, b) => a.toLowerCase() < b.toLowerCase() ? -1 : 1);
  modal(`<h3>Tags · ${esc(plural(list.length, "title"))}</h3>
    <label class="fl" style="margin-top:0" for="lsadd">Add tags <span class="muted" style="text-transform:none;letter-spacing:0;font-weight:400">· separated by commas</span></label><input type="text" id="lsadd" maxlength="300" placeholder="rewatch, family night">
    <div class="lssug" id="lssug"></div>
    ${have.length ? `<label class="fl">Remove</label><div class="bklist" id="lsrm">${have.map(t => `<label class="chk"><input type="checkbox" value="${esc(t)}"> #${esc(t)} <span class="small dim">· on ${esc(count.get(t))} of ${esc(list.length)}</span></label>`).join("")}</div>` : ""}
    <div class="row" style="margin-top:14px"><button class="btn-g" id="lsx">Cancel</button><span class="sp"></span><button class="btn-p" id="lsok">Apply</button></div>`);
  $("lsadd").focus();
  api("/api/tags").then(r => { if ($("lssug")) $("lssug").innerHTML = (r.tags || []).sort((a, b) => b.count - a.count).slice(0, 12).map(t => `<button type="button" class="chip" data-t="${esc(t.tag)}">#${esc(t.tag)}</button>`).join(""); });
  $("lssug").onclick = e => { const b = e.target.closest("[data-t]"); if (!b) return; const f = $("lsadd"), now = f.value.split(",").map(t => t.trim()).filter(Boolean); if (!now.includes(b.dataset.t)) f.value = now.concat(b.dataset.t).join(", "); f.focus(); };
  $("lsx").onclick = closeModal;
  $("lsok").onclick = async () => {
    const add = $("lsadd").value.split(",").map(t => t.trim()).filter(Boolean), remove = [...document.querySelectorAll("#lsrm input:checked")].map(x => x.value);
    if (!add.length && !remove.length) { closeModal(); return; }
    $("lsok").disabled = true;
    const ok = await lsSend("/api/library/bulk", { action: "tags", add, remove }, list, reload, c => "Tags changed on " + plural(c, "title"), s => plural(s, "title") + " would go over 20 tags (left as they were)");
    if (ok) closeModal(); else if ($("lsok")) $("lsok").disabled = false;
  };
}
async function lsExport(list) {
  const r = await fetch("/api/library/export", { method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": CSRF }, body: JSON.stringify({ keys: list.map(i => i.key) }) });
  if (!r.ok) { toast("Could not export the list", true); return; }
  const url = URL.createObjectURL(await r.blob()), a = document.createElement("a");
  a.href = url; a.download = "reviewarr-titles.csv"; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
