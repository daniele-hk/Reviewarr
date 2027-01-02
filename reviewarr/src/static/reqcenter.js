/* ======================================================================
   REQUEST CENTER (0.8.7 step 3): Discover › Requests. A rail with Yours (My requests, My lists) and, for
   admins and users who manage requests, Manage (Pending, All, Declined, Stats); every request is a card with its
   poster and a progress line Requested → Approved → Downloading → In library. My lists: each user's own lists (an
   admin's list adds straight to Radarr / Sonarr). The All / Movies / Shows / Anime bar filters the cards here.
   Uses app.js helpers at call time (api, esc, poster, modal, closeModal, toast, ago, go, isAdmin, plural, fmtDate) and
   requests.js (rqChip, rqSize, rqPop, rqPopClose, rqPopEl, setReqWaiting, refreshReqWaiting); loads before app.js.
   ====================================================================== */
const RC_SUBS = ["mine", "lists", "sync", "sync-unrated", "sync-reviews", "issues", "pending", "all", "declined", "stats"].concat(CARE_SUBS, HUB_SRV_SUBS);   // 0.8.9: Library care (care.js); 0.8.14: Servers (hubservers.js)
let rcKind = "all", rcFilter = "all", rcOptions = null, rcCounts = null, rcAt = "";   // rcCounts: the last ones read, and whose

async function rcFillOptions() {
  if (rcOptions) return rcOptions;
  const o = await api("/api/requests/options"), got = o && o.ok ? o : { lost: true };
  rcOptions = got;
  setTimeout(() => { rcOptions = null; }, rcLost(got) ? 5000 : 600000);   // not read: asked again soon
  return got;
}
const rcLost = o => !o || !!(o.lost || (o.radarr || {}).error || (o.sonarr || {}).error);
/* 0.9.9: draws a section again after an answer, only while the user is still on it: a slow Radarr no longer brings Media hub back over another page */
function hubAgain(scope) { if (current === rcAt) return viewRequests(scope); }
/* a section that could not be read: with Try again when asking again can help */
const hubFailed = (j, text) => !j || j.away ? failedHTML("This section could not be read.", j && j.msg) : `<div class="empty">${esc(j.msg || text)}</div>`;
document.addEventListener("click", e => { const b = e.target.closest("#rcmain #pgagain"); if (b && !b.onclick) route(); });

async function viewRequests(sub) {
  let scope = RC_SUBS.includes(sub) ? sub : "mine";
  if (scope === "declined") { scope = "all"; rcFilter = "bad"; }   // 0.8.7 step 3: Declined is a filter of All now (old links)
  const seq = ++dscSeq;
  let c = await api("/api/requests/counts");
  if (c && c.ok) rcCounts = { who: ME.user, c };
  else if (rcCounts && rcCounts.who === ME.user) c = rcCounts.c;   // 0.9.9: Pending and Stats stay in the menu when the server misses one answer
  let j;
  if (scope === "stats") j = await api("/api/requests/stats");
  else if (scope === "lists") j = await api("/api/requests/lists");
  else if (scope === "issues" || scope.startsWith("sync") || CARE_SUBS.includes(scope) || HUB_SRV_SUBS.includes(scope)) j = { ok: true };   // issues.js / care.js read their own below
  else j = await api("/api/requests?scope=" + encodeURIComponent(scope));
  if (seq !== dscSeq || current.split("/")[0] !== "discover") return;
  if (c && c.ok) { STATE.req_waiting = c.badge; STATE.may_issue = c.may_issue; setReqWaiting(c.badge); }
  const manage = !!(c && c.manage), others = !!((j && j.see_others) || manage || (c && c.see_others));
  const item = (k, icon, l, n, hot) => `<a href="#/discover/requests${esc(k === "mine" ? "" : "/" + k)}" class="${esc(k === scope ? "on" : "")}"><svg><use href="#${esc(icon)}"/></svg>${esc(l)}${n ? `<em class="${esc(hot ? "hot" : "")}">${esc(n)}</em>` : ""}</a>`;
  const syncOn = scope.startsWith("sync");
  let rail = '<h5>Yours</h5>' + item("mine", "b-send", "My requests", c && c.active) + item("lists", "r-list", "My lists", "") +
    `<a href="#/discover/requests/sync" class="${esc(syncOn ? "on" : "")}"><svg><use href="#i-sync"/></svg>Library sync</a>` +   // 0.8.15; 0.8.18: Library sync
    (manage || (c && c.may_issue) ? item("issues", "i-shield", "Issues", manage ? c.issues_open : "", true) : "");   // 0.8.8
  if (manage || others) {
    rail += "<h5>" + (manage ? "Manage" : "Everyone") + "</h5>";
    if (manage) rail += item("pending", "r-inbox", "Pending", c && c.pending, true);
    rail += item("all", "r-all", "All", "");
    if (manage) rail += item("stats", "f-chart", "Stats", "");
  }
  if (isAdmin()) rail += careRail(scope) + hubSrvRail(scope);   // 0.8.9, 0.8.14: admins only
  if ((CARE_SUBS.includes(scope) || HUB_SRV_SUBS.includes(scope)) && !isAdmin()) scope = "mine";
  let body;
  if (!j || !j.ok) body = hubFailed(j, "Requests could not be loaded.");
  else if (scope === "stats") body = rqStatsHTML(j);
  else if (scope === "lists") body = rcListsHTML(j);
  else if (scope === "issues") body = await issuesBody(manage);
  else if (syncOn) body = '<div id="toolhost"></div>';
  else if (CARE_SUBS.includes(scope)) body = await careBody(scope);
  else if (HUB_SRV_SUBS.includes(scope)) body = scope === "nowplaying" ? await nowBody() : await hubSrvBody();   // 0.8.16: nowplaying.js
  else body = rcCardsHTML(j.items, scope, manage);
  if (seq !== dscSeq || current.split("/")[0] !== "discover") return pageGone();
  rcAt = current;
  page.innerHTML = jumpBackHTML() + '<h1 class="h1">Media hub</h1>' +   // 0.8.15: its own place in the menu
    (lpOn() ? `<button type="button" class="lpsec rcsec" id="lpopen" aria-haspopup="dialog"><b></b><em hidden></em><small>all sections ▾</small></button>${lpPanel(`<nav class="rcrail rcpanel" aria-label="Media hub">${rail}</nav>`, "Media hub", false)}<div class="rcmain" id="rcmain">${body}</div>`
      : `<div class="rqcenter"><nav class="rcrail" aria-label="Media hub">${rail}</nav><div class="rcmain" id="rcmain">${body}</div></div>`);
  if ($("lpopen")) {   // 0.9.5, the phone: the open section on a button, the others in the panel of libphone.js
    const on = page.querySelector(".rcpanel a.on");
    if (on) {
      const n = on.querySelector("em"), em = $("lpopen").querySelector("em"); em.hidden = !n; em.textContent = n ? n.textContent : "";   // the number of this section, not of the ones that wait elsewhere
      $("lpopen").prepend(on.querySelector("svg").cloneNode(true)); $("lpopen").querySelector("b").textContent = [...on.childNodes].filter(n => n.nodeType === 3).map(n => n.data).join("").trim(); $("lpopen").classList.toggle("care", on.classList.contains("care")); on.onclick = e => { e.preventDefault(); lpClose(); }; }
    else $("lpopen").querySelector("b").textContent = "Media hub";   // a section that is not in the menu (Now playing with no server to look at)
    lpPanelWire();
  }
  lpRedraw("rcmain", () => viewRequests(scope));
  if (!j || !j.ok) return;
  if (syncOn) return viewTools(scope === "sync-unrated" ? "unrated" : scope === "sync-reviews" ? "reviews" : "compare", $("toolhost"));   // tools.js
  if (scope === "stats") return rqWireStats();
  if (scope === "lists") return rcWireLists(j);
  if (scope === "issues") return issuesWire(manage);
  if (CARE_SUBS.includes(scope)) return careWire(scope);
  if (HUB_SRV_SUBS.includes(scope)) return scope === "nowplaying" ? nowWire() : hubSrvWire();
  rcWireCards(j.items, scope, manage);
}

