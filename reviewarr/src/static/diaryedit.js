/* THE DIARY (0.9.0): Arrange. Pieces are dragged, turned, resized, restyled or taken away; stickers, words, doodles,
   tapes and the user's own writing and pictures are added; each page gets another theme, is made again or emptied, one
   page at a time. What is changed by hand is never moved by Reviewarr. */
"use strict";
(() => {
const { PW, PH, S, STK, DOD, GROUPS, WORDS, FONTS, TCOL, TBG, TAPE, TAPES, THEMES, ONLY, svg60, flat, keyOf, ymd, WD, info, st, measure, content, suits } = DY;
let sel = null, on = null /* the page the tools work on, by day */, undo = [], drag = null, tab = innerWidth > 700 ? "Theme" : "", grp = "Cinema", mine = null, words = null /* the user's own: { own, off } */, wedit = false, maxMine = 60, saveT = 0, waiting = null;
let hand = { v: "hand", c: "auto", bg: "none" };   // the last writing used
const typing = { on: false, t: 0 };
const book = () => page.querySelector(".dybook"), tray = () => page.querySelector(".dytray");
const state = n => st[keyOf(n)], cur = () => sel && state(sel.n) && state(sel.n).items && state(sel.n).items[sel.i];
const el = () => sel && book().querySelector(`.d-pg[data-n="${sel.n}"] .d-it[data-i="${sel.i}"]`);
/* the page of the selected piece, else the last one touched, else the later of the two */
const target = () => { const h = DY.here(), t = h.find(n => keyOf(n) === on); return sel && h.includes(sel.n) ? sel.n : t != null ? t : h[h.length - 1]; };
const fresh = () => "u" + Date.now() + Math.floor(Math.random() * 1000);
DY.unselect = () => { sel = null; };
/* saved shortly after the hand stops, and at once when the page is left */
function later(day) { if (waiting && waiting !== day) DY.save(waiting); waiting = day; clearTimeout(saveT); saveT = setTimeout(DY.saveNow, 600); }
DY.saveNow = () => { clearTimeout(saveT); if (waiting) DY.save(waiting); waiting = null; };
function snap(n) {   // before a change: what Undo brings back
  DY.ready(n);
  undo.push([keyOf(n), JSON.stringify(state(n))]);
  if (undo.length > 60) undo.shift();
  state(n).hand = 1;
}

/* ---------- the pointer ---------- */
const at = e => ({ x: e.clientX / ZF(), y: e.clientY / ZF() });   // page pixels, like rvRect (app.js)
DY.grab = e => {
  const t = e.target.closest(".d-it"), pg = e.target.closest(".d-pg"), n9 = pg && pg.dataset.n != null ? +pg.dataset.n : null;
  if (n9 != null) on = keyOf(n9);   // a click on the paper is enough to choose the page
  if (!t || n9 == null) { sel = null; DY.tray(); return; }
  e.preventDefault();
  const mode = e.target.classList.contains("d-rot") ? "rot" : e.target.classList.contains("d-siz") ? "siz" : "mv", was = cur();
  sel = { n: n9, i: +t.dataset.i };
  const c = cur(), b = t.rvRect(), m = at(e);
  if (!c) return;
  if (!c.w) measure([c]);
  drag = { mode, x: m.x, y: m.y, ox: c.x, oy: c.y, r: c.r || 0, z: c.z || 1, cx: (b.left + b.right) / 2, cy: (b.top + b.bottom) / 2 };
  drag.a = Math.atan2(m.y - drag.cy, m.x - drag.cx); drag.d = Math.hypot(m.x - drag.cx, m.y - drag.cy) || 1;
  if (mode === "mv" && was !== c) {
    if (c.k === "text") tab = "Write";
    DY.tray();
  }
  try { book().setPointerCapture(e.pointerId); } catch (x) { /* the pointer is gone */ }
};
DY.move = e => {
  if (!drag || !cur()) return;
  const m = at(e);
  if (!drag.on) { if (Math.hypot(m.x - drag.x, m.y - drag.y) < 3) return; snap(sel.n); drag.on = 1; }
  const c = cur(), k = DY.scale(), t = el();
  c.u = 1;
  if (drag.mode === "mv") {
    c.x = Math.round(Math.max(-c.w * .6, Math.min(PW - c.w * .4, drag.ox + (m.x - drag.x) / k)));
    c.y = Math.round(Math.max(-c.h * .6, Math.min(PH - c.h * .4, drag.oy + (m.y - drag.y) / k)));
  } else if (drag.mode === "rot") {
    const q = ((drag.r + (Math.atan2(m.y - drag.cy, m.x - drag.cx) - drag.a) * 180 / Math.PI + 900) % 360) - 180;
    c.r = Math.abs(q % 90) < 3 ? Math.round(q / 90) * 90 : +q.toFixed(1);
  } else c.z = +Math.max(.4, Math.min(2.5, drag.z * Math.hypot(m.x - drag.cx, m.y - drag.cy) / drag.d)).toFixed(2);
  if (t) { t.style.left = c.x + "px"; t.style.top = c.y + "px"; t.style.transform = `rotate(${c.r || 0}deg) scale(${c.z || 1})`; }
};
DY.drop = () => { if (drag && drag.on) { later(keyOf(sel.n)); DY.mark(); } drag = null; };
DY.key = e => {
  const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); act("undo"); return; }
  if (!cur()) return;
  if (d) { e.preventDefault(); const q = e.shiftKey ? 20 : 4; snap(sel.n); const c = cur(); c.x += d[0] * q; c.y += d[1] * q; c.u = 1; later(keyOf(sel.n)); DY.render(); }
  else if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); act("del"); }
  else if (e.key === "Escape") { sel = null; DY.mark(); }
};

