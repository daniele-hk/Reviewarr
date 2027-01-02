/* ======================================================================
   SETTINGS › USERS (moved out of app.js in 0.7.3; Media server column with Unlink).
   Uses app.js helpers at call time (api, esc, sbox, toast, modal, confirmAuth, refreshAuth, STATE, ...),
   so it loads before app.js.
   ====================================================================== */
// 0.7.4: the users' own AI servers on the home network (aikeys.py): Allow asks your password, Refuse and Revoke do not.
// A waiting request is hard to miss: a count on Settings (sidebar, More, the Users tab) and a bar on every Settings page.
function setAiWaiting(n) {
  document.querySelectorAll("[data-ain]").forEach(el => { el.hidden = !n; el.textContent = n > 9 ? "9+" : n; });
}
async function aiWaitBar() {
  const box = $("aiwait");
  if (!box || !(STATE.ai_waiting > 0)) { if (box) box.innerHTML = ""; return; }
  const r = await api("/api/ai-hosts"), w = (r.hosts || []).filter(h => h.state === "waiting");
  if (!$("aiwait") || !w.length) return;
  const more = w.length > 1 ? " and " + plural(w.length - 1, "more request") : "";
  box.innerHTML = `<div class="reqbar"><span class="ic">!</span><span class="t"><b>${esc(w[0].owner)}</b> asks to use an AI server on your network: <code>${esc(w[0].host + ":" + w[0].port)}</code>${esc(more)}. Reviewarr does not connect to it until you decide.</span><button class="btn-p btn-s" id="aiwait-go">Review</button></div>`;
  $("aiwait-go").onclick = async () => {
    if (!location.hash.startsWith("#/settings/users")) { go("settings/users"); await new Promise(res => setTimeout(res, 400)); }
    const t = document.querySelector(".ah"); if (t) t.scrollIntoView({ block: "center", behavior: "smooth" });
  };
}

function aiHostsPanel(rows) {
  if (!rows.length) return "";
  const when = h => h.state === "waiting" ? "asked " + fmtDate(h.asked) : (h.state === "allowed" ? "allowed " : "not allowed ") + fmtDate(h.decided) + (h.by ? " by " + h.by : "");
  const pill = { waiting: '<span class="pill warn">Waiting</span>', allowed: '<span class="pill ok">Allowed</span>', refused: '<span class="pill bad">Not allowed</span>' };
  const btn = h => h.state === "allowed" ? '<button class="btn-g btn-s btn-d" data-ah="revoke">Revoke</button>'
    : h.state === "waiting" ? '<button class="btn-p btn-s" data-ah="allow">Allow</button><button class="btn-g btn-s btn-d" data-ah="refuse">Refuse</button>'
    : '<button class="btn-g btn-s" data-ah="allow">Allow</button><button class="btn-g btn-s btn-d" data-ah="remove" title="Remove it from the list: they can ask again">Remove</button>';
  return `<h4>AI servers on your network</h4><p class="note">Reviewarr connects from your network, so a home address always points to one of your machines. Allow only servers you know: the user can then send prompts there and read the answers.</p>
    <table class="ah"><tbody>${rows.map(h => `<tr data-o="${esc(h.owner)}" data-h="${esc(h.host)}" data-p="${esc(h.port)}"><td><b>${esc(h.owner)}</b><div class="small dim">${esc(when(h))}</div></td><td><code>${esc(h.host + ":" + h.port)}</code><div class="small dim">OpenAI compatible</div></td><td>${pill[h.state] || ""}</td><td style="text-align:right;white-space:nowrap">${btn(h)}</td></tr>`).join("")}</tbody></table>
    <p class="small muted" style="margin-top:10px">An approval is for that user, that host and that port only. Revoke stops it at the next request; deleting a user removes their keys and servers. Admins' own keys may use home addresses without asking.</p>`;
}

