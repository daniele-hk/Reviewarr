/* ======================================================================
   LIBRARY SYNC › REVIEWS (0.8.18): ratings and reviews from IMDb, Letterboxd (the .zip or its files),
   Trakt or any CSV. The server reads the file (importer.py) and keeps it for its owner only, for an hour; this page
   shows what it found, the columns of any CSV with the server's guesses (green sure, orange a guess), the options,
   the reviews already in Reviewarr side by side, then the background run and its report. Every import starts from the
   default options: nothing is remembered between two files. The onboarding (onboard.js) mounts the same screen in
   setup mode (no Import button: the setup starts it at the end, see impStartSaved).
   Uses app.js helpers at call time (api, esc, toast, plural, fmtN, $), so it loads before app.js.
   ====================================================================== */
const IMP_TARGETS = [["ignore", "Ignore"], ["title", "Title"], ["year", "Year"], ["imdb", "IMDb id"], ["tmdb", "TMDB id"],
  ["kind", "Movie or show"], ["rating:5", "Rating, scale 0–5"], ["rating:10", "Rating, scale 1–10"], ["rating:100", "Rating, scale 0–100"],
  ["rtitle", "Review title"], ["body", "Review text"], ["date:ymd", "Review date, year-month-day"], ["date:dmy", "Review date, day/month/year"],
  ["date:mdy", "Review date, month/day/year"], ["watched:ymd", "Watched date, year-month-day"], ["watched:dmy", "Watched date, day/month/year"],
  ["watched:mdy", "Watched date, month/day/year"]];
const IMP_HOW = "IMDb › Your ratings › ⋯ › Export · Letterboxd › Settings › Data › Export your data (the whole .zip) · Trakt: a CSV with IMDb ids · or any CSV of your own";
let impSaved = null;   // the onboarding's choice, started at its end
let impLast = null;    // 0.8.18: the screen of the file loaded here, back as it was after another tab

const impDay = d => d ? new Date(d.slice(0, 10) + "T12:00:00").toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "";
const impStars = r => r == null ? "" : fmtN(r) + "/10";

/* box: where to draw; cfg.setup: inside the onboarding (no Import button, impSaved keeps the choice) */
async function importReviews(box, cfg = {}) {
  const st = { info: null, plan: {}, options: {}, prev: null, policy: "mine", choices: {}, at: 0, seq: 0, full: {}, open: {} };
  if (!cfg.setup) {
    const s = await api("/api/import/status");
    if (s.away) return boxFailed(box, s.msg, () => importReviews(box, cfg));   // an import may be going on
    if (s.state === "running") return impProgress(box, cfg);
    if (s.report) return impReport(box, s, cfg);
    const p = await api("/api/import/pending");   // the file is kept on the server for an hour
    if (p.ok) {
      if (impLast && impLast.info.name === p.name && impLast.info.rows === p.rows) return impEdit(box, impLast, cfg);
      impFill(st, p, cfg);
      impLast = st;
      return impEdit(box, st, cfg);
    }
    impLast = null;
  }
  impDrop(box, st, cfg);
}

function impDrop(box, st, cfg) {
  box.innerHTML = `<div class="impdrop" id="impdrop" role="button" tabindex="0">${lpOn() ? "" : `<b>${esc("Drop a file here, or")}</b> `}<a class="score">${esc(lpOn() ? "Choose a file" : "choose one")}</a>
      <div class="small dim" style="margin-top:6px">${esc(".csv or a Letterboxd .zip · up to 20 MB")}</div>
      <div class="small muted" style="margin-top:8px">${esc(IMP_HOW)}</div></div>
    <input type="file" id="impf" accept=".csv,.zip,.tsv,.txt" hidden>
    <p class="small dim" style="margin-top:10px">${esc("Only you see the file. Nothing changes until you press Import; the file is forgotten after it.")}</p>`;
  const drop = $("impdrop"), inp = $("impf");
  const pick = () => inp.click();
  drop.onclick = pick;
  drop.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } };
  inp.onchange = () => { const f = inp.files[0]; if (f) impUpload(box, st, cfg, f); };
  drop.ondragover = e => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = e => { e.preventDefault(); drop.classList.remove("over"); const f = e.dataTransfer.files[0]; if (f) impUpload(box, st, cfg, f); };
}

