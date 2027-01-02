/* ======================================================================
   SETTINGS › SYSTEM (moved out of app.js in 0.6.9)
   Background activity (admins only): what Reviewarr does in the background, Run now and Pause; caches; the developer's numbers (only when the container asks for them).
   Uses app.js helpers at call time (api, esc, toast, pref, setPref, ago, go, sbox, STATE), so it loads before app.js.
   ====================================================================== */
const ACT = { timer: null, ask: "", rows: [] };
const ACT_LABEL = { running: "Running", queued: "Queued", paused: "Paused", resting: "Resting", idle: "Idle", off: "Off", error: "Error" };

/* the dot next to the version (sidebar) and on Settings (mobile): amber pulsing while something works, violet when something is paused */
function setBgDot(bg) {
  const row = $("verrow"), m = $("bgdotM");
  if (!row) return;
  row.classList.toggle("bg-run", bg === "run"); row.classList.toggle("bg-paused", bg === "paused");
  row.title = bg === "run" ? "Reviewarr is working in the background · click for details" : bg === "paused" ? "Something is paused in the background · click to see it" : "";
  if (m) m.className = "bgdot" + (bg ? " " + bg : "");
}
document.addEventListener("click", e => { const r = !e.target.closest("#heart") && e.target.closest("#verrow"); if (r && (r.classList.contains("bg-run") || r.classList.contains("bg-paused"))) { menuNav = true; go("settings/system"); } });   // 0.7.4: at the top, like the menu

function actClock(sec) {   // an epoch (seconds) as a short time: 18:00, tomorrow 04:00, 23 Nov 09:40
  const d = new Date(sec * 1000), now = new Date(), hm = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const day = x => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime(), diff = Math.round((day(d) - day(now)) / 86400000);
  return diff === 0 ? hm : diff === 1 ? "tomorrow " + hm : diff === -1 ? "yesterday " + hm : d.toLocaleDateString([], { day: "numeric", month: "short" }) + " " + hm;
}
function actLeft(s) { return s < 60 ? "~" + Math.max(5, Math.round(s / 5) * 5) + " s" : s < 3600 ? "~" + Math.round(s / 60) + " min" : "~" + Math.floor(s / 3600) + " h " + Math.round(s % 3600 / 60) + " min"; }
function actNext(sec) { const s = sec - Date.now() / 1000; return s <= 60 ? "in a moment" : s < 3600 ? "in " + Math.round(s / 60) + " min" : actClock(sec); }

function actRow(r) {
  const pz = r.state === "paused", run = r.state === "running";
  let what = "";
  if (pz) what = `<span class="pz">${r.paused ? "Paused since " + esc(actClock(Date.parse(r.paused.at) / 1000)) + (r.paused.by ? " by " + esc(r.paused.by) : "") : "Paused"}${r.total ? " · stopped at " + esc(r.done.toLocaleString()) + " / " + esc(r.total.toLocaleString()) : ""}</span>`;
  else {
    const bits = [];
    if (r.total) bits.push(`${esc(r.done.toLocaleString())} / ${esc(r.total.toLocaleString())}`);
    if (r.what) bits.push(esc(r.what));
    if (r.now) bits.push(`now <b>${esc(r.now)}</b>`);
    if (r.error) bits.push(`<span class="bad">${esc(r.error)}</span>`);
    if (!run && r.last) bits.push("last run " + esc(ago(new Date(r.last * 1000))));
    what = bits.join(" · ");
  }
  const bar = r.total && (run || pz) ? `<div class="wkbar${pz ? " pz" : ""}"><i style="width:${Math.min(100, Math.round(100 * r.done / r.total))}%"></i></div>` : "";
  const eta = run && r.eta != null ? `<b>${esc(actLeft(r.eta))}</b>left` : !run && !pz && r.next ? `<b>${esc(actNext(r.next))}</b>next` : "—";
  let act;
  if (ACT.ask === r.id) {   // a sober confirmation, in the row itself
    what = '<span class="pz">Pause it? It stays paused, also after a restart or an update, until you resume it.</span>';
    act = `<button class="btn-s" data-pzon="${esc(r.id)}">Pause</button><button class="btn-g btn-s" data-cancel>Cancel</button>`;
  }
  else act = (r.can_pause && (pz || r.state !== "off") ? `<button class="btn-g btn-s" data-pz="${esc(r.id)}" data-on="${pz ? "0" : "1"}">${pz ? "Resume" : "Pause"}</button>` : "")
    + (r.state === "off" ? "" : `<button class="btn-g btn-s" data-run="${esc(r.id)}" ${r.can_run && !run ? "" : "disabled"}>Run now</button>`);
  const hide = !pref("actAll", false) && !["running", "queued", "paused", "error"].includes(r.state);
  return `<div class="actrow${hide ? " gone" : ""}${ACT.ask === r.id ? " asking" : ""}"><div class="nm"><b>${esc(r.name)}</b><small>${esc(r.sub)}</small></div>
    <span class="actchip s-${esc(r.state)}">${esc(ACT_LABEL[r.state] || r.state)}</span><div class="mid">${bar}<div class="what" title="${esc(r.error || r.now || r.what || "")}">${what}</div></div>
    <div class="eta">${eta}</div><div class="act">${act}</div></div>`;
}

