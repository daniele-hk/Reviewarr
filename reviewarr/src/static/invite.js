/* ======================================================================
   INVITES AND THE IMPORT FROM TRACEARR (0.8.10)
   - #/invite/<token>: someone opens their invite link, chooses a password, then signs in as usual. The link works
     once, for 72 hours; the email of an invite never holds a password.
   - Settings › Users › Import from the servers › from Tracearr (admins): the people on the servers become users (role user) with an
     invite each, sent by email when Tracearr knows the address and the admin has an email channel; a user with the
     same name is linked only when ticked.
   - Invite link next to a user: a new link (the old one stops working).
   Uses app.js / users.js helpers at call time (api, esc, modal, closeModal, confirmAuth, copy, toast, setUsers, $).
   ====================================================================== */
function inviteToken() {
  const m = /^#\/invite\/([A-Za-z0-9_-]{40,60})$/.exec(location.hash || "");
  return m ? m[1] : "";
}
async function showInvite() {
  const token = inviteToken();
  $("login").hidden = true;
  document.body.classList.remove("boot");
  const r = await api("/api/auth/invite/check", { token });
  if (!r.ok) {
    page.innerHTML = `<div class="panel invbox"><h2>Invite</h2><p class="note">${esc(r.msg || "This invite is not valid any more.")}</p><button class="btn-p" id="inv-login">Sign in</button></div>`;
    $("inv-login").onclick = () => { history.replaceState(null, "", "#/home"); showLogin(); };
    return;
  }
  page.innerHTML = `<form class="panel invbox" id="invform"><h2>Welcome, ${esc(r.username)}</h2>
    <p class="note">Choose the password of your Reviewarr account. Then sign in with your username <b>${esc(r.username)}</b> and this password.</p>
    <input type="text" autocomplete="username" value="${esc(r.username)}" hidden>
    <input type="password" id="inv-p1" placeholder="Password" autocomplete="new-password"><input type="password" id="inv-p2" placeholder="Password again" autocomplete="new-password">
    <div class="small muted">${esc(PW_HINT)}.</div><div class="row"><button class="btn-p" type="submit">Save my password</button></div><div class="msg" id="inv-msg"></div></form>`;
  setTimeout(() => $("inv-p1").focus(), 30);
  $("invform").onsubmit = async e => {
    e.preventDefault();
    if ($("inv-p1").value !== $("inv-p2").value) { $("inv-msg").textContent = "The two passwords are not the same"; return; }
    const a = await api("/api/auth/invite", { token, password: $("inv-p1").value });
    if (!a.ok) { $("inv-msg").textContent = a.msg; return; }
    history.replaceState(null, "", "#/home");
    showLogin("Password saved: sign in");
    $("l-user").value = a.username; setTimeout(() => $("l-pass").focus(), 40);
  };
}
/* r: the server's answer {links: {home, outside, only_here}, hours}; fresh: just invited, so "Invite another" makes sense.
   Both links are the same invite: the first one used closes it */
function inviteLinkModal(who, r, fresh) {
  const L = r.links, share = !!navigator.share && window.isSecureContext;
  const row = (k, name, sub) => L[k] ? `<div class="invrow"><div class="invwhere"><b>${esc(name)}</b><small>${esc(sub)}</small></div><span class="sp"></span>${share ? `<button type="button" class="btn-s" data-ilshare="${esc(k)}">Share</button>` : ""}<button type="button" class="btn-p btn-s" data-ilcopy="${esc(k)}">Copy</button><code>${esc(L[k])}</code></div>` : "";
  const hint = L.only_here ? "You opened Reviewarr as localhost, so this link opens only on this computer. Write your server's addresses once in Settings, then make a new link."
    : !L.outside ? "To invite someone who does not live with you, write the outside address once (your proxy, domain or VPN), then make a new link."
    : !L.home ? "For someone at home you can also have a link with the home address: write it once." : "";
  modal(`<h3>${esc(fresh ? who + " is invited" : "Invite link for " + who)}</h3><p class="note">Send ${esc(who)} the link that fits, in a private message. It works once, for ${esc(r.hours || 72)} hours: they choose their own password, then sign in.</p>
    ${row("home", "At home", "On your home network")}${row("outside", "Outside", "From anywhere, or through your VPN")}
    ${hint ? `<div class="invwarn">${esc(hint)} <button type="button" class="linkbtn" id="il-addr">Set the addresses</button></div>` : ""}
    <div class="row">${fresh ? '<button class="btn-g" id="il-more">Invite another</button>' : ""}<span class="sp"></span><button id="il-ok">Done</button></div>`);
  document.querySelectorAll("[data-ilcopy]").forEach(b => { b.onclick = () => copy(L[b.dataset.ilcopy], "Link"); });
  document.querySelectorAll("[data-ilshare]").forEach(b => { b.onclick = () => navigator.share({ title: "Reviewarr", url: L[b.dataset.ilshare] }).catch(() => { /* closed without sending */ }); });
  if (fresh) $("il-more").onclick = () => { setUsers(); inviteSomeone(); };
  if (hint) $("il-addr").onclick = async () => { closeModal(); await setUsers(); setTimeout(() => { const a = $(L.home && !L.only_here ? "u-addr" : "u-home"); if (a) { a.scrollIntoView({ block: "center" }); a.focus({ preventScroll: true }); } }, 80); };
  $("il-ok").onclick = () => { closeModal(); setUsers(); };
}
/* 0.9.6 INVITE SOMEONE (v122 A): a name, and the link is there. Under More options: an admin (confirmed with your
   password), or a password you set yourself instead of the link. st: what was written, when the window opens again */
