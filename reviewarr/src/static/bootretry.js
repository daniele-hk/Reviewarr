/* ======================================================================
   A FILE OF THE PAGE LOST ON THE WAY (0.9.9): without one of its scripts or its stylesheet the app cannot start, and it
   stayed on the loading sentence until the page was opened again by hand. It opens itself again, once: a file that is lost
   twice in a row is not a passing problem, and the button of the loading sentence (loading.js) is still there.
   The first file of the page, so that it sees the others. The Diary's and the recap's own files come later and are not its business.
   ====================================================================== */
{
  const KEY = "rv.again";
  let lost = false;
  const see = e => { const t = e.target; if (t && (t.tagName === "SCRIPT" || (t.tagName === "LINK" && t.rel === "stylesheet"))) lost = true; };
  window.addEventListener("error", see, true);
  window.addEventListener("load", () => {
    window.removeEventListener("error", see, true);
    try {
      if (!lost) { sessionStorage.removeItem(KEY); return; }
      if (sessionStorage.getItem(KEY)) return;
      sessionStorage.setItem(KEY, "1");
    } catch (e) { return; }   // storage off: nothing would stop a second time
    setTimeout(() => location.reload(), 1000);
  });
}
