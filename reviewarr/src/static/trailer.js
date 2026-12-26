/* ======================================================================
   TRAILERS (0.6.7)
   - the theatre: any element with data-trailer="<YouTube id>" opens the trailer in the middle of the screen while the
     room darkens from the borders; the screen and its ambilight (the poster's dominant colour) fade in with the dark,
     and out with the light. Optional: data-tt (title), data-timg (a same-origin picture for the colour), data-timdb.
   - the hover player of Calendar › Day (hoverPlayer): muted on hover, paused when the pointer leaves.
   Loaded before calendar.js and app.js; uses their globals (esc, pref...) only when called.
   Nothing reaches YouTube before a click or a hover; the player is youtube-nocookie, sandboxed, and it is sent commands
   (postMessage to its exact origin); of what it sends back only the numbers of the Day view player are read (ytListen).
   ====================================================================== */
"use strict";
const YT_ID = /^[\w-]{11}$/;
const YT_ORIGIN = "https://www.youtube-nocookie.com";

function ytFrame(id, muted, minimal) {
  const f = document.createElement("iframe");
  // minimal (Calendar › Day): none of YouTube's own controls, keyboard or annotations; the card draws its own controls
  f.src = YT_ORIGIN + "/embed/" + encodeURIComponent(id) + "?autoplay=1&rel=0&playsinline=1&enablejsapi=1" + (muted ? "&mute=1" : "") +
    (minimal ? "&controls=0&disablekb=1&fs=0&iv_load_policy=3&cc_load_policy=0" : "") + "&origin=" + encodeURIComponent(location.origin);
  f.title = "Trailer"; f.allow = "autoplay; encrypted-media; picture-in-picture; fullscreen"; f.allowFullscreen = true;
  f.referrerPolicy = "strict-origin-when-cross-origin";   // YouTube refuses to play embeds without it (the page itself sends none)
  f.setAttribute("sandbox", "allow-scripts allow-same-origin allow-presentation allow-popups");
  return f;
}
// a command to the YouTube player (pauseVideo, playVideo, unMute...); before it has loaded, the last one waits for the load
function ytCmd(f, func, args) {
  if (!f || !f.isConnected) return;
  const send = () => { try { f.contentWindow.postMessage(JSON.stringify({ event: "command", func: func, args: args || [] }), YT_ORIGIN); } catch (e) { /* gone */ } };
  if (f.dataset.ready) send(); else f.dataset.queued = func;
}
function ytWatch(f) {
  f.addEventListener("load", () => {
    // the player listens once it has said hello; a "listening" message starts the conversation
    try { f.contentWindow.postMessage(JSON.stringify({ event: "listening", id: 1, channel: "widget" }), YT_ORIGIN); } catch (e) { /* gone */ }
    setTimeout(() => { f.dataset.ready = "1"; if (f.dataset.queued) { const q = f.dataset.queued; delete f.dataset.queued; ytCmd(f, q); } }, 600);
  });
}

/* what a player reports (0.6.7, for the progress bar of the Day view): a message counts only when it comes from the exact
   YouTube origin AND from that very player's window; only its numbers (time, length, state) are ever read */
const YT_LISTEN = new Map();
function ytListen(f, fn) { YT_LISTEN.set(f, fn); }
window.addEventListener("message", e => {
  if (e.origin !== YT_ORIGIN || typeof e.data !== "string" || e.data.length > 20000) return;
  let f = null;
  YT_LISTEN.forEach((_, fr) => { if (!fr.isConnected) YT_LISTEN.delete(fr); else if (fr.contentWindow === e.source) f = fr; });
  if (!f) return;
  let d; try { d = JSON.parse(e.data); } catch (x) { return; }
  if (d && d.event === "onError") { YT_LISTEN.get(f)({ error: Number(d.info) }); return; }   // refused: not in this country, removed, not embeddable
  const info = d && (d.event === "infoDelivery" || d.event === "initialDelivery") && d.info && typeof d.info === "object" ? d.info : null;
  if (!info) return;
  YT_LISTEN.get(f)({ currentTime: Number(info.currentTime), duration: Number(info.duration), playerState: "playerState" in info ? Number(info.playerState) : NaN });
});

