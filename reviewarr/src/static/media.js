/* ======================================================================
   SETTINGS › ACCOUNT › MEDIA SERVER (0.7.3): your own Plex account (sign-in with plex.tv, in a window
   of plex.tv itself) or Jellyfin / Emby (0.8.11) account (username and password, passed to that server and never kept)
   on the admin's servers. Linked rows with Read now / Unlink (0.8.13: no Main library of its own: Settings › Library decides), the switch for your rating on your servers (Plex, Silo).
   Uses app.js helpers at call time (api, esc, toast, modal, closeModal, ago, ME, SERVER_NAMES, VERSION),
   so it loads before app.js.
   ====================================================================== */
async function renderMediaPanel() {
  const box = $("mediabox"); if (!box) return;
  const m = await api("/api/me/media");
  if (!m.ok) { box.innerHTML = `<h3>Media server</h3><p class="note">${esc(m.msg || "Could not load")}</p>`; return; }
  const linked = new Set(m.links.map(l => l.server));
  const icon = s => `<img class="rbic" src="${esc(svcIconSrc(s))}" alt="">`;
  const name = s => SERVER_NAMES[s] || s;
  /* 0.8.13: the same line under every server: what this link gives */
  const gives = l => "Gives: " + ({ plex: "your watched marks and dates; your rating can go to Plex",
    silo: l.full ? "every watched mark of your profile (also imported ones), read with a key of your own that can only read them"
      : "the watched marks of the plays you finished on Silo. Your rating and Mark watched need a key of your own, which Silo gives once its admin allows API keys for users (in Silo's settings): then link again" }[l.server]
    || (l.server === "jellyfin" || l.server === "emby" ? "your watched marks and dates; Like or Dislike from your rating" : "your watched marks and dates"));
  const row = l => `<div class="sessrow" style="gap:12px">${icon(l.server)}<div style="flex:1;min-width:0"><b>${esc(name(l.server))} · ${esc(l.account)}</b>
      <div class="small ${esc(l.read_error ? "bad" : "muted")}">${l.read_error ? esc(l.read_error)
        : `${esc(l.owned ? "admin of" : "on")} ${esc(l.server_name || name(l.server))} · ${esc(l.read_at ? "read " + ago(l.read_at) : "not read yet")}`}</div>
        <div class="small muted">${esc(gives(l))}</div>
        ${l.server === "plex" && m.plextv ? ptvLine(m.plextv) : ""}</div>
      <button class="btn-g btn-s" data-mread="${esc(l.server)}">Read now</button><button class="btn-g btn-s btn-d" data-munl="${esc(l.server)}">Unlink</button></div>`;
  const can = m.can_link.filter(s => !linked.has(s));
  const hide = !m.links.length && !can.length;   // nothing linked and nothing this user can link yet: no panel
  box.hidden = hide; if (box.previousElementSibling) box.previousElementSibling.hidden = hide;
  if (hide) return;
  box.innerHTML = `<h3>Media server</h3><p class="note">Your own account on the servers of this Reviewarr: watched marks, history and stats become yours.</p>
    ${m.links.map(row).join("")}
    ${m.links.length ? "" : `<p class="small muted">${esc(ME.role === "admin" ? "Not linked: you see the watched marks of the server account set up in Settings › Integrations." : "Not linked yet: you browse the library without watched marks or history.")}</p>`}
    ${can.length ? `<div class="row" style="gap:10px;margin-top:10px">${can.map(s => `<button class="${esc(m.links.length ? "btn-g btn-s" : "btn-p")}" data-mlink="${esc(s)}"><img class="msic" src="${esc(svcIconSrc(s))}" alt="">Link ${esc(name(s))}</button>`).join("")}</div>` : ""}
    ${can.length ? `<p class="small muted" style="margin-top:10px">${can.map(s => esc(LINK_HOW[s] || "")).join("<br>")}</p>` : ""}
    <p class="small muted" style="margin-top:12px" ${esc(m.links.length > 1 ? "" : "hidden")}>Your watched marks count from every linked server and from your viewing history.</p>
    <p class="small muted" style="margin-top:12px">Your rating and Mark watched on the servers (the number on Plex and Silo, Like or Dislike on Jellyfin and Emby): two switches in Settings › Reviews.</p>`;
  box.onclick = async e => {
    const rd = e.target.closest("[data-mread]"), un = e.target.closest("[data-munl]"), ln = e.target.closest("[data-mlink]");
    if (rd) {
      rd.disabled = true; rd.textContent = "Reading…";
      const r = await api("/api/me/media/read", { server: rd.dataset.mread });
      toast(r.msg || (r.ok ? "Read" : "Could not read"), !r.ok); renderMediaPanel();
    } else if (un) {
      const lk = m.links.find(l => l.server === un.dataset.munl) || {};
      if (!await ask("Unlink your " + name(un.dataset.munl) + " account? Your watched marks from it disappear from Reviewarr (your reviews stay)."
        + (un.dataset.munl === "silo" && lk.full ? " In Silo › API Keys you can also delete the key named Reviewarr." : "")
        + (lk.watchlist ? " Your Plex watchlist is removed from My lists too, with its plex.tv key: titles you add to it on Plex stop becoming requests (requests already made stay)." : "")
        + (un.dataset.munl === "silo" ? " If your Silo watchlist is in My lists, it is removed from there too." : ""), "Unlink", true)) return;
      const r = await api("/api/me/media/unlink", { server: un.dataset.munl });
      toast(r.ok ? name(un.dataset.munl) + " unlinked" + (r.note ? ". " + r.note : "") : r.msg, !r.ok || !!r.note); renderMediaPanel();
    } else if (ln && ln.dataset.mlink === "silo") {
      linkSilo();
    } else if (ln && (ln.dataset.mlink === "jellyfin" || ln.dataset.mlink === "emby")) {
      linkJellyfin(ln.dataset.mlink);
    } else if (ln && ln.dataset.mlink === "plex") {
      linkPlex();
    } else if (e.target.closest("[data-ptv=allow]")) {   // 0.8.15: the watchlist permission alone
      plexwlAllow($("ptvbox"), {}, { base: "/api/me/plextv", done: renderMediaPanel });
    } else if (e.target.closest("[data-ptv=remove]")) {
      if (!await ask("Take the plex.tv permission away? The watchlist button stops changing your Plex watchlist"
        + (m.plextv && m.plextv.list ? ", and your Plex watchlist list in My lists stops until you allow it again." : ".") + " Your watchlist on Plex stays as it is.", "Remove", true)) return;
      const r = await api("/api/me/plextv/remove", {});
      toast(r.ok ? "plex.tv permission removed" : r.msg, !r.ok); renderMediaPanel();
    }
  };
  if (m.plextv && m.plextv.waiting > 0 && $("ptvbox")) { plexwl.base = "/api/me/plextv"; plexwl.done = renderMediaPanel; plexwlWait($("ptvbox"), m.plextv.waiting); }   // back after a reload
  thumbsWire();
}