function inviteSomeone(st = {}) {
  modal(`<h3>Invite someone</h3><p class="note">They get a link and choose their own password.</p><form id="iv-form">
    <input type="text" id="iv-name" placeholder="Their username, e.g. marta" maxlength="32" autocomplete="off" value="${esc(st.name || "")}" style="width:100%">
    <details class="invmore" ${esc(st.admin || st.own ? "open" : "")}><summary>More options</summary>
      <label class="invopt"><input type="checkbox" id="iv-admin" ${esc(st.admin ? "checked" : "")}> Make them an admin: they manage settings and integrations</label>
      <label class="invopt"><input type="checkbox" id="iv-own" ${esc(st.own ? "checked" : "")}> No link: I give them a first password, and they choose their own when they sign in</label>
      <div id="iv-pwbox" ${esc(st.own ? "" : "hidden")}><input type="password" id="iv-pass" placeholder="First password" autocomplete="new-password" style="width:100%"><input type="password" id="iv-pass2" placeholder="First password again" autocomplete="new-password" style="width:100%;margin-top:8px"><div class="small muted">${esc(PW_HINT)}.</div></div></details>
    <div class="msg" id="iv-msg">${esc(st.msg || "")}</div>
    <div class="row"><span class="sp"></span><button type="button" class="btn-g" id="iv-no">Cancel</button><button class="btn-p" type="submit" id="iv-go">${esc(st.own ? "Add user" : "Create invite")}</button></div></form>`);
  setTimeout(() => { if ($("iv-name")) $("iv-name").focus(); }, 30);
  $("iv-no").onclick = closeModal;
  $("iv-own").onchange = () => { const on = $("iv-own").checked; $("iv-pwbox").hidden = !on; $("iv-go").textContent = on ? "Add user" : "Create invite"; };
  $("iv-form").onsubmit = async e => {
    e.preventDefault();
    const now = { name: $("iv-name").value.trim(), admin: $("iv-admin").checked, own: $("iv-own").checked };
    const body = { username: now.name, role: now.admin ? "admin" : "user" };
    if (now.own && $("iv-pass").value !== $("iv-pass2").value) { $("iv-msg").textContent = "The two passwords are different"; return; }
    if (now.own) body.password = $("iv-pass").value; else body.invite = true;
    $("iv-go").disabled = true;
    if (now.admin) {
      const c = await confirmAuth("Creating an admin");
      if (!c) { inviteSomeone(now); return; }
      Object.assign(body, { admin_password: c.password, code: c.code || "" });
    }
    const r = await api("/api/users", body);
    if (!r.ok) { inviteSomeone(Object.assign(now, { msg: r.msg || "Could not create the user" })); return; }
    if (now.own) { closeModal(); toast("User added"); setUsers(); return; }
    inviteLinkModal(r.username, r, true);
  };
}
async function saveAddresses() {
  const want = { address: $("u-addr").value, home: $("u-home").value };
  let r = await api("/api/users/address", want);
  if (r.reauth) {   // the next invites carry their code there: confirm it is you
    const c = await confirmAuth("New addresses for the invite links");
    if (!c || !$("u-addr")) return;
    r = await api("/api/users/address", Object.assign(want, c));
  }
  if (!r.ok) { $("u-addrmsg").textContent = r.msg || "Could not save"; return; }
  $("u-addrmsg").textContent = ""; $("u-addr").value = r.address; $("u-home").value = r.home; toast(r.same ? "Nothing to change" : "Addresses saved");
}
async function newInviteLink(who) {
  const c = await confirmAuth("A new invite link for " + who);
  if (!c) return;
  const r = await api("/api/users/invite", Object.assign({ username: who }, c));
  if (!r.ok) { toast(r.msg, true); return; }
  inviteLinkModal(who, r);
}

