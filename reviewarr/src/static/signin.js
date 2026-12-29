/* ======================================================================
   Reviewarr: the sign-in box, the first admin (setup) and the change of a temporary password. Moved out of app.js in 0.9.8.
   Loaded before app.js; uses its helpers ($, api, modal, refreshAuth, ME...) only when something happens.
   ====================================================================== */
"use strict";
let loginStep = 1;
function showLogin(msg, restart) {
  if (inviteToken()) { showInvite(); return; }   // invite.js (0.8.10): an invite link opened while signed out
  if (tabUser && !restart) { startAgain(msg); return; }   // somebody was here: nothing of theirs stays behind the box
  page.innerHTML = "";
  if (!restart && $("login").hidden) { forgetDevice(); pageNo++; }
  try { msg = msg && msg !== "Login required" ? msg : sessionStorage.getItem("rv.said"); sessionStorage.removeItem("rv.said"); } catch (e) { /* storage off */ }
  /* a session that ended by itself: nobody is signed in here any more, so the background requests stop; and the box, once
     open, is left alone by the ones still on their way (they used to empty it and move the cursor while somebody typed) */
  ME = Object.assign({}, ME, { user: "", role: "" });
  if (!restart && !$("login").hidden && !$("loginform").hidden) return;
  $("login").hidden = false; $("setupform").hidden = true; $("loginform").hidden = false; loginStep = 1; $("l-step1").hidden = false; $("l-step2").hidden = true;
  $("l-pass").value = ""; $("l-code").value = ""; $("l-msg").textContent = msg && msg !== "Login required" ? msg : "";
  setTimeout(() => $("l-user").focus(), 30);
}
document.getElementById("loginform").addEventListener("submit", async e => {
  e.preventDefault();
  let r;
  if (loginStep === 1) r = await api("/api/auth/login", { username: $("l-user").value, password: $("l-pass").value });
  else r = await api("/api/auth/mfa", { code: $("l-code").value });
  if (r.ok || r.mfa) $("l-pass").value = "";   // not kept in the hidden box
  if (r.mfa) { loginStep = 2; $("l-step1").hidden = true; $("l-step2").hidden = false; $("l-msg").textContent = ""; $("l-code").focus(); return; }
  if (!r.ok) { $("l-msg").textContent = r.msg || "Sign-in failed"; if (r.restart) showLogin(r.msg, true); else if (loginStep === 1) $("l-pass").value = ""; else $("l-code").value = ""; return; }
  $("l-msg").textContent = ""; $("login").hidden = true; $("l-user").value = "";
  if (r.csrf) CSRF = r.csrf;
  tellTabs();
  await refreshAuth();
  if (r.must_change) { showMustChange(); return; }
  await loadPrefs(); setAvatar(); route(); poll(); pollNotices(); maybeOnboard();
});
/* first start: the first admin (15 minutes after the container starts, or with the setup code from the log) */
let setupTimer = null;
function showSetup(left, codeOnly) {
  $("login").hidden = false; $("loginform").hidden = true; $("setupform").hidden = false;
  const closed = left !== undefined && left <= 0;
  $("s-why").hidden = !!codeOnly; $("s-data").hidden = !codeOnly;
  if (ME && ME.code_name) $("s-data").textContent = "You opened Reviewarr by a public name. The first account needs the setup code of the container log here, or open Reviewarr by its address on your network, for example http://192.168.1.10:8099.";
  if (codeOnly) { $("s-codebox").hidden = false; $("s-havecode").hidden = true; }
  $("s-open").hidden = closed; $("s-closed").hidden = !closed; $("s-fields").hidden = closed && $("s-codebox").hidden;
  clearInterval(setupTimer);
  if (!closed && left) {   // left: about how many minutes (the server only says it roughly)
    const end = Date.now() + left * 60000;
    const tick = () => {
      const m = Math.ceil((end - Date.now()) / 60000);
      if (m <= 0) { clearInterval(setupTimer); showSetup(0); return; }
      $("s-left").textContent = "Time left: about " + m + " min";
    };
    tick(); setupTimer = setInterval(tick, 30000);
  }
  setTimeout(() => { if (!$("s-fields").hidden) $("s-user").focus(); }, 30);
}
document.getElementById("s-havecode").onclick = e => { e.preventDefault(); $("s-codebox").hidden = false; $("s-fields").hidden = false; $("s-code").focus(); };
document.getElementById("setupform").addEventListener("submit", async e => {
  e.preventDefault();
  if ($("s-pass").value !== $("s-pass2").value) { $("s-msg").textContent = "The two passwords are different"; return; }
  const r = await api("/api/users", { username: $("s-user").value, password: $("s-pass").value, setup_code: $("s-code").value });
  if (r.ok) $("s-pass").value = $("s-pass2").value = $("s-code").value = "";
  if (r.setup_closed) { $("s-msg").textContent = $("s-codebox").hidden ? "" : r.msg; showSetup(0, ME.code_only); return; }
  if (!r.ok) { $("s-msg").textContent = r.msg || "Could not create the account"; return; }
  clearInterval(setupTimer); if (r.csrf) CSRF = r.csrf;
  $("login").hidden = true; $("setupform").hidden = true; $("loginform").hidden = false;
  await refreshAuth(); await loadPrefs(); setAvatar(); await poll(); await route(); pollNotices(); maybeOnboard(); diaryAhead();
});
/* a temporary password given by an admin (or the command line) must be replaced before anything else */
function showMustChange() {
  if ($("mc-form")) return;
  page.innerHTML = "";
  modal(`<h3>Choose your own password</h3><p class="note">You signed in with a temporary password. Pick a new one that only you know before you continue.</p>
    <form id="mc-form" class="form" style="max-width:none"><input type="password" id="mcp-cur" placeholder="Temporary password" autocomplete="current-password">
    ${ME.mfa ? '<input type="text" id="mcp-code" placeholder="Code from your authenticator app, or a recovery code" autocomplete="one-time-code">' : ""}
    <input type="password" id="mcp-new" placeholder="New password" autocomplete="new-password"><input type="password" id="mcp-new2" placeholder="New password again" autocomplete="new-password">
    <div class="small muted">${PW_HINT}.</div><div class="row"><span style="flex:1"></span><button class="btn-g" type="button" id="mcp-out">Sign out</button><button class="btn-p" type="submit" id="mc-ok">Save</button></div><div class="msg" id="mcp-msg"></div></form>`);
  $("mcp-cur").focus();
  $("mcp-out").onclick = () => { closeModal(); logout(); };
  $("mc-form").onsubmit = async e => {
    e.preventDefault();
    if ($("mcp-new").value !== $("mcp-new2").value) { $("mcp-msg").textContent = "The two passwords are different"; return; }
    const r = await api("/api/users/password", { current: $("mcp-cur").value, new: $("mcp-new").value, code: $("mcp-code") ? $("mcp-code").value : "" });
    if (!r.ok) { $("mcp-msg").textContent = r.msg || "Could not change it"; return; }
    closeModal(); toast("Password changed"); await refreshAuth(); await loadPrefs(); setAvatar(); poll(); route(); pollNotices(); maybeOnboard();
  };
}
