/* ======================================================================
   DISCOVER ROWS (0.8.17).
   C2: the Collections / Franchises rows (piles that open the collection page) and the People row (TMDB's people of
   the week, opening their page). C1, admins: "✎ Edit rows" on the Discover bar unlocks the page: the rows become a
   short list to drag (⠿), hide for everyone (eye), rename or remove (the admin's own rows), plus "+ New row" from a
   saved filter of the full lists and "Back to the default". Done saves and locks the page again, so nothing can be
   dragged by mistake. Saved by POST /api/discover/rows (admins); every user then sees the same rows.
   Uses app.js / discover.js / libsettings.js helpers at call time (api, esc, poster, rowHTML, dragOrder, toast, ask).
   ====================================================================== */
let dscEditing = false, dscDraft = null;
function dscPileCard(c) {
  const ps = c.posters || [], n = Math.min(c.total == null || c.total >= 3 ? 3 : 2, ps.length) || 1;
  const slots = n === 3 ? ["b2", "b1", "f"] : n === 2 ? ["b1", "f"] : ["f"];
  const pics = n === 3 ? [ps[2], ps[1], ps[0]] : n === 2 ? [ps[1], ps[0]] : [ps[0] || ""];
  const sub = c.total == null ? "Collection on TMDB" : c.owned + " of " + c.total + " in library" + (c.next ? " · next: " + c.next.title : "");
  return `<a class="coll dscpile n${n}" href="#/collection/${esc(c.id)}"><div class="stack3">${slots.map((s, k) => `<div class="pl ${esc(s)}">${poster(pics[k], c.name)}</div>`).join("")}</div>
    <b>${esc(c.name)}</b><small>${esc(sub)}</small></a>`;
}
function dscPersonCard(p) {
  return `<a class="person" href="#/person/${esc(encodeURIComponent(p.name))}" title="${esc("Open " + p.name + "'s page")}">${p.photo
    ? `<div class="pic hasimg"><span>${esc(p.name.slice(0, 1))}</span><img loading="lazy" src="${esc(p.photo)}" alt=""></div>`
    : `<div class="pic" style="${grad(p.name)}">${esc(p.name.slice(0, 1))}</div>`}<b>${esc(p.name)}</b><small>${esc(p.role || "")}</small></a>`;
}
function dscPiles(r) { return rowHTML(r.items.map(dscPileCard).join(""), "dsc dscpiles"); }
function dscPeople(r) { return rowHTML(r.items.map(dscPersonCard).join(""), "cw dscppl"); }
/* the badge on the bar (admins): unlocks / locks the page */
function dscEditBadge() {
  return isAdmin() ? `<button type="button" class="btn-g btn-s dscedit ${esc(dscEditing ? "on" : "")}" id="dscedit" title="${esc(dscEditing ? "Save the rows and lock the page" : "Order, hide and add rows, for everyone")}">${dscEditing ? "✓ Done" : ico("pen") + " Edit rows"}</button>` : "";
}
/* the page while editing: one line per row */
function dscEditHTML(j) {
  dscDraft = { kind: j.kind, custom: (j.rows_custom || []).map(r => Object.assign({}, r)), hiddenAll: new Set(j.rows_hidden || []) };
  const line = r => {
    const mine = r.custom, kindNote = { posters: "", tiles: "cards", piles: "collections", people: "people" }[r.type] || "";
    return `<div class="dsceline ${esc(r.hidden ? "off" : "")}" data-rid="${esc(r.id)}"><span class="grip" tabindex="0" role="button" aria-label="${esc("Move " + r.title + ": drag, or use the arrow keys")}">⠿</span>
      ${mine ? `<input type="text" class="dscename" value="${esc(r.title)}" maxlength="60" aria-label="Row name">` : `<b>${esc(r.title)}</b>`}
      <span class="small muted">${esc(mine ? "your row" : kindNote || "built in")}${r.hidden ? " · hidden" : ""}</span><span class="sp"></span>
      ${mine ? `<button type="button" class="btn-g btn-s btn-d" data-edel="${esc(r.id)}" title="Remove this row">Remove</button>` : ""}
      <button type="button" class="btn-g btn-s" data-eye="${esc(r.id)}" aria-pressed="${esc(r.hidden ? "true" : "false")}">${r.hidden ? "Show" : "Hide"}</button></div>`;
  };
  return `<div class="dscebar"><b>Edit rows</b><span class="small muted">Drag ⠿ to order, Hide takes a row away for everyone. ${esc(j.kind === "all" ? "This is the order of All; Movies, Shows and Anime have their own." : "")}</span><span class="sp"></span>
      <button type="button" class="btn-g btn-s" id="dscenew">+ New row</button><button type="button" class="btn-g btn-s" id="dsceres">Back to the default</button></div>
    <div id="dscenewbox"></div><div class="dscelist" id="dscelist">${(j.rows || []).map(line).join("")}</div>`;
}
async function dscEditSave(reset) {
  const list = $("dscelist"), d = dscDraft; if (!d) return true;
  if (!reset && !list) return false;   // the page was left: no rows to read the order from
  if (reset) {
    if (!await ask("Back to the default rows? Every section gets its rows back in their first order; your own rows stay.", "Back to the default")) return false;
    const r = await api("/api/discover/rows", { reset: true, keep_custom: true, custom: d.custom });
    toast(r.ok ? "Rows back to the default" : r.msg || "Not saved", !r.ok); return !!r.ok;
  }
  const lines = list ? [...list.querySelectorAll("[data-rid]")] : [];
  const here = new Set(lines.map(l => l.dataset.rid));
  const hidden = [...d.hiddenAll].filter(id => !here.has(id)).concat(lines.filter(l => l.classList.contains("off")).map(l => l.dataset.rid));
  lines.forEach(l => { const inp = l.querySelector(".dscename"), c = d.custom.find(x => x.id === l.dataset.rid); if (inp && c) c.title = inp.value; });
  const r = await api("/api/discover/rows", { kind: d.kind, order: lines.map(l => l.dataset.rid), hidden, custom: d.custom });
  toast(r.ok ? "Rows saved for everyone" : r.msg || "Not saved", !r.ok);
  return !!r.ok;
}
function dscEditWire(kind, again) {
  const b = $("dscedit"); if (!b) return;
  b.onclick = async () => {
    if (dscEditing && !await dscEditSave(false)) return;
    dscEditing = !dscEditing; dscLast = null; again();
  };
  if (!dscEditing) return;
  const list = $("dscelist");
  dragOrder(list, "[data-rid]");   // libsettings.js: ⠿ handle, mouse or arrow keys
  list.onclick = e => {
    const eye = e.target.closest("[data-eye]");
    if (eye) { const l = eye.closest("[data-rid]"), off = l.classList.toggle("off"); eye.textContent = off ? "Show" : "Hide"; eye.setAttribute("aria-pressed", off ? "true" : "false"); return; }
    const del = e.target.closest("[data-edel]");
    if (del) { dscDraft.custom = dscDraft.custom.filter(c => c.id !== del.dataset.edel); del.closest("[data-rid]").remove(); }
  };
  $("dsceres").onclick = async () => { if (await dscEditSave(true)) { dscEditing = false; dscLast = null; again(); } };
  $("dscenew").onclick = async () => {
    const box = $("dscenewbox"), s = await api("/api/discover/sets").catch(() => null);
    if (!box || !box.isConnected) return;
    const sets = (s && s.sets || []).filter(x => kind === "all" || x.kind === kind);
    // 0.8.17: a filter can be built right here, in a window, without opening a full list first
    box.innerHTML = `<div class="dscenew"><button type="button" class="btn-p btn-s" id="dscebuild">Build a filter…</button>${sets.length
      ? `<span class="small muted">or from one of your saved filters:</span>${sets.map((x, n) => `<button type="button" class="chip" data-set="${esc(String(n))}">${esc(x.name)} <span class="dim">${esc(x.kind)}</span></button>`).join("")}`
      : '<span class="small muted">No saved filters yet.</span>'}</div>`;
    $("dscebuild").onclick = () => dscFilterModal(kind, async row => { dscDraft.custom.push(row); if (await dscEditSave(false)) { dscLast = null; again(); } });
    box.onclick = async e => {
      const c = e.target.closest("[data-set]"); if (!c) return;
      const x = sets[Number(c.dataset.set)];
      dscDraft.custom.push({ id: "", title: x.name, kind: x.kind, q: x.q });
      if (await dscEditSave(false)) { dscLast = null; again(); }
    };
  };
}
/* the filter window of a new row: name, section, up to three genres, years, lowest rating, order. Done gives the row
   ({title, kind, q}) to `done`; "Keep it in my saved filters" also saves it for the full lists. */
