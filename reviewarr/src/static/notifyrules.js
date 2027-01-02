/* ======================================================================
   SETTINGS › NOTIFICATIONS › WHAT TO TELL YOU (0.8.10): one table per group that folds (Expand all /
   Collapse all), one line per notice, a tick per place (the bell and each channel), the long text in the ⓘ. The
   admins' group only shows to admins. The quiet hours and Follow the shows you finish fold as the last group.
   Saves through saveRules (app.js). No On switch: a notice is on while one place is ticked. The days keep data-rdays (app.js).
   ====================================================================== */
const NOTIFY_GROUPS = [
  { id: "follow", name: "Titles you follow", rows: [
    ["episodes", "New episodes", "On the day a new episode of a show you follow comes out."],
    ["cinema", "Movies in cinemas", "Before a movie you follow opens in cinemas in your country, and on the day.", "days before"],
    ["digital", "Digital and disc releases", "On the day a movie you follow can be bought or rented, and when it comes out on DVD / Blu-ray (choose per movie in Following)."],
    ["headlines", "In the news", "A headline from your Spotlight feeds names a title or a person you follow."]] },
  { id: "you", name: "You and your reviews", rows: [
    ["review", "Review reminder", "When a movie or show you finished has no review yet.", "days after finishing"],
    ["season", "Season finished", "When you watch the last episode of a season."],
    ["comments", "Comments", "Somebody comments on a review you share, or on one where you commented too."],
    ["recap", "Your year in review", "Once a year, on 24 December, when the story of your year is ready."],
    ["digest", "Weekly digest", "Every Monday at 9:00: what comes out this week and what is waiting for a review."]] },
  { id: "library", name: "Requests and the library", rows: [
    ["requests", "Your requests", "Approved, declined, downloaded, ready to watch; a list of yours suspended or back."],
    ["leaving", "Leaving soon", "7 days before Library care removes a title you asked for, and when it is removed."],
    ["reports", "Your reports", "A problem you reported is fixed (with the admin's reply)."]] },
  { id: "admin", name: "For admins", admin: true, rows: [
    ["admin_requests", "Requests to approve", "Someone asks for a title, a list asks for its titles, a removed title is asked again."],
    ["admin_care", "Library care", "The daily summary, a run that stopped (no watch data, a big batch), a user's link that no longer works, someone pressed I'm still watching."],
    ["admin_issues", "Reported problems", "A user reports a problem with a title."],
    ["admin_tracearr", "Tracearr", "A new High account alert; new people on your servers."],
    ["admin_ai", "AI servers on your network", "A user asks to use an AI server at home."],
    ["admin_update", "Updates", "A newer version of Reviewarr is out, with the link to what changed."]] }];
/* the envelope of the email channels, the same everywhere (Where to send them, Add a channel, What to tell you) */
const MAIL_SVG = '<svg class="nenv" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3.5 6.5l8.5 6.5 8.5-6.5"/></svg>';
const notifyOpen = new Set();   // every group closed when the page opens (setNotifications empties it)
function notifyKeys() { return NOTIFY_GROUPS.filter(g => !g.admin || isAdmin()).flatMap(g => g.rows.map(r => r[0])); }
function notifyRulesHTML(rules, chans, days, tail) {
  const on = chans.filter(c => c.enabled !== false);
  const has = (r, id) => (r.channels || ["*"]).includes("*") || (r.channels || []).includes(id);
  const row = ([k, title, text, daysLabel]) => { const r = rules[k] || {};
    return `<tr class="${esc(r.on ? "" : "off")}" data-rch="${esc(k)}"><td><b>${esc(title)}</b><span class="ni" data-ntip="${esc(text)}">i</span>${daysLabel ? ` <select data-rdays="${esc(k)}">${days.map(d => `<option value="${esc(d)}" ${d === r.days ? "selected" : ""}>${esc(d)}</option>`).join("")}</select> <span class="small muted">${esc(daysLabel)}</span>` : ""}</td>
      <td class="nfill"></td><td><span class="ck ${esc(r.on && r.app !== false ? "on" : "")}" data-napp="1" data-ntip="Under the bell at the top">✓</span></td>
      ${on.map(c => `<td><span class="ck ${esc(r.on && has(r, c.id) ? "on" : "")}" data-nc="${esc(c.id)}" data-ntip="${esc(c.name)}">✓</span></td>`).join("")}<td class="nfill"></td></tr>`; };
  const summary = g => { const rs = g.rows.map(([k]) => rules[k] || {}), n = rs.filter(r => r.on).length;
    return `${g.rows.length} notices · ${n === g.rows.length ? "all" : n} on`; };
  const groups = NOTIFY_GROUPS.filter(g => !g.admin || isAdmin()).map(g => `<div class="nfold ${esc(notifyOpen.has(g.id) ? "open" : "")}" data-nf="${esc(g.id)}">
    <button type="button" class="nfh" data-nft="${esc(g.id)}"><span class="nfc">▸</span><b>${esc(g.name)}</b><span class="small muted">${esc(summary(g))}</span></button>
    <div class="nfb"><table class="ntab"><thead><tr><th></th><th class="nfill"></th><th class="nch" data-ntip="Under the bell at the top"><i>${ico("bell")}</i><small>In app</small></th>${on.map(c => `<th class="nch" data-ntip="${esc(c.name + (c.hint ? " · " + c.hint : ""))}">${notifyChanIcon(c)}<small>${esc(c.name)}</small></th>`).join("")}<th class="nfill"></th></tr></thead><tbody>${g.rows.map(row).join("")}</tbody></table></div></div>`).join("");
  const last = `<div class="nfold ${esc(notifyOpen.has("quiet") ? "open" : "")}" data-nf="quiet"><button type="button" class="nfh" data-nft="quiet"><span class="nfc">▸</span><b>Quiet hours and following</b><span class="small muted">${esc(rules.quiet.on ? "quiet " + rules.quiet.from + " – " + rules.quiet.to : "no quiet hours")}</span></button><div class="nfb">${tail}</div></div>`;
  const all = NOTIFY_GROUPS.filter(g => !g.admin || isAdmin()).every(g => notifyOpen.has(g.id)) && notifyOpen.has("quiet");
  return `<div class="row" style="margin:-4px 0 6px"><span class="sp"></span><a href="#" class="score small" id="nf-all">${all ? "Collapse all" : "Expand all"}</a></div><div class="nfwrap" style="--nlab:${esc(notifyLabelWidth())}px">${groups}${last}</div>`;
}
/* 0.8.11 (4K 42"): the label column is as wide as the longest notice name, the same in every group;
   0.8.12: the ticks are centred in the free space after it, like the controls of the other settings (an empty cell each side) */