/* ---------------------------------------------------------------- the import */
async function importTracearr() {
  modal('<h3>Import from Tracearr</h3><p class="note">Reading the people on your servers…</p>');
  const here = winStill(), r = await api("/api/users/tracearr-people");
  if (!here()) return;   // closed while it was reading
  if (!r.ok) { modal(`<h3>Import from Tracearr</h3><p class="note">${esc(r.msg)}</p><div class="row"><button class="btn-p" id="ti-close">Close</button></div>`); $("ti-close").onclick = closeModal; return; }
  const ppl = r.people || [];
  const acc = p => (p.accounts || []).map(a => `<span class="tiacc">${esc((SERVER_NAMES[a.type] || a.type) + " " + a.name)}</span>`).join(" ");
  const row = (p, i) => p.linked
    ? `<div class="tirow dis"><input type="checkbox" disabled><span><b>${esc(p.name)}</b><br>${acc(p)}</span><span class="small okline">Linked to ${esc(p.linked)}</span></div>`
    : p.same
    ? `<div class="tirow"><input type="checkbox" data-ti="${esc(i)}" data-link="${esc(p.same)}"><span><b>${esc(p.name)}</b><br>${acc(p)}</span><span class="small">Same name as <b>${esc(p.same)}</b>: tick to link them (no new account)</span></div>`
    : `<div class="tirow"><input type="checkbox" data-ti="${esc(i)}"><span><b>${esc(p.name)}</b><br>${acc(p)}</span><span class="small">New user <input type="text" class="tiname" data-tn="${esc(i)}" value="${esc(p.username)}" maxlength="32">${p.email ? ` <small class="muted">${esc(p.email)}</small>` : ""}</span></div>`;
  modal(`<h3>Import from Tracearr</h3><p class="note">The people on your servers. Tick who should have a Reviewarr account (role user): each one is linked to their Tracearr person, so their viewings count at once, and gets an <b>invite link</b> to choose their own password (it works once, for 72 hours). At most ${esc(r.max || 50)} at a time.</p>
    <div class="tilist">${ppl.length ? ppl.map(row).join("") : '<div class="empty">Tracearr knows nobody yet.</div>'}</div>
    <label class="chk" style="margin-top:10px"><input type="checkbox" id="ti-mail" ${r.mailer ? "checked" : "disabled"}> Send each new user their invite by email${r.mailer ? " (to the address Tracearr knows, from your email channel; never a password)" : ": add an email channel in Settings › Notifications first"}</label>
    <div class="row" style="margin-top:12px"><button class="btn-g" id="ti-all">Tick every new one</button><span class="sp"></span><button class="btn-g" id="ti-no">Cancel</button><button class="btn-p" id="ti-go">Import</button></div><div class="msg" id="ti-msg"></div>`);
  $("ti-no").onclick = closeModal;
  $("ti-all").onclick = () => document.querySelectorAll("[data-ti]:not([data-link])").forEach(c => { c.checked = true; });
  $("ti-go").onclick = async () => {
    const picks = [...document.querySelectorAll("[data-ti]:checked")].map(c => {
      const p = ppl[Number(c.dataset.ti)], n = document.querySelector('[data-tn="' + c.dataset.ti + '"]');
      return c.dataset.link ? { id: p.id, link_to: c.dataset.link } : { id: p.id, username: n ? n.value.trim() : p.username };
    });
    if (!picks.length) { $("ti-msg").textContent = "Tick at least one person"; return; }
    const mail = $("ti-mail").checked;
    $("ti-go").disabled = true;   // one click, one import
    const res = await api("/api/users/tracearr-import", { people: picks, email: mail });
    if (!res.ok) { toast(res.msg, true); if ($("ti-go")) $("ti-go").disabled = false; return; }
    importResults(res.results || []);
  };
}
function importResults(rows) {
  const line = x => `<div class="tires"><b>${esc(x.username || "?")}</b><span class="small ${esc(x.ok ? "okline" : "badline")}">${esc(x.ok ? (x.linked ? "linked" : "created") : x.msg || "not imported")}</span>
    ${x.link ? `<span class="small">${esc(x.mailed ? x.mail : (x.mail ? x.mail + " · " : "") + "give them the link:")}</span><button class="btn-g btn-s" data-cl="${esc(x.link)}">Copy link</button>` : ""}</div>`;
  modal(`<h3>Imported</h3><p class="note">The links are shown only now. A user opens their link, chooses a password and signs in; a new link can be made later from Settings › Users (Invite link).</p>${rows.map(line).join("")}
    <div class="row" style="margin-top:12px"><span class="sp"></span><button class="btn-p" id="tr-done">Done</button></div>`);
  document.querySelectorAll("[data-cl]").forEach(b => b.onclick = () => copy(b.dataset.cl, "Link"));
  $("tr-done").onclick = () => { closeModal(); setUsers(); };
}