/* ---------------------------------------------------------------- the cards */
const RC_WAY = ["pending", "approved", "dl"], RC_DONE = ["available"], RC_BAD = ["declined", "failed", "removed"];
function rcSteps(x) {
  // four dots: Requested · the answer · the download · In library; d = done, a = now, ok = arrived, x = stopped
  const pct = x.pct != null ? " · " + x.pct + " %" + (x.left ? " · " + x.left : "") : "";
  const ans = x.auto ? "Auto-approved" : "Approved" + (x.decided_by ? " by " + x.decided_by : "");
  let dots, labels, on;
  if (x.state === "pending") { dots = ["d", "a", "", ""]; labels = ["Requested", x.error ? x.error : "Waiting for an answer", "Downloading", "In library"]; on = 1; }
  else if (x.state === "approved") { dots = ["d", "d", "a", ""]; labels = ["Requested", ans, "Waiting for the download", "In library"]; on = 2; }
  else if (x.state === "dl") { dots = ["d", "d", "a", ""]; labels = ["Requested", ans, "Downloading" + pct, "In library"]; on = 2; }
  else if (x.state === "available") { dots = ["d", "d", "d", "ok"]; labels = ["Requested", ans, "Downloaded", "In library · " + ago(x.arrived_at)]; on = 3; }
  else if (x.state === "failed") { dots = ["d", "d", "x", ""]; labels = ["Requested", ans, "Failed", ""]; on = 2; }
  else if (x.state === "removed") { dots = ["d", "d", "d", "x"]; labels = ["Requested", ans, "Downloaded", "Removed (Library care)"]; on = 3; }   // 0.8.9
  else { dots = ["d", "x", "", ""]; labels = ["Requested", "Declined" + (x.decided_by ? " by " + x.decided_by : ""), "", ""]; on = 1; }
  const line = dots.map((d, i) => (i ? `<b class="${esc(dots[i] ? "d" : "")}"></b>` : "") + `<i class="${esc(d)}"></i>`).join("");
  return `<div class="rcsteps">${line}</div><div class="rcslab">${labels.map((l, i) => `<span class="${esc(i === on ? "on" + (dots[i] === "x" ? " bad" : "") : "")}">${esc(l)}</span>`).join("")}</div>` +
    (x.state === "dl" ? `<div class="rqbar rcdl"><i style="width:${esc(Math.max(0, Math.min(100, Number(x.pct) || 0)))}%"></i></div>` : "");
}
function rcCardsHTML(items, scope, manage) {
  let list = items.filter(x => rcKind === "all" || x.kind === rcKind);
  let chips = "";
  if (scope === "mine" || scope === "all") {
    const keep = f => x => f === "all" || (f === "way" ? RC_WAY : f === "done" ? RC_DONE : RC_BAD).includes(x.state);
    chips = `<div class="rcchips" id="rcchips">${[["all", "All"], ["way", "On the way"], ["done", "Arrived"], ["bad", "Declined"]].map(([k, l]) =>
      `<button type="button" data-f="${esc(k)}" class="${esc(k === rcFilter ? "on" : "")}">${esc(l + " · " + list.filter(keep(k)).length)}</button>`).join("")}</div>`;
    list = list.filter(keep(rcFilter));
  }
  const title = { mine: "My requests", pending: "Pending", all: "All requests", declined: "Declined" }[scope];
  const sub = scope === "pending" ? '<span class="small muted">most “me too” first, then the oldest</span>' : "";
  const all = scope === "pending" && manage && list.length > 1 ? `<button type="button" class="btn-g rqok" id="rq-all">${esc("✓ Approve all " + list.length)}</button>` : "";
  const empty = scope === "mine" && !items.length ? "You have not requested anything yet. Open a title in Discover and press Request."
    : scope === "pending" && !items.length ? "Nothing waits for an answer." : "No requests here.";
  return `<div class="rchead"><h3>${esc(title)}</h3>${chips}${sub}<span class="sp"></span>${all}</div>` +
    (list.length ? list.map(x => rcCard(x, scope, manage)).join("") : scope === "mine" && !items.length ? emptyGo(empty, ["#/discover", "Open Discover"]) : `<div class="empty">${esc(empty)}</div>`);
}
function rcCard(x, scope, manage) {
  const link = x.item_key ? `<a href="#/title/${esc(encodeURIComponent(x.item_key))}"><b>${esc(x.title)}</b></a>` : `<b>${esc(x.title)}</b>`;
  const meta = [x.what, x.year, "asked " + ago(x.at), x.source ? "from list “" + x.source + "”" : "", x.owner && !x.mine && scope !== "pending" ? "by " + x.owner : ""].filter(Boolean).join(" · ");
  const st = x.state === "dl" ? rqChip("dl", "Downloading") : rqChip(x.state);
  const votes = x.votes ? `<span class="rcvote">${ico("thumb")} ${esc("+" + x.votes + " me too")}</span>` : "";
  let mid, act = "";
  if (scope === "pending" && manage) {
    mid = `<div class="row rcwho"><span class="rcav">${esc((x.owner || "?").slice(0, 1).toUpperCase())}</span>${esc(x.owner || "")}${votes}</div>` +
      (x.error ? `<div class="small" style="color:var(--bad);margin-top:4px">${esc(x.error)}</div>` : "");
    act = `<select class="rqprof" data-app="${esc(x.app)}" data-prof="${esc(x.profile || 0)}"></select><div class="row" style="gap:6px"><button type="button" class="btn-g btn-s rqok">✓ Approve</button><button type="button" class="btn-g btn-s btn-d rqno" data-rqpop="1">Decline</button></div>`;
  } else {
    mid = rcSteps(x) + (x.state === "declined" ? `<div class="small rcwhy">${esc(x.reason ? "“" + x.reason + "”" : "no reason given")}</div>` : "");
    if (x.state === "removed") {   // 0.8.9: its page outside the library, where Request is
      const k = x.kind === "anime" ? "mal:" + x.ext_id : (x.kind === "movie" ? "tmdb:movie:" : "tmdb:tv:") + x.ext_id;
      act = '<a class="btn-g btn-s" href="#/title/' + esc(encodeURIComponent(k)) + '">Request again</a>' + (x.mine ? '<button type="button" class="btn-g btn-s rqhide">Hide</button>' : "");
    } else if (scope === "all" && manage && x.state === "declined") act = '<button type="button" class="btn-g btn-s rqok">Approve anyway</button>';
    else if (x.mine && x.state === "pending") act = '<button type="button" class="btn-g btn-s btn-d rqcancel">Cancel</button>';
    else if (x.mine && RC_BAD.includes(x.state)) act = '<button type="button" class="btn-g btn-s rqhide">Hide</button>';
    else if (!x.mine && RC_WAY.includes(x.state)) act = `<button type="button" class="btn-g btn-s rqvote">${x.voted ? "✓" : ico("thumb")} Me too</button>`;
    else if (x.state === "available" && x.item_key) act = `<a class="btn-g btn-s" href="#/title/${esc(encodeURIComponent(x.item_key))}">Open</a>`;
  }
  return `<div class="rcard" data-id="${esc(x.id)}">${x.poster ? `<img class="rcart" src="${esc(x.poster)}" alt="" aria-hidden="true" loading="lazy">` : ""}
    <span class="rcp">${poster(x.poster, x.title)}</span>
    <div class="rct">${link}<div class="rcmeta">${esc(meta)}</div>${mid}</div>
    <div class="rca">${scope === "pending" ? "" : st}${scope === "pending" ? "" : votes}${act}</div></div>`;
}
async function rcWireCards(items, scope, manage) {
  const again = () => hubAgain(scope);
  if ($("rcchips")) $("rcchips").onclick = e => { const b = e.target.closest("[data-f]"); if (b) { rcFilter = b.dataset.f; again(); } };
  if (scope === "pending" && manage) {
    const o = await rcFillOptions();
    page.querySelectorAll(".rqprof").forEach(s => {
      const list = ((o[s.dataset.app] || {}).profiles) || [];
      s.innerHTML = list.map(p => `<option value="${esc(p.id)}" ${esc(String(p.id) === s.dataset.prof ? "selected" : "")}>${esc(p.name)}</option>`).join("") || '<option value="">Default</option>';
    });
  }
  page.querySelectorAll(".rcard").forEach(row => {
    const x = items.find(i => String(i.id) === row.dataset.id); if (!x) return;
    const call = async (path, body, okMsg) => {
      const r = await api("/api/requests/" + encodeURIComponent(x.id) + path, body || {});
      if (!r.ok) { toast(r.msg || "Not saved", true); return false; }
      if (okMsg) toast(okMsg);
      refreshReqWaiting();
      await again();
      return true;
    };
    const q = s => row.querySelector(s);
    if (q(".rqok")) q(".rqok").onclick = () => rqOnce(q(".rqok"), () => call("/approve", { profile: Number((q(".rqprof") || {}).value) || 0 }, "Approved: " + x.title));
    if (q(".rqcancel")) q(".rqcancel").onclick = () => rqOnce(q(".rqcancel"), () => call("/cancel", {}, "Request cancelled"));
    if (q(".rqhide")) q(".rqhide").onclick = () => rqOnce(q(".rqhide"), () => call("/hide", {}));
    if (q(".rqvote")) q(".rqvote").onclick = () => rqOnce(q(".rqvote"), () => call("/vote", { on: !x.voted }, x.voted ? "Me too taken back" : "You get a notice when it arrives"));
    if (q(".rqno")) q(".rqno").onclick = () => {
      const b = q(".rqno");
      if (rqPopEl) return rqPopClose();
      rqPop(b, `<b>Decline ${esc(x.title)}?</b><div class="small muted" style="margin:2px 0 8px">${esc((x.owner || "They") + " get" + (x.owner ? "s" : "") + " a notice. A reason is optional.")}</div>
        <input type="text" id="rq-why" maxlength="300" placeholder="Reason (optional)"><div class="row" style="margin-top:9px;justify-content:flex-end"><button type="button" class="btn-g btn-s" id="rq-why-no">Cancel</button><button type="button" class="btn-g btn-s btn-d" id="rq-why-go">Decline</button></div>`);
      const go2 = async () => { const why = $("rq-why").value; rqPopClose(); await rqOnce(b, () => call("/decline", { reason: why }, "Declined: " + x.title)); };
      $("rq-why").focus();
      $("rq-why").onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); go2(); } };
      $("rq-why-no").onclick = rqPopClose;
      $("rq-why-go").onclick = go2;
    };
  });
  if ($("rq-all")) $("rq-all").onclick = async () => {
    const b = $("rq-all");
    const list = items.filter(i => rcKind === "all" || i.kind === rcKind).map(x => [x.id, Number((page.querySelector(`.rcard[data-id="${CSS.escape(String(x.id))}"] .rqprof`) || {}).value) || 0]);   // the quality picked in each card
    if (!await ask("Approve all " + list.length + " requests? They go to Radarr / Sonarr at once, each with the quality picked in its card.", "Approve all")) return;
    b.disabled = true;
    let ok = 0, bad = 0;
    for (const [id, profile] of list) {
      b.textContent = "Approving " + (ok + bad + 1) + " of " + list.length + "…";
      const r = await api("/api/requests/" + encodeURIComponent(id) + "/approve", { profile });
      if (r.ok) ok++; else bad++;
    }
    toast(plural(ok, "request") + " approved" + (bad ? ", " + bad + " not" : ""), !!bad);
    refreshReqWaiting();
    again();
  };
}

