/* ======================================================================
   SETTINGS › LIBRARY & SCANS (moved out of app.js in 0.7.2): automatic scan, artwork sources (Stop for a running
   refresh, Undo back to the previous order), artwork cache, scan history.
   Uses app.js state and helpers at call time (api, esc, sbox, toast, poll, ...), so it loads before app.js.
   ====================================================================== */
/* 0.8.17: a switch for the admin tabs' rows, a real checkbox (its id and .checked work as before) */
const setTog = (id, on) => `<label class="tog"><input type="checkbox" id="${esc(id)}" ${esc(on ? "checked" : "")}><i></i></label>`;
const MODES = { "1h": "Every hour", "6h": "Every 6 hours", "12h": "Every 12 hours", "24h": "Every 24 hours", cron: "Custom CRON" };
/* 0.7.1: the history is redrawn on its own when a scan ends while this tab is open (poll) */
function scanHistoryHTML(h) {
  const list = (title, arr, n) => n ? `<div><b>${esc(title)} (${esc(n)})</b><ul class="muted" style="margin:4px 0 10px 18px;padding:0">${arr.map(x => `<li>${esc(x)}</li>`).join("")}${n > arr.length ? `<li>…and ${esc(n - arr.length)} more</li>` : ""}</ul></div>` : "";
  return `<h3>Scan history</h3>${(h.history || []).length ? h.history.map(x => {
    const sum = !x.ok ? '<span class="bad">failed: ' + esc(x.error) + "</span>" : x.first ? esc(x.items) + " items (first scan)" : `${esc(x.watched_n)} newly watched · ${esc(x.added_n)} new · ${esc(x.removed_n)} removed`;
    const jf = [["px", "Plex"], ["jf", "Jellyfin"], ["em", "Emby"], ["si", "Silo"]].map(([k, n]) =>   // 0.8.13: every server after the first
      x.ok && x[k] ? ` · ${esc(n)}: ${esc(x[k].matched)} also on another server, ${esc(x[k].added)} only on ${esc(n)}` : "").join("");
    const trig = { auto: "automatic", tautulli: "a title not in the library yet was watched (Tautulli)", tracearr: "a title not in the library yet was watched (Tracearr)", upgrade: "after the update", "fix match": "after Fix match" }[x.trigger] || "manual";
    return `<details style="border-top:1px solid var(--line);padding:9px 0"><summary style="cursor:pointer">${esc(fmtWhen(x.at))} · ${esc(trig)} · ${sum}${jf}</summary>${x.ok && !x.first ? list("Newly watched", x.watched, x.watched_n) + list("New", x.added, x.added_n) + list("Removed", x.removed, x.removed_n) : ""}</details>`;
  }).join("") : '<p class="note">No scans yet.</p>'}`;
}
/* 0.8.13: which media servers a scan reads (automatic and manual). Shown with two or more set up; the ones left out
   keep what their last scan found, so a library shared by every server is read once. */
function scanServersHTML(s) {
  const ready = SERVER_IDS.filter(id => (s[id] || {}).configured), chosen = s.schedule.servers || [];
  if (ready.length < 2) return "";
  const on = id => !chosen.length || chosen.includes(id);
  return srow("Media servers to read", ["For the automatic and the manual scan.", "A server left out keeps what its last scan found: when every server points at the same files, reading one is enough."],
    `<span class="srvchk">${ready.map(id => `<label class="chk"><input type="checkbox" data-scansrv="${esc(id)}" ${esc(on(id) ? "checked" : "")}> ${esc(SERVER_NAMES[id])}</label>`).join("")}</span>`);
}
/* 0.8.13: the media servers in the library: the primary one, every server whose titles are in the library
   (read at the scans, left out, or no longer set up) with Forget for the ones not read, and Start the library again. */
