/* ======================================================================
   SETTINGS › INTEGRATIONS (moved out of app.js in 0.7.4): tiles that open a drawer, test before saving, the Model
   menu (also used by Your own keys in assistant.js). Uses app.js helpers at call time (api, esc, sbox, collect,
   secretField, saveIntegrations, wireClear, confirmAuth, ask...), so it loads before app.js.
   ====================================================================== */
const INTEG = [
  { group: "Media servers", items: [
    { id: "plex", name: "Plex", color: "#e5a00d", desc: "Library, artwork, cast, watched", uses: "The library and its posters, cast and watched marks; To review; the “Plex” buttons; your own Plex account in My servers", help: "int-plex",
      fields: [["val", "plex_url", "Server address", "http://192.168.1.10:32400"], ["val", "plex_web_url", "Address for the “Plex” buttons (optional)", "Empty: the server address"], ["sec", "plex_token", "Plex token", "Any title › Get Info › View XML"]] },
    { id: "jellyfin", name: "Jellyfin", color: "#aa5cc3", desc: "Library, artwork, cast", uses: "The library and its posters, cast and watched marks; To review; the “Jellyfin” buttons; your own account in My servers", help: "int-jellyfin",
      fields: [["val", "jellyfin_url", "Server address", "http://192.168.1.10:8096"], ["val", "jellyfin_web_url", "Address for the “Jellyfin” buttons (optional)", "Empty: the server address"], ["sec", "jellyfin_key", "API key", "Jellyfin › Dashboard › API Keys"]] },
    { id: "emby", name: "Emby", color: "#52b54b", desc: "Library, artwork, cast · Experimental", uses: "The library and its posters, cast and watched marks; To review; the “Emby” buttons; your own account in My servers", help: "int-emby",
      fields: [["val", "emby_url", "Server address", "http://192.168.1.10:8096"], ["val", "emby_web_url", "Address for the “Emby” buttons (optional)", "Empty: the server address"], ["sec", "emby_key", "API key", "Emby › Settings › Advanced › API Keys"]] },
    { id: "silo", name: "Silo", color: "#2f6fde", desc: "Library, artwork, cast", uses: "The library and its posters, cast and watched marks; To review; the “Silo” buttons; your own account in My servers; Silo plays read by Tracearr", help: "int-silo",
      how: { title: "The API key to make in Silo", steps: ["As an admin: **Admin › Sign-in & Security › API Keys › Create Key**.", "Choose **Selected scopes**, not Full access.",
        "Tick only **admin:monitor:read** (the titles and the plays) and **libraries:read** (the names of the libraries).", "Create it and copy it here: Silo shows it once, and its scopes cannot be changed later."],
        note: "One key for the whole server. For ratings, watched marks and the watchlist each user then links their own account (My servers › Link Silo), which makes them a key of their own: turn on **Let users create API keys** in Silo for that." },
      fields: [["val", "silo_url", "Server address", "http://192.168.1.10:8090"], ["val", "silo_web_url", "Address your users open Silo at (for the “Silo” buttons and Link Silo)", "https://silo.example.com"], ["sec", "silo_key", "API key", "Silo › Admin › API Keys"]] }] },
  { group: "Activity & metadata", items: [
    { id: "tautulli", name: "Tautulli", color: "#e57d28", desc: "Every viewing, for Stats", uses: "Stats and Watch time (every play, rewatches included); To review dates; last watched; Library care (Plex)", help: "int-tautulli",
      fields: [["val", "tautulli_url", "Address", "http://192.168.1.10:8181"], ["sec", "tautulli_key", "API key", "Tautulli › Settings › Web Interface"]] },
    { id: "tracearr", name: "Tracearr", color: "#7c5cff", desc: "Every viewing on Plex, Jellyfin, Emby and Silo, account alerts", uses: "Stats and Watch time on Plex, Jellyfin, Emby and Silo; To review dates; last watched; Library care; people in Settings › Users; account alerts", help: "int-tracearr",
      fields: [["val", "tracearr_url", "Address", "http://192.168.1.10:3000"], ["sec", "tracearr_key", "API key", "Settings › Data & API (trr_pub_…)"]] },
    { id: "tmdb", name: "TMDB", color: "#01b4e4", desc: "Airing status, clean posters, release dates", uses: "Calendar, Coming up and Soon in theaters; airing status; clean posters; collections; people and filmographies; Discover and titles added by hand", help: "int-tmdb",
      fields: [["sec", "tmdb_key", "API key or read token", "themoviedb.org › Settings › API"]] },
    { id: "mdblist", name: "MDBList", color: "#4c7cf3", desc: "IMDb, Rotten Tomatoes, Metacritic, Letterboxd, Trakt ratings", uses: "The audience ratings (IMDb, Rotten Tomatoes, Metacritic, Letterboxd, Trakt) on posters, title pages, Sort and custom filters", help: "int-mdblist",
      fields: [["sec", "mdblist_key", "API key (free: 1,000 requests a day)", "mdblist.com › Preferences › API key"]] },
    { id: "omdb", name: "OMDb", color: "#c9a227", desc: "Awards, and a second source for ratings", uses: "The awards on title pages and in the custom filters; the IMDb, Rotten Tomatoes and Metacritic ratings, plot and genres when MDBList, the media servers and TMDB have none", help: "int-omdb",
      fields: [["sec", "omdb_key", "API key (free: 1,000 requests a day)", "omdbapi.com › API Key"]] },
    { id: "mal", name: "MyAnimeList", color: "#2e51a2", desc: "Anime scores, MAL buttons, franchises", uses: "Anime scores and the MyAnimeList buttons; anime franchises; anime in Discover when AniList does not answer", help: "int-mal",
      fields: [["sec", "mal_client_id", "Client ID (optional: without it Jikan is used)", "Paste the Client ID"]] },
    { id: "trakt", name: "Trakt", color: "#ed1c24", desc: "Public Trakt lists and watchlists for Requests", uses: "Public Trakt lists and watchlists in Requests", help: "int-trakt",
      fields: [["sec", "trakt_client_id", "Client ID of a free Trakt app", "trakt.tv › Settings › Your API Apps"]] }] },
  { group: "Automation", items: [
    { id: "radarr", name: "Radarr", color: "#ffc230", desc: "Movie releases", uses: "Movie release dates; adding movies from Soon in theaters, collections and Discover; file details and trailers on title pages", help: "int-arr",
      fields: [["val", "radarr_url", "Address", "http://192.168.1.10:7878"], ["sec", "radarr_key", "API key", "Radarr › Settings › General"]] },
    { id: "sonarr", name: "Sonarr", color: "#35c5f4", desc: "New episodes", uses: "Next episodes of the shows you follow; adding series from franchises and Discover; file details on title pages", help: "int-arr",
      fields: [["val", "sonarr_url", "Address", "http://192.168.1.10:8989"], ["sec", "sonarr_key", "API key", "Sonarr › Settings › General"]] }] },
  { group: "AI assistants (optional)", note: "Only for “Generate here” in the editor. Copying the prompt into a web chat needs none of this.", items: [
    { id: "anthropic", name: "Anthropic", color: "#d97757", desc: "Claude models", uses: "“Generate here” in the review editor (your own assistant settings choose the provider)", help: "ai",
      fields: [["sec", "anthropic_key", "API key", "console.anthropic.com"], ["val", "anthropic_model", "Model", "claude-sonnet-5-5"]] },
    { id: "openai", name: "OpenAI", color: "#10a37f", desc: "GPT models", uses: "“Generate here” in the review editor (your own assistant settings choose the provider)", help: "ai",
      fields: [["sec", "openai_key", "API key", "platform.openai.com"], ["val", "openai_model", "Model", "Model name"]] },
    { id: "gemini", name: "Gemini", color: "#4285f4", desc: "Google models", uses: "“Generate here” in the review editor (your own assistant settings choose the provider)", help: "ai",
      fields: [["sec", "gemini_key", "API key", "aistudio.google.com"], ["val", "gemini_model", "Model", "Model name"]] },
    { id: "compatible", name: "Compatible", color: "#64748b", desc: "OpenRouter, Ollama, Groq, Mistral…", uses: "“Generate here” in the review editor (your own assistant settings choose the provider)", help: "ai",
      fields: [["val", "compatible_url", "Base address", "https://openrouter.ai/api/v1"], ["val", "compatible_model", "Model", "Model name"], ["sec", "compatible_key", "API key (if needed)", "Paste the key"]] }] }
];
let integOpen = "";
/* 0.8.10: the viewing history comes from Tautulli or Tracearr, never both (the same choice in both drawers).
   0.8.13: Reviewarr records plays itself; Tautulli or Tracearr are read as well ("Also read"), or nothing else. */
