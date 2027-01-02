/* ======================================================================
   LIBRARY CARE (0.8.9): Media hub › Library care, admins only.
   Overview (the daily run, the bins, every title that came through Reviewarr with its plan), Leaving soon, Rules
   (locked: Edit asks for the password once, then Save asks nothing; the first setup asks it on Save) and History.
   Also Spotlight › Leaving soon for every user (careLeaving). The server decides everything (care.py); this file
   only shows it. Uses app.js helpers at call time (api, esc, toast, modal, closeModal, poster, plural, fmtDate, isAdmin)
   and requests.js (rqSize); loads before app.js.
   ====================================================================== */
const CARE_SUBS = ["care", "care-soon", "care-rules", "care-alerts", "care-history"];
const CARE_DAYS = [30, 90, 180, 270, 365];
const CARE_PIECES = { kind: "Kind", asked_by: "Who asked", arrived_over: "Arrived over N days ago", not_started: "Not started by who asked within N days",
  nobody: "Nobody watched it in N days", watched: "Watched by who asked", size_over: "Size over N GB", rating: "Rating", from_list: "Came from a list",
  alerted: "Who asked has open account alerts (Tracearr)" };
let careAlertState = "open";
let CARE = null, careFilter = "all", careSort = "size", careDraft = null;

function careRail(scope) {
  const it = (k, icon, l) => '<a href="#/discover/requests/' + esc(k) + '" class="' + esc(k === scope ? "on care" : "care") + '" id="rc-' + esc(k) + '"><svg><use href="#' + esc(icon) + '"/></svg>' + esc(l) + "</a>";
  return "<h5>Library care</h5>" + it("care", "i-shield", "Overview") + it("care-soon", "f-clock", "Leaving soon") + it("care-rules", "r-list", "Deletion rules") + it("care-alerts", "i-shield", "Account alerts") + it("care-history", "r-all", "History");
}

/* 0.8.10: Account alerts, what Tracearr's own rules flagged (shared accounts, too many streams, a new place...).
   Read from Tracearr when the page opens; acknowledged or dismissed in Tracearr. Never the IP address. */
function careAlertsHTML(a) {
  const chips = [["open", "Open"], ["done", "Acknowledged"], ["all", "All"]].map(([k, l]) => '<button type="button" class="chip' + (careAlertState === k ? " on" : "") + '" data-alerts="' + k + '">' + l + "</button>").join("");
  const head = '<div class="row" style="margin-bottom:8px"><b>Account alerts</b><span class="chips">' + chips + '</span><span class="sp"></span>' + (a.web ? '<a class="btn btn-s" href="' + esc(safeHref(a.web)) + '" target="_blank" rel="noopener noreferrer">Open Tracearr ↗</a>' : "") + "</div>" +
    '<p class="small muted" style="margin:0 0 10px">What the rules of Tracearr flagged: too many streams at once, too many places, a new country, an account not used… The rules live in Tracearr; acknowledge or dismiss them there. A custom rule can use "Who asked has open account alerts".</p>';
  if (!a.ok) return head + '<div class="empty">' + esc(a.msg || "Tracearr could not be read.") + "</div>";
  if (!a.items.length) return head + '<div class="empty">' + esc(careAlertState === "open" ? "No open alerts." : "No alerts.") + "</div>";
  return head + '<div class="panel" style="padding:0">' + a.items.map(x => '<div class="calert"><span class="csev ' + esc(x.severity) + '">' + esc(x.severity === "warning" ? "Warning" : x.severity === "high" ? "High" : "Low") + "</span>" +
    "<span><b>" + esc(x.rule || "Rule") + "</b>" + (x.detail ? '<br><small class="muted">' + esc(x.detail) + "</small>" : "") + "</span>" +
    "<span>" + esc(x.who || "?") + ' <small class="muted">· ' + esc(x.user ? "Reviewarr " + x.user : "no Reviewarr user") + "</small></span>" +
    "<span>" + esc(x.server || "") + ' <small class="muted">' + esc(SERVER_NAMES[x.type] || x.type || "") + "</small></span>" +
    '<span class="small muted">' + esc(x.at ? fmtWhen(x.at) : "") + (x.open ? "" : " · acknowledged") + "</span></div>").join("") + "</div>";
}

async function careBody(scope) {
  if (scope === "care-alerts") return careAlertsHTML(await api("/api/tracearr/alerts?state=" + encodeURIComponent(careAlertState)));
  if (scope === "care-history") {
    const h = await api("/api/care/history");
    return h && h.ok ? careHistoryHTML(h.items || []) : hubFailed(h, "Library care could not be loaded.");
  }
  CARE = await api("/api/care");
  if (!CARE || !CARE.ok) return hubFailed(CARE, "Library care could not be loaded.");
  if (scope === "care-soon") return careSoonHTML(CARE);
  if (scope === "care-rules") return careRulesHTML(CARE);
  return careOverviewHTML(CARE);
}