/* 0.8.13: Silo. Reviewarr asks Silo for a code; you approve it in Silo (Activate), where you are signed in as yourself.
   Nothing of yours is typed here and no key of yours is kept. An account with several profiles then picks one. */
/* 0.8.13: how each server is linked, in the same words for all */
const LINK_HOW = {
  plex: "Plex: sign in on plex.tv. Reviewarr never sees your password.",
  jellyfin: "Jellyfin: type a code in Jellyfin (Quick Connect), or use your username and password. Reviewarr never keeps the password.",
  silo: "Silo: approve a code in Silo. Reviewarr never sees your password.",
  emby: "Emby (experimental): your username and password, sent only to Emby and never kept. With Emby Connect, set a local password on the server first."
};
/* 0.8.13: the same window when any link succeeds (Plex, Jellyfin, Emby, Silo): the account and a Done button */
function linkDone(name, account, note = "") {
  modal(`<h3>Link your ${esc(name)} account</h3><div class="row" style="gap:14px;align-items:center;margin:14px 0"><span class="ok" style="font-size:26px">✓</span><div><b>Linked as ${esc(account)}</b><div class="small muted">Your watched marks were read.</div></div></div>
    ${note ? `<p class="small muted">${esc(note)}</p>` : ""}
    <div class="row" style="margin-top:14px"><span style="flex:1"></span><button type="button" class="btn-p" id="lk-ok">Done</button></div>`);
  $("lk-ok").onclick = () => { closeModal(); renderMediaPanel(); };
}
function linkSilo() {
  let stop = false;
  const head = "<h3>Link your Silo account</h3>";
  const close = () => { stop = true; api("/api/me/media/silo/cancel", {}); closeModal(); };
  const fail = msg => { stop = true; modal(`${head}<p class="note bad">${esc(msg || "Could not link")}</p>
      <div class="row" style="margin-top:14px;gap:8px"><span style="flex:1"></span><button type="button" class="btn-g" id="sl-x">Close</button><button type="button" class="btn-p" id="sl-again">Try again</button></div>`);
    $("sl-x").onclick = closeModal; $("sl-again").onclick = () => linkSilo(); };
  const linked = account => { stop = true; linkDone("Silo", account); };
  const choose = profiles => { stop = true; modal(`${head}<p class="note">Your Silo account has several profiles: which one is yours?</p>
      <div class="row" style="gap:8px;flex-wrap:wrap;margin:12px 0">${profiles.map(p => `<button type="button" class="btn-g" data-slp="${esc(p.id)}">${esc(p.name || "Profile")}</button>`).join("")}</div>
      <div class="msg" id="sl-msg"></div><div class="row"><span style="flex:1"></span><button type="button" class="btn-g" id="sl-no">Cancel</button></div>`);
    $("sl-no").onclick = close;
    document.querySelectorAll("[data-slp]").forEach(b => { b.onclick = async () => {
      document.querySelectorAll("[data-slp]").forEach(x => { x.disabled = true; });
      $("sl-msg").textContent = "Reading your watched marks…";
      const r = await api("/api/me/media/silo/profile", { profile: b.dataset.slp });
      if (r.ok) linked(r.account); else fail(r.msg);
    }; }); };
  modal(`${head}<p class="note">Asking Silo for a code…</p><div class="row"><span style="flex:1"></span><button type="button" class="btn-g" id="sl-no">Cancel</button></div>`);
  $("sl-no").onclick = close;
  const asking = winStill();
  api("/api/me/media/silo/start", {}).then(r => {
    if (stop || !asking()) { stop = true; if (r.ok) api("/api/me/media/silo/cancel", {}); return; }   // closed while it was asking
    if (!r.ok) { fail(r.msg); return; }
    modal(`${head}${r.url ? `<p class="note">Press <b>Open Silo</b>: the page opens with the code already filled in. Sign in there as yourself if Silo asks, then approve.</p>`
      : `<p class="note">On the device where you watch Silo, open Silo in the browser at the address you use (the one your admin gave you) followed by <b>/activate</b>, for example <code>https://silo.example.com/activate</code>. Sign in as yourself if asked, type this code and approve:</p>`}
      <div class="lkcode"><b>${esc(r.code)}</b><button type="button" class="btn-g btn-s" id="lk-copy">Copy code</button></div>
      ${r.url ? `<p style="text-align:center"><a class="btn btn-p" href="${esc(safeHref(r.url))}" target="_blank" rel="noopener noreferrer">Open Silo ↗</a></p>` : ""}
      <div class="row" style="gap:14px;align-items:center;margin:14px 0"><div class="spin"></div><div><b>Waiting for Silo…</b><div class="small muted" id="sl-left"></div></div></div>
      <div class="row" style="margin-top:14px"><span style="flex:1"></span><button type="button" class="btn-g" id="sl-no">Cancel</button></div>`);
    $("lk-copy").onclick = () => copy(r.code, "Code");
    $("sl-no").onclick = close;
    const every = Math.max(2, Number(r.interval) || 5) * 1000;
    const tick = async () => {
      if (stop || $("modal").hidden || !$("sl-left")) return;
      const here = winStill(), c = await api("/api/me/media/silo/check", {});
      if (stop || !here()) return;
      if (c.ok && c.waiting) { $("sl-left").textContent = "The code expires in " + Math.max(1, Math.round(c.left / 60)) + " minutes."; setTimeout(tick, every); return; }
      if (!c.ok) fail(c.msg); else if (c.profiles) choose(c.profiles); else linked(c.account);
    };
    setTimeout(tick, every);
  });
}

/* 0.8.13: Jellyfin with a Quick Connect code (typed in Jellyfin, user menu › Quick Connect); the username and
   password stay as the other way, and the only one for Emby or when the admin turned Quick Connect off */
function linkJellyfin(server = "jellyfin") {
  if (server !== "jellyfin") { linkByPassword(server); return; }
  let stop = false;
  const head = "<h3>Link your Jellyfin account</h3>";
  const close = () => { stop = true; api("/api/me/media/jellyfin/qc/cancel", {}); closeModal(); };
  const other = () => { stop = true; api("/api/me/media/jellyfin/qc/cancel", {}); linkByPassword("jellyfin"); };
  const fail = msg => { stop = true; modal(`${head}<p class="note bad">${esc(msg || "Could not link")}</p>
      <div class="row" style="margin-top:14px;gap:8px"><span style="flex:1"></span><button type="button" class="btn-g" id="qc-x">Close</button><button type="button" class="btn-p" id="qc-again">Try again</button></div>`);
    $("qc-x").onclick = closeModal; $("qc-again").onclick = () => linkJellyfin(); };
  modal(`${head}<p class="note">Asking Jellyfin for a code…</p><div class="row"><span style="flex:1"></span><button type="button" class="btn-g" id="qc-no">Cancel</button></div>`);
  $("qc-no").onclick = close;
  const asking = winStill();
  api("/api/me/media/jellyfin/qc/start", {}).then(r => {
    if (stop || !asking()) { stop = true; if (r.ok) api("/api/me/media/jellyfin/qc/cancel", {}); return; }   // closed while it was asking
    if (!r.ok) { if (r.password) linkByPassword("jellyfin", r.msg); else fail(r.msg); return; }
    modal(`${head}<p class="note">In Jellyfin, where you are signed in as yourself, open your user menu › <b>Quick Connect</b> and type this code:</p>
      <div class="lkcode"><b>${esc(r.code)}</b><button type="button" class="btn-g btn-s" id="lk-copy">Copy code</button></div>
      ${r.url ? `<p style="text-align:center"><a class="btn btn-p" href="${esc(safeHref(r.url))}" target="_blank" rel="noopener noreferrer">Open Jellyfin ↗</a></p><p class="small muted" style="text-align:center">The code is already filled in: sign in if asked, then press Authorize.</p>` : ""}
      <div class="row" style="gap:14px;align-items:center;margin:14px 0"><div class="spin"></div><div><b>Waiting for Jellyfin…</b><div class="small muted" id="qc-left"></div></div></div>
      <div class="row" style="margin-top:14px;gap:8px"><button type="button" class="btn-g btn-s" id="qc-pw">Use username and password</button><span style="flex:1"></span><button type="button" class="btn-g" id="qc-no">Cancel</button></div>`);
    $("lk-copy").onclick = () => copy(r.code, "Code");
    $("qc-no").onclick = close; $("qc-pw").onclick = other;
    // 0.8.13: one check at a time; back on this tab (after authorizing in Jellyfin's) it checks at once
    let busy = false, timer = 0;
    const wake = () => { if (!document.hidden) { clearTimeout(timer); tick(); } };
    const done = () => { stop = true; clearTimeout(timer); document.removeEventListener("visibilitychange", wake); };
    const tick = async () => {
      if (stop || busy || $("modal").hidden || !$("qc-left")) { if (stop || $("modal").hidden) done(); return; }
      busy = true;
      const here = winStill(), c = await api("/api/me/media/jellyfin/qc/check", {});
      busy = false;
      if (stop || !here()) { done(); return; }
      if (c.ok && c.waiting) { $("qc-left").textContent = "The code expires in " + Math.max(1, Math.round(c.left / 60)) + " minutes."; timer = setTimeout(tick, 3000); return; }
      done();
      if (!c.ok) { fail(c.msg); return; }
      linkDone("Jellyfin", c.account);
    };
    document.addEventListener("visibilitychange", wake);
    timer = setTimeout(tick, 3000);
  });
}

function linkByPassword(server = "jellyfin", why = "") {   // 0.8.11: Emby too (same form, its own route)
  const nm = server === "emby" ? "Emby" : "Jellyfin";
  modal(`<h3>Link your ${esc(nm)} account</h3>${why ? `<p class="note">${esc(why)}</p>` : ""}<p class="note">Your username and password on the ${esc(nm)} server of this Reviewarr. They go only to ${esc(nm)}: Reviewarr keeps the sign-in key it gets back, never the password.${server === "emby" ? " With Emby Connect, set a local password for your user on the Emby server first." : ""}</p>
    <form id="jl-form" class="form" style="max-width:none"><input type="text" id="jl-user" placeholder="${esc(nm)} username" autocomplete="off" maxlength="100">
      <input type="password" id="jl-pass" placeholder="${esc(nm)} password" autocomplete="off" maxlength="256"><div class="msg" id="jl-msg"></div>
      <div class="row"><span style="flex:1"></span><button type="button" class="btn-g" id="jl-no">Cancel</button><button class="btn-p" type="submit" id="jl-ok">Link</button></div></form>`);
  $("jl-user").focus();
  $("jl-no").onclick = closeModal;
  $("jl-form").onsubmit = async e => {
    e.preventDefault();
    $("jl-ok").disabled = true; $("jl-msg").textContent = "Signing in and reading your watched marks…";
    const r = await api(server === "emby" ? "/api/me/media/emby" : "/api/me/media/jellyfin", { username: $("jl-user").value, password: $("jl-pass").value });
    $("jl-pass").value = "";
    if (!r.ok) { $("jl-ok").disabled = false; $("jl-msg").textContent = r.msg || "Could not link"; return; }
    linkDone(nm, r.account);
  };
}

/* Link Plex: the plex.tv window opens at once (a window opened later, after the answer, would be blocked), then
   this page asks Reviewarr every 2 seconds whether plex.tv said yes. */
function linkPlex() {
  const w = window.open("", "_blank");
  if (w) w.opener = null;
  let stop = false;
  const done = html => { stop = true; modal(html); };
  const close = () => { stop = true; api("/api/me/media/plex/cancel", {}); closeModal(); };
  modal(`<h3>Link your Plex account</h3><p class="note">Opening plex.tv…</p><div class="row"><span style="flex:1"></span><button type="button" class="btn-g" id="pl-no">Cancel</button></div>`);
  $("pl-no").onclick = close;
  const asking = winStill();
  api("/api/me/media/plex/start", {}).then(r => {
    if (stop || !asking()) { stop = true; if (r.ok) api("/api/me/media/plex/cancel", {}); if (w) w.close(); return; }   // closed while it was asking
    if (!r.ok) { if (w) w.close(); done(`<h3>Link your Plex account</h3><p class="note bad">${esc(r.msg || "plex.tv did not answer")}</p><div class="row"><span style="flex:1"></span><button type="button" class="btn-g" id="pl-x">Close</button></div>`); $("pl-x").onclick = closeModal; return; }
    if (w) w.location.href = safeHref(r.url);
    modal(`<h3>Link your Plex account</h3><p class="note">A plex.tv window opened. Sign in there and allow <b>Reviewarr</b>: this page goes on by itself.</p>
      <div class="row" style="gap:14px;align-items:center;margin:14px 0"><div class="spin"></div><div><b>Waiting for plex.tv…</b><div class="small muted" id="pl-left"></div></div></div>
      <p class="small muted">Window blocked or closed? <a class="score" href="${esc(safeHref(r.url))}" target="_blank" rel="noopener noreferrer">Open plex.tv again</a></p>
      <div class="row" style="margin-top:14px"><span style="flex:1"></span><button type="button" class="btn-g" id="pl-no">Cancel</button></div>`);
    $("pl-no").onclick = close;
    const tick = async () => {
      if (stop || $("modal").hidden || !$("pl-no")) return;
      const here = winStill(), c = await api("/api/me/media/plex/check", {});
      if (stop || !here()) return;
      if (c.ok && c.waiting) { if ($("pl-left")) $("pl-left").textContent = "The request expires in " + Math.max(1, Math.round(c.left / 60)) + " minutes."; setTimeout(tick, 2000); return; }
      if (w && !w.closed) w.close();
      if (c.ok) {
        stop = true;
        linkDone("Plex", c.account, "Reviewarr keeps only the key for the Plex server of this Reviewarr, not your plex.tv account. To remove Reviewarr from your account later: plex.tv › Authorized Devices.");
      } else {
        done(`<h3>Link your Plex account</h3><p class="note bad">${esc(c.msg || "Could not link")}</p>
          <div class="row" style="margin-top:14px;gap:8px"><span style="flex:1"></span><button type="button" class="btn-g" id="pl-x">Close</button><button type="button" class="btn-p" id="pl-again">Try again</button></div>`);
        $("pl-x").onclick = closeModal; $("pl-again").onclick = () => linkPlex();
      }
    };
    setTimeout(tick, 2000);
  });
}

/* 0.8.13: Jellyfin and Emby keep only Like / Dislike: each user's thresholds */
/* 0.8.15: the plex.tv permission of the watchlist, under the Plex link (every user, apart from Requests) */
function ptvLine(p) {
  const what = p.allowed ? (p.list ? "used by the watchlist button and by your list in Media hub › My lists" : "the watchlist button adds and removes titles on it")
    : "the watchlist button adds titles to your Plex watchlist once allowed";
  return `<div class="ptvline" id="ptvbox"><span>Watchlist on plex.tv: <b class="${esc(p.allowed ? "ok" : "")}">${esc(p.allowed ? "allowed" : "not allowed")}</b> · ${esc(what)}</span>
    ${p.allowed ? '<button class="btn-g btn-s" data-ptv="remove">Remove</button>' : '<button class="btn-p btn-s" data-ptv="allow">Allow on plex.tv</button>'}</div>`;
}
function thumbsHTML(m) {
  const opt = (v, cur, label) => `<option value="${esc(v)}" ${esc(Number(v) === Number(cur) ? "selected" : "")}>${esc(label)}</option>`;
  const lo = Array.from({ length: 10 }, (_, i) => opt(i, m.dislike_upto, i === 0 ? "None" : String(i))).join("");
  const hi = Array.from({ length: 10 }, (_, i) => opt(i + 1, m.like_from, String(i + 1))).join("");
  return `<div style="margin:12px 0 0 42px" id="thumbs"><b class="small">${esc(m.thumbs.map(s => SERVER_NAMES[s] || s).join(" and "))}: Like or Dislike</b>
    <div class="row small" style="gap:10px;margin-top:6px;align-items:center">Dislike up to <select id="th-lo">${lo}</select> Like from <select id="th-hi">${hi}</select></div>
    <div class="thscale" id="th-scale">${thumbsScale(m.dislike_upto, m.like_from)}</div>
    <div class="small muted">Between the two: no thumb. Applies to the reviews you save from now on.</div></div>`;
}
function thumbsScale(lo, hi) {
  return Array.from({ length: 10 }, (_, i) => { const n = i + 1, c = n <= lo ? "dn" : n >= hi ? "up" : "nu";
    return `<span class="${esc(c)}" title="${esc(c === "dn" ? "Dislike" : c === "up" ? "Like" : "No thumb")}">${esc(n)}</span>`; }).join("");
}
function thumbsWire() {
  if (!$("th-lo")) return;
  const save = async () => {
    const lo = Number($("th-lo").value), hi = Number($("th-hi").value);
    if (hi <= lo) { toast("Like must start above Dislike", true); return; }
    const r = await api("/api/me/media/push", { dislike_upto: lo, like_from: hi });
    if (!r.ok) { toast(r.msg, true); return; }
    $("th-scale").innerHTML = thumbsScale(r.dislike_upto, r.like_from); toast("Saved");
  };
  $("th-lo").onchange = save; $("th-hi").onchange = save;
}