function watchSourceHTML(s) {
  const cur = s.watch_source || "none";
  const opt = (v, name, sub, on) => `<label class="wsrc ${esc(cur === v ? "on" : "")}"><input type="radio" name="wsrc" value="${esc(v)}" ${esc(cur === v ? "checked" : "")} ${esc(on ? "" : "disabled")}><span><b>${esc(name)}</b><small>${esc(on ? sub : "not set up")}</small></span></label>`;
  return `<h4>Also read the viewing history of</h4><div class="wsrcs">${opt("none", "Nothing else", "Reviewarr's own plays only", true)}${opt("tautulli", "Tautulli", "Plex only", s.tautulli.enabled)}${opt("tracearr", "Tracearr", "Plex, Jellyfin, Emby and Silo", s.tracearr.enabled)}</div>
    <p class="small muted" style="margin-top:6px">Reviewarr records plays itself (Settings › Viewing history). Tracearr or Tautulli add the plays from before Reviewarr was there; Tracearr also gives account alerts and new accounts. A play found in both counts once. Changing it clears the plays read from the other one (Reviewarr's own stay).</p>`;
}
function tracearrHTML(s) {
  const t = s.tracearr, used = s.watch_source === "tracearr";
  const srv = (t.servers || []).map(x => `<div class="trsrv"><span>${esc(x.name || x.type)}</span><span class="small muted">${esc((SERVER_NAMES[x.type] || x.type) + (x.version ? " " + x.version : ""))}</span><span class="small ${esc(x.status === "up" ? "okline" : x.historical ? "muted" : "badline")}">${esc(x.historical ? "historical" : x.status === "up" ? "● up" : "● " + x.status + (x.reason ? " (" + x.reason + ")" : ""))}</span></div>`).join("");
  if (!used) return srv ? `<h4>Servers</h4>${srv}` : "";
  return `<div class="kv" style="margin-top:14px"><span>Plays stored</span><span>${esc((t.plays || 0).toLocaleString())}</span><span>Last sync</span><span>${esc(fmtWhen(t.last_sync))}</span>${t.version ? `<span>Tracearr</span><span>${esc(t.version)}</span>` : ""}</div>
    ${srv ? `<h4>Servers</h4>${srv}` : ""}
    <div class="grid2" style="margin-top:10px"><div><span class="fl">Whose history (admins, by default)</span><select id="tr-user" style="width:100%"><option value="">All people</option>${(t.users || []).map(u => `<option value="${esc(u.id)}" ${t.user_id === u.id ? "selected" : ""}>${esc(u.name)}</option>`).join("")}</select></div>
    <div><span class="fl">&nbsp;</span><label class="chk"><input type="checkbox" id="tr-scan" ${esc(t.scan_on_new ? "checked" : "")}> Update a title as soon as somebody finishes it</label>
    <label class="chk"><input type="checkbox" id="tr-alerts" ${esc(t.alerts_notify ? "checked" : "")}> Tell admins about each new High account alert</label></div></div>
    <div class="row" style="margin-top:10px"><button id="tr-cfg">Save options</button><button id="tr-sync">Sync now</button><button class="btn-g" id="tr-full">Full resync</button></div>`;
}
function wireWatchSource(s) {
  document.querySelectorAll('input[name="wsrc"]').forEach(r => r.onchange = async () => {
    const name = { tracearr: "Tracearr", tautulli: "Tautulli", none: "" }[r.value];
    const q = name ? "Also read the viewing history of " + name + "? The plays read from the other one are cleared and " + name + "'s whole history is read (a few minutes). Reviewarr's own plays stay."
      : "Read nothing else? The plays read from Tautulli or Tracearr are cleared; Reviewarr's own plays stay.";
    if (!await ask(q, name ? "Use " + name : "Nothing else")) { setIntegrations(); return; }
    const res = await api("/api/watch/source", { source: r.value });
    toast(res.ok ? (name ? "Also reading " + name + " (now)" : "Only Reviewarr's own plays") : res.msg, !res.ok); setIntegrations();
  });
  const m = (t, k) => { const e = $("dr-msg"); if (e) { e.textContent = t; e.className = "tmsg " + (k || ""); } };
  if ($("tr-cfg")) $("tr-cfg").onclick = async () => { const r = await api("/api/tracearr/config", { user_id: $("tr-user").value, scan_on_new: $("tr-scan").checked, alerts_notify: $("tr-alerts").checked }); m(r.ok ? "Options saved." : r.msg, r.ok ? "ok" : "bad"); };
  if ($("tr-sync")) $("tr-sync").onclick = async () => { const r = await api("/api/tracearr/sync", {}); m(r.ok ? "Syncing in the background." : r.msg, r.ok ? "ok" : "bad"); };
  if ($("tr-full")) $("tr-full").onclick = async () => { const r = await api("/api/tracearr/sync", { full: true }); m(r.ok ? "Full resync started in the background." : r.msg, r.ok ? "ok" : "bad"); };
}
/* official logos (static/icons), a coloured initial for services without one */
const SVC_ICONS = ["plex", "jellyfin", "emby", "silo", "tautulli", "tracearr", "tmdb", "radarr", "sonarr", "anthropic", "openai", "gemini", "discord", "telegram", "ntfy", "mal", "trakt", "mdblist", "omdb", "compatible"];
function svcIcon(id, name, color) {
  return SVC_ICONS.includes(id) ? `<span class="lg logo"><img src="${esc(svcIconSrc(id))}" alt=""></span>` : `<span class="lg" style="background:${color || "#64748b"}">${esc((name || "?")[0])}</span>`;
}
function integState(s, id) {
  const sec = s.secrets || {}, vals = { plex_url: s.plex.url, plex_web_url: s.plex.web_url, jellyfin_url: s.jellyfin.url, jellyfin_web_url: s.jellyfin.web_url, emby_url: (s.emby || {}).url, emby_web_url: (s.emby || {}).web_url, silo_url: (s.silo || {}).url, silo_web_url: (s.silo || {}).web_url, tautulli_url: s.tautulli.url, tracearr_url: s.tracearr.url, radarr_url: s.arr.radarr.url, sonarr_url: s.arr.sonarr.url,
    anthropic_model: s.ai.anthropic.model, openai_model: s.ai.openai.model, gemini_model: s.ai.gemini.model, compatible_url: s.compatible.url, compatible_model: s.ai.compatible.model };
  const err = { tautulli: s.tautulli.error, tracearr: s.tracearr.error, tmdb: s.tmdb.error, mdblist: (s.mdblist || {}).error, omdb: (s.omdb || {}).error, radarr: s.arr.radarr.error, sonarr: s.arr.sonarr.error }[id] || "";
  const keyName = { plex: "plex_token", jellyfin: "jellyfin_key", emby: "emby_key", silo: "silo_key", tautulli: "tautulli_key", tracearr: "tracearr_key", tmdb: "tmdb_key", mdblist: "mdblist_key", omdb: "omdb_key", trakt: "trakt_client_id", radarr: "radarr_key", sonarr: "sonarr_key", anthropic: "anthropic_key", openai: "openai_key", gemini: "gemini_key", compatible: "compatible_key", mal: "mal_client_id" }[id];
  if (id === "mal") return { vals, on: true, err: (s.mal || {}).error || "", status: sec.mal_client_id ? "ok" : "jikan" };
  const on = id === "compatible" ? !!(vals.compatible_url && vals.compatible_model) : id === "plex" ? !!s.plex.configured : id === "jellyfin" ? !!s.jellyfin.configured : id === "emby" ? !!(s.emby || {}).configured : id === "silo" ? !!(s.silo || {}).configured : !!sec[keyName];
  return { vals, on, err, status: err && on ? "err" : on ? "ok" : "no" };
}
/* 0.8.17: opening or closing a service redraws from what was read last (no wait for the server); a
   save, or opening the tab, reads the settings again */