async function impUpload(box, st, cfg, f) {
  if (f.size > 20 * 1024 * 1024) { toast("The file is too large (at most 20 MB)", true); return; }
  const fd = new FormData(); fd.append("file", f);
  box.querySelector(".impdrop").classList.add("busy");
  const r = await api("/api/import/read", fd);
  if (!r.ok) { toast(r.msg || "The file could not be read", true); box.querySelector(".impdrop").classList.remove("busy"); return; }
  impFill(st, r, cfg);
  if (!cfg.setup) impLast = st;
  impEdit(box, st, cfg);
}
function impFill(st, r, cfg) {   // the default options of a file: nothing is remembered from an earlier one
  st.info = r;
  st.plan = {}; (r.columns || []).forEach(c => { st.plan[c.n] = c.target; });
  st.options = Object.assign({}, r.options);
  if (cfg.setup) st.options.titles = true;   // the setup asks for TMDB in its next step
  st.policy = "mine"; st.choices = {}; st.at = 0; st.end = false; st.full = {}; st.open = {};
  // 0.8.19: review titles written in the list, kept for this file whatever the ticks (First sentence included)
  st.edits = {}; st.auto = {}; st.editing = null; st.filt = "all"; st.listOpen = false;
}

function impTick(k, label, sub, on, off, cls = "") {
  return `<label class="imptick ${esc((off ? "off " : "") + cls)}"><input type="checkbox" data-opt="${esc(k)}" ${esc(on && !off ? "checked" : "")} ${esc(off ? "disabled" : "")}>
    <span><b>${esc(label)}</b><small>${esc(off || sub)}</small></span></label>`;
}

