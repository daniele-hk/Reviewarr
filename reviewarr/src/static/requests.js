/* ======================================================================
   REQUESTS (0.8.7): the Request button of a Discover title page (Request, Requested ▾, Approved,
   Downloading, In Radarr / Sonarr; it changes in place after the click), the seasons window, the small window over
   the page, and the Discover part of Settings › Users (admins: permissions, pause, quality; the users' lists read
   only, with Suspend / Resume). The Request center itself (Discover › Requests) is reqcenter.js. Only admins add
   straight to Radarr / Sonarr (dschide.js keeps that button). Uses app.js helpers at call time (api, esc, modal,
   closeModal, toast, ago, go, isAdmin, plural), so it loads before app.js.
   ====================================================================== */
const RQ_STATE = { pending: ["req", "b-send", "Requested"], approved: ["apv", "f-clock", "Approved"], dl: ["dl", "m-down", "Downloading"],
  available: ["ok", "m-check", "In library"], declined: ["dec", "m-x", "Declined"], failed: ["dec", "m-x", "Failed"],
  removed: ["dec", "m-x", "Removed"] };   // 0.8.9: deleted by Library care, can be asked again

function rqChip(state, label) {
  const s = RQ_STATE[state] || RQ_STATE.approved;
  return `<span class="rqst ${esc(s[0])}"><svg><use href="#${esc(s[1])}"/></svg>${esc(label || s[2])}</span>`;
}
function rqSize(n) {
  if (!n) return "—";
  return n >= 1e12 ? (n / 1e12).toFixed(1) + " TB" : n >= 1e9 ? Math.round(n / 1e9) + " GB" : Math.max(1, Math.round(n / 1e6)) + " MB";
}
function setReqWaiting(n) {   // the number of Requests (menu and Discover bar): waiting for managers, your own on the way for the others
  document.querySelectorAll("[data-rqn]").forEach(el => { el.hidden = !n; el.textContent = el.dataset.rqn === "full" ? (n > 999 ? "999+" : n) : n > 9 ? "9+" : n; });
}

/* ---------------------------------------------------------------- a small window over the page (Decline, Requested ▾) */
let rqPopEl = null, rqPopAt = null;
/* under its button, or over it where there is no room: the menu at the bottom and the keyboard of a phone take their part (0.9.9) */
function rqPopPlace() {
  if (!rqPopEl) return;
  const r = rqPopAt.rvRect(), w = rqPopEl.offsetWidth, h = rqPopEl.offsetHeight, v = window.visualViewport, nav = $("bnav") && $("bnav").rvRect();
  const top0 = (v ? v.offsetTop / ZF() : 0) + 8, seen = v ? (v.offsetTop + v.height) / ZF() : zH(), low = Math.min(seen, nav && nav.height ? nav.top : seen) - 8;
  const top = r.bottom + 8 + h <= low ? r.bottom + 8 : r.top - 8 - h >= top0 ? Math.min(r.top - 8 - h, low - h) : low - h;
  rqPopEl.style.top = Math.max(top0, top) + "px";
  rqPopEl.style.left = Math.max(8, Math.min(zW() - w - 8, r.right - w)) + "px";
}
/* one press at a time: the button waits for the answer */
async function rqOnce(b, fn) {
  if (b.disabled) return;
  b.disabled = true;
  try { await fn(); } finally { b.disabled = false; }
}
function rqPopClose() { if (rqPopEl) { rqPopEl.remove(); rqPopEl = null; } }
function rqPop(anchor, html) {
  rqPopClose();
  const el = document.createElement("div");
  el.className = "rqpop";
  el.innerHTML = html;
  document.body.appendChild(el);
  rqPopEl = el; rqPopAt = anchor;
  rqPopPlace();
  return el;
}
document.addEventListener("mousedown", e => { if (rqPopEl && !rqPopEl.contains(e.target) && !e.target.closest("[data-rqpop]")) rqPopClose(); });
document.addEventListener("keydown", e => { if (e.key === "Escape" && rqPopEl) rqPopClose(); });
// a page that moves closes it, unless the user is writing in it (the keyboard of a phone moves the page)
window.addEventListener("scroll", () => { if (rqPopEl && rqPopEl.contains(document.activeElement)) rqPopPlace(); else rqPopClose(); }, { passive: true });
if (window.visualViewport) window.visualViewport.addEventListener("resize", rqPopPlace);

