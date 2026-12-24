/* ======================================================================
   WHAT NEEDS AN INTEGRATION (0.8.17).
   B1: on top of Settings › Integrations (admins), a box that opens and closes: closed it shows one dot per service
   (green ready, orange set up with a problem, grey not set up) and how many are ready; open, a card per service with
   the features it brings and Set up. B2: needBox(), the note a page shows in place of a feature that needs a service
   (everybody; Set up only for admins). The same map comes back in the 0.8.18 onboarding.
   Uses integrations.js (integState, INTEG, integOpen, setIntegrations) and app.js helpers at call time.
   ====================================================================== */
const INTEG_MAP = [
  { k: "server", name: "Media server", any: ["plex", "jellyfin", "emby", "silo"],
    feats: ["The library, covers and cast", "Watched marks and Mark watched", "Your ratings on the servers, Library sync", "Every play recorded by Reviewarr itself, from now on"] },
  { k: "history", name: "Tautulli or Tracearr", any: ["tautulli", "tracearr"],
    feats: ["The plays from before Reviewarr was installed", "Plays made while Reviewarr was off", "Device, quality and sittings of the older plays", "Account alerts and people to invite (Tracearr)"] },
  { k: "tmdb", name: "TMDB", any: ["tmdb"],
    feats: ["Discover and requests", "Calendar, Coming up and Soon in theaters", "Collections, people pages, clean posters"] },
  { k: "arr", name: "Radarr / Sonarr", any: ["radarr", "sonarr"],
    feats: ["Add and Request, Downloading", "Library care, Delete from title pages", "Release dates and new episodes in the Calendar"] },
  { k: "mdblist", name: "MDBList or OMDb", any: ["mdblist", "omdb"],
    feats: ["IMDb, Rotten Tomatoes, Metacritic ratings, in Sort and the custom filters too", "Letterboxd, Trakt and the MDBList score (MDBList)", "Oscars, Emmys and awards won in the custom filters (OMDb)"],
    only: [null, "mdblist", "omdb"] },
  { k: "mal", name: "MyAnimeList", any: ["mal"], feats: ["Anime franchises and their timelines", "Built in through Jikan; a client id of your own is optional"] },
  { k: "trakt", name: "Trakt", any: ["trakt"], feats: ["Public Trakt lists and watchlists in Requests"] },
  { k: "ai", name: "AI assistant", any: ["anthropic", "openai", "gemini", "compatible"], feats: ["Generate here in the review editor", "Copying the prompt into a web chat needs none"] }
];
const INTEG_ALONE = ["Reviews, notes, tags and My reviews", "Stats, Following and the bell", "Backups and the guide",
  "The viewing history: with a media server, Reviewarr records every play itself (Server activity, Now playing, Server details, How you finish)"];