function impEdit(box, st, cfg) {
  const i = st.info, c = i.counts, o = st.options;
  const ex = "“A quiet ache. Two people who almost…” → title “A quiet ache”, the rest in the text.";
  const ticks = [
    impTick("titles", "Titles", plural(c.titles, "title") + (cfg.setup ? ", added as titles of your own when they are not on a server" : " in the file: those not in your library are added as titles of your own (from TMDB)"), o.titles, !i.tmdb && !cfg.setup ? "Needs TMDB (Settings › Integrations): without it only titles already in your library come in" : ""),
    impTick("ratings", "Ratings", plural(c.ratings, "rating") + (i.kind === "letterboxd" ? ", half stars turned into the 1–10 scale" : ""), o.ratings, c.ratings ? "" : "This file has no ratings"),
    impTick("reviews", "Reviews", plural(c.reviews, "review") + " with their text and date; one without a date takes today's", o.reviews, c.reviews ? "" : "This file has no reviews"),
    // 0.8.19: reviews without Ratings bring the rating that belongs to each review
    impTick("review_ratings", "With their own rating", (c.review_ratings || 0).toLocaleString() + " of the " + c.reviews.toLocaleString() + " reviews have one in the file. Only those ratings come in: ratings of titles without a review stay out",
      o.review_ratings, c.review_ratings ? "" : "No review in this file has a rating", "sub" + (o.reviews && !o.ratings ? "" : " hide")),
    impTick("watched", "Watched dates", plural(c.watched, "date") + ", on the movies of your own (a server keeps its own watched marks)", o.watched, c.watched ? "" : "This file has no watched dates")
  ];
  if (c.untitled) ticks.push(impTick("first", "First sentence as the review title", ex + " Only when the first sentence is short; untick to keep everything in the text.", o.first, c.first ? "" : "The first sentences are too long to be titles"));
  const cols = i.kind === "csv" ? `<table class="mapt mapcols"><thead><tr><th>${esc("Column in your file")}</th><th>${esc("First values")}</th><th>${esc("Goes to")}</th></tr></thead><tbody>
      ${i.columns.map(col => `<tr><td><b>${esc(col.name || "(no name)")}</b></td><td class="muted">${esc(col.values.map(x => x.length > 40 ? x.slice(0, 39) + "…" : x).join(" · "))}</td>
        <td><select data-col="${esc(col.n)}" class="${esc(st.plan[col.n] === "ignore" ? "" : col.sure && st.plan[col.n] === col.target ? "g" : "q")}">${IMP_TARGETS.map(([v, l]) => `<option value="${esc(v)}" ${esc(st.plan[col.n] === v ? "selected" : "")}>${esc(l)}</option>`).join("")}</select></td></tr>`).join("")}
      </tbody></table><div class="impfound" id="impsample"></div>` : "";
  const note = i.kind === "csv" ? "Not a known export: check the columns. Green: sure. Orange: a guess to check." : (i.files.length > 1 ? "Read: " + i.files.join(", ") : "");
  box.innerHTML = `<div class="imphead"><b>${esc(i.label)}</b><span class="small muted">${esc(i.name + " · " + plural(i.rows, "row"))}</span>
      ${cfg.setup ? "" : `<button class="btn-g btn-s" id="impx">${esc("Another file")}</button>`}</div>
    ${note ? `<p class="small muted" style="margin:0 0 10px">${esc(note)}</p>` : ""}${cols}
    <div class="impfound"><div class="impwhat">${ticks.join("")}</div></div>
    <div id="impv"></div>`;
  if ($("impx")) $("impx").onclick = async () => { if (!await took("/api/import/cancel", {}, "Could not stop it")) return; impLast = null; impDrop(box, st, cfg); };
  box.querySelectorAll("[data-col]").forEach(s => s.onchange = () => { st.plan[s.dataset.col] = s.value; s.className = s.value === "ignore" ? "" : "q"; impPreview(box, st, cfg); });
  box.querySelectorAll("[data-opt]").forEach(t => t.onchange = () => {
    st.options[t.dataset.opt] = t.checked;
    st.auto = {};   // the program's titles change with the ticks; the user's edits stay
    const sub = box.querySelector('[data-opt="review_ratings"]');
    if (sub) sub.closest(".imptick").classList.toggle("hide", !(st.options.reviews && !st.options.ratings));
    impPreview(box, st, cfg);
  });
  impPreview(box, st, cfg);
}

async function impPreview(box, st, cfg) {
  const seq = ++st.seq;
  const r = await api("/api/import/preview", { plan: st.plan, options: st.options, edits: st.edits });
  if (seq !== st.seq || !box.isConnected) return;
  if (!r.ok && r.away) return boxFailed($("impv"), r.msg, () => impPreview(box, st, cfg));   // 0.9.9: one answer lost: the columns and the titles written stay
  if (!r.ok) { toast(r.msg || "The file is no longer here: load it again", true); impDrop(box, st, cfg); return; }
  st.prev = r;
  if (cfg.setup) impSaved = { plan: st.plan, options: st.options, edits: st.edits, name: st.info.name, label: st.info.label, counts: r.counts };
  const sample = $("impsample");
  if (sample) sample.innerHTML = `<div class="hd"><b>${esc("Preview")}</b><span class="small muted">${esc("the first rows as they come in")}</span></div>`
    + (r.sample.length ? "" : `<div class="small muted">${esc("Nothing comes in with these choices.")}</div>`) + r.sample.map(x => `<div class="small">${esc([x.title + (x.year ? " (" + x.year + ")" : ""), impStars(x.rating), x.rtitle ? "“" + x.rtitle + "”" : (x.body ? "no title" : ""), x.watched ? "watched " + impDay(x.watched) : ""].filter(Boolean).join(" · "))}</div>`).join("");
  impList(box, st, cfg);
}