function libServersHTML(s) {
  const L = s.library || {}, kept = L.kept || {}, names = L.names || SERVER_NAMES;
  const ids = SERVER_IDS.filter(id => kept[id] || (s[id] || {}).configured).sort((a, b) => (b === L.primary) - (a === L.primary));
  if (!ids.length) return "";
  const when = at => at ? new Date(at).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "";
  const row = id => {
    const k = kept[id], set = (s[id] || {}).configured, n = k ? Number(k.titles).toLocaleString() : "";
    const state = !set ? `Its ${esc(n)} movies and shows stay until you forget them`
      : k && !k.read ? `Left out of the scans · last read ${esc(when(k.at))}, ${esc(n)} movies and shows kept`
      : `Read at every scan${k ? " · " + esc(n) + " movies and shows" : ""}`;
    return `<div class="srow libsrv"><img src="${esc(svcIconSrc(id))}" alt=""><div class="t"><b>${esc(names[id] || id)}</b>${id === L.primary ? ' <span class="pill on">Primary</span>' : ""}${!set ? ' <span class="pill warn">No longer set up</span>' : ""}<div class="small muted">${state}</div></div>
      ${k && !k.read ? `<button class="btn-g btn-d" data-forget="${esc(id)}" data-n="${esc(n)}">Forget</button>` : ""}</div>`;
  };
  return `<div class="panel" style="margin-top:20px" id="libsrvbox"><h3>Media servers in the library</h3><p class="note">Every server set up adds its titles. A title on several servers is one title, with a button for each.</p>
    ${srow("First server", ["Its details are shown first.", "Title, plot and dates come from here when a title is on more than one server. Applies at the next scan."], `<select id="lib-primary">${ids.map(id => `<option value="${esc(id)}" ${esc(id === L.primary ? "selected" : "")}>${esc(names[id] || id)}</option>`).join("")}</select>`)}
    <div style="margin-top:6px">${ids.map(row).join("")}</div>
    ${srow("Start the library again", "Reads every server from scratch. The titles kept from servers no longer set up go. Your reviews, notes and lists stay.", '<button class="btn-g btn-d" id="lib-restart">Start again…</button>')}</div>`;
}
function libServersWire(s) {
  const box = $("libsrvbox"); if (!box) return;
  const sch = s.schedule, names = (s.library || {}).names || SERVER_NAMES;
  $("lib-primary").onchange = async () => {
    const r = await api("/api/settings/schedule", { enabled: sch.enabled, mode: sch.mode, cron: sch.cron, include_episodes: sch.include_episodes, primary: $("lib-primary").value });
    toast(r.ok ? "Saved · applies at the next scan" : r.msg, !r.ok); if (r.ok) setLibrary(); else if ($("lib-primary")) $("lib-primary").value = (s.library || {}).primary;   // what is saved, not what was picked
  };
  box.querySelectorAll("[data-forget]").forEach(b => b.onclick = async () => {
    const id = b.dataset.forget, n = names[id] || id;
    // ask() escapes its text
    if (!await ask("Forget " + n + "? Its " + b.dataset.n + " movies and shows leave the library at the scan that starts now (titles also on another server stay, without the " + n + " button). Your reviews, notes and lists stay, and come back if the titles come back.", "Forget " + n, true)) return;
    const r = await api("/api/library/forget", { server: id, confirm: true });
    toast(r.ok ? n + " forgotten · scanning" : r.msg, !r.ok); if (r.ok) { poll(); setLibrary(); }
  });
  $("lib-restart").onclick = async () => {
    if (!await ask("Start the library again? Every server set up is read from scratch (a few minutes); the titles kept from servers no longer set up go. Your reviews, notes, lists and plays stay.", "Start again", true)) return;
    const r = await api("/api/library/restart", { confirm: "restart" });
    toast(r.ok ? "Reading every server again" : r.msg, !r.ok); if (r.ok) poll();
  };
}
async function refreshScanHistory() {
  const box = $("scanhist"); if (!box) return;
  const h = await api("/api/scan-history");
  if (box.isConnected && h && h.history) box.innerHTML = scanHistoryHTML(h);
}
async function setLibrary() {
  const [s, h] = await Promise.all([api("/api/settings"), api("/api/scan-history")]);
  if (!setHere("library", "artwork")) return;
  const sch = s.schedule, mb = (s.images.bytes / 1048576).toFixed(1), prev = s.images.prev_sources || [];
  // 0.8.17: label | control rows; switches and the frequency save at once, the cron text has its own Save
  const modes = Object.keys(MODES).filter(k => k !== "cron" || s.cron_available);
  const short = { "1h": "1 h", "6h": "6 h", "12h": "12 h", "24h": "24 h", cron: "Custom" };
  const back = typedKept();   // pagestate.js
  sbox().innerHTML = `<div class="cols2"><div><div class="panel"><h3>Automatic scan</h3><p class="note">Reads the library on a schedule to pick up new titles and what you watched.</p>
      ${srow("Automatic scan", sch.enabled ? "Next run: " + esc(fmtWhen(sch.next_run)) : "Off: scans only when you press Scan now", setTog("a-on", sch.enabled))}
      ${srow("How often", ["Or your own schedule, in cron form.", "Custom: minute hour day month weekday, in the server's time zone (" + esc(s.tz) + ")."], `<div class="seg" id="a-mode">${modes.map(k => `<span data-m="${esc(k)}" class="${esc(k === sch.mode ? "on" : "")}" title="${esc(MODES[k])}">${esc(short[k])}</span>`).join("")}</div>`)}
      <div id="a-cronbox" ${esc(sch.mode === "cron" ? "" : "hidden")}>${srow("Schedule", "minute hour day month weekday · " + esc(s.tz), `<input type="text" id="a-cron" value="${esc(sch.cron)}" placeholder="0 4 * * *" style="width:150px"><button class="btn-s" id="a-save">Save</button>`)}</div>
      ${srow("Single episodes", "Slower, needed for episode reviews.", setTog("a-ep", sch.include_episodes))}
      ${scanServersHTML(s)}
      ${srow("Scan now", "Last automatic run: " + esc(fmtWhen(sch.last_run)), '<button id="a-run">Scan now</button>')}<div class="msg" id="a-msg"></div></div>
    ${libServersHTML(s)}
    <div class="panel" style="margin-top:20px"><h3>Artwork sources <span class="info" data-tip="Plex, Jellyfin, Emby and Silo show your posters exactly as on that server, overlays from Kometa or similar tools included. TMDB gives the clean original posters (it needs a TMDB key). When the first source has no image, the next one is used.">i</span></h3>
      <p class="note">Where posters and backdrops come from, in order of preference. Changes apply to new images: clear the cache to refresh all of them.</p>
      <div id="srcs">${(s.images.sources || ["plex"]).filter(k => k in s.images.available).concat(Object.keys(s.images.available).filter(k => !(s.images.sources || []).includes(k))).map((k, i, arr) => {
        const on = (s.images.sources || []).includes(k);
        return `<div class="check srcrow" data-src="${k}"><span class="grip" tabindex="0" role="button" aria-label="${esc("Move " + s.images.available[k] + ": drag, or use the arrow keys")}" title="Drag to change the order">⠿</span><label class="chk" style="flex:1"><input type="checkbox" ${on ? "checked" : ""}> <b style="color:var(--text)">${esc(s.images.available[k])}</b></label></div>`; }).join("")}</div>
      <div class="lartfirst"><label class="tog"><input type="checkbox" id="src-lfirst" ${s.images.local_first !== false ? "checked" : ""}><i></i></label><div><b>Local images always first</b><div class="small muted">A title with its own image in the local folder shows it, whatever the order above. Off: the local folder is used in its place in the order, like the other sources.</div></div></div>
      <div class="row" style="margin-top:10px"><button id="src-save">Save order</button>${prev.length ? `<button class="btn-g" id="src-undo" title="Back to the previous order: its covers come back from the cache">Undo · back to ${esc(prev.map(x => ART_NAMES[x] || x).join(" then "))}</button>` : ""}<button class="btn-g btn-d" id="src-stop" hidden title="Stop downloading the posters: what was downloaded stays, the order stays as saved">Stop</button><span class="small muted">A media server gives artwork only for the titles it has: the next source fills the others.</span></div></div>
    <div class="panel" style="margin-top:20px" id="lartbox">${localArtHTML(s.images.localart)}</div>
    <div class="panel" style="margin-top:20px"><h3>Artwork cache</h3><p class="note">Posters, backdrops and cast photos are downloaded once, resized, and kept on the server. When Plex gets a new poster (for example after Kometa changes an overlay) the new one is downloaded at the next scan. Unused images are removed after the number of days below.</p>
      ${srow("Stored", "", `<span>${esc(s.images.files)} images · ${esc(mb)} MB</span>`)}
      ${srow("Keep unused images", "Then they are removed.", `<input type="number" id="i-days" value="${esc(s.images.keep_days)}" min="7" style="width:80px"> days <button class="btn-s" id="i-save">Save</button>`)}
      ${srow("Clear cache", "Every poster is downloaded again, in the background.", '<button class="btn-g btn-d" id="i-clear">Clear cache</button>')}</div></div>
    <div class="panel" id="fdpanel"></div><div class="panel" id="scanhist">${scanHistoryHTML(h)}</div></div>`;
  back();
  filedeletePanel();   // serverwatch.js (0.8.10): Delete from title pages
  libServersWire(s);
  const mode = () => ($("a-mode").querySelector(".on") || {}).dataset?.m || "24h";
  const scanBack = () => {   // not saved: the switches go back to what is saved (a schedule being typed stays)
    if (!$("a-on")) return;
    ["a-on", "a-ep"].forEach(id => { $(id).checked = $(id).defaultChecked; });
    document.querySelectorAll("[data-scansrv]").forEach(x => { x.checked = x.defaultChecked; });
    if (mode() === "cron") return;
    $("a-mode").querySelectorAll("[data-m]").forEach(x => x.classList.toggle("on", x.dataset.m === sch.mode));
    $("a-cronbox").hidden = sch.mode !== "cron";
  };
  const saveScan = async () => { const srv = [...document.querySelectorAll("[data-scansrv]")];
    if (srv.length && !srv.some(x => x.checked)) { $("a-msg").textContent = "Choose at least one media server"; return; }
    const r = await api("/api/settings/schedule", Object.assign({ enabled: $("a-on").checked, mode: mode(), cron: $("a-cron").value, include_episodes: $("a-ep").checked },
      srv.length ? { servers: srv.filter(x => x.checked).map(x => x.dataset.scansrv) } : {})); if (!r.ok) { if ($("a-msg")) $("a-msg").textContent = r.msg || "Could not save"; else toast(r.msg || "Could not save", true); scanBack(); return; } toast("Saved"); setLibrary(); };
  $("a-mode").onclick = e => { const m = e.target.closest("[data-m]"); if (!m) return;
    $("a-mode").querySelectorAll("[data-m]").forEach(x => x.classList.toggle("on", x === m));
    $("a-cronbox").hidden = m.dataset.m !== "cron";
    if (m.dataset.m !== "cron") saveScan(); else $("a-cron").focus(); };
  $("a-save").onclick = saveScan;
  ["a-on", "a-ep"].forEach(id => { $(id).onchange = saveScan; });
  document.querySelectorAll("[data-scansrv]").forEach(x => { x.onchange = saveScan; });
  $("a-run").onclick = startScan;
  $("i-save").onclick = async () => { const r = await api("/api/settings/images", { keep_days: Number($("i-days").value) }); toast(r.ok ? "Saved" : r.msg, !r.ok); };
  dragOrder($("srcs"), "[data-src]");   // 0.8.12: the order by drag and drop on the ⠿ handle (arrow keys too)
  $("src-save").onclick = async () => {
    const order = [...$("srcs").querySelectorAll("[data-src]")].filter(r => r.querySelector("input").checked).map(r => r.dataset.src);
    if (order.join() !== (s.images.sources || []).join() && !await ask("Changing the source downloads new posters for your whole library. It runs in the background and can take a few minutes (progress at the top); the app stays usable and shows the old posters meanwhile. Continue?", "Save and download")) return;
    const r = await api("/api/settings/images", { sources: order }); toast(r.ok ? (r.refresh ? "Artwork sources saved · updating posters in the background" : "Artwork sources saved") : r.msg, !r.ok);
    if (r.refresh) poll();
    if (r.ok && r.prev) setLibrary();   // Undo appears
  };
  $("src-stop").onclick = async () => {
    $("src-stop").disabled = true;   // the downloads under way end first (a few seconds)
    const r = await api("/api/settings/images", { stop: true });
    toast(r.ok ? "Stopping the artwork refresh · the posters already downloaded stay" : r.msg, !r.ok); poll();
  };
  if ($("src-undo")) $("src-undo").onclick = async () => {
    const r = await api("/api/settings/images", { undo: true });
    toast(r.ok ? "Artwork sources back to " + r.sources.map(x => ART_NAMES[x] || x).join(" then ") + " · covers from the cache" : r.msg, !r.ok);
    setLibrary(); poll();
  };
  artButtons();
  $("src-lfirst").onchange = async e => {
    const r = await api("/api/settings/images", { local_first: e.target.checked });
    toast(r.ok ? (r.local_first ? "Local images always first" : "Local images in the order of the sources") : r.msg, !r.ok);
    if (!r.ok) e.target.checked = !e.target.checked;
  };
  localArtWire();
  $("i-clear").onclick = async () => {
    if (!await ask("Delete every cached image and download the posters again? It runs in the background and can take a few minutes (progress at the top); the app stays usable." + (prev.length ? " Undo of the artwork sources will then download the previous covers again." : ""), "Delete and download", true)) return;
    const r = await api("/api/settings/images", { clear: true, refresh: true });
    toast(r.ok ? plural(r.removed, "image") + " removed · downloading again in the background" : r.msg, !r.ok); setLibrary(); poll();
  };
}
const ART_NAMES = { plex: "Plex", jellyfin: "Jellyfin", emby: "Emby", silo: "Silo", tmdb: "TMDB", local: "Local folder" };
/* 0.8.4: Local artwork, what /data/artwork holds; the names shown are the admin's own folder names */
function localArtHTML(st) {
  st = st || { folders: 0, matched: 0, images: 0, unmatched: [], at: 0, folder: "/data/artwork", max_mb: 10 };
  const miss = st.unmatched || [], big = st.large || [];
  return `<h3>Local artwork <span class="info" data-tip="Your own posters, backdrops, season posters and episode images. The folder is read again after every library scan; Rescan reads it now.">i</span></h3>
    <p class="note">Put your own images in <code>${esc(st.folder)}</code>, one folder per title. JPEG, PNG or WebP, up to ${esc(st.max_mb)} MB each, used as they are. Posters of about 1000×1500 and backdrops of 1920×1080, under 1 MB each, load fastest.</p>
    <div class="lartst"><div><b>${esc(st.matched)}</b><small>titles matched</small></div><div><b>${esc(st.images)}</b><small>images used</small></div><div class="${miss.length ? "warn" : ""}"><b>${esc(miss.length)}</b><small>not used</small></div></div>
    ${srow("Rescan the folder", "Last read: " + esc(st.at ? fmtWhen(st.at * 1000) : "not yet"), '<button id="lart-scan">Rescan the folder</button>')}
    ${miss.length ? `<details class="lartd" open><summary>Not used (${esc(miss.length)})</summary><ul class="lartmiss">${miss.map(m => `<li><code>${esc(m.name)}</code><small>${esc(m.why)}</small></li>`).join("")}</ul></details>` : ""}
    ${big.length ? `<details class="lartd"><summary>Large files (${esc(big.length)})</summary><p class="note" style="margin:6px 0 0">Used, but slower to load: a smaller file (under 1 MB) makes the library faster.</p><ul class="lartmiss">${big.map(m => `<li><code>${esc(m.name)}</code><small>${esc(m.mb)} MB</small></li>`).join("")}</ul></details>` : ""}
    <details class="lartd"><summary>Names that always work</summary>
      <div class="lartree"><div>artwork/</div><div class="l1">Dune (2021)/ <i>title and year · or Dune, tt1160419, tmdb-438631, Dune (2021) {tmdb-438631}</i></div><div class="l2">poster.jpg <i>the poster</i></div><div class="l2">background.jpg <i>the backdrop (also fanart.jpg, backdrop.jpg)</i></div>
        <div class="l1">Shōgun (2024) [tt2788316]/</div><div class="l2">poster.png</div><div class="l2">Season01.jpg <i>a season poster (also Season 1.jpg, season01-poster.jpg; Season00 or Specials)</i></div><div class="l2">S01E03.jpg <i>an episode image</i></div>
        <div class="l1">Frieren (2023)/ <i>anime the same way</i></div></div>
      <p class="note" style="margin:8px 0 0">Letters, accents and punctuation do not need to match exactly (Shogun = Shōgun). When two titles share a name, add the year or an IMDb / TMDB id. Kometa asset folders work as they are.</p></details>`;
}
function localArtWire() {
  const b = $("lart-scan"); if (!b) return;
  b.onclick = async () => {
    b.disabled = true;
    const r = await api("/api/settings/localart/rescan", {});
    if (!r.ok) { toast(r.msg || "Could not read the folder", true); b.disabled = false; return; }
    toast("Local artwork read · " + plural(r.images, "image") + " for " + plural(r.matched, "title"));
    $("lartbox").innerHTML = localArtHTML(r); localArtWire();
  };
}
/* Stop shows only while a refresh runs: called by poll() too, so it appears and goes away on its own.
   It comes last in the row: when it goes away no other button moves under the pointer. */
