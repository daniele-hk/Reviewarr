/* ======================================================================
   TITLE PAGE › MARK WATCHED (0.8.13): Mark watched / Mark unwatched on every server the user linked
   that allows it (Plex, Jellyfin, Emby, Silo), always with the user's own link. What the button says when
   pointed at tells where it goes and why a server is skipped; a line under the buttons only when it cannot be pressed (0.9.6). j.mark = { watched, targets: [{server, name, ok, why}] } (/api/item).
   ====================================================================== */
const joinNames = names => names.length < 2 ? names.join("") : names.slice(0, -1).join(", ") + " and " + names[names.length - 1];
function markBtnHTML(j) {
  const m = j.mark; if (!m || !(m.targets || []).length) return "";
  const can = m.targets.some(t => t.ok);
  const label = m.watched ? "Mark unwatched" : m.local ? "Mark watched in Reviewarr" : "Mark watched";   // 0.8.14: shorter
  return `<button class="btn${esc(m.watched ? " on" : "")}" id="markw" ${esc(can || m.local ? "" : "disabled")} title="${esc(markWhere(m))}">` + (m.watched ? '<span class="tk">✓</span><span class="sep"> · </span>' : "") + `${esc(label)}</button>`;   // 0.8.15: the tick only when watched
}
function markWhere(m) {
  if (m.local) return "Only in Reviewarr: the servers are not changed (Settings › Reviews).";   // 0.8.14
  const ok = m.targets.filter(t => t.ok).map(t => t.name), no = m.targets.filter(t => !t.ok);
  const head = ok.length ? (m.watched ? "Marks it unwatched" : "Marks it watched") + " on " + joinNames(ok) + "." : "";
  // servers skipped for the same reason are named together: "Not on Emby and Jellyfin: this title is not there."
  const why = {}; no.forEach(t => { (why[t.why] = why[t.why] || []).push(t.name); });
  const rest = Object.entries(why).map(([w, names]) => "Not on " + joinNames(names) + ": " + w + ".").join(" ");
  return [head, rest].filter(Boolean).join(" ");
}
/* no server can be changed: the reason, in sight also where nothing can be pointed at (phone) */
function markLineHTML(j) {
  const m = j.mark; if (!m || !(m.targets || []).length || m.local || m.targets.some(t => t.ok)) return "";
  return `<div class="markline small muted">${esc(markWhere(m))}</div>`;
}
document.addEventListener("click", async e => {
  const b = e.target.closest("#markw"); if (!b || typeof T === "undefined" || !T || !T.mark) return;
  const watched = !T.mark.watched;
  b.disabled = true;
  const t = T, still = pageStill();
  const r = await api("/api/watchmark", { key: T.key, watched });
  b.disabled = false;
  if (!r.ok) { toast(r.msg || "Could not mark it", true); return; }
  const done = r.results.filter(x => x.ok).map(x => x.name), bad = r.results.filter(x => !x.ok && x.msg);
  if (done.length) toast((watched ? "Marked watched " : "Marked unwatched ") + (done.join("") === "Reviewarr" ? "in Reviewarr" : "on " + joinNames(done)) + (bad.length ? " · " + bad.map(x => x.name + ": " + x.msg).join(" · ") : ""), !!bad.length);
  else toast(bad.map(x => x.name + ": " + x.msg).join(" · ") || "Nothing was changed", true);
  if (done.length) refreshQueueCount();   // app.js
  if (!done.length || !still()) return;   // another page is open now
  if (titleBusy()) { t.mark.watched = watched; if (b.isConnected) b.outerHTML = markBtnHTML(t); return; }   // the editor stays open: only the button changes
  route();   // not soft: a soft route never redraws a title page (the button becomes Mark unwatched)
});
