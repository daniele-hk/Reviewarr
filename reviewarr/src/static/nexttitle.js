/* ======================================================================
   NEXT TITLE (0.9.6, mockup v117 A): on a title opened from To review or My reviews, a quiet "Next: Zodiac →" beside
   "← Go back to…" goes on to the one after it, in the order that page showed (its group, filters, search and sort).
   queue.js and myreviews.js leave their list here each time they draw it; the trail (jumpback.js) keeps the way back to
   the page, so "Go back" never leads through the titles one by one. Only in memory: a reload starts again.
   ====================================================================== */
let nextUp = null;   // { from: "queue" | "reviews", rows: [{ key, ref, name }], going: the address "Next" was pressed for }
function nextList(from, items) {
  nextUp = { from, rows: items.map(i => ({ key: i.key || "", ref: i.ref || "", name: (i.label || i.title || "").replace(/ \(\d{4}\)$/, "") })), going: null };
}
/* the title after j, or null: j was not opened from the page of the list, or it is the last one */
function nextAfter(j) {
  const back = nextUp && trailFrom(j);
  if (!back || back.back !== "#/" + nextUp.from) return null;
  const at = nextUp.rows.findIndex(r => (r.key && r.key === j.key) || (r.ref && r.ref === j.ref));
  return at >= 0 && nextUp.rows[at + 1] || null;
}
function nextTitleHTML(j) {
  const n = nextAfter(j); if (!n) return "";
  return `<a class="nxt" href="${esc(titleHref(n))}" title="${esc("Next in " + (nextUp.from === "queue" ? "To review" : "My reviews") + ": " + n.name)}">Next: <b>${esc(n.name)}</b> →</a>`;
}
document.addEventListener("click", e => {
  const a = e.target.closest && e.target.closest("a.nxt");
  if (a && nextUp && !e.ctrlKey && !e.metaKey && !e.shiftKey) nextUp.going = decodeURIComponent(a.getAttribute("href").replace(/^#\//, ""));
});
/* from trailEnter: true when the page being opened is the one "Next" was pressed for */
function nextTaken(h) {
  if (!nextUp || nextUp.going !== h) return false;
  nextUp.going = null;
  return true;
}