let integS = null;
async function setIntegrations(cached) {
  const gen = setGen, s = cached && integS ? integS : await api("/api/settings");
  integS = s;
  if (gen !== setGen || !setTab || setTab.k !== "integrations" || !sbox()) return;   // 0.8.13: another tab opened meanwhile (settings.js)
  const tile = it => { const st = integState(s, it.id);
    return `<div class="tile ${esc(integOpen === it.id ? "open" : "")}" data-tile="${esc(it.id)}">${svcIcon(it.id, it.name, it.color)}<div style="min-width:0"><b>${esc(it.name)}</b><small>${esc(it.desc)}</small></div>
      <span class="st2 ${esc(st.status === "jikan" ? "ok" : st.status)}">${st.status === "jikan" ? "● Jikan" : st.status === "ok" ? "● Connected" : st.status === "err" ? "● Problem" : "Not set"}</span></div>`; };
  sbox().innerHTML = integMapHTML(s) + `<p class="note">Click a service to set it up. <b>Test</b> checks what you typed before anything is saved. Keys are encrypted on the server and never shown again.</p>` +
    INTEG.map(g => `<div class="igroup"><h3>${esc(g.group)}</h3>${g.note ? `<p class="note" style="margin-top:-4px">${esc(g.note)}</p>` : ""}<div class="tiles">${g.items.map(tile).join("")}${g.items.some(i => i.id === integOpen) ? drawerHTML(s, g.items.find(i => i.id === integOpen)) : ""}</div></div>`).join("");
  sbox().onclick = e => {
    if (integMapClick(e)) return;   // integmap.js (0.8.17): What works here
    const t = e.target.closest("[data-tile]");
    if (t) { integOpen = integOpen === t.dataset.tile ? "" : t.dataset.tile; setIntegrations(true); return; }
  };
  if (integOpen) { wireDrawer(s, INTEG.flatMap(g => g.items).find(i => i.id === integOpen)); integTip(); }
}
/* the drawer's tip points at the middle of the open tile (offsets: page px, right under the zoom of big screens) */
function integTip() {
  const d = $("drawer"), t = document.querySelector(".tile.open");
  if (!d || !t) return;
  const room = d.parentElement.clientWidth - d.offsetWidth;   // under its own tile, as far as the page allows
  d.style.marginLeft = Math.max(0, Math.min(room, t.offsetLeft - d.parentElement.offsetLeft + t.offsetWidth / 2 - d.offsetWidth / 2)) + "px";
  d.style.setProperty("--ax", Math.max(16, t.offsetLeft - d.offsetLeft + t.offsetWidth / 2 - 6) + "px");
}
/* a click outside the open service closes it (not on a tile, a window of the app, or a notice) */
document.addEventListener("pointerdown", e => {
  if (!integOpen || !$("drawer") || !e.target.isConnected) return;
  if (e.target.closest("#drawer, [data-tile], #modal, .toast, .tmenu, select")) return;
  integOpen = "";
  if (!e.target.closest("#stabs2, #lpopen, nav, a[href]")) setIntegrations(true);   // a click that opens another page draws nothing here
});
window.addEventListener("resize", () => { if (integOpen) integTip(); });
/* 0.8.19: how to make the key, right where it is typed (here and in the first setup); **bold** in the texts above */
function keyHowHTML(it) {
  if (!it || !it.how) return "";
  const b = t => t.split("**").map((p, n) => (n % 2 ? `<b>${esc(p)}</b>` : esc(p))).join("");
  return `<div class="keyhow"><h4>${esc(it.how.title)}</h4><ol>${it.how.steps.map(x => `<li>${b(x)}</li>`).join("")}</ol><p>${b(it.how.note)}</p></div>`;
}
function drawerHTML(s, it) {
  const st = integState(s, it.id), src = s.secrets || {};
  const fields = it.fields.map(([kind, name, label, ph]) => kind === "sec"
    ? `<div>${secretField(name, label, src[name] || "", ph)}</div>`
    : AI_IDS.includes(it.id) && name.endsWith("_model") ? modelField(name, label, ph, st.vals[name])
    : `<div><span class="fl">${esc(label)}</span><input type="text" data-val="${name}" value="${esc(st.vals[name] || "")}" placeholder="${esc(ph)}"></div>`).join("");
  let extra = "";
  if (it.id === "tracearr" && s.tracearr.enabled) extra = watchSourceHTML(s) + tracearrHTML(s);
  if (it.id === "tautulli" && s.tautulli.enabled) {
    const t = s.tautulli;
    extra = watchSourceHTML(s) + `<div class="kv" style="margin-top:14px"><span>Plays stored</span><span>${esc(t.plays.toLocaleString())}</span><span>Last sync</span><span>${esc(fmtWhen(t.last_sync))}</span></div>
      <div class="grid2" style="margin-top:10px"><div><span class="fl">Whose history</span><select id="tt-user" style="width:100%"><option value="">All users</option>${(t.users || []).map(u => `<option value="${esc(u.id)}" ${String(t.user_id) === String(u.id) ? "selected" : ""}>${esc(u.name)}</option>`).join("")}</select></div>
      <div><span class="fl">&nbsp;</span><label class="chk"><input type="checkbox" id="tt-scan" ${esc(t.scan_on_new ? "checked" : "")}> Update a title as soon as somebody finishes it</label></div></div>
      <div class="row" style="margin-top:10px"><button id="tt-cfg">Save options</button><button id="tt-sync">Sync now</button><button class="btn-g" id="tt-full">Full resync</button></div>`;
  }
  if (it.id === "mal") extra = `<div class="malwiz"><div class="mode2"><span class="dot2 ${esc(src.mal_client_id ? "ok" : "")}"></span><span>${src.mal_client_id ? "<b>Using the official MyAnimeList API.</b>" : "<b>Now using Jikan</b> (no setup, slower, less reliable). Add a Client ID to use the official MyAnimeList API: the guide shows how, step by step."}</span></div>
      <h4>Matching</h4><p class="small muted" style="margin-top:0">Anime are matched to MyAnimeList with the public ID table used by Kometa (TVDB season → MAL entry), then by title and year. A wrong match can be changed on the title page.</p>
      <div class="mstats" id="malstats"><span class="small muted">Loading…</span></div><div id="malprog" style="margin-top:10px"></div><div class="row" style="margin-top:10px"><button id="mal-run" title="Matches what is new and tries the not found again (your own matches stay)">Match now</button><button class="btn-g" id="mal-all" title="Forgets every automatic match and makes them all again (your own matches stay)">Match everything again</button></div></div>`;
  if ((it.id === "radarr" || it.id === "sonarr") && s.arr[it.id].configured) extra = `<h4>Adding ${esc(it.id === "radarr" ? "movies" : "series")}</h4><p class="note" style="margin-top:0">${it.id === "radarr" ? "From Soon in theaters, collections and franchises, a movie can be added to Radarr (monitored)." : "From anime franchises (and more pages later), a series can be added to Sonarr (all seasons monitored, anime as anime series)."} Reviewarr never changes or deletes what is already there.</p>
      <div class="grid2"><div><span class="fl">Who can add</span><input type="hidden" id="rx-who" value="admin"><div class="small" style="padding-top:6px">Only admins; the other users request (<a class="score" href="#/settings/users">Settings › Users › Discover</a>)</div></div>
      <div><span class="fl">Default quality profile</span><select id="rx-p" style="width:100%"><option>Loading…</option></select></div>
      <div><span class="fl">Default root folder</span><select id="rx-r" style="width:100%"><option>Loading…</option></select></div>
      <div><span class="fl">&nbsp;</span><label class="chk"><input type="checkbox" id="rx-s"> Start searching as soon as it is added</label></div></div>
      <div class="row" style="margin-top:10px"><button id="rx-save">Save options</button></div>`;
  if (["anthropic", "openai", "gemini", "compatible"].includes(it.id)) extra = `<h4>Other users</h4><label class="chk"><input type="checkbox" id="ai-share" ${s.ai_share ? "checked" : ""}> Share these AI keys with the other users</label>
      <p class="small muted" style="margin-top:4px">Off: only admins draft through the API; the others use the copy and paste way to a web chat. On: their drafts are billed to these keys.</p>
      <div id="ai-lim" ${esc(s.ai_share ? "" : "hidden")}><div class="row" style="margin-top:10px;gap:10px;align-items:center"><span class="small muted">At most</span><input type="number" id="ai-limit" value="${esc(s.ai_limit || 0)}" min="0" max="100000" style="width:90px"><span class="small muted">drafts a month for each user, with the shared keys (0 = no limit)</span></div>
      <div class="small dim" style="margin-top:6px">${esc(aiMonthLine(s))}</div></div>`;
  if (it.id === "tmdb" && s.tmdb.key) extra =`<div class="kv" style="margin-top:14px"><span>Shows checked</span><span>${esc(s.tmdb.cached)}</span><span>Last update</span><span>${esc(fmtWhen(s.tmdb.last_run))}</span></div><div class="row" style="margin-top:10px"><button id="tm-run">Refresh now</button></div>`;
  // 0.8.11: fields on the left; what the service does once set up (or how to set it up) on the right
  // 0.8.12: then what it is used for in the app and one link to the guide
  const side = (extra ? extra + '<h4 style="margin-top:16px">Used by</h4>' : "<h4>Used by</h4>") + `<p class="small muted" style="margin:0 0 8px">${esc(it.uses || it.desc)}.</p><a class="learn" href="#/help/${esc(it.help)}">How to set it up, step by step →</a>`;
  /* 0.9.0: the window is as wide as what it holds: one column of fields, two when there are three, and a narrower right
     part where it only tells what the service is for */
  const size = (it.fields.length > 2 ? "f2 " : "") + ((!extra && !it.how) || it.id === "tmdb" ? "slim" : "");
  return `<div class="drawer i1" id="drawer" data-size="${esc(size)}"><div class="drmain"><h3 style="margin:0">${esc(it.name)}</h3><p class="small muted" style="margin:2px 0 0">${esc(it.desc)}</p>
    <div class="grid2" style="margin-top:12px">${fields}</div>
    <div class="row" style="margin-top:16px"><button class="btest" id="dr-test">Test</button><button class="btn-p" id="dr-save">Save</button><button class="btn-g" id="dr-close">Close</button></div>
    <div class="tmsg ${esc(st.err ? "bad" : "")}" id="dr-msg">${st.err ? "Last problem: " + esc(st.err) : ""}</div></div><div class="drright"><div class="drside">${side}</div>${keyHowHTML(it)}</div></div>`;
}
/* 0.6.5: the Model of an AI service is picked from the models the provider offers now (read by the server with the
   key; only names come back). "Other" or a failed read leaves the text field, as before. */
