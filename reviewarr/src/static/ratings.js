/* ======================================================================
   TITLE PAGE › AUDIENCE AND CRITICS (0.8.1, moved out of app.js): three large ratings above, four small
   ones below, each with its own scale and vote count, the IMDb popularity rank underneath. A movie or a show keeps
   every source in its place (a dash until it has a rating); a season of a show shows the whole show; an anime
   season and an episode show only the sources that rate them; up to three are one row from the left (0.9.9). Ratings come from MDBList (AniList for anime,
   TMDB and the media server for episodes); without them the community ratings Plex / Jellyfin know are shown.
   The badges only recall each service's colours. Uses app.js helpers at call time (esc, fmtN, ago, api, VERSION),
   so it loads before app.js.
   ====================================================================== */
const RATING_SRC = {
  imdb: { name: "IMDb", mark: "IMDb" }, score: { name: "MDBList score", icon: "mdblist" }, metacritic: { name: "Metascore", mark: "m", site: "Metacritic" },
  tomatoes: { name: "Tomatometer", mark: "RT", site: "Rotten Tomatoes" }, popcorn: { name: "Popcornmeter", mark: "🍿", site: "Rotten Tomatoes" },
  letterboxd: { name: "Letterboxd", mark: "" }, tmdb: { name: "TMDB", mark: "TMDB" },
  trakt: { name: "Trakt", icon: "rv-trakt" }, myanimelist: { name: "MyAnimeList", mark: "MAL" }, anilist: { name: "AniList", icon: "rv-anilist" }
};
const RATING_ROWS = { title: [["imdb", "score", "metacritic"], ["popcorn", "letterboxd", "tmdb", "trakt"]],
  anime: [["myanimelist", "score", "anilist"], ["imdb", "tmdb", "trakt", "letterboxd"]] };

function votesShort(n) {
  if (n == null) return "";
  if (n < 1000) return String(n);
  if (n < 1e6) return (n < 1e4 ? (n / 1000).toFixed(1) : Math.round(n / 1000)) + "k";
  return (n / 1e6).toFixed(1) + "M";
}
function ratingValue(v, of, id) {
  return of === 100 ? String(Math.round(v)) : Number(v).toFixed(id === "myanimelist" ? 2 : 1);
}
function ratingScaleText(id, of) {
  return ["tomatoes", "popcorn", "trakt", "anilist"].includes(id) ? "%" : "/" + of;
}
/* every rating of the page as {id: {v, n, of}} */
function ratingsOf(j) {
  const r = j.ratings || {}, out = Object.assign({}, r.src || {});
  if (r.score) out.score = { v: r.score, n: null, of: 100, sources: Object.keys(r.src || {}).length };
  if (r.al) out.anilist = r.al;
  if (j.mal && j.mal.score && j.level !== "episode") out.myanimelist = { v: j.mal.score, n: j.mal.votes || null, of: 10 };   // MAL's own, fresher than MDBList's copy
  return out;
}
function ratingMark(id) {
  const s = RATING_SRC[id];
  if (id === "letterboxd") return '<span class="rbd letterboxd"><i class="d o"></i><i class="d g"></i><i class="d b"></i></span>';
  return s.icon ? `<img class="rbd ico" src="/static/icons/${esc(s.icon)}.svg?v=${esc(VERSION)}" alt="">` : `<span class="rbd ${esc(id)}">${esc(s.mark)}</span>`;
}
function ratingCell(id, x, big, url) {   // 0.8.7: url = the title on that site (the icon opens it)
  const s = RATING_SRC[id];
  const mark = url ? `<a class="rlink" href="${esc(safeHref(url))}" target="_blank" rel="noopener noreferrer" title="${esc("Open on " + (s.site || s.name))}">${ratingMark(id)}</a>` : ratingMark(id);
  if (!x) return `<div class="rt ${esc(big ? "big" : "")} none" title="${esc(s.name + ": no rating yet")}">${mark}<div><b>–</b></div></div>`;
  const sub = id === "score" ? (x.sources ? x.sources + " sources" : "") : x.n != null ? votesShort(x.n) + (big ? " votes" : "") : "";
  const tip = s.name + " " + ratingValue(x.v, x.of, id) + ratingScaleText(id, x.of) + (x.n != null ? " · " + Number(x.n).toLocaleString() + " votes" : "");
  return `<div class="rt ${esc(big ? "big" : "")}" title="${esc(tip)}">${mark}
    <div><b>${esc(ratingValue(x.v, x.of, id))}</b><i>${esc(ratingScaleText(id, x.of))}</i>${sub ? `<small>${esc(sub)}</small>` : ""}</div></div>`;
}
/* one row: full rows spread with equal gaps, shorter ones centred */
function ratingRow(ids, all, big, only, size, links, keep) {
  const shown = only ? ids.filter(id => all[id] || ((keep || []).includes(id) && (links || {})[id])) : ids;
  if (!shown.length) return "";
  return `<div class="rgrid ${esc(big ? "r3" : "r4")} ${esc(only && big && shown.length <= 3 ? "one" : shown.length >= size ? "full" : "few")}">${shown.map(id => ratingCell(id, all[id], big, (links || {})[id])).join("")}</div>`;
}
/* 0.8.19: OMDb's ratings go where src has none; the sources added */
function ratingsPlanB(j, src) {
  const b = (j.ratings_b || {}).src || {};
  const add = Object.keys(b).filter(id => !src[id] && !(id === "tomatoes" && j.anime));
  add.forEach(id => { src[id] = b[id]; });
  return add;
}
/* without MDBList ratings: the ones the media server (and MyAnimeList) know, in the same look */
function ratingsFallback(j) {
  const a = j.aud || {}, src = {};
  if (a.imdb != null) src.imdb = { v: a.imdb, n: null, of: 10 };
  if (a.tmdb != null) src.tmdb = { v: Math.round(a.tmdb * 10), n: null, of: 100 };
  if (a.mc != null) src.metacritic = { v: a.mc, n: null, of: 100 };
  if (a.rt != null && !j.anime) src.tomatoes = { v: a.rt, n: null, of: 100 };
  const server = Object.keys(src).length > 0, b = ratingsPlanB(j, src).length > 0;
  return server || b || (j.mal && j.mal.score) ? { mode: "only", src, fallback: true, server, planB: b } : null;
}
/* 0.8.15: the icons always shown, with their link, even before a rating is known: IMDb for movies and
   shows (and on an anime's page), MyAnimeList for anime; an episode keeps the one it has a link for */
