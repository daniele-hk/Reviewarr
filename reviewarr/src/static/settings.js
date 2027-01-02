/* ======================================================================
   SETTINGS (0.8.11): tabs on top (For you | Server), then an index of the sections on the left, one
   readable column in the middle and a help / preview column on the right where the screen allows it.
   Every tab keeps its own renderer (account.js, assistant.js, users.js, integrations.js, libsettings.js, system.js,
   notifyrules.js, app.js); the panels it draws into #sbox are stacked in one column and listed in the index.
   0.9.5: on the phone the tabs are one button that opens them in a panel (libphone.js).
   Uses app.js helpers at call time (api, esc, go, isAdmin, $), so it loads before app.js.
   ====================================================================== */
const SET_TABS = [
  { k: "look", t: "Profile & look", g: "you", d: "How Reviewarr looks and writes things for you, on every device you sign in from. Other users keep theirs.", run: () => setLook(), help: "preferences", aside: () => lookAside() },
  { k: "reviews", t: "Reviews", g: "you", d: "Writing, the review buttons of the title pages, and your review assistant.", run: () => setReviews(), help: "review-buttons" },
  { k: "media", t: "My servers", g: "you", d: "Your own Plex, Jellyfin or Emby account: your watched marks, history and stats.", run: () => setMyServers(), help: "media-account", when: () => (STATE.servers || []).length > 0 },
  { k: "notifications", t: "Notifications", g: "you", d: "Where notifications go, and what they tell you.", run: () => setNotifications(), help: "notifications", cw: 980, roomy: true },
  { k: "signin", t: "Sign-in & security", g: "you", d: "Your password, two-factor authentication and the devices you are signed in on.", run: () => setSignin(), help: "lost-2fa" },
  { k: "users", t: "Users", g: "srv", d: "Who can sign in, and what each one may do in Discover.", run: () => setUsers(), help: "requests", cw: 1180, noAside: true },
  { k: "integrations", t: "Integrations", g: "srv", d: "The services Reviewarr connects to: media servers, viewing history, metadata, Radarr / Sonarr and AI.", run: () => setIntegrations(), help: "integrations", wide: true },
  { k: "library", t: "Library", g: "srv", d: "Scans of your media servers, and what admins may do from a title page.", run: () => setLibrary(), help: "settings", keep: ["Automatic scan", "Media servers in the library", "Delete from title pages", "Scan history"] },
  { k: "artwork", t: "Artwork", g: "srv", d: "Where covers and backdrops come from, and the pictures kept for them.", run: () => setLibrary(), help: "settings", keep: ["Artwork sources", "Local artwork", "Artwork cache"] },
  { k: "history", t: "Viewing history", g: "srv", all: true, d: "Every play counted in Stats. Admins: how plays are recorded, and the import of Tracearr's or Tautulli's history.", run: () => setHistory(), help: "play-history", cw: 1180, noAside: true },
  { k: "backups", t: "Backups", g: "srv", d: "Daily copies of the database, and a portable full backup locked with your master key.", run: () => setBackups(), help: "backups" },
  { k: "security", t: "Security & log", g: "srv", d: "How safe the installation is, and everything that happened: sign-ins, changes, deletes and errors.", run: () => setSecurityLog(), help: "security", cw: 1000, noAside: true },
  { k: "system", t: "System", g: "srv", d: "The version and its updates, what runs in the background, and the picture caches.", run: () => setSystem(), help: "system", cw: 1100, noAside: true }
];
/* 0.9.9: a link that is about one part of a tab opens on it: #/settings/reviews/buttons. The start of the panel's title */
const SET_PARTS = { writing: "Writing", sharing: "Who sees your reviews", marks: "Ratings and watched marks", buttons: "Review buttons", assistant: "Review assistant", country: "Dates and times" };
function setToPart(part) {
  const p = Object.hasOwn(SET_PARTS, part) && $("sbox") ? setPanels().find(x => !x.hidden && setPanelTitle(x).startsWith(SET_PARTS[part])) : null;
  if (!p) { window.scrollTo(0, 0); return; }
  p.scrollIntoView({ block: "start" });
  if (p.id && $("six")) { setSpyPick = p.id; setSpyLit(); }
}
/* old addresses keep working (links in the guide, bookmarks, the account menu) */
const SET_ALIAS = { account: "look", assistant: "reviews", logs: "security", servers: "integrations" };
/* panels drawn without a heading at first (filled later) get their title from their id */
const SET_TITLES = { fdpanel: "Delete from title pages", udsc: "Discover", rbbox: "Review buttons", mediabox: "Media server", logpart: "Event log" };
let setTab = null, setObs = null;

