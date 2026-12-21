/* ======================================================================
   DROP-DOWN MENUS (0.8.11): every <select> behaves like the ▾ buttons of the title page (span.rsplit / span.lfdd):
   lit on hover and while its list is open, unlit once it closes, even if it keeps the focus (a second click on the
   arrow, a click outside). Chrome counts a mouse-focused <select> as :focus-visible, so the mouse is remembered
   here (class "ptr") and the keyboard brings the accent border back (app.css, DROP-DOWN MENUS).
   ====================================================================== */
document.addEventListener("pointerdown", e => {
  const s = e.target.closest && e.target.closest("select");
  if (s) s.classList.add("ptr");
}, true);
document.addEventListener("keydown", e => {
  const s = e.target;
  if (s && s.tagName === "SELECT") s.classList.remove("ptr");
}, true);
document.addEventListener("focusout", e => {
  const s = e.target;
  if (s && s.tagName === "SELECT") s.classList.remove("ptr");
}, true);
