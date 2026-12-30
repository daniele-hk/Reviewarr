/* ======================================================================
   JUMP BACK (0.8.10): a button that sends you to another page of the app (Settings › Users › Lists →
   Discover › Media hub › My lists) leaves a text link "← Back to Settings › Users" on the page it opened, kept while
   you move around inside it (another tab of the Media hub), gone once you leave it.
   goFrom(target, label) instead of go(target); jumpRoute(h) from the router; jumpBackHTML() where the page starts.
   ====================================================================== */
let jumpFrom = null;
function goFrom(target, label) {
  jumpFrom = { back: "#/" + (current || "home"), label, scope: target.split("/").slice(0, 2).join("/") };
  go(target);
}
function jumpRoute(h) {   // called with the new hash by the router: leaving the opened page forgets the way back
  if (jumpFrom && !String(h || "").startsWith(jumpFrom.scope) && "#/" + h !== jumpFrom.back) jumpFrom = null;
  if (jumpFrom && "#/" + h === jumpFrom.back) jumpFrom = null;   // back where it came from
}
function jumpBackHTML() {
  return jumpFrom && String(current || "").startsWith(jumpFrom.scope)
    ? '<a class="jumpback" href="' + esc(safeHref(jumpFrom.back)) + '">← Go back to ' + esc(jumpFrom.label) + "</a>" : "";
}

/* ======================================================================
   TITLE TRAIL (0.8.17): the link above a title leads back to the page it was opened from, one step at a
   time. My reviews → a title → a person → another title: that title leads back to the person, the person to the first
   title (person.js), the first title to My reviews. More like this → another title leads back to the first one.
   Seasons and episodes of the same show share the show's way back. A click in the menu, or any page that is not a
   title, a person or a collection, starts a new trail. trailEnter / trailLeave from the router, trailFrom(j) from
   crumbHead (app.js) once the title is known. Uses app.js's crumbFrom, page and current at call time.
   ====================================================================== */
let trail = [], trailPending = null;
function trailEnter(h, prev, fromMenu) {
  if (fromMenu) trail = [];
  if (nextTaken(h)) {   // nexttitle.js: "Next" keeps the way back to the list
    trail = trail.filter(e => e.hash !== h).concat({ hash: h, from: crumbFrom(nextUp.from) }); trailPending = null; return;
  }
  const at = trail.findIndex(e => e.hash === h);
  if (at >= 0) { trail = trail.slice(0, at + 1); trailPending = null; return; }   // back to a title already on the trail
  if (trailPending && trailPending.moved && trailPending.hash === h) { trailPending.moved = false; return; }   // trailMoved
  const seg = String(prev || "").split("/")[0], wasTitle = seg === "title" || seg === "ref";
  const h1 = wasTitle && page.querySelector("h1.ttl");
  const keys = wasTitle && T ? [T.key].concat((T.crumbs || []).map(c => c.key)) : null;
  trailPending = { hash: h, back: "#/" + (prev || "home"), keys,
    label: h1 ? h1.textContent.replace(/\s+/g, " ").trim().slice(0, 80) : "the title",
    prevFrom: wasTitle ? ((trail.find(e => e.hash === prev) || {}).from || null) : null,
    page: wasTitle ? null : crumbFrom(prev) };
}
/* 0.9.2: the page of a title turns into another address of the same title (from Discover to your own page, added by hand;
   from there to the library's page): it takes the old one's place, in the trail and in the browser's history, so the
   link above the title still leads to where it was opened from */
function trailMoved(key) {
  const to = "title/" + key;
  if (trailPending && trailPending.hash === current) { trailPending.hash = to; trailPending.moved = true; }
  trail.forEach(e => { if (e.hash === current) e.hash = to; });
  if (dscFrom && "title/" + dscFrom.key === current) dscFrom.key = key;   // discover.js: its "Discover › Trending"
  location.replace("#/title/" + encodeURIComponent(key));
}
function trailLeave(v, fromMenu) {
  if (fromMenu || !["person", "collection", "review"].includes(v)) trail = [];
}
function trailFrom(j) {
  if (trailPending && trailPending.hash === current) {
    const p = trailPending; trailPending = null;
    let from = p.page;
    if (p.keys) {   // from another title: the same show keeps its way back, any other title leads back to it
      const family = p.keys.includes(j.key) || (j.crumbs || []).some(c => p.keys.includes(c.key));
      from = family ? p.prevFrom : { back: p.back, label: p.label };
    }
    trail.push({ hash: current, from });
  }
  return (trail.find(e => e.hash === current) || {}).from || null;
}
/* 0.8.17: person pages are on the trail too. Title → person → a title of their filmography → back to the
   person: the person still leads back to the first title (it used to lead to the title just left, a loop). */
function trailPerson(h, prev) {
  const at = trail.findIndex(e => e.hash === h);
  if (at >= 0 && trail[at].pf) { trail = trail.slice(0, at + 1); personFromMem = Object.assign({}, trail[at].pf, { live: false }); return; }
  personRoute(true, prev);
  if (personFromMem) trail.push({ hash: h, pf: { hash: personFromMem.hash, label: personFromMem.label }, from: null });
}
