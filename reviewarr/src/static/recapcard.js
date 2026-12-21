/* THE YEAR IN REVIEW (0.9.1): the picture to share, 1080 x 1440, drawn on a canvas: what is on the page is exactly what is
   downloaded. It must make sense to somebody who has never seen Reviewarr, so every number says what it is. */
"use strict";
window.RC = window.RC || {};
(() => {
const W = 1080, HH = 1440, M = 56, CREAM = "#f4ead2", INK = "#1b1613", RED = "#b3201f", GREY = "#6d6052";
const SERIF = '"Abril Fatface",Georgia,serif', SANS = 'Inter,system-ui,"Segoe UI",sans-serif';
const load = src => new Promise(ok => { if (!src) { ok(null); return; } const i = new Image(); i.onload = () => ok(i); i.onerror = () => ok(null); i.src = src; });
let job = 0;

function text(g, t, x, y, size, o = {}) {   // one line, cut with … when it does not fit; returns its width
  g.font = `${o.weight || 400} ${size}px ${o.serif ? SERIF : SANS}`; g.fillStyle = o.color || INK; g.textAlign = o.align || "left"; g.textBaseline = "alphabetic";
  let s = String(t);
  if (o.max && g.measureText(s).width > o.max) { while (s.length > 1 && g.measureText(s + "…").width > o.max) s = s.slice(0, -1); s = s.trimEnd() + "…"; }
  g.fillText(s, x, y);
  return g.measureText(s).width;
}
function lines(g, t, size, max, most, o = {}) {   // the text folded in at most so many lines
  g.font = `${o.weight || 400} ${size}px ${o.serif ? SERIF : SANS}`;
  const out = [""];
  for (const w of String(t).split(/\s+/)) { const n = (out.at(-1) + " " + w).trim(); if (g.measureText(n).width <= max || !out.at(-1)) out[out.length - 1] = n; else out.push(w); }
  if (out.length > most) { out.length = most; out[most - 1] += "…"; }
  return out;
}
function cover(g, img, x, y, w, h, r, title) {   // a poster cut to its frame; a plain one with the title when there is none
  g.save(); g.beginPath(); g.roundRect(x, y, w, h, r); g.clip();
  if (img) { const k = Math.max(w / img.naturalWidth, h / img.naturalHeight), iw = img.naturalWidth * k, ih = img.naturalHeight * k; g.drawImage(img, x + (w - iw) / 2, y + (h - ih) / 2, iw, ih); }
  else {
    const a = hue(title) % 360, f = g.createLinearGradient(x, y, x, y + h); f.addColorStop(0, `hsl(${a} 45% 36%)`); f.addColorStop(1, `hsl(${(a + 60) % 360} 55% 15%)`);
    g.fillStyle = f; g.fillRect(x, y, w, h);
    if (w > 150) lines(g, title, 30, w - 30, 4, { serif: 1 }).forEach((s, i, l) => text(g, s, x + 16, y + h - 20 - (l.length - 1 - i) * 34, 30, { serif: 1, color: "#fff", max: w - 30 }));
  }
  g.restore();
}

/* what stands on it: the best title large, up to four others beside it */
function chosen(P) {
  const name = { "Best movie": "Movie of the year", "Best show": "Show of the year", "Best anime": "Anime of the year" };
  const rows = (P.awards || []).map(a => ({ img: a.img, title: a.title, what: name[a.award] || a.award, score: fmtN(a.score) }));
  const add = (x, what) => { if (x && x.title && !rows.some(r => r.title === x.title)) rows.push({ img: x.img, title: x.title, what, score: "" }); };
  add(P.top, "Most watched");
  (P.top ? P.top.picks : []).forEach(x => add(x, "Among the most watched"));
  (P.months || []).filter(Boolean).forEach(x => add(x, "Watched this year"));
  return rows.slice(0, 5);
}
function facts(P) {
  const out = [], r = (P.records || []).find(x => x[2] === "The longest marathon"), s = (P.records || []).find(x => x[2] === "The longest streak");
  if (r) out.push([r[0] + " in a day", "episodes of " + r[3].split(",")[0]]);
  else if (s) out.push([s[0] + " days", "in a row with something on"]);
  if (P.genre) out.push([P.genre[0], "the favourite genre, " + plural(P.genre[1], "title") + " out of " + P.titles]);
  if (P.face) out.push([P.face.actors.name, "the face seen most, in " + plural(P.face.actors.n, "title")]);
  if (out.length < 3 && P.words) out.push([P.words.n.toLocaleString("en"), "words written in reviews"]);
  return out.slice(0, 3);
}

RC.card = async (canvas, D, o) => {
  const P = D.pages, me = ++job, rows = chosen(P), pics = await Promise.all(rows.map(r => load(r.img)));
  if (me !== job) return;   // asked again meanwhile
  const g = canvas.getContext("2d"), n = P.opening, right = W - M;
  g.fillStyle = CREAM; g.fillRect(0, 0, W, HH);
  // the head
  const yw = text(g, D.year, right, 190, 168, { serif: 1, color: RED, align: "right" });
  text(g, o.name ? o.name + "’s year" : "My year", M, 118, 66, { serif: 1, max: right - M - yw - 30 });
  text(g, "at the movies", M, 186, 66, { serif: 1 });
  const seen = [n.hours ? plural(n.hours, "hour") + " of" : "", [n.movies ? plural(n.movies, "movie") : "", n.shows ? plural(n.shows, "show") : ""].filter(Boolean).join(" and "), n.reviews ? (n.movies || n.shows ? ", and " : "") + plural(n.reviews, "review") + " written" : ""];
  text(g, (seen[0] + " " + seen[1] + seen[2]).trim() + ".", M, 238, 28, { max: right - M });
  // the titles
  const top = 296, bw = 310, bh = 465;
  if (rows.length) {
    cover(g, pics[0], M, top, bw, bh, 12, rows[0].title);
    if (rows[0].score) { g.fillStyle = "#ffc94d"; g.beginPath(); g.arc(M + bw - 4, top + 34, 60, 0, 7); g.fill(); text(g, rows[0].score, M + bw - 4, top + 54, 56, { serif: 1, align: "center" }); }
    text(g, rows[0].what, M, top + bh + 36, 25, { color: GREY, max: bw });
    text(g, rows[0].title, M, top + bh + 78, 38, { serif: 1, max: bw + 10 });
  }
  const rx = M + bw + 74, rh = 134;
  rows.slice(1).forEach((r, i) => {
    const y = top + i * rh + (rows.length < 5 ? (5 - rows.length) * rh / 2 : 0), w = r.score ? text(g, r.score, right, y + 76, 54, { serif: 1, color: RED, align: "right" }) : 0;
    cover(g, pics[i + 1], rx, y, 78, 117, 7, r.title);
    text(g, r.what, rx + 104, y + 48, 25, { color: GREY, max: right - rx - 124 - w });
    text(g, r.title, rx + 104, y + 86, 33, { weight: 700, max: right - rx - 124 - w });
  });
  // a line from a review
  let y = 892;
  if (o.line) {
    const l = lines(g, "“" + o.line.text + "”", 39, right - M, 3, { serif: 1 }), h = l.length * 48 + 88;
    g.fillStyle = RED; g.fillRect(0, y, W, h);
    l.forEach((s, i) => text(g, s, M, y + 58 + i * 48, 39, { serif: 1, color: CREAM }));
    text(g, "From " + (o.name ? o.name + "’s" : "my") + " review of " + o.line.title + ", " + o.line.day, M, y + 58 + l.length * 48 - 4, 25, { color: CREAM, max: right - M });
    y += h;
  }
  // three facts and the movie this year would be, in the room that is left
  const f = facts(P), movie = P.film ? lines(g, P.film.name, 47, 800, 2, { serif: 1 }) : [], foot = HH - (movie.length > 1 ? 190 : 150), cw = (right - M - 60) / 3, fy = y + (foot - y) / 2 - 44;
  f.forEach((x, i) => {
    const fx = M + i * (cw + 30), head = lines(g, x[0], 39, cw, 2, { serif: 1 });
    head.forEach((s, k) => text(g, s, fx, fy + 30 + k * 42, 39, { serif: 1, max: cw }));
    lines(g, x[1], 25, cw, 2).forEach((s, k) => text(g, s, fx, fy + 30 + head.length * 42 - 6 + k * 32, 25));
  });
  g.fillStyle = INK; g.fillRect(M, foot, right - M, 4);
  if (P.film) { text(g, "If this year were a movie:", M, foot + 48, 25); movie.forEach((s, i) => text(g, s, M, foot + 98 + i * 50, 47, { serif: 1, max: right - M })); }   // whole, on two lines when it needs them
  text(g, "Made with Reviewarr", W - 24, HH - 18, 17, { color: GREY, align: "right" });
};
})();
