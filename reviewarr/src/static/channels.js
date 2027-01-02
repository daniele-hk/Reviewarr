/* ======================================================================
   SETTINGS › NOTIFICATIONS (moved out of app.js in 0.9.9): the channels, their fields and icons, and saving the rules
   (what each rule looks like: notifyrules.js).
   Uses app.js helpers at call time (api, esc, sbox, ask, toast, modal, redraw...), so it loads before app.js.
   ====================================================================== */
const CH_KINDS = {
  discord: { name: "Discord", icon: true, fields: [["webhook", "Webhook address", "password", "https://discord.com/api/webhooks/…"]],
    help: "In Discord: Server settings › Integrations › Webhooks › New webhook › Copy webhook URL." },
  telegram: { name: "Telegram", fields: [["token", "Bot token", "password", "123456789:ABC…"], ["chat", "Chat id", "text", "123456789"]],
    help: "Create a bot with @BotFather and copy its token. Send any message to your bot, then get your chat id from @userinfobot." },
  ntfy: { name: "ntfy", icon: true, fields: [["server", "Server", "text", "https://ntfy.sh"], ["topic", "Topic", "text", "a-long-hard-to-guess-name"], ["token", "Access token (optional)", "password", "tk_…"]],
    help: "Install the ntfy app, subscribe to a topic with a long, hard to guess name, and enter the same name here. With your own ntfy server, use its address: a server on your home network or Tailscale can only be added by an admin." },
  // 0.6.8: email, sent by Reviewarr itself (SMTP)
  email: { name: "Email", fields: [["server", "Mail server (SMTP)", "text", "smtp.gmail.com"],
      ["security", "Security", "select", [["starttls", "STARTTLS (port 587)"], ["ssl", "SSL/TLS (port 465)"], ["none", "None: a relay on the home network (admins)"]]],
      ["port", "Port (empty = the usual one)", "text", "587"], ["user", "User name", "text", "you@gmail.com"], ["password", "Password", "password", "an app password"],
      ["from", "From (empty = the user name)", "text", "reviewarr@example.com"], ["to", "Send to", "text", "you@example.com"]],
    help: "Gmail, Outlook and iCloud want an app password (made in the security settings of your account), never your normal password. A mail server on your home network can only be added by an admin." },
  apprise: { name: "Other", fields: [["url", "Apprise address", "password", "pover://user@token"]],
    help: "Any of the 100+ services Apprise supports (Pushover, Gotify, Slack, Matrix, email…). The address format is on the Apprise wiki." }
};
const RULE_TEXT = [
  ["episodes", "New episodes", "On the day a new episode of a show you follow comes out."],
  ["cinema", "Movies in cinemas", "Before a movie you follow opens in cinemas in your country, and on the day.", "days before"],
  ["digital", "Digital and disc releases", "On the day a movie you follow can be bought or rented, and when it comes out on DVD / Blu-ray (choose per movie in Following)."],
  ["review", "Review reminder", "When a movie or show you finished has no review yet.", "days after finishing"],
  ["season", "Season finished", "When you watch the last episode of a season."],
  ["digest", "Weekly digest", "Every Monday at 9:00: what comes out this week and what is waiting for a review."],
  ["headlines", "In the news", "A headline from your Spotlight feeds names a title or a person you follow."]
];
let NOTIF = null, chKind = "discord";
async function setNotifications() {
  if (typeof notifyOpen !== "undefined") notifyOpen.clear();   // 0.8.10: every group of What to tell you starts closed
  NOTIF = await api("/api/notify");
  if (!setHere("notifications")) return;
  if (NOTIF.login) return;
  if (!NOTIF.channels) return boxFailed(sbox(), NOTIF.msg, setNotifications);   // pagestate.js
  renderNotifications();
}
/* drawn again after a change: only while the page is still open, and what was typed for a new channel stays */
function notifDraw() {
  if (!$("ch-save")) return;
  const f = [...document.querySelectorAll("[data-chf]")].map(i => [i.dataset.chf, i.value]), name = $("ch-name").value, file = $("ch-icon-file"), said = $("ch-res");
  renderNotifications();
  $("ch-name").value = name;
  f.forEach(([k, v]) => { const i = document.querySelector(`[data-chf="${CSS.escape(k)}"]`); if (i) i.value = v; });
  if (file && $("ch-icon-file")) $("ch-icon-file").replaceWith(file);
  $("ch-res").replaceWith(said);
}
/* the list read again; when the server does not answer the page stays as it was */
async function notifAgain() {
  const j = await api("/api/notify");
  if (j.channels) NOTIF = j; else if (!j.login) toast("The list could not be read again. " + (j.msg || ""), true);
  notifDraw();
}
function renderNotifications() {
  const j = NOTIF, chans = j.channels, rules = j.rules;
  const kinds = j.kinds.filter(k => CH_KINDS[k]);
  if (!kinds.includes(chKind)) chKind = kinds[0];
  const K = CH_KINDS[chKind];
  const usedBy = c => notifyKeys().map(k => [k]).filter(([k]) => rules[k] && rules[k].on && ((rules[k].channels || ["*"]).includes("*") || (rules[k].channels || []).includes(c.id))).length;
  const chanRow = c => `<div class="chrow ${esc(c.enabled ? "" : "off")}"><span class="chav2">${c.icon ? `<img src="/api/notify/channels/${esc(c.id)}/icon?t=${Date.now() % 1e7}" alt="">` : SVC_ICONS.includes(c.kind) ? `<img class="pl" src="/static/icons/${esc(c.kind)}.svg?v=${esc(VERSION)}" alt="">` : c.kind === "email" ? MAIL_SVG : BELL}</span>
      <div class="chname"><b>${esc(c.name)}</b><small class="chplat">${SVC_ICONS.includes(c.kind) ? `<img src="/static/icons/${esc(c.kind)}.svg?v=${esc(VERSION)}" alt="">` : ""}${esc(c.hint)}</small></div>
      <div class="chinfo"><span>Last sent <b>${c.last_ok ? esc(ago(c.last_ok)) : "never"}</b></span><span><b>${esc(c.sent || 0)}</b> sent</span><span>Used by <b>${plural(usedBy(c), "rule")}</b></span>${c.created ? `<span>Added <b>${esc(fmtDate(c.created))}</b></span>` : ""}
        ${c.last_error ? `<span class="bad">Last error: ${esc(c.last_error)}</span>` : ""}</div>
      <label class="tog" title="${esc(c.enabled ? "On" : "Off")}"><input type="checkbox" data-en="${esc(c.id)}" ${esc(c.enabled ? "checked" : "")}><i></i></label>
      <div class="chbtns">${(CH_KINDS[c.kind] || {}).icon ? `<button class="btn-g btn-s" data-icon="${esc(c.id)}" data-kind="${esc(c.kind)}" data-name="${esc(c.name)}">Icon</button>` : ""}<button class="btn-g btn-s" data-test="${esc(c.id)}">Test</button><button class="btn-g btn-s btn-d" data-del="${esc(c.id)}">Remove</button></div></div>`;
  const chanPick = (rk, sel, app) => `<div class="chips small" data-rch="${rk}"><span class="chip ${esc(app ? "on" : "")}" data-app="1" title="Show it under the bell at the top">In app</span>${chans.length ? `<span class="chsep"></span><span class="chip ${sel.includes("*") ? "on" : ""}" data-c="*">All channels</span>${chans.map(c => `<span class="chip ${!sel.includes("*") && sel.includes(c.id) ? "on" : ""}" data-c="${esc(c.id)}">${esc(c.name)}</span>`).join("")}` : ""}</div>`;
  const ruleRow = ([k, title, text, daysLabel]) => { const r = rules[k];
    return `<div class="rule ${esc(r.on ? "" : "off")}"><label class="tog"><input type="checkbox" data-ron="${k}" ${esc(r.on ? "checked" : "")}><i></i></label>
      <div style="flex:1;min-width:0"><b>${title}</b><small>${text}</small>
        ${daysLabel ? `<div class="row" style="margin-top:6px"><select data-rdays="${k}">${j.days.map(d => `<option value="${d}" ${d === r.days ? "selected" : ""}>${d}</option>`).join("")}</select><span class="small muted">${daysLabel}</span></div>` : ""}
        ${chanPick(k, r.channels || ["*"], r.app !== false)}</div></div>`; };
  sbox().innerHTML = `<div class="ncols">
    <div class="panel"><h3>Where to send them</h3><p class="note">Notifications can appear under the bell at the top (In app) and on your channels: choose for each one on the right. Addresses and tokens are stored encrypted and never shown again.</p>
      ${chans.length ? `<div class="chlist">${chans.map(chanRow).join("")}</div>` : '<div class="small muted" style="margin:6px 0 12px">No channels yet.</div>'}
      <h4>Add a channel</h4>
      <div class="seg chkinds" id="chk">${kinds.map(k => `<span data-k="${k}" class="${k === chKind ? "on" : ""}">${SVC_ICONS.includes(k) ? `<img src="/static/icons/${k}.svg?v=${esc(VERSION)}" alt="">` : k === "email" ? MAIL_SVG : BELL}${esc(CH_KINDS[k].name)}</span>`).join("")}</div>
      <div class="form" style="margin-top:12px"><p class="small muted" style="margin:0">${esc(K.help)} <a class="score" href="#/help/ch-${chKind}">Guide →</a></p>
        <input type="text" id="ch-name" placeholder="Name (optional), for example My phone" maxlength="40">
        ${K.fields.map(([f, l, t, ph]) => `<label class="fl">${esc(l)}</label>${t === "select"
          ? `<select data-chf="${f}">${ph.filter(([v]) => v !== "none" || isAdmin()).map(([v, n]) => `<option value="${esc(v)}">${esc(n)}</option>`).join("")}</select>`
          : `<input type="${t}" data-chf="${f}" placeholder="${esc(ph)}" autocomplete="${t === "password" ? "new-password" : "off"}" spellcheck="false">`}`).join("")}
        ${K.icon ? iconFields(chKind, "ch") : ""}
        <div class="row"><button id="ch-test">Test</button><button class="btn-p" id="ch-save">Save channel</button><span id="ch-res" class="tmsg"></span></div></div></div>
    <div class="panel"><h3>What to tell you</h3><p class="note">Episodes and releases are about the titles you follow: use the bell in the Calendar, in Coming up, in Soon in theaters and on the page of a title that is not out yet.</p>
      ${notifyRulesHTML(rules, chans, j.days, `      <div class="rule ${esc(rules.quiet.on ? "" : "off")}"><label class="tog"><input type="checkbox" id="q-on" ${esc(rules.quiet.on ? "checked" : "")}><i></i></label>
        <div style="flex:1"><b>Quiet hours</b><small>Nothing reaches your channels in this window: it arrives when it ends. The bell still shows it.</small>
        <div class="row" style="margin-top:6px"><input type="time" id="q-from" value="${esc(rules.quiet.from)}"><span class="small muted">to</span><input type="time" id="q-to" value="${esc(rules.quiet.to)}"></div></div></div>
      <div class="rule ${esc(rules.autofollow && rules.autofollow.on ? "" : "off")}"><label class="tog"><input type="checkbox" id="af-on" ${esc(rules.autofollow && rules.autofollow.on ? "checked" : "")}><i></i></label>
        <div style="flex:1"><b>Follow the shows you finish</b><small>When you finish the last season of a show or anime that continues (renewed, a new season in production), it is followed for you. One that ended is checked again at every refresh, so a surprise renewal is caught too.</small></div></div>
`)}
      <p class="small muted" style="margin:14px 0 0">What you follow is listed in <a class="score" href="#/following">Following</a>.</p></div></div>`;
  wireNotifications(); wireNotifyRules();   // notifyrules.js (0.8.10)
}
function wireNotifications() {
  const fields = () => { const o = {}; document.querySelectorAll("[data-chf]").forEach(i => { o[i.dataset.chf] = i.value; }); return o; };
  const res = (ok, msg) => { const r = $("ch-res"); r.className = "tmsg " + (ok ? "ok" : "bad"); r.textContent = (ok ? "✓ " : "✗ ") + msg; };
  $("chk").onclick = e => { const k = e.target.closest("[data-k]"); if (k) { chKind = k.dataset.k; renderNotifications(); } };
  $("ch-test").onclick = async () => { $("ch-res").textContent = "Sending…"; $("ch-res").className = "tmsg"; const r = await api("/api/notify/test", { kind: chKind, fields: fields() }); if ($("ch-res")) res(r.ok, r.ok ? "Sent: check that it arrived" : r.msg); };
  $("ch-save").onclick = async e => {
    const b = e.currentTarget; b.disabled = true;   // a second press made a second channel
    const r = await api("/api/notify/channels", { kind: chKind, name: $("ch-name").value, fields: fields() });
    if (!r.ok) { b.disabled = false; if (b.isConnected) res(false, r.msg); return; }
    const f = $("ch-icon-file") && $("ch-icon-file").files[0];
    if (f) { const u = await uploadIcon(r.id, f); if (!u.ok) toast("Channel saved, but the icon was not: " + u.msg, true); }
    if (!$("ch-save")) return;   // another page was opened meanwhile
    $("ch-name").value = $("ch-res").textContent = ""; if ($("ch-icon-file")) $("ch-icon-file").value = "";
    document.querySelectorAll("input[data-chf]").forEach(i => { i.value = ""; });
    toast("Channel saved"); await notifAgain();
  };
  sbox().onclick = async e => {
    const t = e.target.closest("[data-test]"), d = e.target.closest("[data-del]");
    if (t) { t.disabled = true; const r = await api("/api/notify/test", { id: Number(t.dataset.test) }); toast(r.ok ? "Test sent" : r.msg || "Sending failed", !r.ok); await notifAgain(); }
    if (d && await ask("Remove this channel? Its address is deleted.", "Remove", true)) { if (await took("/api/notify/channels/delete", { id: Number(d.dataset.del) }, "Could not remove it")) { NOTIF.channels = NOTIF.channels.filter(c => c.id !== Number(d.dataset.del)); await notifAgain(); } }
    const ic = e.target.closest("[data-icon]");
    if (ic) { iconModal(Number(ic.dataset.icon), ic.dataset.kind, ic.dataset.name); return; }
    const ap = e.target.closest("[data-rch] [data-app]");
    if (ap) { const k = ap.closest("[data-rch]").dataset.rch; saveRules({ [k]: { app: NOTIF.rules[k].app === false } }); return; }
    const c = e.target.closest("[data-rch] [data-c]");
    if (c) {
      const k = c.closest("[data-rch]").dataset.rch, cur = NOTIF.rules[k].channels || ["*"];
      let next;
      if (c.dataset.c === "*") next = ["*"];
      else { const id = Number(c.dataset.c), list = cur.includes("*") ? [] : cur.slice(); next = list.includes(id) ? list.filter(x => x !== id) : list.concat(id); if (!next.length) next = ["*"]; }
      saveRules({ [k]: { channels: next } });
    }
  };
  sbox().onchange = e => {
    const en = e.target.closest("[data-en]"), on = e.target.closest("[data-ron]"), dd = e.target.closest("[data-rdays]");
    if (en) api("/api/notify/channels/enable", { id: Number(en.dataset.en), on: en.checked }).then(r => { if (r.ok) NOTIF.channels = r.channels; else toast(r.msg || "Could not change it", true); notifDraw(); });
    if (on) saveRules({ [on.dataset.ron]: { on: on.checked } });
    if (dd) saveRules({ [dd.dataset.rdays]: { days: Number(dd.value) } });
    if (["q-on", "q-from", "q-to"].includes(e.target.id)) saveRules({ quiet: { on: $("q-on").checked, from: $("q-from").value, to: $("q-to").value } });
    if (e.target.id === "af-on") saveRules({ autofollow: { on: e.target.checked } });
  };
}
/* a channel's own icon instead of the Apprise logo */
function iconFields(kind, p) {
  return `<label class="fl">Icon (optional)</label><input type="text" data-chf="icon" id="${p}-icon-url" placeholder="https://… address of an image on the internet" autocomplete="off" spellcheck="false">
    ${kind === "discord" ? `<div class="row small"><span class="muted">or</span><label class="btn btn-s" style="cursor:pointer">Upload an image<input type="file" id="${p}-icon-file" accept="image/png,image/jpeg,image/gif" hidden></label><span class="muted" id="${p}-icon-fn">PNG, JPG or GIF up to 1 MB: it becomes the picture of the webhook in Discord.</span></div>` : ""}
    <div class="small muted">Without an icon, ${esc(kind === "discord" ? "Discord shows the webhook's own picture" : "ntfy shows no picture")} (never the Apprise logo).</div>`;
}
document.addEventListener("change", e => {
  if (e.target.id && e.target.id.endsWith("-icon-file")) { const n = $(e.target.id.replace("-file", "-fn")); if (n && e.target.files[0]) n.textContent = e.target.files[0].name; }
});
async function uploadIcon(id, file) {
  const png = await redraw(file, 512);
  if (!png) return { ok: false, msg: "This file is not a picture the browser can read" };
  const fd = new FormData(); fd.append("id", id); fd.append("file", png, "icon.png");
  return api("/api/notify/channels/icon", fd);
}
function iconModal(id, kind, name) {
  modal(`<h3 style="margin-top:0">Icon of ${esc(name)}</h3><div class="form">${iconFields(kind, "im").replace('data-chf="icon" ', "")}
    <div class="row"><button class="btn-p" id="im-ok">Save</button><button class="btn-g" id="im-no">Cancel</button></div><div class="msg" id="im-msg"></div></div>`);
  $("im-no").onclick = closeModal;
  $("im-ok").onclick = async () => {
    const f = $("im-icon-file") && $("im-icon-file").files[0];
    const r = f ? await uploadIcon(id, f) : await api("/api/notify/channels/icon", { id, url: $("im-icon-url").value });
    if (!r.ok) { $("im-msg").textContent = r.msg || "Could not save it"; return; }
    closeModal(); NOTIF.channels = r.channels; notifDraw(); toast("Icon saved");
  };
}
async function saveRules(part) {
  const r = await api("/api/notify/rules", { rules: part });
  if (!r.ok) { toast(r.msg || "Could not save", true); notifDraw(); return; }   // the switch goes back to what is saved
  NOTIF.rules = r.rules; notifDraw(); toast("Saved");
}
