/* ======================================================================
   TOOLS › LIBRARY SYNC, RATINGS (0.8.18: Ratings sync became Library sync; its Reviews tab is libimport.js) (moved out of app.js in 0.6.9; 0.8.14: for every user, each with their own file,
   on the accounts they linked). Plex and Silo get the number, Jellyfin and Emby Like / Dislike (Settings › Reviews).
   Uses app.js helpers at call time (api, esc, toast, pref, setPref, go, page, debounce...), so it loads before app.js.
   ====================================================================== */
async function viewTools(tab, host) {   // 0.8.15: drawn in the Media hub (host), its tabs are the hub's
  tab = tab === "unrated" || tab === "reviews" ? tab : "compare";   // 0.8.14: the Silo ratings tab went (Silo is one of the servers here)
  host = host || page;
  // 0.8.18: Ratings sync became Library sync, with Ratings (as before) and Reviews (libimport.js)
  const rv = tab === "reviews";
  const sub = rv ? "Brings your ratings and reviews into Reviewarr from IMDb, Letterboxd, Trakt or any CSV. Nothing goes to the servers."
    : "Copies your ratings from IMDb, Letterboxd or Trakt to your own accounts on the media servers. Your reviews are not touched.";
  const ratingsTabs = rv ? "" : `<div class="chips" style="margin:0 0 12px"><span class="chip ${esc(tab === "compare" ? "on" : "")}" data-h="discover/requests/sync">Compare with a ratings file</span><span class="chip ${esc(tab === "unrated" ? "on" : "")}" data-h="discover/requests/sync-unrated">Watched, not rated</span></div>`;
  host.innerHTML = `<h3 style="margin-top:0">Library sync</h3>
    <p class="sub">${esc(sub)} <a class="score" href="#/help/${esc(rv ? "import" : "sync")}">How it works →</a></p>
    <div class="tabsline"><span class="${esc(rv ? "" : "on")}" data-h="discover/requests/sync">Ratings</span><span class="${esc(rv ? "on" : "")}" data-h="discover/requests/sync-reviews">Reviews</span></div>
    ${ratingsTabs}<div id="tdest"></div><div id="tbox"></div>`;
  host.onclick = e => { const s = e.target.closest("[data-h]"); if (s && host.contains(s) && (s.closest(".tabsline") || s.closest(".chips"))) go(s.dataset.h); };
  if (rv) await importReviews($("tbox"));
  else if (tab === "compare") await toolCompare(); else await toolUnrated();
}

/* the accounts the ratings go to: one chip each, a click leaves it out of the runs (kept in this browser) */
const syncOff = () => pref("syncOff", []);
const syncKeep = servers => servers.map(s => s.server).filter(s => !syncOff().includes(s));
function syncDest(servers, redraw) {
  const box = $("tdest"); if (!box) return;
  if (!servers.length) {
    box.innerHTML = `<div class="empty" style="margin-bottom:14px">${esc("Your ratings go to your own accounts on the media servers. Link one in Settings › My servers first (Plex, Jellyfin, Emby or Silo). You can load the file now: the comparison is ready when you link.")} <a class="score" href="#/settings/media">${esc("My servers →")}</a></div>`;
    return;
  }
  box.innerHTML = `<div class="sdest"><span class="small muted">${esc("Send to your accounts:")}</span>${servers.map(s => `<span class="chip ${esc(syncOff().includes(s.server) ? "" : "on")}" data-srv="${esc(s.server)}" title="${esc("A click leaves it out of this tool, or brings it back")}">${esc(s.name)} <small class="dim">${esc(s.detail)}</small></span>`).join("")}</div>`;
  box.onclick = e => {
    const c = e.target.closest("[data-srv]"); if (!c) return;
    const k = c.dataset.srv, off = syncOff();
    setPref("syncOff", off.includes(k) ? off.filter(x => x !== k) : [...off, k]);
    redraw();
  };
}
const syncNow = e => e.unknown ? "?" : e.now == null ? (e.server === "jellyfin" || e.server === "emby" ? "no thumb" : "—")
  : e.server === "jellyfin" || e.server === "emby" ? (Number(e.now) === 1 ? "Like" : "Dislike") : fmtN(e.now);
const syncWant = e => e.server === "jellyfin" || e.server === "emby" ? (e.want === 1 ? "Like" : e.want === 0 ? "Dislike" : "no thumb") : fmtN(e.want);

