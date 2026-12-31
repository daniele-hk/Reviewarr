/* ======================================================================
   SETTINGS › VIEWING HISTORY (0.8.13): its own tab. Every user: the History
   list of their own plays. Admins: recording (moved here from Library), the import of Tracearr's or Tautulli's plays
   (who is who, double confirmation, undo) and the History of anyone or everybody. Uses app.js / settings.js helpers
   at call time (api, esc, sbox, modal, ask, toast, isAdmin, setGen).
   ====================================================================== */
/* 0.8.13: the viewing history Reviewarr records itself: on / off, each server's state, the plays kept. */
function playHistoryHTML(s) {
  const h = s.history || {}, names = (s.library || {}).names || SERVER_NAMES, ids = Object.keys(h.servers || {});
  const how = { history: "From %s's own playback history", both: "What is playing now, and %s's history for older plays", live: "What is playing now. %s keeps no history of its own: plays made while Reviewarr is off are missed. Tracearr, or the Playback Reporting plugin installed on the server, keeps them" };
  const row = id => {
    const x = h.servers[id], n = names[id] || id;
    const st = !h.record ? '<span class="small muted">off</span>' : x.ok === false ? '<span class="small badline">● stopped</span>' : '<span class="small okline">● recording</span>';
    const sub = x.ok === false && x.error ? x.error : how[x.how].replace("%s", n) + (x.last_play ? " · last play " + fmtWhen(x.last_play) : "");
    return `<div class="srow libsrv"><img src="${esc(svcIconSrc(id))}" alt=""><div class="t"><b>${esc(n)}</b><div class="small muted">${esc(sub)}</div></div>${st}</div>`;
  };
  const also = { tracearr: "Tracearr (older plays and account alerts)", tautulli: "Tautulli (older plays)" }[s.watch_source] || "Nothing else";
  return `<div class="panel" style="margin-top:20px" id="playhist"><h3>Viewing history</h3><p class="note">Every play on your media servers, recorded by Reviewarr: who watched, when, how long, on which device, direct play or transcode.</p>
    <div class="lartfirst"><label class="tog"><input type="checkbox" id="ph-on" ${esc(h.record ? "checked" : "")}><i></i></label><div><b>Record plays</b><div class="small muted">Watches what is playing about every 45 seconds and keeps each play when it ends. Each person sees only their own, through their linked account.</div></div></div>
    ${ids.length ? `<div style="margin-top:8px">${ids.map(row).join("")}</div>` : '<p class="small muted">Set up a media server first.</p>'}
    <div class="kv" style="margin-top:10px"><span>Plays recorded</span><span>${esc(Number(h.plays || 0).toLocaleString())}${h.since ? " · since " + esc(fmtWhen(h.since)) : ""}</span><span>Also read</span><span>${esc(also)}</span>${(h.check || []).map(x => `<span>${esc(x.source)}</span><span>${esc(Number(x.counted).toLocaleString())} counted in Stats of ${esc(Number(x.plays).toLocaleString())}${x.dups ? " · " + esc(Number(x.dups).toLocaleString()) + " counted once with the other app's copy" : ""}${x.last ? " · last " + esc(fmtWhen(x.last)) : ""}</span>`).join("")}</div></div>`;
}
function playHistoryWire() {
  if (!$("ph-on")) return;
  $("ph-on").onchange = async e => {
    const r = await api("/api/settings/history", { record: e.target.checked });
    toast(r.ok ? (e.target.checked ? "Recording plays" : "Plays no longer recorded (the ones kept stay)") : r.msg, !r.ok); setHistory();
  };
}
/* Settings › Viewing history: the tab (every user sees their own History; admins also recording, import and anyone) */
let histAsk = 0, histWait = 0;   // the search: the last one asked, and the pause while typing
let histQ = { find: "", user: "", server: "", kind: "", state: "", page: 1, sort: "date", dir: "desc" };
async function setHistory() {
  const box = sbox(); if (!box) return;
  const admin = isAdmin(), gen = setGen;
  const [s, imp] = admin ? await Promise.all([api("/api/settings"), api("/api/history/import")]) : [null, null];
  if (gen !== setGen || !sbox()) return;
  if (admin && s.ok === false) return boxFailed(box, s.msg, setHistory);   // pagestate.js
  if (admin && !histQ.user) histQ.user = "all";
  box.innerHTML = (admin ? playHistoryHTML(s) + histImportHTML(s, imp) : "") +
    `<div class="panel" style="margin-top:20px" id="histbox"><h3>History</h3><p class="note">${esc(admin ? "Every play counted in Stats, newest first. Pick a person, or All people for everybody in one list." : "Every play of yours counted in Stats, newest first.")}</p><div id="histlist"><div class="small muted">Loading…</div></div></div>`;
  if (admin) { playHistoryWire(); histImportWire(imp); }
  histLoad();
}
function histImportHTML(s, imp) {
  const name = { tracearr: "Tracearr", tautulli: "Tautulli" }[s.watch_source];
  if (!name || !imp || !imp.ok || !imp.source) return "";
  const plays = (imp.people || []).reduce((n, p) => n + p.plays, 0);
  const first = Math.min(...(imp.people || []).map(p => p.first || Infinity));
  const head = imp.imported ? `${esc(Number(imp.imported).toLocaleString())} plays imported${imp.new ? " · " + esc(Number(imp.new).toLocaleString()) + " newer plays since: importing again adds only those" : " · nothing new since"}.`
    : `${esc(Number(plays).toLocaleString())} plays${isFinite(first) ? " from " + esc(new Date(first * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })) : ""}. Copy them into Reviewarr's own history, for the people who use Reviewarr. Then ${esc(name)} could be switched off.`;
  return `<div class="panel" style="margin-top:20px" id="histimp"><h3>Import ${esc(name)}'s history</h3><p class="note">${head}</p>
    <div class="row"><button id="hi-go" ${esc(plays ? "" : "disabled")}>${esc(imp.imported ? (imp.new ? "Import " + Number(imp.new).toLocaleString() : "Import again") : "Import…")}</button>${imp.imported ? '<button class="btn-g" id="hi-undo">Undo the import</button>' : ""}</div></div>`;
}
function histImportWire(imp) {
  if ($("hi-undo")) $("hi-undo").onclick = async () => {
    if (!await ask("Take out the " + Number(imp.imported).toLocaleString() + " imported plays? Stats, Watch time and the heatmap go back to the plays recorded by Reviewarr and read from " + (imp.source === "tautulli" ? "Tautulli" : "Tracearr") + ".", "Undo the import")) return;
    const r = await api("/api/history/import/undo", { confirm: true });
    toast(r.ok ? Number(r.removed).toLocaleString() + " imported plays taken out" : r.msg, !r.ok); setHistory();
  };
  if (!$("hi-go")) return;
  $("hi-go").onclick = () => histImportWho(imp);
}
function histImportWho(imp) {
  const name = imp.source === "tautulli" ? "Tautulli" : "Tracearr";
  const opts = sel => `<option value="">Don't import</option>` + imp.users.map(u => `<option value="${esc(u)}" ${esc(u === sel ? "selected" : "")}>${esc(u === ME.user ? "you (" + u + ")" : u)}</option>`).join("");
  modal(`<h3 style="margin-top:0">Import ${esc(name)}'s history · who is who</h3>
    <p class="note">Only the people set to a Reviewarr user are imported. The choice also links each person to that user in Settings › Users, for the plays that come later.</p>
    <table class="tbl"><tr><th>${esc(name)} person</th><th>Plays</th><th>Reviewarr user</th></tr>${imp.people.map(p => `<tr><td>${esc(p.name)}</td><td>${esc(Number(p.plays).toLocaleString())}</td><td><select data-hip="${esc(p.id)}">${opts(p.user)}</select></td></tr>`).join("")}</table>
    <div class="row" style="margin-top:12px"><span class="sp"></span><button class="btn-g" id="hi-x">Cancel</button><button class="btn-p" id="hi-next">Next</button></div>`);
  $("hi-x").onclick = closeModal;
  $("hi-next").onclick = () => {
    const map = {}; let n = 0; const who = new Set();
    document.querySelectorAll("[data-hip]").forEach(x => { if (x.value) { map[x.dataset.hip] = x.value; who.add(x.value); n += (imp.people.find(p => p.id === x.dataset.hip) || {}).plays || 0; } });
    if (!n) { toast("Choose a Reviewarr user for at least one person", true); return; }
    histImportConfirm(imp, name, map, n, [...who]);
  };
}
function histImportConfirm(imp, name, map, n, who) {
  modal(`<h3 style="margin-top:0">Import ${esc(name)}'s history</h3>
    <p class="note">Up to <b>${esc(Number(n).toLocaleString())}</b> plays for ${esc(who.join(", "))}. Plays Reviewarr recorded itself are not copied again: they already count.</p>
    <div class="note bad"><b>This changes the viewing history you see</b>: Stats, Watch time, the heatmap, To review dates and Library care will use these plays from now on, for each user above.</div>
    <label class="chk" style="margin-top:10px"><input type="checkbox" id="hi-stop"> <b>Then stop reading ${esc(name)}</b></label>
    <div class="small muted" style="margin-left:24px">Reviewarr goes on with its own history alone.${name === "Tracearr" ? " Account alerts and new accounts need Tracearr: they stop too." : ""}</div>
    <div class="row" style="margin-top:12px"><span class="sp"></span><button class="btn-g" id="hi-back">Back</button><button class="btn-p" id="hi-ok">Import…</button></div>`);
  $("hi-back").onclick = () => histImportWho(imp);
  $("hi-ok").onclick = () => {
    const stop = $("hi-stop").checked;
    modal(`<h3 style="margin-top:0">Sure?</h3><p class="note">The plays go into the viewing history of <b>${esc(who.join(", "))}</b>. ${esc(name)} itself does not change. You can take them out again later (Undo the import).${stop ? " Then " + esc(name) + " is no longer read." : ""}</p>
      <div class="row" style="margin-top:12px"><span class="sp"></span><button class="btn-g" id="hi-no">No, go back</button><button class="btn-p" id="hi-yes">Yes, import</button></div><div class="msg" id="hi-msg"></div>`);
    $("hi-no").onclick = () => histImportConfirm(imp, name, map, n, who);
    $("hi-yes").onclick = async () => {
      $("hi-yes").disabled = true; $("hi-msg").textContent = "Importing…";
      let r = await api("/api/history/import", { map, stop, confirm: true });
      if (r.need === "shared" && await ask(r.msg + ". Do they share that account?", "They share it")) r = await api("/api/history/import", { map, stop, confirm: true, shared: true });
      if (!r.ok) { if ($("hi-msg")) { $("hi-msg").textContent = r.msg || "Could not import"; $("hi-yes").disabled = false; } else toast("Not imported", true); return; }
      closeModal();
      toast(Number(r.imported).toLocaleString() + " plays imported" + (r.skipped ? " · " + Number(r.skipped).toLocaleString() + " were already in Reviewarr" : ""));
      setHistory();
    };
  };
}
/* the History list: one line per play, filters, pages, sortable date and duration; the quality shows the resolution on hover */
async function histLoad() {
  const box = $("histlist"); if (!box) return;
  const q = new URLSearchParams(Object.entries(histQ).filter(([, v]) => v !== "" && v != null));
  const ask = ++histAsk, j = await api("/api/history?" + q.toString());
  if (!box.isConnected || ask !== histAsk) return;   // a later search has been asked meanwhile
  if (j.ok === false) return boxFailed(box, j.msg, histLoad);   // never "No plays here yet"
  const typed = $("hq-find"), here = typed && document.activeElement === typed, find = here ? typed.value : histQ.find, at = here ? typed.selectionStart : 0;
  const admin = isAdmin();
  const sel = (id, cur, opts) => `<select id="${esc(id)}" aria-label="${esc(opts[0][1])}">${opts.map(([v, l]) => `<option value="${esc(v)}" ${esc(String(v) === String(cur) ? "selected" : "")}>${esc(l)}</option>`).join("")}</select>`;
  const people = admin ? `<select id="hq-user" aria-label="People">${histPickerOptions(j.people || [], histQ.user || "all", "All people")}</select>` : "";
  const filters = `<div class="row histf" style="gap:8px;flex-wrap:wrap;margin-bottom:8px"><input type="search" id="hq-find" maxlength="80" value="${esc(find)}" placeholder="Find a title" aria-label="Find a title">${people}${sel("hq-server", histQ.server, [["", "Every server"], ["plex", "Plex"], ["jellyfin", "Jellyfin"], ["emby", "Emby"], ["silo", "Silo"]])}${sel("hq-kind", histQ.kind, [["", "Movies and episodes"], ["movie", "Movies"], ["episode", "Episodes"]])}${sel("hq-state", histQ.state, [["", "Watched and abandoned"], ["watched", "Watched"], ["abandoned", "Abandoned"]])}</div>`;
  const arrow = k => histQ.sort === k ? (histQ.dir === "asc" ? " ↑" : " ↓") : "";
  const dur = s => s >= 3600 ? Math.floor(s / 3600) + "h " + Math.round((s % 3600) / 60) + "m" : s >= 60 ? Math.floor(s / 60) + "m " + (s % 60) + "s" : s + "s";
  // 0.8.13: the badge always says how it played; the pointer on it shows the file and what was sent ("4K HEVC → 1080p H264")
  const resLabel = v => { v = String(v || "").toLowerCase(); return v === "2160p" || v === "4k" ? "4K" : v === "sd" ? "SD" : v; };
  const side = (res, codec) => [resLabel(res), String(codec || "").toUpperCase()].filter(Boolean).join(" ");
  const quality = (r, words) => {
    const tc = r.decision === "transcode", src = side(r.src_res || (tc ? "" : r.resolution), r.vcodec), out = side(r.resolution, r.scodec);
    const tip = tc ? (src && out ? src + " → " + out : out || src || "Transcoded") : (src || out || "");
    const label = tc ? "Transcode" : r.decision === "direct stream" ? "Direct stream" : r.decision === "direct play" ? "Direct play" : "";
    if (words) return [label, tip].filter(Boolean).join(" · ") || "Not known";   // the phone has no pointer to rest on it
    if (!label) return tip ? `<span class="small muted" title="${esc("Not known whether it was transcoded")}">${esc(tip)}</span>` : '<span class="small muted">—</span>';
    return `<span class="hqual ${esc(tc ? "tc" : "dp")}" title="${esc(tip || label)}">${esc(label)}</span>`;
  };
  const ep = r => r.kind === "episode" ? [r.season_n != null && r.episode_n != null ? "S" + String(r.season_n).padStart(2, "0") + " E" + String(r.episode_n).padStart(2, "0") : "", r.episode].filter(Boolean).join(" · ") : (r.year || "");
  const bare = r => r.mark && !r.player;   // read from the server's own history
  const row = r => { const d = new Date(r.started * 1000);
    return `<tr><td>${esc(d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }))}<div class="small muted">${esc(d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }))}</div></td>
      ${admin ? `<td>${esc(r.user)}</td>` : ""}
      <td>${r.key ? `<a href="#/title/${esc(encodeURIComponent(r.key))}"><b>${esc(r.title)}</b></a>` : `<b>${esc(r.title)}</b>`} ${r.watched ? '<span class="hdone" title="Watched" aria-label="Watched">✓</span>' : '<span class="hstate" title="Stopped before the end">Abandoned</span>'}<div class="small muted">${esc(ep(r))}</div></td>
      <td><span title="${esc(bare(r) ? "The server's own history only says when it was watched: no device, and no real length" : "")}">${esc(bare(r) ? "From " + (r.server || "the server") + "’s history" : r.player)}</span><div class="small muted">${esc(r.platform)}</div></td><td>${esc(r.server)}</td><td>${quality(r)}</td><td>${esc(dur(r.duration))}<div class="small muted" title="The time added to the hours watched: pauses, and an evening already counted, are left out">${esc(Math.abs(r.duration - r.counts) >= 300 ? "counts " + (r.counts < 60 ? "0m" : dur(r.counts)) : "")}</div></td>
      <td><span class="hprog"><i style="width:${Number(r.percent) || 0}%"></i></span> ${esc(r.percent)}%</td></tr>`; };
  /* 0.9.5: on the phone one compact line per play, under its day; a tap opens the rest (version A of mockup v113) */
  let day = "";
  const line = r => {
    const d = new Date(r.started * 1000), on = d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }), byDay = histQ.sort === "date";
    const head = byDay && on !== day ? `<h4 class="lpgrp">${esc(on)}</h4>` : "";
    day = on;
    const from = bare(r) ? "From " + (r.server || "the server") + "’s history" : r.player, more = ep(r);
    const under = [byDay ? "" : on, d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }), admin ? r.user : "", from].filter(Boolean).join(" · ");
    const facts = [["Quality", quality(r, true)], ["Progress", r.percent + "%"], ["Device", r.platform], ["Counts", Math.abs(r.duration - r.counts) >= 300 ? (r.counts < 60 ? "0m" : dur(r.counts)) + " in the hours watched" : ""]].filter(x => x[1]);
    return `${head}<details class="hline"><summary><span class="hplay"><b>${esc(r.title)}</b>${r.watched ? '<span class="hdone" title="Watched" aria-label="Watched">✓</span>' : ` <span class="hstate">${esc(r.percent)}%</span>`}
      ${more ? `<small>${esc(more)}</small>` : ""}<small>${esc(under)}</small></span><span class="hlen">${esc(dur(r.duration))}<small>${esc(r.server)}</small></span></summary>
      <dl>${facts.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl>${r.key ? `<a class="btn btn-s" href="#/title/${esc(encodeURIComponent(r.key))}">Open the title</a>` : ""}</details>`;
  };
  const sorts = [["date", "Date"], ["duration", "Duration"]].map(([k, l]) => `<span role="button" tabindex="0" class="${esc(histQ.sort === k ? "on" : "")}" data-hsort="${esc(k)}">${esc(l + arrow(k))}</span>`).join("");
  const plays = j.rows && j.rows.length ? j.rows : [];
  const list = () => window.matchMedia("(max-width: 1100px)").matches || lpOn() ? `<div class="histsort"><span class="small muted">Sort by</span><div class="seg">${sorts}</div></div>${plays.map(line).join("")}` : `<div class="histwrap"><table class="tbl hist"><tr><th><a href="#" data-hsort="date">Date${esc(arrow("date"))}</a></th>${admin ? "<th>User</th>" : ""}<th>Title</th><th>Player</th><th>Server</th><th>Quality</th><th><a href="#" data-hsort="duration">Duration${esc(arrow("duration"))}</a></th><th>Progress</th></tr>${plays.map(row).join("")}</table></div>`;
  box.innerHTML = filters + (plays.length ? `${list()}
    <div class="row small" style="margin-top:8px;gap:12px;align-items:center"><span class="muted">${esc(Number(j.total).toLocaleString())} plays · page ${esc(j.page)} of ${esc(j.pages)}</span><span class="sp"></span><button class="btn-g btn-s" id="hq-prev" ${esc(j.page > 1 ? "" : "disabled")}>‹ Previous</button><button class="btn-g btn-s" id="hq-next" ${esc(j.page < j.pages ? "" : "disabled")}>Next ›</button></div>`
    : ![histQ.find, histQ.user, histQ.server, histQ.kind, histQ.state].some(Boolean) ? (isAdmin() || !(STATE.servers || []).length ? '<div class="empty">No plays yet. What is watched on the servers shows here from now on.</div>'
      : emptyGo("No plays yet. Link your account of the media server, and what you watch shows here from then on.", ["#/settings/media", "My servers"]))
    : `<div class="empty">${esc(histQ.find ? "No play of “" + histQ.find + "” here." : "No plays here yet.")}</div>`);
  const fi = $("hq-find");
  if (here) { fi.focus(); fi.setSelectionRange(at, at); }
  fi.oninput = () => { clearTimeout(histWait); histWait = setTimeout(() => { histQ.find = fi.value.trim(); histQ.page = 1; histLoad(); }, 300); };
  ["user", "server", "kind", "state"].forEach(k => { const el = $("hq-" + k); if (el) el.onchange = () => { histQ[k] = el.value; histQ.page = 1; histLoad(); }; });
  box.querySelectorAll("[data-hsort]").forEach(a => { a.onclick = e => { e.preventDefault(); const k = a.dataset.hsort;
    histQ.dir = histQ.sort === k && histQ.dir === "desc" ? "asc" : "desc"; histQ.sort = k; histQ.page = 1; histLoad(); }; });
  if ($("hq-prev")) $("hq-prev").onclick = () => { histQ.page = Math.max(1, j.page - 1); histLoad(); };
  if ($("hq-next")) $("hq-next").onclick = () => { histQ.page = j.page + 1; histLoad(); };
}