/* ---------- the poster's dominant colour (pictures are same-origin: /api/img, /api/tmdb-img) ---------- */
const COLOR_MEMO = new Map();
function dominantColor(url) {
  if (!url || !/^\/(?![\/\\])/.test(url)) return Promise.resolve(null);   // same origin only: never //host or /\host
  if (COLOR_MEMO.has(url)) return COLOR_MEMO.get(url);
  const p = new Promise(res => {
    const im = new Image();
    im.onload = () => {
      try {
        const c = document.createElement("canvas"); c.width = 40; c.height = 60; const g = c.getContext("2d"); g.drawImage(im, 0, 0, 40, 60);
        const d = g.getImageData(0, 0, 40, 60).data, buckets = new Map();
        for (let i = 0; i < d.length; i += 4) {
          const r = d[i], gg = d[i + 1], b = d[i + 2], mx = Math.max(r, gg, b), mn = Math.min(r, gg, b), l = (mx + mn) / 510, sat = mx ? (mx - mn) / mx : 0;
          if (l < .1 || l > .92) continue;   // near black / near white say nothing about the picture
          const k = (r >> 5) << 6 | (gg >> 5) << 3 | (b >> 5), w = .25 + sat * sat * 3;   // colourful pixels count more than greys
          const e = buckets.get(k) || { w: 0, r: 0, g: 0, b: 0 }; e.w += w; e.r += r * w; e.g += gg * w; e.b += b * w; buckets.set(k, e);
        }
        let best = null; buckets.forEach(e => { if (!best || e.w > best.w) best = e; });
        res(best ? tameColor(best.r / best.w, best.g / best.w, best.b / best.w) : null);
      } catch (e) { res(null); }
    };
    im.onerror = () => res(null);
    im.src = url;
  });
  COLOR_MEMO.set(url, p);
  return p;
}
function tameColor(r, g, b) {   // keep the hue; saturation and lightness in a range that glows without shouting
  r /= 255; g /= 255; b /= 255; const mx = Math.max(r, g, b), mn = Math.min(r, g, b); let h = 0, s = 0; const l = (mx + mn) / 2;
  if (mx !== mn) { const d = mx - mn; s = l > .5 ? d / (2 - mx - mn) : d / (mx + mn);
    h = mx === r ? (g - b) / d + (g < b ? 6 : 0) : mx === g ? (b - r) / d + 2 : (r - g) / d + 4; h /= 6; }
  const S = Math.min(.75, s < .12 ? s : Math.max(.45, s)), L = Math.min(.6, Math.max(.45, l));
  const q = L < .5 ? L * (1 + S) : L + S - L * S, p = 2 * L - q;
  const f = t => { t = (t + 1) % 1; return t < 1 / 6 ? p + (q - p) * 6 * t : t < .5 ? q : t < 2 / 3 ? p + (q - p) * (2 / 3 - t) * 6 : p; };
  return [f(h + 1 / 3), f(h), f(h - 1 / 3)].map(v => Math.round(v * 255)).join(",");
}

