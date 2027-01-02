/* ======================================================================
   ON YOUR SERVERS (0.8.10): for admins with Tracearr as the
   viewing history, a button among the title's buttons opens a window: on which server the title is, in which quality,
   how big, since when, and who watched it (all time, 30 or 7 days). Read from Tracearr when it opens. Users never see
   it. Uses app.js helpers at call time (api, esc, modal, fmtDate, rqSize, isAdmin, STATE).
   ====================================================================== */
let srvWindow = "all_time", srvKey = "", srvLast = null;   // srvLast: what the window showed, for Cancel in Delete
function onServerBtn(j) {
  return isAdmin() && STATE.srvinfo && !j.manual && ["movie", "show", "season", "episode"].includes(j.level)
    ? '<button type="button" class="btn" id="srvbtn" title="Where it is on the servers, its files and quality, and who watched it (admins only)">ⓘ Server details</button>' : "";
}
async function srvRead(key) {
  try { return await api("/api/tracearr/media?key=" + encodeURIComponent(key) + "&window=" + encodeURIComponent(srvWindow)); } catch (e) { return { ok: false, msg: (STATE.srvhist || "The viewing history") + " could not be read" }; }
}
async function openOnServer(key, name, again) {
  srvKey = key;
  const from = [STATE.srvhist || "", "Radarr / Sonarr"].filter(Boolean).join(" and ");   // 0.8.16: Tracearr or Tautulli
  modal(`<div class="srvwin"><div class="srvhead"><h3>${esc(name)} · server details</h3><span id="srv-del"></span></div>
    <p class="small muted" style="margin:4px 0 10px">From ${esc(from)}: where this title is, its files and who watched it. Only admins see this.</p><div id="srv-body"><p class="note">Reading…</p></div>
    <div class="row" style="margin-top:14px"><span class="sp"></span><button class="btn-p" id="srv-close">Close</button></div></div>`);
  $("srv-close").onclick = closeModal;
  const [r, f] = again && srvLast && srvLast.key === key ? [srvLast.r, srvLast.f]   // back from Delete: nothing read again
    : await Promise.all([STATE.srvhist ? srvRead(key) : Promise.resolve(null), api("/api/title/files?key=" + encodeURIComponent(key)).catch(() => null)]);
  if (srvKey !== key || !$("srv-body")) return;
  srvLast = { key, r, f };
  $("srv-body").innerHTML = (f ? srvFilesHTML(f) : "") + (r ? onServerHTML(r) : "");
  if (f && f.ok && f.app && f.delete) {
    $("srv-del").innerHTML = '<button type="button" class="btn-g btn-s btn-d btn-r" id="srv-trash" title="Delete it with its files, through ' + esc(f.name) + '">' + ico("trash") + ' Delete…</button>';
    $("srv-trash").onclick = () => srvDeleteAsk(key, name, f);
  }
  if (r) srvWireChips(key);
}
function srvFilesHTML(f) {
  if (!f.ok) return `<p class="note">${esc(f.msg)}</p>`;
  if (!f.app) return "";
  const file = x => `<div class="kv2"><span>File</span><span class="mono">${esc(x.path)}</span>${x.quality ? `<span>Quality</span><span>${esc(x.quality)}${x.size ? " · " + esc(rqSize(x.size)) : ""}</span>` : ""}
    ${x.video ? `<span>Video</span><span>${esc(x.video)}</span>` : ""}${x.audio ? `<span>Audio</span><span>${esc(x.audio)}</span>` : ""}${x.subtitles ? `<span>Subtitles</span><span>${esc(x.subtitles)}</span>` : ""}</div>`;
  const seasons = (f.seasons || []).map(s => `S${esc(s.n)} · ${esc(s.files)} ep. · ${esc(rqSize(s.size))}`).join(" &nbsp; ");
  return `<div class="hlab2">Files (${esc(f.name)})</div><div class="cp"><div class="row"><b>${esc(f.profile || "No profile")}</b>${f.monitored ? '<span class="chip">monitored</span>' : '<span class="chip">not monitored</span>'}<span class="sp"></span><span class="small muted">${esc(f.size ? rqSize(f.size) : "")}</span></div>
    ${f.folder ? `<div class="kv2"><span>Folder</span><span class="mono">${esc(f.folder)}</span></div>` : ""}${seasons ? `<div class="small muted" style="margin-top:6px">${seasons}</div>` : ""}
    ${(f.files || []).map(x => (x.example ? '<div class="small muted" style="margin-top:6px">The biggest episode file:</div>' : "") + file(x)).join("")}</div><div style="height:12px"></div>`;
}
function srvDeleteAsk(key, name, f) {   // a window to choose, then Delete, then Confirm (v57 E: no typed title)
  const show = f.app === "sonarr", seasons = f.seasons || [];
  const part = show && (f.level === "season" || f.level === "episode");   // 0.9.8: opened from a season or an episode: never the whole series unless ticked
  modal(`<h3>Delete ${esc(part && f.title ? f.title : name)}?</h3><p class="small">${esc(f.name)} deletes ${show ? "the series (or the seasons you tick)" : "the movie"} <b>and its files</b>${f.size ? " (" + esc(rqSize(f.size)) + ")" : ""}. Plex and Jellyfin drop it at their next scan. It cannot be undone from Reviewarr.</p>
    ${f.title || f.folder ? `<div class="kv2" style="margin:6px 0"><span>In ${esc(f.name)}</span><span>${esc(f.title)}${f.folder ? ` · <span class="mono">${esc(f.folder)}</span>` : ""}</span></div>` : ""}
    ${part || (show && seasons.length > 1) ? `<div class="small" style="margin:8px 0 4px">${part ? "What goes?" : "Only some seasons? (none ticked = the whole series)"}</div><div class="chips">${seasons.map(s => `<label class="chk"><input type="checkbox" data-dseason="${esc(s.n)}"${part && s.n === f.season ? " checked" : ""}> Season ${esc(s.n)}</label>`).join("")}${part ? '<label class="chk"><input type="checkbox" id="del-whole"> The whole series</label>' : ""}</div>` : ""}
    <label class="chk" style="margin-top:8px"><input type="checkbox" id="del-ex"> Also add it to ${esc(f.name)}'s list exclusions <small class="muted">(so its own lists do not bring it back; a whole title only)</small></label>
    <label class="chk"><input type="checkbox" id="del-tell" checked> Tell who asked for it <small class="muted">(when it came through a request)</small></label>
    <div class="row" style="margin-top:14px"><span class="sp"></span><button class="btn-g" id="del-no">Cancel</button><button class="btn-d btn-r" id="del-go">Delete</button></div><div class="msg" id="del-msg"></div>`);
  $("del-no").onclick = () => openOnServer(key, name, true);   // Cancel: back to the details at once, Close leaves
  let armed = false;
  const disarm = () => { armed = false; $("del-go").textContent = "Delete"; $("del-msg").textContent = ""; };   // another choice: confirmed again
  document.querySelectorAll("[data-dseason]").forEach(c => c.onchange = () => { if (c.checked && $("del-whole")) $("del-whole").checked = false; disarm(); });
  if ($("del-whole")) $("del-whole").onchange = () => { if ($("del-whole").checked) document.querySelectorAll("[data-dseason]").forEach(c => { c.checked = false; }); disarm(); };
  $("del-go").onclick = async () => {
    const picked = [...document.querySelectorAll("[data-dseason]:checked")].map(c => Number(c.dataset.dseason)), whole = !picked.length && (!part || $("del-whole").checked);
    if (!picked.length && !whole) { $("del-msg").textContent = "Choose the seasons, or the whole series"; return; }
    if (!armed) { armed = true; $("del-go").textContent = "Confirm: delete " + (!show ? "it" : whole ? "the whole series" : "season " + picked.join(", ")) + " with its files"; return; }
    $("del-go").disabled = true;
    const body = { key, seasons: picked, whole, expect: { app: f.app, id: f.id }, exclude: $("del-ex").checked, tell: $("del-tell").checked };
    const here = winStill();
    let r = await api("/api/title/delete", body);
    if (!r.ok && r.guard) {   // 0.9.8: many deletes in a day: the password, as in Library care
      const c = await confirmAuth("Deleting many titles in a day");
      if (!c) return;
      r = await api("/api/title/delete", Object.assign(body, c));
      if (!r.ok) { toast(r.msg, true); return; }
    }
    if (!r.ok) { if (here()) { $("del-msg").textContent = r.msg; $("del-go").disabled = false; } else toast(r.msg || "Not deleted", true); return; }
    if (here()) closeModal();
    toast(name + " deleted with its files");
  };
}
async function filedeletePanel() {   // Settings › Library (admins): switch Delete from title pages on (password) or off
  const box = $("fdpanel"); if (!box) return;
  if (!isAdmin()) { box.remove(); return; }
  const s = await api("/api/settings/filedelete");
  if (!box.isConnected) return;
  if (s.on === undefined) return boxFailed(box, s.msg, filedeletePanel);   // 0.9.9: not "off" when nobody knows
  box.innerHTML = `<h3>Delete from title pages</h3><p class="note">Off at first. On: admins find Delete in <b>Server details</b> on a title page; it deletes the title with its files through Radarr / Sonarr (never directly, never through Plex), after a Delete and a Confirm. Each delete is in Settings › Security & log › Event log and in Library care › History.</p>
    ${srow("Delete button", "Asks your password when you switch it on.", setTog("fd-on", s && s.on))}`;
  $("fd-on").onchange = async e => {
    let body = { on: e.target.checked };
    if (body.on) { const c = await confirmAuth("Switching on Delete from title pages"); if (!c) { e.target.checked = false; return; } body = Object.assign(body, c); }
    const r = await api("/api/settings/filedelete", body);
    toast(r.ok ? (r.on ? "Delete from title pages is on" : "Delete from title pages is off") : r.msg, !r.ok);
    if (!r.ok) e.target.checked = !body.on;
  };
}
function srvWireChips(key) {   // the range changes only the list of who watched: the window stays as it is
  document.querySelectorAll("[data-srvw]").forEach(b => b.onclick = async () => {
    srvWindow = b.dataset.srvw;
    document.querySelectorAll("[data-srvw]").forEach(x => x.classList.toggle("on", x === b));
    const who = $("srv-who"); if (who) who.classList.add("dim2");
    const asked = srvWindow, r = await srvRead(key);
    if (asked !== srvWindow || srvKey !== key || !$("srv-who")) return;
    $("srv-who").outerHTML = srvWhoHTML(r);
    if (srvLast && srvLast.key === key) srvLast.r = r;
  });
}
function srvWhoHTML(r) {
  if (!r || !r.ok) return `<div id="srv-who"><p class="note">${esc((r && r.msg) || "The viewing history could not be read")}</p></div>`;
  const rows = (r.watchers || []).map(w => `<span>${esc(w.name)}${w.user ? ` <small class="muted">· ${esc(w.user)}</small>` : ""}</span><span class="r">${esc(w.plays)}</span><span class="r">${esc(w.episodes != null ? w.episodes + " ep." : w.pct != null ? w.pct + "%" : "")}</span><span class="r muted">${esc(w.last ? fmtDate(w.last + "T12:00:00") : "")}</span>`).join("");
  return `<div id="srv-who">` + (rows ? `<div class="srvwho"><span class="h">Who</span><span class="h r">Plays</span><span class="h r">Watched</span><span class="h r">Last</span>${rows}</div>` : `<p class="small muted">Nobody watched it ${esc(srvWindow === "all_time" ? "yet" : "in this time")}.</p>`) + "</div>";
}
function onServerHTML(r) {
  if (!r || !r.ok) return `<p class="note">${esc((r && r.msg) || "The viewing history could not be read")}</p>`;
  const chips = [["all_time", "All time"], ["last_30", "Last 30 days"], ["last_7", "Last 7 days"]].map(([k, l]) => `<button type="button" class="chip ${esc(srvWindow === k ? "on" : "")}" data-srvw="${esc(k)}">${esc(l)}</button>`).join("");
  // 0.8.17: one column each for the server, the quality, the size and the date, lined up across servers
  const copies = (r.copies || []).map(c => `<div class="srvcopy srvcopy2"><b>${esc(c.server)}</b><span>${esc(c.resolution ? c.resolution.toUpperCase() : "–")}</span><span>${esc(c.size ? rqSize(c.size) : "–")}</span><span>${esc(c.added ? "added " + fmtDate(c.added + "T12:00:00") : "")}</span></div>`).join("");
  return (r.copies === null ? "" : `<div class="hlab2">Where it is</div>`) + (r.copies === null ? "" : copies ? `<div class="srvcopies">${copies}</div>` : '<p class="small muted">On no server right now.</p>') +
    `<div class="row" style="margin:14px 0 8px;align-items:center"><div class="hlab2" style="margin:0">Who watched it</div><span class="sp"></span><span class="chips">${chips}</span></div>` + srvWhoHTML(r);
}
