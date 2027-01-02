/* ======================================================================
   PERSON (moved out of app.js in 0.8.4): a person's page, their titles in your library and the TMDB filmography.
   0.8.4: the page remembers where it was opened from (a title page, Stats, the calendar...): the crumb leads back
   there and the menu keeps that section lit; opened directly (a link, a reload with nothing remembered) it is Stats.
   Uses app.js helpers at call time (api, page, card, poster, grad, esc, safeHref, setNav...), so it loads before app.js.
   ====================================================================== */
/* where the person page was opened from: {hash, label}; kept in this tab (sessionStorage) so a reload keeps it */
let personFromMem = null;
const PERSON_FROM_KEY = "personFrom";
const PERSON_FROM_LABELS = { home: "Home", queue: "To review", reviews: "My reviews", calendar: "Calendar", theaters: "Theaters",
  following: "Following", news: "Spotlight", collection: "Collection", stats: "Stats", tools: "Tools", settings: "Settings", help: "Help" };
/* route() calls this on every page change, with the hash being left; `toPerson`: a person page comes next.
   Leaving for any other page (or person to person) ends the "live" origin: Back to then follows its link */
function personRoute(toPerson, prev) {
  const seg = (prev || "").split("/")[0];
  if (!toPerson || !prev || seg === "person") { if (personFromMem) personFromMem.live = false; return; }   // person to person: the first origin stays
  let label = PERSON_FROM_LABELS[seg] || "";
  if (seg === "title" || seg === "ref") {
    const h = page.querySelector("h1.ttl");
    label = h ? h.textContent.replace(/\s+/g, " ").trim().slice(0, 80) : "the title";
  } else if (seg === "library") label = CAT_NAMES[prev.split("/")[1]] || "Library";
  if (!label) return;
  personFromMem = { hash: prev, label, live: true };
  try { sessionStorage.setItem(PERSON_FROM_KEY, JSON.stringify({ hash: prev, label })); } catch (e) { /* storage off */ }
}
function personOrigin() {
  if (personFromMem) return personFromMem;
  try {
    const o = JSON.parse(sessionStorage.getItem(PERSON_FROM_KEY) || "null");
    if (o && typeof o.hash === "string" && typeof o.label === "string" && /^[a-z]+(\/|$)/.test(o.hash)) personFromMem = { hash: o.hash, label: o.label.slice(0, 80), live: false };
  } catch (e) { /* storage off or a bad value */ }
  return personFromMem;
}
/* the menu entry lit while a person page is open: the one of the page it came from */
function personNav() {
  const o = personOrigin(), parts = o ? o.hash.split("/") : ["stats"];
  if (parts[0] === "title" || parts[0] === "ref") return "";
  if (parts[0] === "library") return "library/" + (parts[1] || "movie");
  if (parts[0] === "collection") return (parts[1] || "").startsWith("a") ? "library/anime" : "library/movie";
  return parts[0];
}
function personCrumb() {
  const o = personOrigin();
  if (!o || o.hash === "stats") return '<a href="#/stats">Stats</a> › Your people';
  return `<a href="#/${esc(o.hash.split("/").map(encodeURIComponent).join("/"))}" id="pback">← Go back to ${esc(o.label)}</a>`;
}
/* Back to: the browser's Back when the origin is the page just left (scroll and history stay as they were) */
document.addEventListener("click", e => {
  const a = e.target.closest && e.target.closest("#pback"); if (!a) return;
  const o = personOrigin();
  if (o && o.live && history.length > 1) { e.preventDefault(); history.back(); }
});

/* ---------- a person: their titles in your library ---------- */
/* 0.6.5: a person's page starts loading when the pointer rests on their name (or it gets the focus), so the page and
   the biography are often ready on click; answers are kept for 5 minutes in this tab */
