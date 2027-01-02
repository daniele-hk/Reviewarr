/* ======================================================================
   SETTINGS › SECURITY & LOG, first part (moved out of app.js in 0.8.17): the hardening checklist, Sessions (a
   label | control row, saved when chosen), the master key and the connection. The event log
   (setLogs) stays in app.js. Uses app.js / settings.js helpers at call time (api, esc, srow, plural, fmtWhen, toast).
   ====================================================================== */
async function setSecurity() {
  const s = await api("/api/security");
  if (!setHere("security")) return;
  const src = { file: "a separate read-only file (REVIEWARR_MASTER_KEY_FILE)", env: "a container variable (REVIEWARR_MASTER_KEY)", data: "the data folder (data/master.key)" }[s.master_source];
  sbox().innerHTML = `<div class="cols2"><div>
    <div class="panel"><h3>Hardening checklist</h3><p class="note">What Reviewarr can check from inside its container.</p>
      ${s.checks.map(c => `<div class="check"><span class="s ${c.ok ? "ok" : "no"}">${c.ok ? "✓" : c.optional ? "○" : "!"}</span><div style="flex:1">${esc(c.label)}${c.tip ? `<span class="info" data-tip="${esc(c.tip)}">i</span>` : ""}${c.hint ? `<div class="small muted">${esc(c.hint)}</div>` : ""}</div>${c.help ? `<a class="learn" href="#/help/${esc(c.help)}">How to →</a>` : ""}</div>`).join("")}
      <p class="note" style="margin-top:12px">See Help › Security for the container settings that close the remaining points.</p></div>
    <div class="panel" style="margin-top:20px"><h3>Sessions</h3><p class="note">Sign users out automatically when they have not used Reviewarr for a while.</p>
      ${srow("Sign out after", "Saved as soon as you choose.", `<select id="idle">${s.idle_choices.map(d => `<option value="${esc(String(d))}" ${d === s.idle_days ? "selected" : ""}>${esc(d ? plural(d, "day") + " without activity" : "Never (stay signed in for 30 days)")}</option>`).join("")}</select>`)}</div></div>
    <div class="panel"><h3>Master key</h3><p class="note">Encrypts the API keys stored in Settings and the two-factor secrets. Your reviews are not encrypted and never depend on it.</p>
      <div class="kv"><span>Stored in</span><span>${esc(src)}</span><span>Status</span><span>${!s.master_ok ? '<span class="bad">missing or unreadable</span>' : s.unreadable ? '<span class="bad">does not open the stored keys</span>' : '<span class="ok">readable</span>'}</span>
        <span>Shown</span><span>${s.key_revealed ? "once, " + esc(fmtWhen(s.key_revealed_at)) : "not yet"}</span></div>
      ${s.key_revealed ? '<p class="note" style="margin-top:12px">It cannot be shown again. If you lost it, a full backup contains it (protected by your passphrase). Without either, just enter your API keys again: nothing else is lost.</p>'
        : '<div style="margin-top:12px"><button class="btn-p" id="mk-open">Show it once and save it</button></div>'}
      ${s.master_source === "data" ? '<p class="note" style="margin-top:12px"><span class="bad">The key sits next to your data.</span> Move it to a separate file: the guide explains how in a few steps.</p>' : ""}</div></div>`;
  const cn = s.connection || {};
  const proxyNote = cn.trusted_proxies && cn.trusted_proxies.length
    ? (cn.from_proxy ? `This page came through your reverse proxy (${esc(cn.remote)}), so Reviewarr reads your real address from it.` : `A trusted proxy is set (${esc(cn.trusted_proxies.join(", "))}), but this page came directly from ${esc(cn.remote)}.`)
    : cn.forwarded ? '<span class="bad">This page came through a reverse proxy that Reviewarr does not trust yet</span>: every visitor looks like the proxy, so failed sign-ins of one person slow down everyone. Set <code>TRUSTED_PROXIES</code>.'
    : "No reverse proxy: Reviewarr talks to your browser directly.";
  $("sbox").querySelector(".cols2 > div").insertAdjacentHTML("beforeend", `<div class="panel" style="margin-top:20px"><h3>Connection</h3>
    <div class="kv"><span>Your address, as Reviewarr sees it</span><span class="mono">${esc(cn.client || "")}</span><span>HTTPS</span><span>${cn.https ? '<span class="ok">yes</span> · the sign-in cookie only travels encrypted' : "no (fine at home or through Tailscale)"}</span></div>
    <p class="note" style="margin-top:10px">${proxyNote}</p><a class="learn" href="#/help/reverse-proxy">Using a reverse proxy →</a></div>`);
  let idle = $("idle").value;   // what is saved
  $("idle").onchange = async e => {
    const v = e.target.value, r = await api("/api/security/settings", { idle_days: Number(v) });
    if (r.ok) idle = v; else e.target.value = idle;
    toast(r.ok ? "Saved" : r.msg || "Could not save", !r.ok);
  };
  if ($("mk-open")) $("mk-open").onclick = () => masterKeyModal(true);
}

