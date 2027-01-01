/* ======================================================================
   CUSTOM FILTERS of the library (0.8.3), and the rating sources.
   One custom filter at a time per page: "Custom filter ▾" lists the user's filters (✎ edit, 👁 show or hide in this
   section, 🗑 delete) and "+ New filter"; a chosen one shows its name, × clears it. The builder is a pop-up over a
   darkened page: pieces (what · how · value) joined by and / or, groups for the harder ones; Apply uses it once,
   Save as… keeps it (in the user's preferences, checked by the server: libfilters.py). Applying or clearing a filter
   rebuilds the page with a diagonal rise of the covers. Everything is read from /api/library (no request to any site).
   Uses app.js helpers at call time (api, esc, toast, pref...), so it loads before app.js.
   ====================================================================== */
let AUD_SRC = { movie: "auto", show: "auto", anime: "auto" }, FILTERS = [];   // from /api/me/prefs (app.js loadPrefs)
const LF_DRAFT = {};                   // a filter applied once, per section, until the page is left

/* ---------- rating sources (the short names /api/library uses) ---------- */
const LF_SOURCES = {
  imdb: { name: "IMDb", of: 10 }, mdb: { name: "MDBList score", of: 100 }, meta: { name: "Metascore", of: 100 },
  rt: { name: "Rotten Tomatoes", of: 100, pct: true }, popcorn: { name: "Popcornmeter", of: 100, pct: true },
  lb: { name: "Letterboxd", of: 5 }, tmdb: { name: "TMDB", of: 100 }, trakt: { name: "Trakt", of: 100 },
  mal: { name: "MyAnimeList", of: 10 }, al: { name: "AniList", of: 100 }
};
function ratingOf(i, s) {
  const f = i.f || {};
  if (s === "mdb") return f.mdb != null ? f.mdb : null;
  const r = (f.r || {})[s];
  return r && r[0] != null ? r[0] : null;
}
function fmtRating(s, v) {
  const d = LF_SOURCES[s] || { of: 10 };
  return d.of <= 10 ? Number(v).toFixed(1) : Math.round(v) + (d.pct ? "%" : "");
}
/* "Audience rating": the source chosen in Preferences for that section (Movies, Shows, Anime), or (Automatic) the best
   one the title has, as before 0.8.3 */
const audSrc = sec => (AUD_SRC && AUD_SRC[sec]) || "auto";
const secOf = i => (i.anime ? "anime" : i.level === "movie" ? "movie" : "show");
function audOf(i, s = audSrc(secOf(i))) {   // s: another source, chosen in the library (0.9.5)
  if (s === "auto" || !LF_SOURCES[s]) return { src: i.aud_src || "", txt: i.aud_txt || "", v: i.aud != null ? i.aud : null };
  const v = ratingOf(i, s);
  return { src: s, txt: v == null ? "" : fmtRating(s, v), v };
}

