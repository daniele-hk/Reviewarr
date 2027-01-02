/* ======================================================================
   TITLE PAGE BUTTONS (moved out of app.js in 0.7.2): Review on ▾, the media server button (Plex ↗ ▾ / Jellyfin ↗ ▾),
   the other links, Trailer. Uses app.js / trailer.js helpers at call time (esc, safeHref, pref, trailerOf, trailerBtn),
   so it loads before app.js.
   ====================================================================== */
const SERVER_IDS = ["plex", "jellyfin", "emby", "silo"];   // 0.8.11: Emby; 0.8.13: Silo
const SERVER_NAMES = { plex: "Plex", jellyfin: "Jellyfin", emby: "Emby", silo: "Silo" };
/* the logo of a service (static/icons): SVG, except Silo's official icon, a PNG (0.8.13) */
const SVC_ICON_FILE = { silo: "silo.png", trakt: "rv-trakt.svg", anilist: "rv-anilist.svg" };   // 0.8.13: Trakt has the logo of the review buttons
const svcIconSrc = id => "/static/icons/" + (SVC_ICON_FILE[id] || id + ".svg") + "?v=" + VERSION;

/* the review button: the default site of this section first, the others under ▾. 0.8.3: every entry carries data-rv
   (reviewon.js copies the review, then asks "Posted?"), "Review on Plex" opens the title on the user's Plex (only when
   Plex is one of the Posted on sites of this title), and the sites already marked show "posted" in the menu */
function reviewSplit(j) {
  const b = ((j.review_buttons || {}).buttons || []).slice();
  const plex = (j.links || []).find(l => l.id === "plex");
  if (plex && (j.posted_sites || []).some(s => s.id === "plex")) b.push({ id: "plex", name: "Plex", url: plex.url });
  if (!b.length) return "";
  const first = b[0], on = (j.review && j.review.posted) || [];
  const rv = x => `data-rv="${esc(x.id)}" data-rvn="${esc(x.name)}"`;
  return `<span class="rsplit"><a class="btn" href="${esc(safeHref(first.url))}" target="_blank" rel="noopener noreferrer" ${rv(first)} title="Copies your review and opens ${esc(first.name)}">Review on ${esc(first.name)} ↗</a>${b.length > 1 ? `<button type="button" class="btn caret" aria-label="Other review sites" aria-haspopup="menu">▾</button>
    <span class="rmenu" hidden>${b.slice(1).map(x => `<a href="${esc(safeHref(x.url))}" target="_blank" rel="noopener noreferrer" ${rv(x)}>Review on ${esc(x.name)} ↗${on.includes(x.id) ? '<span class="pm2">posted</span>' : ""}</a>`).join("")}<a class="sep" href="#/settings/reviews/buttons">Manage review buttons…</a></span>` : ""}</span>`;
}

/* the user's main media server (Preferences › Title page button): "plex", "jellyfin", "emby" or "silo" */
const mainServer = () => { const m = pref("mainServer", "plex"); return SERVER_IDS.includes(m) ? m : "plex"; };

const linkBtn = l => `<a class="btn" href="${esc(safeHref(l.url))}" target="_blank" rel="noopener noreferrer" data-lid="${esc(l.id)}" title="${esc(l.hint || "Open on " + l.label)}">${esc(l.label)} ↗</a>`;

/* 0.7.2: Plex and Jellyfin (0.8.11: and Emby) in one button. The main server on the button, the others under ▾ in a
   menu as wide as the button. Switch off, or a title on one server only: the plain button. */
function serverSplit(servers) {
  if (!servers.length) return "";
  const main = servers.find(l => l.id === mainServer()) || servers[0], others = servers.filter(l => l !== main);
  if (!others.length || !pref("otherServer", true)) return linkBtn(main);
  return `<span class="rsplit ssplit">${linkBtn(main)}<button type="button" class="btn caret" aria-label="Open on ${esc(others.map(o => o.label).join(" or "))}" aria-haspopup="menu">▾</button>
    <span class="rmenu" hidden>${others.map(other => `<a href="${esc(safeHref(other.url))}" target="_blank" rel="noopener noreferrer" data-lid="${esc(other.id)}">${esc(other.label)} ↗</a>`).join("")}</span></span>`;
}

/* every button of the hero, in order: Review on ▾, then the links (the server button where the first server was) */
function heroLinks(j) {
  // 0.8.15: IMDb and MAL are the icons of Audience & critics (they open the site): no button for them
  const R = j.rlinks || {}, inBox = { imdb: "imdb", mal: "myanimelist" };
  const links = (j.links || []).filter(l => !(inBox[l.id] && R[inBox[l.id]])), servers = links.filter(l => SERVER_IDS.includes(l.id));
  let placed = false;
  return reviewSplit(j) + links.map(l => {
    if (SERVER_IDS.includes(l.id)) { if (placed) return ""; placed = true; return serverSplit(servers); }
    return trailerOf(l) ? trailerBtn(l, j) : linkBtn(l);
  }).join("");
}

document.addEventListener("click", e => {
  const c = e.target.closest(".rsplit .caret");
  document.querySelectorAll(".rmenu").forEach(m => { if (!c || m !== c.nextElementSibling) m.hidden = true; });
  if (c && typeof rvTags === "function") rvTags();   // reviewon.js: the "posted" tags as they are now
  if (c) {   // fixed to the window: the hero around the button clips anything that overflows it
    const m = c.nextElementSibling, r = c.parentElement.rvRect();
    m.style.top = (r.bottom + 6) + "px"; m.style.left = r.left + "px";
    if (c.parentElement.classList.contains("ssplit")) m.style.width = r.width + "px";   // the server menu: as wide as the button
    m.hidden = !m.hidden;
    if (!m.hidden) m.style.left = Math.max(8, Math.min(r.left, zW() - m.offsetWidth - 16)) + "px";   // 0.9.7: never past the right edge
  }
  document.querySelectorAll(".rsplit .caret").forEach(b => b.setAttribute("aria-expanded", String(!!b.nextElementSibling && !b.nextElementSibling.hidden)));   // 0.8.7: the open one stays lit
});
window.addEventListener("scroll", () => { document.querySelectorAll(".rmenu").forEach(m => { m.hidden = true; }); document.querySelectorAll(".rsplit .caret").forEach(b => b.setAttribute("aria-expanded", "false")); }, { passive: true });