/* ---------------------------------------------------------------- pieces */
const careSize = n => rqSize(n);
const careDay = s => s ? fmtDate(s + "T12:00:00") : "";
function careLocked(j) { return !!j.setup && !j.unlocked; }
function careLockBar(j) {
  if (!j.setup) return '<div class="carelock"><span class="chip">First setup</span><span class="small muted">Nothing is set yet: the first Save asks for your password.</span></div>';
  if (j.unlocked) return '<div class="carelock"><span class="chip on">' + ico("unlock") + ' Editing · locks again in ' + esc(Math.max(1, Math.round(j.unlocked / 60))) + ' min</span><span class="sp"></span><button type="button" class="btn btn-s" id="care-lockbtn">Lock</button></div>';
  return '<div class="carelock"><span class="chip">' + ico("lock") + ' Locked</span><span class="small muted">To change anything here:</span><button type="button" class="btn btn-s btn-p" id="care-edit">Edit…</button></div>';
}
function careBanner(j, flow) {   // flow: the page says by itself that the daily run is in Preview
  let h = "";
  if (!j.arr) h += needBox("Library care", "arr", "It plans and deletes through them.");   // integmap.js (0.8.17)
  if (j.error) h += '<div class="banner"><b>Radarr / Sonarr</b><span class="muted">' + esc(j.error) + ": nothing is decided until they answer.</span></div>";
  if (j.watch && !j.watch.ok) h += '<div class="banner"><b>Watch data</b><span class="muted">' + esc(j.watch.why) + ". The daily run deletes nothing without it.</span></div>";
  if (!flow && j.settings && j.settings.preview_only) h += '<div class="banner carepre"><b>The daily run is in Preview</b><span class="muted">Nothing is deleted on its own.</span></div>';
  return h;
}
/* 0.9.5: how it works, in three steps; the switch of the daily run (Preview / On) is the second one */
function careFlowHTML(j) {
  const s = j.settings || {}, live = !s.preview_only, n = st => j.rules.filter(r => (r.state || "preview") === st).length, on = n("on"), pre = n("preview"), leaving = (j.kpis || {}).leaving || 0;
  const step = (k, title, text, side) => '<div class="cstep"><u>' + esc(k) + "</u><b>" + esc(title) + "</b><small>" + esc(text) + "</small>" + side + "</div>";
  const mode = (v, l) => '<button type="button" data-care="mode" data-live="' + esc(v) + '" aria-pressed="' + esc(live === (v === 1)) + '" class="' + esc(live === (v === 1) ? "on" : "") + '">' + esc(l) + "</button>";
  return '<div class="cflow">' +
    step(1, "Rules choose the titles", [on ? on + " on" : "none on", pre ? pre + " in preview" : ""].filter(Boolean).join(" · "), '<a class="btn btn-s" href="#/discover/requests/care-rules">Deletion rules</a>') + "<i>→</i>" +
    step(2, "The daily run applies them", live ? "Every day at " + String(s.hour).padStart(2, "0") + ":00" : "Preview: nothing is deleted", '<span class="cseg" role="group" aria-label="The daily run">' + mode(0, "Preview") + mode(1, "On") + "</span>") + "<i>→</i>" +
    step(3, s.ask_first ? "7 days' notice, then you decide" : "7 days' notice, then deleted", leaving ? plural(leaving, "title") + " leaving" : "Nothing leaving", '<a class="btn btn-s" href="#/discover/requests/care-soon">Leaving soon</a>') + "</div>";
}
/* the settings as they stand on the page, with the daily run in Preview or On */
function careSettingsNow(live) {
  return { hour: Number($("care-hour").value), preview_only: !live, ask_first: $("care-ask").checked, guard: $("care-guard").checked, guard_pct: Number($("care-pct").value) };
}
function careMode(live, scope) {
  if (live === !CARE.settings.preview_only) return;
  const body = careSettingsNow(live), title = live ? "Turn the daily run on" : "Back to Preview";
  const text = live ? "Titles chosen by the rules that are On get 7 days' notice, then " + (body.ask_first ? "wait for you in Leaving soon." : "are deleted.") : "Nothing will be deleted on its own.";
  const send = async () => {
    if (!await careSend("/api/care/settings", body, scope)) return false;
    toast(live ? "The daily run is on" : "Preview: nothing is deleted"); hubAgain(scope); return true;
  };
  if (careLocked(CARE)) return carePassword(title, text, async pw => {
    const r = await api("/api/care/unlock", pw);
    if (!r.ok) { toast(r.msg || "Wrong password", true); return false; }
    return send();
  });
  if (!live || !CARE.setup) return send();   // the very first save asks for the password by itself
  modal('<h3 style="margin-top:0">' + esc(title) + '?</h3><p class="note">' + esc(text) + '</p><div class="row" style="justify-content:flex-end;margin-top:12px"><button type="button" class="btn" id="care-mno">Cancel</button><button type="button" class="btn btn-p" id="care-mok">Turn on</button></div>');
  $("care-mno").onclick = closeModal;
  $("care-mok").onclick = () => { closeModal(); send(); };
}
/* 0.8.16: Asked by says who asked, or for a title a list added: who owns the list and its name */
function careAsked(t) {
  if (!t.list) return esc(t.owners.join(", "));
  const by = '<b class="cwho">' + esc(t.owners[0] || "") + "</b>";
  if (!t.source) return by;
  return by + '<small class="muted">' + esc(t.source === "Add to Radarr" || t.source === "Add to Sonarr" ? "added by hand" : "list · " + t.source) + "</small>";
}
const careFrom = t => [t.owners[0], t.source && !/^Add to (Radarr|Sonarr)$/.test(t.source) ? "list " + t.source : ""].filter(Boolean).join(" · ");   // plain text
function carePeople(t) {
  const st = { watched: "✓", started: "started", never: "never started", no_data: "no data" };
  return t.people.map(p => '<span class="small cwt ' + esc(p.state) + '">' + esc(p.user) + ": " + esc(st[p.state] || p.state) + (p.at && p.state !== "never" ? " · " + esc(careDay(p.at)) : "") + "</span>").join("<br>");
}
function carePlanText(t) {
  const p = t.plan || {};
  if (p.due) return '<span class="cplan del">✕ ' + esc(p.held === "guard" ? "Held (big batch)" : p.held === "ask" ? "Waiting for you" : "Leaves " + careDay(p.due)) + "</span>" + (p.why ? '<span class="chip">' + esc(p.why) + "</span>" : "") + (p.postponed_by ? '<span class="chip">postponed by ' + esc(p.postponed_by) + "</span>" : "");
  if (t.protected.length) return '<span class="cplan keep">' + ico("shield") + ' Protected</span>' + t.protected.map(x => '<span class="chip ok">' + esc(x) + "</span>").join("");
  if (t.no_data) return '<span class="cplan keep">Rules skip it</span><span class="chip">no watch data</span>';
  if (p.mode === "after") return '<span class="cplan watch">◷ ' + esc(p.days) + " days after it arrived</span>";
  if (p.mode === "watched") return '<span class="cplan watch">◷ Once watched by who asked</span>';
  return '<span class="cplan keep">Kept</span>';
}
function careRow(t) {
  const due = t.plan && t.plan.due;
  return '<div class="crow" data-ref="' + esc(t.ref) + '">' + poster(t.poster, t.title) +
    '<div class="ct"><b>' + (t.key ? '<a href="#/title/' + esc(encodeURIComponent(t.key)) + '">' + esc(t.label) + "</a>" : esc(t.label)) + "</b><small>" + esc(t.has_file === false ? "added " : "arrived ") + esc(careDay(t.arrived)) + " · " + esc(t.app === "radarr" ? "Radarr" : "Sonarr") + (t.kind === "anime" ? " · anime" : "") + "</small></div>" +
    '<div class="cw">' + careAsked(t) + "</div>" +
    '<div class="cs">' + esc(careSize(t.size)) + "</div>" +
    '<div class="cpp">' + carePeople(t) + (t.last_any ? '<br><span class="small muted">last watched ' + esc(careDay(t.last_any)) + "</span>" : "") + "</div>" +
    '<div class="cpl">' + carePlanText(t) + "</div>" +
    '<div class="ca">' + (due ? '<button type="button" class="btn btn-s" data-care="spare">Keep</button>' : '<button type="button" class="btn btn-s" data-care="plan">Plan…</button>') +
    '<button type="button" class="btn btn-s btn-d btn-r" data-care="del">Delete now…</button></div></div>';
}