/* ---------------------------------------------------------------- the title page */
function rqButtonHTML(j) {
  const d = j.dsc, r = d && d.req;
  if (d && d.arr) {
    const app = d.arr.app === "radarr" ? "Radarr" : "Sonarr";
    return `<button type="button" class="btn" id="dsc-arr" title="Add it to ${esc(app)}, monitored">＋ Add to ${esc(app)}</button>`;
  }
  if (!r) return "";
  if (r.state === "pending") return `<button type="button" class="btn rqbtn on${esc(r.fresh ? " rqflash" : "")}" id="rq-menu" data-rqpop="1" aria-haspopup="true" title="${esc(r.by ? "Requested by " + r.by : "Requested")}"><svg><use href="#b-send"/></svg>Requested ▾</button>`;
  if (r.state === "dl") return rqChip("dl", "Downloading" + (r.pct != null ? " · " + r.pct + " %" : ""));
  if (r.state === "approved") return rqChip("approved");
  if (r.state === "available") return rqChip("available");
  if (r.state === "in_arr") return rqChip("available", "In " + (r.app === "radarr" ? "Radarr" : "Sonarr"));
  if (r.can) return `<button type="button" class="btn rqbtn" id="rq-go"><svg><use href="#b-send"/></svg>Request</button>`;
  if (r.paused) return '<button type="button" class="btn" disabled title="An admin paused your requests">Requests paused</button>';
  if (r.not_out) return '<button type="button" class="btn" disabled title="You can request it once it is out">Request · not out yet</button>';
  return "";
}
function rqRedraw(j) {   // the button changes in place: no reload (a title page is not drawn again by route())
  const slot = $("rqslot"); if (!slot) return;
  slot.innerHTML = rqButtonHTML(j);
  if (typeof dscLast !== "undefined") dscLast = null;   // Discover asks again: the poster gets its mark
  wireReq(j);
}
function wireReq(j) {
  const r = j.dsc && j.dsc.req; if (!r) return;
  const asked = res => {
    Object.assign(r, { state: res.auto ? "approved" : "pending", id: res.id, mine: true, can: false, voted: false, votes: 0, fresh: true });
    rqRedraw(j);
    r.fresh = false;
  };
  if ($("rq-go")) $("rq-go").onclick = () => {
    if (r.seasons && r.seasons.length > 1) return rqSeasons(j, asked);
    rqSend(j.key, null, asked, $("rq-go"));
  };
  if ($("rq-menu")) $("rq-menu").onclick = () => {
    const b = $("rq-menu");
    if (rqPopEl) return rqPopClose();
    const rows = [];
    if (r.mine) rows.push('<button type="button" class="rqmi bad" data-a="cancel">Cancel request<small>Only while it waits</small></button>');
    else rows.push(`<button type="button" class="rqmi" data-a="vote">${r.voted ? "✓" : ico("thumb")} Me too<small>${esc(r.voted ? "Click to take it back" : "A notice when it arrives; it moves the request up")}</small></button>`);
    if (r.manage) rows.push('<button type="button" class="rqmi" data-a="open">Open in Requests<small>Approve or decline it</small></button>');
    const el = rqPop(b, rows.join(""));
    el.onclick = e => {
      const a = e.target.closest("[data-a]"); if (!a) return;
      rqPopClose();
      if (a.dataset.a === "open") return go("discover/requests/pending");
      rqOnce(b, () => answer(a));
    };
    const answer = async a => {
      const res = a.dataset.a === "cancel" ? await api("/api/requests/" + encodeURIComponent(r.id) + "/cancel", {})
        : await api("/api/requests/" + encodeURIComponent(r.id) + "/vote", { on: !r.voted, key: j.key });
      if (!res.ok) { toast(res.msg || "Not saved", true); return; }
      toast(a.dataset.a === "cancel" ? "Request cancelled" : r.voted ? "Me too taken back" : "You get a notice when it arrives");
      if (a.dataset.a === "cancel") Object.assign(r, { state: "", id: null, mine: false, can: true });
      else Object.assign(r, { voted: !r.voted, votes: res.votes });
      refreshReqWaiting();
      rqRedraw(j);
    };
  };
}
async function rqSend(key, seasons, after, btn) {
  if (btn) btn.disabled = true;
  const res = await api("/api/requests", seasons ? { key, seasons } : { key });
  if (btn) btn.disabled = false;
  if (!res.ok) { toast(res.msg || "Not requested", true); return false; }
  toast(res.auto ? "Approved: it is on its way" : "Requested: an admin will look at it");
  refreshReqWaiting();
  if (after) after(res);
  return true;
}
function rqSeasons(j, after) {
  const r = j.dsc.req;
  modal(`<h3 style="margin-top:0">Request ${esc(j.title || j.label)}</h3>
    <p class="note">${esc(r.app === "radarr" ? "Radarr" : "Sonarr")} will use the quality your admin chose for you.</p>
    <div class="rqseas">
      <label class="all"><input type="radio" name="rqs" value="all" checked> <b>The whole show</b><span class="sp"></span><small>every season, the future ones too</small></label>
      <label><input type="radio" name="rqs" value="some"> <b>Only these seasons</b><span class="sp"></span><small>only them, no future seasons</small></label>
      ${r.seasons.map(n => `<label class="sub"><input type="checkbox" data-s="${esc(n)}"> Season ${esc(n)}</label>`).join("")}
    </div>
    <div class="row" style="margin-top:12px"><span class="small muted">${esc(r.auto ? "Auto-approved for you: it goes straight to " + (r.app === "radarr" ? "Radarr." : "Sonarr.") : "An admin will look at it; you get a notice either way.")}</span>
      <span class="sp"></span><button type="button" class="btn-g" id="rqs-no">Cancel</button><button type="button" class="btn-p rqbtn" id="rqs-go">Request</button></div>`);
  const box = $("modalbox");
  box.querySelectorAll("[data-s]").forEach(c => { c.onchange = () => { box.querySelector('[name="rqs"][value="some"]').checked = true; }; });
  $("rqs-no").onclick = closeModal;
  $("rqs-go").onclick = async () => {
    const some = box.querySelector('[name="rqs"][value="some"]').checked;
    const picked = [...box.querySelectorAll("[data-s]:checked")].map(c => Number(c.dataset.s));
    if (some && !picked.length) { toast("Choose at least one season", true); return; }
    await rqSend(j.key, some ? picked : null, res => { closeModal(); after(res); }, $("rqs-go"));
  };
}