const IMP_ST = { already: ["The same review, already here", "no"], new: ["New", "ok"], title: ["New title, from TMDB", "ok"], missing: ["Not in your library: left out", "no"], conflict: ["Already here", "need"] };
function impList(box, st, cfg) {
  const r = st.prev, c = r.counts, v = $("impv"), o = st.options;
  if (!v) return;
  // 0.8.18: only what really comes in with the ticked options is counted
  const what = o.reviews && o.ratings ? "review or rating" : o.reviews ? "review" : o.ratings ? "rating" : "";
  const parts = [];
  if (c.new) parts.push(plural(c.new, what || "title", what === "review or rating" ? "reviews or ratings" : undefined) + " to bring in on titles of your library");
  if (c.add) parts.push(plural(c.add, "title") + " to add as your own, from TMDB");
  if (c.conflicts) parts.push(c.conflicts.toLocaleString() + (c.conflicts === 1 ? " already has" : " already have") + " a review here");
  if (c.same) parts.push(c.same.toLocaleString() + " already here word for word: left as they are");   // 0.8.19
  if (c.missing) parts.push(c.missing.toLocaleString() + " not in your library: left out" + (o.titles || !st.info.tmdb ? "" : " (tick Titles to add them)"));
  const summary = parts.length ? parts.join(", ") + "." : "Nothing comes in with these choices: tick what to bring in.";
  // 0.8.19: Keep both, only for a really different review (the same text on another day: pick its date)
  const nboth = r.conflicts.filter(x => x.both).length;
  const replaced = st.policy === "file" ? c.conflicts : st.policy === "both" ? nboth : st.policy === "each" ? Object.values(st.choices).filter(x => x === "file" || x === "both").length : 0;
  const take = c.new + c.add + replaced;
  const pol = (k, l) => `<button class="btn-s ${esc(st.policy === k ? "btn-p" : "btn-g")}" data-pol="${esc(k)}">${esc(l)}</button>`;
  const bar = c.conflicts ? `<div class="imppol"><span class="small muted">${esc("For the " + c.conflicts + " already here:")}</span>${pol("mine", "Keep mine for all")}${pol("file", "Use the file's for all")}${nboth ? pol("both", "Keep both for all") : ""}${pol("each", "Choose one by one")}</div>`
    + (st.policy === "both" && nboth < c.conflicts ? `<p class="small muted" style="margin:-6px 0 12px">${esc((c.conflicts - nboth) + " of them are your own review with another date (or a rating alone): those keep yours. Choose one by one to pick the file's date.")}</p>` : "") : "";
  // 0.8.19: the review's own title can be changed here, a Date column, the rating centred
  const comes = x => x.status !== "missing";
  const row = x => `<tr class="${esc(comes(x) && x.review && !x.rtitle ? "flag" : "")}"><td><b>${esc(x.title)}</b> <span class="dim">${esc(x.year || "")}</span></td>
    <td>${impRT(st, x)}</td><td class="dim">${esc(x.body || "")}</td>
    <td class="nw">${esc(x.day ? impDay(x.day) : comes(x) ? "today" : "")}</td>
    <td class="impc">${esc(x.rating == null ? "" : fmtN(x.rating))}</td><td><span class="impst ${esc(IMP_ST[x.status][1])}">${esc(IMP_ST[x.status][0])}</span></td></tr>`;
  const untitled = r.rows.filter(x => comes(x) && x.review && !x.rtitle).length, edited = r.rows.filter(x => x.id in st.edits).length;
  if ((st.filt === "none" && !untitled) || (st.filt === "mine" && !edited)) st.filt = "all";
  const list = st.filt === "none" ? r.rows.filter(x => comes(x) && x.review && !x.rtitle) : st.filt === "mine" ? r.rows.filter(x => x.id in st.edits) : r.rows;
  const shown = list.slice(0, 300);
  const all = r.rows.length + r.more;
  const rest = (st.filt === "all" ? all : list.length) - shown.length;
  const chip = (k, l, n) => `<button type="button" class="impchip ${esc(st.filt === k ? "on" : "")}" data-filt="${esc(k)}" ${esc(n ? "" : "disabled")}>${esc(l + " · " + n.toLocaleString())}</button>`;
  const chips = o.reviews ? `<div class="impfilt">${chip("all", "All", all)}${chip("none", "No title", untitled)}${chip("mine", "Edited by you", edited)}<span class="small muted">${esc("Click a review's title or its pencil to change it.")}</span></div>` : "";
  const table = chips + `<table class="mapt"><thead><tr><th>${esc("Title")}</th><th>${esc("Review title")}</th><th>${esc("Review")}</th><th>${esc("Date")}</th><th class="impc">${esc("Rating")}</th><th></th></tr></thead><tbody>${shown.map(row).join("")}</tbody></table>`
    + (rest > 0 ? `<div class="small muted" style="padding:6px 2px">${esc("and " + rest.toLocaleString() + " more")}</div>` : "");
  const each = st.policy === "each" && r.conflicts.length ? impCompare(st, take) : "";
  const chosen = Object.keys(st.choices).length;
  // chosen one by one: the number is what really comes in
  const label = "Import " + (c.new + c.add + (st.policy === "each" ? replaced : 0)).toLocaleString() + (c.conflicts ? " · " + (st.policy === "each" ? chosen + " of " + c.conflicts + " chosen" : (st.policy === "both" ? nboth + " added beside yours" : c.conflicts + (st.policy === "file" ? " replaced" : " kept"))) : "");
  v.innerHTML = `<p style="margin:14px 0 10px">${esc(summary)}</p>${bar}${each}${all ? `<details class="implist" ${esc(all <= 12 || st.listOpen ? "open" : "")}><summary class="small muted">${esc("See every row (" + all.toLocaleString() + ")")}</summary>${table}</details>` : ""}
    ${cfg.setup ? "" : `<div class="impfoot"><button class="btn-g" id="impcancel">${esc("Cancel")}</button><span style="flex:1"></span><button class="btn-p" id="impgo" ${esc(take ? "" : "disabled")}>${esc(label)}</button></div>`}`;
  v.querySelectorAll("[data-pol]").forEach(b => b.onclick = () => { st.policy = b.dataset.pol; st.at = 0; st.end = false; impList(box, st, cfg); });
  impWireTitles(box, st, cfg, v);
  v.querySelectorAll("[data-pick]").forEach(b => b.onclick = () => {
    const cf = r.conflicts[st.at], k = b.dataset.pick;
    st.end = k !== "prev" && st.at === r.conflicts.length - 1;
    if (k === "prev") st.at = Math.max(0, st.at - 1);
    else {
      if (k === "skip") delete st.choices[cf.id]; else st.choices[cf.id] = k;
      st.at = Math.min(st.at + 1, r.conflicts.length - 1);
    }
    impList(box, st, cfg);
  });
  v.querySelectorAll("[data-read]").forEach(b => b.onclick = async () => {   // Read all / Less on one side
    const cf = r.conflicts[st.at], k = cf.id + ":" + b.dataset.read;
    if (!st.full[cf.id]) {
      b.disabled = true;
      const j = await api("/api/import/full", { plan: st.plan, options: st.options, edits: st.edits, id: cf.id });
      if (!j.ok) { toast(j.msg || "Could not read it", true); b.disabled = false; return; }
      st.full[cf.id] = j;
    }
    st.open[k] = !st.open[k];
    impList(box, st, cfg);
  });
  if ($("impcancel")) $("impcancel").onclick = async () => { if (!await took("/api/import/cancel", {}, "Could not stop it")) return; impLast = null; impDrop(box, st, cfg); };
  if ($("impgo")) $("impgo").onclick = async () => {
    $("impgo").disabled = true;
    const j = await api("/api/import/start", { plan: st.plan, options: st.options, edits: st.edits, policy: st.policy, choices: st.choices });
    if (!j.ok) { toast(j.msg || "The import could not start", true); $("impgo").disabled = false; return; }
    impLast = null;
    impProgress(box, cfg);
  };
}