/* ---------------------------------------------------------------- Overview */
function careOverviewHTML(j) {
  const s = j.settings || {}, k = j.kpis || {}, lk = careLocked(j) ? " disabled" : "";
  const kpi = (v, l, cls) => '<div class="ckpi"><b class="' + esc(cls || "") + '">' + esc(v) + "</b><small>" + esc(l) + "</small></div>";
  const hours = Array.from({ length: 24 }, (_, h) => '<option value="' + h + '"' + (h === s.hour ? " selected" : "") + ">" + String(h).padStart(2, "0") + ":00</option>").join("");
  const tog = (id, on, text) => '<label class="ctog"><input type="checkbox" id="' + esc(id) + '"' + (on ? " checked" : "") + lk + "><span>" + text + "</span></label>";
  const bins = Object.entries(j.bins || {}).map(([app, b]) => "<span>" + esc(app === "radarr" ? "Radarr" : "Sonarr") + "</span>" + (b.error ? '<span class="small muted">could not be read</span>'
    : b.path ? '<span class="small okline">✓ Recycling Bin ' + esc(b.path) + (b.days ? " · emptied after " + esc(plural(b.days, "day")) : "") + "</span>" : '<span class="small badline">✕ no Recycling Bin: deleted files are gone</span>')).join("");
  const counts = { all: j.titles.length, soon: j.titles.filter(t => t.plan && t.plan.due).length, never: j.titles.filter(t => !t.list && t.people.length && t.people.every(p => p.state === "never")).length,
    prot: j.titles.filter(t => t.protected.length).length, nodata: j.titles.filter(t => t.no_data).length };
  const chips = [["all", "All"], ["soon", "Leaving"], ["never", "Never started"], ["prot", "Protected"], ["nodata", "No watch data"]]
    .map(([f, l]) => '<span class="chip' + (careFilter === f ? " on" : "") + '" data-cf="' + esc(f) + '">' + esc(l) + "<b>" + esc(counts[f]) + "</b></span>").join("");
  return '<div class="rchead"><h3>Library care</h3><span class="small muted">What came in through Reviewarr: the requests and what your lists added. Everything else in Radarr / Sonarr is never touched.</span></div>' +
    careBanner(j, true) + careFlowHTML(j) +
    '<div class="ckpis">' + kpi(k.count || 0, "titles that came through Reviewarr") + kpi(careSize(k.size), "their size on disk") +
    kpi(k.leaving ? k.leaving + " · " + careSize(k.leaving_size) : "0", "leaving in the next 7 days", k.leaving ? "bad" : "") + kpi(k.freed ? careSize(k.freed) : "0 GB", "freed in the last 30 days (" + plural(k.freed_n || 0, "title") + ")", "ok") +
    kpi(k.no_data || 0, "without watch data (asked by users with no Plex / Jellyfin / Emby)", "mute") + "</div>" +
    '<div class="carecols"><div class="panel"><div class="clbl">Daily run settings</div>' + careLockBar(j) +
    '<div class="cform"><span>Runs at</span><div><select id="care-hour" aria-label="Runs at"' + lk + ">" + hours + '</select> <span class="small muted">' + esc(j.last_run ? "last run " + fmtDate(j.last_run) : "not run yet") + "</span></div>" +
    "<span>Ask me first</span>" + tog("care-ask", s.ask_first, "On: on its date a title waits in Leaving soon for your OK. Off: it goes on its own after the notice.") +
    "<span>Big batch guard</span>" + '<div>' + tog("care-guard", s.guard, "If one run would delete more than") + ' <input type="number" id="care-pct" aria-label="Percent of the titles" min="1" max="100" value="' + esc(s.guard_pct) + '"' + lk + ' class="cnum"> <span class="small">% of these ' + esc(k.count || 0) + " titles (at least 5), it stops and waits for you, with the password.</span></div></div>" +
    '<div class="row" style="margin-top:10px"><button type="button" class="btn btn-s" id="care-runprev">Run the preview now</button><span class="sp"></span><button type="button" class="btn btn-s btn-p" id="care-saveset"' + lk + ">Save</button></div></div>" +
    '<div class="panel"><div class="clbl">Can a delete be undone?</div><div class="small" style="margin-bottom:8px">Not from Reviewarr. Radarr and Sonarr can keep deleted files in their <b>Recycling Bin</b> (Settings › Media Management):</div>' +
    '<div class="cform">' + (bins || '<span class="small muted">Radarr / Sonarr are not set up.</span>') + "</div>" +
    '<div class="clbl" style="margin-top:14px">Watch data</div><div class="small ' + esc(j.watch && j.watch.ok ? "okline" : "badline") + '">' + esc(j.watch && j.watch.ok ? "✓ fresh (Plex / Jellyfin / Emby links" + (j.watch.source ? ", " + j.watch.source : "") + ")" : (j.watch && j.watch.why) || "missing") + "</div></div></div>" +
    '<div class="row" style="margin:18px 0 8px"><b>The titles</b><span class="chips" id="care-chips">' + chips + '</span><span class="sp"></span><select id="care-sort" aria-label="Sort">' +
    [["size", "Sort: size"], ["arrived", "Sort: arrived"], ["last", "Sort: last watched"]].map(([v, l]) => '<option value="' + v + '"' + (careSort === v ? " selected" : "") + ">" + l + "</option>").join("") + "</select></div>" +
    '<div class="panel ctable" id="care-rows">' + careRowsHTML(j) + "</div>" +
    '<p class="small muted">The chips say why a title is protected: rated or reviewed by anyone in Reviewarr, a note, a review being written, a show someone is watching, postponed with I\'m still watching, Don\'t delete. Delete now still works on a protected title and shows why.</p>';
}
function careRowsHTML(j) {
  const keep = { all: () => true, soon: t => t.plan && t.plan.due, never: t => !t.list && t.people.length && t.people.every(p => p.state === "never"), prot: t => t.protected.length, nodata: t => t.no_data }[careFilter] || (() => true);
  const rows = j.titles.filter(keep).sort((a, b) => careSort === "arrived" ? (a.arrived < b.arrived ? -1 : 1) : careSort === "last" ? ((a.last_any || "") < (b.last_any || "") ? -1 : 1) : b.size - a.size);
  return '<div class="crow h"><span></span><span>Title</span><span>Asked by</span><span>Size</span><span>Watched</span><span>Plan</span><span></span></div>' +
    (rows.length ? rows.map(careRow).join("") : '<div class="empty small">Nothing here.</div>');
}