/* ---------------------------------------------------------------- the number of Requests */
async function refreshReqWaiting() {
  try { const c = await api("/api/requests/counts"); if (c && c.ok) { STATE.req_waiting = c.badge; STATE.may_issue = c.may_issue; setReqWaiting(c.badge); } } catch (e) { /* the next poll tries again */ }
}

/* ---------------------------------------------------------------- Settings › Users, the Discover part (admins)
   Its own box under Account & media server: permissions as in Seerr, a pause, the quality of each user's requests.
   "Defaults for new users" is the first line; a user without their own permissions follows it. */
const UD_PERMS = [["request", "Request", "The Request button on Discover."], ["movie", "Movies", "", 1], ["show", "Shows", "", 1], ["anime", "Anime", "", 1],
  ["released_only", "Only titles already out", "No requests for movies still in theaters or only announced.", 1],
  ["auto_movie", "Auto-approve movies", "Requests go straight to Radarr."], ["auto_show", "Auto-approve shows and anime", "Requests go straight to Sonarr."],
  ["manage", "Manage requests", "Approve and decline the others' requests (Pending, All, Stats)."],
  ["see_others", "See the others' requests", "Who asked what, in All. Off: only \"Requested\" on the poster."],
  ["issues", "Report issues", "Report a problem (⋯ on the page of a title) on library titles; the admins see it in Media hub › Issues."],
  ["lists", "Requests from lists", "They link their own lists in Media hub › My lists; new titles become their requests (auto-approved only with Auto-approve)."]];
