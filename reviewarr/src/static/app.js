"use strict";
/* ======================================================================
   Reviewarr web UI (no framework, no inline scripts: strict CSP)
   ====================================================================== */
const $ = id => document.getElementById(id);
/* 0.8.11: on very wide windows app.css zooms the whole page (html{zoom}). The browser then gives
   element rects, the window size and mouse positions in screen pixels, while left / top / width written in CSS are
   zoomed again: every place that turns one into the other uses these (rvRect, zW, zH, ZF), in page pixels. */
const ZF = () => parseFloat(getComputedStyle(document.documentElement).zoom) || 1;
const zW = () => window.innerWidth / ZF(), zH = () => window.innerHeight / ZF();
Element.prototype.rvRect = function () {
  const r = this.getBoundingClientRect(), z = ZF(); if (z === 1) return r;
  return { left: r.left / z, top: r.top / z, right: r.right / z, bottom: r.bottom / z, width: r.width / z, height: r.height / z, x: r.x / z, y: r.y / z };
};
if ("scrollRestoration" in history) history.scrollRestoration = "manual";   // the app decides where each page starts
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtN = v => (v == null ? "" : String(Math.round(v * 10) / 10));
const fmtDate = s => s ? new Date(s).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }) : "";
/* "Dec 31, 2026, 8:27 PM", the date as everywhere; the seconds only in the event log */
const fmtWhen = (s, secs) => s ? fmtDate(s) + ", " + new Date(s).toLocaleTimeString(undefined, Object.assign({ hour: "numeric", minute: "2-digit" }, secs ? { second: "2-digit" } : {})) : "never";
const LEVEL = { movie: "Movie", show: "Show", season: "Season", episode: "Episode" };
const plural = (n, one, many) => n + " " + (n === 1 ? one : (many || one + "s"));
const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
const isoDay = d => d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
const parseDay = s => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); };

let CSRF = "", ME = { user: null, role: null, required: false, mfa: false }, STATE = {}, VERSION = "";
const APP_JS = "0.9.9";   // must match reviewarr/__init__.py VERSION (and the ?v= in index.html)
const isAdmin = () => ME.role === "admin";
/* links built from server data: only http(s), app pages (#/...) and app paths (/...); anything else (javascript:, data:) becomes "#" */
// http(s), an in-page hash or a path of this site; never "//host", "/\host" or control characters (tab, new line),
// which browsers turn into another site (audit 0.7.0)
const safeHref = u => { const s = String(u || ""); return /^(https?:\/\/|#|\/(?![\/\\]))/i.test(s) && !/[\x00-\x1f\\]/.test(s) ? u : "#"; };

/* ---------------- personal preferences (per account, per device type) ---------------- */
const DEVICE = window.matchMedia("(max-width: 820px)").matches ? "mobile" : "desktop";
/* ACCENTS, ACCENT, LOOK and useLook: theme.js (0.8.12), loaded in <head> */
let UI = {}, HAS_AVATAR = false, REGIONS = { cinema: "", digital: "" };
const COUNTRIES = [["", "Original release (international)"], ["IT", "Italy"], ["US", "United States"], ["GB", "United Kingdom"], ["DE", "Germany"], ["FR", "France"], ["ES", "Spain"],
  ["CH", "Switzerland"], ["AT", "Austria"], ["NL", "Netherlands"], ["BE", "Belgium"], ["PT", "Portugal"], ["IE", "Ireland"], ["SE", "Sweden"], ["NO", "Norway"], ["DK", "Denmark"],
  ["FI", "Finland"], ["PL", "Poland"], ["CZ", "Czechia"], ["GR", "Greece"], ["CA", "Canada"], ["MX", "Mexico"], ["BR", "Brazil"], ["AR", "Argentina"], ["AU", "Australia"],
  ["NZ", "New Zealand"], ["JP", "Japan"], ["KR", "South Korea"], ["IN", "India"], ["ZA", "South Africa"]];
const regionOptions = cur => COUNTRIES.map(([c, n]) => `<option value="${c}" ${c === (cur || "") ? "selected" : ""}>${esc(n)}</option>`).join("");
async function loadPrefs() {
  const p = await api("/api/me/prefs?device=" + DEVICE);
  if (p.login) return;
  if (!UNSENT.has("prefs")) UI = p.ui || {};
  HAS_AVATAR = !!p.avatar; useLook(p.look, p.accent); REGIONS = p.regions || REGIONS;
  FORMATS = Object.assign({ time: "auto", date: "auto" }, p.formats || {});   // datefmt.js
  AUD_SRC = Object.assign({ movie: "auto", show: "auto", anime: "auto" }, p.aud_src && typeof p.aud_src === "object" ? p.aud_src : {}); FILTERS = Array.isArray(p.filters) ? p.filters : [];   // filters.js
}
let prefsFresh = false;
async function sendPrefs(keep) {   // not taken: sent again by itself (unsaved.js)
  prefsFresh = false;
  await dropUnsent("prefs");
  const data = { device: DEVICE, ui: UI }, r = await api("/api/me/prefs", data, { keep: keep === true });
  if (r.ok || r.login) return;
  keepUnsent("prefs", { path: "/api/me/prefs", data, what: "your last choice of view", quiet: true, refused: r.away ? "" : r.msg || "refused" });
  toast(r.away ? "Your choice is not saved yet: Reviewarr tries again by itself" : "Your choice was not saved: " + (r.msg || "refused"), true);
}
const sendPrefsSoon = debounce(() => { if (prefsFresh) sendPrefs(); }, 800), savePrefs = () => { prefsFresh = true; sendPrefsSoon(); };
function pref(key, def) { return UI[key] !== undefined ? UI[key] : def; }
function setPref(key, val) { UI[key] = val; savePrefs(); }
/* 0.8.5: the ✓ of a watched title on its poster, unless the user turned it off (Preferences › Posters) */
function watchedMark(watched) { return watched && pref("watchedCheck", true) ? '<span class="rv" title="Watched">✓</span>' : ""; }

/* ---------------- API ---------------- */
async function api(path, body, opts = {}) {
  const o = { headers: {}, credentials: "same-origin" };
  if (body !== undefined) {
    o.method = opts.method || "POST";
    if (body instanceof FormData) o.body = body;
    else { o.headers["Content-Type"] = "application/json"; o.body = JSON.stringify(body); }
    o.headers["X-CSRF-Token"] = CSRF;
    if (opts.keep && typeof o.body === "string" && o.body.length < 20000) o.keepalive = true;   // finished also when the tab is closed
  }
  let r;
  try { r = await fetch(path, o); } catch (e) { return { ok: false, away: true, msg: "Cannot reach Reviewarr. Check your connection." }; }
  if (opts.raw) return r;
  let j = {};
  try { j = await r.json(); } catch (e) { /* not JSON */ }
  if (r.status === 429 && r.headers.get("Retry-After") && (opts.again || 0) < 12) {   // every place for other sites is taken: asked again by itself in a moment
    await new Promise(go => setTimeout(go, 400 + 200 * (opts.again || 0)));
    return api(path, body, Object.assign({}, opts, { again: (opts.again || 0) + 1 }));
  }
  if (!r.ok && j.ok === undefined) j.ok = false;
  if (r.status >= 500 || r.status === 429) j.away = true;   // worth asking again later (unsaved.js)
  if (r.ok && typeof j.csrf === "string") CSRF = j.csrf;   // a new session id after a change of password or 2FA
  if (r.status === 401 && j.login) {   // sent with the session from before such a change: this browser has a new one
    if (!opts.retried && tabUser) { await refreshAuth(); if (ME.user) return api(path, body, Object.assign({}, opts, { retried: true })); }
    showLogin(j.msg);
  }
  if (r.status === 401 && j.setup) showSetup();
  if (r.status === 403 && j.must_change) showMustChange();
  if (r.status === 403 && j.csrf && !opts.retried) { await refreshAuth(); return api(path, body, Object.assign({}, opts, { retried: true })); }
  return j;
}

function toast(text, err) {
  const t = $("toast"); t.textContent = text; t.hidden = false; t.classList.toggle("err", !!err);
  clearTimeout(toast.t); toast.t = setTimeout(() => { t.hidden = true; }, err ? 6000 : 3000);
}

async function copy(text, what) {
  const done = () => toast((what || "Text") + " copied");
  try {
    if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); return done(); }
  } catch (e) { /* fall back */ }
  const t = document.createElement("textarea"); t.value = text; t.style.position = "fixed"; t.style.opacity = "0";
  document.body.appendChild(t); t.select();
  let ok = false;
  try { ok = document.execCommand("copy"); } catch (e) { /* said below */ }
  if (ok) done(); else toast("Copy failed, select the text manually", true);
  document.body.removeChild(t);
}

async function download(path, body, fallbackName) {
  const r = await api(path, body, { raw: true });
  if (!r.ok) { let j = {}; try { j = await r.json(); } catch (e) { /* */ } toast(j.msg || "Download failed", true); return false; }
  const blob = await r.blob();
  const name = ((r.headers.get("Content-Disposition") || "").match(/filename=([^;]+)/) || [])[1] || fallbackName;
  const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name.replace(/"/g, "");
  document.body.appendChild(a); a.click(); setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
  return true;
}

/* ---------------- posters, cards, rows ---------------- */
function hue(s) { let h = 7; for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) >>> 0; return h; }
function grad(t, deg) { const h = hue(t), a = h % 360, b = (a + 40 + h % 80) % 360; return `background:linear-gradient(${deg || 155}deg,hsl(${a} 45% 32%),hsl(${b} 55% 13%))`; }
function poster(url, title, extra = "") {
  return `<div class="poster"><div class="ph" style="${grad(title)}"><span>${esc(title)}</span></div>${url ? `<img loading="lazy" src="${esc(url)}" alt="">` : ""}${extra}</div>`;
}
document.addEventListener("error", e => { if (e.target && e.target.tagName === "IMG") e.target.classList.add("bad"); }, true);
/* an empty page that says where to go: links are [address, label] of the app itself */
function emptyGo(text, ...links) {
  return `<div class="empty">${esc(text)}<div class="emgo">${links.map(([href, label], i) => `<a class="btn${i ? "" : " btn-p"}" href="${esc(href)}">${esc(label)}</a>`).join("")}</div></div>`;
}
const titleHref = it => it.key ? "#/title/" + encodeURIComponent(it.key) : "#/ref/" + encodeURIComponent(it.ref);

function statusText(it) {
  if (it.level === "show" || it.level === "season") {
    const t = it.eps_total, s = it.eps_seen || 0;
    if (t && s >= t) return "Watched";
    if (!s) return "Unwatched";
    return s + "/" + t + " episodes";
  }
  return it.watched ? "Watched" : "Unwatched";
}
function progressPct(it) {
  if ((it.level === "show" || it.level === "season") && it.eps_total && it.eps_seen && it.eps_seen < it.eps_total) return Math.round(100 * it.eps_seen / it.eps_total);
  return null;
}
const RSRC = { me: "Your rating", imdb: "IMDb audience", mal: "MyAnimeList score", tmdb: "TMDB audience", tvdb: "TVDB rating", rt: "Rotten Tomatoes audience",
  meta: "Metascore (critics)", mdb: "MDBList score", popcorn: "Rotten Tomatoes Popcornmeter", lb: "Letterboxd", trakt: "Trakt", al: "AniList" };
const RSRC_SHORT = { me: "yours", imdb: "IMDb", mal: "MyAnimeList", tmdb: "TMDB", tvdb: "TVDB", rt: "Rotten Tomatoes",
  meta: "Metascore", mdb: "MDBList", popcorn: "Popcornmeter", lb: "Letterboxd", trakt: "Trakt", al: "AniList" };   // 0.8.3: the MDBList sources
