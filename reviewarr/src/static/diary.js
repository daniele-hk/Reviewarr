/* ======================================================================
   THE DIARY (0.9.0)
   This small file is always loaded; the drawings, the book and the Arrange tools (diary*.js, diary.css, the fonts) are
   loaded only the first time the Diary is opened. Order matters: each one uses window.DY filled by those before it.
   ====================================================================== */
"use strict";
const DIARY_V = (document.currentScript.src.split("?")[1] || "") + "&r=13";   // the same ?v= as the page gave this file; r: raised when these files change within a version (Ctrl+F5 does not reach them)
const DIARY_FILES = ["diarystickers", "diarythemes", "diarypieces", "diarycards", "diarypage", "diaryzoom", "diarybook", "diaryedit"];
let diaryReady = null;
function diaryLoad() {
  if (diaryReady) return diaryReady;
  const add = (tag, set) => new Promise((ok, no) => { const e = document.createElement(tag); set(e); e.onload = ok; e.onerror = no; document.head.appendChild(e); });
  diaryReady = (async () => {
    const css = add("link", e => { e.rel = "stylesheet"; e.href = "/static/diary.css?" + DIARY_V; });
    for (const f of DIARY_FILES) await add("script", e => { e.src = "/static/" + f + ".js?" + DIARY_V; });
    await css;
    const fonts = Object.values(DY.FONTS).map(f => document.fonts.load(f[1] + ' 20px "' + f[0] + '"'));
    await Promise.race([Promise.allSettled(fonts), new Promise(r => setTimeout(r, 4000))]);   // the pieces are measured with their own fonts
  })();
  diaryReady.catch(() => { diaryReady = null; });
  return diaryReady;
}
/* #/diary, #/diary/2026-12-15 (that day), #/diary/2026-12 (all the pages of a month) */
async function viewDiary(at) {
  const was = current, still = () => current === was;   // left while it loads: the next page is not drawn over
  try { await diaryLoad(); } catch (e) { if (still()) page.innerHTML = '<div class="h1">Diary</div><div class="empty">The Diary could not be loaded. Check your connection and reload the page.</div>'; return; }
  if (still()) await DY.view(at || "", still);
}
/* 0.9.5: a few seconds after the app is opened the last pages are prepared in the background, whatever page is on screen,
   so the Diary opens at once. Not on a connection that saves data. */
function diaryAhead() {
  if ((navigator.connection || {}).saveData) return;
  setTimeout(async () => {
    if (current.startsWith("diary")) return;
    try { await diaryLoad(); await DY.prepare(); } catch (e) { /* the Diary loads when it is opened */ }
  }, 6000);
}