/* ---------- the theatre ---------- */
const Theatre = (() => {
  let el = null, from = null, timers = [];
  const later = (ms, f) => timers.push(setTimeout(f, ms));
  function build() {
    el = document.createElement("div"); el.className = "theatre"; el.setAttribute("role", "dialog"); el.setAttribute("aria-modal", "true"); el.setAttribute("aria-label", "Trailer");
    el.innerHTML = `<div class="th-house"></div><div class="th-scr"></div>
      <div class="th-cap"><small>Now showing</small><b></b><div class="th-acts"></div></div>
      <button type="button" class="th-x" aria-label="Close the trailer">✕</button><div class="th-hint">Esc or click in the dark to close</div>`;
    document.body.append(el);
    el.querySelector(".th-x").onclick = close;
    el.querySelector(".th-house").onclick = close;
    document.addEventListener("keydown", e => { if (e.key === "Escape" && el.classList.contains("open")) { e.preventDefault(); close(); } });
  }
  function open(o) {
    if (!YT_ID.test(o.id || "")) return;
    if (!el) build();
    timers.forEach(clearTimeout); timers = []; from = o.from || null;
    document.querySelectorAll(".dvban.live").forEach(b => b.dispatchEvent(new Event("rv-pause")));   // a hover trailer stops
    const scr = el.querySelector(".th-scr");
    scr.replaceChildren(); scr.style.setProperty("--c", "128,128,136");
    el.querySelector(".th-cap b").textContent = o.title || "";
    el.querySelector(".th-acts").innerHTML = (o.imdb && /^tt\d{5,12}$/.test(o.imdb) ? `<a class="btn btn-s" href="https://www.imdb.com/title/${esc(o.imdb)}/" target="_blank" rel="noopener noreferrer">IMDb ↗</a>` : "") +
      `<a class="btn btn-s" href="https://www.youtube.com/watch?v=${esc(o.id)}" target="_blank" rel="noopener noreferrer">YouTube ↗</a>`;
    dominantColor(o.img).then(c => { if (c) scr.style.setProperty("--c", c); });
    el.className = "theatre open"; el.offsetWidth;   // commit the start state, so the next changes really animate
    // one gesture: the room darkens from the borders while the screen and its ambilight fade in, in the middle
    el.classList.add("dark"); document.body.classList.add("th-dim");
    const alts = [...new Set((o.alt || []).filter(x => YT_ID.test(x) && x !== o.id))].slice(0, 3);
    // 0.6.8: YouTube refused this trailer (not in this country, removed, not embeddable): the next one of the same title,
    // like the Day view; none left: a plain "Trailer not available" on the screen
    const play = id => {
      const f = ytFrame(id, false); ytWatch(f);
      ytListen(f, info => {
        if (!Number.isFinite(info.error) || !f.isConnected) return;
        f.remove();
        const next = alts.shift();
        if (next) { yt.href = "https://www.youtube.com/watch?v=" + next; play(next); return; }
        const na = document.createElement("div"); na.className = "th-na"; na.textContent = "Trailer not available";
        scr.replaceChildren(na); yt.remove();
      });
      scr.append(f);
    };
    const yt = [...el.querySelectorAll(".th-acts a")].pop();
    later(250, () => play(o.id));   // a click: with sound
    later(1300, () => { el.classList.add("on"); el.querySelector(".th-x").focus({ preventScroll: true }); });
  }
  function close() {
    if (!el || !el.classList.contains("open") || el.classList.contains("closing")) return;
    timers.forEach(clearTimeout); timers = [];
    const f = el.querySelector(".th-scr iframe"); ytCmd(f, "pauseVideo");
    el.classList.add("closing"); el.classList.remove("on");
    // then the light comes back from the middle while the screen and its ambilight fade out together
    later(200, () => { el.classList.remove("dark"); document.body.classList.remove("th-dim"); });
    later(200 + 1750, () => { el.className = "theatre"; el.querySelector(".th-scr").replaceChildren(); if (from && from.isConnected) from.focus({ preventScroll: true }); });
  }
  document.addEventListener("click", e => {
    const b = e.target.closest && e.target.closest("[data-trailer]"); if (!b) return;
    e.preventDefault(); e.stopPropagation();
    open({ id: b.dataset.trailer, alt: (b.dataset.talt || "").split(","), title: b.dataset.tt, img: b.dataset.timg, imdb: b.dataset.timdb, from: b });
  });
  return { open, close };
})();