/* ---------------------------------------------------------------- Leaving soon */
function careSoonHTML(j) {
  const rows = j.titles.filter(t => t.plan && t.plan.due).sort((a, b) => a.plan.due < b.plan.due ? -1 : 1);
  const held = rows.filter(t => t.plan.held === "guard");
  let h = '<div class="rchead"><h3>Leaving soon</h3><span class="small muted">Planned for deletion, with the date. Everyone sees them in Spotlight › Leaving soon; who asked can postpone once.</span></div>' + careBanner(j);
  if (held.length) {
    const size = held.reduce((n, t) => n + t.size, 0);
    h += '<div class="warnbox"><b class="badline">' + esc(plural(held.length, "title")) + " · " + esc(careSize(size)) + ' were due in one run</b><div class="small" style="margin:6px 0 10px">Over the guard (' + esc(j.settings.guard_pct) + "% of " + esc(j.kpis.count) + " titles). It can be a rule set wrong: nothing was deleted.</div>" +
      '<div class="row"><input type="password" id="care-gpw" placeholder="Password" autocomplete="current-password" style="max-width:220px">' + (ME.mfa ? '<input type="text" id="care-gcode" placeholder="Two-factor code" autocomplete="one-time-code" style="max-width:220px">' : "") + '' +
      '<button type="button" class="btn btn-p btn-del" id="care-gall">Delete all ' + esc(held.length) + '</button><a class="btn" href="#/discover/requests/care-rules">Turn the rule to Preview</a></div></div>';
  }
  if (!rows.length) return h + '<div class="empty">Nothing is planned. Titles appear here 7 days before they leave.</div>';
  return h + '<div class="panel ctable">' + rows.map(t => '<div class="crow soon" data-ref="' + esc(t.ref) + '">' + poster(t.poster, t.title) +
    '<div class="ct"><b>' + esc(t.label) + "</b><small>" + esc(t.list ? careFrom(t) : t.owners.join(", ")) + " · " + esc(careSize(t.size)) + "</small></div>" +
    '<div class="cpl">' + carePlanText(t) + "</div>" +
    '<div class="ca"><input type="date" class="cdate" value="' + esc(t.plan.due) + '" title="Change the date"><button type="button" class="btn btn-s" data-care="spare">Don\'t delete</button><button type="button" class="btn btn-s btn-d btn-r" data-care="delsoon">Delete</button></div></div>').join("") + "</div>";
}

/* ---------------------------------------------------------------- Rules */
function careRulesHTML(j) {
  const lk = careLocked(j);
  return '<div class="rchead"><h3>Deletion rules</h3><span class="small muted"><b>Off</b> does nothing · <b>Preview</b> only shows what it would choose · <b>On</b> is applied by the daily run</span></div>' +
    careBanner(j, true) + careLockBar(j) + '<div id="care-rules">' + j.rules.map(r => careRuleHTML(r, lk)).join("") + (careDraft ? careRuleHTML(careDraft, lk) : "") + "</div>" +
    '<button type="button" class="btn btn-s" id="care-new"' + (lk || careDraft ? " disabled" : "") + ">＋ New rule</button>" +
    '<p class="small muted">The rules never touch what anyone rated or reviewed, what has a note or a review being written, a show someone is watching, what was postponed or marked Don\'t delete, and what was asked by users without watch data.</p>';
}
function careDaysHTML(name, val, dis) {
  return '<span class="cdays">' + CARE_DAYS.map(d => '<button type="button" class="chip' + (d === val ? " on" : "") + '" data-days="' + d + '"' + dis + ">" + d + "</button>").join("") +
    '<input type="number" class="cnum" aria-label="Days" data-k="' + esc(name) + '" min="1" max="3650" value="' + esc(val || "") + '"' + dis + "> days</span>";
}
function careRuleHTML(r, lk) {
  const dis = lk ? " disabled" : "", st = r.state || "preview";
  const sel = '<select data-k="state" aria-label="State of the rule"' + dis + ">" + [["off", "Off"], ["preview", "Preview"], ["on", "On"]].map(([v, l]) => '<option value="' + v + '"' + (st === v ? " selected" : "") + ">" + l + "</option>").join("") + "</select>";
  const hits = r.id ? '<span class="small muted">today it would hit <b>' + esc(plural(r.hits || 0, "title")) + " · " + esc(careSize(r.hits_size)) + '</b></span><button type="button" class="btn btn-s" data-care="show"' + (r.hits ? "" : " disabled") + ">Show them</button>" : "";
  let body;
  if (r.builtin === "never_started") body = '<div class="small">Who asked has not started it within ' + careDaysHTML("days", r.days, dis) + " of its arrival.</div>";
  else if (r.builtin === "nobody") body = '<div class="small">Nobody watched it in ' + careDaysHTML("days", r.days, dis) + ' · "nobody" = every person on the servers through Tracearr (Plex, Jellyfin, Emby) or Tautulli (Plex), otherwise the users linked in Reviewarr.</div>';
  else body = '<div class="cfrow"><input type="text" data-k="name" maxlength="60" placeholder="Name of the rule" value="' + esc(r.name || "") + '"' + dis + "></div>" + careSpecHTML(r.spec || { items: [] }, dis) +
    '<div class="small" style="margin-top:6px">→ delete <input type="number" class="cnum" aria-label="Days before deleting" data-k="after" min="7" max="3650" value="' + esc(r.after || 7) + '"' + dis + "> days after it matches (the notice goes out at once, 7 days at least).</div>";
  return '<div class="crule ' + esc(st) + (lk ? " lk" : "") + '" data-rule="' + esc(r.id || "") + '"><div class="crh">' + sel + "<b>" + esc(r.name || "New rule") + "</b>" + (r.builtin ? '<span class="chip">built in</span>' : '<span class="chip vio">custom</span>') +
    (st === "preview" ? '<span class="chip amb">Preview</span>' : st === "on" && CARE && CARE.settings && CARE.settings.preview_only ? '<a class="chip amb" href="#/discover/requests/care">Waiting: the daily run is in Preview</a>' : "") + '<span class="sp"></span>' + hits + "</div>" + body +
    '<div class="crh" style="margin-top:8px"><span class="sp"></span>' + (!r.builtin && r.id ? '<button type="button" class="btn btn-s btn-d" data-care="rdel"' + dis + ">Remove</button>" : "") +
    (!r.id ? '<button type="button" class="btn btn-s" data-care="rcancel">Cancel</button>' : "") + '<button type="button" class="btn btn-s btn-p" data-care="rsave"' + dis + ">Save</button></div></div>";
}
/* 0.8.9: an AND / OR between every two conditions (AND binds first: a AND b OR c = (a AND b) OR c);
   a group is one condition in brackets, with its own AND / OR inside. Who asked: one of the users; rating: any source. */