const PERSON_MEMO = new Map();
function personData(name) {
  const k = name.toLowerCase(), hit = PERSON_MEMO.get(k);
  if (hit && Date.now() - hit.at < 300000) return hit;
  const d = { at: Date.now(), p: api("/api/person?name=" + encodeURIComponent(name)), f: api("/api/person/filmography?name=" + encodeURIComponent(name)) };
  d.p.catch(() => PERSON_MEMO.delete(k)); d.f.catch(() => PERSON_MEMO.delete(k));
  if (PERSON_MEMO.size > 40) PERSON_MEMO.delete(PERSON_MEMO.keys().next().value);
  PERSON_MEMO.set(k, d);
  return d;
}
(() => {
  let timer = 0;
  const warm = e => {
    const a = e.target.closest && e.target.closest('a[href^="#/person/"]'); if (!a) return;
    clearTimeout(timer);
    timer = setTimeout(() => { try { personData(decodeURIComponent(a.getAttribute("href").slice(9))); } catch (x) { /* a bad link */ } }, 120);
  };
  document.addEventListener("pointerover", warm, { passive: true });
  document.addEventListener("focusin", warm);
})();
async function viewPerson(name) {
  const memo = personData(name);
  const still = pageStill(), p = await memo.p;
  if (!still()) return pageGone();
  if (!p.found && p.found !== false) { PERSON_MEMO.delete(name.toLowerCase()); return void notRead(false, p); }   // asked again by Try again
  if (!p.found) { page.innerHTML = `<div class="empty">Nobody called “${esc(name)}” in your library or on TMDB.</div>`; return; }
  const items = p.titles;
  const libGrid = `<div class="grid">${items.map(t => card(Object.assign({}, t, { my_rating: t.score }), [t.year, t.roles.length > 1 ? "directed and acted" : t.roles[0] === "Director" ? "directed" : "acted"].filter(Boolean).join(" · "))).join("")}</div>`;
  const body = `<div id="pfbody">${items.length ? libGrid : '<div class="small muted">Loading the filmography…</div>'}</div>`;
  page.innerHTML = `<div class="phero"><div class="pphoto" style="${grad(p.name)}"><span>${esc(p.name.slice(0, 1))}</span><img src="${esc(p.photo)}" alt=""></div>
    <div><div class="crumb">${personCrumb()}</div><h1 class="ttl" style="font-size:34px">${esc(p.name)}</h1>
      <div class="meta">${p.roles.map(r => `<span class="g">${esc(r)}</span>`).join("")}<span>${plural(p.count, "title")} in your library</span></div>
      <div class="pstats"><div><b>${esc(p.watched)}</b><small>watched</small></div><div><b>${esc(p.reviewed)}</b><small>reviewed</small></div><div><b>${esc(p.avg != null ? p.avg : "–")}</b><small>your average</small></div>
        ${p.best ? `<a href="#/title/${encodeURIComponent(p.best_key)}"><b class="score">${esc(p.best)}</b><small>your favourite</small></a>` : ""}</div>
      <div class="acts"><span id="pfollow"></span><a class="btn" href="https://www.imdb.com/find/?q=${encodeURIComponent(p.name)}&s=nm" target="_blank" rel="noopener noreferrer">IMDb ↗</a><a class="btn" href="https://www.themoviedb.org/search/person?query=${encodeURIComponent(p.name)}" target="_blank" rel="noopener noreferrer">TMDB ↗</a></div></div></div>
    <p class="plot pbio pwait" id="pbio" aria-busy="true"><i></i><i></i><i></i></p>
    <div class="bar" style="margin-top:24px"><h2 class="h2" style="margin:0">Filmography</h2><span class="sp"></span><div class="chips" id="pftabs">${items.length ? `<span class="chip on" data-r="lib">In your library<b>${items.length}</b></span>` : ""}</div></div>${body}`;
  // the full filmography from TMDB, by role, newest first; a tag on what you have
  (p.name.toLowerCase() === name.toLowerCase() ? memo.f : personData(p.name).f).then(f => {
    if (!still()) return;   // another person is open now: this is not their filmography
    if ($("pbio") && !f.bio) $("pbio").remove();   // no biography: the placeholder goes away
    if (f.found == null) PERSON_MEMO.delete(p.name.toLowerCase());   // not read: asked again at the next visit
    if (!f.found || !$("pftabs")) { if (!items.length && $("pfbody")) $("pfbody").innerHTML = f.tmdb === false ? needBox("The filmography", "tmdb", "Every movie and show of a person comes from TMDB.") : `<div class="empty small">${esc(f.found === false ? "No filmography found." : "The filmography could not be read. Open the page again in a moment.")}</div>`; return; }
    if (f.bio && $("pbio")) {   // a few lines; More shows the rest (TMDB biographies are short enough)
      const b = $("pbio"); b.classList.remove("pwait"); b.removeAttribute("aria-busy"); b.textContent = f.bio;
      if (f.bio.length > 650) { b.classList.add("clamp"); b.insertAdjacentHTML("afterend", '<a class="score small" href="#" id="pbmore">More</a>');
        $("pbmore").onclick = e => { e.preventDefault(); const o = b.classList.toggle("clamp"); e.target.textContent = o ? "More" : "Less"; }; }
    }
    const roles = Object.keys(f.credits).sort((a, b) => (b === (f.dept === "Directing" ? "Director" : f.dept === "Writing" ? "Writer" : "Actor")) - (a === (f.dept === "Directing" ? "Director" : f.dept === "Writing" ? "Writer" : "Actor")));
    $("pftabs").insertAdjacentHTML("beforeend", roles.map(r => `<span class="chip" data-r="${esc(r)}">${esc(r)}<b>${esc(f.credits[r].length)}</b></span>`).join(""));
    const tile = c => `<a class="pfc" href="${esc(safeHref(c.link))}"${c.link.startsWith("/go/") ? ' target="_blank" rel="noopener noreferrer"' : ""}>${poster(c.poster, c.title,
      (c.have === "library" ? '<span class="ownt l">IN LIBRARY</span>' : c.have === "radarr" ? '<span class="ownt r">IN RADARR</span>' : "") + (c.my_rating != null ? `<span class="rb3 me ${esc(mrc(c.my_rating))}">${fmtN(c.my_rating)}</span>` : ""))}
      <b title="${esc(c.title)}">${esc(c.title)}</b><small>${esc([c.year || "TBA", c.kind === "tv" ? "Show" : "", c.role].filter(Boolean).join(" · "))}</small></a>`;
    const show = r => { page.querySelectorAll("#pftabs .chip").forEach(x => x.classList.toggle("on", x.dataset.r === r));
      $("pfbody").innerHTML = r === "lib" ? libGrid : `<div class="pfgrid">${f.credits[r].map(tile).join("")}</div>`; };
    $("pftabs").onclick = e => { const c = e.target.closest("[data-r]"); if (c) show(c.dataset.r); };
    if (!items.length && roles.length) show(roles[0]);
  });
  // follow the person: a notification when a new movie of theirs is announced (needs TMDB)
  const fs = await api("/api/person/follow?name=" + encodeURIComponent(p.name));
  if (!still()) return;
  if (fs.can === undefined && $("pfollow")) {   // 0.9.9: not read: the button stays and says so, a press asks again
    $("pfollow").innerHTML = `<button type="button" class="fbell" id="pfb" title="Reviewarr could not read whether you follow this person. Press to try again.">${BELL}<span>Follow: try again</span></button>`;
    $("pfb").onclick = () => viewPerson(name);
  }
  if (fs.can && $("pfollow")) {
    const draw = on => { $("pfollow").innerHTML = `<button type="button" class="fbell ${esc(on ? "on" : "")}" id="pfb" title="${esc(on ? "Following: you are told about their new movies. Click to stop." : "Follow: be told when a new movie of theirs is announced")}">${BELL}<span>${esc(on ? "Following" : "Follow")}</span></button>`;
      $("pfb").onclick = async ev => { ev.stopPropagation(); const r = await api("/api/person/follow", { name: p.name, on: !on }); if (!r.ok) { toast(r.msg || "Could not change it", true); return; } toast(r.on ? "Following " + p.name : "You stopped following " + p.name); if (still()) draw(r.on); }; };
    draw(fs.on);
  }
}