/* ---------------------------------------------------------------- My lists */
const RC_PROV = { mdblist: "MDBList", trakt: "Trakt", tmdb: "TMDB", anilist: "AniList", mal: "MyAnimeList", plex: "Plex", silo: "Silo" };
const RC_WL = new Set(["plex", "silo"]);   // 0.8.13: watchlists, no link to type, checked every 15 minutes
function rcProv(p) {   // 0.8.19: the logo of where the list lives, as everywhere else
  return RC_PROV[p] ? `<img class="rcprov" src="${esc(svcIconSrc(p))}" alt="${esc(RC_PROV[p])}" title="${esc(RC_PROV[p])}">` : '<span class="rcprov">?</span>';
}
function rcOptName(app, id) {
  const list = (((rcOptions || {})[app] || {}).profiles) || [];
  return (list.find(p => p.id === id) || {}).name || (id ? "profile " + id : "default");
}
/* a list card (0.8.7 step 3: readable at a glance): its name, where it comes from, what it does with a
   title (a table of the settings), the numbers, and the last titles it requested or added (posters; hover = name) */
const RC_PLACE = { mdblist: "mdblist.com/lists/", trakt: "trakt.tv/users/", tmdb: "themoviedb.org/list/", anilist: "anilist.co/user/", mal: "myanimelist.net/animelist/" };
/* 0.8.8: the hint of the link field follows Where; anime-only lists ask an admin only where anime goes */
const RC_HINT = { mdblist: "https://mdblist.com/lists/user/list-name", trakt: "trakt.tv/users/…/lists/… or trakt.tv/users/…/watchlist",
  tmdb: "https://www.themoviedb.org/list/1234567 or the number", anilist: "anilist.co/user/… or the user name", mal: "myanimelist.net/animelist/… or the user name" };
