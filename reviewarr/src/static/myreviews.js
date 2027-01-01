/* ======================================================================
   MY REVIEWS (moved out of app.js in 0.6.9)
   Uses app.js helpers at call time (api, esc, pref, listRow, bannerCard, poster, modal...), so it loads before app.js.
   0.6.9 Select: pick reviews (in every view) and change them together: Posted on, tags, export, delete.
   The Posted on marks show outside Select only when the user turns them on (Settings › Reviews › Writing).
   ====================================================================== */
/* 0.9.9: a title on two lines leaves two lines to the text, so there is always a free line above the marks, on every screen */
let rcObs = null;
function rcFit() {
  if (rcObs) { rcObs.disconnect(); rcObs = null; }
  const box = document.querySelector(".rcards"); if (!box) return;
  const fit = () => {
    const two = [...box.querySelectorAll(".rc h4")].map(h => [h.closest(".rc"), h.offsetHeight > 1.6 * parseFloat(getComputedStyle(h).lineHeight)]);
    two.forEach(([c, on]) => c.classList.toggle("two", on));
  };
  fit();
  if (typeof ResizeObserver !== "function") return;
  let w = box.offsetWidth;
  rcObs = new ResizeObserver(() => { if (box.offsetWidth !== w) { w = box.offsetWidth; fit(); } });
  rcObs.observe(box);
  if (document.fonts && document.fonts.status !== "loaded") document.fonts.ready.then(() => { if (box.isConnected) fit(); });
}
async function viewReviews(soft) {
  const still = pageStill();
  let j = await api("/api/reviews?short=1");   // 0.9.9: the start of each text; the search asks the server for the rest
  if (!still() || notRead(j.reviews, j, soft)) return;
  let all = j.reviews, sites = j.sites || [];
  const kinds = [["all", "All"], ["movie", "Movies"], ["show", "Shows"], ["season", "Seasons"], ["episode", "Episodes"], ["anime", "Anime"]];
  const match = (r, k) => k === "all" || (k === "anime" ? r.anime : r.level === k);
  let people = !!j.people;   // sharedreviews.js: the admin's switch
  let q = "", inText = new Set(), selecting = false, sel = new Set(), vis = [];
  let onlyCov = false, onlyNotes = false;   // only the shared ones that still need the spoiler answer; only the titles with quick notes
  const allIn = () => vis.length > 0 && vis.every(r => sel.has(r.ref));
  const allLabel = () => allIn() ? "Deselect all" : "Select all " + vis.length;
  async function reload() {
    const n = await api("/api/reviews?short=1");
    if (!n.reviews) { if (still()) toast(n.msg || "The reviews could not be read again", true); return; }
    j = n;
    people = !!j.people; all = j.reviews || []; sites = j.sites || [];
    const have = new Set(all.map(r => r.ref));
    sel = new Set([...sel].filter(x => have.has(x)));
    render();
  }
  // what the page has is searched at once; the reviews that have the words further on in the text join when the server answers
  async function findText() {
    const asked = q; inText = new Set();
    if (!asked) return;
    const r = await api("/api/reviews?find=" + encodeURIComponent(asked)).catch(() => null);
    if (!r || !r.refs || asked !== q || !still() || !$("rq")) return;
    inText = new Set(r.refs); findDraw();
  }
  function findDraw() { const at = document.activeElement === $("rq"); render(); const n = $("rq"); if (at) { n.focus(); n.setSelectionRange(n.value.length, n.value.length); } }
  function render() {
    const kind = pref("rvKind", "all"), sort = pref("rvSort", "updated"), mode = pref("rvMode", "cards");
    const notPosted = pref("rvNotPosted", false), covered = all.filter(r => r.covered).length;
    const nNotes = all.filter(r => r.notes).length;   // whatever the marks on the covers (Settings) say
    if (!covered || !people) onlyCov = false;
    vis = all.filter(r => match(r, kind) && (!notPosted || !(r.posted || []).length) && (!onlyCov || r.covered) && (!onlyNotes || r.notes)
      && (!q || inText.has(r.ref) || (r.label + " " + (r.title || "") + " " + (r.body || "")).toLowerCase().includes(q.toLowerCase())));
    const key = sort === "name" ? r => (r.label || "").toLowerCase() : sort === "rating" ? r => (r.rating == null ? -1 : r.rating) : sort === "created" ? r => r.created || "" : r => r.updated || "";
    vis = vis.sort((a, b) => { const x = key(a), y = key(b); return sort === "name" ? (x < y ? -1 : x > y ? 1 : 0) : (x < y ? 1 : x > y ? -1 : 0); });
    nextList("reviews", vis);   // nexttitle.js: Next on the page of a title
    const rated = all.filter(r => r.rating != null), avg = rated.length ? (rated.reduce((s, r) => s + r.rating, 0) / rated.length).toFixed(1) : null;
    const asItem = r => ({ key: r.key, ref: r.ref, label: r.label, title: r.label, poster: r.poster, backdrop: r.backdrop, reviewed: false, my_rating: r.rating, level: r.level });
    const showMarks = pref("rvPostedMarks", false);
    const nNot = all.filter(r => !(r.posted || []).length).length;
    const eye = r => people && r.shared ? `<span class="sh-on" title="${esc(r.covered ? "Shared, but covered: say whether it contains spoilers" : "Shared with the people here")}">${ico("eye")}${r.covered ? " spoilers?" : ""}</span>` : "";
    const marks = (r, room = 200) => eye(r) + pmarks(r, room);
    // a card is a cinema ticket (0.9.9): the rating and the day are on its stub, the notes just before it. One line for the marks: what the eye and the tags leave free on the narrowest one
    const cardRoom = r => (lpOn() ? 178 : 190) - (eye(r) ? (r.covered ? 84 : 24) : 0) - ((r.tags || []).length ? 34 : 0);
    const listRoom = r => lpOn() ? 160 - (eye(r) ? (r.covered ? 84 : 24) : 0) - (qnShort(r) ? 48 : 0) : 200;
    const pmarks = (r, room) => selecting || showMarks ? (postedMarks(r.posted, sites, room) || (selecting ? '<span class="dim small">not posted</span>' : "")) : "";
    // in Select every view carries the review's ref and a tick; clicks pick instead of opening
    const pick = (html, cls, r) => !selecting ? html : html.replace(`class="${cls}"`, () => `class="${cls}${sel.has(r.ref) ? " sel" : ""}" data-ref="${esc(r.ref)}"`)
      .replace(">", '><span class="rcchk" aria-hidden="true">✓</span>');
    let body;
    if (!vis.length) body = all.length ? '<div class="empty">No review matches.</div>' : emptyGo("No reviews yet. Pick something you watched to start.", ["#/queue", "Open To review"]);
    else if (mode === "list") body = `<div class="panel blist">${vis.map(r => pick(listRow(asItem(r), (r.title || "(no title)") + " · " + fmtDate(r.created) + rvMany(r), { status: LEVEL[r.level] || "", noPill: true, score: r.rating, note: qnShort(r) })
      .replace('<span class="qnlm">', () => `<span class="qnlm" ${r.key ? `data-qnopen="${esc(r.key)}"` : ""} title="${esc(plural(r.notes, "quick note"))}">`)
      .replace("</small></div>", () => "</small>" + (marks(r) || qnPill(r) ? `<span class="rlm${marks(r) ? "" : " qnonly"}">${marks(r, listRoom(r))}${qnPill(r)}</span>` : "") + "</div>"), "row2", r)).join("")}</div>`;
    else if (mode === "banner") body = `<div class="banners">${vis.map(r => pick(bannerCard(asItem(r), (LEVEL[r.level] || "") + " · " + fmtDate(r.created) + (r.rating != null ? " · " + fmtN(r.rating) + "/10" : "") + rvMany(r), (r.title ? r.title + " · " : "") + (r.body || ""),
      `<a class="btn btn-p btn-s" href="${titleHref(r)}">Read</a>${marks(r)}${qnPill(r)}`), "bn", r)).join("")}</div>`;
    else body = `<div class="rcards">${vis.map(r => `<a class="rc${sel.has(r.ref) ? " sel" : ""}" data-ref="${esc(r.ref)}" href="${titleHref(r)}">${selecting ? `<span class="rcchk" aria-hidden="true">✓</span>` : ""}${poster(r.poster, r.label)}<div class="tx">
        <div class="rct"><span class="small muted rcl" title="${esc(r.label)}">${esc(r.label)} · ${esc(LEVEL[r.level] || "")}${esc(rvMany(r))}</span>${qnPill(r)}</div>
        <h4>${esc(r.title || "(no title)")}</h4><p>${esc(r.body || "")}</p>
        <div class="ft">${marks(r, cardRoom(r))}${(r.tags || []).length ? `<span class="pmore" title="${esc(r.tags.map(t => "#" + t).join(", "))}"># ${esc(r.tags.length)}</span>` : ""}</div></div>
        <div class="stub">${r.rating != null ? `<b class="score ${esc(mrc(r.rating))}">${esc(fmtN(r.rating))}</b>` : ""}<span class="when">${esc(fmtDate(r.created).replace(/-/g, "\u2011"))}</span></div></a>`).join("")}</div>`;
    const phone = lpOn(), chip = ([k, l]) => `<button type="button" class="chip ${esc(kind === k ? "on" : "")}" data-k="${esc(k)}">${esc(l)}<b>${esc(all.filter(r => match(r, k)).length)}</b></button>`;
    const kindsOn = kinds.filter(([k]) => !["season", "episode"].includes(k) || kind === k || all.some(r => match(r, k)));   // 0.9.6: seasons and episodes only when there are some
    // 0.9.9: the filters that are not a kind of title, together under Filters, as in the Library; the next ones go here too
    const more = [["np", "Not posted", nNot, notPosted, "Reviews not marked as posted on any site"], ["notes", "With notes", nNotes, onlyNotes, "Titles with quick notes"],
      ["cov", "Spoilers?", people ? covered : 0, onlyCov, "Shared reviews the others see covered, until you say whether they contain spoilers"]].filter(x => x[0] !== "cov" || x[2]);
    const lit = more.filter(x => x[3]), flip = k => { if (k === "np") setPref("rvNotPosted", !notPosted); else if (k === "notes") onlyNotes = !onlyNotes; else onlyCov = !onlyCov; render(); };
    const moreRow = more.map(([k, l, n, on, tip]) => `<button type="button" class="chip ${esc(on ? "on" : "")}" data-f="${esc(k)}" aria-pressed="${esc(String(!!on))}" title="${esc(tip)}">${esc(l)}<b>${esc(n)}</b></button>`).join("");
    const only = lpLine("Show only", `<div class="chips" id="rmore">${moreRow}</div>`);   // libphone.js
    const search = `<input type="search" id="rq" placeholder="Search reviews…" value="${esc(q)}">`, views = viewSwitch("rmode", mode, ["cards", "list", "banner"], {});
    const sortSel = `<select id="rs" aria-label="Sort by">${[["updated", "Last edited"], ["created", "Date written"], ["name", "Title"], ["rating", "My rating"]].map(([k, l]) => `<option value="${esc(k)}" ${esc(sort === k ? "selected" : "")}>${esc((phone ? "" : "Sort: ") + l)}</option>`).join("")}</select>`;
    const expSel = `<select id="rx" aria-label="Export"><option value="">${esc(phone ? "Choose a file…" : "Export…")}</option><option value="md">Markdown (zip, for Obsidian)</option><option value="csv">CSV</option><option value="json">JSON</option></select>`;
    const selBtn = `<button type="button" class="${esc(selecting ? "btn-p" : "")}" id="rsel" title="Pick reviews and change them together">${esc(selecting ? "Done" : phone ? "Select reviews" : "Select")}</button>`;
    // 0.9.5, the phone: the search, four groups, and the panel of libphone.js for the rest
    const top = ["all", "movie", "show", "anime"], tags = [[phone && !top.includes(kind) && (kinds.find(x => x[0] === kind) || [])[1], "kind"], ...lit.map(x => [x[1], x[0]])].filter(x => x[0]);
    const box = $("lpbox"), at = box ? box.scrollTop : 0;
    const sub = `<p class="sub">${esc(plural(all.length, "review"))}${avg ? " · average " + esc(avg) : ""}</p>`;
    const bar = !phone ? `<div class="lhead"><h1 class="h1">My reviews</h1><span class="sp"></span>${views}${selBtn}${selecting ? "" : expSel}</div>${sub}
        <div class="bar rvbar"><div class="chips" id="rk">${kindsOn.map(chip).join("")}</div><span class="sp"></span>${search}${sortSel}${ldFilters(tags.length, only)}</div>${ldTags(tags, "rtags")}`
      : `<h1 class="h1">My reviews</h1>${sub}<div class="lprow">${search}<button type="button" id="lpopen" aria-haspopup="dialog">${ico("filter")} Filters${tags.length ? `<em>${esc(tags.length)}</em>` : ""}</button>${selecting ? selBtn : ""}</div>
        <div class="lpst four" id="rktop">${kinds.filter(x => top.includes(x[0])).map(chip).join("")}</div>
        ${ldTags(tags, "rtags")}
        ${lpPanel(`${lpLine("Show", `<div class="chips" id="rk">${kindsOn.map(chip).join("")}</div>`)}${only}${lpLine("Sort by", sortSel)}${lpLine("View", views)}${selecting ? "" : lpLine("Export", expSel)}
          <div class="lpgo">${selecting ? "" : selBtn}<button type="button" class="btn-p" id="lpgo">Show ${esc(plural(vis.length, "review"))}</button></div>`)}`;
    page.innerHTML = `${bar}<div id="rbody" class="${selecting ? "selecting" : ""}">${body}</div>
      ${selecting ? `<div class="actbar"><b id="rselc">${esc(selText())}</b><button type="button" id="rall">${allLabel()}</button><span style="flex:1"></span>
        <button type="button" data-b="posted">Posted on ▾</button><button type="button" data-b="tags">Tags ▾</button>${people || all.some(r => r.shared) ? '<button type="button" data-b="who">Who reads ▾</button>' : ""}${people ? '<button type="button" data-b="spoil">Spoilers ▾</button>' : ""}<button type="button" data-b="export">Export</button><button type="button" class="btn-d btn-r" data-b="delete">Delete</button></div>` : ""}`;
    const pickKind = e => { const c = e.target.closest("[data-k]"); if (c) { setPref("rvKind", c.dataset.k); render(); } };
    $("rk").onclick = pickKind;
    lpPanelWire(); $("lpbox").scrollTop = at;
    if (phone) $("rktop").onclick = pickKind;
    if ($("rtags")) $("rtags").onclick = e => { const c = e.target.closest("[data-off]"); if (c) { if (c.dataset.off !== "kind") { flip(c.dataset.off); return; } setPref("rvKind", "all"); render(); } };
    $("lpreset").onclick = () => { onlyCov = onlyNotes = false; if (phone) setPref("rvKind", "all"); setPref("rvNotPosted", false); render(); };
    lpRedraw("rbody", render);
    rcFit();
    $("rmore").onclick = e => { const f = e.target.closest("[data-f]"); if (f) flip(f.dataset.f); };
    const rq = $("rq"); rq.oninput = debounce(() => { q = rq.value; findText(); findDraw(); }, 250);
    $("rs").onchange = e => { setPref("rvSort", e.target.value); render(); };
    if ($("rmode")) $("rmode").onclick = e => { const m = e.target.closest("[data-m]"); if (m) { setPref("rvMode", m.dataset.m); render(); } };
    if ($("rx")) $("rx").onchange = e => { if (e.target.value) { location.href = "/api/reviews/export?format=" + e.target.value; e.target.value = ""; } };
    $("rsel").onclick = () => { selecting = !selecting; LP.open = false; if (!selecting) sel.clear(); render(); };
    if (!selecting) return;
    $("rbody").onclick = e => {
      const c = e.target.closest("[data-ref]"); if (!c) return;
      e.preventDefault();
      const ref = c.dataset.ref;
      if (sel.has(ref)) sel.delete(ref); else sel.add(ref);
      c.classList.toggle("sel", sel.has(ref)); $("rselc").textContent = selText(); $("rall").textContent = allLabel();
    };
    // one button: Select all (what the filters show) until all of it is selected, then Deselect all (empties the selection)
    $("rall").onclick = () => { if (allIn()) sel.clear(); else vis.forEach(r => sel.add(r.ref)); render(); };
    page.querySelector(".actbar").onclick = e => {
      const b = e.target.closest("[data-b]"); if (!b) return;
      if (!sel.size) { toast("Select some reviews first", true); return; }
      ({ who: () => shBulkWho(sel.size, sendShare, unseen()), spoil: () => shBulkSpoilers(sel.size, sendShare, unseen()), posted: bulkPosted, tags: bulkTags, export: bulkExport, delete: bulkDelete })[b.dataset.b]();
    };
  }
  const unseen = () => { const v = new Set(vis.map(r => r.ref)); return [...sel].filter(k => !v.has(k)).length; };   // chosen, and hidden by the filters
  const selText = () => sel.size + " selected" + (unseen() ? " · " + unseen() + " hidden" : "");
  const chosen = () => all.filter(r => sel.has(r.ref));
  const seen = () => Object.fromEntries(chosen().map(r => [r.ref, r.updated || ""]));   // 0.9.8: one changed since is left as it is
  const late = r => r.stale ? " · " + plural(r.stale, "review") + " changed after this page was opened, left as they were" : "";
  async function send(action, add, remove) {
    const r = await api("/api/reviews/bulk", { refs: [...sel], action, add, remove, seen: seen() });
    if (!r.ok) { toast(r.msg || "Could not change them", true); return false; }
    closeModal();
    const why = action === "posted" ? " where a site does not fit the title (left out there)" : " would go over 20 tags (left as they were)";
    toast((action === "delete" ? plural(r.changed, "review") + " deleted" : plural(r.changed, "review") + " changed") + (r.skipped ? " · " + plural(r.skipped, "review") + why : "") + late(r), !!r.stale || !!r.skipped && action === "tags");
    if (action === "delete") refreshQueueCount();   // app.js
    await reload();
    return true;
  }
  async function sendShare(action, args) {
    const r = await api("/api/reviews/bulk", { refs: [...sel], action, ...args, seen: seen() });
    if (!r.ok) { toast(r.msg || "Could not change them", true); return; }
    closeModal();
    toast(plural(r.changed, "review") + (action === "spoilers" ? " marked" : args.shared ? " shared" : " private") + (r.skipped ? " · " + r.skipped + " without words left out" : "") + late(r), !!r.stale);
    await reload();
  }
  function bulkPosted() {
    const rs = chosen();
    const row = s => { const n = rs.filter(r => (r.posted || []).includes(s.id)).length;
      return `<div class="bkrow"><span class="pm" style="--c:${esc(siteColor(s.color))}">${esc(siteShort(s))}</span><span class="nm">${esc(s.name)}<span class="small dim"> · on ${n} of ${rs.length}</span></span>
        <span class="seg" data-site="${esc(s.id)}"><span class="on" data-v="">Leave</span><span data-v="add">Add</span><span data-v="remove">Remove</span></span></div>`; };
    modal(`<h3>Posted on · ${esc(plural(rs.length, "review"))}</h3><p class="small muted">Add marks only where the site fits the title (for example, no Letterboxd on a series). The reviews' text and dates stay as they are.</p>
      <div class="bklist" id="bkp">${sites.map(row).join("") || '<div class="small muted">No review sites: add them in Settings › Reviews › Review buttons.</div>'}</div>
      <div class="row" style="margin-top:14px"><button class="btn-g" id="bkx">Cancel</button><span class="sp"></span><button class="btn-p" id="bkok">Apply</button></div>`);
    $("bkp").onclick = e => { const o = e.target.closest("[data-v]"); if (!o) return; o.parentElement.querySelectorAll("[data-v]").forEach(x => x.classList.toggle("on", x === o)); };
    $("bkx").onclick = closeModal;
    $("bkok").onclick = () => {
      const add = [], remove = [];
      document.querySelectorAll("#bkp .seg").forEach(s => { const v = s.querySelector(".on").dataset.v; if (v === "add") add.push(s.dataset.site); if (v === "remove") remove.push(s.dataset.site); });
      if (!add.length && !remove.length) { closeModal(); return; }
      send("posted", add, remove);
    };
  }
  function bulkTags() {
    const rs = chosen(), count = new Map();
    rs.forEach(r => (r.tags || []).forEach(t => count.set(t, (count.get(t) || 0) + 1)));
    const have = [...count.keys()].sort((a, b) => a.toLowerCase() < b.toLowerCase() ? -1 : 1);
    modal(`<h3>Tags · ${esc(plural(rs.length, "review"))}</h3>
      <label class="fl" style="margin-top:0">Add tags <span class="muted" style="text-transform:none;letter-spacing:0;font-weight:400">· separated by commas</span></label><input type="text" id="bkadd" maxlength="300" placeholder="rewatch, favourite">
      ${have.length ? `<label class="fl">Remove</label><div class="bklist" id="bkrm">${have.map(t => `<label class="chk"><input type="checkbox" value="${esc(t)}"> #${esc(t)} <span class="small dim">· on ${count.get(t)} of ${rs.length}</span></label>`).join("")}</div>` : ""}
      <div class="row" style="margin-top:14px"><button class="btn-g" id="bkx">Cancel</button><span class="sp"></span><button class="btn-p" id="bkok">Apply</button></div>`);
    $("bkx").onclick = closeModal;
    $("bkok").onclick = () => {
      const add = $("bkadd").value.split(",").map(t => t.trim()).filter(Boolean);
      const remove = [...document.querySelectorAll("#bkrm input:checked")].map(x => x.value);
      if (!add.length && !remove.length) { closeModal(); return; }
      send("tags", add, remove);
    };
  }
  function bulkExport() {
    modal(`<h3>Export · ${esc(plural(sel.size, "review"))}</h3><div class="bklist" id="bkx2">
      <button data-f="md">Markdown (zip, for Obsidian)</button><button data-f="csv">CSV</button><button data-f="json">JSON</button></div>
      <div class="row" style="margin-top:14px"><span class="sp"></span><button class="btn-g" id="bkx">Cancel</button></div>`);
    $("bkx").onclick = closeModal;
    $("bkx2").onclick = async e => {
      const b = e.target.closest("[data-f]"); if (!b) return;
      const r = await fetch("/api/reviews/export", { method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": CSRF }, body: JSON.stringify({ refs: [...sel], format: b.dataset.f }) });
      if (!r.ok) { toast("Could not export them", true); return; }
      const name = ((r.headers.get("Content-Disposition") || "").match(/filename=([\w.-]+)/) || [])[1] || "reviews";
      const url = URL.createObjectURL(await r.blob()), a = document.createElement("a");
      a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
      closeModal();
    };
  }
  function bulkDelete() {
    // 0.6.9: a real warning, not a browser confirm: what goes, whether it is everything, and the number typed back for 5 or more, or for all of them
    const rs = chosen(), n = rs.length, every = n === all.length, typed = n >= 5 || (every && n > 1);
    const names = rs.slice(0, 5).map(r => `<li>${esc(r.label)}${r.title ? ` <span class="dim">· ${esc(r.title)}</span>` : ""}</li>`).join("");
    modal(`<h3 class="bad">Delete ${esc(plural(n, "review"))}?</h3>
      ${every ? `<p class="dwarn"><b>This is every review you have.</b> Check that you did not press Select all by mistake.</p>` : ""}
      <ul class="dlist">${names}${n > 5 ? `<li class="dim">and ${(n - 5).toLocaleString()} more</li>` : ""}</ul>
      <p class="small muted">The text, rating, tags and Posted on marks go away. It cannot be undone, except by restoring a backup.</p>
      ${typed ? `<label class="fl">Type <b>${n}</b> to confirm</label><input type="text" id="bkn" inputmode="numeric" autocomplete="off" placeholder="${n}">` : ""}
      <div class="row" style="margin-top:14px"><button class="btn-g" id="bkx">Cancel</button><span class="sp"></span><button class="btn-p btn-del" id="bkok" ${typed ? "disabled" : ""}>Delete ${esc(plural(n, "review"))}</button></div>`);
    $("bkx").onclick = closeModal;
    if (typed) { $("bkn").oninput = () => { $("bkok").disabled = $("bkn").value.trim() !== String(n); }; $("bkn").focus(); } else $("bkx").focus();
    $("bkok").onclick = () => { $("bkok").disabled = true; send("delete", [], []).then(ok => { if (ok) sel.clear(); else $("bkok").disabled = false; }); };
  }
  render();
}
