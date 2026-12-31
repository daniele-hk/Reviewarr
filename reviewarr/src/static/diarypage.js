/* THE DIARY (0.9.0): how a page is made. DY.idx is the list of days [[day, quiet, theme]]; DY.info[day] what the server
   says about a day; DY.st[day] the state of its page:
   { items, salt (how many times it was made again), pap (paper changed by hand), th (theme chosen by hand), hand (changed
     by hand), done (the day is over: the page never changes by itself again), seen (ids of the pieces it already met),
     lk (the look it was frozen with) }. A day not over and not touched by hand is simply composed again. */
"use strict";
(() => {
const { rng, pick, rnd, shuf, STK, DOD, WORDS, TAPES, THEMES, ONLY, BACK, SCENE, tile, tint, S, draw, flat } = DY;
const FORMAT = 5;   // of a saved page (diary.py)
const PW = 500, PH = 690, PAPER = ["", "d-ruled", "d-grid", "d-dots"];
const idx = DY.idx = [], info = DY.info = {}, st = DY.st = {};
const keyOf = n => idx[n] && idx[n][0];
const WD = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const MO = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const ymd = d => { const p = String(d).split("-").map(Number); return new Date(p[0], p[1] - 1, p[2]); };

/* ---------- the day of the year ---------- */
function special(d) {
  const m = d.getMonth() + 1, g = d.getDate();
  if (m === 12 && g >= 24 && g <= 26) return "christmas";
  if ((m === 12 && g === 31) || (m === 1 && g === 1)) return "newyear";
  if (m === 2 && g === 14) return "valentine";
  if (m === 10 && g === 31) return "spooky";
  return g === 13 && d.getDay() === 5 ? "friday13" : "";
}
const SOUTH = ["AU", "NZ", "AR", "CL", "ZA", "UY", "BR", "PE", "BO", "PY"];
function season(d) {   // turned round for the countries of the south
  const q = Math.floor((d.getMonth() + 1) % 12 / 3), s = (q + (SOUTH.includes((REGIONS || {}).cinema) ? 2 : 0)) % 4;
  return ["winter", "spring", "summer", "autumn"][s];
}
/* The theme a day takes by itself: its genre (at least 70% of the day, told by the server), else the special day, else
   now and then the season, so a whole winter is not all snow. */
function autoTheme(n) {
  const [day, quiet, th] = idx[n], d = ymd(day);
  if (THEMES[th]) return th;
  return quiet > 1 ? "" : special(d) || (rng("season" + day)() < (quiet ? .4 : .22) ? season(d) : "");
}
const theme = n => { const s = st[keyOf(n)]; return s && s.th != null && (s.th === "" || THEMES[s.th]) ? s.th : s && s.lk && s.done ? s.lk[0] : autoTheme(n); };
/* Which look a themed page takes. Days in a row with the same theme go through the looks one after the other from a
   random start, so neighbours are always different; two looks out of six leave the paper free. */
const LOOKS = ["drawing", "free", "pattern", "scene", "plain", "scene2"], BARE = /^(free|plain)$/;   // a theme chosen by hand is always drawn: never one of the two bare ones
function look(n) {
  const t = theme(n), s = st[keyOf(n)] || {};
  if (!t) return null;
  if (s.done && s.lk && s.lk[0] === t && !(s.th && BARE.test(s.lk[1]))) return { t, w: s.lk[1], tint: s.lk[2], mir: !!s.lk[3] };
  let k = 0;
  while (n - k - 1 >= 0 && k < 60 && autoTheme(n - k - 1) === t) k++;
  const r = rng("look" + t + keyOf(n - k)), start = Math.floor(r() * 6), ts = Math.floor(r() * 4), i = k + (s.salt || 0) + (s.pap || 0), T9 = THEMES[t];
  const list = s.th ? LOOKS.filter(x => !BARE.test(x) && x !== "scene2") : LOOKS;   // scene2: the same scene, so the next click always changes the drawing
  let w = list[(start + i) % list.length];
  if (T9.season === 2) w = i % 2 ? "pattern" : "drawing";
  else if (T9.season) w = /scene|free/.test(w) ? "drawing" : w;
  return { t, w, tint: w === "free" ? -1 : T9.season === 2 ? 0 : (ts + i) % 4, mir: (r() > .5) !== (i % 2 === 1) };
}
function backdrop(n, k) {
  if (!k || k.w === "free" || k.w === "plain") return "";
  const s = st[keyOf(n)], r = rng("bk" + keyOf(n) + s.salt + "/" + (s.pap || 0));
  const art = k.w === "pattern" ? tile(k.t, r) : ((/^scene/.test(k.w) && SCENE[k.t]) || BACK[k.t])(r);
  const flip = k.mir && !["war", "friday13"].includes(k.t);   // these two have writing
  return `<div class="d-bkd"><svg viewBox="0 0 500 690" fill="none" stroke="currentColor"${flip ? ' style="transform:scaleX(-1)"' : ""}>${art}</svg></div>`;
}

/* ---------- measuring and placing ---------- */
const itHTML = (i, j) => `<div class="d-it" data-i="${j}"${i.key ? ` data-key="${esc(i.key)}" title="${esc(i.title || "")}"` : ""} style="left:${+i.x || 0}px;top:${+i.y || 0}px;${+i.ww ? `width:${+i.ww}px;` : ""}transform:rotate(${+i.r || 0}deg) scale(${+i.z || 1})">${draw(i)}</div>`;
function measure(items) {
  let m = document.querySelector(".dymeas");
  if (!m) { m = document.createElement("div"); m.className = "dymeas"; document.body.appendChild(m); }
  m.innerHTML = `<div class="d-pg" style="position:relative;transform:none">${items.map(itHTML).join("")}</div>`;
  [...m.firstChild.children].forEach((e, j) => { items[j].w = e.offsetWidth; items[j].h = e.offsetHeight; });
  m.innerHTML = "";
}
function bb(i, pad = 0) {   // the box around a turned piece
  const a = Math.abs(i.r || 0) * Math.PI / 180, z = i.z || 1, c = Math.abs(Math.cos(a)), s = Math.abs(Math.sin(a));
  const W = (i.w * c + i.h * s) * z + pad * 2, H = (i.h * c + i.w * s) * z + pad * 2, cx = i.x + i.w / 2, cy = i.y + i.h / 2;
  return [cx - W / 2, cy - H / 2, cx + W / 2, cy + H / 2];
}
const ov = (a, b) => Math.max(0, Math.min(a[2], b[2]) - Math.max(a[0], b[0])) * Math.max(0, Math.min(a[3], b[3]) - Math.max(a[1], b[1]));

/* A rating goes on its own cover, like the ×2, else on its own review: always over an edge on a full page (busy), where it
   must be plain whose it is; with few ratings it may also stand just beside it. On a review less of it covers the words. Where is
   chosen among many tries: never over another piece, over the ×2 or out of the page. Returns how bad the place is. */
function stick(i, h, put, r, full) {
  const [x0, y0, x1, y1] = bb(h), [, , iw, ih] = (i.x = -i.w / 2, i.y = -i.h / 2, bb(i)).map(Math.abs), others = put.filter(q => q !== h);
  const badge = h.times > 1 || (h.eps || []).length > 6 ? [x1 - 48, y1 - 48, x1 + 22, y1 + 18] : null;
  let best = 1e18, bad = 0, at = [0, 0];
  for (let c = 0; c < 160; c++) {
    const s = r() * 4, u = r(), k = h.k === "review" ? rnd(r, .5, .72) : full ? rnd(r, .06, .34) : rnd(r, .2, 1.1);   // a side, a point along it, how far out
    const px = s < 1 ? x0 - iw * k : s < 2 ? x1 + iw * k : x0 + (x1 - x0) * u, py = s < 2 ? y0 + (y1 - y0) * u : s < 3 ? y0 - ih * k : y1 + ih * k;
    i.x = px - i.w / 2; i.y = py - i.h / 2;
    const b = bb(i); let o = 0;
    for (const q of others) o += ov(b, bb(q, q.k === "cover" || q.k === "eps" ? 12 : 0));   // well away from the other covers
    if (badge) o += ov(b, badge);
    if (h.k === "eps") o += ov(b, [x0, y1 - 40, x1, y1]);   // the name of the show stays readable
    const out = Math.max(0, 8 - b[0]) + Math.max(0, b[2] - PW + 8) + Math.max(0, 8 - b[1]) + Math.max(0, b[3] - PH + 8);
    const corner = Math.abs(u - .5), cost = o * 40 + out * 900 + (.5 - corner) * 90 + ov(b, [x0, y0, x1, y1]) * .12;
    if (cost < best) { best = cost; bad = o / (i.w * i.h) + out / 200; at = [i.x, i.y]; }
  }
  i.x = Math.round(at[0]); i.y = Math.round(at[1]);
  return bad;
}
/* the cover or the episodes a rating or a review is about */
const hostOf = (i, l) => (i.of && l.find(q => q.id === i.of)) || (i.k === "rating" && i.id ? l.find(q => q.id === "r" + i.id.slice(1)) : null);   // r:<review>, n:<its rating>
/* two ratings on one cover (the show and its season, say): each tells what it is about */
const twin = (i, l) => { const h = hostOf(i, l); return !!(h && i.what && l.some(q => q !== i && q.k === "rating" && hostOf(q, l) === h)); };
const full = l => l.filter(i => i.k === "rating").length > 2;
/* on a page with more than one title a rating that does not lie on its cover or review carries the title under it */
const crowded = l => l.filter(i => i.k === "rating").length > 1 || l.filter(i => i.k === "cover" || i.k === "eps").length > 1;
function captions(l) {
  const many = crowded(l), near = full(l) ? 0 : 14;
  for (const i of l) if (i.k === "rating") {
    const h = hostOf(i, l);
    i.cap = 0;
    if (twin(i, l)) { i.cap = 2; measure([i]); continue; }
    if (!many || !i.title) continue;
    if (h) { measure([i, h]); if (ov(bb(i), bb(h, near)) > (near ? 0 : i.w * i.h * .04)) continue; }
    i.cap = 1; measure([i]);
  }
}

/* styles that do not suit a piece: long texts in small shapes, two pictures in a frame for four... */
function suits(i, v) {
  const n = i.k === "fact" ? flat(i).length : 0;
  if (i.k === "fact") return !((v === "cutletters" && n > 28) || (v === "circled" && n > 26) || (v === "stamp" && n > 40) || (["burst", "neon", "cassette", "evidence", "label", "admit"].includes(v) && n > 30) || (["screen", "bubble", "marker"].includes(v) && n > 48));
  if (i.k === "eps") return i.eps.length < 3 ? v === "pile" || (v === "fan" && i.eps.length === 2) : i.eps.length > 6 ? v === "pile" : i.eps.length > 4 ? ["scattered", "pile"].includes(v) : !(v === "contact" && i.eps.length % 2);
  if (i.k === "cover") return !(i.night && ["circle", "film", "arch", "tvset", "vhs"].includes(v));
  if (i.k === "date") return !(i.range && !["hand", "thin", "marker"].includes(v));
  return true;
}
function dateItem(n) {
  const [day, quiet] = idx[n], d = ymd(day);
  if (quiet > 1) {
    const e = new Date(d); e.setDate(e.getDate() + quiet - 1);
    return { k: "date", range: 1, wd: "Quiet days", d: d.getMonth() === e.getMonth() ? d.getDate() + "–" + e.getDate() : d.getDate() + " " + MO[d.getMonth()].slice(0, 3) + " – " + e.getDate(), m: MO[e.getMonth()], yr: e.getFullYear() };
  }
  return { k: "date", wd: WD[d.getDay()], d: String(d.getDate()), m: MO[d.getMonth()], yr: d.getFullYear() };
}
const texts = i => Object.assign(i, { text: i.text || "", big: i.big || "", head: i.head || "", title: i.title || "", seed: i.seed || "0" });
const content = p => { const o = Object.assign({}, p); return texts(o); };

/* Composes a page: the date, what must be there (covers, episodes, reviews), the curiosities and some decorations, each
   with a style not used yet on the page. Every piece tries many places and takes the best free one; when the things that
   must be there do not fit, everything gets a little smaller. The same day always gives the same page. */
function compose(n) {
  const day = keyOf(n), v = info[day], s = st[day], tk = theme(n), TH = THEMES[tk] || null, r = rng("day" + day + "/" + s.salt);
  const before = st[keyOf(n - 1)], prev = (before && before.items) || [], bag = {}, sp = special(ymd(day));
  const style = i => {
    const k = i.k;
    if (!bag[k]) {
      const likes = TH ? ({ fact: TH.f, cover: TH.c, review: TH.v, card: DY.CARDS[tk] }[k] || []).filter(x => S[k][x]) : [];
      const l = [...shuf(r, likes).slice(0, k === "fact" ? 1 + Math.floor(r() * 2) : r() < .6 ? 1 : 0), ...shuf(r, Object.keys(S[k]).filter(x => !ONLY[x] || ONLY[x] === tk))].filter((x, j, a) => a.indexOf(x) === j);
      const was = TH ? [] : prev.filter(p => p.k === k).map(p => p.v);
      bag[k] = [...l.filter(x => !was.includes(x)), ...l.filter(x => was.includes(x))];
    }
    const x = bag[k].find(y => suits(i, y)) || Object.keys(S[k]).find(y => suits(i, y)) || bag[k][0];
    bag[k] = bag[k].filter(y => y !== x);
    if (!bag[k].length) delete bag[k];
    return x;
  };
  const big = v.pieces.filter(i => i.k === "cover" || i.k === "eps").length;
  const mk = (i, p) => {
    const o = content(i);
    o.p = p; o.seed = day + "/" + s.salt + "/" + Math.floor(r() * 1e6); o.v = o.v || style(o);
    const t = { cover: 8, eps: 5, fact: 8, review: 4, card: 4, rating: 12, date: 4, sticker: 16, doodle: 20, receipt: 5 }[o.k] || 5;
    o.r = +rnd(r, -t, t).toFixed(1);
    o.ww = Math.round(width(o, big, r));
    return o;
  };
  const date = mk(dateItem(n), 0), must = v.pieces.map(i => mk(i, 1)), nice = shuf(r, v.facts).slice(0, v.quiet ? 3 : 5).map(i => mk(Object.assign({ k: "fact" }, i), 2));
  const free = shuf(r, Object.keys(STK).filter(k => !["moon", "santa", "bauble", "pumpkin"].includes(k) && !prev.some(p => p.v === k))), dol = shuf(r, Object.keys(DOD).filter(k => !prev.some(p => p.v === k)));
  const mine = () => TH ? pick(r, TH.st.filter(x => STK[x])) : free.shift();
  let deco = v.quiet ? [{ k: "sticker", v: TH ? mine() : pick(r, ["cat", "sofa", "plant", "cup", "sleepy", "blanket"]) }, { k: "doodle", v: dol[0] }]
    : [{ k: "sticker", v: mine() }, { k: "doodle", v: dol[0] }, r() > .5 ? { k: "word", text: pick(r, TH && r() < .75 ? TH.w : WORDS) } : { k: "sticker", v: free.shift() }, { k: "doodle", v: dol[1] }, { k: "tape" }, { k: "sticker", v: mine() }];
  if (sp && sp !== tk) deco = [...shuf(r, THEMES[sp].st).slice(0, 2).map(x => ({ k: "sticker", v: x })), ...deco];   // a special day leaves its stickers on any page
  deco = deco.filter((x, j, a) => x.k !== "sticker" || a.findIndex(y => y.v === x.v) === j).map(i => mk(i, 3));
  let all = [date, ...must, ...nice, ...deco];
  if (crowded(must)) must.forEach(i => { if (i.k === "rating") i.cap = twin(i, must) ? 2 : i.title && !hostOf(i, must) ? 1 : 0; });
  measure(all);
  const area = i => i.w * i.h;
  /* the covers first, each followed by its ratings; one cover alone on the page leaves its rating free to wander */
  const art = must.filter(i => i.k === "cover" || i.k === "eps").sort((a, b) => area(b) - area(a)), tied = crowded(must) ? must.filter(i => i.k === "rating" && hostOf(i, must)) : [], of = a => tied.filter(i => hostOf(i, must) === a);
  const rest = must.filter(i => !art.includes(i) && !tied.includes(i)).sort((a, b) => area(b) - area(a));
  all = [date, ...art.flatMap(a => [a, ...of(a)]), ...rest.flatMap(a => [a, ...of(a)]), ...nice, ...deco];
  if (must.filter(i => i.k !== "rating").length > 4) return pack(date, must, nice, deco, r);
  const foc = must.some(i => i.v === "booth") ? pick(r, [.29, .71]) : pick(r, [.4, .5, .6]);
  for (let t = 0, z = 1; ; t++, z *= .94) {
    const put = []; let fail = false;
    for (const i of all) {
      i.z = i.p === 0 || i.p === 3 ? 1 : +z.toFixed(2);
      const host = hostOf(i, put);
      if (tied.includes(i) && host) {
        if (stick(i, host, put, r, full(must)) > .06 && t < 18) { fail = true; break; }
        put.push(Object.assign({}, i));
        continue;
      }
      let best = 1e18, bad = 0, bx = 0, by = 0;
      const side = r() < .5 ? 22 : PW - i.w - 22;
      for (let c = 0; c < 420; c++) {
        i.x = i.p === 0 ? side : rnd(r, 4, PW - i.w - 4); i.y = i.p === 0 ? 24 : rnd(r, 14, PH - i.h - 14);
        const b = bb(i, i.p === 3 ? 2 : 5); let o = 0;
        for (const q of put) o += ov(b, bb(q));
        const out = Math.max(0, 14 - b[0]) + Math.max(0, b[2] - PW + 14) + Math.max(0, 12 - b[1]) + Math.max(0, b[3] - PH + 12);
        const far = host ? Math.hypot(i.x + i.w / 2 - host.x - host.w / 2, i.y + i.h / 2 - host.y - host.h / 2) * 9 : i.p === 1 ? Math.hypot(i.x + i.w / 2 - PW * foc, (i.y + i.h / 2 - PH / 2) * .8) * 9 : i.p === 2 ? Math.hypot(i.x + i.w / 2 - PW / 2, i.y + i.h / 2 - PH / 2) * 2 : 0;
        const cost = o * 40 + out * 900 + far;
        if (cost < best) { best = cost; bad = o / (area(i) * i.z * i.z || 1) + out / 200; bx = i.x; by = i.y; }
        if (i.p === 0) break;
      }
      i.x = Math.round(bx); i.y = Math.round(by);
      if (i.p === 1 && bad > .03 && t < 18) { fail = true; break; }
      if (i.p >= 2 && bad > .015) continue;   // no room: a curiosity or a decoration less
      put.push(Object.assign({}, i));
    }
    if (!fail) return put;
    if (t === 3) return pack(date, must, nice, deco, r);   // too much for things spread around: the page is filled instead
  }
}

/* ---------- a full page ----------
   With many things the page is used whole: everything starts small and grows together, pushing the rest away, until
   nothing more fits; then each piece, the covers first, takes what room is left around it. A rating sits on a corner of
   its cover or review and moves with it. */
const GROW = { cover: i => (i.small ? 165 : 195) / i.w, eps: i => 225 / i.w, review: () => 1.15, card: i => 235 / i.w, rating: () => .8, receipt: () => 1.1, fact: () => 1.1 };
const rect = (cx, cy, w, h, deg) => { const a = deg * Math.PI / 180; return { cx, cy, w: w / 2, h: h / 2, c: Math.cos(a), s: Math.sin(a), R: Math.hypot(w, h) / 2 }; };
/* how to push b out of a, the shortest way ([x, y, how much]), or null when they do not touch */
function apart(a, b) {
  const dx = b.cx - a.cx, dy = b.cy - a.cy, far = a.R + b.R;
  if (dx * dx + dy * dy >= far * far) return null;
  const same = Math.abs(a.c * b.c + a.s * b.s), cross = Math.abs(a.c * b.s - a.s * b.c);
  let best = null;
  for (const [x, y, ra, rb] of [[a.c, a.s, a.w, b.w * same + b.h * cross], [-a.s, a.c, a.h, b.h * same + b.w * cross], [b.c, b.s, a.w * same + a.h * cross, b.w], [-b.s, b.c, a.h * same + a.w * cross, b.h]]) {
    const p = dx * x + dy * y, d = ra + rb - Math.abs(p);
    if (d <= 0) return null;
    if (!best || d < best[2]) best = p < 0 ? [-x, -y, d] : [x, y, d];
  }
  return best;
}
const GAP = 3, EDGE = 9;
function boxes(b) {   // a piece with its ratings, as turned rectangles
  const l = [rect(b.x, b.y, b.i.w * b.g + GAP, b.i.h * b.g + GAP, b.i.r)], [q] = l;
  for (const t of b.on) { const ox = t.sx * b.i.w * b.g / 2, oy = t.sy * b.i.h * b.g / 2; l.push(rect(b.x + ox * q.c - oy * q.s, b.y + ox * q.s + oy * q.c, t.i.w * RZ, t.i.h * RZ, t.i.r)); }
  return l;
}
const RZ = .74;   // the ratings of a full page
function loosen(bs, turns = 90) {   // pushes the pieces apart; true when all have their place
  for (let t = 0; t < turns; t++) {
    let worst = 0;
    const bx = bs.map(boxes), move = (b, l, x, y) => { b.x += x; b.y += y; for (const q of l) { q.cx += x; q.cy += y; } };
    for (let m = 0; m < bs.length; m++) for (let n = m + 1; n < bs.length; n++) for (const p of bx[m]) for (const q of bx[n]) {
      const v = apart(p, q);
      if (!v) continue;
      worst = Math.max(worst, v[2]);
      const k = v[2] * .55;
      if (bs[m].fix) move(bs[n], bx[n], v[0] * k * 2, v[1] * k * 2); else { move(bs[m], bx[m], -v[0] * k, -v[1] * k); move(bs[n], bx[n], v[0] * k, v[1] * k); }
    }
    bs.forEach((b, m) => {
      if (b.fix) return;
      for (const q of bx[m]) {
        const W = Math.abs(q.c) * q.w + Math.abs(q.s) * q.h, H = Math.abs(q.c) * q.h + Math.abs(q.s) * q.w;
        const x = Math.max(0, EDGE - q.cx + W) - Math.max(0, q.cx + W - PW + EDGE), y = Math.max(0, EDGE - q.cy + H) - Math.max(0, q.cy + H - PH + EDGE);
        if (x || y) { worst = Math.max(worst, Math.abs(x), Math.abs(y)); move(b, bx[m], x, y); }
      }
    });
    if (worst < 1.5) return true;
  }
  return false;
}
function pack(date, must, nice, deco, r) {
  const rated = must.filter(i => i.k === "rating"), things = must.filter(i => !rated.includes(i) || !hostOf(i, must));
  for (const i of [...must, ...nice]) i.r = +(i.r * .6).toFixed(1);
  date.x = r() < .5 ? 20 : PW - date.w - 20; date.y = 20; date.z = 1;
  const fixed = { i: date, g: 1, x: date.x + date.w / 2, y: date.y + date.h / 2, on: [], fix: 1 }, rank = { cover: 0, eps: 0, card: 0, review: 1 };
  const bodies = things.concat(nice).map(i => {
    const low = i.k === "eps" || i.times > 1, at = shuf(r, i.k === "review" ? [[1, -1.15], [1, 1.1], [-1, 1.1]] : low ? [[.84, -.88], [-.84, -.88]] : [[.84, -.86], [-.84, -.86], [.84, .86], [-.84, .86]]);   // not over the name of a show, nor over the ×2
    return { i, cap: GROW[i.k](i), on: rated.filter(q => hostOf(q, must) === i).slice(0, at.length).map((q, j) => ({ i: q, sx: at[j][0], sy: at[j][1] })) };
  });
  const keep = l => l.map(b => [b.x, b.y, b.g]), back = (l, m) => l.forEach((b, j) => { [b.x, b.y, b.g] = m[j]; });
  let top = null;
  for (let extra = Math.min(3, nice.length); ; extra--) {   // a curiosity less when there is no room to read the rest
    const l = [fixed, ...bodies.slice(0, things.length + extra)], free = l.slice(1);
    top = null;
    for (let go = 0; go < 12; go++) {
      for (const b of free) { b.x = rnd(r, 70, PW - 70); b.y = rnd(r, 90, PH - 70); }
      let s = .3, was = null, size = 0, miss = 0;
      while (s <= 1 && miss < 3) {
        for (const b of free) b.g = b.cap * s;
        if (loosen(l)) { was = keep(l); size = s; s *= 1.06; miss = 0; }
        else { miss++; if (was) back(l, was); for (const b of free) { b.x += rnd(r, -45, 45); b.y += rnd(r, -45, 45); } }   // shaken, another try
      }
      if (was && (!top || size > top.size)) top = { size, was };
    }
    if (extra <= 0 || (top && top.size > .74)) {
      if (top) back(l, top.was); else for (const b of free) b.g = b.cap * .3;
      for (let more = true; more;) {
        more = false;
        for (const b of [...free].sort((a, c) => (rank[a.i.k] ?? 2) - (rank[c.i.k] ?? 2))) {
          if (b.g >= b.cap * 1.08) continue;
          const m = keep(l);
          b.g *= 1.05;
          if (loosen(l, 40)) more = true; else back(l, m);
        }
      }
      const put = l.map(b => Object.assign({}, b.i, { x: Math.round(b.x - b.i.w / 2), y: Math.round(b.y - b.i.h / 2), z: +b.g.toFixed(2) }));
      const taken = l.flatMap(boxes);
      for (const b of free) boxes(b).slice(1).forEach((q, j) => { const i = b.on[j].i; put.push(Object.assign({}, i, { x: Math.round(q.cx - i.w / 2), y: Math.round(q.cy - i.h / 2), z: RZ })); });
      for (const i of [...nice.slice(extra), ...deco]) {   // what is left of the paper, for the smaller things
        let ok = null;
        for (const z of i.p === 2 ? [1, .85] : [1.15, .9, .7]) {
          for (let c = 0; c < 260 && !ok; c++) {
            const q = rect(rnd(r, 20, PW - 20), rnd(r, 20, PH - 20), i.w * z, i.h * z, i.r), W = Math.abs(q.c) * q.w + Math.abs(q.s) * q.h, H = Math.abs(q.c) * q.h + Math.abs(q.s) * q.w;
            if (q.cx - W < 5 || q.cx + W > PW - 5 || q.cy - H < 5 || q.cy + H > PH - 5 || taken.some(x => apart(x, q))) continue;
            ok = q; i.z = z;
          }
          if (ok) break;
        }
        if (ok) { taken.push(ok); put.push(Object.assign({}, i, { x: Math.round(ok.cx - i.w / 2), y: Math.round(ok.cy - i.h / 2) })); }
      }
      return put;
    }
  }
}
function width(o, big, r) {
  if (o.k === "cover") return o.small && big > 1 ? 120 : o.small ? 150 : big > 4 ? 112 : big > 2 ? 138 : big > 1 ? 175 : 218;
  if (o.k === "eps") return big > 4 ? 170 : big > 1 ? 205 : o.v === "strip" ? 350 : o.v === "booth" ? 190 : 290;
  if (o.k === "fact") return { marker: 170, cutletters: 190, newspaper: 175, bubble: 170, circled: 165, card: 180, admit: 200 }[o.v] || 150;
  if (o.k === "review") return o.v === "onpage" ? 235 : 215;
  if (o.k === "card") return (big > 2 ? 195 : big ? 215 : 250) + (o.v === "postcard" ? 35 : 0);
  if (o.k === "receipt") return big > 4 ? 145 : 170;
  return { sticker: rnd(r, 50, 78), doodle: rnd(r, 42, 66), tape: rnd(r, 80, 150) }[o.k] || 0;
}

/* ---------- the day goes on: new things find free room, what is there stays where it is ---------- */
function settle(n) {
  const day = keyOf(n), v = info[day], s = st[day];
  if (!v || !s || !s.items) return false;
  let changed = false;
  for (const p of v.pieces) {
    const it = s.items.find(i => i.id === p.id);
    if (it) {   // the same film seen again, one more episode: the piece grows where it is
      if (p.k === "eps" && (it.eps || []).length < p.eps.length) { it.eps = p.eps; if (!suits(it, it.v)) it.v = "pile"; changed = true; }
      if (p.k === "cover" && (it.times || 1) < p.times) { it.times = p.times; changed = true; }
    } else if (!s.seen.includes(p.id)) { addLive(s, p); changed = true; }
    if (!s.seen.includes(p.id)) { s.seen.push(p.id); changed = true; }
  }
  return changed;
}
function addLive(s, p) {
  const l = s.items, used = l.map(x => x.v), o = content(p);
  measure(l);
  const styles = Object.keys(S[o.k]).filter(v => !ONLY[v] && suits(o, v));
  Object.assign(o, { p: 1, seed: "l" + p.id, v: pick(Math.random, styles.filter(v => !used.includes(v)).concat(styles).slice(0, 4)), r: +(Math.random() * 10 - 5).toFixed(1) });
  o.ww = { cover: 150, eps: 200, review: 205, card: 215, receipt: 150 }[o.k] || 0;
  measure([o]);
  const host = o.k === "rating" && hostOf(o, l);
  if (host) { o.z = 1; stick(o, host, l, Math.random, full([...l, o])); l.push(o); return; }   // a rating given later goes on its cover
  const tryAt = z => {
    o.z = z; let b = null;
    for (let c = 0; c < 1500; c++) {
      o.x = Math.random() * (PW - o.w * z - 24) + 12 - o.w * (1 - z) / 2; o.y = Math.random() * (PH - o.h * z - 24) + 12 - o.h * (1 - z) / 2;
      const q = bb(o, 3);
      if (q[0] < 4 || q[1] < 4 || q[2] > PW - 4 || q[3] > PH - 4) continue;
      let k = 0; for (const x of l) k += ov(q, bb(x));
      if (!b || k < b[0]) b = [k, o.x, o.y];
      if (!k) break;
    }
    return b;
  };
  const at = b => { o.x = Math.round(b[1]); o.y = Math.round(b[2]); };
  let ok = false;
  for (;;) {
    for (const z of [1, .88, .77, .67]) { const b = tryAt(z); if (b && !b[0]) { ok = true; at(b); break; } }
    if (ok) break;
    let k = l.findLastIndex(x => x.p === 3 && !x.u);   // decorations nobody touched give way first, then curiosities
    if (k < 0) k = l.findLastIndex(x => x.p === 2 && !x.u);
    if (k < 0) break;
    l.splice(k, 1);
  }
  if (!ok) for (const z of [.58, .5, .43]) { const b = tryAt(z); if (b) { at(b); if (!b[0]) break; } }
  l.push(o);
}

/* ---------- loading and saving ---------- */
async function need(list) {   // the days of these places in the index, asked for once
  const want = [...new Set(list)].map(keyOf).filter(d => d && !info[d]);
  for (let i = 0; i < want.length; i += 12) {
    const j = await api("/api/diary/day?" + want.slice(i, i + 12).map(d => "d=" + encodeURIComponent(d)).join("&"));
    if (!Array.isArray(j.days)) return false;
    j.days.forEach(v => { const x = UNSENT.get("diary|" + v.day); if (x) v.page = x.data.page; info[v.day] = v; });   // unsaved.js: arranged, and not saved yet
  }
  return true;
}
const loaded = n => n < 0 || n >= idx.length || !!info[keyOf(n)];
const queue = []; let sending = false;
function save(n) {   // one at a time, the last state of each page only
  const d = typeof n === "string" ? n : keyOf(n);
  if (!queue.includes(d)) queue.push(d);
  if (!sending) sending = flush();
  return sending;
}
async function flush() {
  await null;   // "sending" is set before anything here ends: else it would stay on, and flushed() would never return
  while (queue.length) {
    const d = queue.shift(), s = st[d];
    if (!s || !s.items) continue;
    const key = "diary|" + d, data = { day: d, page: Object.assign({}, s, { f: FORMAT, items: s.items.map(i => Object.assign({}, i, { img: undefined, back: undefined, w: undefined, h: undefined, cap: undefined })) }) };
    await dropUnsent(key);   // unsaved.js
    const r = await api("/api/diary/page", data);
    if (r.away) {   // no answer: sent again by itself until it is taken. A page nobody touched is made again anyway: nothing to say
      if (s.hand && !UNSENT.size) toast("Your Diary is not saved yet: keep Reviewarr open, it tries again by itself", true);
      keepUnsent(key, { path: "/api/diary/page", data: JSON.parse(JSON.stringify(data)), what: "your Diary page of " + fmtDate(d + "T12:00:00"), quiet: !s.hand });
    } else if (r.ok === false) { toast(r.msg || "The page could not be saved", true); if (r.login) break; }
  }
  sending = false;
}
/* the state of a page, made the first time it is shown */
function ready(n) {
  const day = keyOf(n), v = info[day];
  if (!v) return null;
  let s = st[day];
  if (!s) {
    const p = v.page;
    s = st[day] = p ? { items: p.items.map(i => Object.assign(content(i), i.k === "date" ? dateItem(n) : {})), salt: p.salt, pap: p.pap, hand: p.hand, done: p.done, seen: p.seen, lk: p.lk } : { items: null, salt: 0, pap: 0, hand: 0, done: 0, seen: [] };
    if (p && p.th != null) s.th = p.th;
    if (p && p.remake) { s.items = null; s.done = 0; s.lk = null; s.seen = []; }   // kept by the first 0.9.0 and never touched: made again
    else if (p && (!p.done || v.late || p.f < 2) && settle(n)) save(n);   // something new since it was saved, the day itself or just after
  }
  if (!s.items) { s.items = compose(n); s.seen = v.pieces.map(p => p.id); }
  if (v.over && !s.done && (s.hand || !v.quiet)) { const k = look(n); s.lk = k ? [k.t, k.w, k.tint, k.mir ? 1 : 0] : null; s.done = 1; save(n); }   // the day is over: kept as it is
  return s;
}
function pageHTML(n, side) {
  if (n >= idx.length || n < 0) return `<div class="d-pg d-p0 d-${side}">${n === idx.length ? '<div class="d-tom">Tomorrow</div>' : ""}</div>`;
  const s = ready(n);
  if (!s) return `<div class="d-pg d-p0 d-${side}"></div>`;
  captions(s.items);
  const r = rng("paper" + keyOf(n) + s.salt), k = look(n), night = DY.paper() === "night" ? 1 : 0;
  const num = Math.floor(rng("tone" + (n % 2 ? keyOf(n - 1) : keyOf(n)) + s.salt)() * 6 + (n % 2) * 2 + (s.pap || 0)) % 6;   // two pages side by side never share the same paper
  const pat = k && !["plain", "free"].includes(k.w) ? "" : k && k.w === "plain" ? pick(r, PAPER.slice(1)) : s.pap ? PAPER[(s.pap + n) % 4] : pick(r, PAPER);
  const T9 = k && THEMES[k.t], vars = T9 ? `${k.tint >= 0 ? `--pap:${tint(T9.pap[night], k.tint, !!night)};` : ""}--pen:${T9.pen[night][0]};--pen2:${T9.pen[night][1]};--pen3:${T9.pen[night][2]}` : "";
  return `<div class="d-pg d-p${num} ${pat} d-${side}" style="${vars}" data-n="${n}">${backdrop(n, k)}${s.items.map(itHTML).join("")}</div>`;
}
Object.assign(DY, { PW, PH, keyOf, ymd, WD, MO, autoTheme, theme, measure, bb, dateItem, content, suits, settle, need, loaded, save, ready, pageHTML, compose,
  flushed: async () => { while (sending) await sending; } });
})();