let udData = null;
function udChips(p, admin) {
  if (admin) return '<span class="udchip ok">Everything</span>';
  const c = [];
  if (p.paused) c.push('<span class="udchip bad">' + ico("pause") + ' Paused</span>');
  if (p.request) c.push('<span class="udchip vio">Request</span>');
  if (p.auto_movie && p.auto_show) c.push('<span class="udchip ok">Auto</span>');
  else if (p.auto_movie) c.push('<span class="udchip ok">Auto: movies</span>');
  else if (p.auto_show) c.push('<span class="udchip ok">Auto: shows</span>');
  if (p.manage) c.push('<span class="udchip">Manage requests</span>');
  return c.join("") || '<span class="udchip">No requests</span>';
}
async function udDiscover() {
  const box = $("udsc"); if (!box) return;
  const [d, o] = await Promise.all([api("/api/users/discover"), api("/api/requests/options")]);
  if (!$("udsc")) return;
  if (!d.ok) { box.innerHTML = `<div class="small muted">${esc(d.msg || "Discover settings could not be loaded")}</div>`; return; }
  udData = { d, o: o && o.ok ? o : { lost: true } };
  const qName = (kind, q) => {
    const app = kind === "movie" ? "radarr" : "sonarr", list = ((udData.o[app] || {}).profiles) || [];
    const id = (q && q.profile) || 0;
    return id ? ((list.find(p => p.id === id) || {}).name || "profile " + id) : "defaults";
  };
  const qLine = q => ["movie", "show", "anime"].map(k => qName(k, (q || {})[k])).join(" · ");
  const dq = d.quality_defaults, dqLine = ["movie", "show", "anime"].map(k => qName(k, dq[k]).replace(/^defaults$/, "—")).join(" · ");
  box.innerHTML = `<h3>Discover</h3><p class="note">Requests: who may ask, who is approved straight away, and the quality of what they ask (a Radarr / Sonarr profile each, so "4K" is simply a profile). Admins always have everything and add straight to Radarr / Sonarr.</p>
    <table class="utab"><tbody><tr><th>User</th><th>Permissions</th><th>Quality · movies · shows · anime</th><th>Requests · 30 days</th><th></th></tr>
    <tr class="uddef"><td><i>Defaults for new users</i></td><td>${udChips(d.defaults, false)}</td><td class="small">${esc(dqLine)}</td><td></td><td style="text-align:right"><button type="button" class="btn-g btn-s" data-ud="">Edit</button></td></tr>
    ${d.users.map(u => `<tr><td><b>${esc(u.username)}</b>${u.own || u.admin ? "" : '<div class="small dim">follows the defaults</div>'}</td><td>${udChips(Object.assign({}, u.perms, { paused: u.paused }), u.admin)}${(u.lists || []).length ? `<span class="udchip">${esc(plural(u.lists.length, "list"))}</span>` : ""}${(u.lists || []).some(l => l.suspended) ? `<span class="udchip bad">${esc(u.lists.filter(l => l.suspended).length + " suspended")}</span>` : ""}</td>
      <td class="small">${esc(u.admin ? "—" : qLine(u.quality))}</td><td class="small">${esc(u.requests ? u.requests + " · " + rqSize(u.size) : "—")}</td>
      <td style="text-align:right">${u.admin ? (u.username.toLowerCase() === String(ME.user || "").toLowerCase() ? '<button type="button" class="btn-g btn-s" data-udlists="1" title="Your own lists: Discover › Media hub › My lists">Lists</button>' : "")
        : `<button type="button" class="btn-g btn-s" data-ud="${esc(u.username)}">Edit</button>`}</td></tr>`).join("")}</tbody></table>`;
  box.querySelectorAll("[data-ud]").forEach(b => { b.onclick = () => udEdit(b.dataset.ud); });
  box.querySelectorAll("[data-udlists]").forEach(b => { b.onclick = () => goFrom("discover/requests/lists", "Settings › Users"); });
}
function udEdit(name) {
  const { d, o } = udData, def = !name, u = def ? null : d.users.find(x => x.username === name);
  if (!def && !u) return;
  const p = def ? d.defaults : u.perms, q = def ? d.quality_defaults : (u.quality || {});
  const sel = (kind, cur) => {
    const app = kind === "movie" ? "radarr" : "sonarr", O = { profiles: ((o[app] || {}).profiles || []).slice(), roots: ((o[app] || {}).roots || []).slice() };
    // 0.9.9: what is set now is always among the choices, also when Radarr / Sonarr did not answer: Save never changes it by itself
    if (cur && cur.profile && !O.profiles.some(x => x.id === cur.profile)) O.profiles.unshift({ id: cur.profile, name: "Profile " + cur.profile });
    if (cur && cur.root && !O.roots.some(x => x.path === cur.root)) O.roots.unshift({ path: cur.root });
    const first = def ? (kind === "anime" ? '<option value="0">Same as shows</option>' : '<option value="0">Choose…</option>') : '<option value="0">Same as the defaults</option>';
    return `<div class="row" style="gap:8px"><select data-qp="${esc(kind)}">${first}${O.profiles.map(x => `<option value="${esc(x.id)}" ${esc(cur && cur.profile === x.id ? "selected" : "")}>${esc(x.name)}</option>`).join("")}</select>
      <select data-qr="${esc(kind)}"><option value="">${esc(def ? "Choose a folder…" : "Same as the defaults")}</option>${O.roots.map(x => `<option value="${esc(x.path)}" ${esc(cur && cur.root === x.path ? "selected" : "")}>${esc(x.path)}</option>`).join("")}</select></div>`;
  };
  modal(`<h3 style="margin-top:0">${esc(def ? "Discover · defaults for new users" : "Discover · " + name)}</h3>
    <div class="cols2 udcols"><div><h4 style="margin-top:0">Permissions</h4>
      ${def ? "" : `<label class="udown"><input type="checkbox" id="ud-own" ${esc(u.own ? "checked" : "")}> Own permissions <span class="small muted">(off: the defaults)</span></label>`}
      <div id="ud-perms">${UD_PERMS.map(([k, l, h, ind]) => `<label class="udp ${esc(ind ? "ind" : "")}"><input type="checkbox" data-p="${esc(k)}" ${esc(p[k] ? "checked" : "")}><span><b>${esc(l)}</b>${h ? `<small>${esc(h)}</small>` : ""}</span></label>`).join("")}</div>
      ${def ? "" : `<h4>Requests paused</h4><div class="row" style="gap:8px">${u.paused
        ? `<span class="small" style="color:var(--bad)">${esc("Paused" + (u.paused_until && u.paused_until !== "forever" ? " until " + fmtDate(u.paused_until) : ""))}</span><button type="button" class="btn-g btn-s" id="ud-resume">Resume</button>`
        : '<select id="ud-days"><option value="forever">Until I lift it</option><option value="7">7 days</option><option value="30">30 days</option></select><button type="button" class="btn-g btn-s btn-d" id="ud-pause">' + ico("pause") + ' Pause requests</button>'}</div>`}
    </div><div><h4 style="margin-top:0">Quality</h4><p class="small muted" style="margin-top:0">Read from Radarr / Sonarr.</p>
      ${rcLost(o) ? `<p class="small" style="color:var(--bad)">${esc("Radarr or Sonarr did not answer: quality and folder stay as they are.")}</p>` : ""}
      <div class="small">Movies · Radarr</div>${sel("movie", q.movie)}<div class="small" style="margin-top:10px">Shows · Sonarr</div>${sel("show", q.show)}
      <div class="small" style="margin-top:10px">Anime · Sonarr</div>${sel("anime", q.anime)}
      ${def ? "" : `<h4>${esc(name + "'s lists")}</h4><p class="small muted" style="margin-top:0">${esc("Read only: " + name + " adds and edits them in Media hub › My lists. Suspend stops the requests from a list until you resume it; " + name + " sees your reason and can fix the list meanwhile.")}</p><div id="ud-lists">${udListsHTML(u.lists || [])}</div>`}</div></div>
    <div class="row" style="margin-top:14px"><span class="sp"></span><button type="button" class="btn-g" id="ud-no">Cancel</button><button type="button" class="btn-p" id="ud-save">Save</button></div>`);
  const box = $("modalbox"), own = $("ud-own");
  const sync = () => { if (own) box.querySelectorAll("[data-p]").forEach(c => { c.disabled = !own.checked; }); };
  if (own) { own.onchange = sync; sync(); }
  $("ud-no").onclick = closeModal;
  const send = async body => {
    const r = await api("/api/users/discover", Object.assign({ username: name }, body));
    if (!r.ok) { toast(r.msg || "Not saved", true); return false; }
    return true;
  };
  const pause = async v => { if (await send({ paused: v })) { toast(v ? "Requests paused for " + name : "Requests resumed for " + name); closeModal(); udDiscover(); } };
  if ($("ud-pause")) $("ud-pause").onclick = () => { const v = $("ud-days").value; pause(v === "forever" ? "forever" : Number(v)); };
  if ($("ud-resume")) $("ud-resume").onclick = () => pause("");
  if (u) udWireLists(u);
  $("ud-save").onclick = async () => {
    const perms = {}; box.querySelectorAll("[data-p]").forEach(c => { perms[c.dataset.p] = c.checked; });
    const quality = {}; ["movie", "show", "anime"].forEach(k => { quality[k] = { profile: Number(box.querySelector(`[data-qp="${k}"]`).value) || 0, root: box.querySelector(`[data-qr="${k}"]`).value }; });
    const body = def ? { defaults: perms, quality } : { perms: own && own.checked ? perms : null, quality };
    if (await send(body)) { toast("Saved"); closeModal(); udDiscover(); }
  };
}

