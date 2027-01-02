/* ======================================================================
   HOME › COMING UP (moved out of app.js in 0.9.9): the seven days, the rows of the day picked and their arrows.
   Home opens at once with what the server has kept; when that is nothing, or old (after an update), this box alone asks
   for the rest, which can wait for Radarr, Sonarr and TMDB.
   Uses app.js helpers at call time (esc, pref, poster, pageApi, isoDay, parseDay, plural...), so it loads before app.js.
   ====================================================================== */
function comingRow(e) {
  const today = isoDay(new Date()), tom = isoDay(new Date(Date.now() + 86400000));
  const day = e.date === today ? "Today" : e.date === tom ? "Tomorrow" : parseDay(e.date).toLocaleDateString(undefined, { weekday: "short", day: "numeric" });
  const extra = [e.network, e.runtime ? (e.kind === "movie" ? Math.floor(e.runtime / 60) + " h " + String(e.runtime % 60).padStart(2, "0") + " min" : e.runtime + " min") : "", e.rating ? "IMDb " + e.rating : ""].filter(Boolean).join(" · ");
  const behind = e.behind == null ? "" : e.behind === 0 ? '<span class="upto ok" title="You have seen every episode out so far">✓ up to date</span>'
    : `<span class="upto" title="Episodes out that you have not seen yet">${plural(e.behind, "episode")} behind</span>`;
  // movies have a date, not an hour: the time column says which release it is
  const rel = e.kind === "movie" ? (/digital/i.test(e.sub || "") ? "Digital" : /physical/i.test(e.sub || "") ? "Physical" : /cinema|theat/i.test(e.sub || "") ? "Cinema" : "") : "";
  const tm = !e.time && rel ? `<div class="tm mv">${rel}<small>${esc(day)}</small></div>` : `<div class="tm">${esc(e.time || "—")}<small>${esc(day)}</small></div>`;
  const inner = `${tm}${poster(e.poster, e.title)}<div style="min-width:0"><b>${esc(e.title)}</b><small>${esc(e.sub)}${extra ? " · " + esc(extra) : ""}</small></div><span class="upc">${behind}</span><span class="srcb ${esc(e.have ? "have" : e.source)}">${e.have ? "✓ in library" : esc(SRC_NAME[e.source] || e.source)}</span><span class="upb">${evFollow(e).replace('fbell sm', 'fbell sm md')}</span>`;
  return e.key ? `<a class="up2" href="#/title/${encodeURIComponent(e.key)}">${inner}</a>` : `<div class="up2">${inner}</div>`;
}
/* a soft, controlled scroll (about 0.4 s, easing out); it always ends exactly on the target */
function glide(box, to) {
  const from = box.scrollTop, t0 = performance.now(), dur = 380, id = (box._g = (box._g || 0) + 1);
  const step = now => {
    if (box._g !== id) return;
    const k = Math.min(1, (now - t0) / dur);
    box.scrollTop = from + (to - from) * (1 - Math.pow(1 - k, 3));
    if (k < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
  setTimeout(() => { if (box._g === id) { box.scrollTop = to; box.dispatchEvent(new Event("scroll")); } }, dur + 120);
}
/* Coming up: a window as tall as Recently reviewed; the arrows slide one row at a time */
function wireUpList() {
  const box = $("uplist"), bar = $("uparr"); if (!box || !bar) return;
  const rows = [...box.children];
  const update = () => {
    if (!box.isConnected) return;   // the page was left while this was waiting
    const below = rows.filter(r => r.offsetTop + r.offsetHeight > box.scrollTop + box.clientHeight + 2).length;
    const above = rows.filter(r => r.offsetTop < box.scrollTop - 2).length;
    bar.hidden = box.scrollHeight <= box.clientHeight + 2;
    bar.children[0].disabled = !above; bar.children[2].disabled = !below;
    $("upmore").textContent = below ? below + " more" : above ? "end of the list" : "";
  };
  bar.onclick = e => {
    const b = e.target.closest("[data-d]"); if (!b) return;
    const d = Number(b.dataset.d), top = box.scrollTop;
    // the next row that is not fully in view (down), or the last row above the window (up)
    const r = d > 0 ? rows.find(x => x.offsetTop > top + 2) : [...rows].reverse().find(x => x.offsetTop < top - 2);
    if (r) glide(box, r.offsetTop);
  };
  box.onscroll = () => { clearTimeout(box._t); box._t = setTimeout(update, 80); };
  box.addEventListener("wheel", e => {   // the wheel moves one row too; at either end the page scrolls as usual
    const btn = bar.children[e.deltaY > 0 ? 2 : 0];
    if (bar.hidden || btn.disabled) return;
    e.preventDefault();
    if (Date.now() - (box._w || 0) > 350) { box._w = Date.now(); btn.click(); }
  }, { passive: false });
  update(); setTimeout(update, 120);   // once now, once after pictures and fonts settle
}
/* a day with nothing (0.9.9): a sentence picked by the date, so a day keeps its own and the days around it, the same weekday
   of the next week too, have another. [for today, for another day] */
const QUIET = [["The couch is free tonight", "The couch is free that evening"], ["Even the shows need a day off"], ["No spoilers possible today", "No spoilers possible that day"],
  ["A good day for that film you keep putting off"], ["Your watchlist sees its chance"], ["Nothing new. The classics are not offended"], ["Plot twist: nothing happens"],
  ["The remote gets some rest"], ["All the popcorn, none of the premieres"]];
const quietLine = (day, today) => { const q = QUIET[Math.round(Date.parse(day + "T12:00:00Z") / 86400000 - .5) * 4 % QUIET.length]; return (!today && q[1]) || q[0]; };
const SOFA = '<svg viewBox="0 0 120 70" aria-hidden="true"><path d="M26 34V20a9 9 0 0 1 9-9h50a9 9 0 0 1 9 9v14M60 11v27M26 46v-5a8 8 0 1 0-12 7v8a4 4 0 0 0 4 4h84a4 4 0 0 0 4-4v-8a8 8 0 1 0-12-7v5zM26 60v5M94 60v5"/></svg>';
function quietHTML(days, pool, onlyF) {
  const today = homeDay === days[0], name = d => parseDay(d).toLocaleDateString(undefined, { weekday: "long" }) + " " + parseDay(d).getDate();
  const next = days.find(d => d > homeDay && pool.some(e => e.date === d)), n = next ? pool.filter(e => e.date === next).length : 0;
  return `<div class="quiet">${SOFA}<b>${esc(quietLine(homeDay, today))}</b><span>${esc((onlyF ? "Nothing you follow comes out " : "Nothing new comes out ") + (today ? "today" : "on " + name(homeDay)) + ".")}</span>${next
    ? `<button type="button" class="btn-s" data-next="${esc(next)}">${esc("Next: " + name(next) + " · " + plural(n, "title"))} →</button>` : ""}</div>`;
}
let homeDay = "";   // reset at every full load, so the page always opens on today
function comingHTML(j) {
  const src = j.calendar_sources, anySrc = src.radarr || src.sonarr || src.tmdb;
  const onlyF = pref("comingFollowed", false);
  let h = `<div class="h2">Coming up<span class="chip ${esc(onlyF ? "on" : "")}" id="conly" style="margin-left:12px;font-size:11.5px;font-weight:500">Only followed</span><a class="more" href="#/calendar">Calendar →</a></div>`;
  if (!anySrc) h += needBox("Coming up", "arr", "New episodes and movie releases come from there.");
  else {
    const days = [...Array(7)].map((_, i) => { const d = new Date(); d.setDate(d.getDate() + i); return isoDay(d); });
    if (!days.includes(homeDay)) homeDay = days[0];   // a day is always picked: today when the page opens
    const pool = j.coming.filter(e => !onlyF || e.followed);
    const evs = pool.filter(e => e.date === homeDay);
    h += `<div class="panel cpanel"><div class="daystrip" id="dstrip">${days.map((d, i) => { const de = pool.filter(e => e.date === d), dt = parseDay(d);
      return `<div data-d="${d}" class="${homeDay === d ? "on" : ""}"><small>${i ? dt.toLocaleDateString(undefined, { weekday: "short" }) : "Today"}</small><b>${dt.getDate()}</b><div class="dots">${de.slice(0, 5).map(e => `<i class="${e.kind === "movie" ? "m" : ""}"></i>`).join("")}</div></div>`; }).join("")}</div>
      ${evs.length ? `<div class="upwin"><div class="uplist" id="uplist">${evs.map(comingRow).join("")}</div></div><div class="uparr" id="uparr" hidden><button data-d="-1" aria-label="Previous">▲</button><em id="upmore"></em><button data-d="1" aria-label="Next">▼</button></div>`
        : j.coming_later ? '<div class="small muted" style="padding:10px 2px"><span class="spin"></span> <span id="comingwait">Reading the calendar…</span></div></div>'
        : quietHTML(days, pool, onlyF)}</div>`;
  }
  return h;
}
function comingWire(j) {
  const draw = () => { const b = $("comingbox"); if (!b) return; b.innerHTML = comingHTML(j); wire(); };
  const wire = () => {
    wireUpList();
    if ($("conly")) $("conly").onclick = () => { setPref("comingFollowed", !pref("comingFollowed", false)); draw(); };
    if ($("dstrip")) $("dstrip").onclick = e => { const d = e.target.closest("[data-d]"); if (!d || homeDay === d.dataset.d) return; homeDay = d.dataset.d; draw(); };
    const next = document.querySelector("#comingbox [data-next]");
    if (next) next.onclick = () => { homeDay = next.dataset.next; draw(); };
  };
  wire();
  if (!j.coming_later) return;
  const box = $("comingbox");
  setTimeout(() => { if (j.coming_later && $("comingbox") === box && $("comingwait")) $("comingwait").textContent = "Waiting for Radarr and Sonarr. Right after a start they can take a few seconds."; }, 3000);
  pageApi("/api/home/coming").then(r => {
    j.coming_later = false;
    if (r.coming) j.coming = r.coming;
    if ($("comingbox") === box) draw();   // Home was not drawn again meanwhile
  });
}
