/* ======================================================================
   STATS › WATCH TIME (0.8.10): soft curves for Movies, Shows and Anime,
   each line in a gradient of its own colours, a glow, no bars. Its own range: 7 days, 30 days, 1 year, All (with a
   past year chosen at the top of Stats: that year by month or by week). The point under the mouse shows a label
   with the total and a tip with the titles and the reviews of that day; the totals of the range sit under the chart,
   the three kinds on the right. Uses app.js helpers at call time (esc, showTip, hideTip, fmtDate, plural, pref).
   ====================================================================== */
const WT_KINDS = [["m", "Movies", "#26c6da", "#4ee39a"], ["s", "Shows", "#f6b93b", "#f2706b"], ["a", "Anime", "#b49bff", "#6f9bff"]];   // each line fades from one colour to a close one
let wtRange = null, wtPts = [];
/* 0.8.11 (4K screen): drawn at the panel's real width, never stretched (a stretched SVG turned the dots
   into ovals and widened the text); wtGeo keeps the sizes of the last drawing for the dots under the mouse */
let wtW = 640, wtGeo = null, wtResize = null;
function wtRanges(w) { return w.past ? [["month", "By month"], ["week", "By week"]] : [["7", "7 days"], ["30", "30 days"], ["365", "1 year"], ["all", "All"]]; }
function wtDay(s) { return new Date(s + "T12:00:00"); }
function wtPoints(w, range) {
  const byDay = {}; (w.days || []).forEach(d => { byDay[d.d] = d; });
  const empty = label => ({ label, m: 0, s: 0, a: 0, mt: [], st: [], at: [], mk: [], ne: 0, na: 0, r: [] });
  const add = (p, d) => { if (!d) return p; ["m", "s", "a", "ne", "na"].forEach(k => { p[k] += d[k] || 0; });
    ["mt", "st", "at", "r"].forEach(k => (d[k] || []).forEach(t => { if (!p[k].includes(t) && p[k].length < 4) p[k].push(t); }));
    (d.mk || []).forEach(k => { if (!p.mk.includes(k)) p.mk.push(k); }); return p; };
  const iso = d => d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
  const fmt = d => d.toLocaleDateString(undefined, { day: "numeric", month: "short" });
  if (range === "7" || range === "30") {
    const n = Number(range), end = wtDay(w.to), out = [];
    for (let i = n - 1; i >= 0; i--) { const d = new Date(end); d.setDate(d.getDate() - i); out.push(add(empty(fmt(d)), byDay[iso(d)])); }
    return out;
  }
  if (range === "365" || range === "week") {
    const start = range === "week" ? wtDay(w.from) : (() => { const d = wtDay(w.to); d.setDate(d.getDate() - 363); return d; })();
    const out = [];
    for (let k = 0; k < 52; k++) {
      const a = new Date(start); a.setDate(a.getDate() + k * 7);
      const p = empty(fmt(a)); p.tip = "Week of " + fmt(a);
      for (let i = 0; i < 7; i++) { const d = new Date(a); d.setDate(d.getDate() + i); add(p, byDay[iso(d)]); }
      out.push(p);
    }
    return out;
  }
  if (range === "month") {   // a past year: its twelve months, from the days of that year
    return Array.from({ length: 12 }, (_, m) => { const p = empty(new Date(2000, m, 1).toLocaleDateString(undefined, { month: "short" })); p.tip = new Date(2000, m, 1).toLocaleDateString(undefined, { month: "long" });
      (w.days || []).filter(d => wtDay(d.d).getMonth() === m).forEach(d => add(p, d)); return p; });
  }
  const agg = (x, label, tip) => Object.assign(empty(label), { m: x.m, s: x.s, a: x.a, ne: x.ne || 0, na: x.na || 0, nmk: x.mk || 0, nr: x.r || 0, tip });
  const weeks = w.weeks || [];   // All: never more than 120 points: weeks, then months (up to 10 years), then years
  if (weeks.length && weeks.length <= 120) {
    return weeks.map(x => { const d = wtDay(x.k); return agg(x, fmt(d), "Week of " + d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })); });
  }
  const months = w.months || [];
  if (months.length > 120) {
    const years = {}; months.forEach(x => { const y = x.k.slice(0, 4); years[y] = years[y] || Object.assign(empty(y), {}); ["m", "s", "a"].forEach(k => { years[y][k] += x[k]; }); });
    return Object.values(years);
  }
  return months.map(x => { const d = new Date(x.k + "-15T12:00:00"); return agg(x, d.toLocaleDateString(undefined, { month: "short", year: "2-digit" }), d.toLocaleDateString(undefined, { month: "long", year: "numeric" })); });
}
function wtCurve(xy, base) {   // Catmull-Rom through every point, as cubic Béziers (never below the axis)
  if (xy.length < 2) return xy.length ? `M${xy[0][0]} ${xy[0][1]}` : "";
  let d = `M${xy[0][0].toFixed(1)} ${xy[0][1].toFixed(1)}`;
  for (let i = 0; i < xy.length - 1; i++) {
    const p0 = xy[i - 1] || xy[i], p1 = xy[i], p2 = xy[i + 1], p3 = xy[i + 2] || p2;
    const c1 = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6], c2 = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
    if (p1[1] >= base || p2[1] >= base) { c1[1] = Math.min(c1[1], base); c2[1] = Math.min(c2[1], base); }   // a flat zero stays flat
    d += ` C${c1[0].toFixed(1)} ${Math.min(c1[1], base).toFixed(1)},${c2[0].toFixed(1)} ${Math.min(c2[1], base).toFixed(1)},${p2[0].toFixed(1)} ${p2[1].toFixed(1)}`;
  }
  return d;
}
function wtNice(max) {   // the top of the axis: four steps of a round size (0.5 h, 1 h, 2 h, 5 h…)
  const steps = [0.25, 0.5, 1, 2, 3, 5, 10, 15, 20, 25, 50, 100, 250, 500];
  return 4 * (steps.find(s => 4 * s >= max) || Math.ceil(max / 400) * 100);
}
function watchTimeHTML(s) {
  const w = s.watch || { days: [], months: [] }, ranges = wtRanges(w);
  if (!wtRange || !ranges.some(([k]) => k === wtRange)) wtRange = ranges[w.past ? 0 : 1][0];
  const pts = wtPoints(w, wtRange); wtPts = pts;
  const W = Math.max(280, Math.round(wtW)), H = 140, L = 34, R = 10, T = 10, B = 22, n = pts.length;
  const top = wtNice(Math.max(0.5, ...pts.map(p => Math.max(p.m, p.s, p.a))));
  wtGeo = { W, H, L, R, T, B, n, top };
  const x = i => L + (n < 2 ? (W - L - R) / 2 : i * (W - L - R) / (n - 1)), y = v => T + (1 - v / top) * (H - T - B);
  const grid = [0, 0.25, 0.5, 0.75, 1].map(f => `<line x1="${L}" x2="${W - R}" y1="${y(top * f).toFixed(1)}" y2="${y(top * f).toFixed(1)}" class="wtg"/><text x="${L - 6}" y="${(y(top * f) + 3.5).toFixed(1)}" class="wty">${esc(Math.round(top * f * 10) / 10)}h</text>`).join("");
  const every = Math.max(1, Math.ceil(n / Math.max(4, Math.min(12, Math.floor((W - L - R) / 110)))));   // a date label every ~110 px
  // 0.8.13: the last date always shows; the regular one before it gives way when the two would touch
  const marks = pts.map((p, i) => i).filter(i => i % every === 0);
  if (n > 1 && marks[marks.length - 1] !== n - 1) { if (n - 1 - marks[marks.length - 1] < every * 0.75 && marks.length > 1) marks.pop(); marks.push(n - 1); }
  const xl = marks.map(i => `<text x="${x(i).toFixed(1)}" y="${H - 6}" class="wtx${i === n - 1 && n > 1 ? " wtxe" : i === 0 ? " wtxs" : ""}">${esc(pts[i].label)}</text>`).join("");
  const used = WT_KINDS.filter(([k]) => pts.some(p => p[k] > 0));
  const lines = used.map(([k, , c1, c2]) => `<linearGradient id="wtg-${esc(k)}" x1="0" x2="1" y1="0" y2="0"><stop offset="0" stop-color="${esc(c1)}"/><stop offset="1" stop-color="${esc(c2)}"/></linearGradient>`).join("");
  const paths = used.map(([k]) => `<path d="${esc(wtCurve(pts.map((p, i) => [x(i), y(p[k])]), y(0)))}" class="wtl" stroke="url(#wtg-${esc(k)})"/>`).join("");
  const hit = pts.map((p, i) => `<rect x="${(x(i) - (W - L - R) / Math.max(1, n - 1) / 2).toFixed(1)}" y="0" width="${((W - L - R) / Math.max(1, n - 1)).toFixed(1)}" height="${H}" fill="transparent" data-wt="${esc(i)}"/>`).join("");
  const sum = k => pts.reduce((a, p) => a + (p[k] || 0), 0), hours = sum("m") + sum("s") + sum("a");
  const all = wtRange === "all", T0 = w.totals || {};
  const movies = all ? (T0.movies || 0) : new Set(pts.flatMap(p => p.mk)).size, reviews = all ? (T0.r || 0) : pts.reduce((a, p) => a + p.r.length, 0);
  const rangeName = (ranges.find(([k]) => k === wtRange) || ["", ""])[1].toLowerCase();
  const chips = `<div class="wtrng">${ranges.map(([k, l]) => `<button type="button" class="${esc(k === wtRange ? "on" : "")}" data-wtr="${esc(k)}">${esc(l)}</button>`).join("")}</div>`;
  return `<div class="wthead"><h3>Watch time</h3>${chips}</div>
    <div class="wtbox"><svg viewBox="0 0 ${esc(W)} ${esc(H)}" width="${esc(W)}" height="${esc(H)}" class="wtsvg" id="wtsvg"><defs>${lines}<filter id="wtglow" x="-5%" y="-20%" width="110%" height="140%"><feGaussianBlur stdDeviation="3" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs>
      ${grid}${xl}<g filter="url(#wtglow)">${paths}</g><g id="wtdot"></g>${hit}</svg></div>
    <div class="wtstrip"><div class="wttot"><span><b>${esc(Math.round(hours))} h</b>${esc(w.past ? "in " + s.period : "in " + rangeName.replace("all", "all time"))}</span><span><b>${esc(movies)}</b>${esc(movies === 1 ? "movie" : "movies")}</span><span><b>${esc(all ? T0.ne || 0 : sum("ne"))}</b>${esc((all ? T0.ne : sum("ne")) === 1 ? "episode" : "episodes")}</span>${(all ? T0.na : sum("na")) ? `<span><b>${esc(all ? T0.na : sum("na"))}</b>anime ep.</span>` : ""}<span><b>★ ${esc(reviews)}</b>${esc(reviews === 1 ? "review" : "reviews")}</span></div>
      <div class="wtleg">${WT_KINDS.map(([k, l, c1, c2]) => `<span><i style="border-color:${esc(c1)};box-shadow:0 0 0 1px ${esc(c2)} inset"></i>${esc(l)}</span>`).join("")}</div></div>`;
}
function wtPlaceTip(anchor, box) {   // beside the dots, its bottom 16 px above the highest one
  const tip = $("tip"); if (!anchor || tip.hidden) return;
  const a = anchor.rvRect(), pb = box.rvRect(), w = tip.offsetWidth, h = tip.offsetHeight;
  const cx = a.left + a.width / 2, cy = a.top + a.height / 2;
  let left = cx + 16;
  if (left + w > Math.min(pb.right, zW()) - 8) left = cx - 16 - w;
  // 0.8.11: it may rise above the panel (only the window stops it), so a tall tip never covers the dots; with no
  // room above them at all it goes under them, 16 px below the lowest point of the chart
  let top = cy - h - 16;
  if (top < 8) top = Math.min(zH() - h - 8, cy + 16);
  tip.style.left = Math.max(8, left) + "px"; tip.style.top = Math.max(8, top) + "px";
}
function wireWatchTime(s, box) {
  const bw = box.querySelector(".wtbox") ? box.querySelector(".wtbox").clientWidth : 0;
  if (bw && Math.abs(bw - wtW) > 2) { wtW = bw; box.innerHTML = watchTimeHTML(s); wireWatchTime(s, box); return; }   // first drawing: its real width
  if (wtResize) window.removeEventListener("resize", wtResize);
  let t = 0;
  wtResize = () => { clearTimeout(t); t = setTimeout(() => { if (box.isConnected) wireWatchTime(s, box); else window.removeEventListener("resize", wtResize); }, 150); };
  window.addEventListener("resize", wtResize);
  box.querySelectorAll("[data-wtr]").forEach(b => b.onclick = () => { wtRange = b.dataset.wtr; box.innerHTML = watchTimeHTML(s); wireWatchTime(s, box); });
  const svg = box.querySelector("#wtsvg"); if (!svg) return;
  svg.onmouseover = e => {
    const r = e.target.closest("[data-wt]"); if (!r) return;
    const i = Number(r.dataset.wt), p = wtPts[i], tot = p.m + p.s + p.a;
    const { W, L, R, n, top, H, T, B } = wtGeo;   // the sizes of the drawing on the page
    const x = L + (n < 2 ? (W - L - R) / 2 : i * (W - L - R) / (n - 1)), y = v => T + (1 - v / top) * (H - T - B);
    const hi = Math.max(p.m, p.s, p.a);
    svg.querySelector("#wtdot").innerHTML = (tot ? WT_KINDS.filter(([k]) => p[k] > 0).map(([k, , c1]) => `<circle cx="${x.toFixed(1)}" cy="${y(p[k]).toFixed(1)}" r="4" class="wtd" stroke="${esc(c1)}"/>`).join("") : "") +
      `<circle id="wtanchor" cx="${x.toFixed(1)}" cy="${y(hi).toFixed(1)}" r="1" fill="transparent"/>`;
    const line = (k, l, h, t) => h ? `<div><b style="color:${esc((WT_KINDS.find(x => x[0] === k) || [])[2])}">${esc(l)} ${esc(Math.round(h * 10) / 10)} h</b>${t.length ? " · " + esc(t.join(", ")) : ""}</div>` : "";
    const extra = p.nmk || p.ne || p.na ? `<div class="muted">${esc([p.nmk ? plural(p.nmk, "movie") : "", p.ne ? plural(p.ne, "episode") : "", p.na ? p.na + " anime ep." : ""].filter(Boolean).join(" · "))}</div>` : "";
    const revs = p.r.length ? `<div style="color:var(--gold)">★ you reviewed ${esc(p.r.join(", "))}</div>` : p.nr ? `<div style="color:var(--gold)">★ ${esc(plural(p.nr, "review"))}</div>` : "";
    showTip(svg.querySelector("#wtanchor") || r, `<b>${esc(p.tip || p.label)} · ${esc(tot ? Math.round(tot * 10) / 10 + " h" : "nothing watched")}</b>${extra}${line("m", "Movies", p.m, p.mt)}${line("s", "Shows", p.s, p.st)}${line("a", "Anime", p.a, p.at)}${revs}`);
    wtPlaceTip(svg.querySelector("#wtanchor"), box);
  };
  svg.onmouseleave = () => { svg.querySelector("#wtdot").innerHTML = ""; hideTip(); };
}