function impRT(st, x) {   // the review title cell: the title (or "No title, write one"), "edited", the pencil; or the field
  if (!x.review || x.status === "missing") return "";
  if (st.editing === x.id) return `<div class="imprt"><input type="text" data-rti="${esc(x.id)}" value="${esc(x.rtitle)}" maxlength="300" placeholder="${esc("Write a title, or leave it empty")}"></div>`;
  return `<div class="imprt"><button type="button" class="t ${esc(x.rtitle ? "" : "none")}" data-rte="${esc(x.id)}">${esc(x.rtitle ? "“" + x.rtitle + "”" : "No title, write one")}</button><span class="mine ${esc(x.id in st.edits ? "" : "hide")}">${esc("edited")}</span><button type="button" class="pen" data-rte="${esc(x.id)}" title="${esc("Change the review's title")}" aria-label="${esc("Change the review's title")}">${ico("pen")}</button></div>`;
}

function impWireTitles(box, st, cfg, v) {
  const d = v.querySelector(".implist");
  if (d) d.ontoggle = () => { st.listOpen = d.open; };
  v.querySelectorAll("[data-filt]").forEach(b => b.onclick = () => { st.filt = b.dataset.filt; impList(box, st, cfg); });
  v.querySelectorAll("[data-rte]").forEach(b => b.onclick = () => { st.editing = b.dataset.rte; st.listOpen = true; impList(box, st, cfg); });
  const inp = v.querySelector("[data-rti]");
  if (!inp) return;
  const id = inp.dataset.rti, x = st.prev.rows.find(y => y.id === id);
  if (!(id in st.auto)) st.auto[id] = x ? x.rtitle : "";
  let closed = false;
  const close = keep => {
    if (closed) return;
    closed = true;
    st.editing = null;
    const val = inp.value.replace(/\s+/g, " ").trim().slice(0, 300);
    if (keep === false) delete st.edits[id];   // Esc: back to the program's title
    else if (val === st.auto[id]) delete st.edits[id];
    else st.edits[id] = val;
    impPreview(box, st, cfg);
  };
  inp.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); close(true); } else if (e.key === "Escape") { e.preventDefault(); close(false); } };
  inp.onblur = () => close(true);
  inp.focus();
  inp.select();
}

