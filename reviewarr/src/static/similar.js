/* ======================================================================
   MORE LIKE THIS (0.8.4): under the Cast of a title page, the titles of your library that look like this
   one (MDBList and TMDB for movies and shows, MyAnimeList for anime; only titles sharing a genre). Not watched first.
   Same row and cards as the rest of the app (rowHTML, card, syncArrows from app.js, used at call time).
   0.8.7: on a page from Discover, after the library titles, TMDB's recommendations not in the library, as Discover posters.
   ====================================================================== */
const SIM_KIND = { movie: "Movie", show: "Show" };
async function loadSimilar(key) {
  const r = await api("/api/similar?key=" + encodeURIComponent(key));
  const box = $("simbox"); if (!box || !T || T.key !== key) return;
  if (r.ok === false) return partFailed(box, "More like this", () => loadSimilar(key));   // pagestate.js
  const items = (r && r.ok && r.items) || [], outside = (r && r.ok && r.outside) || [];   // 0.8.7: outside = TMDB's, not in the library
  if (!items.length && !outside.length) { box.innerHTML = ""; return; }
  box.innerHTML = `<div class="h2" style="margin-top:34px">More like this</div>` +
    rowHTML(items.map(it => card(it, [it.year, it.anime ? "Anime" : SIM_KIND[it.level]].filter(Boolean).join(" · "))).join("") +
      outside.map(it => dscCard(it, "More like this")).join(""), "dsc");   // discover.js: posters with their marks
  syncArrows(box);
}