/* ---------- the pieces a filter can use (the server accepts the same: libfilters.py) ---------- */
const LF_FIELDS = [
  ["Ratings", [["imdb", "IMDb rating", "num", 10], ["imdb_votes", "IMDb votes", "num"], ["mdb", "MDBList score", "num", 100], ["meta", "Metascore", "num", 100],
    ["rt", "Rotten Tomatoes (critics)", "num", 100], ["popcorn", "Popcornmeter (audience)", "num", 100], ["lb", "Letterboxd rating", "num", 5],
    ["tmdb", "TMDB rating", "num", 100], ["trakt", "Trakt rating", "num", 100], ["mal", "MyAnimeList score", "num", 10], ["al", "AniList score", "num", 100],
    ["my", "Your rating", "num", 10], ["aud", "Audience rating", "num"]]],
  ["About the title", [["title", "Title", "text"], ["year", "Year", "num"], ["released", "Release date", "date"], ["runtime", "Runtime (minutes)", "num"], ["genres", "Genres", "list"],
    ["country", "Country", "list"], ["language", "Language", "list"], ["company", "Production company", "list"], ["cert", "US rating", "list"],
    ["cs", "Common Sense age", "num", 18], ["awards", "Awards", "list"], ["wins", "Awards won (total)", "num"]]],
  ["You", [["status", "Status", "enum"], ["reviewed", "Reviewed", "bool"], ["posted", "Posted on", "list"], ["tags", "Tags", "list"],
    ["new", "New", "bool"], ["manual", "Added by hand", "bool"], ["notes", "Quick notes", "num"], ["added", "Date added", "date"], ["watched", "Last watched", "date"]]]
];
const LF_F = Object.fromEntries(LF_FIELDS.flatMap(g => g[1]).map(([k, label, kind, of]) => [k, { label, kind, of }]));
const LF_OPS = {
  num: [["gte", "at least"], ["lte", "at most"], ["between", "between"], ["has", "has a value"], ["none", "has no value"]],
  list: [["any", "is any of"], ["all", "is all of"], ["none", "is none of"]],
  text: [["has", "contains"], ["hasnt", "does not contain"]],
  enum: [["is", "is"], ["isnt", "is not"]],
  bool: [["yes", "yes"], ["no", "no"]],
  date: [["last", "in the last"], ["older", "more than"], ["after", "on or after"], ["before", "on or before"], ["between", "between"]]
};
/* 0.9.9: "is" for the numbers that are whole (a year, your rating); the scores of the sites have decimals nobody sees */
const LF_WHOLE = ["year", "my", "runtime", "cs", "wins", "notes"], LF_UNITS = [["day", "days"], ["month", "months"], ["year", "years"]];
const lfOps = f => { const k = LF_F[f].kind; return k === "num" && LF_WHOLE.includes(f) ? [["eq", "is"]].concat(LF_OPS.num) : LF_OPS[k]; };
const lfRel = o => o === "last" || o === "older";   // counted back from today, so the titles change by themselves
function lfAgo(n, unit, from = new Date()) {   // the day n days, months or years before today (31 March less a month = the last of February)
  const d = new Date(from.getFullYear(), from.getMonth(), from.getDate());
  if (unit === "day") d.setDate(d.getDate() - n);
  else { const day = d.getDate(); d.setDate(1); d.setMonth(d.getMonth() - n * (unit === "year" ? 12 : 1)); d.setDate(Math.min(day, new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate())); }
  return isoDay(d);
}
/* the sources offered for Audience rating in Preferences, per section (Letterboxd has no series; MyAnimeList, AniList: anime) */
const AUD_CHOICES = [["movie", ["imdb", "mdb", "popcorn", "lb", "tmdb", "trakt"]], ["show", ["imdb", "mdb", "popcorn", "tmdb", "trakt"]],
  ["anime", ["mal", "al", "imdb", "mdb", "popcorn", "lb", "tmdb", "trakt"]]];
const LF_STATUS = [["watched", "Watched"], ["progress", "In progress"], ["unwatched", "Unwatched"]];
const LF_SITE = { imdb: "IMDb", letterboxd: "Letterboxd", trakt: "Trakt", mal: "MyAnimeList", anilist: "AniList", rt: "Rotten Tomatoes", plex: "Plex" };