const DSC_FSORT = [["popularity", "Most popular"], ["rating", "Best rated"], ["date", "Newest"], ["title", "Title"]];
async function dscFilterModal(kind, done) {
  let k = kind === "all" ? "movie" : kind, genres = [];
  const pick = new Set();
  let asked = 0;
  const load = async () => {
    const n = ++asked, here = winStill();
    $("dfg").innerHTML = '<span class="small muted">Loading the genres…</span>';
    const r = await api("/api/discover/list?kind=" + encodeURIComponent(k)).catch(() => null);
    if (n !== asked || !here()) return;   // another section was picked, or the window closed
    genres = (r && r.genres) || [];
    pick.clear(); drawG();
  };
  const drawG = () => { $("dfg").innerHTML = genres.length ? genres.map(g => `<button type="button" class="chip ${esc(pick.has(String(g.id)) ? "on" : "")}" data-g="${esc(String(g.id))}">${esc(g.name)}</button>`).join("")
    : '<span class="small muted">No genres to choose (TMDB is not set up).</span>'; };
  const y = new Date().getFullYear();
  modal(`<h3>New row</h3><p class="note">Pick what the row shows; everyone sees it on Discover.</p>
    ${srow("Name", "Shown as the row's title.", '<input type="text" id="dfn" maxlength="60" placeholder="e.g. Korean thrillers">')}
    ${srow("Section", "", `<div class="seg" id="dfk">${[["movie", "Movies"], ["show", "Shows"], ["anime", "Anime"]].map(([v, l]) => `<span data-k="${esc(v)}" class="${esc(v === k ? "on" : "")}">${esc(l)}</span>`).join("")}</div>`)}
    <div class="srw"><div class="srl"><b>Genres</b><small>Up to three.</small></div><div class="src"><div class="chips dfg" id="dfg"></div></div></div>
    ${srow("Years", "Leave empty for any.", `<input type="number" id="dfy1" min="1900" max="${esc(String(y + 3))}" placeholder="from" style="width:90px"> – <input type="number" id="dfy2" min="1900" max="${esc(String(y + 3))}" placeholder="to" style="width:90px">`)}
    ${srow("Lowest rating", "", `<select id="dfr"><option value="">Any</option>${[5, 6, 7, 8].map(n => `<option value="${esc(String(n))}">${esc(n + "+")}</option>`).join("")}</select>`)}
    ${srow("Order", "", `<select id="dfs">${DSC_FSORT.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join("")}</select>`)}
    ${srow("Keep it in my saved filters", "To open it as a full list too.", setTog("dfkeep", true))}
    <div class="msg" id="dfmsg"></div><div class="row" style="margin-top:14px"><span class="sp"></span><button type="button" class="btn-g" id="dfno">Cancel</button><button type="button" class="btn-p" id="dfok">Add the row</button></div>`);
  $("dfk").onclick = e => { const c = e.target.closest("[data-k]"); if (!c || c.dataset.k === k) return; k = c.dataset.k;
    $("dfk").querySelectorAll("[data-k]").forEach(x => x.classList.toggle("on", x === c)); load(); };
  $("dfg").onclick = e => { const c = e.target.closest("[data-g]"); if (!c) return;
    if (pick.has(c.dataset.g)) pick.delete(c.dataset.g); else if (pick.size < 3) pick.add(c.dataset.g); drawG(); };
  $("dfno").onclick = closeModal;
  $("dfok").onclick = async () => {
    const name = $("dfn").value.trim();
    if (!name) { $("dfmsg").textContent = "Give the row a name"; return; }
    const q = new URLSearchParams({ src: "discover", sort: $("dfs").value });
    if (pick.size) q.set("genre", [...pick].join(","));
    if ($("dfy1").value) q.set("year_from", $("dfy1").value);
    if ($("dfy2").value) q.set("year_to", $("dfy2").value);
    if ($("dfr").value) q.set("rating", $("dfr").value);
    if ($("dfkeep").checked) {
      const filters = Object.fromEntries(q.entries());
      const here = winStill();
      $("dfok").disabled = true;
      const r = await api("/api/discover/sets", { name, kind: k, filters });
      if (!here()) return;
      $("dfok").disabled = false;
      if (!r.ok) { $("dfmsg").textContent = r.msg || "Not saved"; return; }
    }
    closeModal();
    done({ id: "", title: name, kind: k, q: q.toString() });
  };
  load();
}
/* See all › of Collections, Franchises and People (#/discover/more/<what>): every one, a search (TMDB for people and
   collections), More for the next page */