/* 0.8.13: one tab drawn at a time: a tab still loading (Integrations asks the servers) finished after a click on another
   tab and drew itself over it. The next tab waits for it; only the last one clicked is drawn. */
let setChain = Promise.resolve(), setGen = 0;
async function viewSettings(tab) {
  const mine = ++setGen, prev = setChain, still = pageStill();
  let release;
  setChain = new Promise(r => { release = r; });
  try {
    await Promise.race([prev, new Promise(r => setTimeout(r, 8000))]);   // a tab that never ends blocks nobody
    if (mine === setGen && still()) await drawSettings(tab);
  } finally { release(); }
}
async function drawSettings(tab) {
  const admin = isAdmin();
  if (tab === "servers") integOpen = "plex";
  tab = SET_ALIAS[tab] || tab;
  const tabs = SET_TABS.filter(t => (t.g === "you" || admin || t.all) && (!t.when || t.when()))
    .map(t => t.all && !admin ? Object.assign({}, t, { g: "you", d: "Every play of yours counted in Stats." }) : t);   // 0.8.13: a tab for everybody
  if (!tabs.some(t => t.k === tab)) tab = tabs[0].k;
  const T = tabs.find(t => t.k === tab);
  setTab = T; setSpyPick = null;
  const phone = lpOn();
  const phoneTabs = g => { const mine = tabs.filter(t => t.g === g); return mine.length ? `<h4 class="lpgrp">${esc(g === "you" ? "You" : "Server")}</h4><div class="lpsecs">${mine.map(t => `<button type="button" data-k="${esc(t.k)}" class="${esc(t.k === tab ? "on" : "")}" ${esc(t.k === tab ? "aria-current=page" : "")}>${esc(t.t)}${t.k === "users" ? '<span class="cnt" data-ain hidden></span>' : ""}</button>`).join("")}</div>` : ""; };
  page.innerHTML = phone ? `<h1 class="h1">Settings</h1><div id="aiwait"></div>
    <button type="button" class="lpsec" id="lpopen" aria-haspopup="dialog">☰ <b>${esc(T.t)}</b><span class="cnt" data-ain hidden></span><small>all sections ▾</small></button>${lpPanel(`<div id="stabs2">${phoneTabs("you")}${phoneTabs("srv")}</div>`, "Settings", false)}`
    : `<h1 class="h1">Settings</h1><p class="sub">${admin ? "Your account, your reviews, and how Reviewarr connects to your apps." : "Your account and your reviews."}</p>
    <div id="aiwait"></div><div class="tabsline stabs3" id="stabs2">${tabs.map((t, i) => `${i && t.g !== tabs[i - 1].g ? '<i class="tsep" aria-hidden="true"></i><em class="tgrp">Server</em>' : ""}<span data-k="${esc(t.k)}" class="${esc(t.k === tab ? "on" : "")}">${esc(t.t)}${t.k === "users" ? '<span class="cnt" data-ain hidden></span>' : ""}</span>`).join("")}</div>`;
  page.insertAdjacentHTML("beforeend", `<div class="sethead">${phone ? "" : `<h2>${esc(T.t)}</h2>`}<p>${esc(T.d)}</p></div>
    <div class="setC ${esc(T.wide ? "wide" : "")} ${esc(T.noAside ? "noas" : T.roomy ? "roomy" : "")}" ${T.cw ? `style="--cw:${Number(T.cw)}px"` : ""}>
      ${T.wide ? "" : '<nav class="six" id="six" aria-label="Sections"></nav>'}<div class="sbody" id="sbox"></div>
      ${T.wide || T.noAside ? "" : `<aside class="sas" id="sas">${T.aside ? "" : setAboutHTML(T)}</aside>`}</div>`);
  if (admin) { setAiWaiting(STATE.ai_waiting || 0); aiWaitBar(); }   // users.js
  if (admin && tab !== "system") actPreload();   // system.js: Background activity is ready before System opens
  $("stabs2").onclick = e => { const s = e.target.closest("[data-k]"); if (s) { if (phone) lpClose(); go("settings/" + s.dataset.k); } };
  if (phone) lpPanelWire();
  lpRedraw("stabs2", () => viewSettings(T.k));
  setWatch(T);
  await T.run();
  setIndex();
  if (T.aside && $("sas")) T.aside();
}
/* About this page (0.9.0): what each part is for, in a few words; the details stay in the guide */
const SET_ABOUT = {
  reviews: [["Writing", "Small habits of the editor: a reminder when you save without a rating, and the marks of the sites where you already posted a review."],
    ["Who sees your reviews and ratings", "Only you, unless you share them with the users of this Reviewarr. For reviews you choose each time, and this is where the choice starts; for ratings one choice counts for all."],
    ["Ratings and watched marks", "A rating given here, or Mark watched on a title page, can also be written on your media server."],
    ["Review buttons", "Which sites a title page offers for posting, and the first choice for movies, shows and anime."],
    ["Review assistant", "How drafts are written: your instructions, the length and the language, and the AI that writes them. You always read and edit a draft before it is saved."]],
  media: [["Why link it", "Your own account on the server brings your watched marks, your history and your stats. Without it you see those of the server's account."],
    ["Your password", "It is never kept: the server gives Reviewarr a key of its own, and you can unlink it at any time."]],
  notifications: [["Where to send them", "The bell at the top is always there. Add Discord, Telegram, ntfy, email and others to be told when Reviewarr is closed, and press Test to try one."],
    ["What to tell you", "One line per notice and a tick for each place. With no tick, that notice is off."],
    ["Quiet hours", "Nothing is sent during these hours: it waits, and arrives when they end. The bell still fills."]],
  signin: [["Password", "Changing it signs you out everywhere else, so a lost phone or an old browser stops working at once."],
    ["Two-factor authentication", "After the password, a 6 digit code from an app on your phone. Keep the recovery codes somewhere safe: they let you in without the phone."],
    ["Where you are signed in", "Look at it now and then. If you do not recognise a device, sign it out and change your password."]],
  library: [["Automatic scan", "Finds new titles and what you watched. Once a day is enough for most libraries; single episodes make a scan longer and are needed to review episodes."],
    ["Media servers", "With more than one server, a title they share appears once. The first server gives its details."],
    ["Delete from title pages", "Off at first. It removes the files for real, and always asks before."],
    ["Scan history", "What the last scans found, and why one stopped."]],
  artwork: [["Artwork sources", "Covers are looked for in this order. A media server shows its own, changes by Kometa included; TMDB has the clean originals."],
    ["Local artwork", "Your own pictures from a folder, used first, or in their place in the order: you choose."],
    ["Artwork cache", "Copies kept here so pages open quickly. They can be removed: they come back when a page needs them."]],
  backups: [["Daily backups", "A copy of the database beside your data, made by itself. It helps after a mistake, not after a broken disk."],
    ["Full backup", "One locked file to keep somewhere else, or to move Reviewarr to another server."],
    ["Master key", "A full backup opens only with it. Keep it in your password manager, apart from the backup."]]
};
function setAboutHTML(T) {
  const l = SET_ABOUT[T.k];
  return `<div class="sasbox sasab"><h4>About this page</h4>${l ? l.map(([t, d]) => `<b>${esc(t)}</b><p>${esc(d)}</p>`).join("") : `<p>${esc(T.d)}</p>`}<a class="score" href="#/help/${esc(T.help)}">Guide →</a></div>`;
}
/* the index follows the panels: drawn again whenever a renderer adds, replaces or fills one */
function setWatch(T) {
  if (setObs) setObs.disconnect();
  let queued = false;
  setObs = new MutationObserver(() => { if (queued) return; queued = true; requestAnimationFrame(() => { queued = false; if ($("sbox")) setIndex(); }); });
  setObs.observe($("sbox"), { childList: true, subtree: true });
}
function setPanels() {
  const box = $("sbox"); if (!box) return [];
  return [...box.querySelectorAll(".panel")].filter(p => !p.parentElement.closest(".panel"));
}
function setPanelTitle(p) {
  const h = p.querySelector("h3");
  return ((h && h.textContent) || SET_TITLES[p.id] || "").replace(/\s*\bi\s*$/, "").trim();
}
function setIndex() {
  const T = setTab, nav = $("six"); if (!T || !$("sbox")) return;
  const items = [];
  setPanels().forEach((p, i) => {
    const title = setPanelTitle(p);
    if (T.keep) {   // Library and Artwork share one renderer: each tab shows its own panels
      const mine = T.keep.some(k => title.startsWith(k));
      if (p.hidden !== !mine) p.hidden = !mine;
      if (!mine) return;
    }
    if (!p.id) p.id = "sp-" + i;
    if (title) { items.push([p.id, title]); return; }
    p.querySelectorAll("h4").forEach((h, j) => { if (!h.closest(".panel .panel")) { if (!h.id) h.id = p.id + "-" + j; items.push([h.id, h.textContent.trim()]); } });
  });
  if (!nav) return;
  const html = items.map(([id, t]) => `<a href="#" data-sec="${esc(id)}">${esc(t)}</a>`).join("");
  if (nav.dataset.h === html) return;
  nav.dataset.h = html; nav.innerHTML = `<small>${esc(T.t)}</small>${html}`;
  nav.onclick = e => {
    const a = e.target.closest("[data-sec]"); if (!a) return;
    e.preventDefault();
    const el = $(a.dataset.sec); if (!el) return;
    setSpyPick = a.dataset.sec; setSpyLit();
    el.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  setSpy();
  setAsidePlace();
}
/* the section on screen is lit in the index. The last sections often cannot scroll up to the top: at the bottom of the
   page the last one is lit, unless a link was just clicked (then that one, until the next wheel / key / touch). */
let setSpyPick = null;
function setSpyLit() {
  const nav = $("six");
  if (!nav) { window.removeEventListener("scroll", setSpyLit); return; }
  const links = [...nav.querySelectorAll("[data-sec]")].filter(a => { const el = $(a.dataset.sec); return el && el.offsetParent; });
  let on = links[0];
  links.forEach(a => { if ($(a.dataset.sec).rvRect().top < zH() * 0.3) on = a; });
  const se = document.scrollingElement, bottom = se.scrollHeight - se.scrollTop - se.clientHeight < 4;
  if (setSpyPick && links.some(a => a.dataset.sec === setSpyPick)) on = links.find(a => a.dataset.sec === setSpyPick);
  else if (se.scrollTop < 4) on = links[0];   // 0.9.9: at the top it is the first one, also on a tall screen where the whole page fits
  else if (bottom && links.length) on = links[links.length - 1];
  nav.querySelectorAll("[data-sec]").forEach(a => a.classList.toggle("on", a === on));
}
/* the right column (0.8.12): About this page sits at the top and scrolls away with the page; a box that
   belongs to one section (data-for="Review assistant") starts beside that section's panel and scrolls with it too */
function setAsidePlace() {
  const sas = $("sas"); if (!sas || getComputedStyle(sas).display === "none") return;
  sas.querySelectorAll("[data-for]").forEach(b => {
    const p = setPanels().find(x => setPanelTitle(x) === b.dataset.for); if (!p) return;
    b.hidden = false; b.style.marginTop = "0px";
    b.style.marginTop = Math.max(0, p.rvRect().top - b.rvRect().top) + "px";
  });
}
window.addEventListener("resize", () => { if ($("sas")) setAsidePlace(); });
const setSpyFree = () => { setSpyPick = null; };
["wheel", "keydown", "touchstart"].forEach(ev => window.addEventListener(ev, setSpyFree, { passive: true }));
function setSpy() {
  window.removeEventListener("scroll", setSpyLit);
  window.addEventListener("scroll", setSpyLit, { passive: true });
  setSpyLit();
}
/* one settings row: the label (and its short help) on the left, the control centred in the free space on the right.
   0.8.12: help may be [short, full]: one short line under the label, the full text in the ⓘ beside it (hover or focus). */
function srow(label, help, control, cls) {
  const [short, full] = Array.isArray(help) ? help : [help, ""];
  const tip = full ? `<span class="info" tabindex="0" data-tip="${esc(String(full).replace(/<[^>]*>/g, ""))}">i</span>` : "";
  return `<div class="srw ${esc(cls || "")}"><div class="srl">${label ? `<b>${esc(label)}</b>` : ""}${tip}${short ? `<small>${short}</small>` : ""}</div><div class="src">${control}</div></div>`;
}
/* Security & log: the checklist, sessions, connection and master key, then the event log as its last section */
async function setSecurityLog() {
  await setSecurity();
  if (!$("sbox") || $("logpart")) return;
  $("sbox").insertAdjacentHTML("beforeend", '<div class="panel" id="logpart"><h3>Event log</h3><div class="lartfirst" style="margin-bottom:10px"><label class="tog"><input type="checkbox" id="lg-verbose"><i></i></label><div><b>Detailed log</b><div class="small muted">Also writes down every request to another app or service that fails or is refused (Silo, Plex, Jellyfin, TMDB...), with its answer. For when something does not work; turn it off afterwards, the log fills faster.</div></div></div><div id="evlog"></div></div>');
  const j = await api("/api/logs?limit=1");   // whether the detailed log is on
  if ($("lg-verbose")) {
    $("lg-verbose").checked = !!j.verbose; $("lg-verbose").disabled = j.verbose === undefined;   // 0.9.9: could not be read: not shown as off and ready
    $("lg-verbose").onchange = async e => { const r = await api("/api/logs/verbose", { on: e.target.checked }); toast(r.ok ? (r.verbose ? "Detailed log on" : "Detailed log off") : r.msg, !r.ok); if (!r.ok) e.target.checked = !e.target.checked; };
  }
  await setLogs();
}