function lfValue(i, f) {
  const x = (i.f && i.f.x) || {};
  if (LF_SOURCES[f]) return ratingOf(i, f);
  switch (f) {
    case "imdb_votes": { const r = ((i.f || {}).r || {}).imdb; return r && r[1] != null ? r[1] : null; }
    case "my": return i.my_rating != null ? i.my_rating : null;
    case "aud": return audOf(i).v;
    case "year": return i.year || null;
    case "runtime": return i.minutes || null;
    case "cs": return x.cs != null ? x.cs : null;
    case "notes": return (i.f && i.f.notes) || 0;
    case "genres": return i.genres || [];
    case "country": return x.countries || [];
    case "language": return x.languages || [];
    case "company": return x.companies || [];
    case "cert": return x.cert ? [x.cert] : [];
    case "awards": return (i.f && i.f.aw) || [];   // 0.8.19, from OMDb: the main prize of the title (Oscar, Emmy)
    case "wins": return i.f && i.f.wins != null ? i.f.wins : null;
    case "tags": return i.tags || [];
    case "posted": return ((i.f && i.f.posted) || []).map(s => LF_SITE[s] || s);
    case "title": return i.label || "";
    case "status": return i.status;
    case "reviewed": return !!i.reviewed;
    case "new": return !!i.new;
    case "manual": return !!(i.f && i.f.manual);
    case "released": return /^\d{4}-\d{2}-\d{2}$/.test(i.released || "") ? i.released : "";   // only the year is known: no day to compare
    case "added": return (i.added || "").slice(0, 10);
    case "watched": return (i.watched_at || "").slice(0, 10);
  }
  return null;
}
/* is a piece filled in enough to be used? (the builder skips the others while counting, and asks before saving) */
function lfDone(p) {
  const k = (LF_F[p.f] || {}).kind;
  if (!k) return false;
  if (k === "num") return p.o === "has" || p.o === "none" || (typeof p.v === "number" && (p.o !== "between" || typeof p.v2 === "number"));
  if (k === "list") return Array.isArray(p.v) && p.v.length > 0;
  if (k === "text") return typeof p.v === "string" && p.v.trim() !== "";
  if (k === "enum") return !!p.v;
  if (k === "date" && lfRel(p.o)) return Number.isInteger(p.v) && p.v >= 1 && p.v <= 1000 && LF_UNITS.some(u => u[0] === p.u);
  if (k === "date") return /^\d{4}-\d{2}-\d{2}$/.test(p.v || "") && (p.o !== "between" || /^\d{4}-\d{2}-\d{2}$/.test(p.v2 || ""));
  return true;
}
function lfPiece(p, i) {
  if (!lfDone(p)) return true;
  const k = LF_F[p.f].kind, v = lfValue(i, p.f);
  if (k === "num") {
    const none = v == null || (p.f === "notes" && !v);   // no quick note is the number 0
    if (p.o === "has") return !none;
    if (p.o === "none") return none;
    if (v == null) return false;
    if (p.o === "eq") return v === p.v;
    return p.o === "gte" ? v >= p.v : p.o === "lte" ? v <= p.v : v >= p.v && v <= p.v2;
  }
  if (k === "list") {
    const have = new Set(v.map(s => String(s).toLowerCase())), want = p.v.map(s => s.toLowerCase());
    return p.o === "any" ? want.some(w => have.has(w)) : p.o === "all" ? want.every(w => have.has(w)) : !want.some(w => have.has(w));
  }
  if (k === "text") { const has = v.toLowerCase().includes(p.v.trim().toLowerCase()); return p.o === "has" ? has : !has; }
  if (k === "enum") return p.o === "is" ? v === p.v : v !== p.v;
  if (k === "bool") return p.o === "yes" ? v : !v;
  if (k === "date" && lfRel(p.o)) { const from = lfAgo(p.v, p.u); return !!v && (p.o === "older" ? v < from : v >= from && v <= isoDay(new Date())); }
  if (k === "date") { if (!v) return false; return p.o === "after" ? v >= p.v : p.o === "before" ? v <= p.v : v >= p.v && v <= p.v2; }
  return true;
}
function lfMatch(node, i) {
  if (!node) return true;
  if (!node.items) return lfPiece(node, i);
  return node.op === "or" ? node.items.some(n => lfMatch(n, i)) : node.items.every(n => lfMatch(n, i));
}
const lfFind = id => FILTERS.find(f => f.id === id) || null;
/* 0.9.9: only the filter that changed is sent, and the answer has them all: one made on another device stays */
async function lfSave(change) {
  const r = await api("/api/me/prefs", change);
  if (r.ok && Array.isArray(r.filters)) FILTERS = r.filters;
  return r;
}