function ratingsKeep(j) {
  const L = j.rlinks || {};
  const want = j.anime ? (j.level === "episode" ? ["myanimelist", "anilist"] : ["myanimelist", "imdb"]) : ["imdb"];
  return want.filter(id => L[id]);
}
function ratingsWaiting(j, msg) {
  const keep = ratingsKeep(j);
  return (keep.length ? ratingRow(keep, {}, true, false, 3, j.rlinks || {}) : "") + `<div class="small muted rwait">${esc(msg)}</div>`;
}
function ratingsInner(j) {
  if (j.ratings && j.ratings.pending && !Object.keys(j.ratings.src || {}).length) return ratingsWaiting(j, "Looking for ratings…");
  if (!j.ratings || (!Object.keys(j.ratings.src || {}).length && !j.ratings.score && !j.ratings.al)) j = Object.assign({}, j, { ratings: ratingsFallback(j) });
  if (j.ratings && !j.ratings.fallback && j.ratings_b && (j.level === "movie" || j.level === "show")) {
    const src = Object.assign({}, j.ratings.src || {});
    const b = ratingsPlanB(j, src).some(id => id !== "tomatoes");   // the critics' score has no place beside the Popcornmeter
    j = Object.assign({}, j, { ratings: Object.assign({}, j.ratings, { src, planB: b }) });
  }
  const all = ratingsOf(j), r = j.ratings;
  if (!r) return ratingsWaiting(j, "No community ratings for this title yet.");
  const only = r.mode === "only";
  let [top, low] = RATING_ROWS[j.anime ? "anime" : "title"];
  if (j.level === "episode") { top = ["imdb", "tmdb"]; low = []; }
  if (r.fallback && all.tomatoes) low = low.map(id => id === "popcorn" ? "tomatoes" : id);   // Plex knows the critics' score
  const L = j.rlinks || {};
  const keep = ratingsKeep(j);
  if (j.level === "episode") top = top.concat(keep.filter(id => !top.includes(id)));   // an anime episode: MAL / AniList
  const few = only ? top.concat(low).filter(id => all[id] || (keep.includes(id) && L[id])) : [];
  if (few.length && few.length <= 3 && few.some(id => all[id])) { top = few; low = []; }   // 0.9.9: up to three ratings are one row, from the left
  let rows = ratingRow(top, all, true, only, 3, L, keep), below = ratingRow(low, all, false, only, 4, L, keep);
  if (!rows && below) { rows = ratingRow(low, all, true, only, 3, L, keep); below = ""; }   // only small sources: shown large, centred
  if (!rows) return ratingsWaiting(j, "No community ratings for this title yet.");
  const rank = r.pop ? `<div class="rrank"><span class="rbd imdb">IMDb</span>${esc("#" + Number(r.pop).toLocaleString() + " Popular")}</div>` : "";
  const from = r.fallback ? "Ratings from " + [r.server ? "your media server" : "", r.planB ? "OMDb" : "", all.myanimelist ? "MyAnimeList" : ""].filter(Boolean).join(" and ")
    : j.level === "episode" ? "Ratings from " + [all.imdb && all.imdb.n != null ? "MDBList" : "", all.tmdb ? "TMDB" : "", all.imdb && all.imdb.n == null ? "your media server" : ""].filter(Boolean).join(" and ")
    : "Ratings from MDBList" + (r.planB ? " and OMDb" : "") + (all.anilist ? " and AniList" : "");
  const when = r.fallback ? `<div class="rfoot">${esc(from)}</div>` : r.at ? `<div class="rfoot">${esc(from + " · updated " + ago(r.at))}</div>` : "";
  const whole = r.whole ? `<div class="rwhole">${esc(r.whole + " · whole show")}</div>` : "";
  return whole + rows + below + rank + when + ratingsMissingLinks(j, all, top.concat(low));
}
function ratingsHTML(j) {
  if (j.ratings && j.ratings.pending) setTimeout(() => ratingsRetry(j.key, 1), 4000);
  return `<div id="rbox">${ratingsInner(j)}</div>`;
}
/* an episode's TMDB ratings, or MDBList's for a page from Discover, are asked the first time the page opens: a new
   look every few seconds. 0.8.15: up to about half a minute (MDBList answers at its next step, often after 4 s). */
