/* ======================================================================
   Reviewarr 0.9.8: a picture that has to come from another site waits its turn. When the server has no place for it now it
   answers 429: the refused ones stand in a line and are asked again a few at a time. Loaded first: the other scripts hear
   of a picture that failed only when it is really missing.
   ====================================================================== */
"use strict";
{
  const OURS = /^\/api\/(img|cast-img|person-img|arr-img|mal-img|tmdb-img)\b/, SIDE = 4, MOST = 20, line = [], came = new WeakMap();
  let going = 0;
  const missing = im => {
    const gone = new Event("error");
    gone.reallyMissing = true;
    im.dispatchEvent(gone);
  };
  const ask = async (im, src) => {
    for (let n = 0; n < MOST; n++) {
      if (!im.isConnected || im.getAttribute("src") !== src) return;   // the page is another one meanwhile
      let status = 0;
      try { const r = await fetch(src, { credentials: "same-origin" }); status = r.status; await r.blob(); } catch (err) { /* no connection: missing */ }
      if (status !== 429) {
        if (im.getAttribute("src") !== src) return;
        if (status === 200) { came.set(im, src); im.src = src; } else missing(im);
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
    if (!OURS.test(src) || e.reallyMissing || came.get(im) === src) return;
    e.stopImmediatePropagation();
    line.push([im, src]);
    next();
  }, true);
}