function impCompare(st, take) {
  const r = st.prev, cf = r.conflicts[st.at], pick = st.choices[cf.id];
  // 0.8.18: each side opens to the whole review (Read all), and closes again (Less)
  const side = (who, d, k, btn) => {
    const open = !!st.open[cf.id + ":" + k], body = open && st.full[cf.id] ? st.full[cf.id][k] : d.body;
    return `<div class="impfound ${esc(pick === k ? "on" : "")}"><div class="hd"><b>${esc(who)}</b><span class="small muted">${esc([impDay(d.day), impStars(d.rating)].filter(Boolean).join(" · "))}</span></div>
    <div class="small"><b>${esc(d.title || "No title")}</b><div class="muted impbody ${esc(open ? "open" : "")}">${esc(body || "")}</div>
    ${d.more ? `<button type="button" class="linkbtn small" data-read="${esc(k)}">${esc(open ? "Less ▴" : "Read all ▾")}</button>` : ""}</div>
    <p style="margin:10px 0 0"><button class="btn-s ${esc(k === "file" ? "btn-p" : "")}" data-pick="${esc(k)}">${esc(btn)}</button></p></div>`;
  };
  const dates = cf.kind === "date";   // 0.8.19: the same review on two days: one review, which date
  return `<h3 class="impq">${esc(cf.title + (dates ? " · the same review, two dates: which date should it keep?" : " · which one to keep?"))}</h3>
    <div class="imppair">${side("Yours, in Reviewarr", cf.mine, "mine", dates ? "Keep this date" : "Keep this")}${side("From the file", cf.file, "file", dates ? "Use this date" : "Use this")}</div>
    ${cf.both ? `<p style="margin:10px 0 0"><button class="btn-s ${esc(pick === "both" ? "btn-p" : "")}" data-pick="both">${esc("Keep both")}</button> <span class="small muted">${esc("the file's review joins yours as one more review of the title, in its place by date")}</span></p>` : ""}
    <p class="small muted" style="margin-top:8px">${esc((st.at + 1) + " of " + r.conflicts.length + " · ")}<button type="button" class="linkbtn" data-pick="skip">${esc("Skip (keep mine)")}</button>${st.at ? `${esc(" · ")}<button type="button" class="linkbtn" data-pick="prev">${esc("‹ Back")}</button>` : ""}</p>
    ${st.end ? `<p class="small ok">${esc(take ? "✓ That was the last one: press Import below." : "✓ That was the last one: nothing changes.")}</p>` : ""}`;
}