function careJoins(items, op) { return (items || []).map((it, n) => n ? Object.assign({}, it, { join: it.join || op || "and" }) : it); }
function careJoinHTML(join, dis) {
  return '<select class="cjoin"' + dis + ">" + [["and", "AND"], ["or", "OR"]].map(([v, l]) => '<option value="' + v + '"' + (join === v ? " selected" : "") + ">" + l + "</option>").join("") + "</select>";
}
/* 0.9.9: a user who is not here any more stays the choice: a rule that deletes never passes to somebody else by itself */
const careNames = v => { const l = (CARE && CARE.users) || []; return v && !l.includes(v) ? [v].concat(l) : l; };
function carePieceHTML(p, dis) {
  const pk = p.p === "rating_under" ? "rating" : p.p;   // a rating condition of the first builder
  const sel = '<select data-pk' + dis + ">" + Object.entries(CARE_PIECES).map(([k, l]) => '<option value="' + k + '"' + (pk === k ? " selected" : "") + ">" + esc(l) + "</option>").join("") + "</select>";
  let v = "";
  if (p.p === "kind") v = '<select data-pv' + dis + ">" + [["movie", "Movie"], ["show", "Show"], ["anime", "Anime"]].map(([k, l]) => '<option value="' + k + '"' + (p.v === k ? " selected" : "") + ">" + l + "</option>").join("") + "</select>";
  else if (p.p === "asked_by") v = '<select data-pv' + dis + ">" + careNames(p.v).map(u => '<option value="' + esc(u) + '"' + (p.v === u ? " selected" : "") + ">" + esc(u + (CARE.users.includes(u) ? "" : " (no longer here)")) + "</option>").join("") + "</select>";
  else if (p.p === "rating" || p.p === "rating_under") {   // each source on its own scale: IMDb 7.5 / 10, Rotten Tomatoes 85 %, Letterboxd 3.75 / 5
    const srcs = (CARE && CARE.rating_sources) || { imdb: { name: "IMDb", of: 10, step: 0.1 } }, src = srcs[p.src] ? p.src : "imdb", sc = srcs[src] || { of: 10, step: 0.1 };
    const n = p.p === "rating_under" && p.n != null ? Math.round(p.n * sc.of / 10 * 100) / 100 : p.n;
    v = '<select data-ps' + dis + ">" + Object.entries(srcs).map(([k, x]) => '<option value="' + esc(k) + '"' + (src === k ? " selected" : "") + ">" + esc(x.name) + "</option>").join("") + "</select>" +
      '<select data-po' + dis + ">" + [["lt", "<"], ["le", "≤"], ["eq", "="], ["ge", "≥"], ["gt", ">"]].map(([k, l]) => '<option value="' + k + '"' + ((p.op || "lt") === k ? " selected" : "") + ">" + l + "</option>").join("") + "</select>" +
      '<input type="number" class="cnum" aria-label="Number" data-pn step="' + esc(sc.step) + '" min="0" max="' + esc(sc.of) + '" value="' + esc(n != null ? n : sc.of === 100 ? 60 : sc.of * 0.6) + '"' + dis + '><span class="small muted">' + esc(sc.of === 100 ? "%" : "/ " + sc.of) + "</span>";
  }
  else if (!["watched", "from_list", "alerted"].includes(p.p)) v = '<input type="number" class="cnum" aria-label="Number" data-pn min="1" value="' + esc(p.n != null ? p.n : p.p === "size_over" ? 50 : 90) + '"' + dis + ">" + '<span class="small muted">' + esc(p.p === "size_over" ? "GB" : "days") + "</span>";
  return '<span class="cpiece">' + sel + v + '<button type="button" class="btn-g btn-s" data-care="pdel"' + dis + ' title="Remove">✕</button></span>';
}
function careSpecHTML(spec, dis) {
  const items = careJoins(spec.items, spec.op);
  return '<div class="cspec">' + items.map((it, n) => (n ? careJoinHTML(it.join, dis) : "") + (it.items
    ? '<span class="cgrp"><span class="cbr">(</span>' + careJoins(it.items, it.op).map((p, m) => (m ? careJoinHTML(p.join, dis) : "") + carePieceHTML(p, dis)).join("") +
      '<button type="button" class="btn-g btn-s" data-care="padd-g"' + dis + ' title="Add a condition in the group">＋</button><span class="cbr">)</span></span>'
    : carePieceHTML(it, dis))).join("") +
    (items.length ? "" : '<span class="small muted">No condition yet.</span>') +
    '<button type="button" class="btn-g btn-s" data-care="padd"' + dis + '>＋ Condition</button><button type="button" class="btn-g btn-s" data-care="gadd"' + dis + ">＋ Group ( )</button></div>";
}
function careReadPiece(el) {
  const p = { p: el.querySelector("[data-pk]").value };
  const v = el.querySelector("[data-pv]"), n = el.querySelector("[data-pn]"), src = el.querySelector("[data-ps]"), op = el.querySelector("[data-po]");
  if (v) p.v = v.value.trim();
  if (n) p.n = Number(String(n.value).replace(",", "."));
  if (src) p.src = src.value;
  if (op) p.op = op.value;
  if (p.p === "rating_under") p.p = "rating";
  return p;
}
function careReadList(parent) {   // the conditions of a spec or of a group, with the AND / OR before each one
  const out = []; let join = "and";
  [...parent.children].forEach(ch => {
    if (ch.classList.contains("cjoin")) join = ch.value;
    else if (ch.classList.contains("cpiece") || ch.classList.contains("cgrp")) {
      const it = ch.classList.contains("cgrp") ? { items: careReadList(ch) } : careReadPiece(ch);
      if (out.length) it.join = join;
      out.push(it); join = "and";
    }
  });
  return out;
}
function careReadRule(box) {
  const id = Number(box.dataset.rule) || 0, old = (CARE.rules || []).find(r => r.id === id) || careDraft || {};
  const r = { id: id || undefined, state: box.querySelector('[data-k="state"]').value };
  const days = box.querySelector('[data-k="days"]'); if (days) r.days = Number(days.value);
  const name = box.querySelector('[data-k="name"]'); if (name) r.name = name.value.trim();
  const after = box.querySelector('[data-k="after"]'); if (after) r.after = Number(after.value);
  const spec = box.querySelector(".cspec");
  if (spec) r.spec = { items: careReadList(spec) };
  if (old.builtin) r.name = old.name;
  return r;
}
function careRedrawSpec(box, change, scope) {   // read the conditions, change them, draw them again (no half-edited DOM)
  const spec = box.querySelector(".cspec"); if (!spec) return;
  const s = { items: careReadList(spec) };
  change(s);
  spec.outerHTML = careSpecHTML(s, "");
  careWire(scope);
}