/* 0.6.9 restyle: three steps (file › review › done), one sentence that sums up the file, three groups instead of five
   (to update = different + no rating there; already the same; not on the servers), and actions on each row */
const SYNC_GROUPS = { update: ["diff", "new"], same: ["same"], missing: ["missing", "nowhere"], skipped: ["skipped"] };
let syncTab = "update";
async function toolCompare() {
  const meta = await api("/api/tools/csv");
  if (meta.ok === false) return boxFailed($("tbox"), meta.msg, toolCompare);   // pagestate.js: never "Everything is in order"
  const servers = meta.servers || [], keep = syncKeep(servers);
  syncDest(servers, toolCompare);
  const j = await api("/api/tools/sync?servers=" + encodeURIComponent(keep.join(",")));
  if (j.away) return boxFailed($("tbox"), j.msg, toolCompare);
  const rows = j.rows || [];
  const box = $("tbox"), src = j.source || meta.source || "CSV";
  if (!box) return;
  const names = servers.filter(s => keep.includes(s.server)).map(s => s.name);
  const where = names.length ? joinNames(names) : "the servers";
  const onlyWatched = () => pref("onlyW", true);
  const inTab = (r, t) => SYNC_GROUPS[t].includes(r.status);
  function vis() { const q = ($("sq") ? $("sq").value : "").toLowerCase(); return rows.filter(r => inTab(r, syncTab) && (!q || (r.title + " " + r.imdb_title + " " + r.imdb + " " + r.year).toLowerCase().includes(q))); }
  async function upload(f) {
    const fd = new FormData(); fd.append("file", f);
    const r = await api("/api/tools/upload", fd);
    toast(r.ok ? (r.source || "CSV") + " export loaded: " + r.rows + " ratings" : (r.msg || "Upload failed"), !r.ok);
    if (r.ok) { syncTab = "update"; toolCompare(); }
  }
  const watchedOk = r => !onlyWatched() || r.watched;
  function doneMsg(r) {
    const parts = Object.entries(r.done || {}).map(([k, v]) => k + " " + v);
    return "Copied " + plural(r.total || 0, "rating") + (parts.length ? ": " + parts.join(" · ") : "")
      + (r.likes || r.dislikes ? " (" + [r.likes ? r.likes + " Like" : "", r.dislikes ? r.dislikes + " Dislike" : ""].filter(Boolean).join(", ") + ")" : "")
      + (r.blocked ? " · " + r.blocked + " left out (not watched)" : "") + (r.errors && r.errors.length ? " · " + r.errors.slice(0, 3).join(" · ") : "");
  }
  async function act(kind, ids, quiet) {
    const r = await api("/api/tools/" + kind, { ids, only_watched: onlyWatched(), servers: keep });
    if (kind === "apply" && (!r.ok || !quiet || r.blocked || (r.errors && r.errors.length))) toast(r.ok ? doneMsg(r) : (r.msg || "Nothing was copied"), !r.ok || !!(r.errors && r.errors.length));
    return r;
  }
  function render() {
    const n = k => rows.filter(r => inTab(r, k)).length;
    const counts = {}; rows.forEach(r => { counts[r.status] = (counts[r.status] || 0) + 1; });
    const toDo = n("update"), q = $("sq") ? $("sq").value : "", v = vis();
    const hasFile = !!meta.name, step = !hasFile ? 1 : toDo ? 2 : 3;
    const stp = (i, t) => `<span class="sst ${esc(step > i ? "done" : step === i ? "on" : "")}"><b>${esc(step > i ? "✓" : String(i))}</b>${esc(t)}</span>`;
    const how = "IMDb › Your ratings › ⋯ › Export · Letterboxd › Settings › Data › Export (the .zip or its ratings.csv) · Trakt: a ratings CSV with IMDb ids";
    const sum = j.need === "scan" ? "Scan the library first: the file is compared with what is on the servers."
      : !toDo ? "Everything is in order: " + plural(n("same"), "rating") + " already match on " + where + (n("missing") ? ", " + n("missing").toLocaleString() + " are not on the servers" : "") + "."
      : plural(toDo, "rating") + " can go to " + where + ": " + (counts.diff || 0).toLocaleString() + " different, " + (counts.new || 0).toLocaleString() + " with no rating there. "
        + n("same").toLocaleString() + " already match, " + n("missing").toLocaleString() + " are not on the servers.";
    const grp = (k, t, d) => `<div class="sgrp ${esc(syncTab === k ? "on" : "")}" data-k="${esc(k)}" role="button" tabindex="0"><b>${esc(t + " · " + n(k).toLocaleString())}</b><span class="small muted">${esc(d)}</span></div>`;
    const row = r => {
      const now = r.servers.length ? r.servers.map(e => e.name + " " + syncNow(e)).join(" · ") : (r.status === "missing" ? "not in the library" : "not on the servers you linked");
      // 0.8.17: each value in a box of the same width, so a "—" lines up with the numbers above and below
      const nowHTML = r.servers.length ? r.servers.map(e => `${esc(e.name)} <span class="nv">${esc(syncNow(e))}</span>`).join(" · ") : esc(now);
      const want = r.servers.length ? r.servers.filter(e => !e.same).map(e => e.name + " " + syncWant(e)).join(" · ") : "";
      // 0.8.16: every row has the same slots, so the columns line up even when a button is missing
      const btns = syncTab === "update" ? `<span class="s1">${watchedOk(r) ? `<button class="btn-s btn-p" data-one="apply" data-id="${esc(r.id)}" title="${esc("Sets " + want)}">Copy</button>` : `<span class="small dim" title="${esc("Only titles you watched are changed (the switch below)")}">not watched</span>`}</span>`
          + `<span class="s2"><button class="btn-s btn-g" data-one="skip" data-id="${esc(r.id)}" title="${esc("Leave the ratings on the servers as they are")}">Keep as is</button></span>`
        : `<span class="s1"></span><span class="s2">${syncTab === "skipped" ? `<button class="btn-s btn-g" data-one="unskip" data-id="${esc(r.id)}">Stop ignoring</button>` : ""}</span>`;
      const use = r.key ? `<button class="btn-s btn-g" data-use="${esc(r.id)}" title="${esc("Puts " + r.imdb_rating + " on your review in Reviewarr (or on your draft)")}">On my review</button>` : "";
      const name = r.key ? `<a href="#/title/${esc(encodeURIComponent(r.key))}"><b>${esc(r.title)}</b></a>` : `<b>${esc(r.imdb_title)}</b>`;
      const imdb = r.imdb ? ` · <a class="dim" href="https://www.imdb.com/title/${esc(r.imdb)}/" target="_blank" rel="noopener noreferrer">${esc(r.imdb)}</a>` : r.year ? esc(" · " + r.year) : "";
      return `<div class="srow"><div class="t">${name} <span class="small dim">${esc(r.type || "")}${imdb}</span></div>
        <span class="now muted small" title="${esc(now)}">${nowHTML}</span><span class="arrow">→</span><b class="score">${esc(src + " " + fmtN(r.imdb_rating))}</b>${btns}<span class="s3">${use}</span></div>`;
    };
    const file = hasFile ? `<div class="panel sfile" id="drop"><div style="flex:1;min-width:0"><b>${esc((meta.source || "CSV") + " file · " + meta.rows.toLocaleString() + " ratings" + (meta.at ? " · " + ago(meta.at) : ""))}</b>
          <div class="small muted" style="margin-top:4px">${esc(sum)}</div><div class="small dim" style="margin-top:2px">${esc("Your own file: only you see it.")}</div></div><button class="btn-g btn-s" id="up" title="Or drop a new CSV here">Replace file</button><button class="btn-g btn-s" id="rmf">Remove</button><input type="file" id="upf" accept=".csv,.zip" hidden></div>`
      : `<div class="panel sfile big" id="drop"><div><b>Drop the CSV of your ratings here</b> or <a class="score" id="up">choose the file</a><div class="small muted" style="margin-top:6px">${esc(how)}</div>
          <div class="small dim" style="margin-top:6px">${esc("Only you see it. Nothing changes on the servers until you press Copy.")}</div></div><input type="file" id="upf" accept=".csv,.zip" hidden></div>`;
    const empty = syncTab === "update" ? "Nothing to update: the servers already have these ratings." : "Nothing here.";
    const list = v.slice(0, 1000).map(row).join("") + (v.length > 1000 ? '<div class="small muted" style="padding:8px">Showing the first 1000: use the filter.</div>' : "")
      + (v.length ? "" : `<div class="empty" style="border:0">${esc(empty)}</div>`);
    const back = counts.skipped ? `<a class="score small" id="sskip">${esc(syncTab === "skipped" ? "← Back" : "Ignored · " + counts.skipped)}</a>` : "";
    const bar = syncTab === "update" && v.length && servers.length ? `<div class="actbar"><label class="chk"><input type="checkbox" id="ow" ${esc(onlyWatched() ? "checked" : "")}> Only titles you watched</label><span style="flex:1"></span>
        <button class="btn-g" data-all="skip">${esc("Keep all " + v.length + " as they are")}</button><button class="btn-p" data-all="apply">${esc("Copy " + plural(v.filter(watchedOk).length, "rating"))}</button></div>` : "";
    const groups = !hasFile || j.need ? "" : `
      <div class="sgroups">${grp("update", "To update", "different or missing on " + where)}${grp("same", "Already the same", "nothing to do")}${grp("missing", "Not on the servers", "or not matched")}</div>
      ${j.warn ? `<div class="small warn" style="margin-bottom:8px">${esc(j.warn)}</div>` : ""}
      <div class="bar"><span class="small muted">${esc(syncTab === "skipped" ? "Ignored: rows where you chose to keep the ratings on the servers." : "")}</span>${back}<span class="sp"></span><input type="search" id="sq" placeholder="Filter" value="${esc(q)}"></div>
      <div class="panel slist">${list}</div>${bar}`;
    box.innerHTML = `<div class="ssteps">${stp(1, "File")}<span class="sarr">→</span>${stp(2, "Review")}<span class="sarr">→</span>${stp(3, "Done")}</div>${file}${groups}`;
    $("up").onclick = () => $("upf").click();
    $("upf").onchange = () => { const f = $("upf").files[0]; if (f) upload(f); };
    if ($("rmf")) $("rmf").onclick = async () => {
      if (!await ask("Remove your ratings file from Reviewarr? Nothing changes on the servers.", "Remove the file")) return;
      if (await took("/api/tools/remove", {}, "Could not remove the file")) { toast("File removed"); toolCompare(); }
    };
    const drop = $("drop");
    drop.ondragover = e => { e.preventDefault(); drop.style.borderColor = "var(--acc)"; };
    drop.ondragleave = () => { drop.style.borderColor = ""; };
    drop.ondrop = e => { e.preventDefault(); drop.style.borderColor = ""; const f = e.dataTransfer.files[0]; if (f) upload(f); };
    if (!hasFile || j.need) return;
    const pick = k => { syncTab = k; render(); };
    box.querySelector(".sgroups").onclick = e => { const g = e.target.closest("[data-k]"); if (g) pick(g.dataset.k); };
    box.querySelector(".sgroups").onkeydown = e => { const g = e.target.closest("[data-k]"); if (g && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); pick(g.dataset.k); } };
    if ($("sskip")) $("sskip").onclick = () => pick(syncTab === "skipped" ? "update" : "skipped");
    $("sq").oninput = debounce(() => { render(); const s = $("sq"); s.focus(); s.setSelectionRange(s.value.length, s.value.length); }, 250);
    if ($("ow")) $("ow").onchange = e => { setPref("onlyW", e.target.checked); render(); };
    box.querySelector(".slist").onclick = async e => {
      const u = e.target.closest("[data-use]");
      if (u) {
        u.disabled = true;
        const r = await api("/api/tools/use", { id: u.dataset.use });
        toast(r.ok ? (r.where === "review" ? "Rating " + r.rating + " set on your review" : "Rating " + r.rating + " kept in your draft: write the review to save it") : (r.msg || "Not changed"), !r.ok);
        u.disabled = false;
        return;
      }
      const b = e.target.closest("[data-one]"); if (!b) return;
      b.disabled = true;
      const r = await act(b.dataset.one, [b.dataset.id], true);
      const it = rows.find(x => x.id === b.dataset.id);
      if (it && b.dataset.one === "apply" && r.total && !(r.errors && r.errors.length)) it.status = "same";
      else if (it && b.dataset.one === "skip" && r.ok) it.status = "skipped";
      else if (it && b.dataset.one === "unskip" && r.ok) { toolCompare(); return; }
      if (b.dataset.one === "apply" && r.total) toast(doneMsg(r), !!(r.errors && r.errors.length));
      render();
    };
    box.querySelectorAll("[data-all]").forEach(b => b.onclick = async () => {
      const a = b.dataset.all, list = a === "apply" ? vis().filter(watchedOk) : vis();
      if (!list.length) { toast("Nothing to change", true); return; }
      if (a === "apply" && !await ask("Write the " + src + " rating of " + plural(list.length, "title") + " on " + where + "?", "Write the ratings")) return;
      if (a === "skip" && !await ask("Keep the ratings on the servers for " + plural(list.length, "title") + "? They move to Ignored.", "Keep them")) return;
      b.disabled = true;
      if (a === "apply") toast("Copying " + plural(list.length, "rating") + "…");
      await act(a, list.map(r => r.id));
      toolCompare();
    });
  }
  render();
}
async function toolUnrated() {
  const levels = pref("unrLv", ["movie", "show", "season"]);
  const meta = await api("/api/tools/csv");
  if (meta.ok === false) return boxFailed($("tbox"), meta.msg, toolUnrated);
  const servers = meta.servers || [], keep = syncKeep(servers);
  syncDest(servers, toolUnrated);
  const j = await api("/api/tools/unrated?levels=" + encodeURIComponent(levels.join(",") || "none") + "&servers=" + encodeURIComponent(keep.join(",")));
  if (j.away) return boxFailed($("tbox"), j.msg, toolUnrated);
  const items = j.items || [], box = $("tbox");
  if (!box) return;
  const chips = [["movie", "Movies"], ["show", "Whole shows"], ["season", "Seasons"], ["episode", "Episodes"]].map(([k, l]) => `<span class="chip ${esc(levels.includes(k) ? "on" : "")}" data-k="${esc(k)}">${esc(l)}</span>`).join("");
  const opts = i => '<option value="">–</option>' + [...Array(10)].map((_, n) => `<option ${esc(i.imdb_rating === n + 1 ? "selected" : "")}>${esc(String(n + 1))}</option>`).join("");
  const tr = i => `<tr data-key="${esc(i.key)}"><td><a href="#/title/${esc(encodeURIComponent(i.key))}"><b style="font-weight:600">${esc(i.label)}</b></a><div class="small dim">${esc(LEVEL[i.level] + " · " + (i.servers || []).join(", "))}</div></td><td class="hide-m muted">${esc(i.section || "")}</td><td class="score">${esc(i.imdb_rating != null ? fmtN(i.imdb_rating) : "")}</td>
      <td><select>${opts(i)}</select></td><td><button class="btn-s" data-save>Save</button></td></tr>`;
  const table = items.length ? `<div class="panel unrt" style="padding:4px 6px"><table><thead><tr><th>Title</th><th class="hide-m">Library</th><th title="The rating in your file">CSV</th><th>Rating</th><th></th></tr></thead><tbody>
    ${items.slice(0, 500).map(tr).join("")}</tbody></table></div>` : `<div class="empty">${esc(servers.length ? "Nothing here: everything you watched has a rating on the servers." : "What you watched and did not rate shows here, once an account of yours is linked.")}</div>`;
  box.innerHTML = `<div class="bar"><div class="chips" id="ulv">${chips}</div><span class="sp"></span><span class="small muted">${esc(plural(items.length, "watched title") + " with no rating from you")}</span></div>
    ${j.warn ? `<div class="small warn" style="margin:6px 0">${esc(j.warn)}</div>` : ""}${table}`;
  $("ulv").onclick = e => { const c = e.target.closest("[data-k]"); if (!c) return; const k = c.dataset.k; setPref("unrLv", levels.includes(k) ? levels.filter(x => x !== k) : [...levels, k]); toolUnrated(); };
  box.onclick = async e => {
    const b = e.target.closest("[data-save]"); if (!b) return;
    const row = b.closest("tr"), v = row.querySelector("select").value;
    if (!v) { toast("Choose a rating first", true); return; }
    b.disabled = true;
    const r = await api("/api/tools/rate", { key: row.dataset.key, rating: Number(v), only_watched: pref("onlyW", true), servers: keep });
    if (r.ok) { row.remove(); toast("Rating set on " + joinNames(r.done) + (r.errors && r.errors.length ? " · " + r.errors.join(" · ") : ""), !!(r.errors && r.errors.length)); }
    else { b.disabled = false; toast(r.msg || "Could not save", true); }
  };
}
