/* ======================================================================
   FOLLOWING (moved out of app.js in 0.8.11): everything you follow, what comes next, mute without unfollowing
   ====================================================================== */
/* Following: everything you follow, what comes next, mute without unfollowing */
let FOL = null;
async function viewFollowing(soft) {
  if (!soft) page.innerHTML = `<h1 class="h1">Following</h1><p class="sub">Loading…</p>`;
  const j = await pageApi("/api/follows");
  if (notRead(j.items, j, soft)) return;
  FOL = j;
  renderFollowing();
}
/* the middle column: what comes next, a countdown and the date */
function folNext(f) {
  const short = d => parseDay(d).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  if (f.kind === "person") {   // the coming movies of a person: cover, title, date; Radarr, IMDb, bell
    const ms = f.movies || [];
    return ms.length ? `<span class="fpm2">${ms.map(m => `<span class="fpmv"><a href="#/title/tmdb:movie:${esc(m.tmdb)}">${poster(m.poster_url, m.title)}</a><span class="fpmt">
      <a href="#/title/tmdb:movie:${esc(m.tmdb)}"><b>${esc(m.title)}</b></a><small>${m.date ? esc(short(m.date)) : "no date yet"}</small>
      <span class="fpma">${m.in_radarr ? '<span class="tstate ok">✓ In Radarr</span>' : f.can_add ? `<button class="btn-s radd" data-arr="radarr" data-id="${esc(m.tmdb)}" data-t="${esc(m.title)}">+ Radarr</button>` : ""}
        <a class="btn btn-s thx" href="/go/imdb?kind=movie&tmdb=${esc(m.tmdb)}" target="_blank" rel="noopener noreferrer">IMDb ↗</a>${followBtn({ kind: "movie", tmdb: m.tmdb, title: m.title, on: !!m.followed }, true)}</span></span></span>`).join("")}</span>`
      : `<span class="fnl"><span class="fnw muted">No new movie announced</span></span>`;
  }
  // movies: the three steps in your countries, the ones already out ticked
  // click a step to be told (bell) or not about that release
  const steps = (f.steps || []).length ? `<span class="fsteps">${f.steps.map(s => `<button type="button" class="fst ${s.past ? "done" : s.date === f.next ? "next" : ""} ${s.on ? "" : "off"} ${s.date ? "" : "nod"}"
      data-fk="${esc(f.fkey)}" data-step="${esc(s.key)}" title="${s.on ? "You are told about this release: click to stop" : "Click to be told about this release"}">
      <span>${s.past ? "✓ " : ""}${esc(s.what)}${s.on ? " " + ico("bell") : ""}</span><small>${s.date ? esc(short(s.date)) : esc(s.note || "no date")}</small></button>`).join('<i>›</i>')}</span>` : "";
  if (!f.next) return `<span class="fnl"><span class="fnw muted">${esc(f.status || "No date yet")}</span></span>${steps}`;
  const n = Math.round((parseDay(f.next) - parseDay(FOL.today)) / 86400000);
  return `<span class="fnl"><span class="fnw" title="${esc(f.what)}">${esc(f.what)}</span><span class="fcd ${esc(n <= 7 ? "hot" : "")}">${esc(n === 0 ? "Today" : n === 1 ? "Tomorrow" : "in " + n + " days")}</span>
    <span class="fdt">${esc(parseDay(f.next).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric" }))}</span></span>${steps}`;
}
/* nothing followed yet (0.9.9): the three things that can be, and where each one is found */
const FOL_WAYS = [["ticket", "Movies", "Told when it comes out in the cinemas, digital or on disc in your country.", "#/theaters", "Soon in theaters"],
  ["show", "Shows and anime", "Told when a new episode or a new season comes out.", "#/calendar", "Calendar"],
  ["star", "People", "Search a name at the top, or press a face in the cast of a title, then Follow: you are told about their new movies.", "#/library/movie", "Your movies"]];