function udListsHTML(lists) {
  if (!lists.length) return '<div class="small muted">No lists.</div>';
  return lists.map(l => `<div class="udl${esc(l.suspended ? " sus" : "")}" data-l="${esc(l.id)}"><div><b>${esc(l.label)}</b> <span class="small muted">${esc(l.label === l.name ? l.ref : l.name + " · " + l.ref)}</span>
    <div class="small ${esc(l.suspended || l.error ? "" : "muted")}" ${l.suspended || l.error ? 'style="color:var(--bad)"' : ""}>${esc(l.suspended ? "Suspended " + ago(l.suspended) + (l.reason ? " · “" + l.reason + "”" : "")
      : l.error ? l.error : !l.ready ? "Not looked at yet" : plural(l.count, "title") + " · last look " + ago(l.last_run) + (l.last_new ? " · " + plural(l.last_new, "request") + " at the last look" : ""))}</div>
    ${l.reply ? `<div class="small">${esc("Reply " + ago(l.reply_at) + ": “" + l.reply + "”")}</div>` : ""}</div>
    ${l.suspended ? '<button type="button" class="btn-g btn-s" data-lon="1">Resume</button>' : '<button type="button" class="btn-g btn-s btn-d" data-lsus="1" data-rqpop="1">' + ico("pause") + ' Suspend</button>'}</div>`).join("");
}
function udWireLists(u) {
  const set = async (id, on, reason) => {
    const r = await api("/api/users/discover/lists/suspend", { id, on, reason: reason || "" });
    if (!r.ok) { toast(r.msg || "Not saved", true); return; }
    u.lists = u.lists.map(l => l.id === id ? r.list : l);
    $("ud-lists").innerHTML = udListsHTML(u.lists); udWireLists(u);
    toast(on ? "List suspended: " + u.username + " gets a notice" : "List resumed");
    udDiscover();
  };
  document.querySelectorAll("#ud-lists .udl").forEach(row => {
    const id = Number(row.dataset.l), l = u.lists.find(x => x.id === id);
    const on = row.querySelector("[data-lon]"), sus = row.querySelector("[data-lsus]");
    if (on) on.onclick = () => set(id, false);
    if (sus) sus.onclick = () => {
      if (rqPopEl) return rqPopClose();
      rqPop(sus, `<b>${esc("Suspend “" + (l ? l.label : "the list") + "”?")}</b><div class="small muted" style="margin:2px 0 8px">${esc(u.username + " gets a notice. A reason is optional.")}</div>
        <input type="text" id="ud-why" maxlength="300" placeholder="Reason (optional)"><div class="row" style="margin-top:9px;justify-content:flex-end"><button type="button" class="btn-g btn-s" id="ud-why-no">Cancel</button><button type="button" class="btn-g btn-s btn-d" id="ud-why-go">Suspend</button></div>`);
      const go2 = () => { const why = $("ud-why").value; rqPopClose(); set(id, true, why); };
      $("ud-why").focus();
      $("ud-why").onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); go2(); } };
      $("ud-why-no").onclick = rqPopClose;
      $("ud-why-go").onclick = go2;
    };
  });
}