function card(it, meta, opt = {}) {
  const p = progressPct(it), bar = p != null && pref("posterProgress", false);   // 0.9.6: the bar and the user's ratings only when they want them (Profile & look)
  // opt.rate: {src, txt} shown small in the bottom right corner, coloured by its source (sorting by rating)
  const rate = opt.rate ? (opt.rate.txt ? `<span class="rb3 ${esc(opt.rate.src)} ${esc(opt.rate.src === "me" ? mrc(opt.rate.txt) : "")}" title="${esc(RSRC[opt.rate.src] || "")}">${esc(opt.rate.txt)}</span>` : "")
    : it.my_rating != null && !opt.noRating && pref("posterRating", false) ? `<span class="rb3 me ${esc(mrc(it.my_rating))}" title="Your rating">${esc(fmtN(it.my_rating))}</span>` : "";
  // 0.8.4: ✓ = watched (To review lists the ones to review)
  const extra = watchedMark(it.status === "watched") + rate + (bar ? `<div class="pbar"><i style="width:${p}%"></i></div>` : "");
  // opt.aud: {src, txt} the audience rating at the right end of the year's line (library.js, 0.9.5)
  const aud = opt.aud && opt.aud.txt ? `<span class="mr arate" title="${esc(RSRC[opt.aud.src] || "")}"><i class="${esc(opt.aud.src)}"></i>${esc(opt.aud.txt)}</span>` : "";
  return `<a class="card" href="${titleHref(it)}">${poster(it.poster, it.title || it.label, extra)}<div class="t" title="${esc(it.label)}">${esc(it.title || it.label)}</div><div class="m${opt.metaRight || aud ? " split" : ""}"><span>${esc(meta != null ? meta : (it.year || "") + (p != null ? " · " + p + "%" : ""))}</span>${opt.metaRight ? `<span class="mr">${esc(opt.metaRight)}</span>` : ""}${aud}</div></a>`;   // 0.8.2: metaRight, e.g. the ✎ of quick notes
}
let rowSeq = 0;
function rowHTML(inner, cls = "") {
  const id = "row" + (++rowSeq);
  return `<div class="rowwrap ${cls}"><button class="arr l" data-row="${id}" data-d="-1" aria-label="Previous">‹</button><div class="${esc(cls.includes("cw") ? "cast" : cls.includes("strip") ? "pstrip" : "hrow")}" id="${id}">${inner}</div><button class="arr r" data-row="${id}" data-d="1" aria-label="Next">›</button></div>`;
}
function syncArrows(root) {
  (root || document).querySelectorAll(".rowwrap").forEach(w => {
    const r = w.querySelector(".hrow,.pstrip,.cast"); if (!r) return;
    const upd = () => { w.querySelector(".arr.l").disabled = r.scrollLeft < 4; w.querySelector(".arr.r").disabled = r.scrollLeft + r.clientWidth >= r.scrollWidth - 4; };
    r.onscroll = debounce(upd, 60); upd();
  });
}
/* gentle horizontal scroll (the browser's own "smooth" is too abrupt for long rows) */
function smoothScroll(el, dx, ms = 650) {
  const from = el.scrollLeft, to = Math.max(0, Math.min(el.scrollWidth - el.clientWidth, from + dx)), t0 = performance.now();
  if (el._anim) cancelAnimationFrame(el._anim);
  const ease = t => (t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
  const step = now => {
    const t = Math.min(1, (now - t0) / ms);
    el.scrollLeft = from + (to - from) * ease(t);
    if (t < 1) el._anim = requestAnimationFrame(step); else el._anim = null;
  };
  el._anim = requestAnimationFrame(step);
}
document.addEventListener("click", e => {
  const a = e.target.closest(".rowwrap .arr"); if (!a) return;
  const r = $(a.dataset.row), w = a.closest(".rowwrap"), first = r.firstElementChild;
  const cardW = first ? first.rvRect().width + parseFloat(getComputedStyle(r).columnGap || 14) : r.clientWidth * .8;
  const whole = Math.max(1, Math.floor(r.clientWidth / cardW));   // covers fully on screen
  // Home › To review and New (0.7.2): three covers at a time like Spotlight, never more than the screen shows
  const three = w.classList.contains("nwrow") || w.classList.contains("one");
  // Continue writing (0.9.7): every note on the screen changes; at the end only as many as are left
  const n = w.classList.contains("sh-row") ? Math.max(1, Math.floor((r.clientWidth + 13) / cardW)) : w.classList.contains("notes") ? Math.max(1, Math.floor((r.clientWidth + 16) / cardW)) : w.classList.contains("nwrow") ? 3 : three ? Math.min(3, whole) : w.classList.contains("strip") ? 2 : Math.max(1, Math.floor(r.clientWidth * .8 / cardW));
  let dx = Number(a.dataset.d) * n * cardW;
  if (w.classList.contains("one") || w.classList.contains("sh-row")) dx = Math.round((r.scrollLeft + dx) / cardW) * cardW - r.scrollLeft;   // land on a cover's edge (none cut in half after the end of the row)
  smoothScroll(r, dx, three ? 1100 : n > 1 ? 950 : 700);   // Spotlight and Home: three covers at a time, slowly
});
window.addEventListener("resize", debounce(() => syncArrows(), 200));

/* view switcher (posters / list / banners), remembered per account and device */
function listRow(it, sub, right = {}) {
  return `<a class="row2" href="${titleHref(it)}">${poster(it.poster, it.title || it.label)}<div class="tx"><b>${esc(it.label)}</b><small>${esc(sub)}</small></div>
    <span class="hide-m muted small${right.note ? " stn" : ""}">${right.note ? `<span class="qnlm">${esc(right.note)}</span>` : ""}<span>${esc(right.status != null ? right.status : statusText(it))}</span></span>
    <span class="hide-m">${it.reviewed ? '<span class="pill ok">✓ reviewed</span>' : right.noPill ? "" : '<span class="pill">not reviewed</span>'}</span>
    <span class="score sc ${esc(right.score == null ? mrc(it.my_rating) : right.src === "me" ? mrc(right.score) : "")}">${right.score != null ? fmtN(right.score) : (it.my_rating != null ? fmtN(it.my_rating) : "")}</span></a>`;
}
function bannerCard(it, meta, text, buttons) {
  // a title added by hand is on no server: its picture comes with it ("" = it has none)
  const bd = it.backdrop != null ? it.backdrop : it.key ? "/api/img/" + encodeURIComponent(it.key) + "/backdrop" : "";
  return `<div class="bn"><div class="bg" style="${grad((it.title || it.label) + " bd", 110)}">${bd ? `<img loading="lazy" src="${esc(bd)}" alt="">` : ""}</div>
    <div class="in">${poster(it.poster, it.title || it.label, watchedMark(it.status === "watched"))}<div style="flex:1;min-width:0">
      <div class="small muted">${esc(meta)}</div><h4>${esc(it.label)}</h4>${text ? `<p>${esc(text)}</p>` : '<p></p>'}
      <div class="row">${buttons}</div></div></div></div>`;
}

/* ---------------- auth ---------------- */
let tabUser = "";   // who this tab was opened for
/* 0.9.8: the other tabs of this browser hear at once that somebody signed in or out here (nothing but "look again" is said) */
const tabs = window.BroadcastChannel ? new BroadcastChannel("reviewarr") : null;
if (tabs) tabs.onmessage = async () => {
  const had = ME && ME.user;
  await refreshAuth();
  if (ME.user && !$("login").hidden) { forgetWords(); location.reload(); }   // the sign-in box of this tab is of no use any more
  else if (had && !ME.user) poll();   // signed out: it opens the sign-in box
};
const tellTabs = () => { if (tabs) tabs.postMessage("who"); };
/* what is kept on this device and says what somebody writes or opens: gone at sign-out, and when a session ends by itself */
function forgetDevice() { forgetSeen(); impForget(); recentForget(); }
function forgetSeen() {
  try { Object.keys(localStorage).filter(k => k.startsWith("tldot:")).forEach(k => localStorage.removeItem(k)); } catch (e) { /* private window */ }
}
/* an answer that arrives when another page (or nobody) is there is not drawn: const still = pageStill(); await ...; if (!still()) return */
let pageNo = 0;
const pageStill = () => { const n = pageNo; return () => n === pageNo && !!ME.user; };
/* the first reading of a page: when another one was opened meanwhile (or nobody is signed in) it never goes on */
const pageGone = () => new Promise(() => {});
async function pageApi(url) { const still = pageStill(), j = await api(url); return still() ? j : pageGone(); }
/* signed out, here or by itself: the page starts again, so no window, answer or text of the one before stays in memory */
function startAgain(msg) {
  forgetDevice(); forgetWords();
  try { sessionStorage.clear(); if (msg && msg !== "Login required") sessionStorage.setItem("rv.said", msg); } catch (e) { /* storage off */ }
  document.body.classList.add("boot"); page.innerHTML = "";
  location.reload();
}
async function refreshAuth() {
  const a = await api("/api/auth/status");
  CSRF = a.csrf || CSRF; VERSION = a.version || VERSION;
  ME = { user: a.user, role: a.role, required: true, mfa: !!a.mfa, onboard: !!a.onboard, setup: !!a.setup, must_change: !!a.must_change, code_only: !!a.code_only, code_name: !!a.code_name };
  if (ME.user && tabUser && ME.user !== tabUser) { forgetWords(); try { sessionStorage.clear(); } catch (e) { /* storage off */ } location.reload(); await new Promise(() => {}); }   // somebody else signed in: nothing the pages of the one before kept in memory stays
  tabUser = ME.user || tabUser;
  if (ME.user) document.body.classList.remove("boot");   // index.html: the empty app is not shown before the sign-in box
  $("meName").textContent = ME.user || "Signed out";
  $("meRole").textContent = ME.user ? (isAdmin() ? "Admin" : "User") : "";
  setAvatar();
  $("logout").hidden = $("logoutM").hidden = !ME.user;
  document.querySelectorAll("[data-admin]").forEach(el => { el.hidden = !isAdmin(); });
  // the develop channel says so; the commit it was built from is in Settings › System, so the line stays one line
  $("ver").textContent = !VERSION ? "" : "Reviewarr v" + VERSION + (a.channel === "develop" ? " · develop" : "");   // the stable channel: the version alone
  $("ver").classList.toggle("dev", a.channel === "develop");
  // the server was updated but this tab still runs the old page: say so (Ctrl+F5 loads the new one)
  // the page is newer than the server: the new image was built but the container still runs the old one (Apply, not Restart)
  const vnum = v => String(v).split(".").map(n => n.padStart(4, "0")).join(".");
  if (VERSION && VERSION !== APP_JS && !$("verwarn")) document.body.insertAdjacentHTML("beforeend", vnum(APP_JS) > vnum(VERSION)
    ? `<div id="verwarn" class="verwarn">This page is version ${esc(APP_JS)} but the server still runs ${esc(VERSION)}: in Unraid open Docker › reviewarr › <b>Edit</b> › <b>Apply</b> (a restart keeps the old version), then reload.</div>`
    : `<div id="verwarn" class="verwarn">Reviewarr was updated to ${esc(VERSION)}: <a href="#" id="verreload">reload the page</a> to use it.</div>`);
  if ($("verreload")) $("verreload").onclick = e => { e.preventDefault(); location.reload(); };
  return a;
}
function setAvatar() {
  const a = $("ava");
  if (ME.user && HAS_AVATAR) a.innerHTML = `<img src="/api/avatar/${encodeURIComponent(ME.user)}?v=${Date.now() % 1e7}" alt="">`;
  else a.textContent = (ME.user || "?").slice(0, 1);
}
// the sign-in box, the first admin and the temporary password: signin.js
async function logout() { const out = await api("/api/auth/logout", {}).catch(() => null); if (!out || (!out.ok && !out.login)) { toast("Not signed out: the server did not answer. Try again.", true); return; } tellTabs(); startAgain(); }
$("logout").onclick = logout; $("logoutM").onclick = logout;
/* the account menu: click on your name or photo */
function closeMeMenu() { $("memenu").hidden = true; }
$("meBox").addEventListener("click", e => { if (e.target.closest("#logout")) return; $("logoutMenu").hidden = !ME.user; $("memenu").hidden = !$("memenu").hidden; });
$("meBox").addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("meBox").click(); } });
$("memenu").addEventListener("click", e => { if (e.target.closest("#logoutMenu")) logout(); closeMeMenu(); });
document.addEventListener("click", e => { if (!e.target.closest("#meBox,#memenu")) closeMeMenu(); });

/* ---------------- scan status ---------------- */
let pollTimer = null, lastScanAt = null, wasRunning = false;
async function poll() {
  clearTimeout(pollTimer);
  const s = await api("/api/state");
  if (s.login) return;
  if (s.user && tabUser && s.user !== tabUser) { await refreshAuth(); return; }   // somebody else signed in from another tab: this one starts afresh
  STATE = s;
  setBgDot(s.bg || "");   // 0.6.9: Background activity, admins only (system.js)
  setAiWaiting(s.ai_waiting || 0);   // 0.7.4: home AI servers waiting for an admin (users.js)
  setReqWaiting(s.req_waiting || 0);   // 0.8.7: requests waiting for an answer (requests.js)
  const sc = s.scan || {}, running = sc.status === "running";
  const dotCls = running ? "run" : sc.status === "error" ? "err" : s.scanned_at ? { old: "old", off: "" }[s.scan_age] ?? "ok" : "";
  ["sdot", "sdotM"].forEach(id => { $(id).className = "sdot " + dotCls; });
  let txt;
  const art = s.art || {}, artRun = art.status === "running";
  if (running) txt = (sc.msg || "Scanning") + (sc.total ? " " + Math.min(100, Math.round(100 * sc.done / sc.total)) + "%" : "");
  else if (artRun && art.stopping) txt = "Stopping the artwork refresh · the downloads under way end first";
  else if (artRun) txt = "Updating artwork from " + ({ tmdb: "TMDB", jellyfin: "Jellyfin", emby: "Emby", silo: "Silo" }[art.source] || "Plex") + " · " + (art.total ? Math.round(100 * art.done / art.total) : 0) + "% (the app stays usable)";
  else if (art.status === "stopped") txt = "Artwork refresh stopped at " + (art.total ? Math.round(100 * art.done / art.total) : 0) + "%";
  else if (sc.status === "error") txt = "Scan failed: " + sc.msg;
  else if (!s.plex) txt = "No media server connected";
  else txt = s.scanned_at ? "Library synced " + ago(s.scanned_at) : "Not scanned yet";
  $("stxt").textContent = txt; $("stxt").title = !running && sc.status !== "error" && { old: "The last scan is older than it should be", off: "No scan for a long time: check the schedule in Settings › Library" }[s.scan_age] || sc.msg || "";
  $("progbar").style.width = running && sc.total ? Math.round(100 * sc.done / sc.total) + "%" : "0";
  $("scanBtn").disabled = $("scanBtnM").disabled = running || !s.plex;
  if (!running && (wasRunning || (lastScanAt && s.scanned_at && s.scanned_at !== lastScanAt))) maArrived();   // manual.js: the open page of a title whose file has just arrived
  if (wasRunning && !running) { if (sc.status === "done") toast(sc.msg); wasRunning = false; route(true); refreshScanHistory(); }
  else if (lastScanAt && s.scanned_at && s.scanned_at !== lastScanAt && !running) route(true);
  if (running) wasRunning = true;
  lastScanAt = s.scanned_at || lastScanAt;
  if (artRun) { ["sdot", "sdotM"].forEach(id => { $(id).className = "sdot run"; }); $("progbar").style.width = (art.total ? Math.round(100 * art.done / art.total) : 0) + "%"; }
  if (poll.art && !artRun && art.status === "done") toast("Artwork updated");
  if (poll.art && !artRun) artWanted = true;   // the last covers of a refresh
  poll.art = artRun;
  artButtons();   // Settings › Library & scans: Stop only while a refresh runs (libsettings.js)
  pollTimer = setTimeout(poll, running || artRun ? 1500 : 30000);
}
/* artwork downloaded in the background replaces the stand-in on screen, no reload needed */
// 0.9.9: asked every 4 seconds only while covers are on their way (one was just asked for, or the server says so), else once a minute
let artSince = 0, artWanted = true, artAsked = 0;
["load", "error"].forEach(ev => addEventListener(ev, e => { if (e.target instanceof HTMLImageElement && (e.target.getAttribute("src") || "").startsWith("/api/img/")) artWanted = true; }, true));
async function refreshArt() {
  if (document.hidden || !ME || !ME.user || (!artWanted && !poll.art && Date.now() - artAsked < 60000)) return;
  artWanted = false; artAsked = Date.now();
  const r = await api("/api/art/recent?since=" + artSince);
  if (!r || r.now === undefined) { artWanted = true; return; }
  if (r.busy || !artSince) artWanted = true;
  const first = !artSince;
  artSince = r.now;
  if (first) return;
  (r.items || []).forEach(({ key, kind }) => {
    document.querySelectorAll(`img[src*="/api/img/${CSS.escape(key)}/${kind}"]`).forEach(img => {
      const base = img.getAttribute("src").replace(/&r=\d+$/, "");
      const fresh = new Image();
      // a picture already on screen is replaced at once (no fade: the coloured stand-in must not flash through);
      // only a missing one fades in
      fresh.onload = () => { const shown = img.complete && img.naturalWidth > 0 && !img.classList.contains("bad");
        if (!shown) img.classList.add("swap"); img.src = fresh.src; img.classList.remove("bad"); if (!shown) setTimeout(() => img.classList.remove("swap"), 900); };
      fresh.src = base + "&r=" + Date.now();
    });
  });
}
setInterval(refreshArt, 4000);
function ago(s) {
  const m = Math.round((Date.now() - new Date(s)) / 60000);
  if (m < 1) return "just now"; if (m < 60) return m + " min ago";
  const h = Math.round(m / 60); if (h < 24) return h + " h ago";
  return Math.round(h / 24) + " days ago";
}
async function startScan() {
  const r = await api("/api/scan", {});
  if (r.ok === false) { toast(r.msg || "Could not start the scan", true); return; }
  toast("Scan started"); wasRunning = true; poll();
}
$("scanBtn").onclick = startScan; $("scanBtnM").onclick = startScan;

/* ---------------- router ---------------- */
const page = $("page");
let current = "", leaveHook = null;
function setNav(key) {
  document.querySelectorAll("#nav a").forEach(a => a.classList.toggle("on", a.dataset.r === key));
  const b = key.startsWith("library") ? "library" : key;
  document.querySelectorAll("#bnav a").forEach(a => a.classList.toggle("on", a.dataset.r === b));
  $("heart").classList.toggle("on", key === "support");
}
/* 0.8.9: a title opened from another page leads back to it (the link above the title), anywhere in the
   app: My reviews, the Media hub, the Calendar, Spotlight, a person... Discover keeps its own crumb (dscCrumb). */
const FROM_CRUMB = { home: "Home", reviews: "My reviews", queue: "To review", diary: "Diary", calendar: "Calendar", theaters: "Soon in theaters", news: "Spotlight",
  stats: "Stats", following: "Following", settings: "Settings", help: "Help" };