const RC_ANIME_ONLY = new Set(["anilist", "mal"]);
function rcPlaceOf(l) { return l.provider === "silo" ? "Silo · your linked account" : l.provider === "plex" ? "Plex · " + (l.account || "?") : l.name + " · " + (RC_PLACE[l.provider] || "") + l.ref; }
function rcSettingsHTML(l) {
  const row = (k, v) => `<span class="rck">${esc(k)}</span><span class="rcv">${v}</span>`;
  if (l.direct) {
    const o = l.opts || {}, q = k => o[k] || {};
    const dest = (app, k) => `<span class="rcpill">${esc(rcOptName(app, q(k).profile))}</span><span class="rcpath">${esc(q(k).root || "default folder")}</span>`;
    return `<div class="rcset dir">${row("Does", "<b>Adds straight to Radarr / Sonarr</b>")}${RC_ANIME_ONLY.has(l.provider) ? "" : row("Movies", dest("radarr", "movie")) + row("Shows", dest("sonarr", "show"))}${row("Anime", dest("sonarr", "anime"))}` +
      row("Search on add", o.search === false ? '<span class="rcno">No</span> <span class="small muted">only monitored</span>' : '<span class="rcyes">Yes</span> <span class="small muted">searched at once</span>') +
      (RC_WL.has(l.provider) ? row("Checked", esc("every 15 minutes")) : "") + "</div>";
  }
  return `<div class="rcset req">${row("Does", "<b>New titles become your requests</b>")}${row("Approval", esc("straight away only with your Auto-approve, otherwise an admin answers"))}${row("Quality", esc("the one your admin chose for you"))}` +
    (RC_WL.has(l.provider) ? row("Checked", esc("every 15 minutes")) + row("Taken off", esc("its request is cancelled while it still waits (not when someone said Me too)")) : "") + "</div>";
}
function rcRecentHTML(l) {
  if (!l.ready) return "";
  const r = l.recent || [];
  if (!r.length) return `<div class="rcrecent"><span class="rck">${esc(l.direct ? "Last added" : "Last requested")}</span><span class="small muted">nothing yet</span></div>`;
  return `<div class="rcrecent"><span class="rck">${esc(l.direct ? "Last added" : "Last requested")}</span><div class="rcposters">${r.map(x =>
    `<a class="rcmini" href="#/title/${esc(encodeURIComponent(x.key))}" title="${esc(x.title + (x.year ? " (" + x.year + ")" : "") + " · " + ago(x.at))}">${x.poster ? `<img src="${esc(x.poster)}" alt="${esc(x.title)}" loading="lazy">` : `<span>${esc(x.title)}</span>`}<i>${esc(x.title)}</i></a>`).join("")}</div></div>`;
}
function rcListCard(l, j) {
  const nums = !l.ready ? '<span>Not looked at yet: the first look only notes what is on it</span>'
    : `<span><b>${esc(l.count)}</b>${esc(l.provider === "silo" ? "titles your library does not have" : "titles on the list")}</span><span><b>${esc(l.last_new || 0)}</b>${esc(l.direct ? "added at the last look" : "requested at the last look")}</span><span>${esc("last look " + ago(l.last_run))}</span>`;
  const err = l.reauth && !l.suspended ? `<div class="rcmode sus"><b>${esc("plex.tv no longer accepts the key")}</b>. ${esc("Nothing is requested until you allow it again.")}</div>`
    : l.error && !l.suspended ? `<div class="small" style="color:var(--bad);margin-top:6px">${esc(l.error)}</div>` : "";
  const sus = l.suspended ? `<div class="rcmode sus">${ico("pause")} <b>${esc("Suspended by " + (l.suspended_by || "an admin"))}</b>${esc(l.reason ? " · “" + l.reason + "”" : "")}. ${esc("No requests from it until an admin resumes it. You can still edit or remove it.")}` +
    (l.reply ? `<div class="small muted" style="margin-top:4px">${esc("You replied " + ago(l.reply_at) + ": “" + l.reply + "”")}</div>` : "") + "</div>" : "";
  // 0.8.19: an empty Silo list looked broken: what it can hold, and why a watchlist that came from Plex is not there
  const hint = l.provider === "silo" && l.ready && !l.count && !l.error && !l.suspended
    ? `<div class="small muted rchint">${esc("Nothing is missing here. Silo only passes on titles your library does not have yet, and it leaves those out when it imports a Plex watchlist: for them, link your Plex watchlist instead. A title you add to the watchlist in Silo itself shows up at the next look.")}</div>` : "";
  const reply = l.suspended ? `<div class="row rcreply"><input type="text" maxlength="300" data-reply placeholder="${esc("Reply to " + (l.suspended_by || "the admin") + " (optional)")}"><button type="button" class="btn-g btn-s" data-a="reply">Send</button></div>` : "";
  return `<div class="rclist${esc(l.suspended ? " sus" : "")}" data-l="${esc(l.id)}"><div class="row rctop">${rcProv(l.provider)}<div class="rclt"><b class="rcname">${esc(l.label)}</b>
      <div class="small muted">${esc(rcPlaceOf(l))}</div></div></div>
    ${sus}${rcSettingsHTML(l)}<div class="rcnums">${nums}</div>${rcRecentHTML(l)}${err}${hint}${reply}
    <div class="row rcbtns">${l.reauth && !l.suspended ? '<button type="button" class="btn-g btn-s rcplexbtn" data-a="reauth">Allow again</button>' : l.suspended ? "" : '<button type="button" class="btn-g btn-s" data-a="run">Check now</button>'}<button type="button" class="btn-g btn-s" data-a="edit">Edit</button><span class="sp"></span><button type="button" class="btn-g btn-s btn-d" data-a="del" data-rqpop="1">Remove</button></div></div>`;
}
function rcQualityHTML(j, opts, provider) {
  const o = rcOptions || {}, d = j.defaults || {}, cur = opts || {};
  const sel = (kind, app) => {
    const q = cur[kind] || d[kind] || {}, O = { profiles: ((o[app] || {}).profiles || []).slice(), roots: ((o[app] || {}).roots || []).slice() };
    // 0.9.9: what the list has now is always among the choices, also when Radarr / Sonarr did not answer: Save never changes it by itself
    if (cur[kind] || !O.profiles.length) {
      if (!O.profiles.some(x => x.id === (q.profile || 0))) O.profiles.unshift({ id: q.profile || 0, name: q.profile ? rcOptName(app, q.profile) : "Default" });
      if (!O.roots.some(x => x.path === (q.root || ""))) O.roots.unshift({ path: q.root || "" });
    }
    return `<div class="row" style="gap:6px"><select aria-label="Quality" data-qp="${esc(kind)}">${O.profiles.map(x => `<option value="${esc(x.id)}" ${esc((q.profile || 0) === x.id ? "selected" : "")}>${esc(x.name)}</option>`).join("")}</select>` +
      `<select aria-label="Folder" data-qr="${esc(kind)}">${O.roots.map(x => `<option value="${esc(x.path)}" ${esc((q.root || "") === x.path ? "selected" : "")}>${esc(x.path || "Default")}</option>`).join("") || '<option value="">Default</option>'}</select></div>`;
  };
  const only = RC_ANIME_ONLY.has(provider);
  return `<span data-qrow ${esc(only ? "hidden" : "")}>Movies go to</span><div data-qrow ${esc(only ? "hidden" : "")}>${sel("movie", "radarr")}</div><span data-qrow ${esc(only ? "hidden" : "")}>Shows go to</span><div data-qrow ${esc(only ? "hidden" : "")}>${sel("show", "sonarr")}</div><span>Anime go to</span>${sel("anime", "sonarr")}
    <span></span><label class="small"><input type="checkbox" data-search ${esc(cur.search === false ? "" : "checked")}> Search on add (off: only monitored)</label>`;
}
function rcReadOpts(box) {
  const out = { search: !!(box.querySelector("[data-search]") || {}).checked };
  ["movie", "show", "anime"].forEach(k => { out[k] = { profile: Number((box.querySelector(`[data-qp="${k}"]`) || {}).value) || 0, root: (box.querySelector(`[data-qr="${k}"]`) || {}).value || "" }; });
  return out;
}
function rcListsHTML(j) {
  if (!j.may) return `<div class="rchead"><h3>My lists</h3></div><div class="empty">${esc("Lists that turn into requests need the \"Requests from lists\" permission: ask an admin.")}</div>` +
    (j.lists.length ? j.lists.map(l => rcListCard(l, j)).join("") : "");
  const hasWl = k => j.lists.some(l => l.provider === k);
  // 0.8.13: the Silo watchlist needs the user's own Silo link (with a key of its own); the reason is in the option
  const ok = k => !!(j.ready && j.ready[k]) && (k !== "silo" || !!(j.silo && j.silo.linked));
  const why = k => k === "plex" ? " (Plex is not set up)" : k === "silo" ? (j.ready && j.ready.silo ? " (link Silo in Settings › My servers first)" : " (Silo is not set up)") : " (needs its key)";
  const kinds = Object.entries(j.kinds || {}).filter(([k]) => !(RC_WL.has(k) && hasWl(k))).map(([k, l]) => `<option value="${esc(k)}" ${esc(ok(k) ? "" : "disabled")}>${esc(l + (ok(k) ? "" : why(k)))}</option>`).join("");
  const add = j.lists.length >= (j.max || 10) ? "" : `<div class="rclist rcadd"><b>＋ Link a list</b><div class="rcform" id="rcadd">
      <span>Where</span><select id="rc-lk" aria-label="Where">${kinds}</select><span data-ref>Link or user name</span><input type="text" id="rc-lref" data-ref maxlength="300" placeholder="${esc(RC_HINT.mdblist)}">
      <span data-wlrow hidden>Plex</span><div id="rc-plex" data-wlrow hidden></div>
      <span data-silorow hidden>Silo</span><div class="small muted" data-silorow hidden>${esc("Your Silo link: nothing to sign in. What you put on your Silo watchlist and the server does not have becomes a request.")}</div>
      <span>Name (optional)</span><input type="text" id="rc-lname" maxlength="60" placeholder="How you want to see it here">
      ${j.admin ? rcQualityHTML(j, null) : ""}</div>
    <div class="row" style="margin-top:10px"><span class="small muted">${esc(j.admin ? "Pre-filled with the defaults of Integrations." : "Quality and folder are the ones your admin chose for you.")}</span><span class="sp"></span><button type="button" class="btn-p btn-s" id="rc-ladd">Link</button></div></div>`;
  return `<div class="rchead"><h3>My lists</h3><span class="small muted">${esc(j.admin ? "Your lists add titles straight to Radarr / Sonarr, like Radarr's own lists." : "Titles added to your lists become your requests.")} Checked once a day (a Plex or Silo watchlist every 15 minutes); the first look only notes what is on it. MDBList also mirrors IMDb lists; Trakt lists and watchlists must be public.</span></div>
    <div class="rcgrid">${j.lists.map(l => rcListCard(l, j)).join("")}${add}</div>`;
}
async function rcWireLists(j) {
  if (j.admin) {
    await rcFillOptions();
    if (current !== "discover/requests/lists") return;
    $("rcmain").innerHTML = rcListsHTML(j);   // again, now with the names of the profiles
  }
  const again = () => hubAgain("lists");
  if ($("rc-lk")) {   // 0.8.8: the form follows Where (hint, anime-only rows, the plex.tv box for a watchlist)
    const sync = () => {
      const k = $("rc-lk").value, wl = k === "plex";
      $("rc-lref").placeholder = RC_HINT[k] || "";
      page.querySelectorAll("#rcadd [data-ref]").forEach(x => { x.hidden = RC_WL.has(k); });
      page.querySelectorAll("#rcadd [data-silorow]").forEach(x => { x.hidden = k !== "silo"; });
      page.querySelectorAll("#rcadd [data-wlrow]").forEach(x => { x.hidden = !wl; });
      page.querySelectorAll("#rcadd [data-qrow]").forEach(x => { x.hidden = RC_ANIME_ONLY.has(k); });
      $("rc-ladd").hidden = wl && !(j.plex && j.plex.allowed);   // a watchlist is linked by the server once plex.tv says yes (0.8.15: or at once when already allowed)
      if (wl) plexwlBox($("rc-plex"), j.plex, () => {
        const body = { name: $("rc-lname").value };
        if (j.admin) body.opts = rcReadOpts($("rcadd"));
        return body;
      });
      else plexwlStop();
    };
    $("rc-lk").onchange = sync;
    if (j.plex && j.plex.waiting > 0 && [...$("rc-lk").options].some(o => o.value === "plex" && !o.disabled)) $("rc-lk").value = "plex";   // back after a reload
    sync();
  }
  if ($("rc-ladd")) $("rc-ladd").onclick = async () => {
    const body = { provider: $("rc-lk").value, ref: $("rc-lref").value, name: $("rc-lname").value };
    if (j.admin) body.opts = rcReadOpts($("rcadd"));
    $("rc-ladd").disabled = true;
    const r = await api("/api/requests/lists", body);
    if ($("rc-ladd")) $("rc-ladd").disabled = false;
    if (!r.ok) { toast(r.msg || "Not added", true); return; }
    toast(RC_WL.has(body.provider) ? (body.provider === "silo" ? "Silo" : "Plex") + " watchlist linked: what is on it now is only noted" : "List linked: the first look notes what is on it");
    again();
  };
  page.querySelectorAll(".rclist[data-l]").forEach(card => {
    const id = Number(card.dataset.l), l = j.lists.find(x => x.id === id); if (!l) return;
    const path = a => "/api/requests/lists/" + encodeURIComponent(id) + "/" + a;
    card.onclick = async e => {
      const b = e.target.closest("[data-a]"); if (!b) return;
      const a = b.dataset.a;
      if (a === "run") {
        await rqOnce(b, async () => {
          const r = await api(path("run"), {});
          if (!r.ok) { toast(r.msg || "Not checked", true); return; }
          toast(!l.ready ? "Looked: only noted what is on it" : r.made ? plural(r.made, l.direct ? "title added" : "new request") : "Checked: nothing new");
          await again();
        });
      } else if (a === "del") {
        if (rqPopEl) return rqPopClose();
        rqPop(b, `<b>${esc("Remove " + l.label + "?")}</b><div class="small muted" style="margin:2px 0 8px">${esc(l.suspended ? "It stays suspended: linking it again brings it back as it is." : "Titles already requested or added stay where they are.")}${esc(l.provider === "plex" ? " Its plex.tv key is deleted." : "")}</div>
          <div class="row" style="justify-content:flex-end"><button type="button" class="btn-g btn-s" id="rc-dno">Cancel</button><button type="button" class="btn-g btn-s btn-d" id="rc-dgo">Remove</button></div>`);
        $("rc-dno").onclick = rqPopClose;
        $("rc-dgo").onclick = async () => {
          rqPopClose();
          const r = await api(path("delete"), {});
          if (!r.ok) { toast(r.msg || "Not removed", true); return; }
          again();
        };
      } else if (a === "reply") {
        const t = card.querySelector("[data-reply]").value;
        await rqOnce(b, async () => {
          const r = await api(path("reply"), { text: t });
          if (!r.ok) { toast(r.msg || "Not sent", true); return; }
          toast("Sent to " + (l.suspended_by || "the admin"));
          await again();
        });
      } else if (a === "reauth") plexwlReauth(l);
      else if (a === "edit") await rqOnce(b, async () => { const at = current; if (l.direct) await rcFillOptions(); if (current === at) rcEditList(l, j); });   // the choices are forgotten after ten minutes
    };
  });
}
function rcEditList(l, j) {
  modal(`<h3 style="margin-top:0">${esc("Edit " + l.label)}</h3><div class="rcform">
      <span>Where</span><span>${esc(l.provider === "plex" ? rcPlaceOf(l) : l.name)}</span>${l.provider === "plex" ? "" : `<span>Link or user name</span><input type="text" id="rc-eref" maxlength="300" value="${esc(l.ref)}">`}
      <span>Name</span><input type="text" id="rc-ename" maxlength="60" value="${esc(l.custom || "")}" placeholder="${esc(l.label)}">
      ${l.direct ? rcQualityHTML(j, l.opts || {}, l.provider) : ""}</div>
    ${l.direct && rcLost(rcOptions) ? `<p class="small" style="color:var(--bad)">${esc("Radarr or Sonarr did not answer: quality and folder stay as they are.")}</p>` : ""}
    <p class="small muted">${esc(l.suspended ? "The list stays suspended until an admin resumes it; " + (l.suspended_by || "the admin") + " gets a notice when you change the link." : "A new link starts again with a first look that only notes what is on it.")}</p>
    <div class="row"><span class="sp"></span><button type="button" class="btn-g" id="rc-eno">Cancel</button><button type="button" class="btn-p" id="rc-ego">Save</button></div>`);
  $("rc-eno").onclick = closeModal;
  $("rc-ego").onclick = () => rqOnce($("rc-ego"), async () => {
    const body = { name: $("rc-ename").value };
    if ($("rc-eref")) body.ref = $("rc-eref").value;
    if (l.direct) body.opts = rcReadOpts($("modalbox"));
    const r = await api("/api/requests/lists/" + encodeURIComponent(l.id) + "/edit", body);
    if (!r.ok) { toast(r.msg || "Not saved", true); return; }
    closeModal();
    toast(r.changed ? "Saved" : "Nothing changed");
    hubAgain("lists");
  });
}

