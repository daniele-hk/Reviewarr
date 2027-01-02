/* ======================================================================
   TEXT THAT DOES NOT FIT (0.9.9): a title or a name cut with "…" says itself whole under the mouse, on every page.
   The browser's own tooltip, put there when the pointer arrives and taken away when it leaves, so nothing else has to
   remember it. Where a title or a tip is already written (title, data-tip) that one stays. Needs no helper.
   ====================================================================== */
"use strict";
(() => {
  const cut = el => {
    const c = getComputedStyle(el);
    return (c.textOverflow === "ellipsis" && el.scrollWidth > el.clientWidth + 1) ||
      (c.webkitLineClamp && c.webkitLineClamp !== "none" && el.scrollHeight > el.clientHeight + 2);
  };
  document.addEventListener("mouseover", e => {
    if (!(e.target instanceof Element) || e.target.closest("[title],[data-tip],select,input,textarea,svg")) return;
    for (let el = e.target, n = 0; el && el !== document.body && n < 3; el = el.parentElement, n++) {
      if (!cut(el)) continue;
      el.title = el.innerText.trim().slice(0, 500); el.dataset.cut = "";
      return;
    }
  });
  document.addEventListener("mouseout", e => {
    const el = e.target instanceof Element && e.target.closest("[data-cut]");
    if (el && !el.contains(e.relatedTarget)) { el.removeAttribute("title"); delete el.dataset.cut; }
  });
})();
