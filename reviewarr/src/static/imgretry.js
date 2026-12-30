/* ======================================================================
   Reviewarr 0.9.8: a picture that has to come from another site waits its turn. When the server has no place for it now it
   answers 429: the refused ones stand in a line and are asked again a few at a time. Loaded first: the other scripts hear
   of a picture that failed only when it is really missing.
   0.9.9: one that broke on the way (no connection, a server in trouble, half a file) is asked again after a while.
   ====================================================================== */
"use strict";
{
  const OURS = /^\/api\/(img|cast-img|person-img|arr-img|mal-img|tmdb-img)\b/, SIDE = 4, MOST = 20, line = [], came = new WeakMap();
  let going = 0;
  const WAITS = [3000, 10000, 30000], tried = new WeakMap();
  const missing = im => {
    im.classList.remove("asking");
    const gone = new Event("error");
    gone.reallyMissing = true;
    im.dispatchEvent(gone);
  };
  const later = (im, src) => {   // hidden meanwhile; it comes back by itself, at most three more tries
    const was = tried.get(im), n = was && was.src === src ? was.n : 0;
    if (n >= WAITS.length) return;
    tried.set(im, { src, n: n + 1 });
    setTimeout(() => { line.push([im, src]); next(); }, WAITS[n] + Math.random() * 1000);
  };
  const ask = async (im, src) => {
    for (let n = 0; n < MOST; n++) {
      if (!im.isConnected || im.getAttribute("src") !== src) return;   // the page is another one meanwhile
      let status = 0;
      try { const r = await fetch(src, { credentials: "same-origin", cache: tried.has(im) ? "reload" : "default" }); status = r.status; await r.blob(); } catch (err) { /* no connection: missing */ }
      if (status !== 429) {
        if (im.getAttribute("src") !== src) return;
        if (status === 200) { came.set(im, src); im.classList.remove("bad"); im.addEventListener("load", () => im.classList.remove("asking"), { once: true }); im.src = src; return; }
        missing(im);
        if (!status || status >= 500) later(im, src);
        return;
      }
      await new Promise(go => setTimeout(go, 400 + Math.random() * 400));
    }
    missing(im);
  };
  const next = () => {
    while (going < SIDE && line.length) {
      going++;
      ask(...line.shift()).finally(() => { going--; next(); });
    }
  };
  window.addEventListener("error", e => {
    const im = e.target, src = im instanceof HTMLImageElement ? im.getAttribute("src") || "" : "";
    if (!OURS.test(src) || e.reallyMissing) return;
    if (came.get(im) === src) { came.delete(im); im.classList.remove("asking"); later(im, src); return; }   // it arrived and cannot be drawn
    e.stopImmediatePropagation();
    im.classList.add("asking");   // not drawn meanwhile: the browser would show its broken icon
    line.push([im, src]);
    next();
  }, true);
}