function artButtons() {
  const b = $("src-stop"); if (!b) return;
  b.hidden = ((STATE.art || {}).status) !== "running";
  if (b.hidden) b.disabled = false;
}

/* 0.8.12: rows reordered by dragging their ⠿ handle in one go, to any place: the row lifts while held and
   follows the pointer, the others slide out of its way (FLIP). The pointer is followed on the window, so moving the row
   in the page never drops the drag. With the keyboard: focus the handle and use ↑ / ↓. */
function dragOrder(list, rowSel) {
  if (!list) return;
  const rows = () => [...list.querySelectorAll(rowSel)];
  const slide = (change, skip) => {   // the rows that move glide from their old place to the new one
    const before = new Map(rows().map(r => [r, r.offsetTop]));
    change();
    rows().forEach(r => {
      const d = before.get(r) - r.offsetTop; if (r === skip || !d) return;
      r.style.transition = "none"; r.style.transform = `translateY(${d}px)`;
      void r.offsetHeight;   // apply the old place first, then let it glide
      r.style.transition = "transform .2s cubic-bezier(.2,.7,.3,1)"; r.style.transform = "";
    });
  };
  list.onpointerdown = e => {
    const grip = e.target.closest(".grip"); if (!grip || e.button) return;
    e.preventDefault();
    const row = grip.closest(rowSel), y0 = e.clientY / ZF(), top0 = row.offsetTop;
    row.classList.add("dragging");
    const move = ev => {
      const dy = ev.clientY / ZF() - y0, mid = top0 + dy + row.offsetHeight / 2;
      const others = rows().filter(r => r !== row);
      const after = others.find(r => mid < r.offsetTop + r.offsetHeight / 2);
      if (after ? row.nextElementSibling !== after : list.lastElementChild !== row) slide(() => { if (after) after.before(row); else list.appendChild(row); }, row);
      row.style.translate = `0 ${dy - (row.offsetTop - top0)}px`;
    };
    const up = () => {
      window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); window.removeEventListener("pointercancel", up);
      row.classList.add("dropping"); row.classList.remove("dragging"); row.style.translate = "";
      setTimeout(() => row.classList.remove("dropping"), 220);
    };
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", up); window.addEventListener("pointercancel", up);
  };
  list.onkeydown = e => {
    const grip = e.target.closest(".grip"); if (!grip || (e.key !== "ArrowUp" && e.key !== "ArrowDown")) return;
    e.preventDefault();
    const row = grip.closest(rowSel), sib = e.key === "ArrowUp" ? row.previousElementSibling : row.nextElementSibling;
    if (sib) { slide(() => { if (e.key === "ArrowUp") sib.before(row); else sib.after(row); }); grip.focus(); }
  };
}