const DSC_MORE = { collections: ["Collections", "Search a collection on TMDB…", "All the collections of your library, the ones still missing a part first."],
  franchises: ["Franchises", "Search your franchises…", "The anime franchises of your library, the ones still missing an entry first."],
  people: ["People", "Search a person on TMDB…", "The people of the week on TMDB."] };
let dscMoreSeq = 0;
async function viewDscMore(what) {
  if (!DSC_MORE[what]) what = "people";
  const [title, ph, sub] = DSC_MORE[what], seq = ++dscMoreSeq;
  page.innerHTML = `<div class="crumb"><a class="gbk" href="#/discover">← Go back to Discover</a></div><h1 class="h1">${esc(title)}</h1><p class="sub" id="dmsub">${esc(sub)}</p>
    <div class="bar"><input type="search" id="dmq" placeholder="${esc(ph)}" style="max-width:360px"></div><div id="dmbox" class="dmgrid ${esc(what === "people" ? "dmppl" : "dmpiles")}"></div>
    <div style="text-align:center;margin-top:16px"><button id="dmmore" hidden>More</button></div>`;
  let q = "", pg = 1;
  const card = what === "people" ? dscPersonCard : dscPileCard;
  let asked = 0;
  const load = async add => {
    const n = ++asked;
    $("dmmore").disabled = true;   // one page at a time
    const r = await api("/api/discover/more?what=" + encodeURIComponent(what) + "&page=" + pg + (q ? "&q=" + encodeURIComponent(q) : "")).catch(() => null);
    if (n !== asked || seq !== dscMoreSeq || !$("dmbox")) return;   // a newer search, or another page
    $("dmmore").disabled = false;
    if (add && (!r || !r.ok)) { pg--; toast((r && r.msg) || "Could not be read. Try again in a moment.", true); return; }   // what is there stays
    if (!r || !r.ok) { $("dmbox").innerHTML = `<div class="empty">${esc((r && r.msg) || "Could not be read. Try again in a moment.")}</div>`; return; }
    const html = (r.items || []).map(card).join("");
    if (add) $("dmbox").insertAdjacentHTML("beforeend", html);
    else $("dmbox").innerHTML = html || (r.tmdb === false ? needBox(title, "tmdb", "") : `<div class="empty">${esc(q ? "Nothing found." : "Nothing here yet.")}</div>`);
    $("dmmore").hidden = pg >= (r.pages || 1);
  };
  $("dmq").oninput = debounce(e => { q = e.target.value.trim(); pg = 1; load(false); }, 400);
  $("dmmore").onclick = () => { pg++; load(true); };
  await load(false);
}