function actRender() {
  const box = $("actbox"), rows = ACT.rows;
  if (!box) return;
  const n = s => rows.filter(r => r.state === s).length, all = pref("actAll", false);
  const sum = [["running", "running"], ["queued", "queued"], ["paused", "paused"], ["error", "with errors"]].filter(([s]) => n(s)).map(([s, l]) => n(s) + " " + l);
  const rest = rows.length - n("running") - n("queued") - n("paused") - n("error") - n("off");
  if (rest) sum.push(rest + " resting");
  if (n("off")) sum.push(n("off") + " off");
  const active = rows.some(r => ["running", "queued", "paused", "error"].includes(r.state));
  const bars = rows.filter(r => r.state === "paused").map(r => `<div class="actpz"><span class="bgdot paused"></span><span><b>${esc(r.name)} is paused</b>${r.paused ? " since " + esc(actClock(Date.parse(r.paused.at) / 1000)) + (r.paused.by ? " (by " + esc(r.paused.by) + ")" : "") : ""}. It stays paused after restarts and updates until you resume it.</span><button class="btn-g btn-s" data-pz="${esc(r.id)}" data-on="0">Resume</button></div>`).join("");
  box.innerHTML = `<div class="acth"><h4>Background activity</h4><span class="small muted">${esc(sum.join(" · "))}</span>
      <button class="lnk" id="acttog" type="button">${all ? "Show active only ▴" : "Show all (" + rows.length + ") ▾"}</button></div>
    ${bars}${active || all ? "" : '<div class="small muted actnone">Nothing is running or waiting right now.</div>'}${rows.map(actRow).join("")}`;
  setBgDot(n("running") ? "run" : n("paused") ? "paused" : "");
}

async function actLoad() {
  clearTimeout(ACT.timer);
  if (!$("actbox")) return;   // the page changed: stop
  if (!document.hidden) {
    const j = await api("/api/admin/activity");
    if (!$("actbox")) return;
    if (j.rows) {
      ACT.rows = j.rows; actRender();
      // 0.9.9: a scan seen here first (any start: by hand, on schedule): the bar at the top asks at once, not at its next turn
      if (j.rows.some(r => r.id === "scan" && r.state === "running") && ((STATE || {}).scan || {}).status !== "running") poll();
    }
  }
  ACT.timer = setTimeout(actLoad, 3000);
}