async function setUsers() {
  const [u, ah] = await Promise.all([api("/api/users"), api("/api/ai-hosts")]);
  if (!setHere("users")) return;
  if (!u.users) return boxFailed(sbox(), u.msg, setUsers);
  const AIN = { anthropic: "Anthropic", openai: "OpenAI", gemini: "Gemini", compatible: "OpenAI compatible" };
  const ownAi = x => `<div class="uc">Own AI: ${(x.own_ai || []).length ? `<b>${esc(x.own_ai.map(p => AIN[p] || p).join(", "))}</b>` : "none"}${x.shared_drafts ? esc(" · shared keys: " + plural(x.shared_drafts, "draft") + " this month") : ""}${u.ai_limit && x.role !== "admin" && x.shared_drafts >= u.ai_limit ? ' <span class="pill warn" style="font-size:10px">limit reached</span>' : ""}</div>`;
  const seen = x => {   // 0.7.4: last sign-in, to the day
    if (!x.last_seen) return "last seen never";
    const day = t => { const d = new Date(t); return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime(); };
    const n = Math.round((day(Date.now()) - day(x.last_seen)) / 86400000);
    return "last seen " + (n <= 0 ? "today" : n === 1 ? "yesterday" : n < 31 ? n + " days ago" : fmtDate(x.last_seen));
  };
  const trk = u.watch_source === "tracearr", tr = trk ? (u.tracearr_users || []) : [];   // 0.8.10: Tracearr identities
  const tt = trk ? [] : (u.tautulli_users || []);
  const trName = t => t.name + ((t.accounts || []).filter(a => !a.removed).length ? " · " + (t.accounts || []).filter(a => !a.removed).map(a => (SERVER_NAMES[a.type] || a.type) + " " + a.name).join(", ") : "");
  const isMe = x => u.me && x.username.toLowerCase() === u.me.toLowerCase();
  const media = (STATE.servers || []).length > 0;   // 0.7.3: the account each user linked in Settings › My servers
  // 0.8.14: one grid per user (icon | account | Unlink), so the Unlink buttons stand one under the other
  const mediaCell = x => (x.media || []).length ? `<div class="mlinks">${x.media.map(l => `<img class="msic" src="${esc(svcIconSrc(l.server))}" alt="" title="${esc(SERVER_NAMES[l.server] || l.server)}"><span class="mlname" title="${esc(l.account)}">${esc(l.account)}</span><button class="btn-g btn-s btn-d" data-unl="${esc(x.username)}" data-srv="${esc(l.server)}" title="Remove this link: their own watched marks go back to none">Unlink</button>`).join("")}</div>` : '<span class="dim small">not linked</span>';
  const back = typedKept();   // pagestate.js
  sbox().innerHTML = `<div class="cols2 ucols"><div class="panel"><div class="uhead"><h3>Users</h3><span class="sp"></span>${media || trk ? '<button class="btn-g" id="u-import">Import from the servers</button>' : ""}<button class="btn-p" id="u-invite">+ Invite someone</button></div>
    <p class="note">Everyone sees the same library. Each user has their own reviews, drafts, tags, markers, colours and assistant. Only admins manage settings and integrations.</p>
    <table class="utab"><tbody>${u.users.map(x => `<tr><td><b>${esc(x.username)}</b>${x.server_owner ? '<svg class="uown" role="img" aria-label="Owns or runs a media server"><title>Owns or runs a media server</title><use href="#i-crown"/></svg>' : ""}${isMe(x) ? ' <span class="small muted">(you)</span>' : ""}<div class="small dim">added ${esc(fmtDate(x.created))}${x.mfa ? " · 2FA on" : ""}${x.must_change ? " · must choose a new password" : ""}${x.invite ? " · invited, no password chosen yet" : ""}${esc(" · " + seen(x))}</div>${ownAi(x)}</td>
      <td><select data-role="${esc(x.username)}" title="Role"><option value="user" ${x.role === "user" ? "selected" : ""}>User</option><option value="admin" ${x.role === "admin" ? "selected" : ""}>Admin</option></select></td>
      ${media ? `<td>${mediaCell(x)}</td>` : ""}
      ${tr.length ? `<td><select data-tr="${esc(x.username)}" title="Whose Tracearr history is theirs"><option value="">No viewing history</option>${tr.map(t => `<option value="${esc(t.id)}" ${String(x.tracearr_user) === String(t.id) ? "selected" : ""}>${esc(trName(t))}</option>`).join("")}</select></td>` : ""}
      ${tt.length ? `<td><select data-tt="${esc(x.username)}" title="Whose Tautulli history is theirs"><option value="">No viewing history</option>${tt.map(t => `<option value="${esc(t.id)}" ${String(x.tautulli_user) === String(t.id) ? "selected" : ""}>Plex: ${esc(t.name)}</option>`).join("")}</select></td>` : ""}
      <td style="text-align:right;white-space:nowrap">${isMe(x) ? "" : `<button class="btn-g btn-s" data-inv="${esc(x.username)}" title="A link to choose their own password (works once, 72 hours)">Invite link</button>`}${isMe(x) ? "" : `<button class="btn-g btn-s" data-tmp="${esc(x.username)}" title="Give a temporary password: they choose their own at the next sign-in">Temporary password</button>`}${x.mfa ? `<button class="btn-g btn-s" data-mfa="${esc(x.username)}">Reset 2FA</button>` : ""}<button class="btn-g btn-s btn-d btn-r" data-del="${esc(x.username)}">Delete</button></td></tr>`).join("")}</tbody></table>
    ${media ? '<p class="small muted" style="margin-top:10px">Media server: the account each user linked in Settings › My servers (their own watched marks). Unlink removes their key; their reviews stay.</p>' : ""}
    ${tr.length ? '<p class="small muted" style="margin-top:10px">Viewing history (Stats, Replay, last watched, Library care) comes from Tracearr. Link each account to its Tracearr person (their accounts on every server): everyone sees only their own history. A user who linked their Plex account is linked on their own.</p>' : ""}
    ${tt.length ? '<p class="small muted" style="margin-top:10px">Viewing history (Stats, Replay, last watched) comes from Tautulli. Link each account to its Plex user: everyone sees only their own history, admins can look at the others in Stats.</p>' : ""}
    <div class="panel" id="haccbox" style="margin-top:20px"></div>
    <div class="panel" id="shadm" style="margin-top:20px"></div>
    ${aiHostsPanel(ah.hosts || [])}
    </div><div class="panel"><h3>Invite links</h3>
      <p class="note">Write these once: every invite then gives you a link for each, and you send the one that fits.</p>
      ${srow("Home address", "For people on your home network: your server's address and port. Filled in when you open Reviewarr from home.", `<input type="text" id="u-home" placeholder="http://192.168.1.20:8099" maxlength="280" autocomplete="off" value="${esc(u.home_address || "")}">`)}
      ${srow("Outside address", "For everybody else: your domain, reverse proxy or VPN (for example Tailscale).", `<input type="text" id="u-addr" placeholder="https://reviewarr.example.com" maxlength="280" autocomplete="off" value="${esc(u.address || "")}">`)}
      ${srow("", "", '<button class="btn-p" id="u-addrsave">Save</button>')}<div class="msg" id="u-addrmsg"></div>
      <h4 style="margin-top:18px">Someone is locked out?</h4>
      <p class="note">Forgotten password: <b>Temporary password</b> next to their name; they choose a new one at the next sign-in. Lost phone: they can sign in with a recovery code, or you press <b>Reset 2FA</b>. If no admin can sign in, see <a class="score" href="#/help/lost-2fa">Help › Locked out</a>.</p></div></div>`;
  back();
  shAdmin($("shadm"));   // sharedreviews.js (0.9.7)
  histAccountsFill();   // history.js (0.8.13): each user's viewing history accounts
  if ($("u-import")) $("u-import").onclick = () => !media ? importTracearr() : importServers(u.users.map(x => x.username), trk);   // srvimport.js (0.9.7)
  $("u-invite").onclick = () => inviteSomeone();   // invite.js (0.9.6)
  $("u-addrsave").onclick = saveAddresses;
  sbox().onchange = async e => {
    const s = e.target.closest("[data-role]"), t = e.target.closest("[data-tt]"), tk = e.target.closest("[data-tr]");
    if (tk) { linkPerson("/api/users/tracearr", { username: tk.dataset.tr, tracearr_user: tk.value }); return; }
    if (t) { linkPerson("/api/users/tautulli", { username: t.dataset.tt, tautulli_user: t.value }); return; }
    if (!s) return;
    const c = await confirmAuth("Changing the role of " + s.dataset.role);
    if (!c) { setUsers(); return; }
    const r = await api("/api/users/role", Object.assign({ username: s.dataset.role, role: s.value }, c));
    toast(r.ok ? "Role updated" : r.msg, !r.ok); if (!r.ok) setUsers(); else { await refreshAuth(); if (!ME.user) showLogin(); }
  };
  sbox().onclick = async e => {
    const d = e.target.closest("[data-del]"), m = e.target.closest("[data-mfa]"), tp = e.target.closest("[data-tmp]"), iv = e.target.closest("[data-inv]"), ul = e.target.closest("[data-unl]"), ah = e.target.closest("[data-ah]");
    if (ah) {
      const tr = ah.closest("tr"), who = tr.dataset.o, where = tr.dataset.h + ":" + tr.dataset.p, allow = ah.dataset.ah === "allow";
      const body = { owner: who, host: tr.dataset.h, port: Number(tr.dataset.p), allow };
      if (ah.dataset.ah === "remove") {
        const r = await api("/api/ai-hosts/remove", body);
        toast(r.ok ? where + " removed from the list" : r.msg, !r.ok); setUsers(); return;
      }
      if (allow) {
        if (!await ask(who + " will be able to send prompts to " + where + " and read its answers and model list. Only this host and port, only for " + who + ".", "Allow")) return;
        const c = await confirmAuth("Allowing " + where + " for " + who);
        if (!c) return;
        Object.assign(body, c);
      }
      const r = await api("/api/ai-hosts/decide", body);
      toast(r.ok ? where + (allow ? " allowed for " : " not allowed for ") + who : r.msg, !r.ok);
      await poll(); setUsers(); aiWaitBar();   // the counts and the bar follow at once
    } else if (ul && ME && ul.dataset.unl.toLowerCase() === String(ME.user || "").toLowerCase()) {   // 0.8.13: your own link, as in My servers
      const srv = SERVER_NAMES[ul.dataset.srv] || ul.dataset.srv;
      if (!await ask("Unlink your " + srv + " account? Your watched marks from it disappear from Reviewarr (your reviews stay).", "Unlink", true)) return;
      const r = await api("/api/me/media/unlink", { server: ul.dataset.srv });
      toast(r.ok ? srv + " unlinked" + (r.note ? ". " + r.note : "") : r.msg, !r.ok || !!r.note); setUsers();
    } else if (ul) {   // someone else's link: your password first (an admin acting on another account)
      const who = ul.dataset.unl, srv = SERVER_NAMES[ul.dataset.srv] || ul.dataset.srv, c = await confirmAuth("Unlinking the " + srv + " account of " + who);
      if (!c) return;
      const r = await api("/api/users/media/unlink", Object.assign({ username: who, server: ul.dataset.srv }, c));
      toast(r.ok ? srv + " account of " + who + " unlinked" + (r.note ? ". " + r.note : "") : r.msg, !r.ok || !!r.note); setUsers();
    } else if (iv) {
      newInviteLink(iv.dataset.inv);
    } else if (tp) {
      const who = tp.dataset.tmp, c = await confirmAuth("Giving " + who + " a temporary password");
      if (!c) return;
      const r = await api("/api/users/set-password", Object.assign({ username: who }, c));
      if (!r.ok) { toast(r.msg, true); return; }
      modal(`<h3>Temporary password for ${esc(who)}</h3><p class="note">Give it to ${esc(who)} in person or by a private message. It works once: at the next sign-in they choose their own. They were signed out everywhere.</p>
        <p class="note">It expires in ${esc(r.hours || 72)} hours.</p><div class="codes"><span>${esc(r.password)}</span></div><div class="row"><button id="tp-copy">Copy</button><button class="btn-p" id="mc-ok">Done</button></div>`);
      $("tp-copy").onclick = () => copy(r.password, "Password");
      $("mc-ok").onclick = () => { closeModal(); setUsers(); };
    } else if (d) {
      if (!await ask("Delete " + d.dataset.del + " and everything of theirs (reviews, drafts, tags, settings, photo)? It cannot be undone, except from a backup. Their name stays in the log for 90 days and in the backups already made.", "Delete", true)) return;
      const c = await confirmAuth("Deleting " + d.dataset.del);
      if (!c) return;
      const r = await api("/api/users/delete", Object.assign({ username: d.dataset.del }, c));
      toast(r.ok ? "User deleted" + (r.note ? ". " + r.note : "") : r.msg, !r.ok || !!r.note); await refreshAuth(); if (!ME.user) showLogin(); else setUsers();
    } else if (m) {
      const c = await confirmAuth("Turning off two-factor authentication for " + m.dataset.mfa);
      if (!c) return;
      const r = await api("/api/users/reset-mfa", Object.assign({ username: m.dataset.mfa }, c)); toast(r.ok ? "2FA turned off" : r.msg, !r.ok); setUsers();
    }
  };
  sbox().insertAdjacentHTML("beforeend", '<div class="panel udsc" id="udsc"><div class="small muted">Loading Discover…</div></div>');
  udDiscover();   // 0.8.7: the Discover part (requests.js)
}

/* a person of Tautulli or Tracearr given to a user; one who is another user's already only after a yes */
async function linkPerson(url, body) {
  let r = await api(url, body);
  if (r.need === "shared") {
    if (!await ask(r.msg + ". Do they share that account?", "They share it")) { setUsers(); return; }
    r = await api(url, Object.assign({ shared: true }, body));
  }
  toast(r.ok ? "Viewing history linked" : r.msg, !r.ok); if (!r.ok) setUsers();
}
