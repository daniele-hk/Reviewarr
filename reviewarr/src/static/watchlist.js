/* ======================================================================
   TITLE PAGE › WATCHLIST (0.8.14; was the Silo badge of 0.8.13): one button, "☆ Add to watchlist" /
   "★ On your watchlist", for every user, on the watchlists of the servers they linked that keep one (Silo with their
   own key, Plex on their own plex.tv account). The page never waits for the servers: the state comes after it shows.
   T.watchlist = [{server, name, ok, why}] (/api/item); /api/watchlist gives {on, where, targets}.
   Uses app.js helpers at call time (api, esc, toast, joinNames from markwatched.js).
   ====================================================================== */
function wlTip(st) {
  const ok = st.targets.filter(t => t.ok).map(t => t.name), no = st.targets.filter(t => !t.ok);
  const why = no.map(t => t.name + ": " + t.why).join(" · ");
  if (st.on) return "On your watchlist on " + joinNames(st.where) + ". A click removes it" + (st.where.length > 1 ? " from " + (st.where.length === 2 ? "both" : "all of them") : "") + "." + (why ? " " + why : "");
  return (ok.length ? "Adds it to your watchlist on " + joinNames(ok) + "." : "") + (why ? " " + why : "");
}
function wlPaint(b, st) {
  b.classList.toggle("on", !!st.on);
  b.innerHTML = `<span class="st">${esc(st.on ? "★" : "☆")}</span>${esc(st.on ? "On your watchlist" : "Add to watchlist")}`;
  b.title = wlTip(st);
  b.disabled = !st.on && !st.targets.some(t => t.ok);
}
async function watchlistButton(j) {
  if (!j || !(j.watchlist || []).length) return;
  const meta = document.querySelector(".hero .meta"); if (!meta || meta.querySelector(".wlbtn")) return;
  const key = j.key, b = document.createElement("button");
  b.type = "button"; b.className = "chip wlbtn";
  const status = [...meta.children].find(x => !x.classList.contains("g"));
  if (status) status.after(b); else meta.append(b);
  let st = { on: false, where: [], targets: j.watchlist };
  wlPaint(b, st);
  const r = await api("/api/watchlist?key=" + encodeURIComponent(key));
  if (typeof T === "undefined" || !T || T.key !== key || !b.isConnected) return;
  if (r.ok && r.targets && r.targets.length) { st = r; wlPaint(b, st); }
  b.onclick = async () => {
    const on = !st.on;
    b.disabled = true;
    const res = await api("/api/watchlist", { key, on });
    if (!res.ok) { toast(res.msg || "Not changed", true); wlPaint(b, st); return; }
    const done = res.results.filter(x => x.ok).map(x => x.name), bad = res.results.filter(x => !x.ok);
    if (done.length) toast((on ? "Added to your watchlist on " : "Removed from your watchlist on ") + joinNames(done) + (bad.length ? " · " + bad.map(x => x.name + ": " + x.msg).join(" · ") : ""), !!bad.length);
    else toast(bad.map(x => x.name + ": " + x.msg).join(" · ") || "Nothing was changed", true);
    const again = await api("/api/watchlist?key=" + encodeURIComponent(key));
    if (again.ok && again.targets) st = again; else if (done.length) st = { on, where: on ? done : [], targets: st.targets };
    if (b.isConnected) wlPaint(b, st);
  };
}