const RATINGS_TRIES = [4000, 5000, 6000, 7000, 8000];
async function ratingsRetry(key, n) {
  if (!$("rbox") || !T || T.key !== key) return;
  const j = await api("/api/item?key=" + encodeURIComponent(key));
  if (!$("rbox") || !T || T.key !== key || !j || !j.found) return;
  if (j.ratings && j.ratings.pending) {
    if (n < RATINGS_TRIES.length) { setTimeout(() => ratingsRetry(key, n + 1), RATINGS_TRIES[n]); return; }
    j.ratings.pending = false;   // given up: what is known is shown (the media server's, TMDB's)
  }
  $("rbox").innerHTML = ratingsInner(j);
}

/* 0.9.7 ⋯ › Refresh ratings and info: MDBList, OMDb, MyAnimeList and TMDB asked now for this title (titlerefresh.py). Only the
   side box is drawn again: what is being written on the page stays as it is */
const refreshItem = () => '<button type="button" class="nyit" role="menuitem" data-trefresh>' + ico("sync") + " Refresh ratings and info<small>Only this title, now</small></button>";
let refreshing = "";
document.addEventListener("click", async e => {
  if (!e.target.closest("[data-trefresh]") || !T || refreshing) return;
  const key = refreshing = T.key;
  toast("Asking again for this title…");
  const r = await api("/api/title/refresh", { key });
  refreshing = "";
  toast(r.msg || (r.ok ? "Refreshed" : "Could not refresh it"), !r.ok);
  if (!r.ok || r.fresh || !T || T.key !== key) return;
  const j = await api("/api/item?key=" + encodeURIComponent(key));
  if (!j || !j.found || !T || T.key !== key || !$("rbox")) return;
  ["ratings", "ratings_b", "mal", "aud", "rlinks"].forEach(k => { T[k] = j[k]; });
  $("rbox").innerHTML = ratingsInner(T);
  if (T.ratings && T.ratings.pending) setTimeout(() => ratingsRetry(key, 1), 4000);
  loadExtra(key);   // details.js
});

/* 0.8.7: pages from Discover have no IMDb / MAL buttons: when the box shows no IMDb (or MAL) icon, a small link instead */
function ratingsMissingLinks(j, all, shown) {
  if (!j.external) return "";
  const L = j.rlinks || {}, out = [];
  if (L.imdb && !shown.includes("imdb")) out.push(["IMDb", L.imdb]);
  if (L.myanimelist && !shown.includes("myanimelist")) out.push(["MAL", L.myanimelist]);
  return out.length ? `<div class="rfoot rmiss">${out.map(([n, u]) => `<a href="${esc(safeHref(u))}" target="_blank" rel="noopener noreferrer">${esc(n)} ↗</a>`).join(" · ")}</div>` : "";
}