/* a group is ready when one of its services is, orange when the ones set up all have a problem */
function integMapState(s) {
  return INTEG_MAP.map(g => {
    const st = g.any.map(id => integState(s, id));
    const ok = st.some(x => x.status === "ok" || x.status === "jikan"), on = st.some(x => x.on);
    return Object.assign({}, g, { state: ok ? "ok" : on ? "err" : "no", first: g.any[0],
      off: (g.only || []).map(id => !!id && ok && integState(s, id).status !== "ok") });
  });
}
function integMapHTML(s) {
  const gs = integMapState(s), open = pref("integMapOpen", false), ready = gs.filter(g => g.state === "ok").length;
  const word = { ok: "Ready", err: "Problem", no: "Not set up" };
  const dots = gs.map(g => `<span class="imdot ${esc(g.state)}" title="${esc(g.name + ": " + word[g.state])}"><i></i>${esc(g.name)}</span>`).join("");
  const cards = gs.map(g => `<div class="imcard ${esc(g.state)}"><header><b>${esc(g.name)}</b>${g.state === "ok" ? '<span class="imst ok">Ready</span>'
      : `<button type="button" class="imst ${esc(g.state)}" data-imsetup="${esc(g.first)}">${esc(g.state === "err" ? "Problem · open" : "Set up →")}</button>`}</header>
      <ul>${g.feats.map((f, n) => `<li class="${esc(g.off[n] ? "off" : "")}">${esc(f)}</li>`).join("")}</ul></div>`).join("");
  const alone = `<div class="imcard alone"><header><b>Works on its own</b><span class="imst ok">Always</span></header><ul>${INTEG_ALONE.map(f => `<li>${esc(f)}</li>`).join("")}</ul></div>`;
  return `<div class="imap ${esc(open ? "open" : "")}" id="imap"><button type="button" class="imhead" data-imtoggle aria-expanded="${esc(open ? "true" : "false")}">
      <b>What works here</b><span class="imcount">${esc(ready + " of " + gs.length + " ready")}</span><span class="imdots">${dots}</span><span class="imchev" aria-hidden="true">▾</span></button>
    ${open ? `<div class="imbody"><p class="small muted">What each service brings. One media server is enough to start; the rest adds features.</p><div class="imgrid">${cards}</div>${alone}</div>` : ""}</div>`;
}
/* the clicks of the box, from setIntegrations' own click handler: true when it was one of them */
function integMapClick(e) {
  if (e.target.closest("[data-imtoggle]")) { setPref("integMapOpen", !pref("integMapOpen", false)); setIntegrations(true); return true; }
  const b = e.target.closest("[data-imsetup]");
  if (b) { integOpen = b.dataset.imsetup; setIntegrations(true); return true; }
  return false;
}
/* B2: in place of a feature that needs a service. what: "The calendar"; svc: the INTEG_MAP key; why: one plain line */
function needBox(what, svc, why, title = "") {   // title: instead of "… needs …", when the page works without it too
  const g = INTEG_MAP.find(x => x.k === svc) || { name: svc, any: [svc] };
  const tail = isAdmin() ? "Set it up in Settings › Integrations." : "Ask an admin to set it up.";
  return `<div class="needbox"><span class="needi" aria-hidden="true">i</span><div><b>${esc(title || what + " needs " + g.name)}</b><div class="small muted">${esc((why ? why + " " : "") + tail)}</div></div>`
    + (isAdmin() ? `<a class="btn btn-s" href="#/settings/integrations" data-integ="${esc(g.any[0])}">Set up</a>` : "") + "</div>";
}
/* 0.9.6: in place of an empty page about what you watched: what is missing (start, from the server: routes.start_hint) and
   the button that goes there. what: one plain line about the page */
function startBox(start, what) {
  const hand = ["#/library/movie", "Open the library"];
  if (start === "server") return isAdmin() ? emptyGo(what + " Connect a media server to begin, or add a title by hand and mark it as watched.", ["#/settings/integrations", "Connect a server"], hand)
    : emptyGo(what + " No media server is connected yet: an admin does it. Meanwhile you can add titles by hand in the library.", hand);
  if (start === "scan") return isAdmin() ? emptyGo(what + " The library has not been read yet: start the first scan.", ["#/settings/library", "Library scans"])
    : emptyGo(what + " The library has not been read yet: an admin starts the first scan. Meanwhile you can add titles by hand.", hand);
  if (start === "link") return emptyGo(what + " Reviewarr does not know yet what you watched: link your account of the media server, or open a title and mark it as watched.", ["#/settings/media", "Link my account"], hand);
  return emptyGo(what + " Nothing is marked as watched yet. Finish something on the servers, or open a title and mark it as watched.", hand);
}
/* a service that is set up and does not answer: the way to its settings, for who can open them */
const checkBtn = svc => isAdmin() ? `<a class="btn btn-s" href="#/settings/integrations" data-integ="${esc(svc)}">Check it</a>` : "";
/* a Set up button anywhere opens that service in Settings › Integrations */
document.addEventListener("click", e => { const a = e.target.closest("a[data-integ]"); if (a) { integOpen = a.dataset.integ; if (!$("modal").hidden) closeModal(); if ($("maveil")) maClose(); } });