/* ---------- the button and its menu ---------- */
function lfButton(active) {
  return `<span class="lfdd" id="lfdd">${active
    ? `<button type="button" class="btn lfname on" id="lfopen" title="Your custom filters">${esc(active.name)}</button><button type="button" class="btn lfx" id="lfclear" aria-label="Clear the filter" title="Clear the filter">×</button>`
    : '<button type="button" class="btn lfname" id="lfopen" title="Your custom filters">Custom filter</button>'}<button type="button" class="btn caret" id="lfcaret" aria-label="Your custom filters" aria-haspopup="menu">▾</button>
    <div class="lfmenu" id="lfmenu" hidden></div></span>`;
}
let lfCtx = null, lfAsk = "";   // the library page the menu belongs to; the filter whose delete is being asked
function lfWireButton(ctx) {
  lfCtx = ctx; lfAsk = "";
  if (!$("lfopen")) return;   // 0.8.7: Collections / Franchises have no filter bar (the page stayed "Loading" forever)
  const open = e => { e.stopPropagation(); const m = $("lfmenu"); if (m.hidden) { lfMenu(); m.hidden = false; } else m.hidden = true; };
  $("lfopen").onclick = open; $("lfcaret").onclick = open;
  if ($("lfclear")) $("lfclear").onclick = e => { e.stopPropagation(); ctx.choose(""); };
  $("lfmenu").onclick = lfMenuClick;
}
function lfMenu() {
  const m = $("lfmenu"); if (!m || !lfCtx) return;
  const cat = lfCtx.cat, mine = FILTERS.filter(f => f.show.includes(cat)), hidden = FILTERS.filter(f => !f.show.includes(cat));
  const row = (f, off) => lfAsk === f.id
    ? `<div class="lfmi ask"><span class="n">Delete “${esc(f.name)}”?</span><button type="button" class="qnlink bad" data-lz="${esc(f.id)}">Delete</button><button type="button" class="qnlink" data-lc="1">Cancel</button></div>`
    : `<div class="lfmi ${off ? "off" : ""} ${lfCtx.active === f.id ? "sel" : ""}"><button type="button" class="n" ${off ? "disabled" : `data-lp="${esc(f.id)}"`}>${esc(f.name)}</button>
      <button type="button" class="ic" data-le="${esc(f.id)}" title="Edit">${ico("pen")}</button><button type="button" class="ic" data-lv="${esc(f.id)}" title="${off ? "Show it here" : "Hide it here"}">${off ? "◌" : ico("eye")}</button><button type="button" class="ic" data-ld="${esc(f.id)}" title="Delete">${ico("trash")}</button></div>`;
  const draft = LF_DRAFT[cat] ? `<div class="lfmi ${lfCtx.active === "draft" ? "sel" : ""}"><button type="button" class="n" data-lp="draft">Custom filter (not saved)</button><button type="button" class="ic" data-le="draft" title="Edit and save">${ico("pen")}</button></div>` : "";
  m.innerHTML = (mine.length || draft ? '<div class="lfmh">Your filters</div>' : "") + draft + mine.map(f => row(f, false)).join("") +
    (hidden.length ? `<div class="lfmh">Hidden in ${esc(CAT_NAMES[cat] || "this section")}</div>` + hidden.map(f => row(f, true)).join("") : "") +
    (FILTERS.length || draft ? '<div class="lfsep"></div>' : "") + '<button type="button" class="lfmi lfadd" data-ln="1">+ New filter</button>';
}
async function lfMenuClick(e) {
  e.stopPropagation();
  const b = e.target.closest("button"); if (!b || !lfCtx) return;
  const d = b.dataset, cat = lfCtx.cat;
  if (d.lp) { $("lfmenu").hidden = true; lfCtx.choose(d.lp); return; }
  if (d.ln) { $("lfmenu").hidden = true; lfBuilder(null); return; }
  if (d.le) { $("lfmenu").hidden = true; lfBuilder(d.le); return; }
  if (d.lc) { lfAsk = ""; lfMenu(); return; }
  if (d.ld) { lfAsk = d.ld; lfMenu(); return; }
  if (d.lv || d.lz) {
    const f = d.lv && lfFind(d.lv);
    lfAsk = "";
    const r = await lfSave(f ? { filter: Object.assign({}, f, { show: f.show.includes(cat) ? f.show.filter(s => s !== cat) : f.show.concat(cat) }) } : { filter_gone: d.lz });
    if (!r.ok) { toast(r.msg || "Could not save", true); lfMenu(); return; }
    if (!$("lfmenu")) return;
    const gone = d.lz || (f && !lfFind(d.lv).show.includes(cat));
    if (gone && lfCtx.active === (d.lz || d.lv)) { $("lfmenu").hidden = true; lfCtx.choose(""); return; }
    lfMenu();
  }
}
document.addEventListener("click", e => { const m = $("lfmenu"); if (m && !m.hidden && !e.target.closest("#lfdd")) { m.hidden = true; lfAsk = ""; } });
document.addEventListener("keydown", e => {
  if (e.key !== "Escape") return;
  if ($("lfveil")) { e.preventDefault(); lfClose(); return; }
  const m = $("lfmenu"); if (m && !m.hidden) { m.hidden = true; lfAsk = ""; }
});