const AI_IDS = ["anthropic", "openai", "gemini", "compatible"], MDL_OTHER = "__other__";
function modelField(name, label, ph, val) {
  return `<div><span class="fl">${esc(label)}</span><div class="mdl"><select class="mdlsel" hidden aria-label="${esc(label)}"></select><input type="text" data-val="${esc(name)}" value="${esc(val || "")}" placeholder="${esc(ph)}" spellcheck="false">
    <button type="button" class="mdlr" title="Read the list of models again" aria-label="Read the list of models again">${ico("scan")}</button></div><small class="mdlh"></small></div>`;
}
function wireModels(box, it, s, own) {   // own (0.7.4): {body(), stored} for a user's own key in assistant.js
  const sel = box.querySelector(".mdlsel"), inp = box.querySelector(".mdl input"), hint = box.querySelector(".mdlh");
  if (!sel || !inp) return;
  const say = (t, bad) => { hint.textContent = t; hint.className = "mdlh " + (bad ? "bad" : "muted"); };
  const typed = () => { sel.hidden = true; inp.hidden = false; };
  const load = async auto => {
    say("Reading the models…");
    const url = own ? "/api/me/ai/models" : "/api/integrations/models", form = () => own ? own.body() : Object.assign({ service: it.id }, collect(box));
    let r = await api(url, form());
    if (r.reauth) {   // the stored key would go to a new address: confirm it is you (never on its own)
      if (auto) { say("Press the arrows to read the models from the new address."); return; }
      const c = await confirmAuth("Reading the models with the stored key on a new address");
      r = c ? await api(url, Object.assign(form(), c)) : { ok: false, msg: "Not confirmed" };
    }
    if (!box.isConnected) return;
    if (!r.ok || !(r.models || []).length) { typed(); say((r.msg || "Could not read the list of models.") + (r.msg && /Type the name/.test(r.msg) ? "" : " Type the name of the model."), true); return; }
    const list = r.models, cur = inp.value.trim(), def = it.id === "anthropic" ? inp.placeholder : "";
    const known = list.some(m => m.id === cur);
    sel.innerHTML = (cur && !known ? `<option value="${esc(cur)}">${esc(cur)} (saved, not in the list)</option>` : "") +
      list.map(m => `<option value="${esc(m.id)}">${esc(m.name ? m.name + " · " + m.id : m.id)}</option>`).join("") +
      `<option value="${MDL_OTHER}">Other (type the name)…</option>`;
    const pick = cur || (list.some(m => m.id === def) ? def : list[0].id);
    sel.value = pick; inp.value = pick; sel.hidden = false; inp.hidden = true;
    say(plural(list.length, "model") + " from " + it.name + (it.id === "anthropic" ? ", newest first" : ""));
  };
  sel.onchange = () => {
    if (sel.value === MDL_OTHER) { inp.hidden = false; inp.value = ""; inp.focus(); }
    else { inp.hidden = true; inp.value = sel.value; }
    inp.dispatchEvent(new Event("input"));   // a new model means a new test
  };
  box.querySelector(".mdlr").onclick = () => load(false);
  box._models = load;
  const stored = own ? own.stored : it.id === "compatible" ? !!s.compatible.url : !!(s.secrets || {})[it.id + "_key"];
  if (stored) load(true);
}
// 0.7.4: "This month: anna 4, marco 51 (limit reached)" under the monthly limit
function aiMonthLine(s) {
  const rows = Object.entries(s.ai_month || {}).sort((x, y) => y[1] - x[1]);
  if (!rows.length) return "No drafts with the shared keys this month. A user's own keys never count.";
  return "This month: " + rows.map(([u, n]) => u + " " + n + (s.ai_limit && n >= s.ai_limit ? " (limit reached)" : "")).join(", ") + ". A user's own keys never count.";
}
function wireDrawer(s, it) {
  const box = $("drawer"); if (!box) return;
  if (AI_IDS.includes(it.id)) wireModels(box, it, s);
  wireClear(box, setIntegrations);
  const msg = (t, cls) => {   // the window may be closed, or another service's: a refusal is said anyway
    const m = box.isConnected && $("dr-msg");
    if (m) { m.textContent = t; m.className = "tmsg " + (cls || ""); } else if (cls === "bad") toast(it.name + ": " + t, true);
  };
  $("dr-test").onclick = async () => {
    const b = $("dr-test"); b.className = "btest"; b.textContent = "Testing…"; b.disabled = true;
    let r = await api("/api/integrations/test", Object.assign({ service: it.id }, collect(box)));
    if (r.reauth) {   // the stored key would go to a new address: confirm it is you
      const c = await confirmAuth("Testing the stored key on a new address");
      r = c ? await api("/api/integrations/test", Object.assign({ service: it.id }, collect(box), c)) : { ok: false, msg: "Not confirmed" };
    }
    b.disabled = false; b.className = "btest " + (r.ok ? "ok" : "bad"); b.textContent = r.ok ? "✓ Works" : "✗ Failed · retry";
    msg(r.msg || "", r.ok ? "ok" : "bad");
    if (r.ok && box._models) box._models(true);   // a key that works: its models fill the menu
  };
  $("dr-save").onclick = () => rqOnce($("dr-save"), async () => {
    let confirmed = {};
    let r = await api("/api/settings/integrations", collect(box));
    if (r.reauth) {
      const c = await confirmAuth("Sending the stored key to a new address");
      confirmed = c || {};
      r = c ? await api("/api/settings/integrations", Object.assign(collect(box), c)) : { ok: false, msg: "Not confirmed" };
    }
    if (r.need === "silo_same") {   // Silo has no identity of its own: only who runs it knows
      const same = await ask("Is the new address the same Silo server, only moved? The linked accounts and the viewing history stay.", "Same server");
      const other = !same && await ask("Is it another Silo server? The Silo links of every user are removed and the history recorded from the old one is set aside: on a new server the same account numbers belong to other people.", "Another server", true);
      r = same || other ? await api("/api/settings/integrations", Object.assign(collect(box), confirmed, { silo_same: !!same })) : { ok: false, msg: "Not saved" };
    }
    if (!r.ok) { msg(r.msg || "Could not save", "bad"); return; }
    toast(it.name + " saved"); poll();
    if (box.isConnected || !integOpen) setIntegrations();   // not over what is being typed for another service
  });
  $("dr-close").onclick = () => { integOpen = ""; setIntegrations(true); };
  // a changed field means a new test: the old ✓ / ✗ goes away
  box.querySelectorAll("input").forEach(i => i.addEventListener("input", () => { const b = $("dr-test"); b.className = "btest"; b.textContent = "Test"; msg(""); }));
  wireWatchSource(s);
  if ($("tt-cfg")) $("tt-cfg").onclick = async () => { const r = await api("/api/tautulli/config", { user_id: $("tt-user").value, scan_on_new: $("tt-scan").checked }); msg(r.ok ? "Options saved." : r.msg, r.ok ? "ok" : "bad"); };
  if ($("tt-sync")) $("tt-sync").onclick = async () => { const r = await api("/api/tautulli/sync", {}); msg(r.ok ? "Syncing in the background." : r.msg, r.ok ? "ok" : "bad"); };
  if ($("tt-full")) $("tt-full").onclick = async () => { const r = await api("/api/tautulli/sync", { full: true }); msg(r.ok ? "Full resync started in the background." : r.msg, r.ok ? "ok" : "bad"); };
  if ($("ai-share")) $("ai-share").onchange = async e => { const r = await api("/api/settings/ai-share", { share: e.target.checked }); toast(r.ok ? (r.share ? "AI keys shared with the other users" : "AI keys no longer shared") : r.msg, !r.ok); if (r.ok) { s.ai_share = r.share; if ($("ai-lim")) $("ai-lim").hidden = !r.share; } else e.target.checked = !!s.ai_share; };
  if ($("ai-limit")) $("ai-limit").onchange = async e => {   // 0.7.4: the monthly limit, saved as soon as it changes
    const r = await api("/api/settings/ai-share", { limit: e.target.value });
    toast(r.ok ? (r.limit ? "At most " + plural(r.limit, "draft") + " a month for each user" : "No monthly limit") : r.msg, !r.ok);
    if (r.ok) { s.ai_limit = r.limit; e.target.closest("#ai-lim").querySelector(".dim").textContent = aiMonthLine(s); }
  };
  if ($("tm-run")) $("tm-run").onclick = async () => { const r = await api("/api/tmdb/refresh", {}); msg(r.ok ? "Refreshing in the background." : r.msg, r.ok ? "ok" : "bad"); };
  if ($("malstats")) {
    let timer = null;
    const show = st => { const b = $("malstats"); if (!b) return;
      if (st.total === undefined) { clearTimeout(timer); timer = setTimeout(() => api("/api/mal/status").then(show), 10000); return; }   // one look that failed: what is there stays
      const doneN = st.matched + st.missing, pct = st.total ? Math.round(100 * doneN / st.total) : 0;
      const phase = { matching: "Matching titles", scores: "Reading scores", franchises: "Building franchises" }[st.phase] || "Waiting for the next round";
      const work = st.running || st.todo > 0 || st.franchise_todo > 0;
      b.innerHTML = `<div><b>${esc(st.matched)}</b><small>matched</small></div><div class="${esc(st.missing ? "warn" : "")}"><b>${esc(st.missing)}</b><small>not found</small></div><div><b>${esc(st.manual)}</b><small>set by hand</small></div><div><b>${esc(st.todo)}</b><small>still to match</small></div><div><b>${esc(st.franchises)}</b><small>franchises${esc(st.franchise_todo ? " · " + st.franchise_todo + " to build" : "")}</small></div>`;
      $("malprog").innerHTML = (work ? `<div class="mprog"><i style="width:${st.todo ? pct : 100}%"></i></div><small class="muted">${esc(phase)}${st.todo ? ` · ${esc(doneN)} of ${esc(st.total)} titles` : st.franchise_todo ? ` · ${esc(st.franchise_todo)} franchises to build` : ""}${st.source === "jikan" ? " · slower with Jikan" : ""}</small>` : "") +
        (st.error ? `<div class="small bad" style="margin-top:6px">${esc(st.error)}</div>` : "") +
        (st.missing || st.manual ? `<div class="row" style="margin-top:10px;gap:8px">${st.missing ? `<button class="btn-s" id="mal-nf">Show the ${esc(st.missing)} not found</button><button class="btn-g btn-s" id="mal-retry" title="Forget the not found (never your own matches) and try again with every strategy">Try them again</button>` : ""}${st.manual ? `<button class="btn-g btn-s" id="mal-man">Set by hand (${esc(st.manual)})</button>` : ""}</div><div id="malnf"></div>` : "");
      if ($("mal-nf")) $("mal-nf").onclick = showNotFound;
      if ($("mal-man")) $("mal-man").onclick = showManual;
      if ($("mal-retry")) $("mal-retry").onclick = async () => { const r = await api("/api/mal/retry", {}); toast(r.ok ? plural(r.count, "title") + " will be tried again" : r.msg, !r.ok); api("/api/mal/status").then(show); };
      clearTimeout(timer);
      if (work && $("malstats")) timer = setTimeout(() => api("/api/mal/status").then(show), 3000);
    };
    // the not found, grouped by show; Fix opens the same search as on the title page
    const showNotFound = async () => {
      const r = await api("/api/mal/not-found"), box = $("malnf"); if (!box) return;
      const groups = {};
      (r.items || []).forEach(x => { (groups[x.show] = groups[x.show] || []).push(x); });
      box.innerHTML = `<div class="nflist">${Object.keys(groups).map(g => `<div class="nfg"><b>${esc(g)}</b><div class="chips">${groups[g].map(x => `<span class="chip" data-nf="${esc(x.key)}">${esc(x.level === "season" ? "Season " + x.season : x.level === "movie" ? "Movie" + (x.year ? " " + x.year : "") : "Show")} · Fix</span>`).join("")}<span class="chip nfno" data-nfno="${esc(groups[g].map(x => x.key).join("|"))}" title="Not anime, or MyAnimeList has no entry: it leaves this list">Not on MAL</span></div></div>`).join("")}</div>`;
      box.onclick = async e => {
        const no = e.target.closest("[data-nfno]");
        if (no) { let ok = true; for (const k of no.dataset.nfno.split("|")) ok = ok && await took("/api/mal/match", { key: k, mal: 0 }); if (ok) toast("Marked as not on MyAnimeList"); api("/api/mal/status").then(show); showNotFound(); return; }
        const c = e.target.closest("[data-nf]"); if (!c) return; const x = r.items.find(i => i.key === c.dataset.nf); malFixModal(x, () => { api("/api/mal/status").then(show); showNotFound(); });
      };
    };
    // matches set by hand, each with Undo (back to automatic)
    const showManual = async () => {
      const r = await api("/api/mal/manual"), box = $("malnf"); if (!box) return;
      box.innerHTML = `<div class="nflist">${(r.items || []).map(x => `<div class="nfg"><b>${esc(x.label)}</b><div class="chips"><span class="small muted" style="align-self:center">${x.mal ? "→ " + esc(x.mal_title || "MAL " + x.mal) : "Not on MAL"}</span><span class="chip" data-undo="${esc(x.key)}" title="Forget your choice: Reviewarr matches it again by itself">↺ Back to automatic</span></div></div>`).join("") || '<div class="small muted">Nothing set by hand.</div>'}</div>`;
      box.onclick = async e => { const c = e.target.closest("[data-undo]"); if (!c) return; if (!await took("/api/mal/match", { key: c.dataset.undo, reset: true })) return; toast("Back to automatic"); api("/api/mal/status").then(show); showManual(); };
    };
    api("/api/mal/status").then(show);
    const run = async all => {
      if (all && !await ask("Match the whole anime library again? Every automatic match is made again from the start (your own matches stay). With Jikan it can take a long time.", "Match again")) return;
      $("mal-run").disabled = $("mal-all").disabled = true;
      const r = await api("/api/mal/run", all ? { all: true } : {});
      if (!box.isConnected || !$("mal-run")) return;
      $("mal-run").disabled = $("mal-all").disabled = false;
      if (!r.ok) { $("malprog").innerHTML = `<div class="small bad">${esc(r.msg || "MyAnimeList cannot be reached")}</div>`; return; }
      toast(r.running ? "Already running" : all ? plural(r.count || 0, "match", "matches") + " will be made again" : r.count ? plural(r.count, "not found title") + " tried again" : "Checking for new titles");
      setTimeout(() => api("/api/mal/status").then(show), 800);
    };
    $("mal-run").onclick = () => run(false);
    $("mal-all").onclick = () => run(true);
  }
  if ($("rx-save")) {
    api("/api/" + it.id + "/options").then(o => {
      if (!box.isConnected) return;
      if (!o.ok) {   // 0.9.9: nothing to choose from: Save stays off, so the quality and the folder already saved are kept
        $("rx-p").innerHTML = $("rx-r").innerHTML = `<option>${esc(it.name)} cannot be reached</option>`;
        $("rx-p").disabled = $("rx-r").disabled = true; return;
      }
      $("rx-save").disabled = false;
      $("rx-s").checked = o.search;   // 0.8.7: only admins add (who stays "admin")
      $("rx-p").innerHTML = o.profiles.map(p => `<option value="${esc(p.id)}" ${esc(p.id === o.profile ? "selected" : "")}>${esc(p.name)}</option>`).join("");
      $("rx-r").innerHTML = o.roots.map(r => `<option value="${esc(r.path)}" ${esc(r.path === o.root ? "selected" : "")}>${esc(r.path)}</option>`).join("");
    });
    $("rx-save").disabled = true;   // until the choices are read
    $("rx-save").onclick = async () => {
      const r = await api("/api/" + it.id + "/add-settings", { who: $("rx-who").value, profile: Number($("rx-p").value) || 0, root: $("rx-r").value, search: $("rx-s").checked });
      msg(r.ok ? "Options saved." : r.msg, r.ok ? "ok" : "bad");
    };
  }
  box.scrollIntoView({ block: "nearest", behavior: "smooth" });
}