/* the setup (onboard.js) starts the import chosen in its step 2, once TMDB is there */
async function impStartSaved() {
  if (!impSaved) return { ok: false };
  const j = await api("/api/import/start", { plan: impSaved.plan, options: impSaved.options, edits: impSaved.edits || {}, policy: "mine", choices: {} });
  if (j.ok) impSaved = null;   // 0.9.9: not taken: the choices stay
  return j;
}

async function impProgress(box, cfg) {
  const s = await api("/api/import/status");
  if (!box.isConnected) return;
  if (s.away) { setTimeout(() => impProgress(box, cfg), 4000); return; }   // 0.9.9: one answer lost is not the end of the import
  if (s.state !== "running") return impReport(box, s, cfg);
  const pct = s.total ? Math.round(s.done * 100 / s.total) : 0;
  box.innerHTML = `<div class="impfound"><div class="hd"><b>${esc("Importing " + s.name)}</b><span class="small muted">${esc(s.done.toLocaleString() + " of " + s.total.toLocaleString())}</span></div>
    <div class="impbar"><i style="width:${esc(pct)}%"></i></div>
    <p class="small muted" style="margin:8px 0 0">${esc("Titles not in your library are looked up on TMDB, so a large file takes a while. You can leave this page: it goes on.")}</p>
    <p style="margin:10px 0 0"><button class="btn-g btn-s" id="impstop">${esc("Stop")}</button></p></div>`;
  $("impstop").onclick = async () => { await took("/api/import/cancel", {}, "Could not stop it"); };
  setTimeout(() => impProgress(box, cfg), 1500);
}

function impReport(box, s, cfg) {
  const r = s.report || {};
  const line = (n, t) => n ? `<div><span>${esc(t)}</span><b>${esc(n.toLocaleString())}</b></div>` : "";
  const nf = (r.not_found || []).map(x => `<li>${esc(x.title + (x.year ? " (" + x.year + ")" : ""))}</li>`).join("");
  const head = s.state === "error" ? "The import stopped" : s.state === "cancelled" ? "Import stopped: what came in stays" : "Import done";
  box.innerHTML = `<div class="impfound"><div class="hd"><b>${esc(head)}</b><span class="small muted">${esc(s.name || "")}</span></div>
    <div class="impsum">${line(r.new, "New reviews and ratings")}${line(r.updated, "Replaced with the file's")}${line(r.kept, "Kept yours")}${line(r.both, "Added beside yours (Keep both)")}${line(r.dates, "The same review, with the file's date")}${line(r.same, "Already here word for word")}
      ${line(r.titles, "Titles added as your own")}${line(r.watched, "Watched dates")}${line(r.missing, "Not found")}${line(r.dupes, "Older reviews of the same title, left out")}</div>
    ${s.state === "error" ? `<p class="small warn">${esc("Something went wrong: what came in stays. Try again, or look at Settings › System › Logs.")}</p>` : ""}
    ${r.full ? `<p class="msg bad">${esc("Stopped before the end. " + r.full)}</p>` : ""}
    ${nf ? `<details style="margin-top:10px"><summary class="small muted">${esc("Not found: not in your library" + ((r.missing || 0) > 300 ? " (the first 300)" : "") + ". Add them from Search, or turn on Titles with TMDB.")}</summary><ul class="small impnf">${nf}</ul></details>` : ""}
    <p style="margin:12px 0 0;display:flex;gap:8px;flex-wrap:wrap"><button class="btn-p btn-s" id="impmore">${esc("Import another file")}</button><a class="btn btn-g btn-s" href="#/reviews">${esc("Open My reviews")}</a></p></div>`;
  $("impmore").onclick = async () => { if (await took("/api/import/clear", {})) importReviews(box, cfg); };
  if (cfg.onDone) cfg.onDone(s);
}
