/* ======================================================================
   MEDIA HUB › SERVERS (0.8.14; admins only): each media server's activity over 7,
   30 or 90 days, a year or all time. Silo's own numbers up to 30 days; every server from Reviewarr's viewing history otherwise.
   Uses app.js / reqcenter.js helpers at call time (api, esc, $, go, fmtN, plural, SERVER_NAMES).
   ====================================================================== */
const HUB_SRV_SUBS = ["servers", "nowplaying"];   // 0.8.16: Now playing (nowplaying.js)
let hubSrv = "", hubDays = 7, hubAsk = 0;
function hubSrvRail(scope) {
  return '<h5>Servers</h5>' + nowRailLink(scope) + '<a href="#/discover/requests/servers" class="' + esc(scope === "servers" ? "on" : "") + '"><svg><use href="#f-chart"/></svg>Server activity</a>';
}
const hubN = v => v == null ? "–" : Number(v).toLocaleString();
function hubBars(rows) {
  const max = Math.max(1, ...rows.map(r => r.plays));
  return rows.map(r => `<div class="hbar"><span>${esc(r.name.charAt(0).toUpperCase() + r.name.slice(1))}</span><i style="width:${esc(String(Math.round(100 * r.plays / max)))}%"></i><span>${esc(hubN(r.plays))}</span></div>`).join("");
}
function hubTop(rows, what, unit) {   // 0.8.15: unit "view" for the titles (watched to the end)
  if (!rows.length) return `<div class="small muted">${esc("No " + what + " in this period.")}</div>`;
  return rows.map((r, n) => `<div class="htop"><b>${esc(String(n + 1))}</b><span>${r.key ? `<a href="#/title/${esc(encodeURIComponent(r.key))}">${esc(r.title)}</a>` : esc(r.title || r.name)}</span><span>${esc(plural(r.plays, unit || "play"))}</span></div>`).join("");
}
async function hubSrvBody() {
  const asked = hubSrv, j = await api("/api/hub/servers" + (hubSrv ? "?server=" + encodeURIComponent(hubSrv) + "&days=" + hubDays : "?days=" + hubDays));
  if (!j || !j.ok) return hubFailed(j, "Could not read the servers.");
  if (!j.servers.length) return emptyGo("What happens on your media server shows here. Connect one first.", ["#/settings/integrations", "Connect a server"]);
  if (asked === hubSrv) hubSrv = j.stats.server;   // not when another one was picked meanwhile
  const s = j.stats;
  const list = (j.servers.length > 1 ? [{ server: "all", name: "All" }] : []).concat(j.servers);   // 0.8.14: All, every server together
  const chips = list.map(x => `<button type="button" class="chip${esc(x.server === hubSrv ? " on" : "")}" data-hsrv="${esc(x.server)}">${esc(x.name)}</button>`).join("");
  // 0.8.17: a year and all time too
  const days = [[7, "7 days"], [30, "30 days"], [90, "90 days"], [365, "1 year"], [0, "All time"]].map(([d, l]) => `<span class="${esc(d === hubDays ? "on" : "")}" data-hdays="${esc(String(d))}">${esc(l)}</span>`).join("");
  const src = s.source === "silo" ? "Silo's own numbers" : s.server === "all" ? "Every server, from Reviewarr's viewing history" : "From Reviewarr's viewing history";
  const head = `<div class="row" style="gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:6px"><b>Server activity</b><span class="chips">${chips}</span><span class="sp"></span><span class="seg hdays">${days}</span></div>
    <p class="small muted" style="margin:0 0 10px">${esc(src + (s.note ? " · " + s.note : "") + (s.source === "silo" && hubDays > 30 ? "" : ""))}</p>`;
  if (s.error) return head + `<div class="empty">${esc(s.error)}</div>`;
  const third = s.source === "silo" ? [hubN(s.completed) + (s.completed == null ? "" : "%"), "sessions completed"] : [hubN(s.hours), "hours watched"];
  const kpi = `<div class="hkpi"><div><b>${esc(hubN(s.active_24h))}</b><small>${esc(s.source === "silo" ? "profiles active in 24 h" : "people active in 24 h")}</small></div><div><b>${esc(hubN(s.plays))}</b><small>plays</small></div>
    <div><b>${esc(third[0])}</b><small>${esc(third[1])}</small></div><div><b>${esc(s.transcoded == null ? "–" : s.transcoded + "%")}</b><small>transcoded</small></div></div>`;
  const left = `<div><div class="hh">How it played</div><div class="hbars">${hubBars(s.methods) || '<div class="small muted">–</div>'}</div>
    <div class="hh">${esc(s.source === "silo" ? "Most active profiles" : "Most active people")}</div>${hubTop(s.top_people, "plays")}
    ${(s.servers || []).length ? `<div class="hh">Plays per server</div><div class="hbars">${hubBars(s.servers)}</div>` : ""}
    ${(s.players || []).length ? `<div class="hh">Players</div><div class="hbars">${hubBars(s.players)}</div>` : ""}</div>`;
  // 0.8.14: the top five of each kind, so the shows' many episodes never hide the movies
  const top = s.top || {};
  const block = (k, l) => `<div class="hh">${esc(l)}</div>${hubTop(top[k] || [], "views", s.source === "silo" && !s.views ? "play" : "view")}`;
  const right = `<div>${block("movies", "Most watched movies")}${block("shows", "Most watched shows")}${(top.anime || []).length ? block("anime", "Most watched anime") : ""}
    <div class="small muted" style="margin-top:6px">${esc((s.source === "silo" && !s.views ? "" : "A view is a movie or an episode watched to the end: a pause, a stop and a start again count once. ") + "A title opens its page when the library has it.")}</div></div>`;
  return head + `<div class="panel">${kpi}<div class="hcols">${left}${right}</div></div>`;
}
function hubSrvWire() {
  const box = $("rcmain"); if (!box) return;
  box.onclick = async e => {
    const c = e.target.closest("[data-hsrv]"), d = e.target.closest("[data-hdays]");
    if (!c && !d) return;
    if (c) hubSrv = c.dataset.hsrv;
    if (d) hubDays = Number(d.dataset.hdays);
    box.innerHTML = `<div class="small muted">${esc("Reading…")}</div>`;
    const n = ++hubAsk, html = await hubSrvBody();
    if (n === hubAsk && box.isConnected) box.innerHTML = html;   // only the last choice is drawn
  };
}
