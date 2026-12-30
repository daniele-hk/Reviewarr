/* ======================================================================
   THE YEAR IN REVIEW (0.9.1)
   This small file is always loaded: the box on Home (24 December to 7 January), the button in the Diary and the route
   #/recap/2026. The show itself (recapshow.js, recapcard.js, recap.css, and the Diary's drawings and fonts) is loaded
   only when a year is opened.
   ====================================================================== */
"use strict";
const RECAP_V = (document.currentScript.src.split("?")[1] || "") + "&r=4";   // r: raised when those files change within a version
let recapReady = null, recapFrom = "#/home";   // where the close button leads back to
/* Home, in the free place beside the greeting */
function recapBox(r) {
  if (!r) return "";
  return `<div class="rcwrap" id="rcwrap"><a class="rcbox" href="#/recap/${esc(r.year)}"><span class="yr">${esc(r.year)}</span><span class="tx"><b>Your year is ready</b><small>${esc(r.line)}</small></span><span class="go">Watch it</span></a><button type="button" class="rcx" data-y="${esc(r.year)}" title="Take it off Home" aria-label="Take it off Home">✕</button></div>`;
}
/* 0.9.6 the ✕: off Home for this year, on every device, and where to find it again */
document.addEventListener("click", async e => {
  const x = e.target.closest(".rcx"); if (!x) return;
  x.disabled = true;
  const r = await api("/api/me/prefs", { recap_closed: Number(x.dataset.y) });
  if (!r.ok) { x.disabled = false; toast(r.msg || "Could not save", true); return; }
  if ($("rcwrap")) $("rcwrap").remove();
  modal(`<h3>Your year is not lost</h3><p class="note">Watch it again whenever you like: it is in the <b>Diary</b>, under <b>Year in review</b>.</p>
    <div class="row" style="margin-top:14px"><span style="flex:1"></span><button type="button" class="btn-g" id="rcx-d">Open the Diary</button><button type="button" class="btn-p" id="rcx-ok">OK</button></div>`);
  $("rcx-d").onclick = () => { closeModal(); go("diary"); };
  $("rcx-ok").onclick = closeModal;
  $("rcx-ok").focus();
});
/* the Diary's bar: every year that can be told (0.9.6: only here, the show itself tells one year). The menu opens and
   closes like the ones of the title page (titlebuttons.js) */
function recapButton(years) {
  if (!Array.isArray(years) || !years.length) return "";
  if (years.length === 1) return `<a class="btn" href="#/recap/${esc(years[0])}" title="Your year, told in a dozen pages">Year in review</a>`;
  return `<span class="rsplit ssplit rcyears"><button type="button" class="btn caret" aria-haspopup="menu" aria-expanded="false" title="Your years, told in a dozen pages">Year in review ▾</button>
    <span class="rmenu" hidden>${years.map(y => `<a href="#/recap/${esc(y)}">${esc(y)}</a>`).join("")}</span></span>`;
}
window.addEventListener("hashchange", e => {
  const was = (e.oldURL.split("#")[1] || ""), now = location.hash;
  if (/^#\/recap\//.test(now) && !/^\/(recap|title|ref|person)\//.test(was)) recapFrom = "#" + (was || "/home");
});
/* 0.9.9: the style of the show is on only while the show is: its short names also match pieces of other pages (the names
   of the themes in Settings moved to the right once a year had been watched) */
let recapSheet = null;
const recapStyle = on => { if (recapSheet) recapSheet.disabled = !on; };
function recapLoad() {
  if (recapReady) return recapReady;
  const add = (tag, set) => new Promise((ok, no) => { const e = document.createElement(tag); set(e); e.onload = ok; e.onerror = no; document.head.appendChild(e); });
  recapReady = (async () => {
    let link;
    const css = add("link", e => { link = e; e.rel = "stylesheet"; e.href = "/static/recap.css?" + RECAP_V; }).then(() => { recapSheet = link.sheet; recapStyle(false); });
    await diaryLoad();   // diary.js: the pages of the Diary are drawn by the Diary; its fonts too
    for (const f of ["recapcard", "recapposter", "recapshow"]) await add("script", e => { e.src = "/static/" + f + ".js?" + RECAP_V; });
    await css;
  })();
  recapReady.catch(() => { recapReady = null; });
  return recapReady;
}
async function viewRecap(arg) {
  const year = /^\d{4}$/.test(arg || "") ? arg : "", sorry = t => { page.innerHTML = `<div class="h1">Year in review</div><div class="empty">${esc(t)}</div>`; };
  if (!year) { location.replace("#/diary"); return; }
  const [j] = await Promise.all([api("/api/recap?year=" + year), recapLoad().catch(() => null)]);
  if (j.login || current !== "recap/" + year) return;   // already somewhere else
  if (!j.ok) { sorry(j.msg || "Your year could not be read. Try again in a moment."); return; }
  if (!window.RC) { sorry("The page could not be loaded. Check your connection and try again."); return; }
  const house = isAdmin() ? await api("/api/recap/house?year=" + year) : null;
  if (current !== "recap/" + year) return;   // already somewhere else
  page.innerHTML = "";
  recapStyle(true);
  const close = RC.open(j, house && house.ok ? house : null);
  leaveHook = async () => { try { await close(); } finally { recapStyle(false); } };
}