/* 0.8.12: read ahead as soon as an admin opens Settings, so System shows the table at once (then it refreshes) */
let ACT_PRE = 0;
function actPreload() {
  if (typeof ME === "undefined" || !ME || !isAdmin() || Date.now() - ACT_PRE < 15000) return;
  ACT_PRE = Date.now();
  api("/api/admin/activity").then(j => { if (j && j.rows) { ACT.rows = j.rows; if ($("actbox")) actRender(); } });
}
/* ...and already when the pointer reaches Settings in the side menu or the System tab */
document.addEventListener("pointerover", e => { if (e.target.closest && e.target.closest('a[href^="#/settings"], #stabs2 [data-k="system"]')) actPreload(); });
function actStart() {
  const box = $("actbox");
  if (!box) return;
  if (ACT.rows.length) actRender();
  ACT.ask = "";
  box.onclick = async e => {
    const t = e.target.closest("button");
    if (!t || t.disabled) return;
    if (t.id === "acttog") { setPref("actAll", !pref("actAll", false)); actRender(); return; }
    if (t.hasAttribute("data-cancel")) { ACT.ask = ""; actRender(); return; }
    if (t.dataset.pz && t.dataset.on === "1") { ACT.ask = t.dataset.pz; actRender(); return; }   // asks first, in the row itself
    let r;
    t.disabled = true;
    if (t.dataset.pzon) { ACT.ask = ""; r = await api(`/api/admin/activity/${encodeURIComponent(t.dataset.pzon)}/pause`, { on: true }); if (r.ok) toast("Paused until you resume it"); }
    else if (t.dataset.pz) { r = await api(`/api/admin/activity/${encodeURIComponent(t.dataset.pz)}/pause`, { on: false }); if (r.ok) toast("Resumed"); }
    else if (t.dataset.run) { r = await api(`/api/admin/activity/${encodeURIComponent(t.dataset.run)}/run`, {}); toast(r.msg || (r.ok ? "Started" : "Could not start it"), !r.ok); if (r.ok) poll(); else t.disabled = false; }
    if (r && r.ok === false && !t.dataset.run) toast(r.msg || "Could not change it", true);
    actLoad();
  };
  actLoad();
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && $("actbox")) actLoad(); });

/* Settings › System: the picture caches, and the developer's panel when the server sends its numbers */
function bytes(n) { return n >= 1e9 ? (n / 1e9).toFixed(2) + " GB" : n >= 1e6 ? (n / 1e6).toFixed(1) + " MB" : n >= 1e3 ? Math.round(n / 1e3) + " KB" : (n || 0) + " B"; }
async function setSystem() {
  if (!setHere("system")) return;
  /* 0.8.12: Background activity shows at once; the rest waits for /api/system, which reads every cache folder */
  if (!$("actbox")) {
    sbox().innerHTML = `<div class="panel" id="updbox" style="max-width:1100px"><h3>Version and updates</h3><div class="small muted">Reading…</div></div><div class="panel actp" id="actbox" style="max-width:1100px"><div class="small muted">Loading background activity…</div></div><div id="sysrest"><div class="panel" style="max-width:1100px"><div class="small muted">Reading the caches…</div></div></div>`;
    actStart();
    setUpdates();   // updates.js
  }
  const j = await api("/api/system");
  if (!setHere("system")) return;
  if (!$("sysrest")) return;   // the page changed meanwhile
  if (!j.caches) return boxFailed($("sysrest"), j.msg, setSystem);
  const totalCache = (j.caches || []).reduce((a, x) => a + x.bytes, 0), totalFiles = (j.caches || []).reduce((a, x) => a + x.files, 0);
  $("sysrest").innerHTML = `<div class="panel" style="max-width:1100px"><h3>Caches</h3>
    <p class="small muted">${bytes(totalCache)} in ${totalFiles.toLocaleString()} pictures from other sites. They come back by themselves when a page needs them, so old ones are removed once a day.${j.pruned && j.pruned.files ? " Removed since start: " + esc(j.pruned.files) + " files, " + bytes(j.pruned.bytes) + "." : ""}</p>
    ${srow("Clean unused", '<span id="syscleanmsg">Counting the pictures no longer used…</span>', '<button class="btn-p" id="sysclean" disabled>Clean unused</button>')}
    ${lpOn() ? cacheLines(j.caches || []) : `<table class="systab"><tr><th>Cache</th><th>Size</th><th>Files</th><th>Unused</th><th>Cleaned</th><th></th></tr>${(j.caches || []).map(x => `<tr><td>${esc(x.label)}<div class="small muted" data-undo="${esc(x.id)}"></div></td><td>${bytes(x.bytes)}</td><td>${esc(x.files.toLocaleString())}</td><td data-unused="${esc(x.id)}" class="dim">…</td><td>older than ${esc(x.days)} days</td><td><button class="btn-g btn-s" data-clr="${esc(x.id)}">Clear</button></td></tr>`).join("")}</table>`}</div>${j.measuring ? devPanel(j) : ""}`;
  sbox().querySelectorAll("[data-clr]").forEach(b => { b.onclick = async () => { if (!await ask("Empty this cache? Pictures are downloaded again when pages need them.", "Empty", true)) return; const r = await api("/api/system/clear", { cache: b.dataset.clr }); toast(r.ok ? plural(r.files, "file") + " removed" : r.msg, !r.ok); setSystem(); }; });
  cleanCount(j.caches || []);
  if (j.measuring) devButtons(j);
}

