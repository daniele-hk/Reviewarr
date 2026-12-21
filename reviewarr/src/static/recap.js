/* ======================================================================
   THE YEAR IN REVIEW (0.9.1)
   This small file is always loaded: the box on Home (25 December to 7 January), the button in the Diary and the route
   #/recap/2026. The show itself (recapshow.js, recapcard.js, recap.css, and the Diary's drawings and fonts) is loaded
   only when a year is opened.
   ====================================================================== */
"use strict";
const RECAP_V = (document.currentScript.src.split("?")[1] || "") + "&r=2";   // r: raised when those files change within a version
let recapReady = null, recapFrom = "#/home";   // where the close button leads back to
/* Home, in the free place beside the greeting */
function recapBox(r) {
  if (!r) return "";
  return `<a class="rcbox" href="#/recap/${esc(r.year)}"><span class="yr">${esc(r.year)}</span><span class="tx"><b>Your year is ready</b><small>${esc(r.line)}</small></span><span class="go">Watch it</span></a>`;
}
/* the Diary's bar: the latest year that can be told (the others are chosen on its first page) */
const recapButton = years => Array.isArray(years) && years.length ? `<a class="btn" href="#/recap/${esc(years[0])}" title="Your years, told in a dozen pages">Year in review</a>` : "";
window.addEventListener("hashchange", e => {
  const was = (e.oldURL.split("#")[1] || ""), now = location.hash;
  if (/^#\/recap\//.test(now) && !/^\/(recap|title|ref|person)\//.test(was)) recapFrom = "#" + (was || "/home");
});
function recapLoad() {
  if (recapReady) return recapReady;
  const add = (tag, set) => new Promise((ok, no) => { const e = document.createElement(tag); set(e); e.onload = ok; e.onerror = no; document.head.appendChild(e); });
  recapReady = (async () => {
    const css = add("link", e => { e.rel = "stylesheet"; e.href = "/static/recap.css?" + RECAP_V; });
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
  leaveHook = RC.open(j, house && house.ok ? house : null);
}
