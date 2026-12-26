/* ======================================================================
   MEDIA HUB › SERVERS › NOW PLAYING (0.8.16): what the servers play right now,
   for the admins who own or run a media server, and only their own servers' streams (the server decides:
   /api/hub/nowplaying). Read from what the viewing history already looks at every 45 s; while open, read again
   every 15 s. Uses app.js / hubservers.js helpers at call time (api, esc, $, fmtN, plural, STATE).
   ====================================================================== */
let npServer = "all", npTimer = 0;
function nowRailLink(scope) {
  return STATE.nowplaying ? '<a href="#/discover/requests/nowplaying" class="' + esc(scope === "nowplaying" ? "on" : "") +
    '"><svg><use href="#f-bolt"/></svg>Now playing<span class="npcnt" id="npcnt" hidden></span></a>' : "";
}
const npClock = s => { s = Math.max(0, Math.round(s || 0)); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60;
  return (h ? h + ":" + String(m).padStart(2, "0") : String(m)) + ":" + String(x).padStart(2, "0"); };
const npQual = s => {
  const side = (r, c) => [r && r.toUpperCase(), c && c.toUpperCase()].filter(Boolean).join(" ");
  const a = side(s.src_res, s.vcodec), b = side(s.resolution, s.scodec);
  return s.decision === "transcode" && b && a !== b ? (a ? a + " → " : "") + b : (a || b);
};
function npCard(s) {
  const pct = s.runtime ? Math.min(100, Math.round(100 * s.pos / s.runtime)) : 0;
  const name = s.kind === "episode" ? (s.show || s.title) + (s.ep ? " · " + s.ep : "") : s.title;
  const link = s.kind === "episode" ? (s.key || s.show_key) : s.key, art = s.kind === "episode" ? (s.show_key || s.key) : s.key;
  const ends = !s.paused && s.runtime > s.pos ? new Date(Date.now() + (s.runtime - s.pos) * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";
  const dec = { "direct play": ["dp", "Direct play"], "direct stream": ["dp", "Direct stream"], transcode: ["tc", "Transcode"] }[s.decision] || ["", s.decision];
  // 0.8.16: Moonfin sends "Moonfin for Windows 3.1.1" and "Moonfin for Windows": a name once
  const names = [];   // [cleaned, shown]
  [s.device, s.player, STATE_NP.multi ? s.server_name : ""].forEach(x => {
    x = String(x || "").trim(); const k = x.toLowerCase().replace(/\s+v?\d[\d.]*$/, "").trim(); if (!k) return;
    const o = names.find(n => n[0] === k || n[0].startsWith(k) || k.startsWith(n[0]));
    if (!o) names.push([k, x]); else if (x.length < o[1].length) o[1] = x;   // the plainer name of the two
  });
  const where = names.map(n => n[1]).join(" · ");
  return `<div class="npc${esc(s.paused ? " paused" : "")}"><div class="npp">${art ? `<img src="/api/img/${esc(encodeURIComponent(art))}/poster" alt="" loading="lazy">` : ""}</div>
    <div class="npm"><b>${link ? `<a href="#/title/${esc(encodeURIComponent(link))}">${esc(name)}</a>` : esc(name)}</b>${s.kind === "episode" && s.title && s.show ? `<small class="muted">${esc(s.title)}</small>` : ""}
      <div class="npw"><b>${esc(s.user || "Someone")}</b>${where ? " · " + esc(where) : ""}</div>
</div>
    <div class="npq">${dec[1] ? `<span class="npb ${esc(dec[0])}">${esc(dec[1])}</span>` : ""}</div>
    <div class="npbar"><i style="width:${esc(String(pct))}%"></i></div><small class="npql">${esc(npQual(s))}</small>
    <div class="small muted npt">${s.paused ? ico("pause") + " paused at " : ""}${esc(npClock(s.pos))}${esc(s.runtime ? " of " + npClock(s.runtime) : "")}${esc(ends ? " · ends at " + ends : "")}</div></div>`;
}
const STATE_NP = { multi: false };
async function nowBody() {
  const j = await api("/api/hub/nowplaying").catch(() => null);
  if (!j || !j.ok) return `<div class="empty">${esc((j && j.msg) || "Could not read what is playing.")}</div>`;
  STATE_NP.multi = j.servers.length > 1;
  if (!j.servers.some(s => s.server === npServer)) npServer = "all";
  const list = j.streams.filter(s => npServer === "all" || s.server === npServer);
  const chips = j.servers.length > 1 ? [{ server: "all", name: "All servers" }].concat(j.servers).map(x =>
    `<button type="button" class="chip${esc(x.server === npServer ? " on" : "")}" data-npsrv="${esc(x.server)}">${esc(x.name)}</button>`).join("") : "";
  const ago = j.seen ? Math.max(0, Math.round(Date.now() / 1000 - j.seen)) : null;
  const head = `<div class="row" style="gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:6px"><b>Now playing</b>
    ${j.off ? "" : `<span class="nplive"><i></i>${esc(ago == null ? "live" : "live · updated " + plural(ago, "second") + " ago")}</span>`}<span class="sp"></span><span class="chips">${chips}</span></div>`;
  const cnt = $("npcnt"); if (cnt) { cnt.hidden = !j.streams.length; cnt.textContent = j.streams.length; }
  if (j.off) return head + emptyGo("Who is watching what shows here. The viewing history is switched off, and it is what looks at the servers: turn it on to use this page.", ["#/settings/history", "Viewing history"]);
  if (!list.length) return head + `<div class="empty">${esc("Nothing is playing right now.")}</div>`;
  const n = d => list.filter(s => d.includes(s.decision)).length;
  const kpi = `<div class="hkpi npk"><div><b>${esc(fmtN(list.length))}</b><small>${esc(list.length === 1 ? "stream" : "streams")}</small></div>
    <div><b>${esc(fmtN(n(["direct play", "direct stream"])))}</b><small>direct play or stream</small></div><div><b>${esc(fmtN(n(["transcode"])))}</b><small>transcode</small></div></div>`;
  return head + `<div class="panel">${kpi}${list.map(npCard).join("")}</div>`;
}
function nowWire() {
  const box = $("rcmain"); if (!box) return;
  box.onclick = async e => {
    const c = e.target.closest("[data-npsrv]"); if (!c) return;
    npServer = c.dataset.npsrv; box.innerHTML = await nowBody();
  };
  clearTimeout(npTimer);
  const again = async () => {   // every 15 s while the page is open and the tab is in front
    if (!/nowplaying/.test(location.hash) || !$("rcmain")) return;
    if (!document.hidden) { const html = await nowBody(); if (/nowplaying/.test(location.hash) && $("rcmain")) $("rcmain").innerHTML = html; }
    npTimer = setTimeout(again, 15000);
  };
  npTimer = setTimeout(again, 15000);
}