/* 0.9.5: the caches on the phone, a few words under each name and Clear always in view (version A of mockup v113) */
function cacheLines(caches) {
  return caches.map(x => { const [, name, what] = /^(.*?)(?: \((.*)\))?$/.exec(x.label);
    return `<div class="cline"><div><b>${esc(name)}</b>${what ? `<small>${esc(what)}</small>` : ""}<small>${esc(bytes(x.bytes))} · ${esc(plural(x.files, "file"))} · unused: <span data-unused="${esc(x.id)}">…</span></small>
      <small>cleaned after ${esc(x.days)} days</small><small data-undo="${esc(x.id)}"></small></div><button class="btn-g btn-s" data-clr="${esc(x.id)}">Clear</button></div>`; }).join("");
}

/* The developer's panel: sizes, speed and the report. The server sends these numbers only when its container asks for them. */
function devPanel(j) {
  const t = j.timings || {}, c = j.counts || {};
  const up = j.uptime >= 86400 ? Math.floor(j.uptime / 86400) + " d " + Math.floor(j.uptime % 86400 / 3600) + " h" : Math.floor(j.uptime / 3600) + " h " + Math.floor(j.uptime % 3600 / 60) + " min";
  const maxP = Math.max(0.001, ...(t.rows || []).map(r => r.p95));
  return `<div class="panel" style="max-width:1100px"><h3>Developer</h3>
    <div class="syskpi"><div><b>${j.memory ? bytes(j.memory) : "–"}</b><small>memory in use</small></div><div><b>${t.calls ? (t.median * 1000).toFixed(0) + " ms" : "–"}</b><small>typical answer · last 24 h</small></div>
      <div><b>${esc(up)}</b><small>running</small></div><div><b>${esc(j.threads)}</b><small>threads</small></div></div>
    <h4>Data</h4><table class="systab"><tr><th>File</th><th>Size</th><th></th></tr>${(j.files || []).map(f => `<tr><td>${esc(f.label)}</td><td>${bytes(f.bytes)}</td><td class="dim small">${esc(f.name)}</td></tr>`).join("")}</table>
    <p class="small muted">${esc([c.library_items != null ? c.library_items.toLocaleString() + " library items" : "", c.reviews != null ? c.reviews + " reviews" : "", c.headlines != null ? c.headlines.toLocaleString() + " headlines (kept 14 days)" : "", c.notices != null ? c.notices.toLocaleString() + " notifications" : "", c.tmdb_details != null ? c.tmdb_details.toLocaleString() + " TMDB details in memory" : ""].filter(Boolean).join(" · "))}</p>
    <h4>Slowest pages · last 24 h</h4><p class="small muted" style="margin-top:-4px">Measured on this server only, nothing is sent anywhere.</p>
    <table class="systab"><tr><th>Request</th><th>Calls</th><th>Typical</th><th>Slow (95%)</th><th>Slowest</th><th></th></tr>${(t.rows || []).map(r => `<tr><td class="mono small">${esc(r.endpoint)}</td><td>${esc(r.calls)}</td><td>${(r.median * 1000).toFixed(0)} ms</td><td>${(r.p95 * 1000).toFixed(0)} ms</td><td>${(r.max * 1000).toFixed(0)} ms</td><td><span class="sysbar"><i style="width:${Math.round(100 * r.p95 / maxP)}%"></i></span></td></tr>`).join("") || `<tr><td colspan="6" class="muted">No requests yet.</td></tr>`}</table>
    <div class="row" style="margin-top:12px;gap:8px;flex-wrap:wrap"><a class="btn btn-p" id="sysdl" style="text-decoration:none" href="/api/system/report" download title="${esc("Every request, the slow ones with what else was running, the other sites' answers, the library's shape. Nothing personal.")}">Download report</a><button class="btn-g" id="syscopy">Copy summary</button><button class="btn-g" id="sysreset">Start measuring again</button><button class="btn-g" id="sysref">Refresh</button></div></div>`;
}
function devButtons(j) {
  $("sysref").onclick = setSystem;
  $("syscopy").onclick = async () => {
    const rep = { version: STATE.version || "", memory: j.memory, uptime: j.uptime, threads: j.threads, caches: j.caches.map(x => [x.id, x.files, x.bytes]), files: j.files.map(f => [f.name, f.bytes]), counts: j.counts, timings: j.timings };
    copy(JSON.stringify(rep, null, 1), "Summary");   // 0.8.14: app.js copy() also works on plain http (it failed there)
  };
  $("sysreset").onclick = async () => {
    if (!await ask("Start measuring again? The times of the last 24 hours are forgotten (to compare after an update).", "Start again")) return;
    if (await took("/api/system/timings/reset", {})) { toast("Measuring from now"); setSystem(); }
  };
}

