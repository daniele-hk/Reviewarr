/* THE DIARY (0.9.0): the book. Two pages side by side (one on a phone, or when the user prefers it), turned by pulling
   a corner; the pages of a month together; paper and pages are the user's choice on each device, whatever the app theme. */
"use strict";
(() => {
const { PW, PH, keyOf, ymd, WD, MO, idx, info, st } = DY;
const $q = s => page.querySelector(s);
const M = 20, MT = 10;   // the leather around the pages: at the sides (a little more below), and above, where it is seen from further away
let at = 0, sc = 1, busy = false, month = null, drag = null;
DY.arr = false;      // arranging (diaryedit.js)
DY.paper = () => pref("diaryPaper", "light") === "night" ? "night" : "light";
const book = () => $q(".dybook"), open = () => !!book();
/* by the room there is, not by innerWidth: on a phone that grows while a lifted sheet sticks out */
const two = () => { const s = $q(".dystage"); return pref("diaryPages", 2) !== 1 && !!s && s.clientWidth > 640; };
const first = () => two() ? at - at % 2 : at, step = () => two() ? 2 : 1;
const last = () => two() ? idx.length - 1 - (idx.length - 1) % 2 : idx.length - 1;   // the first of the pages that show today
const here = () => two() ? [first(), first() + 1].filter(n => n < idx.length) : [at];
DY.here = here;
DY.scale = () => sc;

/* ---------- the page around the book ---------- */
/* 0.9.5: the last pages made ready while something else is on screen (diary.js calls it): one at a time, only when the
   browser has nothing better to do; opening the Diary stops it, and finds what is done */
const AHEAD = 12;
let asked = false;
DY.prepare = async () => {
  const free = () => new Promise(r => window.requestIdleCallback ? requestIdleCallback(r, { timeout: 3000 }) : setTimeout(r, 200));
  if (asked) return;
  const j = await api("/api/diary/days");
  if (asked || !Array.isArray(j.days)) return;
  idx.splice(0, idx.length, ...j.days);
  const from = Math.max(0, idx.length - AHEAD);
  if (!await DY.need(idx.slice(from).map((d, k) => from + k))) return;
  for (let n = from; n < idx.length; n++) { await free(); if (asked) return; DY.pageHTML(n, "n"); }
};
DY.view = async (arg, still = () => true) => {
  asked = true;
  await DY.flushed();
  const j = await api("/api/diary/days");
  if (!still()) return;   // another page was opened meanwhile
  if (!Array.isArray(j.days) && !j.login) return pageFailed(j.msg);   // pagestate.js
  if (!Array.isArray(j.days)) return;
  idx.splice(0, idx.length, ...j.days);
  // today and the days just before may have something new: asked again
  idx.slice(-3).forEach(d => { delete info[d[0]]; delete st[d[0]]; });
  DY.arr = false; month = /^\d{4}-\d{2}$/.test(arg) ? arg : null;
  const want = /^\d{4}-\d{2}-\d{2}$/.test(arg) ? idx.findLastIndex(d => d[0] <= arg) : -1;
  at = want >= 0 ? want : idx.length - 1;
  const seg = (id, now, opts) => `<span class="dyseg" id="${esc(id)}">${opts.map(o => `<button type="button" data-v="${esc(o[0])}" class="${esc(String(o[0]) === String(now) ? "on" : "")}" title="${esc(o[2])}">${esc(o[1])}</button>`).join("")}</span>`;
  const paper = seg("dyPaper", DY.paper(), [["light", "Pastel", "Pastel paper"], ["night", "Dark", "Dark paper"]]), phone = lpOn();
  const go = '<button type="button" id="dyToday" title="Back to the page of today">Today</button><button type="button" id="dyAll">All pages</button>';
  const years = (Array.isArray(j.recaps) ? j.recaps : []).map(y => `<a class="btn" href="#/recap/${esc(y)}">${esc(y)}</a>`).join("");
  // 0.9.7: on the phone two rows, the rest in the panel of ⋯ (libphone.js)
  page.innerHTML = (phone ? `<div class="dybar dyph"><h1 class="h1">Diary</h1><button type="button" id="dyArr" class="btn-p">Arrange</button><button type="button" id="lpopen" aria-haspopup="dialog" aria-label="More" title="More">⋯</button>
    <div class="dynav"><button type="button" id="dyPrev" aria-label="Earlier pages">‹</button><span class="dywhen" id="dyWhen"></span><button type="button" id="dyNext" aria-label="Later pages">›</button></div></div>
    ${lpPanel(lpLine("Paper", paper) + lpLine("Go to", `<div class="lpbtns">${go}</div>`) + (years ? lpLine("Year in review", `<div class="lpbtns">${years}</div>`) : "") + '<div class="lpgo"><button type="button" class="btn-p" id="lpgo">Done</button></div>', "Diary", false)}`
    : `<div class="dybar"><h1 class="h1">Diary</h1>${paper}
    ${seg("dyPages", pref("diaryPages", 2), [[2, "Two pages", "Two pages side by side"], [1, "One", "One page at a time"]])}
    <button type="button" id="dyPrev" aria-label="Earlier pages">‹ Earlier</button><span class="dywhen" id="dyWhen"></span><button type="button" id="dyNext" aria-label="Later pages">Later ›</button>
    ${go}${recapButton(j.recaps)}<button type="button" id="dyArr" class="btn-p">Arrange</button></div>`) + `
    <div class="dywork"><div class="dystage"><div class="dybook"></div></div><div class="dytray" hidden></div></div><div class="dymonth" hidden></div>
    ${idx.every(d => d[1]) ? `<div class="note" style="text-align:center;margin-top:18px">What you watch and review from now on fills these pages. To see your own plays, link your account in <a class="s-link" href="#/settings/media">Settings</a>.</div>` : ""}`;
  $q("#dyPaper").onclick = e => { const v = e.target.dataset.v; if (v) { setPref("diaryPaper", v); lit("#dyPaper", v); redraw(); } };
  if (phone) lpPanelWire();
  lpRedraw("dyArr", async () => { DY.saveNow(); await DY.view(month || keyOf(at), open); });   // the phone turned: the other bar, the same page
  if (!phone) $q("#dyPages").onclick = e => { const v = e.target.dataset.v; if (v) { setPref("diaryPages", +v); lit("#dyPages", v); redraw(); } };
  $q("#dyPrev").onclick = () => month ? turnMonth(-1) : flip(-1);
  $q("#dyNext").onclick = () => month ? turnMonth(1) : flip(1);
  $q("#dyToday").onclick = () => { if (LP.open) lpClose(); if (month) { month = null; at = idx.length - 1; redraw(); } else if (first() + step() < idx.length) flip(1, last()); };
  $q("#dyAll").onclick = () => { if (LP.open) lpClose(); DY.arr = false; DY.unselect(); month = month ? null : keyOf(at).slice(0, 7); redraw(); };
  $q("#dyArr").onclick = async () => {
    if (month) return $q("#dyAll").click();   // on the phone it is the way back to the book
    const b = book(), was = b.rvRect();
    DY.arr = !DY.arr; DY.unselect();
    await redraw();
    const now = b.rvRect(), slow = !matchMedia("(prefers-reduced-motion:reduce)").matches;   // the book slides to its new place
    if (slow && now.width && b.animate) b.animate([{ transformOrigin: "0 0", transform: `translate(${was.left - now.left}px,${was.top - now.top}px) scale(${was.width / now.width})` }, { transformOrigin: "0 0", transform: "none" }], { duration: 380, easing: "cubic-bezier(.3,.8,.3,1)" });
    if (slow && DY.arr && $q(".dywork.dyside")) $q(".dytray").animate([{ transform: "translateX(-40px)", opacity: 0 }, { transform: "none", opacity: 1 }], { duration: 320, easing: "ease-out" });
  };
  wire(book());
  leaveHook = async () => { DY.arr = false; cancelAnimationFrame(raf); L = null; drag = null; busy = false; DY.saveNow(); await Promise.race([DY.flushed(), new Promise(r => setTimeout(r, 1500))]); };   // the saving goes on by itself
  await redraw();
};
const lit = (sel, v) => $q(sel).querySelectorAll("button").forEach(b => b.classList.toggle("on", b.dataset.v === String(v)));
async function redraw() {
  if (!open()) return;
  DY.zoom.off();
  $q(".dystage").hidden = !!month; $q(".dymonth").hidden = !month; $q("#dyAll").textContent = month ? "Back to the book" : "All pages";
  $q("#dyArr").textContent = month ? "Back to the book" : DY.arr ? "Done" : "Arrange"; $q("#dyArr").hidden = !!month && !$q(".dyph");
  if (month) { $q(".dytray").hidden = true; await drawMonth(); return; }
  const read = await DY.need([first() - 1, ...here()]);
  if (!open() || month) return;
  if (!read && here().some(n => !DY.ready(n))) toast("This page could not be read. Try again in a moment.", true);
  render();
  ahead();
}
const ahead = () => DY.need([-2, -1, 2, 3].map(k => first() + k).filter(n => n >= 0 && n < idx.length));

function size() {
  const work = $q(".dywork"), side = DY.arr && work.clientWidth >= 860;   // Arrange: the tools on the left and the book beside them, when there is room
  const tall = zH(), fits = (tall - (DY.arr && !side && work.clientWidth > 640 ? 420 : 185)) / PH;
  /* by the height there is; past 1.15 (a window about 980 tall) it takes three quarters of the further room, up to twice its size */
  const high = fits > 1.15 ? Math.min(2, 1.15 + (fits - 1.15) * .75) : Math.max(DY.arr && !side ? .5 : .62, fits), tz = side ? Math.max(1, Math.min(1.35, high / 1.15)) : 1;
  work.style.setProperty("--tz", tz.toFixed(3));   // the tools grow with the book
  work.classList.toggle("dyside", side); work.classList.toggle("tight", side && tall < 740);
  const b = book(), w = $q(".dystage").clientWidth, n = two() ? 2 : 1;
  sc = Math.min((w - M * 2) / (PW * n), high);
  b.style.width = PW * sc * n + M * 2 + "px"; b.style.height = PH * sc + MT + M + 3 + "px";
  $q(".dytray").style.maxHeight = side ? Math.max(Math.min(PH * sc + MT + M + 3, tall - 90), tall - 180) / tz + "px" : "";   // as tall as the book, or as the window allows: the tools fit without a scroll bar
  b.className = "dybook" + (n === 1 ? " d-one" : "") + (DY.paper() === "night" ? " d-night" : "") + (DY.arr ? " arr" : "");
}
/* the pages already turned lie under the left one, those to come under the right one: the block gets thicker on one side
   and thinner on the other as the diary is read */
function block(x) {
  const left = two() && !x, part = idx.length > 1 ? first() / (idx.length - 1) : 1, n = Math.round(3 + (left ? part : 1 - part) * 7), o = [], d = DY.paper() === "night";
  for (let k = 1; k <= n; k++) o.push(`${(left ? -1 : 1) * k * 1.2}px ${k * 1.1}px 0 ${d ? (k % 2 ? "#0c0d10" : "#4a4c57") : (k % 2 ? "#b9ad97" : "#f6efdf")}`);
  return o.join(",") + `,${left ? -n - 3 : n + 3}px ${n + 4}px 7px rgba(0,0,0,.55)`;
}
const slot = (html, x) => `<div class="d-slot d-s${two() ? x : 1}" style="box-shadow:${block(x)};left:${M + x * PW * sc}px;top:${MT}px;width:${PW * sc}px;height:${PH * sc}px">${html}</div>`;
const fit = r => r.querySelectorAll(".d-pg").forEach(p => { p.style.transform = `scale(${sc})`; });
function render() {
  if (!open()) return;
  cancelAnimationFrame(raf); L = null; size();
  const f = first(), b = book();
  b.innerHTML = two() ? slot(DY.pageHTML(f, "L"), 0) + slot(DY.pageHTML(f + 1, "R"), 1) : slot(DY.pageHTML(f, "R"), 0);
  fit(b);
  $q("#dyWhen").textContent = here().map((n, i, a) => when(n, i < a.length - 1 && ymd(keyOf(n)).getMonth() === ymd(keyOf(a[i + 1])).getMonth())).join(" and ");
  $q("#dyPrev").disabled = f <= 0; $q("#dyNext").disabled = $q("#dyToday").disabled = f + step() >= idx.length;
  DY.mark();
}
DY.render = render;
const when = (n, short) => { const d = ymd(keyOf(n)); return short ? String(d.getDate()) : d.getDate() + " " + MO[d.getMonth()] + " " + d.getFullYear(); };

/* ---------- all the pages of a month ---------- */
const months = () => [...new Set(idx.map(d => d[0].slice(0, 7)))];
function turnMonth(d) { const m = months(), k = m.indexOf(month) + d; if (m[k]) { month = m[k]; redraw(); } }
async function drawMonth() {
  const box = $q(".dymonth"), mine = month, all = months(), k = all.indexOf(month), list = idx.map((d, n) => n).filter(n => keyOf(n).startsWith(mine));
  const p = mine.split("-");
  $q("#dyWhen").textContent = MO[+p[1] - 1] + " " + p[0]; $q("#dyPrev").disabled = k <= 0; $q("#dyNext").disabled = k < 0 || k >= all.length - 1; $q("#dyToday").disabled = false;
  const years = [...new Set(all.map(m => m.slice(0, 4)))];
  box.innerHTML = `${years.length > 1 ? `<div class="chips" style="margin-bottom:16px">${years.map(y => `<span class="chip ${esc(y === p[0] ? "on" : "")}" data-y="${esc(y)}" role="button" tabindex="0">${esc(y)}</span>`).join("")}</div>` : ""}<div class="dyall">${list.map(n => `<button type="button" data-n="${n}"><span class="mini${esc(DY.paper() === "night" ? " d-night" : "")}"></span><span class="l">${esc(label(n))}</span></button>`).join("")}</div>`;
  box.onclick = e => {
    const y = e.target.closest("[data-y]"), b = e.target.closest("[data-n]");
    if (y) { month = [...all].reverse().find(m => m.startsWith(y.dataset.y)); redraw(); }
    else if (b) { at = +b.closest("button").dataset.n; month = null; redraw(); window.scrollTo(0, 0); }
  };
  if (list.length) await DY.need([list[0] - 1]);
  for (let i = 0; i < list.length; i += 6) {   // a few at a time, so the page fills while it is read
    const part = list.slice(i, i + 6);
    await DY.need(part);
    if (month !== mine || !open()) return;
    part.forEach(n => { const m = box.querySelector(`button[data-n="${n}"] .mini`); if (m) m.innerHTML = DY.pageHTML(n, "n"); });
    await new Promise(r => setTimeout(r));
  }
}
const label = n => { const d = ymd(keyOf(n)), q = idx[n][1]; return q > 1 ? q + " quiet days from " + d.getDate() : WD[d.getDay()] + " " + d.getDate(); };

/* ---------- turning a page ----------
   The corner K is pulled to P. The fold is the line halfway between them: what lies beyond it is lifted, and shows the
   back of the sheet, mirrored on that line. Two pages: the back is the next page. One page: the sheet goes behind. */
let L = null, raf = 0;
function cut(poly, nx, ny, d, keep) {
  const o = [], f = p => (p[0] * nx + p[1] * ny - d) * (keep ? 1 : -1);
  poly.forEach((a, i) => { const b = poly[(i + 1) % poly.length], x = f(a), y = f(b); if (x >= 0) o.push(a); if (x * y < 0) { const t = x / (x - y); o.push([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]); } });
  return o;
}
const pgon = (p, f = q => q) => p.length < 3 ? "polygon(0 0,0 0,0 0)" : "polygon(" + p.map(q => f(q).map(v => v.toFixed(1) + "px").join(" ")).join() + ")";
function lift(d, top, to) {   // the sheet that turns, over the pages below it; to: the pages it opens, when not the next ones
  const f = first(), t2 = two(), g = to != null ? to : f + d * step();
  if (g < 0 || g >= idx.length || !(t2 ? [g, g + 1, f, f + 1] : [g, f]).every(DY.loaded)) return false;
  size();
  const W = PW * sc, H = PH * sc, b = book(), rev = !t2 && d < 0, dir = t2 ? d : 1, X0 = M + (t2 ? W : 0), P9 = DY.pageHTML;
  const under = t2 ? slot(P9(d > 0 ? f : g, "L"), 0) + slot(P9(d > 0 ? g + 1 : f + 1, "R"), 1) : slot(P9(d > 0 ? g : f, "R"), 0);
  const front = t2 ? P9(d > 0 ? f + 1 : f, d > 0 ? "R" : "L") : P9(d > 0 ? f : g, "R"), back = t2 ? P9(d > 0 ? g : g + 1, d > 0 ? "L" : "R") : '<div class="d-pg d-p1 d-L"></div>';
  const sz = `width:${W}px;height:${H}px`, shade = (w, colours) => `<i style="position:absolute;width:${W * w}px;height:${H * 4}px;margin-top:${-H * 2}px;transform-origin:0 50%;background:linear-gradient(90deg,${colours})"></i>`;
  b.innerHTML = under + `<div class="d-lf"><div class="d-ab" style="top:${MT}px;left:${X0}px;${sz};${t2 ? "" : "clip-path:inset(-400px -400px -400px 0)"}">
    <div class="d-slot" data-l="fr" style="left:${dir > 0 ? 0 : -W}px;top:0;${sz}">${front}</div>
    <div data-l="s1" style="position:absolute;inset:0">${shade(.2, "rgba(0,0,0,.42),transparent")}</div>
    <div style="position:absolute;inset:0;filter:blur(9px)"><div data-l="bl" style="position:absolute;inset:0"><i style="position:absolute;inset:-200%;background:rgba(0,0,0,.3)"></i></div></div>
    <div class="d-slot" data-l="bk" style="left:0;top:0;${sz};transform-origin:0 0">${back}</div>
    <div data-l="s2" style="position:absolute;inset:0">${shade(.3, "rgba(0,0,0,.3),rgba(255,255,255,.28) 22%,rgba(0,0,0,.09) 48%,transparent")}</div></div></div>`;
  fit(b);
  const q = c => b.querySelector(`[data-l="${c}"]`);
  L = { d, g, dir, rev, W, H, X0, top, K: [dir * W, top ? 0 : H], E: [-dir * W, top ? 0 : H], fr: q("fr"), bk: q("bk"), s1: q("s1"), s2: q("s2"), bl: q("bl") };
  L.P = rev ? [...L.E] : [...L.K];
  pull(L.P);
  return true;
}
function pull(P) {
  const { W, H, dir, K, top } = L;
  let [x, y] = P;
  const hy = top ? 0 : H, oy = H - hy, m = Math.hypot(W, H);   // paper does not stretch: the corner stays within reach of the two ends of the spine
  let q = Math.hypot(x, y - hy); if (q > W) { x *= W / q; y = hy + (y - hy) * W / q; }
  q = Math.hypot(x, y - oy); if (q > m) { x *= m / q; y = oy + (y - oy) * m / q; }
  L.P = [x, y];
  const dx = K[0] - x, dy = K[1] - y, l = Math.hypot(dx, dy), on = l > 1;
  for (const e of [L.bk, L.s1, L.s2, L.bl]) e.style.visibility = on ? "" : "hidden";
  if (!on) { L.fr.style.clipPath = ""; return; }
  const nx = dx / l, ny = dy / l, d = (nx * (K[0] + x) + ny * (K[1] + y)) / 2, ox = dir > 0 ? 0 : -W, c = dir > 0 ? W : 0;
  const rect = [[ox, 0], [ox + W, 0], [ox + W, H], [ox, H]], stay = cut(rect, nx, ny, d, false), up = cut(rect, nx, ny, d, true);
  const over = up.map(p => { const t = 2 * (p[0] * nx + p[1] * ny - d); return [p[0] - t * nx, p[1] - t * ny]; });
  L.fr.style.clipPath = pgon(stay, p => [p[0] - ox, p[1]]);
  L.bk.style.transform = `matrix(${2 * nx * nx - 1},${2 * nx * ny},${-2 * nx * ny},${1 - 2 * ny * ny},${c * (1 - 2 * nx * nx) + 2 * d * nx},${-2 * nx * ny * c + 2 * d * ny})`;
  L.bk.style.clipPath = pgon(up, p => [c - p[0], p[1]]);
  L.s1.style.clipPath = pgon(up); L.s2.style.clipPath = L.bl.style.clipPath = pgon(over);
  const a = Math.atan2(ny, nx) * 180 / Math.PI, k = Math.max(0, Math.min(1, l / (W * .5)) * Math.min(1, (2 * W - l) / (W * .35) + .15));
  for (const [e, r] of [[L.s1.firstElementChild, a], [L.s2.firstElementChild, a + 180]]) { e.style.left = (K[0] + x) / 2 + "px"; e.style.top = (K[1] + y) / 2 + "px"; e.style.transform = `rotate(${r}deg)`; e.style.opacity = k; }
  L.bl.style.opacity = k;
}
function glide(to, done, ms, up) {
  const a = [...L.P], t0 = performance.now(), mine = L;
  cancelAnimationFrame(raf);
  const go = t => {
    if (L !== mine || !open()) return;
    const e = Math.min(1, Math.max(0, (t - t0) / ms)), p = e < .5 ? 2 * e * e : 1 - Math.pow(2 - 2 * e, 2.3) / 2;
    pull([a[0] + (to[0] - a[0]) * p, a[1] + (to[1] - a[1]) * p + (L.top ? 1 : -1) * up * Math.sin(Math.PI * p)]);
    if (e < 1) raf = requestAnimationFrame(go); else done();
  };
  raf = requestAnimationFrame(go);
}
function finish(turn) {
  busy = true;
  const far = turn !== L.rev ? L.E : L.K, dist = Math.hypot(far[0] - L.P[0], far[1] - L.P[1]) / (2 * L.W), g = L.g;
  glide(far, () => { if (turn) at = g; L = null; busy = false; render(); ahead(); }, 260 + dist * (680 + Math.random() * 180), L.W * (.22 + Math.random() * .26) * Math.min(1, dist * 1.2));
}
async function flip(d, to) {
  if (busy || drag) return;
  const g = to != null ? to : first() + d * step();
  if (g < 0 || g >= idx.length) return;
  DY.zoom.off();
  DY.unselect();
  busy = true;
  await DY.need([g - 1, g, g + 1, first(), first() + 1].filter(n => n >= 0 && n < idx.length));
  busy = false;
  if (!open() || month) return;
  if (matchMedia("(prefers-reduced-motion:reduce)").matches) { at = g; render(); ahead(); return; }
  L = null;
  if (lift(d, Math.random() < .2, g)) finish(true);   // now and then from the top corner, like a hand would
}

/* ---------- the hand on the book: pull a corner, click a page to turn it, click a title to open it ---------- */
const point = e => { const r = book().rvRect(), z = ZF(); return { x: e.clientX / z - r.left, y: e.clientY / z - r.top, w: r.width, h: r.height }; };   // in page pixels, zoomed or not (app.js)
function openTitle(key) {   // Back, and "Go back to Diary", return to this very page
  current = "diary/" + keyOf(first()); history.replaceState(null, "", "#/" + current);
  location.hash = "#/title/" + encodeURIComponent(key);
}
function wire(b) {
  DY.zoom.wire(b, () => {   // two fingers: the page being pulled goes back; not while one turns, nor in Arrange (diaryzoom.js)
    if (busy || DY.arr) return false;
    drag = null; if (L) render();
    return true;
  });
  b.addEventListener("pointerdown", e => {
    if (busy || e.button) return;
    if (DY.arr) { DY.grab(e); return; }
    if (!e.isPrimary || DY.zoom.busy()) return;   // a second finger never turns a page
    if (DY.zoom.on()) { DY.zoom.down(e); return; }
    const p = point(e), it = e.target.closest(".d-it[data-key]");
    drag = { x: e.clientX, y: e.clientY, d: p.x > p.w * (two() ? .5 : .35) ? 1 : -1, top: p.y < p.h * .35, key: it && it.dataset.key, id: e.pointerId };
  });
  b.addEventListener("pointermove", e => {
    if (DY.arr) { DY.move(e); return; }
    if (DY.zoom.on()) { DY.zoom.move(e); return; }
    if (!drag) { ear(e); return; }
    const dx = (e.clientX - drag.x) / ZF(), p = point(e);
    if (!drag.on) {
      if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 6) return;
      if (!two()) drag.d = dx < 0 ? 1 : -1;   // one page: the way it is dragged
      if (L && L.d !== drag.d) L = null;
      cancelAnimationFrame(raf);
      if (!L && !lift(drag.d, drag.top)) { drag = null; return; }
      drag.on = 1;
      try { b.setPointerCapture(drag.id); } catch (x) { /* the pointer is gone */ }
    }
    if (L.rev) pull([-L.W + dx * 2, (L.top ? 0 : L.H) + (L.top ? 1 : -1) * Math.sin(Math.min(1, Math.max(0, dx / L.W)) * Math.PI) * L.W * .3]);
    else pull([p.x - L.X0, p.y - MT]);
  });
  const drop = e => {
    if (DY.arr) { DY.drop(e); return; }
    if (DY.zoom.on()) { const key = DY.zoom.up(e); drag = null; if (key) openTitle(key); return; }
    const g = drag, up = e.type === "pointerup";
    drag = null;
    if (!g) return;
    if (g.on) { if (L) finish(up && (e.clientX - g.x) / ZF() * -L.d > L.W * .18); }
    else if (up && g.key) openTitle(g.key);
    else if (up && L && L.d === g.d) finish(true);
    else if (up) flip(g.d);
  };
  b.addEventListener("pointerup", drop); b.addEventListener("pointercancel", drop);
  b.addEventListener("pointerleave", () => { if (L && !drag && !busy && !L.leave) { L.leave = 1; glide(L.K, () => { L = null; render(); }, 200, 0); } });
}
function ear(e) {   // the corner lifts a little under the pointer
  if (busy || e.pointerType === "touch") return;
  const p = point(e), low = p.h - p.y < 80, d = low && p.w - p.x < 80 ? 1 : low && p.x < 80 && two() ? -1 : 0;
  if (L && !L.leave && !d) { L.leave = 1; glide(L.K, () => { L = null; render(); }, 200, 0); }
  else if (!L && d && lift(d, false)) glide([L.K[0] - d * PW * sc * .13, L.K[1] - PH * sc * .075], () => {}, 240, 0);
}
document.addEventListener("keydown", e => {
  if (!open() || !$("modal").hidden || !$("pal").hidden || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
  const d = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
  if (DY.arr) DY.key(e);
  else if (d) { e.preventDefault(); if (month) turnMonth(d); else flip(d); }
});
let rt = 0, wide = innerWidth;   // a phone changes height when its bar hides: the enlarged page stays
window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => { if (open() && !month && !busy && !drag && !(DY.zoom.on() && innerWidth === wide) && document.activeElement.id !== "dyWr") redraw(); wide = innerWidth; }, 150); });
})();