function crumbFrom(prev) {
  const p = String(prev || "").split("/");
  if (p[0] === "discover" && p[1] === "requests") return { label: "Media hub", back: "#/discover/requests" + (RC_SUBS.includes(p[2]) ? "/" + p[2] : "") };
  if (p[0] === "person" && p[1]) return { label: p[1], back: "#/person/" + encodeURIComponent(p[1]) };
  if (p[0] === "diary" && /^\d{4}-\d{2}(-\d{2})?$/.test(p[1])) return { label: "Diary", back: "#/diary/" + p[1] };   // 0.9.0: the page it was opened from
  return FROM_CRUMB[p[0]] ? { label: FROM_CRUMB[p[0]], back: "#/" + p[0] } : null;
}
/* 0.8.17: the way back says so: "← Go back to My reviews" */
function crumbHead(j, section, crumbs) {
  const h = crumbHead0(j, section, crumbs);
  if (!h) return "";
  // the whole "← Go back to My reviews" is one link (no aiming at the single word)
  // built by slicing, not .replace() with a "$1" pattern on page HTML (the link's own ">" ends the opening tag:
  // the href is esc()'d, so it holds no ">")
  if (!h.startsWith('<a href="')) return '<span class="gbk">← Go back to</span> ' + h;
  const end = h.indexOf(">") + 1;
  return '<a class="gbk" ' + h.slice(3, end) + "← Go back to " + h.slice(end);
}
function crumbHead0(j, section, crumbs) {
  const tail = crumbs ? " › " : "";
  const pageFrom = trailFrom(j);
  if (pageFrom) return '<a href="' + esc(safeHref(pageFrom.back)) + '">' + esc(pageFrom.label) + "</a>" + tail;
  const d = dscCrumb(j);
  if (j.external) return (d || '<a href="#/theaters">Soon in theaters</a>') + tail;
  if (d) return d + tail;
  if (j.in_library) return '<a href="#/library/' + esc(j.anime ? "anime" : section) + '">' + esc(j.anime ? "Anime" : section === "movie" ? "Movies" : "Shows") + "</a>" + tail;
  return "";
}
async function route(soft) {
  const going = routeTo(soft), n = pageNo;
  try { await going; } catch (e) {
    console.error(e);
    if (!soft && n === pageNo) pageFailed("");
  }
}
async function routeTo(soft) {
  const h = decodeURIComponent(location.hash.replace(/^#\/?/, "")) || "home";
  const parts = h.split("/"), v = parts[0];
  if (soft && (current !== h || ["title", "ref", "settings", "tools", "help", "calendar", "theaters", "diary", "recap", "support"].includes(v))) return;   // never redraw under the user's hands
  if (!soft) pageNo++;
  if (!soft && leaveHook) { try { await leaveHook(); } catch (e) { /* */ } leaveHook = null; }
  if (!soft) await qnFlush();   // notes.js: a quick note being typed is saved before the page changes
  statTimers.forEach(clearInterval); statTimers = []; $("tip").hidden = true;
  if (v !== "home" && !soft) hideQuote();
  const keepScroll = soft ? window.scrollY : 0;
  // remember where the page you leave was scrolled; coming back (Back button, mouse or keyboard) restores it.
  // A click in the menu always starts at the top.
  if (!soft && current && current !== h) scrollMem[current] = window.scrollY;
  const restore = !soft && !menuNav && scrollMem[h] != null ? scrollMem[h] : null;
  const fromMenu = menuNav;   // 0.8.17: a click in the menu starts a new trail of title pages (jumpback.js)
  if (menuNav) delete scrollMem[h];
  menuNav = false;
  // 0.8.1: from one title page to another (seasons, episodes) the old page stays until the new one is ready; the
  // dimmed "Loading" layer only comes when it really takes long (it flashed on every season change)
  const fromTitle = /^(title|ref)\//.test(current || "") && (v === "title" || v === "ref");
  if (!soft) { if (v === "person") trailPerson(h, current); else personRoute(false, current); }   // person.js / jumpback.js: where a person page was opened from, on the trail
  if (!soft) helpBack(v, current);   // help.js (0.8.12): the guide offers a way back to the page it was opened from
  // 0.8.9: a title opened from My reviews leads back there (its crumb), not to Movies / Shows / Anime
  // 0.8.17: the link above a title leads back to the page it was opened from, one step at a time
  // (another title, a person, My reviews...), and from there on to where that page came from (jumpback.js)
  if (!soft && (v === "title" || v === "ref")) trailEnter(h, current, fromMenu);
  else if (!soft) trailLeave(v, fromMenu);
  if (!soft && v === "collection" && current && !/^collection\//.test(current)) {   // 0.8.15: a way back from a collection, franchise or timeline
    const lbl = /^(title|ref)\//.test(current) && T ? (T.title || T.label) : /^library\/anime/.test(current) ? "Anime" : /^library\//.test(current) ? "Movies" : (crumbFrom(current) || {}).label;
    if (lbl) jumpFrom = { back: "#/" + current, label: lbl, scope: h.split("/").slice(0, 2).join("/") };
  }
  if (!soft) jumpRoute(h);   // jumpback.js (0.8.10): the "← Back to…" link of a page opened by a button elsewhere
  current = h; closeSheet();
  if (!soft && !["title", "ref", "discover", "person"].includes(v)) dscFrom = null;   // 0.8.7: the Discover crumb only right after Discover
  if (!soft) startLoading(fromTitle ? 1500 : 350);
  if (v === "library") { setNav("library/" + (parts[1] || "movie")); await viewLibrary(parts[1] || "movie", soft || (restore != null && libCache.cat === (parts[1] || "movie"))); }
  else if (v === "title" || v === "ref") {
    setNav("");
    const last = parts.length > 2 ? parts[parts.length - 1] : "";
    const edit = last === "edit", kids = last === "seasons";   // 0.8.2: #/title/<show>/seasons opens on the Seasons tab
    const id = parts.slice(1, edit || kids ? -1 : undefined).join("/");
    await viewTitle(v === "title" ? { key: id } : { ref: id }, edit, kids);
  }
  else if (v === "person") { setNav(personNav()); await viewPerson(parts.slice(1).join("/")); }
  else if (v === "queue") { setNav("queue"); await viewQueue(soft); }
  else if (v === "new") { setNav("home"); await viewNew(soft); }   // 0.8.7 newtitles.js: only from Home, not in the menu
  else if (v === "reviews") { setNav("reviews"); await viewReviews(soft); }
  else if (v === "review") { setNav(""); await viewShared(parts[1], restore == null ? parts[2] : ""); }   // 0.9.7 sharedreviews.js
  else if (v === "diary") { setNav("diary"); await viewDiary(parts[1]); }   // 0.9.0 diary.js
  else if (v === "recap") { setNav("diary"); await viewRecap(parts[1]); }   // 0.9.1 recap.js
  else if (v === "calendar") { setNav("calendar"); await viewCalendar(parts[1]); }
  else if (v === "theaters") { setNav("theaters"); await viewTheaters(); }
  else if (v === "discover") { setNav(parts[1] === "requests" ? "hub" : "discover"); if (parts[1] === "requests") await viewRequests(parts[2]); else if (parts[1] === "more") await viewDscMore(parts[2]); else if (parts[2] === "list") await viewDiscoverList(parts[1], parts.slice(3).join("/")); else await viewDiscover(parts[1]); }   // 0.8.6: discover.js, dsclist.js   // 0.8.6: discover.js
  else if (v === "following") { setNav("following"); await viewFollowing(soft); }
  else if (v === "news") { setNav("news"); await viewNews(); }
  else if (v === "collection") { setNav("library/" + ({ a: "anime", s: "show" }[(parts[1] || "")[0]] || "movie")); await viewCollection(parts[1]); }
  else if (v === "stats") { setNav("stats"); await viewStats(soft); }
  else if (v === "tools") {   // 0.8.14: Ratings sync for every user; 0.8.15: a tab of the Media hub
    location.replace("#/discover/requests/" + (parts[1] === "unrated" ? "sync-unrated" : parts[1] === "reviews" ? "sync-reviews" : "sync")); return; }
  else if (v === "settings") { setNav("settings"); await viewSettings(parts[1]); }
  else if (v === "help") { setNav("help"); await viewHelp(parts[1]); }
  else if (v === "support") { setNav("support"); viewSupport(); }   // 0.9.3 support.js
  else if (v === "intro") { location.replace("#/home"); obAgain(); return; }   // 0.8.18: See the introduction again (onboard.js)
  else { setNav("home"); await viewHome(soft); }
  stopLoading();
  tabName();   // pagestate.js
  syncArrows(page);
  if (restore != null) restoreScroll(restore);
  else if (!(v === "help" && parts[1])) window.scrollTo(0, keepScroll);   // the guide scrolls to its own section
}
const scrollMem = {};
let menuNav = false;
/* pages that fill in later (collections, covers) are not tall enough at once: try again for a moment */
function restoreScroll(y) {
  let tries = 0;
  const go = () => {
    window.scrollTo(0, y);
    if (Math.abs(window.scrollY - y) > 4 && tries++ < 25) setTimeout(go, 80);
  };
  go();
}

/* ---------- something fun while a page takes its time ---------- */
const LOADING = ["Wait a moment, I'm reading your secrets…", "Preparing for the launch…", "Today is tough, man. Almost there…", "Rewinding the tape…",
  "Asking the projectionist nicely…", "Polishing the popcorn…", "Finding the remote under the couch…", "Counting every frame, by hand…",
  "Waking up the server hamster…", "Skipping the trailers for you…", "Bribing the usher for better seats…", "Buffering… just kidding. Mostly.",
  "Loading the director's cut…", "Arguing with the critics…", "Dimming the lights…", "Untangling the film reel…", "Looking for the subtitles…",
  "Your library is big. That's a compliment.", "Calibrating the opinions…", "One more minute, said every director ever."];
let loadT = null;
let loadNext = null;   // 0.8.10: a long wait shows a new sentence every few seconds, never the same twice in a row
function startLoading(ms = 350) {
  clearTimeout(loadT); clearInterval(loadNext);
  const pick = () => { const b = $("loading").querySelector("b"); let t; do { t = LOADING[Math.floor(Math.random() * LOADING.length)]; } while (LOADING.length > 1 && t === b.textContent); b.textContent = t; };
  loadT = setTimeout(() => { pick(); $("loading").hidden = false; loadNext = setInterval(pick, 4500); }, ms);
}
function stopLoading() { clearTimeout(loadT); clearInterval(loadNext); $("loading").hidden = true; }
window.addEventListener("hashchange", () => route());
document.addEventListener("click", e => {   // instant feedback on the menus, before the page is ready
  const a = e.target.closest("#nav a[data-r], #bnav a[data-r], #sheet a, #libpop a"); if (!a || a.id === "libBtn") return;   // Library only opens its choice
  menuNav = true;
  document.querySelectorAll("#nav a, #bnav a").forEach(x => x.classList.toggle("on", x === a));
});
const go = h => { if (location.hash === "#/" + h) route(); else location.hash = "#/" + h; };

function closeSheet() { $("sheet").classList.remove("open"); libPop(false); }
$("moreBtn").onclick = e => { e.preventDefault(); libPop(false); $("sheet").classList.toggle("open"); };
/* 0.9.5: Library in the bottom bar asks which one; the one on screen is marked */
function libPop(open) {
  $("libpop").hidden = !open; $("libBtn").setAttribute("aria-expanded", String(open));
  if (open) document.querySelectorAll("#libpop a").forEach(a => a.classList.toggle("on", location.hash.startsWith(a.getAttribute("href"))));
}
$("libBtn").onclick = e => { e.preventDefault(); const open = $("libpop").hidden; closeSheet(); libPop(open); };
document.addEventListener("click", e => { if (!$("libpop").hidden && !e.target.closest("#libpop,#libBtn")) libPop(false); else if (e.target.closest("#libpop a, #sheet a[href]")) closeSheet(); });
document.addEventListener("click", e => { if ($("sheet").classList.contains("open") && !e.target.closest("#sheet,#moreBtn")) closeSheet(); });
function setQueueCount(n) { document.querySelectorAll("[data-qn]").forEach(el => { el.hidden = !n; el.textContent = n > 99 ? "99+" : n; }); }
/* 0.9.6: a review saved or deleted, or a title marked watched: the number beside To review follows at once */
async function refreshQueueCount() { const j = await api("/api/queue?count=1"); if (j.n != null) setQueueCount(j.n); }

/* ---------- one line of fun in the top bar, a new one each time you come back to Home ---------- */
const QUOTES = [
  "{name}, the popcorn is not going to review itself.", "Another day, another masterpiece. Or another guilty pleasure, {name}.",
  "Somewhere a film is waiting for your verdict.", "Critics have deadlines. You have Reviewarr.", "{name}, your watchlist called. It misses you.",
  "Lights down, phone away, notes ready.", "Five stars? We only do numbers here.", "Plot twist: you actually finish the review today.",
  "Every review is a tiny time capsule.", "{name}, remember: no spoilers, ever.", "The best seat in the house is wherever your couch is.",
  "Fun fact: popcorn tastes better after writing a review.", "Ten out of ten for showing up, {name}.", "You have taste. Let's write it down.",
  "A day without a movie is a day with more time for a series.", "Rewatching counts as research.", "{name}, the credits roll, the keyboard warms up.",
  "Somebody has to rate these things.", "Is it a classic, or did you just watch it at 2 a.m.?", "Dim the lights. Open the editor.",
  "Today's forecast: 90% chance of binge.", "Your future self will thank you for this review.", "{name}, what did that ending even mean?",
  "Directors dream of viewers like you.", "Cinema is life with the boring parts cut out. Hitchcock said something like that.",
  "Your library is bigger than your free time. As it should be.", "{name}, be honest: was it really a 9?", "Spoiler: you'll love the next one.",
  "Opinions are like trailers: everybody has one.", "Roll camera on your next review.", "The queue is long, but so is the weekend.",
  "Another season finished? Respect, {name}.", "Write it before you forget the details.", "Grab a drink. Pick a title. Judge freely.",
  "Some films need a second watch. Some need a strong review.", "{name}, the dark side of the queue is strong today.",
  "Breaking news: local critic still undefeated.", "Good taste detected.", "Your couch called: it wants a rematch.",
  "There is always one more episode. Always.", "{name}, you are the director of this review.", "Slow cinema, fast opinions.",
  "Cut! That's a wrap on another title.", "Not every film deserves a sequel. Every film deserves a review.", "You've been watching. We've been counting.",
  "Hours watched: a lot. Regrets: none.", "{name}, did you cry at that one? We won't tell.", "The subtitles are on. The judgement is too.",
  "Original language, original opinions.", "Every reviewer started with a first review.", "{name}, your thumbs are rested. Your keyboard is ready.",
  "Trust the process. Watch, think, write.", "The trailer lied. Tell the world.", "Big screen, small screen, honest review.",
  "A good review is short. A great one is honest.", "{name}, let's give that queue a haircut.", "Bonus points for using the word 'cinematography'.",
  "No popcorn was harmed in the making of this app.", "Today's mood: one more movie.", "The best films stay with you. So do the worst.",
  "{name}, the algorithm doesn't know you. Your reviews do.", "Quiet on set. Reviewer at work.", "You're one review away from a streak.",
  "Your watch history has stories to tell.", "Pause, think, rate.", "{name}, you have unfinished business in the To review list.",
  "Even the villains deserve a fair review.", "This app runs on coffee and closing credits.", "A rating without a review is a trailer without a film.",
  "Remember when you swore you'd only watch one episode?", "{name}, the reviews won't write themselves.",
  "Sequels: proceed with caution.", "Mid-credits scene: you, writing a review.", "Your taste is your superpower.",
  "{name}, the cinema seats are calling.", "Some endings need a paragraph of therapy.", "Hold my remote, I'm reviewing.",
  "Life is short. The director's cut is not.", "{name}, every great critic started on a couch.", "Reality is overrated. Fiction is reviewed.",
  "Note to self: the book was better.", "Anime night? We don't judge. You do.", "{name}, a perfect 10 is a big promise.",
  "Nothing beats a film that surprises you.", "Watching is half the fun. Writing is the other half.", "{name}, your library just got a little bigger.",
  "Today is a good day for a hot take.", "Be the critic you want to read.", "{name}, would you watch it again?",
  "The season finale is over. The review isn't.", "Your opinion matters. At least here it does.", "{name}, rate responsibly.",
  "Brought to you by your excellent taste.", "One more title and then bed. Sure.", "{name}, the projector is warm.",
  "Sit back, relax, and remember what you thought.", "Reviews today, memories tomorrow.", "{name}, that cliffhanger isn't going to review itself.",
  "Somewhere, a director hopes you liked it.", "We counted your hours. You're doing great.", "{name}, have you tried turning the subtitles on?",
  "Ending explained: by you, in your review.", "The queue: shorter than yesterday, hopefully.", "{name}, cinema is better with an opinion.",
  "Small screen, big feelings.", "Write fast, rate slow.", "{name}, the best review is the one you finish.",
  "It's not procrastination if it's a film.", "A review a day keeps the forgetting away.", "{name}, your couch has seen things.",
  "And the award for best reviewer goes to… {name}.", "Lights, camera, opinion!", "{name}, you've earned this one. Press play."
];
let quoteTimer = null;
function showQuote() {
  const q = $("quote"); if (!q) return;
  const name = ME.user || "friend";
  const pick = QUOTES[Math.floor(Math.random() * QUOTES.length)].replace(/\{name\}/g, name);
  q.textContent = pick; q.title = pick; q.classList.remove("gone");
  clearTimeout(quoteTimer); quoteTimer = setTimeout(() => q.classList.add("gone"), 120000);
}
function hideQuote() { const q = $("quote"); if (q) { clearTimeout(quoteTimer); q.classList.add("gone"); } }

/* ======================================================================
   HOME
   ====================================================================== */
function delta(cur, prev, suffix = "") {
  if (prev == null || cur == null) return "";
  const d = Math.round((cur - prev) * 10) / 10;
  if (!d) return "";
  return `<span class="d ${esc(d < 0 ? "down" : "")}">${d > 0 ? "+" : "−"}${Math.abs(d).toLocaleString()}${suffix}</span>`;
}
function rbadge(v) { return v == null ? "" : `<span class="rbadge ${esc(mrc(v))}">${fmtN(v)}</span>`; }   // 0.8.15: myrating.js
function agendaHTML(events, limitDays) {
  const days = {};
  events.forEach(e => { (days[e.date] = days[e.date] || []).push(e); });
  const today = isoDay(new Date()), tom = isoDay(new Date(Date.now() + 86400000));
  return Object.keys(days).sort().slice(0, limitDays || 99).map(d => {
    const dt = parseDay(d), name = d === today ? "Today" : d === tom ? "Tomorrow" : dt.toLocaleDateString(undefined, { weekday: "short" });
    return `<div class="day"><div class="dl">${name}<small>${dt.toLocaleDateString(undefined, { day: "numeric", month: "short" })}</small></div><div>${days[d].map(e => {
      const inner = `${poster(e.poster, e.title)}<div class="tx"><b>${esc(e.title)}</b><small>${esc([e.time, e.sub].filter(Boolean).join(" · "))}</small></div><span class="srcb ${esc(e.have ? "have" : e.source)}">${e.have ? "✓ available" : esc({ radarr: "Radarr", sonarr: "Sonarr", tmdb: "TMDB" }[e.source] || e.source)}</span>`;
      return e.key ? `<a class="ev" href="#/title/${encodeURIComponent(e.key)}">${inner}</a>` : `<div class="ev">${inner}</div>`;
    }).join("")}</div></div>`;
  }).join("");
}
const SRC_NAME = { radarr: "Radarr", sonarr: "Sonarr", tmdb: "TMDB" };
function comingRow(e) {
  const today = isoDay(new Date()), tom = isoDay(new Date(Date.now() + 86400000));
  const day = e.date === today ? "Today" : e.date === tom ? "Tomorrow" : parseDay(e.date).toLocaleDateString(undefined, { weekday: "short", day: "numeric" });
  const extra = [e.network, e.runtime ? (e.kind === "movie" ? Math.floor(e.runtime / 60) + " h " + String(e.runtime % 60).padStart(2, "0") + " min" : e.runtime + " min") : "", e.rating ? "IMDb " + e.rating : ""].filter(Boolean).join(" · ");
  const behind = e.behind == null ? "" : e.behind === 0 ? '<span class="upto ok" title="You have seen every episode out so far">✓ up to date</span>'
    : `<span class="upto" title="Episodes out that you have not seen yet">${plural(e.behind, "episode")} behind</span>`;
  // movies have a date, not an hour: the time column says which release it is
  const rel = e.kind === "movie" ? (/digital/i.test(e.sub || "") ? "Digital" : /physical/i.test(e.sub || "") ? "Physical" : /cinema|theat/i.test(e.sub || "") ? "Cinema" : "") : "";
  const tm = !e.time && rel ? `<div class="tm mv">${rel}<small>${esc(day)}</small></div>` : `<div class="tm">${esc(e.time || "—")}<small>${esc(day)}</small></div>`;
  const inner = `${tm}${poster(e.poster, e.title)}<div style="min-width:0"><b>${esc(e.title)}</b><small>${esc(e.sub)}${extra ? " · " + esc(extra) : ""}</small></div><span class="upc">${behind}</span><span class="srcb ${esc(e.have ? "have" : e.source)}">${e.have ? "✓ in library" : esc(SRC_NAME[e.source] || e.source)}</span><span class="upb">${evFollow(e).replace('fbell sm', 'fbell sm md')}</span>`;
  return e.key ? `<a class="up2" href="#/title/${encodeURIComponent(e.key)}">${inner}</a>` : `<div class="up2">${inner}</div>`;
}
/* a soft, controlled scroll (about 0.4 s, easing out); it always ends exactly on the target */
function glide(box, to) {
  const from = box.scrollTop, t0 = performance.now(), dur = 380, id = (box._g = (box._g || 0) + 1);
  const step = now => {
    if (box._g !== id) return;
    const k = Math.min(1, (now - t0) / dur);
    box.scrollTop = from + (to - from) * (1 - Math.pow(1 - k, 3));
    if (k < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
  setTimeout(() => { if (box._g === id) { box.scrollTop = to; box.dispatchEvent(new Event("scroll")); } }, dur + 120);
}
/* Coming up: a window as tall as Recently reviewed; the arrows slide one row at a time */
function wireUpList() {
  const box = $("uplist"), bar = $("uparr"); if (!box || !bar) return;
  const rows = [...box.children];
  const update = () => {
    const below = rows.filter(r => r.offsetTop + r.offsetHeight > box.scrollTop + box.clientHeight + 2).length;
    const above = rows.filter(r => r.offsetTop < box.scrollTop - 2).length;
    bar.hidden = box.scrollHeight <= box.clientHeight + 2;
    bar.children[0].disabled = !above; bar.children[2].disabled = !below;
    $("upmore").textContent = below ? below + " more" : above ? "end of the list" : "";
  };
  bar.onclick = e => {
    const b = e.target.closest("[data-d]"); if (!b) return;
    const d = Number(b.dataset.d), top = box.scrollTop;
    // the next row that is not fully in view (down), or the last row above the window (up)
    const r = d > 0 ? rows.find(x => x.offsetTop > top + 2) : [...rows].reverse().find(x => x.offsetTop < top - 2);
    if (r) glide(box, r.offsetTop);
  };
  box.onscroll = () => { clearTimeout(box._t); box._t = setTimeout(update, 80); };
  box.addEventListener("wheel", e => {   // the wheel moves one row too; at either end the page scrolls as usual
    const btn = bar.children[e.deltaY > 0 ? 2 : 0];
    if (bar.hidden || btn.disabled) return;
    e.preventDefault();
    if (Date.now() - (box._w || 0) > 350) { box._w = Date.now(); btn.click(); }
  }, { passive: false });
  update(); setTimeout(update, 120);   // once now, once after pictures and fonts settle
}
/* 0.9.7 Home › Continue writing (v125 B): notes with a small cover and the first words; a click opens the draft where it was left */
function draftCard(d) {
  const kind = { again: "Draft of a new review", older: "Draft of an earlier review" }[d.of] || "Draft", name = String(d.label).replace(/ \(\d{4}\)$/, "");   // the year is in the tooltip
  return `<a class="nt" href="${esc(d.key ? "#/title/" + encodeURIComponent(d.key) + (d.of ? "" : "/edit") : "#/ref/" + encodeURIComponent(d.ref))}" title="${esc(d.label + " · " + kind + " · " + (d.chars ? plural(d.chars, "character") : "notes only"))}">
    ${poster(d.poster, name)}<div class="ntx"><b>${esc(name)}</b><q>${esc(d.start)}</q><div class="m">${esc((d.of ? kind + " · " : "") + ago(d.updated))}</div></div></a>`;
}
let homeDay = "";   // reset at every full load, so the page always opens on today
async function viewHome(soft) {
  const j = await pageApi("/api/home");
  if (notRead(j.queue_n != null, j, soft)) return;
  setQueueCount(j.queue_n);
  if (!soft) { showQuote(); homeDay = ""; }   // opening Home: Coming up starts on today
  const hr = new Date().getHours(), hello = hr < 5 ? "Good night" : hr < 12 ? "Good morning" : hr < 18 ? "Good afternoon" : "Good evening";
  const greet = `<h1 class="h1">${hello}${ME.user ? ", " + esc(ME.user) : ""}</h1>
    <p class="sub">${plural(j.queue_n, "title")} waiting for a review · ${plural(j.reviews_n, "review")} written</p>`;
  let h = `${j.recap ? `<div class="rchome"><div>${greet}</div>${recapBox(j.recap)}</div>` : greet}<div id="gsbox"></div>`;   // 0.9.1: the year in review beside the greeting (recap.js); Getting started is onboard.js
  if (!STATE.plex && isAdmin()) h += j.library_n ? "" : `<div class="banner" id="nosrv"><b>Your library is empty</b><span class="muted">Connect Plex, Jellyfin, Emby or Silo, import a file of your ratings, or add titles by hand.</span><a class="btn btn-p" href="#/settings/integrations">Set up</a></div>`;
  else if (!j.library_n && STATE.plex) h += isAdmin() ? `<div class="banner"><b>Your library is empty</b><span class="muted">Run the first scan to read your movies and shows.</span><button class="btn-p" data-act="scan">Scan now</button></div>`
    : `<div class="banner"><b>Your library is empty</b><span class="muted">An admin runs the first scan; after that it stays up to date by itself.</span></div>`;

  h += `<div class="h2">To review <span class="pill">${esc(j.queue_n)}</span><a class="more" href="#/queue">See all →</a></div>`;
  h += j.queue.length ? rowHTML(j.queue.map(it => card(it, (LEVEL[it.level] || "") + (it.watched_at ? " · " + fmtDate(it.watched_at) : ""))).join(""), "one")
    : j.start && j.library_n ? startBox(j.start, "What you finish watching waits here for its review.")   // integmap.js (0.9.6): what is missing, and where to go
    : `<div class="empty">${esc(j.library_n ? "Everything you finished has a review. Nice." : "What you finish watching waits here for its review.")}</div>`;
  if (j.drafts.length) h += `<div class="h2">Continue writing</div>` + rowHTML(j.drafts.map(draftCard).join(""), "one notes");
  if (j.new.length) h += `<div class="h2">Recently added<a class="more" href="#/new">See all →</a></div>` + rowHTML(j.new.map(it => card(it)).join(""), "one");

  const m = j.month, c = m.cur, p = m.prev;
  const prevName = new Date(new Date().getFullYear(), new Date().getMonth() - 1, 1).toLocaleDateString(undefined, { month: "long" });
  const span = m.upto && m.upto < 28 ? " 1–" + m.upto : "";   // 0.8.13: the same days of the previous month
  const vs = v => `<span class="vs">${esc(prevName + span)}: ${v == null ? "–" : v.toLocaleString()}</span>`;
  h += `<div class="h2">This month <span class="small muted" style="font-weight:400">· ${esc(m.month)}, compared with ${esc(prevName + span)}</span></div>
    <div class="mstrip">
    <div class="kpi"><small>Titles watched</small><b>${esc(c.titles)}${delta(c.titles, p.titles)}</b>${vs(p.titles)}</div>
    <div class="kpi"><small>Hours</small><b>${esc(c.hours.toLocaleString())}${delta(c.hours, p.hours)}</b>${vs(p.hours)}</div>
    <div class="kpi"><small>Reviews written</small><b>${esc(c.reviews)}${delta(c.reviews, p.reviews)}</b>${vs(p.reviews)}</div>
    <div class="kpi"><small>Average rating</small><b>${esc(c.avg != null ? c.avg : "–")}</b><span class="vs">of this month's reviews</span></div>
    <div class="kpi"><small>Review streak</small><b>${plural(m.streak, "day")}</b><span class="vs">in a row with a review</span></div></div>`;

  const src = j.calendar_sources, anySrc = src.radarr || src.sonarr || src.tmdb;
  h += `<div class="half2"><div><div class="h2">Recently reviewed<a class="more" href="#/reviews">All reviews →</a></div>`;
  if (j.recent.length) {
    const [f, ...rest] = j.recent;
    h += `<div class="panel"><a class="feat" href="${titleHref(f)}"><div class="bg" style="${grad(f.label + " bd", 110)}">${f.backdrop ? `<img loading="lazy" src="${esc(f.backdrop)}" alt="">` : ""}</div><div class="in">${poster(f.poster, f.label)}<div style="min-width:0;flex:1">
      <div class="small muted">${esc(LEVEL[f.level] || "")} · ${esc(ago(f.updated))}</div><h4>${esc(f.title || f.label)}</h4><div class="small muted">${esc(f.label)}</div>${f.excerpt ? `<p>${esc(f.excerpt)}</p>` : ""}</div>${f.rating != null ? rbadge(f.rating) : '<span class="rbadge none" title="No rating">–</span>'}</div></a>
      ${rest.map(r => `<a class="rrow rrow2" href="${titleHref(r)}">${poster(r.poster, r.label)}<div class="rr-t"><b>${esc(r.label)}</b><small>${esc(ago(r.updated))}</small></div>
        <i class="rr-q">${r.title ? "“" + esc(r.title) + "”" : ""}</i>${r.rating != null ? rbadge(r.rating) : '<span class="rbadge none" title="No rating">–</span>'}</a>`).join("")}</div>`;
  } else h += j.start && j.library_n ? '<div class="empty">The last reviews you wrote show here.</div>' : j.library_n ? emptyGo("No reviews yet. Pick something you watched to start.", ["#/queue", "Open To review"]) : emptyGo("No reviews yet. Do you keep them somewhere else?", ["#/discover/requests/sync-reviews", "Import my reviews"]);
  const onlyF = pref("comingFollowed", false);
  h += `</div><div><div class="h2">Coming up<span class="chip ${esc(onlyF ? "on" : "")}" id="conly" style="margin-left:12px;font-size:11.5px;font-weight:500">Only followed</span><a class="more" href="#/calendar">Calendar →</a></div>`;
  if (!anySrc) h += needBox("Coming up", "arr", "New episodes and movie releases come from there.");
  else {
    const days = [...Array(7)].map((_, i) => { const d = new Date(); d.setDate(d.getDate() + i); return isoDay(d); });
    if (!days.includes(homeDay)) homeDay = days[0];   // a day is always picked: today when the page opens
    const pool = j.coming.filter(e => !onlyF || e.followed);
    const evs = pool.filter(e => e.date === homeDay);
    h += `<div class="panel cpanel"><div class="daystrip" id="dstrip">${days.map((d, i) => { const de = pool.filter(e => e.date === d), dt = parseDay(d);
      return `<div data-d="${d}" class="${homeDay === d ? "on" : ""}"><small>${i ? dt.toLocaleDateString(undefined, { weekday: "short" }) : "Today"}</small><b>${dt.getDate()}</b><div class="dots">${de.slice(0, 5).map(e => `<i class="${e.kind === "movie" ? "m" : ""}"></i>`).join("")}</div></div>`; }).join("")}</div>
      ${evs.length ? `<div class="upwin"><div class="uplist" id="uplist">${evs.map(comingRow).join("")}</div></div><div class="uparr" id="uparr" hidden><button data-d="-1" aria-label="Previous">▲</button><em id="upmore"></em><button data-d="1" aria-label="Next">▼</button></div>`
        : `<div class="small muted" style="padding:10px 2px">Nothing ${onlyF ? "you follow " : ""}${homeDay === days[0] ? "today" : "on this day"}.</div>`}</div>`;
  }
  h += `</div></div>`;
  page.innerHTML = h;
  onboardHome();   // onboard.js (0.8.18)
  wireUpList();
  if ($("conly")) $("conly").onclick = () => { setPref("comingFollowed", !onlyF); viewHome(true); };
  if ($("dstrip")) $("dstrip").onclick = e => { const d = e.target.closest("[data-d]"); if (!d) return; if (homeDay === d.dataset.d) return; homeDay = d.dataset.d; viewHome(true); };
}
page.addEventListener("click", async e => {
  const a = e.target.closest("[data-act]"); if (!a) return;
  const act = a.dataset.act;
  if (act === "scan") startScan();
});

/* CALENDAR: see calendar.js */

/* LIBRARY (Movies, Shows, Anime; rating sorts, custom filters): see library.js and filters.js */

/* ======================================================================
   TITLE PAGE (review, editor, seasons / episodes, cast)
   ====================================================================== */
let T = null, E = null, ASSIST = null;
/* an answer without the settings is not kept: every title page would fail until a reload */
async function loadAssistant() {
  if (ASSIST) return ASSIST;
  const a = await api("/api/me/assistant");
  if (a.prefs) ASSIST = a;
  return a;
}

/* the previous / next season or episode are read ahead (data, cover and backdrop): the arrows open them at once,
   without the coloured placeholder or the title showing for a moment */
const AHEAD = new Map();
function readAhead(j) {
  const s = j.siblings; if (!s) return;
  [s.prev, s.next].filter(Boolean).forEach(x => {
    if (AHEAD.has(x.key)) return;
    const p = api("/api/item?key=" + encodeURIComponent(x.key)).then(d => {
      [d.poster, d.backdrop].filter(Boolean).forEach(u => { const im = new Image(); im.decoding = "async"; im.src = u; });
      // 0.8.1: the first cast pictures too, so the next season opens with its faces already there
      if (d && d.found && ["show", "season"].includes(d.level)) api("/api/cast?key=" + encodeURIComponent(x.key)).then(c =>
        ((c && c.cast) || []).slice(0, 10).forEach(pp => { if (pp.img) { const im = new Image(); im.decoding = "async"; im.src = pp.img; } })).catch(() => null);
      return d;
    }).catch(() => null);
    AHEAD.set(x.key, { at: Date.now(), p });
  });
  if (AHEAD.size > 12) [...AHEAD.keys()].slice(0, AHEAD.size - 12).forEach(k => AHEAD.delete(k));
}
/* 0.8.9: Review / Write only on a title that is yours: in the library, added by hand (also by a request),
   or already in Radarr / Sonarr. 0.9.1: every movie or show from TMDB too; Write makes it yours first (notyet.js). */
const hasJournal = j => !j.external || !!(j.dsc && (dscMineOf(j) || (j.dsc.req && j.dsc.req.state === "in_arr")));
const REQ_CHIP = { pending: "Requested", approved: "Approved", dl: "Downloading", available: "Downloaded" };
async function viewTitle(q, edit, kids) {
  const still = pageStill();
  const qs = Object.entries(q).map(([k, v]) => k + "=" + encodeURIComponent(v)).join("&");
  const hit = q.key && Object.keys(q).length === 1 && AHEAD.get(String(q.key));
  let j = hit && Date.now() - hit.at < 60000 ? await hit.p : null;
  if (hit) AHEAD.delete(String(q.key));   // read ahead is used once: a review written meanwhile is never shown stale
  if (!j || !j.found) j = await api("/api/item?" + qs);
  // the page appears with its cover and backdrop ready (at most 0.4 s of waiting): no coloured stand-in or title first
  if (j.found) await Promise.race([Promise.all([j.poster, j.backdrop].filter(Boolean).map(u => new Promise(res => { const im = new Image(); im.onload = im.onerror = res; im.src = u; if (im.decode) im.decode().then(res, res); }))), new Promise(res => setTimeout(res, 400))]);
  if (!still()) return pageGone();
  if (!j.found && j.found !== false) return void notRead(false, j);   // the server did not answer: not the same as a title that is gone
  if (!j.found) { page.innerHTML = `<div class="empty">This title is not in your library any more. <a class="score" href="#/home">Back home</a></div>`; return; }
  if (q.key && j.key !== q.key && /^m\d/.test(q.key)) { trailMoved(j.key); return; }   // 0.9.1: a title added by hand that is in the library now
  if (j.mine_key) { trailMoved(j.mine_key); return; }   // 0.8.9: you added it: your own page
  T = j;
  unsentInto(j);   // unsaved.js
  recentAdd(j);   // palette.js: the last titles opened
  const a = await loadAssistant();
  if (!still()) return pageGone();
  if (notRead(a.prefs, a)) return;
  const hasKids = j.level === "show" || j.level === "season";
  const startTab = !hasJournal(j) ? (hasKids && j.children.length ? "kids" : "none")   // 0.8.9: nothing to review on a title that is not yours
    : edit ? "edit" : (kids && j.level === "show") || (j.level === "season" && j.children.length) ? "kids" : "review";   // 0.8.2: a season opens on its episodes
  E = { tab: startTab, rating: null, title: "", body: "", notes: "", dirty: false, savedAt: null };
  resetEditorFromSource();
  holdHeight(2500);   // the cast, Details and "Did you know" arrive a moment later: the page keeps its height meanwhile
  renderTitle();
  readAhead(j);
  if (j.new) { api("/api/seen", { key: j.key }); }
}
/* keep the page as tall as it was while the parts loaded afterwards arrive (nothing below jumps up and back down) */
let holdT = 0;
function holdHeight(ms) {
  clearTimeout(holdT);
  page.style.minHeight = page.offsetHeight + "px";
  holdT = setTimeout(() => { page.style.minHeight = ""; }, ms);
}
function resetEditorFromSource() { editorFill(); opStart(); }   // otherpage.js: which version the page was opened with
function editorFill() {
  if (rvEditInto(E)) return;   // reviewstack.js: an earlier review of the title, or a new one
  const src = T.draft || T.review || {};
  E.rating = src.rating != null ? src.rating : (T.review && T.review.rating != null ? T.review.rating : null);
  E.title = src.title || ""; E.body = src.body || ""; E.notes = (T.draft && T.draft.notes) || "";
  E.push = T.push_default !== false; E.dirty = false;
  E.posted = ((T.review && T.review.posted) || []).slice();
  shInto(E, T.draft, T.review);   // sharedreviews.js: who can read it
}
/* TITLE PAGE BUTTONS (Review on ▾, Plex ↗ ▾ / Jellyfin ↗ ▾, links, Trailer): see titlebuttons.js */
function heroHTML(j) {
  const crumbs = (j.crumbs || []).length > 1 ? j.crumbs.slice(0, -1).map(c => `<a href="#/title/${encodeURIComponent(c.key)}">${esc(c.label)}</a>`).join(" › ") +
    // on a season, "Seasons" goes back to all the seasons of the show (0.8.3: named for where it goes; on an episode the
    // season's own name opens its episodes)
    (j.level === "season" ? ` › <a href="#/title/${esc(encodeURIComponent(j.crumbs[0].key))}/seasons" title="All the seasons">Seasons</a>` : "") : "";
  const section = j.level === "movie" ? "movie" : "show";
  const name = j.level === "season" ? (j.crumbs ? j.crumbs[j.crumbs.length - 1].label : j.label) : j.level === "episode" ? j.title : (j.title || j.label);
  const meta = [], genres = j.genres || [];
  genres.slice(0, 4).forEach(g => meta.push(`<span class="g">${esc(g)}</span>`));
  if (!j.in_library && !j.external) meta.push(`<span>${esc([LEVEL[j.level], "No longer in the library"].filter(Boolean).join(" · "))}</span>`);   // 0.9.9: a review kept after its title left
  if (j.anime && !genres.some(g => g.toLowerCase() === "anime")) meta.push(`<span class="g">Anime</span>`);
  if (j.external && j.level !== "movie") meta.push(`<span>Not on your media server yet${j.eps_total ? " · " + esc(plural(j.eps_total, "episode")) : ""}</span>`);   // 0.8.6 from Discover
  else if (j.level === "show" || j.level === "season") meta.push(`<span>${esc(j.eps_total ? (j.eps_seen || 0) + "/" + j.eps_total + " episodes watched" : "")}</span>`);
  else if (j.external) meta.push(`<span>Not on your media server yet${j.released ? " · out " + esc(fmtDate(j.released + "T12:00:00")) : ""}</span>`);
  else if (j.in_library && !(j.plays && (j.manual || j.status === "watched"))) meta.push(`<span>${esc(j.status === "watched" ? "Watched" : j.plays && j.plays.elsewhere ? "Not watched on the server" : j.plays && j.plays.count ? "Marked unwatched" : "Not watched yet")}</span>`);   // plays in the history, the mark says unwatched: never "Not watched yet" beside "Watched 3 times"
  if (j.req_chip) meta.push(`<span class="chip">${esc(REQ_CHIP[j.req_chip.state] || "Requested")}</span>`);   // 0.8.9: asked for, yours meanwhile
  if (j.dsc) meta.push(dscChipHTML(j));   // notyet.js (0.9.1): In Radarr, Requested, Downloading under the title
  if (j.minutes) meta.push(`<span>${Math.floor(j.minutes / 60) ? Math.floor(j.minutes / 60) + " h " : ""}${j.minutes % 60} min</span>`);
  if (j.manual) meta.push(manualMeta(j));   // manual.js: a title added by hand
  if (j.plays) meta.push(playsMeta(j));   // manual.js
  const links = heroLinks(j) +
    (j.group ? `<a class="btn" href="#/collection/${esc(j.group.id)}" title="${j.group.kind === "Timeline" ? "Every season in order, where you are, the next episode" : "The whole " + (j.group.kind === "Franchise" ? "franchise" : "saga") + " in release order"}">${ico("coll")} ${esc(j.group.kind)} (${esc(j.group.count)})</a>` : "") + onServerBtn(j);
  return `<div class="hero"><div class="bd" style="${grad((j.title || j.label) + " bd")}">${j.backdrop ? `<img src="${esc(j.backdrop)}" alt="">` : ""}</div>
    <div class="in">${poster(j.poster, j.title || j.label, watchedMark(j.in_library && j.status === "watched"))}<div style="min-width:0">
      <div class="crumb">${crumbHead(j, section, crumbs)}${crumbs}${nextTitleHTML(j)}</div>
      <h1 class="ttl">${esc(name)} ${j.year && (j.level === "movie" || j.level === "show") ? `<small>(${esc(j.year)})</small>` : ""}</h1>
      ${j.level === "episode" ? `<div class="muted">${esc(j.show_title || "")} · Season ${esc(j.season)} · Episode ${esc(j.episode)}</div>` : ""}
      ${j.level === "season" && j.season_name ? `<div class="sname2">${esc(j.season_name)}</div>` : ""}
      <div class="meta">${meta.join("")}</div>
      <p class="plot${esc(j.level === "episode" || j.season_name ? " short" : "")}">${esc(j.summary ? (j.summary.length > 420 ? j.summary.slice(0, 420).replace(/\s+\S*$/, "") + "…" : j.summary) : "")}</p>
      <div class="acts" style="margin-top:12px">${j.dsc ? dscButtonsHTML(j) : (j.follow && j.follow.can ? followBtn({ key: j.follow.key, kind: j.follow.kind, tmdb: j.follow.tmdb, imdb: j.follow.imdb, title: j.follow.title, on: j.follow.on, label: j.level === "season" || j.level === "episode" ? "show" : "" }) : "") + links + markBtnHTML(j) + qnButton(j) + manualBtns(j) + issueButton(j)}</div>${markLineHTML(j)}
    </div></div>${sibNav(j)}</div><div class="qnanchor"><div class="qn" id="qnbox" hidden></div><div class="rvask" id="rvask" hidden></div></div>`;   // 0.8.3: the note box drops over the page, outside the hero (which clips)
}
function renderTitle() {
  const j = T, hasKids = (j.level === "show" || j.level === "season") && !(j.external && !j.children.length);   // 0.8.6: a Discover anime TMDB does not know has no seasons to list
  const kidsName = j.level === "show" ? "Seasons" : "Episodes";
  const castable = j.in_library && ["movie", "show", "season"].includes(j.level);   // 0.8.7: pages from Discover too (TMDB, AniList)
  // 0.8.7: the side box (Audience & critics … Did you know) no longer follows the scroll; it comes first so that it
  // floats on the right on wide screens: Cast and More like this stop at it while they are beside it and take the
  // whole width once they are below it (a long review pushes them down). On narrow screens it goes under the review.
  page.innerHTML = heroHTML(j) + `<div class="tgrid tgrid2"><div class="side2">${sideHTML(j)}</div><div class="tmain">
      <div class="tabsline" id="ttabs">${hasJournal(j) ? `<span data-t="review">Review</span><span data-t="edit">${esc(j.review && j.review.told ? "Edit" : "Write")}${j.draft && !E.dirty ? " · draft" : ""}</span>` : ""}${hasKids ? `<span data-t="kids">${kidsName} (${j.children.length})</span>` : ""}</div>${shFacesHTML()}
      <div id="tbody"></div><div id="shbox">${shCardsHTML()}</div>${j.dsc ? '<div id="dscwatch"></div>' : ""}</div>
      ${castable ? '<div id="castbox" class="twide"></div>' : ""}${["movie", "show", "season"].includes(j.level) ? '<div id="simbox" class="twide"></div>' : ""}</div>`;
  $("ttabs").onclick = e => { const t = e.target.closest("[data-t]"); if (t && t.dataset.t === "edit") rvEditTab(); else if (t) { E.tab = t.dataset.t; renderTab(); } };
  wireSide();
  shWireTitle();     // sharedreviews.js (0.9.7): the reviews of the others
  wireQuickNote();   // notes.js
  rvMaybeAsk();      // reviewon.js: back from a review site
  wireManual();      // manual.js
  nyAfterOpen();     // notyet.js (0.9.1): the Note or Write that made the title yours goes on here
  wireIssue();       // issues.js (0.8.8)
  wireDsc(j);        // dschide.js (0.8.6): Not interested, Blocklist, Add to Radarr / Sonarr
  if (j.dsc) loadWatch(j);
  renderTab();
  if (castable) loadCast(j.key);
  if ($("simbox")) loadSimilar(j.key);   // similar.js (0.8.4): More like this, under the Cast
  if ($("srvbtn")) $("srvbtn").onclick = () => openOnServer(j.key, j.title || j.label);   // serverwatch.js (0.8.10)
  if (j.in_library && ["movie", "show", "season", "episode"].includes(j.level)) loadExtra(j.key);   // 0.8.2: episodes too; 0.8.7: pages from Discover
  twideWatch();
}
/* 0.8.7: Cast / More like this start next to the side box and stay that narrow even when only their heading is
   beside it. When their pictures would start below the box anyway, they go under it (clear) and take the whole
   width; checked again whenever the review, the side box or the rows change size. */
let twideObs = null;
const TWIDE_HOLE = 120;   // px a row may move down to go under the side box
function twideFit() {
  const g = document.querySelector(".tgrid2"), side = g && g.querySelector(".side2");
  const boxes = g ? [...g.querySelectorAll(".twide")] : [];
  boxes.forEach(b => b.classList.remove("tclr"));
  if (!side || innerWidth < 1101) return;
  const bottom = side.rvRect().bottom, free = bottom + (parseFloat(getComputedStyle(side).marginBottom) || 0);   // 0.9.7: its margin holds a row narrow too
  boxes.forEach(b => {
    const row = b.querySelector(".rowwrap"), top = b.rvRect().top;
    // 0.8.15: a row that would not fit beside the box (it goes on past its bottom) moves under it whole: no half-and-half.
    // 0.9.9: only a short way: with a long box it would leave a hole in the page, so it stays where it is, as wide as there is room
    if (row && top < free && (row.rvRect().top >= bottom - 40 || (row.rvRect().bottom > bottom + 8 && free - top <= TWIDE_HOLE))) b.classList.add("tclr");
  });
}
function twideWatch() {
  if (twideObs) twideObs.disconnect();
  const g = document.querySelector(".tgrid2"); if (!g || typeof ResizeObserver !== "function") return;
  let raf = 0;
  twideObs = new ResizeObserver(() => { cancelAnimationFrame(raf); raf = requestAnimationFrame(twideFit); });
  g.querySelectorAll(".tmain,.side2,.twide").forEach(e => twideObs.observe(e, { box: "border-box" }));
}
async function loadCast(key) {
  const c = await api("/api/cast?key=" + encodeURIComponent(key));
  const box = $("castbox"); if (!box || !T || T.key !== key) return;
  const people = c.cast || [];
  if (!people.length && !(c.directors || []).length) { box.innerHTML = ""; return; }
  const pl = n => `<a class="score" href="#/person/${encodeURIComponent(n)}">${esc(n)}</a>`;
  const crew = [(c.directors || []).length ? "Directed by " + c.directors.map(pl).join(", ") : "", (c.writers || []).length ? "Written by " + c.writers.slice(0, 3).map(pl).join(", ") : "", c.studio ? esc(c.studio) : ""].filter(Boolean).join(" · ");
  box.innerHTML = `<div class="h2" style="margin-top:34px">Cast</div>${crew ? `<div class="small muted" style="margin:-6px 0 12px">${crew}</div>` : ""}` +
    (people.length ? rowHTML(people.map(p => `<a class="person" href="#/person/${encodeURIComponent(p.name)}" title="Open ${esc(p.name)}'s page">${p.img ? `<div class="pic hasimg" style="${grad(p.name)}"><span>${esc(p.name.slice(0, 1))}</span><img loading="lazy" src="${esc(p.img)}" alt=""></div>` : `<div class="pic" style="${grad(p.name)}">${esc(p.name.slice(0, 1))}</div>`}<b>${esc(p.name)}</b><small>${esc(p.role || "")}</small></a>`).join(""), "cw") : "");
  syncArrows(box);
}
function renderTab() {
  document.querySelectorAll("#ttabs span").forEach(s => s.classList.toggle("on", s.dataset.t === E.tab));
  const hero = document.querySelector(".hero"); if (hero) hero.classList.toggle("hwrite", E.tab === "edit");   // small on the phone while you write
  if (E.tab === "none") { $("tbody").innerHTML = ""; return; }   // 0.8.9: a title that is not yours, without seasons
  if (E.tab === "edit") renderEditor(); else if (E.tab === "kids") renderKids(); else renderRead();
}
/* on a season or an episode page: big, discreet arrows on the banner to the previous / next one (also ← and → on the keyboard) */
function sibNav(j) {
  const s = j.siblings; if (!s) return "";
  const what = j.level === "season" ? "season" : "episode";
  const chev = d => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${d}" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
  return (s.prev ? `<a class="tnav l" href="#/title/${encodeURIComponent(s.prev.key)}" title="Previous ${what}: ${esc(s.prev.label)} (←)" aria-label="Previous ${what}">${chev("M15 5l-7 7 7 7")}</a>` : "") +
    (s.next ? `<a class="tnav r" href="#/title/${encodeURIComponent(s.next.key)}" title="Next ${what}: ${esc(s.next.label)} (→)" aria-label="Next ${what}">${chev("M9 5l7 7-7 7")}</a>` : "");
}
document.addEventListener("keydown", e => {
  if ((e.key !== "ArrowLeft" && e.key !== "ArrowRight") || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
  const a = document.activeElement;
  if (a && (/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName) || a.isContentEditable) || !$("modal").hidden || $("hrov")) return;
  const btn = document.querySelector(e.key === "ArrowLeft" ? ".hero .tnav.l" : ".hero .tnav.r");
  if (btn) { e.preventDefault(); location.hash = btn.getAttribute("href"); }
});
function sideHTML(j) {
  const m = j.mal;
  const details = detClientRows(j);   // details.js
  return `<div class="panel">
    <h4 style="margin-top:0">Audience &amp; critics</h4>
    ${ratingsHTML(j)}
    ${m && m.id ? `<div class="match small muted">Matched to <b>${esc(m.title || "MAL " + m.id)}</b>${m.type ? " (" + esc(m.type) + (m.year ? ", " + esc(m.year) : "") + ")" : ""}${m.match === "manual" ? " · set by hand" : ""}${isAdmin() ? ` · <a class="score" href="#" id="malfix">Wrong match? Change it</a>` : ""}</div>` : ""}
    ${fixMatchHTML(j)}
    ${isAdmin() && j.in_library && (j.level === "movie" || j.level === "show") && (j.anime || (j.genres || []).includes("Animation")) ? `<div class="match small muted">Listed in ${j.anime ? "Anime" : j.level === "movie" ? "Movies" : "Shows"} · <a class="score" href="#" id="kindfix">Move to ${j.anime ? (j.level === "movie" ? "Movies" : "Shows") : "Anime"}</a></div>` : ""}
    ${j.in_library ? `<h4>Tags</h4><div class="tagrow" id="tagrow">${tagsHTML()}</div>` : ""}
    <h4 id="dethead" ${esc(details.length ? "" : "hidden")}>Details</h4><div class="kv" id="detkv">${detRowsHTML(details)}</div>
  </div><div class="panel dyk" id="dyk" hidden></div>`;
}
/* loadExtra (Details from the server, Did you know): see details.js (0.8.2) */
function tagsHTML() {
  const have = T.tags || [];
  return have.map(t => `<span class="tagc">#${esc(t)}<a data-tdel="${esc(t)}" title="Remove">×</a></span>`).join("") +
    `<input class="tagin" id="tagin" placeholder="+ add tag" maxlength="30" autocomplete="off">` +
    ["rewatch", "recommended"].filter(t => !have.some(x => x.toLowerCase() === t)).map(t => `<span class="tagc" style="border-style:dashed;cursor:pointer" data-tadd="${t}">+ ${t}</span>`).join("");
}
function wireSide() {
  if ($("malfix")) $("malfix").onclick = e => { e.preventDefault(); malFixModal(); };
  wireFixMatch();   // fixmatch.js
  watchlistButton(T);   // watchlist.js (0.8.14: the one watchlist button)
  if ($("kindfix")) $("kindfix").onclick = async e => {
    e.preventDefault();
    const r = await api("/api/item/kind", { key: T.key, anime: !T.anime });
    if (r.ok) { toast(r.anime ? "Moved to Anime" : "Moved to " + (T.level === "movie" ? "Movies" : "Shows")); route(true); } else toast(r.msg, true);
  };
  const row = $("tagrow"); if (!row) return;
  row.onclick = e => {
    const d = e.target.closest("[data-tdel]"), a = e.target.closest("[data-tadd]");
    if (d) setTags((T.tags || []).filter(t => t !== d.dataset.tdel)); else if (a) setTags([...(T.tags || []), a.dataset.tadd]);
  };
  row.onkeydown = e => {
    if (e.target.id !== "tagin" || (e.key !== "Enter" && e.key !== ",")) return;
    e.preventDefault(); const v = e.target.value.replace(/,/g, "").trim(); if (v) setTags([...(T.tags || []), v]);
  };
}
async function setTags(tags) {
  const r = await api("/api/tags", { ref: T.ref, tags });
  if (!r.ok) { toast(r.msg || "Could not save the tags", true); return; }
  T.tags = r.tags; $("tagrow").innerHTML = tagsHTML(); $("tagin").focus();
}

function renderKids() {
  const box = $("tbody"), kids = T.children || [];
  if (!kids.length && T.manual && !T.manual.ready) { box.innerHTML = '<div class="empty">TMDB is sending the seasons and episodes: a moment…</div>'; return; }
  if (!kids.length) { box.innerHTML = T.level !== "season" ? '<div class="empty">No seasons found.</div>'
    : isAdmin() ? emptyGo("The episodes of this season are not in Reviewarr yet. Turn on “Include single episodes”, then scan again.", ["#/settings/library", "Library scans"])
    : '<div class="empty">The episodes of this season are not in Reviewarr yet: an admin can add them.</div>'; return; }
  box.innerHTML = `<div class="panel kids" style="padding:6px 14px">${kids.map(k => {
    const p = k.eps_total ? Math.round(100 * (k.eps_seen || 0) / k.eps_total) : (k.watched ? 100 : 0);
    return `<div class="s" data-key="${esc(k.key)}"><b>${esc(k.short)}${k.season_name ? `<span class="sname"> · ${esc(k.season_name)}</span>` : ""}</b>
      ${(k.links || []).filter(l => l.id !== "imdb_review").map(l => `<a class="lk" href="${esc(safeHref(l.url))}" target="_blank" rel="noopener noreferrer">${esc(l.label)} ↗</a>`).join("")}
      ${k.reviewed ? `<span class="pill ok">✓ reviewed${k.my_rating != null ? " · " : ""}<b class="mrt ${esc(mrc(k.my_rating))}">${k.my_rating != null ? fmtN(k.my_rating) : ""}</b></span>` : '<span class="pill">not reviewed</span>'}
      <div class="mini"><i style="width:${p}%"></i></div><small class="muted" style="width:62px;text-align:right">${k.eps_total ? (k.eps_seen || 0) + "/" + k.eps_total : (k.watched ? "watched" : "")}</small>${T.manual ? maKidSwitch(k) : ""}</div>`;
  }).join("")}</div><div class="small dim" style="margin-top:8px">Open a ${esc(T.level === "show" ? "season to review it, or its episodes one by one" : "n episode to review it")}.</div>`;
  box.onclick = e => {
    if (e.target.closest("a")) return;
    const s = e.target.closest("[data-key]"); if (s) go("title/" + encodeURIComponent(s.dataset.key));
  };
}

/* datePicker: see datepick.js (moved out in 0.9.1) */
/* ======================================================================
   TO REVIEW
   ====================================================================== */
/* a person's page: see person.js (moved out in 0.8.4) */

/* viewQueue: see queue.js (moved out in 0.8.2) */

/* ======================================================================
   STATS
   ====================================================================== */
let statPeriod = "", statUser = "", statTimers = [];
const FICON = { flame: "f-flame", clock: "f-clock", repeat: "f-repeat", film: "f-film", calendar: "f-calendar", tag: "f-tag", spark: "f-spark", moon: "f-moon", check: "f-check", chart: "f-chart", star: "f-star", bolt: "f-bolt" };
function showTip(el, html) {
  const tip = $("tip"); tip.innerHTML = html; tip.hidden = false;
  const r = el.rvRect(), w = tip.offsetWidth;
  tip.style.left = Math.max(8, Math.min(zW() - w - 8, r.left + r.width / 2 - w / 2)) + "px";
  tip.style.top = (r.top - tip.offsetHeight - 8 < 8 ? r.bottom + 8 : r.top - tip.offsetHeight - 8) + "px";
}
function hideTip() { $("tip").hidden = true; }
/* activity: one block per month, a small gap between months */
function heatHTML(h) {
  const start = parseDay(h.start), end = parseDay(h.end), byDay = {}, today = isoDay(new Date());
  h.days.forEach((d, i) => { byDay[d.d] = i; });
  const max = Math.max(1, ...h.days.map(d => d.m + d.s));
  const cols = [], labels = [];
  let col = null, month = -1;
  const d = new Date(start);
  while (d <= end) {
    if (d.getMonth() !== month) {
      if (col) { while (col.length % 7) col.push('<i class="e"></i>'); cols.push(col, "gap"); }
      month = d.getMonth(); col = [];
      labels.push([cols.filter(c => c !== "gap").length, cols.length, d.toLocaleDateString(undefined, { month: "short" })]);
      for (let i = 0; i < (d.getDay() + 6) % 7; i++) col.push('<i class="e"></i>');
    }
    const k = isoDay(d), i = byDay[k];
    if (i === undefined) col.push(`<i data-k="${k}" class="${esc(k > today ? "f" : "")}"></i>`);
    else { const v = h.days[i].m + h.days[i].s, lv = v / max > .75 ? 4 : v / max > .5 ? 3 : v / max > .25 ? 2 : 1; col.push(`<i class="l${lv}" data-i="${i}"></i>`); }
    d.setDate(d.getDate() + 1);
  }
  if (col) { while (col.length % 7) col.push('<i class="e"></i>'); cols.push(col); }
  // flatten: every 7 cells is one grid column; "gap" is a thin empty column
  const tracks = [], cells = [], starts = [];
  cols.forEach(c => {
    if (c === "gap") { tracks.push("7px"); for (let i = 0; i < 7; i++) cells.push('<i class="e g"></i>'); return; }
    starts.push(tracks.length + 1);
    for (let i = 0; i < c.length; i += 7) { tracks.push("minmax(0,1fr)"); cells.push(...c.slice(i, i + 7)); }
  });
  const tpl = "grid-template-columns:" + tracks.join(" ");
  return `<div class="hm2" style="${tpl}">${labels.map((l, n) => `<span style="grid-column:${esc(starts[n])} / span 3">${esc(l[2])}</span>`).join("")}</div>
    <div class="heat2" id="heat" style="${tpl}">${cells.join("")}</div>`;
}
function shuffle(a) { a = a.slice(); for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; }
/* habitBars: statsplus.js (0.8.10) */
function habitQuip(hb) {
  const part = { Morning: "a morning person", Afternoon: "an afternoon watcher", Evening: "an evening person", Night: "a proper night owl" }[hb.top_part] || "a viewer";
  const pct = (hb.parts.find(p => p.name === hb.top_part) || {}).pct || 0;
  const night = (hb.parts.find(p => p.name === "Night") || {}).n || 0;
  const extra = hb.weekend >= 40 ? " Weekends are sacred: " + hb.weekend + "% of your plays happen on Saturday and Sunday." : hb.weekend <= 20 ? " Weekdays win: only " + hb.weekend + "% of your plays happen at the weekend." : "";
  const owl = hb.top_part !== "Night" ? (night ? ` And ${plural(night, "time")} you were still watching after midnight.` : " Midnight never caught you in front of the screen.") : "";
  return `You are <b>${part}</b>: ${pct}% of your plays start in the ${esc(hb.top_part.toLowerCase())}. <b>${esc(hb.best_day)}</b> is your big day (${esc(hb.best_day_n)} plays), while ${esc(hb.quiet_day)} is for rest, apparently.${extra}${owl}`;
}
/* review habits: one target of concentric rings, the legend says what each ring is */
function habitRings(rh, k) {
  const R = [
    [rh.coverage, "var(--acc)", rh.coverage + "%", "of watched titles reviewed"],
    [rh.in_target, "#a78bfa", rh.in_target + "%", "reviews within your target length"],
    [rh.rated, "#f472b6", rh.rated + "%", "of watched titles rated"],
    [k.avg != null ? k.avg * 10 : 0, "#5aa9f0", k.avg != null ? String(k.avg) : "–", "your average rating"]];
  const rings = R.map(([pct, col, , label], i) => {
    const r = 88 - i * 18, c = 2 * Math.PI * r, len = c * Math.max(0, Math.min(100, pct || 0)) / 100;
    return `<g data-hi="${i}"><circle cx="100" cy="100" r="${r}" class="trk"/><circle cx="100" cy="100" r="${r}" class="arc" style="stroke:${col};stroke-dasharray:${len.toFixed(1)} ${c.toFixed(1)}"><title>${esc(label)}</title></circle></g>`;
  }).join("");
  return `<div class="hring" id="hring"><svg viewBox="0 0 200 200" role="img" aria-label="Review habits"><g transform="rotate(-90 100 100)">${rings}</g>
      <text x="100" y="100" class="big" dominant-baseline="central">${esc(R[3][2])}</text></svg>
    <div class="hleg2">${R.map(([, col, val, label], i) => `<div data-hi="${i}"><i style="background:${col}"></i><b>${esc(val)}</b><small>${esc(label)}</small></div>`).join("")}</div></div>`;
}
function autoRows(top, low, ms) {
  let paused = false;
  [top, low].filter(Boolean).forEach(r => {
    r.addEventListener("mouseenter", () => { paused = true; }); r.addEventListener("mouseleave", () => { paused = false; });
    r.addEventListener("touchstart", () => { paused = true; }, { passive: true });
  });
  if (low) low.scrollLeft = low.scrollWidth;   // the lowest rated move the other way
  const step = (row, dir) => {
    const card = row.querySelector(".card"); if (!card) return;
    const w = card.rvRect().width + 12;
    if (dir > 0 && row.scrollLeft + row.clientWidth >= row.scrollWidth - 4) smoothScroll(row, -row.scrollLeft, 1400);
    else if (dir < 0 && row.scrollLeft <= 4) smoothScroll(row, row.scrollWidth, 1400);
    else smoothScroll(row, dir * w, 900);
  };
  statTimers.push(setInterval(() => {
    if (paused || document.hidden || !document.body.contains(top)) return;
    step(top, 1); if (low) step(low, -1);
  }, ms));
}
function takeHTML(r) {
  return `<a class="take take2" href="#/title/${encodeURIComponent(r.key)}">${poster(r.poster, r.label)}<div style="min-width:0"><b>${esc(r.label)}</b></div>
    <i class="tk-q">${r.rtitle ? "“" + esc(r.rtitle) + "”" : ""}</i>
    <span class="vs">You <b>${fmtN(r.mine)}</b> · IMDb ${fmtN(r.imdb)} <span class="${esc(r.mine > r.imdb ? "up" : "dn")}">${r.mine > r.imdb ? "▲" : "▼"} ${Math.abs(r.mine - r.imdb).toFixed(1)}</span></span></a>`;
}
async function viewStats(soft) {
  statTimers.forEach(clearInterval); statTimers = [];
  const qs = "period=" + encodeURIComponent(statPeriod) + (statUser ? "&user=" + encodeURIComponent(statUser) : "");
  const s = await pageApi("/api/stats?" + qs);
  if (notRead(s.kpis, s, soft)) return;
  statPeriod = s.period;
  const k = s.kpis;
  const tl = s.timeline, tmax = Math.max(1, ...tl.map(t => t.hours));
  const vs = s.vs, vmax = Math.max(1, ...vs.mine, ...vs.imdb);
  const gmax = Math.max(1, ...s.genres.map(g => g.n));
  const hb = s.habits, rh = s.review_habits, empty = !k.titles;
  const PODC = { Morning: "color-mix(in srgb,var(--acc) 35%,var(--bg2))", Afternoon: "color-mix(in srgb,var(--acc) 60%,var(--bg2))", Evening: "var(--acc)", Night: "var(--acc2)" };
  const PODL = { Morning: "6 to 12", Afternoon: "12 to 18", Evening: "18 to midnight", Night: "after midnight" };
  const pctText = p => p.pct ? p.pct + "%" : p.n ? "<1%" : "0%";
  const parts = hb.parts.map(p => Object.assign({}, p, { w: p.pct >= 1 ? Math.max(p.pct, 9) : 0 }));
  page.innerHTML = `<h1 class="h1">Stats</h1><p class="sub">${s.period === "all" ? "Everything you watched" : "Your " + esc(s.period) + " in movies, shows and reviews"}${s.source === "plex" ? " · based on the last watch date kept by the media server (turn on Record plays in Settings › Viewing history for every viewing)" : s.source === "none" ? "" : " · viewing history from " + esc(s.history || "Reviewarr") + ", reviews and ratings from your Reviewarr account"}</p>
  <div class="bar statbar">${yearPills(s.years, s.period)}<span class="sp"></span>${s.users.length > 1 ? `<span class="small muted" title="Viewing history comes from ${esc(s.history || "Reviewarr")}: these are the people of your media servers, not Reviewarr accounts">Plays of</span>${peoplePill(s.users, s.user === "all" || !s.user ? "all" : (s.users.some(u => String(u.id) === String(s.user)) ? s.user : s.me))}` : ""}</div>
  ${statRings(s)}
  ${empty ? (s.start ? startBox(s.start, "Your numbers and charts show here.") : '<div class="empty">Nothing watched in this period yet.</div>') : `<div class="dash">
   <div class="panel c12"><div class="row" style="justify-content:space-between"><h3 style="margin:0">Activity</h3><span class="hleg">Less <i style="background:var(--bg2)"></i><i style="background:color-mix(in srgb,var(--acc) 22%,var(--bg2))"></i><i style="background:color-mix(in srgb,var(--acc) 45%,var(--bg2))"></i><i style="background:color-mix(in srgb,var(--acc) 72%,var(--bg2))"></i><i style="background:var(--acc2)"></i> More</span></div>
     <div class="scrollx heatwrap" style="margin-top:12px">${heatHTML(s.heat)}</div></div>
   <div class="panel c7" id="wtpanel">${watchTimeHTML(s)}</div>
   <div class="panel c5"><h3>Your ratings vs IMDb</h3>${vs.n ? `<div class="small muted" style="margin-bottom:8px"><b class="score">You</b> and the <b style="color:var(--info)">IMDb audience</b> on the same ${esc(vs.n)} titles. ${vs.diff ? "You rate " + Math.abs(vs.diff) + (vs.diff > 0 ? " higher" : " lower") + " on average." : "You agree on average."}</div>
     <div class="dist" id="vsd">${vs.mine.map((m, i) => `<div class="b" data-v="${i}"><div class="pair"><i style="height:${Math.round(m / vmax * 110)}px"></i><i class="imdb" style="height:${Math.round(vs.imdb[i] / vmax * 110)}px"></i></div><span>${i + 1}</span></div>`).join("")}</div>` : '<div class="small muted">Rate some titles to compare your taste with the IMDb audience.</div>'}</div>
   <div class="panel c6 gpanel"><h3>Genres</h3><div class="small muted" style="margin-bottom:6px">How much you watch them, and how you rate them</div>
     ${s.genres.map(g => `<div class="gbar"><span title="${esc(g.name)}">${esc(g.name)}</span><span class="tr"><i style="width:${Math.round(g.n / gmax * 100)}%"></i></span><span class="muted">${esc(g.n)}</span><span class="av">${g.avg != null ? g.avg : ""}</span></div>`).join("") || '<div class="small muted">No genres yet.</div>'}</div>
   <div class="panel c6"><h3>Your watching habits</h3><div class="small muted">When you press play${hb.precise ? "" : " (approximate: only the last watch dates are known)"}</div>
     <div class="pod2" style="margin-top:10px">${parts.map(p => `<div style="flex-grow:${esc(p.w)};background:${PODC[p.name]};${p.name === "Morning" ? "color:var(--text)" : ""}" title="${esc(p.name)}: ${esc(p.n)} plays">${pctText(p)}</div>`).join("")}</div>
     <div class="podl2">${parts.map(p => `<span style="flex-grow:${esc(p.w)}"><b>${p.name === "Night" ? "Night owl" : p.name}</b>${PODL[p.name]}</span>`).join("")}</div>
     <div class="quip">${habitQuip(hb)}</div>
     ${habitBars(hb)}${statsServersLine(s)}</div>
   <div class="panel c7"><div class="row" style="justify-content:space-between"><h3 style="margin:0">Top rated ${s.period === "all" ? "of all time" : "this year"}</h3><span class="small muted">${s.top_rated.length} titles</span></div>
     ${s.top_rated.length ? `<div style="margin-top:12px">${rowHTML(s.top_rated.map(t => card(Object.assign({ level: "movie" }, t, { my_rating: null }), "your " + fmtN(t.score), { noRating: true })).join(""), "strip trow")}</div>` : '<div class="small muted">Rate what you watch to see your favourites here.</div>'}
     ${s.lowest.length ? `<h3 style="margin:22px 0 12px">Lowest rated ${s.period === "all" ? "of all time" : "this year"}</h3><div class="lowgrid" id="lowg"></div>` : ""}</div>
   <div class="panel c5 rhab"><h3>Review habits</h3>
     ${habitRings(rh, k)}
     <div class="hstats h4"><div><b>${esc(rh.count)}</b><small>reviews</small></div><div><b>${rh.words.toLocaleString()}</b><small>words</small></div><div><b>${rh.avg_len.toLocaleString()}</b><small>avg characters</small></div>
       <div title="Average time from watching a title to reviewing it"><b>${rh.delay == null ? "–" : rh.delay < 1 ? "same day" : rh.delay < 60 ? plural(Math.round(rh.delay), "day") : plural(Math.round(rh.delay / 30), "month")}</b><small>to review</small></div></div></div>
   <div class="panel c6 eqh"><h3>Hot takes</h3><div class="small muted" style="margin-bottom:6px">Where you disagree most with the IMDb audience</div>
     ${s.hot_takes.length ? `<div class="takewin" id="takes" style="${s.hot_takes.length < 6 ? "height:auto" : ""}"><div class="takelist">${s.hot_takes.slice(0, 6).map(takeHTML).join("")}</div></div>` : '<div class="small muted">No big disagreements: you and the IMDb audience mostly agree.</div>'}</div>
   <div class="panel c6 eqh ppl" id="ppl"></div>
   ${(s.about || []).length ? `<div class="panel aboutp" id="aboutp"><div class="row" style="justify-content:space-between"><h3 style="margin:0">About you</h3><span class="small muted">Curiosities, always in a new combination · point at them to pause</span></div>
     <div class="cur" id="cur"></div></div>` : ""}
  </div>`}`;
  $("speriod").onclick = e => { const c = e.target.closest("[data-p]"); if (c) { pillShut(); statPeriod = c.dataset.p; viewStats(); } };
  if ($("suser")) $("suser").onclick = e => { const c = e.target.closest("[data-who]"); if (c) { pillShut(); hideTip(); statUser = c.dataset.who; viewStats(); } };
  if (empty) return;
  syncArrows(page);
  // review habits: a ring and its line in the legend light up together
  if ($("hring")) {
    const hr = $("hring");
    hr.onmouseover = e => {
      const t = e.target.closest("[data-hi]"), i = t ? t.dataset.hi : null;
      hr.classList.toggle("hov", i != null);
      hr.querySelectorAll("[data-hi]").forEach(x => x.classList.toggle("hl", x.dataset.hi === i));
    };
    hr.onmouseleave = () => { hr.classList.remove("hov"); hr.querySelectorAll(".hl").forEach(x => x.classList.remove("hl")); };
  }
  peopleBox(s);   // statsplus.js
  // tooltips
  const heat = $("heat");
  heat.onmouseover = e => {
    const c = e.target.closest("[data-i],[data-k]"); if (!c) { hideTip(); return; }
    const d = c.dataset.i !== undefined ? s.heat.days[Number(c.dataset.i)] : { d: c.dataset.k, m: 0, s: 0, t: [] };
    const what = [d.m ? plural(d.m, "movie") : "", d.s ? plural(d.s, "show") : ""].filter(Boolean).join(" · ") || (d.d > s.today ? "Still to come" : "Nothing watched");
    showTip(c, `<b>${esc(parseDay(d.d).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric" }))}</b>${esc(what)}${d.t.length ? `<ul>${d.t.map(t => `<li>${esc(t)}</li>`).join("")}</ul>` : ""}`);
  };
  heat.onmouseleave = hideTip;
  if ($("wtpanel")) wireWatchTime(s, $("wtpanel"));   // watchchart.js (0.8.10)
  if ($("vsd")) {
    $("vsd").onmouseover = e => {
      const b = e.target.closest("[data-v]"); if (!b) { hideTip(); return; }
      const i = Number(b.dataset.v);
      showTip(b, `<b>Rated ${i + 1}</b><ul><li>By you: ${plural(vs.mine[i], "title")}</li><li>By the IMDb audience: ${plural(vs.imdb[i], "title")}</li></ul>`);
    };
    $("vsd").onmouseleave = hideTip;
  }
  // About you: two cards per group; one card at a time changes, never back before the others of its group were shown
  if ($("cur")) {
    const groups = [...new Set(s.about.map(c => c.group))];
    const pool = {}, shown = {};
    groups.forEach(g => { pool[g] = shuffle(s.about.filter(c => c.group === g)); shown[g] = pool[g].splice(0, 2); });
    const cardHTML = c => `<div class="curc" title="${esc(c.title + " · " + c.text)}"><span class="ic">${esc(c.icon)}</span><span class="tx"><b>${esc(c.title)}</b><small>${esc(c.text)}</small></span></div>`;
    $("cur").innerHTML = groups.map(g => `<div class="curg"><h5>${esc(g)}</h5>${shown[g].map(cardHTML).join("")}</div>`).join("");
    let paused = false, last = "";
    // 0.8.9: only a card under the mouse stops the changes (over the rest of the box they go on)
    $("cur").onmouseover = e => { paused = !!e.target.closest(".curc"); }; $("cur").onmouseleave = () => { paused = false; };
    const slots = groups.flatMap((g, gi) => shown[g].map((_, k) => [g, gi, k]));
    if (s.about.length > slots.length) statTimers.push(setInterval(() => {
      if (paused || document.hidden) return;
      const free = slots.filter(([g, , k]) => g + k !== last && (pool[g].length || s.about.filter(c => c.group === g).length > shown[g].length));
      if (!free.length) return;
      const [g, gi, k] = free[Math.floor(Math.random() * free.length)];
      last = g + k;
      if (!pool[g].length) pool[g] = shuffle(s.about.filter(c => c.group === g && !shown[g].includes(c)));
      if (!pool[g].length) return;
      const el = $("cur") && $("cur").children[gi].querySelectorAll(".curc")[k]; if (!el) return;   // 0.8.9: the page may have changed
      el.classList.add("fade");
      setTimeout(() => { shown[g][k] = pool[g].shift(); el.outerHTML = cardHTML(shown[g][k]).replace('class="curc"', 'class="curc fade"');
        requestAnimationFrame(() => requestAnimationFrame(() => { const n = $("cur") && $("cur").children[gi].querySelectorAll(".curc")[k]; if (n) n.classList.remove("fade"); })); }, 700);
    }, 6000));
  }
  // top rated forward, lowest rated backwards, in step
  autoRows(page.querySelector(".rowwrap.trow .pstrip"), null, 4500);
  wireTakes(s);   // hot takes: statsplus.js (0.8.16)
  wireLowest(s, page);   // statsplus.js (0.8.11): rebuilt when the width changes
}

/* ======================================================================
   SETTINGS
   ====================================================================== */
/* the tabs, their layout and viewSettings: settings.js (0.8.11) */
const PW_HINT = "At least 8 characters, with a number and a special character";
const sbox = () => $("sbox");
/* SETTINGS › SYSTEM (Background activity, caches, beta timings): see system.js */
function secretField(name, label, src, placeholder) {
  const badge = src === "app" ? '<span class="src ok">● Configured</span>' : src === "env" ? '<span class="src ok">● From container variable</span>' : '<span class="src dim">Not set</span>';
  return `<label class="fl">${esc(label)} ${badge}</label><div class="secret"><input type="password" data-secret="${name}" placeholder="${src ? "Enter a new value to replace it" : esc(placeholder || "Paste the key")}" autocomplete="new-password" spellcheck="false">${src === "app" ? `<button class="btn-g btn-s" data-clear="${name}" title="Remove the stored value">Remove</button>` : ""}</div>`;
}
/* 0.9.5: an address typed without http:// gets it: http for a server at home (a private IP, a plain name), https for the others */
function fullAddress(v) {
  const t = v.trim();
  if (!t || /^[a-z][a-z0-9+.-]*:\/\//i.test(t) || !/^[\w.-]+(:\d+)?(\/\S*)?$/.test(t)) return v;
  const host = t.split(/[:/]/)[0].toLowerCase();
  const home = !host.includes(".") || /^(10|127|192\.168|172\.(1[6-9]|2\d|3[01]))\./.test(host) || /\.(local|lan|home|internal)$/.test(host);
  return (home ? "http://" : "https://") + t;
}
function collect(root) {
  const values = {}, secrets = {};
  root.querySelectorAll('[data-val$="_url"]').forEach(i => { const v = fullAddress(i.value); if (v !== i.value) i.value = v; });
  root.querySelectorAll("[data-val]").forEach(i => { values[i.dataset.val] = i.value; });
  root.querySelectorAll("[data-secret]").forEach(i => { if (i.value.trim()) secrets[i.dataset.secret] = i.value; });
  return { values, secrets };
}
async function saveIntegrations(root, msgEl, then) {
  const r = await api("/api/settings/integrations", collect(root));
  msgEl.textContent = r.ok ? "Saved." : (r.msg || "Could not save");
  if (r.ok) { root.querySelectorAll("[data-secret]").forEach(i => { i.value = ""; }); if (then) then(); }
}
function wireClear(root, after) {
  root.querySelectorAll("[data-clear]").forEach(b => b.onclick = async () => {
    if (!await ask("Remove the stored value? Anything using it stops working.", "Remove", true)) return;
    if (await took("/api/settings/integrations", { clear: [b.dataset.clear] }, "Could not remove it")) after();
  });
}

/* Settings › Profile & look, Reviews, My servers, Sign-in & security: account.js (0.8.11) */
/* asks the password (and the 2FA code) again before a sensitive action; resolves to {password, code} or null */
function confirmAuth(what) {
  return new Promise(resolve => {
    modal(`<h3>Confirm it's you</h3><p class="note">${esc(what)} needs your password${esc(ME.mfa ? " and a code from your authenticator app" : "")}.</p>
      <form id="ca-form" class="form" style="max-width:none"><input type="password" id="ca-pass" placeholder="Password" autocomplete="current-password">
      ${ME.mfa ? '<input type="text" id="ca-code" placeholder="Code from the app, or a recovery code" autocomplete="one-time-code">' : ""}
      <div class="row"><span style="flex:1"></span><button type="button" class="btn-g" id="ca-no">Cancel</button><button class="btn-p" type="submit">Confirm</button></div></form>`);
    $("ca-pass").focus();
    modalCancel = () => resolve(null);
    $("ca-no").onclick = () => closeModal();
    $("ca-form").onsubmit = e => { e.preventDefault(); const r = { password: $("ca-pass").value, code: $("ca-code") ? $("ca-code").value : "" }; modalCancel = null; closeModal(); resolve(r); };
  });
}
/* modalCancel: what a window waiting for an answer does when it is closed without one (click outside, Esc, another
   window): Confirm it's you answers "cancel", so the page puts back what was being changed (0.7.3) */
let modalCancel = null;
/* ask: the app's own "are you sure?" window instead of the browser's own one (0.7.3). Resolves true for the
   button, false for Cancel or a click outside. danger: the button in the red style (deleting, removing). */
function ask(text, ok = "Continue", danger = false) {
  return new Promise(resolve => {
    modal(`<h3>Are you sure?</h3><p class="note">${esc(text)}</p>
      <div class="row" style="margin-top:14px"><span style="flex:1"></span><button type="button" class="btn-g" id="ask-no">Cancel</button><button type="button" class="${esc(danger ? "btn-d" : "btn-p")}" id="ask-ok">${esc(ok)}</button></div>`);
    modalCancel = () => resolve(false);
    $("ask-no").onclick = () => closeModal();
    $("ask-ok").onclick = () => { modalCancel = null; closeModal(); resolve(true); };
    $("ask-ok").focus();
  });
}
function modal(html) { const c = modalCancel; modalCancel = null; if (c) c(); $("modalbox").innerHTML = html; $("modal").hidden = false; }
function closeModal() { const c = modalCancel; modalCancel = null; $("modal").hidden = true; $("modalbox").innerHTML = ""; if (c) c(); }

/* setAssistant: Account › Review assistant is in assistant.js (0.7.4) */
/* setUsers: Settings › Users is in users.js (0.7.3) */

/* SETTINGS › INTEGRATIONS (tiles, drawers, Model menu): see integrations.js (0.7.4) */
/* SETTINGS › LIBRARY & SCANS (automatic scan, artwork sources with Stop / Undo, artwork cache, scan history): see libsettings.js */
/* SETTINGS › BACKUPS (daily backups, full backup, restore with a preview of what comes back): see backups.js (0.8.13) */

/* setSecurity: Settings › Security & log (checklist, sessions, master key, connection) is in secsettings.js (0.8.17) */

/* setLogs: the event log of Settings › Security & log is in secsettings.js (0.8.17) */

/* ---------------- master key notice (first sign-in of an admin) ---------------- */
/* maybeOnboard: the first sign-in (the setup, or this notice for admins from before 0.8.18) is in onboard.js (0.8.18) */
async function masterKeyModal(fromSettings) {
  const s = await api("/api/security");
  if (s.ok === false) return;
  modal(`<h3>${ico("key")} Save your master key</h3>
    <p class="note">Reviewarr encrypts the API keys you store in Settings (Plex, Tautulli, TMDB, Radarr, Sonarr, AI…) and the two-factor secrets of your users with a <b>master key</b>. It lives outside your data folder, so a copied backup or a stolen disk alone reveals nothing.</p>
    <div class="steps3"><div><i>1</i><span><b>Save it in your password manager.</b> It can be shown here <b>only once</b>.</span></div>
    <div><i>2</i><span><b>Keep it apart from your backups.</b> Full backups are locked with this key: with the key you can restore them on any server, without it nobody can open them.</span></div>
    <div><i>3</i><span><b>If you ever lose it</b> nothing important is gone: your reviews are not encrypted. You only type the API keys again, and users turn two-factor authentication on again.</span></div></div>
    ${s.key_revealed ? `<p class="note">The key was already shown on ${esc(fmtWhen(s.key_revealed_at))}.</p>` : `<div class="row"><input type="password" id="mk-pass" placeholder="Your password" style="flex:1;min-width:160px" autocomplete="current-password">${ME.mfa ? '<input type="text" id="mk-code" placeholder="2FA code" style="width:120px" autocomplete="one-time-code">' : ""}<button id="mk-show">Show key</button></div>`}
    <div id="mk-out"></div>
    <div class="row" style="margin-top:16px"><span style="flex:1"></span>${fromSettings ? "" : '<button class="btn-g" id="mk-later">Remind me later</button>'}<button class="btn-p" id="mk-ok">I saved it</button></div>`);
  if ($("mk-show")) $("mk-show").onclick = async () => {
    const r = await api("/api/security/reveal", { password: $("mk-pass").value, code: $("mk-code") ? $("mk-code").value : "" });
    if (!r.ok) { $("mk-out").innerHTML = `<div class="msg bad">${esc(r.msg)}</div>`; return; }
    $("mk-out").innerHTML = `<div class="keybox" id="mk-key">${esc(r.key)}</div><div class="row"><button id="mk-copy">Copy</button><span class="small muted">Shown only now: store it before closing this window.</span></div>`;
    $("mk-show").disabled = true;
    $("mk-copy").onclick = () => copy(r.key, "Master key");
  };
  if ($("mk-later")) $("mk-later").onclick = () => { sessionStorage.setItem("rv.later", "1"); closeModal(); };
  $("mk-ok").onclick = async () => { if (!await took("/api/security/ack", {})) return; ME.onboard = false; closeModal(); if (fromSettings) { const l = $("logpart"); if (l) l.remove(); setSecurityLog(); } };
}

/* HELP: see help.js */

/* ======================================================================
   FOLLOW, NOTIFICATIONS, SOON IN THEATERS
   ====================================================================== */
const BELL = '<svg viewBox="0 0 24 24" aria-hidden="true"><use href="#i-bell"/></svg>';
function followBtn(f, small) {
  const data = esc(JSON.stringify({ kind: f.kind, tmdb: f.tmdb || "", imdb: f.imdb || "", key: f.key || "", title: f.title || "", year: f.year || "", poster: f.poster || "" }));
  const what = f.kind === "movie" ? "when it comes out" : "for new episodes";
  const tip = f.on ? "Following: you get notified " + what + ". Click to stop." : "Follow: get notified " + what;
  if (small) return `<span class="fbell sm ${esc(f.on ? "on" : "")}" role="button" tabindex="0" data-follow="${data}" title="${esc(tip)}" aria-pressed="${!!f.on}">${BELL}</span>`;
  return `<button type="button" class="fbell ${esc(f.on ? "on" : "")}" data-follow="${data}" data-label="${esc(f.label || "")}" title="${esc(tip)}" aria-pressed="${!!f.on}">${BELL}<span>${esc(f.on ? "Following" : "Follow")}${f.label ? " " + esc(f.label) : ""}</span></button>`;
}
async function toggleFollow(el) {
  const d = JSON.parse(el.dataset.follow), on = !el.classList.contains("on");
  const r = await api("/api/follow", Object.assign({}, d, { on }));
  if (!r.ok) { toast(r.msg || "Could not change it", true); return; }
  document.querySelectorAll("[data-follow]").forEach(b => {
    const x = JSON.parse(b.dataset.follow);
    const same = x.kind === d.kind && ((d.tmdb && String(x.tmdb) === String(d.tmdb)) || (d.imdb && x.imdb === d.imdb) || (d.key && x.key === d.key));
    if (!same) return;
    b.classList.toggle("on", on); b.setAttribute("aria-pressed", on);
    const box = b.closest(".thc"); if (box) box.classList.toggle("fol", on);   // Soon in theaters: the card border follows
    const s = b.querySelector("span"); if (s) s.textContent = (on ? "Following" : "Follow") + (b.dataset.label ? " " + b.dataset.label : "");
  });
  toast(on ? "Following " + d.title + ". You will get a notification." : "You stopped following " + d.title);
}
document.addEventListener("click", e => {
  const b = e.target.closest("[data-follow]"); if (!b) return;
  e.preventDefault(); e.stopPropagation(); toggleFollow(b);
}, true);
document.addEventListener("keydown", e => {
  const b = e.target.closest && e.target.closest("span[data-follow]");
  if (b && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); toggleFollow(b); }
});

/* Soon in theaters */
let thTimer = null;
const countryName = c => (COUNTRIES.find(x => x[0] === c) || [c, c])[1];
function daysText(n) { return n === 0 ? "Today" : n === 1 ? "Tomorrow" : n < 14 ? "in " + n + " days" : "in " + Math.round(n / 7) + " weeks"; }
async function viewTheaters() {
  clearTimeout(thTimer);
  const j = await pageApi("/api/theaters");
  if (notRead(j.items, j)) return;
  const filt = pref("thFilter", "all");
  const items = (j.items || []).filter(m => filt !== "following" || m.followed);
  const where = j.region ? "in " + countryName(j.region) : "worldwide (original release)";
  const months = {};
  items.forEach(m => { const k = m.date.slice(0, 7); (months[k] = months[k] || []).push(m); });
  const cardOf = m => {
    // in the library: its page; 0.8.9: any other movie opens the page of a title outside the library, as from Discover
    // (its crumb leads back to Soon in theaters)
    const href = m.key ? "#/title/" + encodeURIComponent(m.key) : m.tmdb ? "#/title/" + encodeURIComponent("tmdb:movie:" + m.tmdb) : "";
    const wrap = (inner, cls) => href ? `<a class="${cls}" href="${href}">${inner}</a>` : `<div class="${cls}">${inner}</div>`;
    // fixed places: bell + state on the first line, IMDb + Trailer on the second (an empty place when missing)
    const ext = (m.imdb ? `<a class="btn btn-s thx" href="https://www.imdb.com/title/${esc(m.imdb)}/" target="_blank" rel="noopener noreferrer" title="Open on IMDb">IMDb ↗</a>` : '<span class="thx ghost"></span>') +
      (YT_ID.test(m.trailer || "") ? `<button type="button" class="btn btn-s thx" data-trailer="${esc(m.trailer)}" data-talt="${esc((m.trailer_alt || []).filter(x => YT_ID.test(x)).join(","))}" data-tt="${esc(m.title)}" data-timdb="${esc(m.imdb || "")}"
        data-timg="${esc(m.poster ? "/api/tmdb-img?p=" + encodeURIComponent(m.poster) : "")}" title="Official trailer, original language">${ico("play")} Trailer</button>` : '<span class="thx ghost"></span>');
    const logo = SVC_ICONS.includes("radarr") ? `<img src="/static/icons/radarr.svg?v=${esc(VERSION)}" alt="">` : "";
    const state = m.key ? `<span class="tstate ok">✓ In library</span>` : m.in_radarr ? `<span class="tstate ok">${logo}✓ In Radarr</span>`
      : j.can_add ? `<button class="btn-s radd tstate" data-radd="${esc(m.tmdb)}" data-t="${esc(m.title)}">${logo}Add to Radarr</button>` : '<span class="tstate ghost"></span>';
    return `<div class="thc ${esc(m.followed ? "fol" : "")} ${esc(href ? "open" : "")}">
      ${wrap(`${poster(m.poster ? "/api/tmdb-img?p=" + encodeURIComponent(m.poster) : m.art || "", m.title)}<span class="cd ${m.days <= 7 ? "hot" : ""}">${daysText(m.days)}</span>`, "thp")}
      <div class="tht">${wrap(`<b title="${esc(m.title)}">${esc(m.title)}</b>`, "thn")}<small>${esc(parseDay(m.date).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" }))}${m.genres.length ? " · " + esc(m.genres.slice(0, 2).join(", ")) : ""}</small>
      <div class="thb">${followBtn({ kind: "movie", tmdb: m.tmdb, title: m.title, year: m.year, poster: m.poster, on: m.followed }, true)}${state}<div class="thb2">${ext}</div></div></div>
      ${m.overview ? `<div class="tho">${esc(m.overview)}</div>` : ""}</div>`; };
  page.innerHTML = `<h1 class="h1">Soon in theaters</h1><p class="sub">${j.source === "radarr" ? "Movies opening in cinemas in the next three months"
      : `Movies opening in cinemas ${esc(where)} in the next three months · <a class="score" href="#/settings/look">change country</a>`}</p>
    ${!j.enabled ? needBox("Soon in theaters", "tmdb", "Cinema dates come from TMDB.")
      : j.source === "radarr" ? needBox("Soon in theaters", "tmdb", "This is a light version: only the movies already in your Radarr. With TMDB you see everything that opens in your country.", "This page is better with TMDB") : ""}
    ${j.error ? `<div class="banner"><b>${esc(j.source === "radarr" ? "Radarr" : "TMDB")}</b><span class="muted">${esc(j.error)}</span>${checkBtn(j.source === "radarr" ? "radarr" : "tmdb")}</div>` : ""}
    ${!j.enabled ? "" : `<div class="bar"><div class="chips" id="thf">${[["all", "All"], ["following", "Following"]].map(([k, l]) => `<span class="chip ${filt === k ? "on" : ""}" data-k="${k}">${l}<b>${k === "all" ? (j.items || []).length : (j.items || []).filter(m => m.followed).length}</b></span>`).join("")}</div>
      <span class="sp"></span><span class="small muted">Tap the bell to get a notification before it opens.</span></div>`}
    ${!j.enabled ? "" : j.building && !(j.items || []).length ? `<div class="empty"><span class="spin"></span> Gathering what is coming to cinemas ${esc(where)}… the first time takes a minute.</div>`
      : !items.length ? `<div class="empty">${filt === "following" ? "You are not following any of these yet." : "Nothing found for the next three months."}</div>`
      : Object.keys(months).sort().map(k => `<h3 class="thm">${esc(parseDay(k + "-01").toLocaleDateString(undefined, { month: "long", year: "numeric" }))}<small>${plural(months[k].length, "movie")}</small></h3>
        <div class="thgrid">${months[k].map(cardOf).join("")}</div>`).join("")}`;
  if ($("thf")) $("thf").onclick = e => { const c = e.target.closest("[data-k]"); if (c) { setPref("thFilter", c.dataset.k); viewTheaters(); } };
  page.querySelectorAll("[data-radd]").forEach(b => { b.onclick = () => addToRadarr(Number(b.dataset.radd), b.dataset.t, b); });
  if (j.building) thTimer = setTimeout(() => { if (current === "theaters") viewTheaters(); }, 3000);
}

function addToRadarr(tmdb, title) { return addToArr("radarr", { id: tmdb, title }); }
/* add to Radarr or Sonarr: with the id when known, otherwise after picking the right title from their own search */
async function addToArr(app, x) {
  const NAME = { radarr: "Radarr", sonarr: "Sonarr" }[app];
  const o = await api("/api/" + app + "/options");
  if (!o.ok) { toast(o.msg || NAME + " cannot be reached", true); return; }
  const prof = o.profiles.some(p => p.id === o.profile) ? o.profile : (o.profiles[0] || {}).id;
  const root = o.roots.some(r => r.path === o.root) ? o.root : (o.roots[0] || {}).path;
  const gb = n => n ? " (" + Math.round(n / 1e9).toLocaleString() + " GB free)" : "";
  let chosen = x.id || null;
  modal(`<div class="raw"></div><h3 style="margin-top:0">Add to ${NAME}</h3><p class="note"><b>${esc(x.title)}</b> will be added to ${NAME}, monitored${app === "sonarr" ? " (all seasons" + (x.anime ? ", as an anime series" : "") + ")" : ""}.</p>
    ${chosen ? "" : `<div class="form"><label class="fl">Which one?</label><div class="row"><input type="search" id="ra-q" value="${esc(x.term || x.title)}" style="flex:1"><button id="ra-go">Search</button></div><div id="ra-res" class="mfres"></div></div>`}
    <div class="form"><label class="fl">Quality profile</label><select id="ra-p">${o.profiles.map(p => `<option value="${esc(p.id)}" ${p.id === prof ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select>
    <label class="fl">Root folder</label><select id="ra-r">${o.roots.map(r => `<option value="${esc(r.path)}" ${r.path === root ? "selected" : ""}>${esc(r.path + gb(r.free))}</option>`).join("")}</select>
    <label class="row small"><input type="checkbox" id="ra-s" ${esc(o.search ? "checked" : "")}> Start searching now</label>
    <div class="row"><button class="btn-p" id="ra-ok" ${esc(chosen ? "" : "disabled")}>Add</button><button class="btn-g" id="ra-no">Cancel</button></div><div class="msg" id="ra-msg"></div></div>`);
  if (!chosen) {
    const search = async () => {
      $("ra-res").innerHTML = '<div class="small muted">Searching…</div>';
      const r = await api("/api/" + app + "/lookup?term=" + encodeURIComponent($("ra-q").value));
      if (!r.ok) { $("ra-res").innerHTML = `<div class="small bad">${esc(r.msg || "Search failed")}</div>`; return; }
      // each result with its description; a long one opens with More (smoothly), without choosing the title
      $("ra-res").innerHTML = r.results.length ? r.results.map(y => { const txt = [y.network, y.overview].filter(Boolean).join(" · ");
        return `<button type="button" class="mfr ra" data-id="${esc(y.id)}" ${esc(y.have ? "disabled" : "")}><b>${esc(y.title)}${y.year ? " (" + esc(y.year) + ")" : ""}</b><small class="raov">${y.have ? "Already in " + NAME : esc(txt)}</small>${!y.have && txt.length > 220 ? '<span class="ramore">More</span>' : ""}</button>`; }).join("")
        : '<div class="small muted">Nothing found: try another title.</div>';
    };
    $("ra-go").onclick = search; $("ra-q").onkeydown = e => { if (e.key === "Enter") search(); };
    $("ra-res").onclick = e => {
      const m = e.target.closest(".ramore");
      if (m) { const b = m.closest(".mfr"), ov = b.querySelector(".raov"), open = !b.classList.contains("open");
        ov.style.maxHeight = (open ? ov.scrollHeight : 58) + "px"; b.classList.toggle("open", open); m.textContent = open ? "Less" : "More"; return; }
      const b = e.target.closest("[data-id]"); if (!b || b.disabled) return; chosen = Number(b.dataset.id);
      $("ra-res").querySelectorAll(".mfr").forEach(z => z.classList.toggle("on", z === b)); $("ra-ok").disabled = false; };
    search();
  }
  $("ra-no").onclick = closeModal;
  $("ra-ok").onclick = async () => {
    $("ra-ok").disabled = true;
    const r = await api("/api/" + app + "/add", { id: chosen, profile: Number($("ra-p").value), root: $("ra-r").value, search: $("ra-s").checked, anime: !!x.anime });
    if (!r.ok) { $("ra-msg").textContent = r.msg || "Could not add it"; $("ra-ok").disabled = false; return; }
    closeModal(); toast(r.title + " added to " + NAME);
    route();
  };
}

/* cover size: only the layout changes (the same cached pictures are scaled), remembered per device; the lowest end really is the smallest */
function sizeSlider() {
  const v = Math.min(170, Math.max(50, pref("coverSize", 100)));
  return `<label class="csize" title="Cover size">Size<input type="range" id="lsize" min="50" max="170" step="5" value="${v}" style="--p:${(v - 50) / 120}"></label>`;
}
function wireSize() {
  page.classList.toggle("two", pref("coverSize", null) == null);   // 0.9.6: on a phone two columns, until the slider is used
  page.style.setProperty("--csz", Math.min(170, Math.max(50, pref("coverSize", 100))) / 100);
  if ($("lsize")) $("lsize").oninput = e => { const v = Number(e.target.value); e.target.style.setProperty("--p", (v - 50) / 120); page.style.setProperty("--csz", v / 100); setPref("coverSize", v); page.classList.remove("two"); };
}

/* MOVIES › COLLECTIONS, ANIME › FRANCHISES (the list): see collections.js (0.9.5) */
/* TIMELINE / FRANCHISE PAGE (viewCollection, Replay your journey): see timeline.js (0.8.16) */

/* SPOTLIGHT (Lists, Headlines, the reader): see spotlight.js (0.8.7) */
/* FOLLOWING (timeline, release steps, mute): see following.js (0.8.11) */

/* Settings › Notifications */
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
  if (NOTIF.login) return;
  renderNotifications();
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
  $("ch-test").onclick = async () => { $("ch-res").textContent = "Sending…"; $("ch-res").className = "tmsg"; const r = await api("/api/notify/test", { kind: chKind, fields: fields() }); res(r.ok, r.ok ? "Sent: check that it arrived" : r.msg); };
  $("ch-save").onclick = async () => {
    const r = await api("/api/notify/channels", { kind: chKind, name: $("ch-name").value, fields: fields() });
    if (!r.ok) { res(false, r.msg); return; }
    const f = $("ch-icon-file") && $("ch-icon-file").files[0];
    if (f) { const u = await uploadIcon(r.id, f); if (!u.ok) toast("Channel saved, but the icon was not: " + u.msg, true); }
    NOTIF = await api("/api/notify"); renderNotifications(); toast("Channel saved");
  };
  sbox().onclick = async e => {
    const t = e.target.closest("[data-test]"), d = e.target.closest("[data-del]");
    if (t) { t.disabled = true; const r = await api("/api/notify/test", { id: Number(t.dataset.test) }); toast(r.ok ? "Test sent" : r.msg || "Sending failed", !r.ok); NOTIF = await api("/api/notify"); renderNotifications(); }
    if (d && await ask("Remove this channel? Its address is deleted.", "Remove", true)) { const r = await api("/api/notify/channels/delete", { id: Number(d.dataset.del) }); if (r.ok) { NOTIF = await api("/api/notify"); renderNotifications(); } }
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
    if (en) api("/api/notify/channels/enable", { id: Number(en.dataset.en), on: en.checked }).then(r => { if (r.ok) NOTIF.channels = r.channels; else toast(r.msg || "Could not change it", true); renderNotifications(); });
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
/* a picture is always drawn again before it leaves: only what is seen, none of the data a photo carries (place, camera) */
async function redraw(file, side, type = "image/png") {
  try {
    const b = await createImageBitmap(file), z = Math.min(1, side / Math.max(b.width, b.height)), c = document.createElement("canvas");
    c.width = Math.max(1, Math.round(b.width * z)); c.height = Math.max(1, Math.round(b.height * z));
    c.getContext("2d").drawImage(b, 0, 0, c.width, c.height);
    return await new Promise(r => c.toBlob(r, type));
  } catch (x) { return null; }   // not a picture
}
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
    closeModal(); NOTIF.channels = r.channels; renderNotifications(); toast("Icon saved");
  };
}
async function saveRules(part) {
  const r = await api("/api/notify/rules", { rules: part });
  if (!r.ok) { toast(r.msg || "Could not save", true); return; }
  NOTIF.rules = r.rules; renderNotifications(); toast("Saved");
}

/* SEARCH PALETTE (Ctrl+K): see palette.js (moved out in 0.8.2, loaded after this file) */

/* ---------------- boot ---------------- */
(async () => {
  const a = await refreshAuth();
  // the scripts after this one are needed too: a quick answer came before them, and the sign-in box stayed empty
  if (document.readyState === "loading") await new Promise(go => document.addEventListener("DOMContentLoaded", go, { once: true }));
  if (a.setup) { showSetup(a.setup_open ? a.setup_minutes : 0, a.code_only); return; }
  if (!a.user) { showLogin(); return; }
  if (a.must_change) { showMustChange(); return; }
  await loadPrefs(); setAvatar();
  await poll();
  await route();
  pollNotices();
  maybeOnboard();
  diaryAhead();   // diary.js
})();