/* ---------------------------------------------------------------- History */
function careHistoryHTML(items) {
  return '<div class="rchead"><h3>History</h3><span class="small muted">Every delete of Library care, also in Settings › Security & log › Event log.</span></div>' +
    (!items.length ? '<div class="empty">Nothing was deleted yet.</div>' : '<div class="panel ctable"><div class="crow h hist"><span></span><span>Title</span><span>Asked by</span><span>Freed</span><span>When</span><span>Why</span><span>By</span></div>' +
      items.map(x => '<div class="crow hist">' + poster(x.poster, x.title) + '<div class="ct"><b>' + esc(x.title) + (x.seasons.length ? " · season " + esc(x.seasons.join(", ")) : "") + "</b></div><div>" + esc(x.owners.join(", ")) + "</div><div>" + esc(careSize(x.size)) +
        "</div><div>" + esc(fmtDate(x.at)) + '</div><div><span class="chip">' + esc(x.why || "Delete now") + '</span></div><div class="small muted">' + esc(x.by) + "</div></div>").join("") + "</div>");
}

/* ---------------------------------------------------------------- password, confirmations */
function carePassword(title, text, then) {
  modal('<h3 style="margin-top:0">' + esc(title) + '</h3><p class="note">' + esc(text) + '</p><div class="form" style="max-width:none"><input type="password" id="care-pw" placeholder="Password" autocomplete="current-password">' +
    (ME.mfa ? '<input type="text" id="care-code" placeholder="Two-factor code" autocomplete="one-time-code">' : "") + '</div><div class="row" style="justify-content:flex-end;margin-top:12px"><button type="button" class="btn" id="care-pwno">Cancel</button><button type="button" class="btn btn-p" id="care-pwok">Confirm</button></div>');
  $("care-pwno").onclick = closeModal;
  $("care-pw").focus();
  const go = async () => { const ok = await then({ password: $("care-pw").value, code: $("care-code") ? $("care-code").value.trim() : "" }); if (ok) closeModal(); };
  $("care-pwok").onclick = go;
  $("care-pw").onkeydown = e => { if (e.key === "Enter") go(); };
}
async function careSend(url, body, scope) {
  let r = await api(url, body);
  if (r && !r.ok && r.reauth) {   // the very first save: the password comes with it
    carePassword("Confirm with your password", "Library care deletes files on its own once it is set up.", async pw => {
      const again = await api(url, Object.assign({}, body, pw));
      if (!again.ok) { toast(again.msg || "Not saved", true); return false; }
      toast("Saved"); hubAgain(scope); return true;
    });
    return false;
  }
  if (!r || !r.ok) { toast((r && r.msg) || "Not saved", true); return false; }
  return true;
}
function careDeleteAsk(t, leaving) {
  const bins = (CARE && CARE.bins) || {}, b = bins[t.app] || {};
  modal('<h3 style="margin-top:0">Delete ' + esc(t.label) + '?</h3><p class="note">' + esc(t.app === "radarr" ? "Radarr deletes the movie with its files" : t.seasons.length ? "Sonarr deletes the files of season " + t.seasons.join(", ") + " and stops monitoring them; the other seasons stay" : "Sonarr deletes the series with its files") + " (" + esc(careSize(t.size)) + ").</p>" +
    '<div class="warnbox small"><b class="badline">The files are deleted for good.</b> ' + esc(b.path ? (t.app === "radarr" ? "Radarr" : "Sonarr") + " keeps them in its Recycling Bin (" + b.path + ") for a while." : (t.app === "radarr" ? "Radarr" : "Sonarr") + " has no Recycling Bin.") +
    (t.list ? "" : " " + esc(t.owners.join(", ")) + " get a notice and the request becomes Removed.") + "</div>" +
    '<label class="ctog" style="margin-top:10px"><input type="checkbox" id="care-excl"' + (t.app === "sonarr" && t.seasons.length ? " disabled" : "") + "><span>" +
    esc(t.app === "sonarr" && t.seasons.length ? "Sonarr's list exclusions take a whole series only: not for these seasons." : "Also add it to the list exclusions of " + (t.app === "radarr" ? "Radarr" : "Sonarr") + ": its own import lists will not add it again.") + "</span></label>" +
    (t.protected.length ? '<p class="small">Protected: ' + t.protected.map(x => '<span class="chip ok">' + esc(x) + "</span>").join("") + "</p>" : "") +
    '<div class="row" style="justify-content:flex-end;margin-top:14px"><button type="button" class="btn" id="care-dno">Cancel</button><button type="button" class="btn btn-p btn-del" id="care-dok">Delete ' + esc(careSize(t.size)) + "</button></div>");
  $("care-dno").onclick = closeModal;
  $("care-dok").onclick = async () => {
    $("care-dok").disabled = true;
    const body = { refs: [t.ref], leaving: !!leaving, exclude: !!($("care-excl") && $("care-excl").checked) };
    const r = await api("/api/care/delete", body);
    if (r && !r.ok && r.guard) {
      carePassword("Many titles at once", "Over the big batch guard: confirm with your password.", async pw => {
        const again = await api("/api/care/delete", Object.assign(body, pw));
        if (!again.ok) { toast(again.msg || "Not deleted", true); return false; }
        toast("Deleted"); hubAgain(rcAt.split("/")[2] || "care"); return true;
      });
      return;
    }
    closeModal();
    if (!r || !r.ok) { toast((r && r.msg) || "Not deleted", true); return; }
    toast("Deleted: " + t.label);
    hubAgain(rcAt.split("/")[2] || "care");
  };
}
function carePlanAsk(t) {
  const p = t.plan || {}, mode = p.mode || "keep", days = p.days || 90;
  const noWatch = t.no_data || t.list;
  modal('<h3 style="margin-top:0">' + esc(t.label) + '</h3><p class="note">' + esc(t.list ? "Added by " + careFrom(t) : "Asked by " + t.owners.join(", ")) + " · " + esc(careSize(t.size)) + " · " + esc(t.has_file === false ? "added " : "arrived ") + esc(careDay(t.arrived)) + "</p>" +
    '<div class="cplanbox"><label><input type="radio" name="cpm" value="keep"' + (mode === "keep" || mode === "spare" ? " checked" : "") + "> <b>Keep</b> <span class=\"small muted\">· the rules still apply</span></label>" +
    '<label><input type="radio" name="cpm" value="after"' + (mode === "after" ? " checked" : "") + "> <b>Delete</b> after " + careDaysHTML("pdays", days, "") + " from its arrival</label>" +
    '<label' + (noWatch ? ' class="dis"' : "") + '><input type="radio" name="cpm" value="watched"' + (mode === "watched" ? " checked" : "") + (noWatch ? " disabled" : "") + "> <b>Delete once who asked has watched it</b> <span class=\"small muted\">· " +
    esc(noWatch ? "no watch data for who asked" : "with a Me too, once all of them have") + "</span></label></div>" +
    '<p class="small muted">Before it goes: a notice 7 days ahead, Leaving soon in Spotlight, the protections checked again.</p><div class="row" style="justify-content:flex-end"><button type="button" class="btn" id="care-pno">Cancel</button><button type="button" class="btn btn-p" id="care-pok">Save</button></div>');
  const box = $("modalbox");
  careWireDays(box);
  $("care-pno").onclick = closeModal;
  $("care-pok").onclick = async () => {
    const m = (box.querySelector('input[name="cpm"]:checked') || {}).value || "keep";
    const r = await api("/api/care/plan", { ref: t.ref, mode: m, days: Number(box.querySelector('[data-k="pdays"]').value) });
    if (!r.ok) { toast(r.msg || "Not saved", true); return; }
    closeModal(); toast("Saved"); hubAgain("care");
  };
}
function careWireDays(root) {
  root.querySelectorAll("[data-days]").forEach(b => { b.onclick = () => {
    const wrap = b.closest(".cdays"); wrap.querySelectorAll("[data-days]").forEach(x => x.classList.toggle("on", x === b));
    wrap.querySelector("input").value = b.dataset.days;
  }; });
}