/* ---------- the builder: a pop-up over the darkened page ---------- */
let LB = null;   // {cat, items, id (editing), name, show, root, naming}
const lfNewPiece = () => ({ f: "status", o: "is", v: "unwatched" });
const lfRandId = () => "f" + Array.from(crypto.getRandomValues(new Uint8Array(4)), b => b.toString(16).padStart(2, "0")).join("");
function lfBuilder(id) {
  if (!lfCtx) return;
  const cat = lfCtx.cat, src = id === "draft" ? LF_DRAFT[cat] : id ? lfFind(id) : null;
  LB = { cat, items: lfCtx.items, id: id && id !== "draft" ? id : null, name: src && id !== "draft" ? src.name : "",
    show: src && src.show ? src.show.slice() : [cat], root: src ? JSON.parse(JSON.stringify(src.root)) : { op: "and", items: [lfNewPiece()] }, naming: false };
  const v = document.createElement("div");
  v.id = "lfveil"; v.className = "lfveil";
  v.innerHTML = '<div class="lfdlg" role="dialog" aria-modal="true" aria-label="Custom filter"></div>';
  document.body.appendChild(v);
  v.onmousedown = e => { if (e.target === v) lfClose(); };
  v.addEventListener("click", lfClick); v.addEventListener("change", lfChange); v.addEventListener("input", lfInput);
  requestAnimationFrame(() => v.classList.add("on"));
  lfDraw();
}
window.addEventListener("hashchange", () => { if ($("lfveil")) lfClose(); });   // Back of the browser: the builder belongs to the page that was left
function lfClose() { const v = $("lfveil"); if (v) v.remove(); LB = null; }
const lfNode = path => path.reduce((n, k) => n.items[k], LB.root);
const lfPath = s => (s ? s.split(".").map(Number) : []);
function lfDraw(keepFocus) {
  const dlg = document.querySelector("#lfveil .lfdlg"); if (!dlg || !LB) return;
  const sel = keepFocus && document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.k : null;
  dlg.innerHTML = `<h3>${esc(LB.id ? "Edit “" + LB.name + "”" : "New filter")}</h3><div class="sub">Build it from pieces: <b>and</b> / <b>or</b> between them (a click switches), groups for the harder ones. Titles that cannot have a piece (Letterboxd on a series, for example) do not match it.</div>
    ${lfGroupHTML(LB.root, [], 1)}
    <div class="lffoot ${esc(LB.naming ? "" : "pick")}">${LB.naming
      ? `<input id="lfname" maxlength="40" placeholder="Name of the filter" value="${esc(LB.name)}"><span class="sp"></span><button type="button" class="btn" data-lb="back">Back</button><button type="button" class="btn-p" data-lb="store">Save</button>`
      : `<span class="muted" id="lfcount"></span><span class="sp"></span><span class="lfshow"><span class="small muted">Show in</span>${["movie", "show", "anime"].map(s => `<span class="chip ${LB.show.includes(s) ? "on" : ""}" data-ls="${s}" role="button" tabindex="0">${esc(CAT_NAMES[s])}</span>`).join("")}</span>
        <button type="button" class="btn" data-lb="cancel">Cancel</button><button type="button" class="btn" data-lb="apply">Apply</button><button type="button" class="btn-p" data-lb="save">${LB.id ? "Save" : "Save as…"}</button>`}</div>`;
  lfCount();
  if (LB.naming) $("lfname").focus();
  else if (sel) { const el = dlg.querySelector(`[data-k="${CSS.escape(sel)}"]`); if (el) el.focus(); }
}
function lfCount() {
  const c = $("lfcount"); if (!c || !LB) return;
  const n = LB.items.filter(i => lfMatch(LB.root, i)).length;
  c.innerHTML = `<b>${esc(n)}</b> ${esc(n === 1 ? "title matches" : "titles match")} in ${esc(CAT_NAMES[LB.cat])}`;
}
function lfGroupHTML(g, path, depth) {
  const p = path.join(".");
  const join = `<button type="button" class="lfjoin" data-lj="${esc(p)}"><span class="${g.op === "and" ? "on" : ""}">and</span><span class="${g.op === "or" ? "on" : ""}">or</span></button>`;
  const rows = g.items.map((n, k) => (k ? join : "") + (n.items ? lfGroupHTML(n, path.concat(k), depth + 1) : lfPieceHTML(n, path.concat(k)))).join("");
  const add = `<div class="lfadds"><button type="button" class="qnlink acc" data-la="${esc(p)}">+ Add piece</button>${depth < 3 ? `<button type="button" class="qnlink acc" data-lg="${esc(p)}">+ Add group</button>` : ""}${depth > 1 ? `<button type="button" class="qnlink" data-lx="${esc(p)}">Remove group</button>` : ""}</div>`;
  return depth > 1 ? `<div class="lfgrp">${rows}${add}</div>` : rows + add;
}
function lfSuggest(f) {
  const vals = new Set();
  (LB.items || []).forEach(i => { const v = lfValue(i, f); if (Array.isArray(v)) v.forEach(x => x && vals.add(String(x))); });
  return [...vals].sort((a, b) => a.localeCompare(b)).slice(0, 400);
}
function lfPieceHTML(n, path) {
  const p = path.join("."), def = LF_F[n.f] || LF_F.status, k = def.kind, bad = LB.tried && !lfDone(n);
  const fsel = `<select data-pf="${esc(p)}" data-k="f${esc(p)}">${LF_FIELDS.map(([g, list]) => `<optgroup label="${esc(g)}">${list.map(([id, label]) => `<option value="${esc(id)}" ${id === n.f ? "selected" : ""}>${esc(label)}</option>`).join("")}</optgroup>`).join("")}</select>`;
  const osel = `<select data-po="${esc(p)}">${lfOps(n.f).map(([id, label]) => `<option value="${esc(id)}" ${id === n.o ? "selected" : ""}>${esc(label)}</option>`).join("")}</select>`;
  let val = "";
  const numIn = (key, v) => `<input type="number" step="any" min="0" ${def.of ? `max="${esc(def.of)}"` : ""} data-pv="${esc(p)}" data-w="${key}" data-k="${key}${esc(p)}" value="${esc(v != null ? v : "")}" class="lfnum">`;
  if (k === "num" && n.o !== "has" && n.o !== "none") val = numIn("v", n.v) + (n.o === "between" ? `<span class="muted">and</span>${numIn("v2", n.v2)}` : "") + (def.of ? `<span class="muted">/ ${esc(def.of)}</span>` : "");
  else if (k === "list") {
    const dl = "lfdl" + p.replace(/\./g, "_");
    val = `<span class="lfvals">${(n.v || []).map((x, j) => `<span class="lfval">${esc(x)}<button type="button" data-pr="${esc(p)}" data-j="${esc(j)}" aria-label="Remove">×</button></span>`).join("")}<input list="${esc(dl)}" data-pl="${esc(p)}" data-k="l${esc(p)}" placeholder="add…" class="lfadd1"><datalist id="${esc(dl)}">${lfSuggest(n.f).map(x => `<option value="${esc(x)}"></option>`).join("")}</datalist></span>`;
  } else if (k === "text") val = `<input data-pv="${esc(p)}" data-w="v" data-k="v${esc(p)}" maxlength="80" value="${esc(n.v || "")}" placeholder="text">`;
  else if (k === "enum") val = `<select data-pv="${esc(p)}" data-w="v">${LF_STATUS.map(([id, label]) => `<option value="${esc(id)}" ${id === n.v ? "selected" : ""}>${esc(label)}</option>`).join("")}</select>`;
  else if (k === "date" && lfRel(n.o)) val = `<input type="number" step="1" min="1" max="1000" data-pv="${esc(p)}" data-w="v" data-k="v${esc(p)}" value="${esc(n.v != null ? n.v : "")}" class="lfnum" aria-label="How many"><select data-pv="${esc(p)}" data-w="u" aria-label="Days, months or years">${LF_UNITS.map(([id, label]) => `<option value="${esc(id)}" ${id === n.u ? "selected" : ""}>${esc(label)}</option>`).join("")}</select>${n.o === "older" ? '<span class="muted">ago</span>' : ""}`;
  else if (k === "date") val = `<input type="date" data-pv="${esc(p)}" data-w="v" value="${esc(n.v || "")}">` + (n.o === "between" ? `<span class="muted">and</span><input type="date" data-pv="${esc(p)}" data-w="v2" value="${esc(n.v2 || "")}">` : "");
  return `<div class="lfpiece ${bad ? "bad" : ""}">${fsel}${osel}${val}<button type="button" class="lfdel" data-pd="${esc(p)}" aria-label="Remove this piece">×</button></div>`;
}
function lfFresh(f) {   // a piece just switched to another field: its first way and an empty value
  const k = LF_F[f].kind, n = { f, o: lfOps(f)[0][0] };
  if (k === "date") { n.v = 12; n.u = "month"; }
  if (k === "enum") n.v = "unwatched";
  if (k === "list") n.v = [];
  return n;
}
function lfChange(e) {
  const t = e.target, d = t.dataset; if (!LB) return;
  if (d.pf != null) { const path = lfPath(d.pf), parent = lfNode(path.slice(0, -1)); parent.items[path[path.length - 1]] = lfFresh(t.value); lfDraw(); return; }
  if (d.po != null) { const n = lfNode(lfPath(d.po)), was = n.o; n.o = t.value;
    if (LF_F[n.f].kind === "date" && lfRel(was) !== lfRel(n.o)) { delete n.v; delete n.v2; delete n.u; if (lfRel(n.o)) { n.v = 12; n.u = "month"; } } if (LF_F[n.f].kind === "num" && (n.o === "has" || n.o === "none")) { delete n.v; delete n.v2; } lfDraw(); return; }
  if (d.pl != null && t.value.trim()) { const n = lfNode(lfPath(d.pl)), v = t.value.trim().slice(0, 60); if (!n.v.includes(v) && n.v.length < 12) n.v.push(v); lfDraw(true); return; }
  if (d.pv != null) lfInput(e);
}
function lfInput(e) {
  const t = e.target, d = t.dataset; if (!LB || d.pv == null) return;
  const n = lfNode(lfPath(d.pv)), k = LF_F[n.f].kind;
  if (k === "num" || (k === "date" && lfRel(n.o) && d.w === "v")) { const v = t.value === "" ? undefined : Number(t.value); n[d.w] = Number.isFinite(v) ? v : undefined; }
  else n[d.w] = t.value;
  t.closest(".lfpiece").classList.toggle("bad", !!LB.tried && !lfDone(n));
  lfCount();
}
function lfAllDone(node) { return node.items ? node.items.length > 0 && node.items.every(lfAllDone) : lfDone(node); }
async function lfClick(e) {
  if (!LB) return;
  const b = e.target.closest("button, [data-ls]"); if (!b) return;
  const d = b.dataset;
  if (d.lj != null) { const g = lfNode(lfPath(d.lj)); g.op = g.op === "and" ? "or" : "and"; lfDraw(); return; }
  if (d.la != null) { lfNode(lfPath(d.la)).items.push(lfNewPiece()); lfDraw(); return; }
  if (d.lg != null) { lfNode(lfPath(d.lg)).items.push({ op: "or", items: [lfNewPiece()] }); lfDraw(); return; }
  if (d.lx != null || d.pd != null) {
    const path = lfPath(d.lx != null ? d.lx : d.pd), parent = lfNode(path.slice(0, -1));
    parent.items.splice(path[path.length - 1], 1);
    if (!LB.root.items.length) LB.root.items.push(lfNewPiece());
    lfDraw(); return;
  }
  if (d.pr != null) { lfNode(lfPath(d.pr)).v.splice(Number(d.j), 1); lfDraw(); return; }
  if (d.ls) { const s = d.ls; LB.show = LB.show.includes(s) ? LB.show.filter(x => x !== s) : LB.show.concat(s); b.classList.toggle("on", LB.show.includes(s)); return; }
  const act = d.lb; if (!act) return;
  if (act === "cancel") { lfClose(); return; }
  if (act === "back") { LB.name = ($("lfname") || {}).value || LB.name; LB.naming = false; lfDraw(); return; }
  if (!lfAllDone(LB.root)) { LB.tried = true; lfDraw(); toast("Complete or remove the pieces in red", true); return; }
  if (act === "apply") {
    const cat = LB.cat, root = JSON.parse(JSON.stringify(LB.root)), ctx = lfCtx;
    LF_DRAFT[cat] = { name: LB.id ? LB.name + " (changed)" : "Custom filter", root, show: LB.show.slice() };
    lfClose(); ctx.choose("draft"); return;
  }
  if (act === "save" && LB.id) { await lfStore(LB.name); return; }
  if (act === "save") { LB.naming = true; lfDraw(); return; }
  if (act === "store") { const name = ($("lfname").value || "").trim(); if (!name) { toast("Give the filter a name", true); return; } await lfStore(name); }
}
async function lfStore(name) {
  if (!LB || LB.saving) return;   // a second press made a second filter
  if (!LB.show.length) LB.show = [LB.cat];
  const f = { id: LB.id || lfRandId(), name: name.slice(0, 40), show: LB.show.slice(), root: JSON.parse(JSON.stringify(LB.root)) };
  const lb = LB; lb.saving = true;
  const r = await lfSave({ filter: f });
  lb.saving = false;
  if (!r.ok) { toast(r.msg || "Could not save the filter", true); return; }
  if (LB !== lb) return;
  const cat = LB.cat, ctx = lfCtx;
  delete LF_DRAFT[cat];
  toast("Filter saved");
  lfClose();
  ctx.choose(f.show.includes(cat) ? f.id : "");
}

/* ---------- the page goes and comes back (a diagonal rise out of the blur) ---------- */
function lfAnimateOut(el, done) {
  if (!el) { done(); return; }
  el.classList.add("lfout");
  setTimeout(done, 190);
}
function lfAnimateIn(el) {
  if (!el) return;
  const kids = [...el.querySelectorAll(".grid > *, .blist > *, .banners > *")].slice(0, 120);
  if (!kids.length) return;
  const x0 = Math.min(...kids.map(k => k.offsetLeft)), y0 = Math.min(...kids.map(k => k.offsetTop));
  const w = Math.max(1, kids[0].offsetWidth), h = Math.max(1, kids[0].offsetHeight);
  kids.forEach(k => {
    const c = Math.round((k.offsetLeft - x0) / w), r = Math.round((k.offsetTop - y0) / h);
    k.style.setProperty("--lfd", Math.min(1400, (c + r) * 55) + "ms");
    k.classList.add("lfin");
  });
  setTimeout(() => kids.forEach(k => { k.classList.remove("lfin"); k.style.removeProperty("--lfd"); }), 2000);
}