/* 0.8.13: "Plays of" in History (Stats: peoplePill in pillmenu.js): All, then each Reviewarr user (all their accounts), then the
   people of the servers without a Reviewarr account (admins only see this) */
function histPickerOptions(list, cur, allLabel = "All users") {
  const opt = p => `<option value="${esc(p.id)}" ${esc(String(p.id) === String(cur) ? "selected" : "")}>${esc(p.name + (p.where ? " · " + p.where : ""))}</option>`;
  const users = list.filter(p => p.group === "users"), others = list.filter(p => p.group !== "users");
  return `<option value="all" ${esc(cur === "all" ? "selected" : "")}>${esc(allLabel)}</option>` +
    (users.length ? `<optgroup label="Reviewarr users">${users.map(opt).join("")}</optgroup>` : "") +
    (others.length ? `<optgroup label="Other people (no Reviewarr account)">${others.map(opt).join("")}</optgroup>` : "");
}
/* 0.8.13: Settings › Users, each user's viewing history accounts (found by themselves, or given by hand) */
async function histAccountsFill() {
  const box = $("haccbox"); if (!box) return;
  box.innerHTML = '<h3>Viewing history accounts</h3><div class="small muted">Loading…</div>';
  const j = await api("/api/users/history-accounts");
  if (!box.isConnected) return;
  if (!j || !j.ok) { box.innerHTML = `<h3>Viewing history accounts</h3><p class="note bad">${esc((j && j.msg) || "Could not read the accounts")}</p>`; return; }
  const chip = (u, a) => `<span class="hchip" title="${esc(a.how === "added" ? "Given by hand" : a.how === "linked" ? "Linked person" : "Found by itself")}">${esc(a.name)}${a.where ? " · " + esc(a.where) : ""}${a.how === "added" ? `<button type="button" class="hchipx" data-haccx="${esc(u)}" data-hid="${esc(a.id)}" aria-label="Take away">✕</button>` : ""}</span>`;
  box.innerHTML = `<h3>Viewing history accounts</h3><p class="note">Every play of these accounts is the user's, in Stats, Watch time, the heatmap and the History. Most are found by themselves (their Tracearr or Tautulli person, its Plex account, the servers they linked); <b>+ Add an account</b> gives a user one more. An account belongs to one user only.</p>
    <table class="tbl">${Object.keys(j.users).map(u => `<tr><td style="width:140px"><b>${esc(u)}</b></td><td><div class="hchips">${(j.users[u] || []).map(a => chip(u, a)).join("") || '<span class="small muted">no account yet</span>'}</div></td><td class="haddc"><button type="button" class="hchip add" data-hadd="${esc(u)}">+ Add an account</button></td></tr>`).join("")}</table>`;
  document.querySelectorAll("[data-haccx]").forEach(b => { b.onclick = async () => {
    const r = await api("/api/users/history-accounts", { username: b.dataset.haccx, remove: b.dataset.hid });
    toast(r.ok ? "Account taken away" : r.msg, !r.ok); histAccountsFill(); }; });
  document.querySelectorAll("[data-hadd]").forEach(b => { b.onclick = () => {
    const u = b.dataset.hadd;
    if (!j.free.length) { modal(`<h3 style="margin-top:0">Add an account to ${esc(u)}</h3><p class="note">Every account with plays already belongs to a user: there is nothing to add. An account appears here once it has plays and Reviewarr could not match it to anyone (another server, another name).</p><div class="row" style="margin-top:12px"><span class="sp"></span><button class="btn-g" id="hf-x">Close</button></div>`); $("hf-x").onclick = closeModal; return; }
    modal(`<h3 style="margin-top:0">Add an account to ${esc(u)}</h3><p class="note">Accounts with plays that belong to no Reviewarr user yet. Their plays become ${esc(u)}'s in Stats, Watch time, the heatmap and the History.</p>
      <table class="tbl"><tr><th>Account</th><th>Where</th><th>Plays</th><th></th></tr>${j.free.map(f => `<tr><td>${esc(f.name)}</td><td>${esc(f.where)}</td><td>${esc(Number(f.plays).toLocaleString())}</td><td><button class="btn-s" data-hfree="${esc(f.id)}">Add</button></td></tr>`).join("")}</table>
      <div class="row" style="margin-top:12px"><span class="sp"></span><button class="btn-g" id="hf-x">Close</button></div>`);
    $("hf-x").onclick = closeModal;
    document.querySelectorAll("[data-hfree]").forEach(x => { x.onclick = async () => {
      const r = await api("/api/users/history-accounts", { username: u, add: x.dataset.hfree });
      toast(r.ok ? "Account added to " + u : r.msg, !r.ok); if (r.ok) { closeModal(); histAccountsFill(); } }; });
  }; });
}