function folStart() {
  return `<p class="folhow">${ico("bell")}<span>You do not follow anything yet. Press the bell on a title or a person, and Reviewarr tells you when it is time.</span></p>
    <div class="folways">${FOL_WAYS.map(([i, t, d, href, go]) => `<div class="panel">${ico(i)}<h3>${esc(t)}</h3><p>${esc(d)}</p><a class="score" href="${esc(href)}">${esc(go)} →</a></div>`).join("")}</div>`;
}
function renderFollowing() {
  // fixed views: titles (movies, shows, anime) on the timeline, people as a list
  const all = FOL.items || [], cat = pref("folCat", "all");
  const sec = f => f.kind === "person" ? "person" : f.anime ? "anime" : f.kind === "movie" ? "movie" : "show";
  const cnt = { all: 0, movie: 0, show: 0, anime: 0, person: 0 }; all.forEach(f => { cnt[sec(f)]++; if (f.kind !== "person") cnt.all++; });
  const view = cat === "person" ? "list" : "timeline";
  const list = all.filter(f => cat === "all" ? f.kind !== "person" : sec(f) === cat)
    .sort((a, b) => (a.next || "9999").localeCompare(b.next || "9999") || a.title.localeCompare(b.title));
  const muteTxt = f => !f.muted_now ? "" : f.muted === "forever" ? "Muted" : "Muted until " + fmtDate(f.muted);
  const row = f => {
    const open = (inner, cls) => f.link ? `<a class="${cls}" href="${esc(safeHref(f.link))}"${f.link.startsWith("http") ? ' target="_blank" rel="noopener noreferrer"' : ""}>${inner}</a>` : `<span class="${cls}">${inner}</span>`;
    const sub = f.kind === "person" ? esc(f.status) : (f.anime ? "Anime" : f.kind === "movie" ? "Movie" : "Show") + (f.year ? " · " + esc(f.year) : "") + (f.status && f.next ? " · " + esc(f.status) : "");
    return `<div class="folr ${esc(f.kind === "person" ? "folpp" : "")} ${esc(f.muted_now ? "muted" : "")}">${open(poster(f.poster_url, f.title), "folp")}
      <div class="folt">${open(`<b>${esc(f.title)}</b>`, "foln")}<small>${sub}${f.muted_now ? ` · <span class="mut">${ico("belloff")} ${esc(muteTxt(f))}</span>` : ""}</small></div>
      <div class="folnext">${folNext(f)}</div>
      <div class="fola">${f.imdb ? `<a class="btn btn-s thx" href="https://www.imdb.com/title/${esc(f.imdb)}/" target="_blank" rel="noopener noreferrer">IMDb ↗</a>` : '<span class="thx ghost"></span>'}
        <select class="fmute" data-fk="${esc(f.fkey)}" title="Silence this title without unfollowing it"><option value="">${f.muted_now ? esc(muteTxt(f)) : "Mute…"}</option>${f.muted_now ? '<option value="0">Unmute</option>' : ""}<option value="1">Mute for a day</option><option value="7">Mute for a week</option><option value="30">Mute for a month</option><option value="-1">Mute always</option></select>
        ${followBtn({ kind: f.kind, tmdb: f.tmdb, imdb: f.imdb, key: f.key, title: f.title, on: true }, true).replace("fbell sm", "fbell sm md")}</div></div>`;
  };
  // timeline: what comes next, month by month (titles without a date at the end)
  const timeline = () => {
    const dated = list.filter(f => f.next).sort((a, b) => a.next.localeCompare(b.next)), undated = list.filter(f => !f.next);
    const months = {};
    dated.forEach(f => { const k = f.next.slice(0, 7); (months[k] = months[k] || []).push(f); });
    return Object.keys(months).map(k => `<div class="ftm"><h3>${esc(parseDay(k + "-01").toLocaleDateString(undefined, { month: "long", year: "numeric" }))}<small>${plural(months[k].length, "release")}</small></h3>
      <div class="panel fol">${months[k].map(row).join("")}</div></div>`).join("") + (undated.length ? `<div class="ftm"><h3>No date yet<small>${plural(undated.length, "title")}</small></h3><div class="panel fol">${undated.map(row).join("")}</div></div>` : "");
  };
  page.innerHTML = `<h1 class="h1">Following</h1><p class="sub">${plural(all.length, "title")} you follow · notifications in <a class="score" href="#/settings/notifications">Settings › Notifications</a></p>
    <div class="bar"><div class="chips" id="folc">${[["all", "Titles"], ["movie", "Movies"], ["show", "Shows"], ["anime", "Anime"], ["person", "People"]].map(([k, l]) => `<span class="chip ${cat === k ? "on" : ""}" data-k="${k}" ${k === "all" ? 'title="Movies, shows and anime (not people)"' : ""}>${l}<b>${esc(cnt[k])}</b></span>`).join("")}</div></div>
    ${!list.length ? (all.length ? '<div class="empty">Nothing in this group.</div>' : folStart())
      : view === "timeline" ? timeline() : `<div class="folppl">${list.map(f => `<div class="panel fol">${row(f)}</div>`).join("")}</div>`}`;
  $("folc").onclick = e => { const c = e.target.closest("[data-k]"); if (c) { setPref("folCat", c.dataset.k); renderFollowing(); } };
  page.querySelectorAll(".fpm2 [data-arr]").forEach(b => { b.onclick = () => addToArr("radarr", { id: Number(b.dataset.id) || null, title: b.dataset.t }); });
  const still = pageStill(), again = () => { if (still()) renderFollowing(); };   // an answer never draws over another page
  page.querySelectorAll(".fst[data-step]").forEach(b => { b.onclick = () => inLine(async () => {
    const f = FOL.items.find(x => x.fkey === b.dataset.fk); if (!f) return;
    const on = f.steps.filter(s => s.on).map(s => s.key), k = b.dataset.step;
    const next = on.includes(k) ? on.filter(x => x !== k) : on.concat(k);
    const r = await api("/api/follow/steps", { fkey: f.fkey, steps: next });
    if (!r.ok) { toast(r.msg || "Could not change it", true); return; }
    f.steps.forEach(s => { s.on = r.steps.includes(s.key); });
    toast(r.steps.includes(k) ? "You will be told about this release" : "No notification for this release"); again();
  }); });
  page.querySelectorAll(".fmute").forEach(s => { s.onchange = async () => {
    if (s.value === "") return;
    const r = await api("/api/follow/mute", { fkey: s.dataset.fk, days: Number(s.value) });
    if (!r.ok) { toast(r.msg || "Could not change it", true); return; }
    const f = FOL.items.find(x => x.fkey === s.dataset.fk); f.muted = r.muted; f.muted_now = !!r.muted;
    toast(r.muted ? "Muted: still followed, no notifications" : "Notifications back on"); again();
  }; });
}