/* ---------- Calendar › Day: the trailer plays (muted) while the pointer rests on the picture ---------- */
function hoverPlayer(list, enabled) {
  let live = null;
  const canHover = matchMedia("(hover: hover) and (pointer: fine)").matches;
  const fmt = s => { s = Math.max(0, Math.floor(s || 0)); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); };
  // our own controls over the player: play / pause, the progress bar, full screen and the sound; hidden while the pointer rests
  const controls = (ban, f, muted) => {
    const c = document.createElement("div"); c.className = "dvctl";
    c.innerHTML = `<button type="button" class="dvum ${muted ? "" : "on"}">${dvSound(!muted)}</button>
      <div class="dvbot"><button type="button" class="dvpp" aria-label="Pause">❚❚</button>
        <div class="dvbar" role="slider" aria-label="Trailer position" tabindex="0" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0"><i></i></div>
        <span class="dvtime">0:00</span><button type="button" class="dvfs" aria-label="Full screen">⛶</button></div>`;
    const um = c.querySelector(".dvum"), pp = c.querySelector(".dvpp"), bar = c.querySelector(".dvbar"), time = c.querySelector(".dvtime");
    let dur = 0, idle = 0;
    const wake = () => { ban.classList.remove("idle"); clearTimeout(idle); idle = setTimeout(() => ban.classList.add("idle"), 2200); };
    ban.addEventListener("pointermove", wake);
    um.onclick = ev => { ev.stopPropagation(); const on = !um.classList.contains("on"); um.classList.toggle("on", on);
      um.innerHTML = dvSound(on); ytCmd(f, on ? "unMute" : "mute"); wake(); };
    pp.onclick = ev => { ev.stopPropagation(); ytCmd(f, ban.classList.contains("paused") ? "playVideo" : "pauseVideo"); wake(); };
    c.querySelector(".dvfs").onclick = ev => { ev.stopPropagation();
      if (document.fullscreenElement) document.exitFullscreen(); else if (ban.requestFullscreen) ban.requestFullscreen().catch(() => {}); };
    const seek = x => { const r = bar.rvRect(); if (!dur || !r.width) return; ytCmd(f, "seekTo", [Math.max(0, Math.min(1, (x - r.left) / r.width)) * dur, true]); };
    bar.onclick = ev => { ev.stopPropagation(); seek(ev.clientX / ZF()); wake(); };
    bar.onkeydown = ev => { if (!dur || !["ArrowLeft", "ArrowRight"].includes(ev.key)) return; ev.preventDefault(); ev.stopPropagation();
      const now = Number(bar.dataset.t || 0) + (ev.key === "ArrowRight" ? 5 : -5); ytCmd(f, "seekTo", [Math.max(0, Math.min(dur, now)), true]); };
    // what the player reports (time, length, state): only numbers are read, see ytListen
    ytListen(f, info => {
      if (Number.isFinite(info.error)) { ban.dispatchEvent(new CustomEvent("rv-refused", { detail: um.classList.contains("on") })); return; }
      if (Number.isFinite(info.duration) && info.duration > 0) dur = info.duration;
      if (Number.isFinite(info.currentTime) && dur) {
        const p = Math.min(100, 100 * info.currentTime / dur);
        bar.firstChild.style.width = p + "%"; bar.setAttribute("aria-valuenow", String(Math.round(p))); bar.dataset.t = String(info.currentTime);
        time.textContent = fmt(info.currentTime) + " / " + fmt(dur);
      }
      if (Number.isFinite(info.playerState)) {
        const paused = info.playerState === 2, ended = info.playerState === 0;
        ban.classList.toggle("paused", paused || ended); pp.textContent = paused || ended ? "▶" : "❚❚"; pp.setAttribute("aria-label", paused || ended ? "Play" : "Pause");
        if (ended) { ytCmd(f, "seekTo", [0, true]); ytCmd(f, "pauseVideo"); ban.classList.remove("live"); }   // the picture comes back at the end
      }
    });
    wake();
    return c;
  };
  const start = (ban, muted) => {
    const id = ban.dataset.yt; if (!YT_ID.test(id || "")) return;
    if (live && live !== ban) live.dispatchEvent(new Event("rv-pause"));
    live = ban;
    let f = ban.querySelector("iframe");
    if (!f) { f = ytFrame(id, muted, true); ytWatch(f); ban.append(f, controls(ban, f, muted)); }
    else ytCmd(f, "playVideo");
    ban.classList.add("live");
  };
  const pause = ban => { ban.classList.remove("live", "arming"); ytCmd(ban.querySelector("iframe"), "pauseVideo"); if (live === ban) live = null; };
  // YouTube refused this trailer: the next one of the same title, else the picture stays and the banner no longer plays
  const refused = (ban, withSound) => {
    const alts = (ban.dataset.alt || "").split(",").filter(x => YT_ID.test(x));
    ban.querySelector("iframe")?.remove(); ban.querySelector(".dvctl")?.remove();
    if (alts.length) { ban.dataset.yt = alts.shift(); ban.dataset.alt = alts.join(","); start(ban, !withSound); return; }
    pause(ban); ban.classList.remove("can"); ban.removeAttribute("role"); ban.removeAttribute("tabindex"); ban.removeAttribute("aria-label");
    ban.title = "";
    if (!ban.querySelector(".dv-na")) { const na = document.createElement("span"); na.className = "dv-na"; na.textContent = "Trailer not available"; ban.append(na); }
  };
  const wire = ban => {
    let t = 0;
    ban.addEventListener("rv-pause", () => { clearTimeout(t); pause(ban); });
    ban.addEventListener("rv-refused", e => refused(ban, e.detail));
    if (enabled && canHover) {
      ban.addEventListener("pointerenter", e => { if (e.pointerType !== "mouse") return; ban.classList.add("arming"); clearTimeout(t);
        t = setTimeout(() => { ban.classList.remove("arming"); start(ban, true); }, 400); });
      ban.addEventListener("pointerleave", () => { clearTimeout(t); if (!document.fullscreenElement) pause(ban); });
      // its trailer arrived while the pointer was already resting on it: it starts now, no need to leave and come back
      if (ban.matches(":hover")) { ban.classList.add("arming"); t = setTimeout(() => { ban.classList.remove("arming"); if (ban.matches(":hover")) start(ban, true); }, 400); }
    }
  };
  list.querySelectorAll(".dvban.can").forEach(wire);
  // a click (or a tap, or Enter): not playing yet, it plays with sound; playing muted, the sound comes on; with sound, play / pause
  const click = ban => {
    if (!ban.classList.contains("live")) { start(ban, false); const um = ban.querySelector(".dvum"); if (um && !um.classList.contains("on")) um.click(); return; }
    const um = ban.querySelector(".dvum");
    if (um && !um.classList.contains("on")) um.click(); else ban.querySelector(".dvpp").click();
  };
  list.addEventListener("click", e => { if (e.target.closest(".dvctl button, .dvbar")) return; const b = e.target.closest(".dvban.can"); if (b) click(b); });
  list.addEventListener("keydown", e => { if ((e.key === "Enter" || e.key === " ") && e.target.matches(".dvban.can")) { e.preventDefault(); click(e.target); } });
  return { wire };   // for the banners whose trailer arrives later (looked up in the background)
}

/* ---------- a title's page: the Trailer button, with the other buttons (0.6.8: right after Plex; uses esc of app.js when called) ---------- */
// the Trailer button of a title page (0.6.7: played in the app; 0.6.8: on every page, right after Plex)
const trailerOf = l => { const m = /[?&]v=([\w-]{11})(?:&|$)/.exec(l.url || ""); return l.id === "trailer" && m ? m[1] : ""; };
const trailerBtn = (l, j) => `<button type="button" class="btn" data-trailer="${esc(trailerOf(l))}" data-talt="${esc((l.alt || []).filter(x => YT_ID.test(x)).join(","))}" data-tt="${esc(j.title)}" data-timg="${esc(j.poster || "")}" data-timdb="${esc(j.imdb || "")}" title="${esc(l.hint || "Trailer")}">${ico("play")} Trailer</button>`;
const dvSound = on => on ? ico("sound") + " Sound on" : ico("mute") + " Click to unmute";