/* 0.7.2: Clean unused. The Unused column is counted after the page shows (it reads every cache); the button opens a
   preview and removes nothing until Remove. It waits while the artwork refresh runs (files are arriving). */
async function cleanCount(caches) {
  const b = $("sysclean"), msg = $("syscleanmsg"); if (!b) return;
  const r = await api("/api/system/clean", {});
  if (!b.isConnected) return;
  if (!r.ok) { msg.textContent = /artwork/i.test(r.msg || "") ? "after the artwork refresh" : (r.msg || "Could not count"); return; }
  (r.by_age || []).forEach(id => { const c = document.querySelector(`[data-unused="${CSS.escape(id)}"]`); if (c) c.textContent = "by age only"; });
  Object.entries(r.caches || {}).forEach(([id, x]) => {
    const c = document.querySelector(`[data-unused="${CSS.escape(id)}"]`); if (c) { c.textContent = x.files ? x.files.toLocaleString() + " · " + bytes(x.bytes) : "none"; c.classList.toggle("dim", !x.files); }
    const u = document.querySelector(`[data-undo="${CSS.escape(id)}"]`); if (u) u.textContent = x.undo ? x.undo.toLocaleString() + " kept for Undo" : "";
  });
  b.disabled = !r.files;
  msg.textContent = r.files ? `Removes at once the pictures no title, person or headline uses any more (${r.files.toLocaleString()} · ${bytes(r.bytes)}).` : "Nothing unused: every picture is in use.";
  b.onclick = () => cleanPreview(r, caches);
}
function cleanPreview(r, caches) {
  const label = id => ((caches.find(c => c.id === id) || {}).label || id).replace(/ \(.*\)$/, "");
  const src = r.img_sources || {}, srcName = { plex: "Plex posters and backdrops", jellyfin: "Jellyfin posters and backdrops", emby: "Emby posters and backdrops", silo: "Silo posters", tmdb: "TMDB posters and backdrops", people: "cast photos" };
  const rows = Object.entries(r.caches || {}).filter(([, x]) => x.files).map(([id, x]) => `<tr><td>${esc(label(id))}</td><td>${esc(x.files.toLocaleString())} · ${esc(bytes(x.bytes))}</td></tr>`
    + (id === "img" ? Object.entries(src).filter(([, n]) => n).map(([k, n]) => `<tr><td class="small muted" style="padding-left:22px">of which ${esc(srcName[k] || k)}</td><td class="small muted">${esc(n.toLocaleString())}</td></tr>`).join("") : "")).join("");
  modal(`<h3>Clean unused pictures</h3><p class="note">${esc(r.files.toLocaleString())} pictures (${esc(bytes(r.bytes))}) are no longer used by any title, person or headline:</p>
    <table class="systab">${rows}</table>
    <p class="small muted">${r.undo ? "Kept: the covers of the previous artwork order, until you change it again (Undo). " : ""}Radarr and Sonarr pictures are only removed by age. Removed pictures cannot be brought back, but pages download them again if they need them.</p>
    <div class="row" style="justify-content:flex-end;gap:10px"><button class="btn-g" id="cl-no">Cancel</button><button class="btn-p btn-d" id="cl-go">Remove ${esc(r.files.toLocaleString())} pictures</button></div>`);
  $("cl-no").onclick = closeModal;
  $("cl-go").onclick = async () => {
    $("cl-go").disabled = true;
    const x = await api("/api/system/clean", { remove: true });
    closeModal(); toast(x.ok ? plural(x.files, "picture") + " removed · " + bytes(x.bytes) + " freed" : x.msg, !x.ok); setSystem();
  };
}
