/* ======================================================================
   THE BACK BUTTON OF THE PHONE (0.9.5): with a window or a panel open it closes that, and the page stays.
   How: when something opens, a marked step with the same address goes on the browser's history; Back uses that step up
   and lands here. Closed in any other way, the step stays and is used again by the next window, or skipped by the next
   Back (nothing goes back by itself, so a link pressed in a window is never undone).
   0.9.9, the computer: Back changes the page, and the windows and menus that belonged to the one left close with it.
   Loads after the files of the windows; their own functions close them. The computer keeps the browser's Back.
   ====================================================================== */
"use strict";
(() => {
  /* topmost first: is it open, what closes it. The key and the recovery codes are shown once: only their own button closes them */
  const shownOnce = () => $("modalbox").querySelector("#mk-ok,#mc-ok");
  const LAYERS = [
    [() => document.querySelector(".theatre.open:not(.closing)"), () => Theatre.close()],
    [() => !$("modal").hidden, () => { if (!shownOnce()) closeModal(); }],
    [() => $("lfveil"), () => lfClose()],
    [() => $("maveil"), () => maClose()],
    [() => !$("pal").hidden, () => closePal()],
    [() => $("hrov"), () => closeReader()],
    [() => document.querySelector(".rpsumbg"), () => stopReplay()],
    [() => rqPopEl, () => rqPopClose()],
    [() => $("ny-wpop"), () => nyWatchClose()],
    [() => $("npanel") && !$("npanel").hidden, () => closeBell()],
    [() => $("sheet").classList.contains("open") || !$("libpop").hidden, () => closeSheet()],
    [() => LP.open && $("lpsheet"), () => lpClose()],
    [() => document.querySelector(".dystage.dyzoom"), () => DY.zoom.off(true)],   // the enlarged page of the Diary
  ];
  const phone = () => DEVICE === "mobile" || lpOn();
  const top = () => LAYERS.find(l => l[0]());
  const marked = () => !!(history.state && history.state.layer);
  let on = marked(), at = location.hash;   // on: the marked step is the current one; at: the page it belongs to
  function look() {
    if (on || !phone() || !top()) return;
    history.pushState({ layer: 1 }, ""); on = true; at = location.hash;
  }
  window.addEventListener("popstate", () => {
    const was = on; on = marked();
    if (!was || on || location.hash !== at) return;   // another page, or forward again
    const l = top();
    if (l) { l[1](); look(); }
    else history.back();   // the window was already closed: the step is skipped, Back does what it always does
  });
  window.addEventListener("hashchange", () => { on = marked(); });
  if (window.navigation) navigation.addEventListener("navigate", e => {
    if (e.navigationType !== "traverse" || phone() || new URL(e.destination.url).hash === location.hash) return;
    closeMeMenu();
    for (let n = LAYERS.length, l; n-- && (l = top());) l[1]();
  });
  const eye = new MutationObserver(look);
  eye.observe(document.body, { childList: true });
  eye.observe(document.body, { subtree: true, attributes: true, attributeFilter: ["class", "hidden"] });
})();