/* ---------------------------------------------------------------- wiring */
function careWire(scope) {
  const main = $("rcmain"); if (!main) return;
  const soon = CARE && CARE.titles ? CARE.titles.filter(t => t.plan && t.plan.due).length : 0;
  const rl = $("rc-care-soon"); if (rl && soon && !rl.querySelector("em")) rl.insertAdjacentHTML("beforeend", '<em class="hot">' + esc(soon) + "</em>");
  if (scope === "care-alerts") {
    main.querySelectorAll("[data-alerts]").forEach(b => b.onclick = async () => {
      const state = careAlertState = b.dataset.alerts, a = await api("/api/tracearr/alerts?state=" + encodeURIComponent(state));
      if (!main.isConnected || state !== careAlertState) return;   // another page, or another choice meanwhile
      main.innerHTML = careAlertsHTML(a); careWire(scope);
    });
    return;
  }
  if (!CARE || !CARE.ok || scope === "care-history") return;
  const edit = $("care-edit");
  if (edit) edit.onclick = () => carePassword("Edit Library care", "Rules delete files on their own. Your password" + (ME.mfa ? " and two-factor code open" : " opens") + " the settings for 15 minutes.", async pw => {
    const r = await api("/api/care/unlock", pw);
    if (!r.ok) { toast(r.msg || "Wrong password", true); return false; }
    hubAgain(scope); return true;
  });
  const lockb = $("care-lockbtn"); if (lockb) lockb.onclick = async () => { if (await took("/api/care/lock", {})) hubAgain(scope); };
  const find = el => { const row = el.closest("[data-ref]"); return row && CARE.titles.find(t => t.ref === row.dataset.ref); };
  main.onclick = async e => {
    const cf = e.target.closest("[data-cf]");
    if (cf) { careFilter = cf.dataset.cf; $("care-rows").innerHTML = careRowsHTML(CARE); document.querySelectorAll("#care-chips .chip").forEach(c => c.classList.toggle("on", c.dataset.cf === careFilter)); return; }
    const b = e.target.closest("[data-care]"); if (!b || b.disabled) return;
    const what = b.dataset.care, t = find(b);
    if (what === "mode") return careMode(b.dataset.live === "1", scope);
    if (what === "plan" && t) carePlanAsk(t);
    else if ((what === "del" || what === "delsoon") && t) careDeleteAsk(t, what === "delsoon");
    else if (what === "spare" && t) {
      const r = await api("/api/care/spare", { ref: t.ref });
      if (!r.ok) { toast(r.msg || "Not saved", true); return; }
      toast("It will not be deleted"); hubAgain(scope);
    } else careRuleClick(what, b, scope);
  };
  const sort = $("care-sort"); if (sort) sort.onchange = () => { careSort = sort.value; $("care-rows").innerHTML = careRowsHTML(CARE); };
  const runp = $("care-runprev"); if (runp) runp.onclick = async () => {
    runp.disabled = true; const r = await api("/api/care/preview", {}); runp.disabled = false;
    if (!r.ok) { toast(r.msg || "Not run", true); return; }
    toast(r.stopped ? "Stopped: " + r.stopped : "Preview: " + plural((r.would || []).length, "hit") + " of the rules in Preview, " + plural(r.planned || 0, "title") + " the rules switched on would plan");
  };
  const saveset = $("care-saveset"); if (saveset) saveset.onclick = async () => {
    const body = careSettingsNow(!CARE.settings.preview_only);
    if (await careSend("/api/care/settings", body, scope)) { toast("Saved"); hubAgain(scope); }
  };
  main.querySelectorAll(".cdate").forEach(inp => { inp.onchange = async () => {
    const t = find(inp); if (!t) return;
    const r = await api("/api/care/date", { ref: t.ref, day: inp.value });
    if (!r.ok) { toast(r.msg || "Not saved", true); inp.value = t.plan.due; return; }
    toast("It now leaves on " + careDay(inp.value)); hubAgain(scope);
  }; });
  const gall = $("care-gall"); if (gall) gall.onclick = async () => {
    const refs = CARE.titles.filter(t => t.plan && t.plan.held === "guard").map(t => t.ref);
    const r = await api("/api/care/delete", { refs, leaving: true, password: $("care-gpw").value, code: $("care-gcode") ? $("care-gcode").value.trim() : "" });
    if (!r.ok) { toast(r.msg || "Not deleted", true); return; }
    toast(plural((r.deleted || []).length, "title") + " deleted"); hubAgain(scope);
  };
  const nw = $("care-new"); if (nw) nw.onclick = () => { careDraft = { name: "", builtin: "", state: "preview", after: 7, spec: { items: [{ p: "kind", v: "movie" }] } }; viewRequests("care-rules"); };
  careWireDays(main);
  main.querySelectorAll("select[data-pk]").forEach(s => { s.onchange = () => {   // a new kind of condition: its own value field
    s.closest(".cpiece").outerHTML = carePieceHTML({ p: s.value }, ""); careWire(scope);
  }; });
  main.querySelectorAll("select[data-ps]").forEach(s => { s.onchange = () => {   // another rating source: its own scale (value set again)
    const piece = s.closest(".cpiece"), op = piece.querySelector("[data-po]");
    piece.outerHTML = carePieceHTML({ p: "rating", src: s.value, op: op ? op.value : "lt" }, ""); careWire(scope);
  }; });
}
async function careRuleClick(what, b, scope) {
  const box = b.closest(".crule"); if (!box) return;
  if (what === "show") {
    const id = Number(box.dataset.rule), r = (CARE.rules || []).find(x => x.id === id);
    const refs = new Set((r && r.hit_refs) || []), hit = CARE.titles.filter(t => refs.has(t.ref));
    modal('<h3 style="margin-top:0">' + esc(r ? r.name : "") + " · " + esc(plural(hit.length, "title")) + '</h3><div class="panel ctable">' + hit.map(t => '<div class="crow mini">' + poster(t.poster, t.title) + '<div class="ct"><b>' + esc(t.label) + "</b><small>" + esc(t.list ? careFrom(t) : t.owners.join(", ")) + " · " + esc(careSize(t.size)) + "</small></div></div>").join("") +
      '</div><div class="row" style="justify-content:flex-end;margin-top:12px"><button type="button" class="btn" id="care-shno">Close</button></div>');
    $("care-shno").onclick = closeModal;
    return;
  }
  if (what === "rcancel") { careDraft = null; viewRequests("care-rules"); return; }
  const pieceIndex = el => { const list = [...el.parentNode.children].filter(c => c.classList.contains("cpiece") || c.classList.contains("cgrp")); return list.indexOf(el); };
  if (what === "pdel") {
    const piece = b.closest(".cpiece"), grp = piece.parentNode.classList.contains("cgrp") ? piece.parentNode : null;
    const gi = grp ? pieceIndex(grp) : -1, pi = pieceIndex(piece);
    careRedrawSpec(box, s => {
      if (grp) { const g = s.items[gi]; g.items.splice(pi, 1); if (!g.items.length) s.items.splice(gi, 1); }
      else s.items.splice(pi, 1);
      if (s.items[0]) delete s.items[0].join;
    }, scope);
    return;
  }
  if (what === "padd") { careRedrawSpec(box, s => s.items.push(s.items.length ? { p: "watched", join: "and" } : { p: "watched" }), scope); return; }
  if (what === "padd-g") { const gi = pieceIndex(b.closest(".cgrp")); careRedrawSpec(box, s => s.items[gi].items.push({ p: "watched", join: "or" }), scope); return; }
  if (what === "gadd") { careRedrawSpec(box, s => s.items.push(Object.assign({ items: [{ p: "watched" }, { p: "arrived_over", n: 180, join: "or" }] }, s.items.length ? { join: "and" } : {})), scope); return; }
  if (what === "rdel") {
    const id = Number(box.dataset.rule);
    if (await careSend("/api/care/rules/" + id + "/delete", {}, scope)) { toast("Rule removed"); hubAgain(scope); }
    return;
  }
  if (what === "rsave") {
    const rule = careReadRule(box);
    if (await careSend("/api/care/rules", { rule }, scope)) { careDraft = null; toast("Rule saved"); hubAgain(scope); }
  }
}