/* ---------------------------------------------------------------- Stats: one grid per box, so every bar starts at the
   same line; 0 = no bar at all, only a grey 0 */
function rqStatsHTML(s) {
  const wait = s.median_wait == null ? "—" : s.median_wait < 3600 ? Math.max(1, Math.round(s.median_wait / 60)) + " min" : (s.median_wait / 3600).toFixed(1) + " h";
  const kpi = (v, l) => `<div class="rqkpi"><b>${esc(v)}</b><small>${esc(l)}</small></div>`;
  const max = Math.max(1, ...s.users.map(u => u.requests));
  const top = Math.max(1, s.total);
  const track = (n, of, cls) => `<span class="rctr">${n ? `<i class="${esc(cls || "")}" style="width:${esc(Math.max(1, Math.round(100 * n / of)))}%"></i>` : ""}</span>`;
  const bar = (l, n, cls) => `<span>${esc(l)}</span>${track(n, top, cls)}<span class="rcn${esc(n ? "" : " z")}">${esc(n)}</span>`;
  return `<div class="rchead"><h3>Stats</h3><span class="small muted">${esc("last " + s.days + " days")}</span></div>
    <div class="rqkpis">${kpi(s.total, "requests · " + s.days + " days")}${kpi(s.pending, "pending")}${kpi(s.approved + " (" + s.auto + " auto)", "approved")}${kpi(rqSize(s.size), "on disk from requests")}${kpi(wait, "median wait for an answer")}</div>
    <div class="cols2"><div class="panel"><h4 style="margin-top:0">Per user</h4>
      ${s.users.length ? `<div class="rcug"><span class="h">User</span><span class="h">Requests</span><span class="h r">#</span><span class="h r">On disk</span><span></span>${s.users.map(u =>
        `<b>${esc(u.user)}</b>${track(u.requests, max, "vio")}<span class="r${esc(u.requests ? "" : " z")}">${esc(u.requests)}</span><span class="r${esc(u.size ? "" : " z")}">${esc(rqSize(u.size))}</span><a class="score" href="#" data-u="${esc(u.user)}">Details</a>`).join("")}</div>`
        : '<div class="empty small">No requests in this time.</div>'}
      <p class="small muted" style="margin:10px 0 0">On disk: what Radarr / Sonarr hold of each user's approved requests.</p></div>
    <div class="panel"><h4 style="margin-top:0">Mix</h4><div class="rcbars">${bar("Movies", s.kinds.movie)}${bar("Shows", s.kinds.show)}${bar("Anime", s.kinds.anime)}${bar("Arrived", s.arrived, "info")}${bar("Downloading", s.downloading, "amb")}${bar("Declined", s.declined, "bad")}${bar("Failed", s.failed || 0, "bad")}</div></div></div>`;
}
function rqWireStats() {
  page.querySelectorAll("[data-u]").forEach(a => { a.onclick = e => { e.preventDefault(); rqUser(a.dataset.u); }; });
}
async function rqUser(name) {
  const j = await api("/api/requests/user?u=" + encodeURIComponent(name));
  if (!j.ok) { toast(j.msg || "Not found", true); return; }
  const total = j.items.reduce((a, x) => a + (x.size || 0), 0);
  const pause = isAdmin() && !j.admin ? (j.paused
    ? `<span class="small" style="color:var(--bad)">${esc("Requests paused" + (j.paused_until && j.paused_until !== "forever" ? " until " + fmtDate(j.paused_until) : ""))}</span><button type="button" class="btn-g btn-s" id="rqu-resume">Resume requests</button>`
    : '<select id="rqu-days"><option value="forever">Until I lift it</option><option value="7">7 days</option><option value="30">30 days</option></select><button type="button" class="btn-g btn-s btn-d" id="rqu-pause">' + ico("pause") + ' Pause requests</button>') : "";
  modal(`<h3 style="margin-top:0">${esc(j.user)} · ${esc(plural(j.items.length, "request"))} · ${esc(rqSize(total))}</h3>
    <div class="panel rqlist" style="max-height:calc(60vh / var(--zf));overflow:auto"><table class="utab"><tbody><tr><th>Title</th><th>Asked</th><th>State</th><th>On disk</th></tr>${j.items.map(x =>
      `<tr><td>${x.item_key ? `<a href="#/title/${esc(encodeURIComponent(x.item_key))}"><b>${esc(x.title)}</b></a>` : `<b>${esc(x.title)}</b>`}<div class="small muted">${esc(x.what)}</div></td><td class="small">${esc(ago(x.at))}</td><td>${rqChip(x.state)}</td><td class="small">${esc(rqSize(x.size))}</td></tr>`).join("")}</tbody></table></div>
    <div class="row" style="margin-top:12px">${pause}<span class="sp"></span><button type="button" class="btn-g" id="rqu-close">Close</button></div>`);
  $("rqu-close").onclick = closeModal;
  $("modalbox").querySelectorAll("a[href^='#/title/']").forEach(a => a.addEventListener("click", closeModal));
  const set = async paused => {
    const r = await api("/api/users/discover", { username: j.user, paused });
    if (!r.ok) { toast(r.msg || "Not saved", true); return; }
    toast(r.paused ? "Requests paused for " + j.user : "Requests resumed for " + j.user);
    rqUser(name);
  };
  if ($("rqu-pause")) $("rqu-pause").onclick = () => { const v = $("rqu-days").value; set(v === "forever" ? "forever" : Number(v)); };
  if ($("rqu-resume")) $("rqu-resume").onclick = () => set("");
}