/* the event log (moved out of app.js in 0.8.17) */
let logState = { cat: "", level: "", q: "" };
const LOG_FIRST = 30;
let logAsk = 0;
async function setLogs(more) {
  const qs = "cat=" + logState.cat + "&level=" + logState.level + "&q=" + encodeURIComponent(logState.q) + (more ? "&before=" + more : "");
  const n = ++logAsk, r = await api("/api/logs?" + qs);
  if (n !== logAsk || !setHere("security")) return;   // a newer search, or another section
  if (!r.events) { if (more) toast(r.msg || "The log could not be read", true); else boxFailed($("evlog") || sbox(), r.msg, () => setLogs()); return; }
  const ev = r.events;
  // 0.8.17: the log opens short (30 events); Older events shows the rest of the page, then reads more
  const rows = ev.map((e, n) => `<div class="logrow lg-${esc(e.level)}" ${!more && n >= LOG_FIRST ? "hidden" : ""}><span class="muted">${esc(fmtWhen(e.at, true))}</span><span class="lv-${esc(e.level)}">${esc(e.level)}</span><span class="dim">${esc(e.cat)}</span><span class="m">${esc(e.msg)}</span><span class="dim">${esc(e.user || "")}${e.ip ? " · " + esc(e.ip) : ""}</span></div>`).join("");
  if (more) { $("logbox").insertAdjacentHTML("beforeend", rows); $("logmore").dataset.before = ev.length ? ev[ev.length - 1].id : ""; $("logmore").hidden = ev.length < 150; return; }
  const q0 = $("lq2"), at = q0 && document.activeElement === q0 ? [q0.selectionStart, q0.selectionEnd] : null, typed = q0 ? q0.value : logState.q;   // the answer never changes what is being typed
  ($("evlog") || sbox()).innerHTML = `<div class="bar"><div class="chips" id="lcat">${[["", "Everything"], ["security", "Security"], ["app", "Activity"]].map(([k, l]) => `<span class="chip ${logState.cat === k ? "on" : ""}" data-k="${k}">${l}</span>`).join("")}</div>
      <div class="chips" id="llev">${[["", "All levels"], ["warn", "Warnings"], ["error", "Errors"]].map(([k, l]) => `<span class="chip ${logState.level === k ? "on" : ""}" data-k="${k}">${l}</span>`).join("")}</div>
      <span class="sp"></span><input type="search" id="lq2" placeholder="Search…" value="${esc(typed)}"><button id="lref">${ico("scan")} Refresh</button></div>
    <div class="panel" style="padding:4px 6px" id="logbox">${rows || '<div class="empty" style="border:0">Nothing logged yet.</div>'}</div>
    <div style="text-align:center;margin-top:14px"><button id="logmore" data-before="${esc(ev.length ? ev[ev.length - 1].id : "")}" ${esc(ev.length < 150 && ev.length <= LOG_FIRST ? "hidden" : "")}>Older events</button></div>
    <p class="note" style="margin-top:10px">Kept for 90 days. Keys and tokens are removed from every message before it is stored.</p>`;
  $("lcat").onclick = e => { const c = e.target.closest("[data-k]"); if (c) { logState.cat = c.dataset.k; setLogs(); } };
  $("llev").onclick = e => { const c = e.target.closest("[data-k]"); if (c) { logState.level = c.dataset.k; setLogs(); } };
  if (at) { $("lq2").focus({ preventScroll: true }); $("lq2").setSelectionRange(at[0], at[1]); }
  $("lq2").oninput = debounce(e => { logState.q = e.target.value; setLogs(); }, 350);
  $("lref").onclick = () => setLogs();
  $("logmore").onclick = () => {
    const hid = [...$("logbox").querySelectorAll(".logrow[hidden]")];
    if (!hid.length) { setLogs($("logmore").dataset.before); return; }
    hid.slice(0, LOG_FIRST * 2).forEach(r => { r.hidden = false; });
    $("logmore").hidden = hid.length <= LOG_FIRST * 2 && ev.length < 150;
  };
}