/* ---------- the selected piece, and the tray ---------- */
DY.mark = () => {
  const b = book(), t = tray();
  if (!b) return;
  b.querySelectorAll(".d-hd").forEach(x => x.remove()); b.querySelectorAll(".d-it.sel").forEach(x => x.classList.remove("sel"));
  t.hidden = !DY.arr;
  if (!DY.arr) { t.innerHTML = ""; return; }
  if (!t.firstChild) { DY.tray(); return; }
  const e = el();
  if (e) { e.classList.add("sel"); e.insertAdjacentHTML("beforeend", '<i class="d-hd d-rot" title="Turn"></i><i class="d-hd d-siz" title="Resize"></i>'); }
  t.querySelector(".note").textContent = pageName(target()) + ": " + (e ? "drag to move, the round handles turn and resize." : "pick a piece, or add one from below.");
  ["style", "front", "back", "del"].forEach(a => { t.querySelector(`[data-a="${a}"]`).disabled = !e; });
  t.querySelector('[data-a="undo"]').disabled = !undo.length;
};
const pageName = n => { const d = ymd(keyOf(n)); return WD[d.getDay()] + " " + d.getDate(); };
const ACTS = [["style", "Another style"], ["front", "To front"], ["back", "To back"], ["del", "Remove"], ["undo", "Undo"], ["paper", "Page colour"], ["again", "Make it again"], ["empty", "Empty page"]];
const TABS = ["Theme", "This day", "Stickers", "Words", "Doodles", "Tape", "Write", "Yours"];
const tx = (name, value, text, on) => `<button type="button" class="tx ${esc(on ? "on" : "")}" data-${esc(name)}="${esc(value)}" title="${esc(String(text).length > 24 ? text : "")}">${esc(text)}</button>`;
const ic = (kind, k, art) => `<button type="button" class="ic" data-k="${esc(kind)}" data-s="${esc(k)}" aria-label="${esc(k)}" title="${esc(k)}">${art}</button>`;
function pieceName(p) {
  if (p.k === "cover") return p.title;
  if (p.k === "eps") return p.title + " · " + p.eps.length + (p.eps.length === 1 ? " episode" : " episodes");
  if (p.k === "fact") return flat(content(p));
  return { date: "The date", review: "Review: " + p.title, card: "Review: " + p.title, rating: "Rating " + p.n, receipt: "Receipt" }[p.k] || "";
}
const ofDay = n => [DY.dateItem(n), ...info[keyOf(n)].pieces, ...info[keyOf(n)].facts.map(f => Object.assign({ k: "fact" }, f))];
function themeTab(n) {
  const a = DY.autoTheme(n), c = state(n).th;
  return tx("th", "auto", "Automatic: " + (a ? THEMES[a].n : "none"), c == null) + tx("th", "", "No theme", c === "") + Object.entries(THEMES).map(([k, t]) => tx("th", k, t.n, c === k)).join("");
}
function dayTab(n) {
  const d = ymd(keyOf(n));
  return `<small class="muted full">${esc(WD[d.getDay()] + " " + d.getDate())}: what belongs to this day</small>` + ofDay(n).map((p, i) => tx("piece", i, pieceName(p))).join("");
}
function writeTab() {
  const c = cur() && cur().k === "text" ? cur() : null, now = c || hand, names = { none: "no paper", strip: "paper strip", note: "ruled" };
  return `<div class="dywr"><textarea id="dyWr" maxlength="400" placeholder="Write something, then pick a hand">${esc(c ? c.text : "")}</textarea>${c ? "" : '<button type="button" class="btn-p" data-new>Put on the page</button>'}</div>
    <div class="full dyfonts">${Object.entries(FONTS).map(([k, f]) => `<button type="button" class="tx ${esc(now.v === k ? "on" : "")}" data-font="${esc(k)}" style="font:${esc(f[1])} ${esc(Math.round(f[2] * .62))}px/26px '${esc(f[0])}'">${esc(k)}</button>`).join("")}</div>
    <div class="full">${TCOL.map(x => `<button type="button" class="dot ${esc((now.c || "auto") === x ? "on" : "")}" data-col="${esc(x)}" aria-label="${esc(x === "auto" ? "Pen of the page" : "Colour " + x)}" style="background:${esc(x === "auto" ? "linear-gradient(135deg,#2a3b66 50%,#f3efe4 50%)" : x)}"></button>`).join("")}</div>
    <div class="full">${TBG.map(x => tx("bg", x, names[x] || x, (now.bg || "none") === x)).join("")}</div>`;
}
/* Words: the ones that come with the Diary and the user's own. Edit works like on a phone: every word gets its ✕, and a
   field makes new ones; the originals taken away can come back */
const shown = () => [...((words && words.own) || []), ...WORDS.filter(w => !((words && words.off) || []).includes(w))];
function wordsTab() {
  const l = shown();
  if (!wedit) return l.map((w, i) => tx("w", i, w)).join("") + `<div class="full"><button type="button" class="tx dyed" data-wedit="1">${ico("pen")} Edit words</button><small class="muted">Another style changes the look.</small></div>`;
  return `<div class="full dyadd"><input type="text" id="dyNw" maxlength="${esc(words.len)}" placeholder="A word of yours" aria-label="A word of yours"><button type="button" class="btn-p" data-wadd>Add</button><button type="button" data-wedit="">Done</button></div>
    ${l.map((w, i) => `<span class="dyown dywrm">${tx("wx", i, w)}<button type="button" class="x" data-wrm="${esc(i)}" aria-label="${esc("Remove " + w)}">✕</button></span>`).join("")}
    ${words.off.length ? '<div class="full"><button type="button" class="tx" data-wback>Bring back the originals</button></div>' : ""}`;
}
async function readWords() { const j = await api("/api/diary/words"); if (Array.isArray(j.own)) words = j; return !!words; }
const saveWords = make => inLine(async () => {   // 0.9.9: on what is saved now: a word added on another device stays, and so does one pressed a moment before
  const now = await api("/api/diary/words");
  if (Array.isArray(now.own)) words = now;
  const r = Array.isArray(now.own) ? await api("/api/diary/words", make()) : { ok: false, msg: now.msg };
  if (!r.ok) { toast(r.msg || "The words could not be saved", true); return; }
  words = r;
  DY.tray();
});
async function addWord() {
  const f = page.querySelector("#dyNw"), w = f ? f.value.trim().replace(/\s+/g, " ") : "";
  if (!w) return;
  if (shown().some(x => x.toLowerCase() === w.toLowerCase())) { toast("You have this word already", true); return; }
  const back = WORDS.find(x => x.toLowerCase() === w.toLowerCase());
  await saveWords(() => ({ own: back ? words.own : [w, ...words.own], off: words.off.filter(x => x !== back) }));
  const g = page.querySelector("#dyNw");
  if (g) g.focus();
}
function mineTab() {
  if (!mine) return '<small class="muted full">Your pictures could not be read.</small><button type="button" class="btn-g" data-mine="1">Try again</button>';
  const l = mine || [];
  return `<button type="button" class="btn-p" data-up>Add a picture</button>${l.map(m => `<span class="dyown"><button type="button" class="ic" data-own="${esc(m.id)}" aria-label="Your sticker"><img src="/api/diary/sticker/${esc(m.id)}" alt=""></button><button type="button" class="x" data-rm="${esc(m.id)}" aria-label="Remove this sticker">✕</button></span>`).join("")}
    <small class="muted full">PNG, JPG or WebP. Made small before it is sent. ${esc(l.length + " of " + maxMine + " used")}. Only you see them.</small><input type="file" id="dyFile" accept="image/png,image/jpeg,image/webp" hidden>`;
}
function tapeTab() {
  return Object.keys(TAPES).flatMap((k, i) => (k === "film" ? [0] : [0, 1, 2]).map(j => { const c = TAPE[(i + j * 2) % TAPE.length]; return `<button type="button" class="ic" data-tp="${esc(k)}" data-c="${esc(c)}" aria-label="${esc(k)} tape"><div class="d-wt" style="background:${esc(TAPES[k](c))}"></div></button>`; })).join("");
}
function body(n) {
  if (tab === "Theme") return themeTab(n);
  if (tab === "This day") return dayTab(n);
  if (tab === "Stickers") return `<div class="full">${["All", ...Object.keys(GROUPS)].map(g => tx("grp", g, g, g === grp)).join("")}</div>` + (GROUPS[grp] || [...new Set(Object.values(GROUPS).flat())]).map(k => ic("sticker", k, svg60(STK[k]))).join("");
  if (tab === "Words") return wordsTab();
  if (tab === "Doodles") return Object.entries(DOD).map(([k, v]) => ic("doodle", k, `<svg viewBox="0 0 60 60" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round">${v}</svg>`)).join("");
  return tab === "Tape" ? tapeTab() : tab === "Write" ? writeTab() : tab === "Yours" ? mineTab() : "";
}
DY.tray = () => {
  const t = tray();
  if (!t || !DY.arr) return;
  const n = target(), old = t.querySelector(".dybody"), keep = old ? old.scrollTop : 0;
  if (!DY.ready(n)) return;
  t.innerHTML = `<div class="dyacts"><span class="note"></span>${ACTS.map(a => `<button type="button" data-a="${esc(a[0])}">${esc(a[1])}</button>`).join("")}</div>
    <div class="dytabs">${TABS.map(x => `<button type="button" data-tab="${esc(x)}" class="${esc(x === tab ? "on" : "")}">${esc(x)}</button>`).join("")}</div><div class="dybody" data-tab9="${esc(tab)}">${body(n)}</div>`;
  t.onclick = click;
  t.onkeydown = e => { if (e.target.id === "dyNw" && e.key === "Enter") { e.preventDefault(); addWord(); } };
  t.oninput = e => { if (e.target.id === "dyWr") write(e.target.value); };
  t.querySelector(".dybody").scrollTop = keep;
  const f = t.querySelector("#dyFile");
  if (f) f.onchange = upload;
  DY.mark();
};

/* ---------- changes ---------- */
function done(n, trayToo = true) { later(keyOf(n)); DY.render(); if (trayToo) DY.tray(); }
function add(o) {
  const n = target();
  on = keyOf(n);
  DY.ready(n);
  if (state(n).items.length >= 110) { toast("This page is full", true); return; }
  snap(n);
  const i = content(Object.assign({ seed: fresh(), r: 0, z: 1, p: 3, u: 1 }, o)), l = state(n).items;
  measure([i]);
  i.x = Math.round(PW / 2 - i.w / 2 + Math.random() * 80 - 40); i.y = Math.round(PH / 2 - i.h / 2 + Math.random() * 80 - 40);
  l.push(i); sel = { n, i: l.length - 1 };
  done(n);
}
function restyle(c, v) {   // the piece stays centred where it was
  if (!c.w) measure([c]);
  const cx = c.x + c.w / 2, cy = c.y + c.h / 2;
  if (v) c.v = v;
  measure([c]);
  c.x = Math.round(cx - c.w / 2); c.y = Math.round(cy - c.h / 2); c.u = 1;
}
function undoLast() {
  const u = undo.pop();
  if (!u) return;
  const was = st[u[0]], s = st[u[0]] = JSON.parse(u[1]);
  s.seen = [...new Set([...s.seen, ...(was ? was.seen : [])])];
  sel = null; on = u[0]; later(u[0]); DY.render(); DY.tray();
}
function act(a) {
  if (a === "undo") { undoLast(); return; }
  const n = target();
  on = keyOf(n);
  if (["style", "front", "back", "del"].includes(a) && !cur()) return;
  const byHand = state(n).hand;
  snap(n);
  const s = state(n), c = cur();
  if (a === "paper") s.hand = byHand;   // another paper moves no piece
  if (a === "again") { s.salt++; s.items = null; s.hand = 0; s.done = 0; s.lk = null; sel = null; DY.ready(n); }
  else if (a === "empty") { s.items = []; sel = null; tab = "This day"; }
  else if (a === "paper") { s.pap++; s.lk = null; s.done = 0; }
  else if (a === "del") { s.items.splice(sel.i, 1); sel = null; }
  else if (a === "style") { const k = c.k === "own" ? [c.v] : Object.keys(S[c.k]).filter(v => suits(c, v)); restyle(c, k[(k.indexOf(c.v) + 1) % k.length]); }
  else { s.items.splice(sel.i, 1); if (a === "front") s.items.push(c); else s.items.unshift(c); sel.i = a === "front" ? s.items.length - 1 : 0; c.u = 1; }
  done(n);
}
function setTheme(v) {
  const n = target();
  on = keyOf(n);
  DY.ready(n);
  const byHand = state(n).hand;
  snap(n);
  const s = state(n);
  if (s.th === v && v) s.pap++;   // the same theme again: its next drawing
  if (v === "auto") delete s.th; else s.th = v;
  s.lk = null; s.done = 0; sel = null;
  if (!byHand) { s.hand = 0; s.items = null; DY.ready(n); }   // no piece touched yet: made again with each theme tried; else only paper and pens change
  done(n);
}
function write(v) {   // the selected writing follows the keys; one Undo for a stretch of typing
  const c = cur();
  if (!c || c.k !== "text") return;
  if (!typing.on) { snap(sel.n); typing.on = true; }
  clearTimeout(typing.t); typing.t = setTimeout(() => { typing.on = false; }, 1500);
  const x = cur();
  x.text = v; x.u = 1; x.ww = v.length > 14 ? x.ww || 210 : x.ww; measure([x]); done(sel.n, false);
}
function pen(d) {   // font, colour or paper of the writing: of the selected text, else of the next one
  const c = cur(), isText = c && c.k === "text", w = page.querySelector("#dyWr"), text = w ? w.value : "";
  if (isText) hand = { v: c.v, c: c.c || "auto", bg: c.bg || "none" };
  if (d.font) hand.v = d.font;
  if (d.col) hand.c = d.col;
  if (d.bg) hand.bg = d.bg;
  if (isText) { snap(sel.n); const x = cur(); Object.assign(x, hand); restyle(x); done(sel.n); return; }
  DY.tray();
  const k = page.querySelector("#dyWr");
  if (k) k.value = text;
}
async function click(e) {
  const b = e.target.closest("button"), d = b && b.dataset;
  if (!b) return;
  if (d.a) act(d.a);
  else if (d.tab) { tab = tab === d.tab && innerWidth <= 700 ? "" : d.tab; wedit = false; if (tab === "Yours" && !mine) await readMine(); if (tab === "Words" && !words) await readWords(); DY.tray(); }
  else if (d.mine) { b.disabled = true; await readMine(); DY.tray(); }
  else if (d.grp) { grp = d.grp; DY.tray(); }
  else if (d.th != null) setTheme(d.th);
  else if (d.s) add({ k: d.k, v: d.s, ww: 70 });
  else if (d.w != null) add({ k: "word", v: "w" + Math.floor(Math.random() * 6), text: shown()[+d.w] });
  else if (d.wedit != null) { if (!words && !await readWords()) { toast("Your words could not be read", true); return; } wedit = !!d.wedit; DY.tray(); }
  else if (d.wadd != null) addWord();
  else if (d.wrm) { const w = shown()[+d.wrm]; await saveWords(() => ({ own: words.own.filter(x => x !== w), off: WORDS.includes(w) ? [...words.off, w] : words.off })); }
  else if (d.wback != null) saveWords(() => ({ own: words.own, off: [] }));
  else if (d.tp) add({ k: "tape", v: d.tp, c: d.c, ww: 130, r: -6 });
  else if (d.own) add({ k: "own", v: d.own, ww: 90 });
  else if (d.up != null) page.querySelector("#dyFile").click();
  else if (d.rm) removeMine(d.rm);
  else if (d.piece != null) {
    const p = content(ofDay(target())[+d.piece]), k = Object.keys(S[p.k]).filter(v => !ONLY[v] && suits(p, v));
    add(Object.assign(p, { v: k[Math.floor(Math.random() * k.length)], ww: { cover: 170, eps: 210, fact: 165, review: 215, card: 230, receipt: 165 }[p.k] || 0, p: 1 }));
  } else if (d.new != null) {
    const t = page.querySelector("#dyWr").value.trim();
    if (t) add(Object.assign({ k: "text", text: t, ww: t.length > 14 ? 210 : 0 }, hand));
  } else if (d.font || d.col || d.bg) pen(d);
}

/* ---------- the user's own pictures ---------- */
async function readMine() { const j = await api("/api/diary/stickers"); if (Array.isArray(j.stickers)) { mine = j.stickers; maxMine = j.max; } }
async function upload(e) {   // drawn again at 256 px at most: nothing but the picture is sent, and it stays small
  const f = e.target.files[0];
  e.target.value = "";
  if (!f) return;
  let blob = null;
  try {
    const b = await createImageBitmap(f), z = Math.min(1, 256 / Math.max(b.width, b.height)), c = document.createElement("canvas");
    c.width = Math.max(1, Math.round(b.width * z)); c.height = Math.max(1, Math.round(b.height * z));
    c.getContext("2d").drawImage(b, 0, 0, c.width, c.height);
    blob = await new Promise(r => c.toBlob(r, "image/webp", .85));   // a browser without WebP gives a PNG
  } catch (x) { /* not a picture */ }
  if (!blob) { toast("This file is not a picture the browser can read", true); return; }
  const fd = new FormData();
  fd.append("file", blob, "sticker");
  const r = await api("/api/diary/stickers", fd);
  if (!r.ok) { toast(r.msg || "The picture could not be saved", true); return; }
  mine = r.stickers;
  add({ k: "own", v: r.id, ww: 110 });
}
async function removeMine(id) {
  if (!await ask("Remove this sticker? It also disappears from the pages where you used it.", "Remove", true)) return;
  const r = await api("/api/diary/stickers/delete", { id });
  if (!r.ok) { toast(r.msg || "Could not remove it", true); return; }
  mine = r.stickers;
  DY.tray();
}
})();
