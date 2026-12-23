/* ======================================================================
   THE KEYBOARD (0.9.5): chips, switches, tabs, colours and the 1-10 of a rating are plain pieces of text with a click.
   Here, in one place, they become reachable with Tab and answer to Enter and Space, and a screen reader hears a button
   that is on or off. How they look does not change; the ring shows only when the keyboard is used.
   A new kind of clickable text goes in KINDS. Loads last.
   ====================================================================== */
"use strict";
(() => {
  const KINDS = ".seg>span,span.chip,.bigtabs>span,.tabsline>span,.swatches>i,.rate>span,.tagrow>.tagc,.lkmini,.tiles>.tile,.obsrv>span,[data-gs]";
  const FIELDS = "select,textarea,input:not([type=hidden])";
  const inside = "a,button,label";
  /* something to press: not one already in a link or a button, not one that only holds other buttons, not a plain badge */
  const press = e => !e.parentElement.closest(inside) && !e.querySelector("a,button,input") && getComputedStyle(e).cursor === "pointer";
  const state = e => { if (e.getAttribute("role") === "button") e.setAttribute("aria-pressed", String(e.classList.contains("on") || e.classList.contains("open"))); };
  /* a field without a name of its own takes the words written over it, or the title of its row in Settings */
  const named = e => e.labels && e.labels.length || e.title || e.placeholder || e.hasAttribute("aria-label") || e.hasAttribute("aria-labelledby");
  function name(e) {
    if (named(e)) return;
    const over = [e, e.parentElement].map(x => x.previousElementSibling).find(x => x && x.matches("label,.fl,.kv>span")), row = e.closest(".srw");
    const t = over || (row && row.querySelector(".srl b,.srl,b"));
    if (t && !t.contains(e) && t.textContent.trim()) e.setAttribute("aria-label", t.textContent.trim().slice(0, 80));
  }
  /* many choices draw their page again: the ring goes back to the same place */
  let back = null;
  const place = e => { const box = e.parentElement.closest("[id]"); return box && { id: box.id, n: [...box.querySelectorAll(KINDS)].indexOf(e), till: Date.now() + 1500 }; };
  function again() {
    if (!back) return;
    if (Date.now() > back.till || (document.activeElement && document.activeElement !== document.body)) { if (Date.now() > back.till) back = null; return; }
    const box = $(back.id), e = box && box.querySelectorAll(KINDS)[back.n];
    if (e && e.tabIndex >= 0) e.focus({ preventScroll: true });
  }
  let due = false;
  function look() {
    due = false;
    document.querySelectorAll(KINDS).forEach(e => {
      if (e.dataset.kb || !press(e)) return;
      e.dataset.kb = "1";
      if (!e.hasAttribute("tabindex")) e.tabIndex = 0;
      if (!e.hasAttribute("role")) e.setAttribute("role", "button");
      state(e);
    });
    document.querySelectorAll(FIELDS).forEach(name);
    again();
  }
  new MutationObserver(list => {
    let more = false;
    for (const m of list) {
      if (m.type === "attributes") { if (m.target.dataset && m.target.dataset.kb) state(m.target); } else if (m.addedNodes.length) more = true;
    }
    if (more && !due) { due = true; setTimeout(look, 30); }
  }).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["class"] });
  document.addEventListener("keydown", e => {
    if ((e.key !== "Enter" && e.key !== " ") || e.ctrlKey || e.metaKey || e.altKey || !e.target.dataset || !e.target.dataset.kb) return;
    e.preventDefault(); e.stopPropagation();   // Space neither scrolls the page nor plays the replay
    if (e.repeat) return;
    back = place(e.target);
    e.target.click();
  }, true);
  document.addEventListener("pointerdown", () => { back = null; }, true);
  look();
})();