/* ---------------------------------------------------------------- Spotlight › Leaving soon (every user) */
async function careLeaving(box) {
  const j = await api("/api/care/leaving");
  if (!box.isConnected || !j || !j.ok || !(j.items || []).length) { box.innerHTML = ""; return; }
  const when = d => d.days === 0 ? "today" : d.days === 1 ? "tomorrow" : "in " + d.days + " days";
  const tile = d => '<div class="nwc cleave" data-ref="' + esc(d.ref) + '">' + (d.key ? '<a href="#/title/' + esc(encodeURIComponent(d.key)) + '">' : "<div>") +
    '<span class="clwrap">' + poster(d.poster, d.title) + '<span class="clbadge">' + esc(when(d)) + "</span></span>" + (d.key ? "</a>" : "</div>") +
    '<b title="' + esc(d.title) + '">' + esc(d.title) + "</b><small>" + esc(careDay(d.due)) + (d.owners ? " · " + esc(d.owners.join(", ")) : "") + "</small>" +
    '<div class="nwrow">' + (isAdmin() ? '<button type="button" class="btn-g btn-s" data-cl="spare">Don\'t delete</button>' : "") +
    (d.can_postpone ? '<button type="button" class="btn-g btn-s" data-cl="still" title="30 more days, once">I\'m still watching</button>' : "") + "</div></div>";
  box.innerHTML = '<div class="h2">Leaving soon</div><p class="sub" style="margin:-6px 0 12px">These leave the library on the date shown: watch them while they are here.</p>' + rowHTML(j.items.map(tile).join(""), "nwrow");
  syncArrows(box);
  box.onclick = async e => {
    const b = e.target.closest("[data-cl]"); if (!b) return;
    const ref = b.closest("[data-ref]").dataset.ref;
    b.disabled = true;
    const r = b.dataset.cl === "still" ? await api("/api/care/postpone", { ref }) : await api("/api/care/spare", { ref });
    if (!r.ok) { b.disabled = false; toast(r.msg || "Not saved", true); return; }
    toast(b.dataset.cl === "still" ? "Postponed to " + careDay(r.due) : "It will not be deleted");
    careLeaving(box);
  };
}
/* second row after the seasonal one, once both are there */
function carePlaceLeaving() {
  const box = $("nw-leave"), daily = $("nw-daily"); if (!box || !daily) return;
  const seas = daily.querySelector(".h2.seas");
  if (!seas) return;
  let end = seas.nextElementSibling; while (end && !end.classList.contains("rowwrap")) end = end.nextElementSibling;
  if (end && end.nextElementSibling !== box) end.after(box);
}