function notifyLabelWidth() {
  const ctx = (notifyLabelWidth.c = notifyLabelWidth.c || document.createElement("canvas")).getContext("2d"), fam = getComputedStyle(document.body).fontFamily;
  const w = (t, f) => { ctx.font = f + " " + fam; return ctx.measureText(t).width; };
  const rows = NOTIFY_GROUPS.filter(g => !g.admin || isAdmin()).flatMap(g => g.rows);
  const most = Math.max(...rows.map(([, title, , dl]) => w(title, "700 13px") + 24 + (dl ? 76 + w(dl, "12px") : 0)));
  return Math.round(Math.min(560, Math.max(200, most + 16)));
}
function notifyChanIcon(c) {   // the channel's own icon, else its platform's logo, else a bell
  if (c.icon) return `<img src="/api/notify/channels/${esc(c.id)}/icon" alt="">`;
  if (c.kind === "email") return MAIL_SVG;
  return SVC_ICONS.includes(c.kind) ? `<img src="/static/icons/${esc(c.kind)}.svg?v=${esc(VERSION)}" alt="">` : "<i>" + ico("bell") + "</i>";
}
function wireNotifyRules() {
  document.querySelectorAll("[data-ntip]").forEach(el => { el.onmouseenter = () => showTip(el, esc(el.dataset.ntip)); el.onmouseleave = hideTip; });
  document.querySelectorAll("[data-nft]").forEach(b => b.onclick = () => { const id = b.dataset.nft; notifyOpen.has(id) ? notifyOpen.delete(id) : notifyOpen.add(id); notifDraw(); });   // channels.js: a channel being written stays
  const a = $("nf-all");
  if (a) a.onclick = e => { e.preventDefault(); const ids = NOTIFY_GROUPS.filter(g => !g.admin || isAdmin()).map(g => g.id).concat("quiet");
    const open = a.textContent === "Expand all"; ids.forEach(id => open ? notifyOpen.add(id) : notifyOpen.delete(id)); notifDraw(); };
  // 0.8.10: no On switch: a notice is on while at least one place is ticked (the bell or a channel), off with none
  document.querySelectorAll("[data-nc],[data-napp]").forEach(b => b.onclick = e => {
    e.stopPropagation();
    const k = b.closest("[data-rch]").dataset.rch;
    inLine(() => {
      const r = NOTIF.rules[k], ids = NOTIF.channels.filter(c => c.enabled !== false).map(c => c.id);
      let app = !!r.on && r.app !== false;
      let cur = !r.on ? [] : (r.channels || ["*"]).includes("*") ? ids.slice() : (r.channels || []).filter(x => ids.includes(x));
      if (b.dataset.napp) app = !app;
      else { const id = Number(b.dataset.nc); cur = cur.includes(id) ? cur.filter(x => x !== id) : cur.concat(id); }
      const on = app || cur.length > 0;
      return saveRules({ [k]: { on, app, channels: ids.length && ids.every(x => cur.includes(x)) ? ["*"] : cur } });
    });
  });
}
