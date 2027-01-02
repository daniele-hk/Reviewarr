/* ======================================================================
   TITLE PAGE › FIX MATCH (0.8.13; moved out of app.js with the MyAnimeList match below).
   Admins: a title the servers gave without ids (or with the wrong ones) matched by hand to IMDb, TMDB or
   MyAnimeList. The server looks the pasted link up again at Save; the match is kept across scans.
   ====================================================================== */
function fixMatchHTML(j) {
  const f = j.fix; if (!f) return "";
  if (f.hand) {
    const to = f.hand.imdb || (f.hand.tmdb ? "TMDB " + f.hand.tmdb : "MyAnimeList " + f.hand.mal);
    return `<div class="match small muted">Matched by hand to <b>${esc(to)}</b>${isAdmin() ? ` · <a class="score" href="#" id="fixundo">Back to the server's details</a>` : ""}</div>`;
  }
  if (!isAdmin()) return "";
  return f.unmatched ? `<div class="match small muted">Not matched to IMDb, TMDB or MyAnimeList · <a class="score" href="#" id="fixmatch">Fix match</a></div>`
    : `<div class="match small muted">Wrong title or details? <a class="score" href="#" id="fixmatch">Fix match</a></div>`;
}
function wireFixMatch() {
  if ($("fixmatch")) $("fixmatch").onclick = e => { e.preventDefault(); fixMatchModal(T); };
  if ($("fixundo")) $("fixundo").onclick = async e => {
    e.preventDefault();
    const still = pageStill(), r = await api("/api/match/fix", { key: T.key, reset: true });
    if (r.ok) { toast("Back to the server's details"); if (still()) route()   /* not soft: a soft route never redraws a title page */; } else toast(r.msg || "Could not change it", true);
  };
}
function fixMatchModal(j) {
  let found = null, kind = j.level, anime = !!j.anime;
  modal(`<h3 style="margin-top:0">Fix match</h3><p class="note">${esc(j.label)}. Paste the title's IMDb, TMDB or MyAnimeList page (or its id). A MyAnimeList entry also fixes the anime match. The file stays where it is on your server.</p>
    <div class="form"><div class="row"><input type="text" id="fx-q" placeholder="https://www.imdb.com/title/tt9471678/" style="flex:1" maxlength="300" autocomplete="off"><button id="fx-go">Look up</button></div>
    <div id="fx-res"></div>
    <div class="row"><span class="sp"></span><button class="btn-g" id="fx-close">Cancel</button><button id="fx-save" disabled>Save</button></div><div class="msg" id="fx-msg"></div></div>`);
  const seg = (id, opts, on) => `<div class="seg" id="${esc(id)}">${opts.map(([k, l]) => `<span data-v="${esc(k)}" class="${esc(k === on ? "on" : "")}">${esc(l)}</span>`).join("")}</div>`;
  const show = () => {
    const f = found;
    const facts = [f.kind === "movie" ? "Movie" : "Show", (f.genres || []).slice(0, 3).join(", "), f.tmdb ? "TMDB " + f.tmdb : "", f.imdb ? "IMDb " + f.imdb : "", f.mal ? "MyAnimeList " + f.mal : ""].filter(Boolean).join(" · ");
    $("fx-res").innerHTML = `<div class="fxfound"><b>${esc(f.title)}${f.year ? " (" + esc(f.year) + ")" : ""}</b><small>${esc(facts)}</small></div>
      <div class="row small fxkind"><span class="muted">Kind</span>${seg("fx-kind", [["movie", "Movie"], ["show", "Show"]], kind)}<span class="muted">Section</span>${seg("fx-anime", [["0", kind === "movie" ? "Movies" : "Shows"], ["1", "Anime"]], anime ? "1" : "0")}</div>`;
    $("fx-kind").onclick = e => { const s = e.target.closest("[data-v]"); if (s) { kind = s.dataset.v; show(); } };
    $("fx-anime").onclick = e => { const s = e.target.closest("[data-v]"); if (s) { anime = s.dataset.v === "1"; show(); } };
  };
  let asked = 0;
  $("fx-q").oninput = () => {   // what is saved is always the title shown: another text is looked up first
    asked++; found = null; $("fx-save").disabled = true; $("fx-res").innerHTML = "";
  };
  const look = async () => {
    const q = $("fx-q").value.trim(); if (!q) return;
    $("fx-msg").textContent = ""; $("fx-save").disabled = true; $("fx-res").innerHTML = '<div class="small muted">Looking it up…</div>';
    const n = ++asked, r = await api("/api/match/lookup?key=" + encodeURIComponent(j.key) + "&q=" + encodeURIComponent(q));
    if (n !== asked || !$("fx-res")) return;   // something else was typed or looked up meanwhile
    if (!r.ok) { found = null; $("fx-res").innerHTML = `<div class="small bad">${esc(r.msg || "Nothing found")}</div>`; return; }
    found = r.found; kind = found.kind; anime = !!found.anime; show(); $("fx-save").disabled = false;
  };
  $("fx-go").onclick = look; $("fx-q").onkeydown = e => { if (e.key === "Enter") look(); };
  $("fx-close").onclick = closeModal;
  $("fx-save").onclick = async () => {
    if (!found) return;
    $("fx-save").disabled = true;
    const still = pageStill(), r = await api("/api/match/fix", { key: j.key, q: $("fx-q").value.trim(), kind, anime });
    if (!r.ok) { if ($("fx-msg")) { $("fx-msg").textContent = r.msg || "Could not save it"; $("fx-save").disabled = false; } else toast(r.msg || "Could not save it", true); return; }
    if ($("fx-save")) closeModal();
    toast("Match saved: kept across scans"); if (still()) route();
  };
  $("fx-q").focus();
}
/* change the MyAnimeList match of a title (admins: the match is shared) */
function malFixModal(item, after) {
  const j = item || T, manual = item ? !!item.manual : ((T.mal || {}).match === "manual");
  modal(`<h3 style="margin-top:0">MyAnimeList match</h3><p class="note">${esc(j.label)}. Search MyAnimeList and pick the right entry${esc(j.level === "season" ? " for this season" : "")}.</p>
    <div class="form"><div class="row"><input type="search" id="mf-q" value="${esc((j.show_title || j.show || j.title || "") + (j.level === "season" && j.season > 1 ? " Season " + j.season : ""))}" style="flex:1"><button id="mf-go">Search</button></div>
    <div id="mf-res" class="mfres"></div><div class="row small"><span class="muted">or the number in the MAL address</span><input type="text" id="mf-id" placeholder="52991" style="width:120px" inputmode="numeric"><button id="mf-set">Use it</button></div>
    <div class="row"><button class="btn-g" id="mf-none" title="Not anime, or MyAnimeList has no entry">Not on MyAnimeList</button>${manual ? '<button class="btn-g" id="mf-auto" title="Forget your choice: Reviewarr matches it again by itself">↺ Back to automatic</button>' : ""}<span class="sp"></span><button class="btn-g" id="mf-close">Close</button></div><div class="msg" id="mf-msg"></div></div>`);
  const save = async (what, said) => {
    const still = pageStill(), r = await api("/api/mal/match", Object.assign({ key: j.key }, what));
    if (!r.ok) { if ($("mf-msg")) $("mf-msg").textContent = r.msg || "Could not change it"; else toast(r.msg || "Could not change it", true); return; }
    if ($("mf-msg")) closeModal();
    toast(said); if (!still()) return;
    if (after) after(); else route();
  };
  const set = id => save({ mal: id }, "Match saved");
  let asked = 0;
  const search = async () => {
    const n = ++asked;
    $("mf-res").innerHTML = '<div class="small muted">Searching…</div>';
    const r = await api("/api/mal/search?q=" + encodeURIComponent($("mf-q").value));
    if (n !== asked || !$("mf-res")) return;   // a newer search
    if (!r.ok) { $("mf-res").innerHTML = `<div class="small bad">${esc(r.msg || "Search failed")}</div>`; return; }
    $("mf-res").innerHTML = r.results.length ? r.results.map(x => `<button type="button" class="mfr" data-id="${esc(x.id)}"><b>${esc(x.title_en || x.title)}</b><small>${esc([x.type, x.year, x.title_en && x.title !== x.title_en ? x.title : "", x.score ? "MAL " + x.score : ""].filter(Boolean).join(" · "))}</small></button>`).join("") : '<div class="small muted">Nothing found.</div>';
  };
  $("mf-go").onclick = search; $("mf-q").onkeydown = e => { if (e.key === "Enter") search(); };
  $("mf-res").onclick = e => { const b = e.target.closest("[data-id]"); if (b) set(Number(b.dataset.id)); };
  $("mf-set").onclick = () => { const v = Number(($("mf-id").value.match(/\d+/) || [])[0]); if (v) set(v); };
  $("mf-none").onclick = () => set(0);
  if ($("mf-auto")) $("mf-auto").onclick = () => save({ reset: true }, "Back to automatic");
  $("mf-close").onclick = closeModal;
  search();
}
