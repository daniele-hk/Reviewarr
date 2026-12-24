/* ======================================================================
   TITLE PAGE › MARK WATCHED (0.8.13): Mark watched / Mark unwatched on every server the user linked
   that allows it (Plex, Jellyfin, Emby, Silo), always with the user's own link. The line under the buttons says
   where it goes and why a server is skipped. j.mark = { watched, targets: [{server, name, ok, why}] } (/api/item).
   ====================================================================== */
const joinNames = names => names.length < 2 ? names.join("") : names.slice(0, -1).join(", ") + " and " + names[names.length - 1];
function markBtnHTML(j) {
  const m = j.mark; if (!m || !(m.targets || []).length) return "";
  const can = m.targets.some(t => t.ok);
  const where = m.local ? "in Reviewarr only" : "on the servers";   // 0.8.14: the switch of Settings › Reviews
  const label = m.watched ? "Mark unwatched" : m.local ? "Mark watched in Reviewarr" : "Mark watched";   // 0.8.14: shorter
  return `<button class="btn${esc(m.watched ? " on" : "")}" id="markw" ${esc(can || m.local ? "" : "disabled")} title="${esc((m.watched ? "Mark it unwatched " : "Mark it watched ") + where)}">` + (m.watched ? '<span class="tk">✓</span><span class="sep"> · </span>' : "") + `${esc(label)}</button>`;   // 0.8.15: the tick only when watched
}
function markLineHTML(j) {
  const m = j.mark; if (!m || !(m.targets || []).length) return "";
  if (m.local) return `<div class="markline small muted">${esc("Only in Reviewarr: the servers are not changed (Settings › Reviews).")}</div>`;
  const ok = m.targets.filter(t => t.ok).map(t => t.name), no = m.targets.filter(t => !t.ok);
  const head = ok.length ? (m.watched ? "Marks it unwatched" : "Marks it watched") + " on " + joinNames(ok) + "." : "";
  // servers skipped for the same reason are named together: "Not on Emby and Jellyfin: this title is not there."
  const why = {}; no.forEach(t => { (why[t.why] = why[t.why] || []).push(t.name); });
  const rest = Object.entries(why).map(([w, names]) => "Not on " + joinNames(names) + ": " + w + ".").join(" ");
  return head || rest ? `<div class="markline small muted">${esc([head, rest].filter(Boolean).join(" "))}</div>` : "";
}
document.addEventListener("click", async e => {
  const b = e.target.closest("#markw"); if (!b || typeof T === "undefined" || !T || !T.mark) return;
  const watched = !T.mark.watched;
  b.disabled = true;
  const r = await api("/api/watchmark", { key: T.key, watched });
  b.disabled = false;
  if (!r.ok) { toast(r.msg || "Could not mark it", true); return; }
  const done = r.results.filter(x => x.ok).map(x => x.name), bad = r.results.filter(x => !x.ok && x.msg);
  if (done.length) toast((watched ? "Marked watched " : "Marked unwatched ") + (done.join("") === "Reviewarr" ? "in Reviewarr" : "on " + joinNames(done)) + (bad.length ? " · " + bad.map(x => x.name + ": " + x.msg).join(" · ") : ""), !!bad.length);
  else toast(bad.map(x => x.name + ": " + x.msg).join(" · ") || "Nothing was changed", true);
  if (done.length) refreshQueueCount();   // app.js
  if (done.length) route();   // not soft: a soft route never redraws a title page (the button becomes Mark unwatched)
});
