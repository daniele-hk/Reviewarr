/* ======================================================================
   CALENDAR (month, week and day)
   Loaded before app.js; uses its globals (api, esc, pref, page...) only when called.
   ====================================================================== */
"use strict";
let calMonth = null, calWeek = null, calDay = null;
function evExtra(e) {
  return [e.time, e.network, e.runtime ? (e.kind === "movie" ? Math.floor(e.runtime / 60) + " h " + String(e.runtime % 60).padStart(2, "0") + " min" : e.runtime + " min") : "",
    e.rating ? "IMDb " + e.rating : "", (e.genres || []).slice(0, 2).join(", ")].filter(Boolean).join(" · ");
}
function evFollow(e) {
  // only for what is still to come (an already followed title keeps its bell, to stop following it)
  const can = (e.kind === "movie" ? !!e.tmdb : !!(e.imdb || e.key)) && (e.followed || e.date >= isoDay(new Date()));
  return can ? followBtn({ kind: e.kind === "movie" ? "movie" : "show", tmdb: e.kind === "movie" ? e.tmdb : "", imdb: e.imdb || "", key: e.key || "", title: e.title, year: e.year || "", on: !!e.followed }, true) : "";
}
function cevHTML(e) {
  const short = e.kind === "movie" ? e.sub : (e.count > 1 ? e.sub.split(" · ").slice(0, 2).join(" · ") : e.sub.split(" · ")[0]);
  const txt = `${evFollow(e)}${e.count > 1 ? `<span class="grp">${esc(e.title)}</span>` : esc(e.title)} <small>${esc(short)}</small>`;
  const cls = `cev ${esc(e.source === "tmdb" ? "tmdb" : e.kind)}`, tip = esc(e.title + " · " + e.sub + (evExtra(e) ? " · " + evExtra(e) : ""));
  return e.key ? `<a class="${cls}" href="#/title/${encodeURIComponent(e.key)}" title="${tip}">${txt}</a>` : `<span class="${cls}" title="${tip}">${txt}</span>`;
}
/* a picture that fails tries its fallback once (calendar: library backdrop → Radarr / Sonarr picture) */
document.addEventListener("error", e => { const im = e.target; if (im && im.tagName === "IMG" && im.dataset && im.dataset.fb) { const u = im.dataset.fb; delete im.dataset.fb; im.src = u; } }, true);
function weekCard(e) {
  // the library's backdrop first; without one (not downloaded yet, or no art) the picture Radarr / Sonarr have
  const lib = e.key && !e.key.startsWith("tmdb:") ? "/api/img/" + encodeURIComponent(e.key) + "/backdrop" : "";
  const bd = lib || e.fanart || "", fb = lib && e.fanart ? e.fanart : "";
  const inner = `<div class="bd" style="${grad(e.title + "x", 120)}">${bd ? `<img loading="lazy" src="${esc(bd)}" ${fb ? `data-fb="${esc(fb)}"` : ""} alt="">` : ""}</div>
    <div class="tx"><b>${esc(e.title)}</b><small>${esc(e.sub)}</small>${evExtra(e) ? `<small>${esc(evExtra(e))}</small>` : ""}
    <div class="meta2"><span class="srcb ${esc(e.source)}">${esc(SRC_NAME[e.source] || e.source)}</span>${e.have ? '<span class="srcb have">✓ in library</span>' : ""}${evFollow(e)}</div></div>`;
  return e.key ? `<a class="wev ${esc(e.kind === "movie" ? "m" : "")}" href="#/title/${encodeURIComponent(e.key)}">${inner}</a>` : `<div class="wev ${esc(e.kind === "movie" ? "m" : "")}">${inner}</div>`;
}
/* Day view: one big card per release */
const dvKey = e => [e.kind, e.title, e.date, e.sub].join("|");
function dayCard(e) {
  const lib = e.key && !e.key.startsWith("tmdb:") ? "/api/img/" + encodeURIComponent(e.key) + "/backdrop" : "";
  const bd = lib || e.fanart || "", fb = lib && e.fanart ? e.fanart : "";
  const yt = YT_ID.test(e.trailer || "") ? e.trailer : "";
  const movie = e.kind === "movie";
  const kicker = movie ? ["Movie", (e.release || "").toLowerCase(), SRC_NAME[e.source] || e.source] : [e.count > 1 ? "New episodes" : "New episode", SRC_NAME[e.source] || e.source];
  const chips = [e.time ? `<span class="dvchip time">${esc(e.time)}</span>` : "", e.network ? `<span class="dvchip">${esc(e.network)}</span>` : "",
    e.have ? '<span class="dvchip ok">✓ in library</span>' : ""].join("");
  const meta = [e.runtime ? (movie ? Math.floor(e.runtime / 60) + " h " + String(e.runtime % 60).padStart(2, "0") + " min" : e.runtime + " min") : "",
    e.rating ? "IMDb " + e.rating : "", (e.genres || []).slice(0, 2).join(", ")].filter(Boolean).join(" · ");
  const sub = movie ? "" : `<div class="dvep">${esc(e.sub)}</div>`;
  // shows and anime: the episode's own plot when there is one (blurred, it may spoil), else the show's; never both
  const epPlot = !movie && !!e.ep_overview;
  return `<article class="dvcard ${movie ? "m" : ""}">
    <div class="dvban ${yt ? "can" : ""}" data-ev="${esc(dvKey(e))}" ${dvBanAttrs(e, yt)}>
      <div class="dvart" style="${grad(e.title + "x", 120)}">${bd ? `<img loading="lazy" src="${esc(bd)}" ${fb ? `data-fb="${esc(fb)}"` : ""} alt="">` : ""}</div>
      <div class="dvchips">${chips}</div>
    </div>
    <div class="dvinfo">
      <div class="dvkick">${esc(kicker.filter(Boolean).join(" · "))}</div>
      <h3>${esc(e.title)}${e.year ? `<small>${esc(e.year)}</small>` : ""}</h3>${sub}
      ${meta ? `<div class="dvmeta">${esc(meta)}</div>` : ""}
      ${e.overview && !epPlot ? `<p class="dvplot">${esc(e.overview)}</p>` : ""}
      ${epPlot ? `<div class="dvspoil" tabindex="0" aria-label="Episode plot, may contain spoilers"><p>${esc(e.ep_overview)}</p><span class="dvlab"><i>${ico("eye")} Episode plot · hover to read</i></span></div>` : ""}
      <div class="dvacts">${evFollow(e)}
        ${e.imdb ? `<a class="btn btn-s" href="https://www.imdb.com/title/${encodeURIComponent(e.imdb)}/" target="_blank" rel="noopener noreferrer">IMDb ↗</a>` : ""}
        ${e.key ? `<a class="btn btn-s" href="#/title/${encodeURIComponent(e.key)}">Open title</a>` : ""}</div>
    </div></article>`;
}
/* a banner that can play: the trailer id, the keyboard, the ▶ shown on hover */
function dvBanAttrs(e, yt) {
  return yt ? `data-yt="${esc(yt)}" data-alt="${esc(dvAlt(e))}" role="button" tabindex="0" aria-label="Play the trailer of ${esc(e.title)}"` : "";
}
// other trailers of the same title, tried in turn when YouTube refuses one (not available in this country, removed...)
const dvAlt = e => (e.trailer_alt || []).filter(x => YT_ID.test(x) && x !== e.trailer).slice(0, 3).join(",");
/* 0.8.17: a view or a month read for the first time takes a moment: the switch lights up at once and the
   app's "Loading" layer shows while it is read (it looked like a click that did nothing) */
async function viewCalendar(arg) {
  const inPlace = !!$("cmode");
  if (inPlace) startLoading(200);
  try { await calDraw(arg); } finally { if (inPlace) stopLoading(); }
}
let calAsked = 0;
async function calDraw(arg) {
  if (/^\d{4}-\d{2}-\d{2}$/.test(arg || "")) { setPref("calMode", "day"); calDay = parseDay(arg); }   // #/calendar/2026-11-25
  if (arg === "week") { setPref("calMode", "week"); calWeek = null; }   // 0.6.8: #/calendar/week (Your week in Reviewarr) = this week, whatever view was open
  const mode = pref("calMode", "month"), kind = pref("calKind", "all");
  const now = new Date(), today0 = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  if (!calDay || calDay < today0) calDay = new Date(today0);   // the Day view never goes back before today
  if (!calMonth) calMonth = new Date(now.getFullYear(), now.getMonth(), 1);
  if (!calWeek) { calWeek = new Date(now.getFullYear(), now.getMonth(), now.getDate()); calWeek.setDate(calWeek.getDate() - ((calWeek.getDay() + 6) % 7)); }
  let startDay, days;
  if (mode === "week") { startDay = new Date(calWeek); days = 7; }
  else if (mode === "day") { startDay = new Date(calDay); days = 31; }   // a month ahead: an empty day can point to the next release
  else { startDay = new Date(calMonth); const lead = (calMonth.getDay() + 6) % 7; startDay.setDate(1 - lead);
    days = 7 * Math.ceil((lead + new Date(calMonth.getFullYear(), calMonth.getMonth() + 1, 0).getDate()) / 7); }   // 0.9.9: only the weeks that hold a day of the month (4 to 6)
  const calUrl = "/api/calendar?start=" + isoDay(startDay) + "&days=" + days + (mode === "day" ? "&trailers=" + isoDay(calDay) : "");
  const n = ++calAsked, still = pageStill(), j = await api(calUrl);
  if (n !== calAsked || !still()) return;   // another month, or another page, was asked meanwhile
  if (notRead(j.events, j)) return;
  const events = j.events.filter(e => kind === "all" || e.kind === kind);
  const byDay = {}; events.forEach(e => { (byDay[e.date] = byDay[e.date] || []).push(e); });
  const today = isoDay(new Date()), src = j.sources || {}, reg = j.regions || {};
  // "today" is shown by the Today button lit, never next to the title (the title keeps its place, and so do the arrows)
  const lastDay = new Date(startDay); lastDay.setDate(lastDay.getDate() + (mode === "week" ? 6 : 0));
  const hasToday = mode === "day" ? isoDay(calDay) === today : mode === "week" ? isoDay(startDay) <= today && today <= isoDay(lastDay)
    : calMonth.getFullYear() === new Date().getFullYear() && calMonth.getMonth() === new Date().getMonth();
  let body, title;
  if (mode === "day") {
    const k = isoDay(calDay), evs = byDay[k] || [];
    const short = innerWidth < 820 ? "short" : "long";   // the phone: the whole date on its line
    title = calDay.toLocaleDateString(undefined, { weekday: short, day: "numeric", month: short, year: "numeric" });
    const nxt = events.find(e => e.date > k), nMovies = evs.filter(e => e.kind === "movie").length;
    const sum = [[nMovies, plural(nMovies, "movie")], [evs.length - nMovies, plural(evs.length - nMovies, "show")],
      [evs.filter(e => e.followed).length, "followed"], [evs.filter(e => e.have).length, "in your library"]]
      .filter(([n]) => n).map(([n, w]) => `<span><b>${n}</b> ${esc(w.replace(/^\d+ /, ""))}</span>`).join("");
    body = evs.length ? `<div class="dvsum">${sum}</div><div class="dvlist">${evs.map(dayCard).join("")}</div>`
      : `<div class="dvempty"><b>Nothing comes out on ${esc(calDay.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" }))}</b>
        ${nxt ? `Next release: <a href="#/calendar/${esc(nxt.date)}">${esc(parseDay(nxt.date).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "short" }))} · ${esc(nxt.title)}</a>` : '<span class="muted">Nothing else in the next 30 days.</span>'}</div>`;
  } else if (mode === "week") {
    const end = new Date(startDay); end.setDate(end.getDate() + 6);
    title = startDay.toLocaleDateString(undefined, { day: "numeric", month: "short" }) + " to " + end.toLocaleDateString(undefined, innerWidth < 820 ? { day: "numeric", month: "short" } : { day: "numeric", month: "short", year: "numeric" });
    body = `<div class="week">${[...Array(7)].map((_, i) => { const d = new Date(startDay); d.setDate(d.getDate() + i); const k = isoDay(d), evs = byDay[k] || [];
      const h = `${d.toLocaleDateString(undefined, { weekday: "short" })}<b>${d.getDate()}</b>`;
      return `<div class="wcol ${k === today ? "today" : ""}"><h5>${k >= today ? `<a href="#/calendar/${k}" title="Open this day">${h}</a>` : h}</h5>${evs.map(weekCard).join("") || '<div class="small dim">Nothing</div>'}</div>`; }).join("")}</div>`;
  } else {
    title = calMonth.toLocaleDateString(undefined, { month: "long", year: "numeric" });
    let grid = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"].map(d => `<div class="wd">${esc(d.slice(0, 3))}<span>${esc(d.slice(3))}</span></div>`).join("");
    for (let i = 0; i < days; i++) {
      const d = new Date(startDay); d.setDate(startDay.getDate() + i);
      const k = isoDay(d), evs = byDay[k] || [], shown = evs.slice(0, 4), hidden = evs.slice(4);
      const out = d.getMonth() !== calMonth.getMonth(), num = d.getDate() + (out ? " " + d.toLocaleDateString(undefined, { month: "short" }) : "");   // 0.9.9: "26 Oct", and the whole day faded (app.css)
      grid += `<div class="cd ${esc(out ? "out" : "")} ${esc(k === today ? "today" : "")}"><div class="n">${esc(num)}</div>${shown.map(cevHTML).join("")}
        ${hidden.length ? `<span class="more2" tabindex="0">+${hidden.length} more<span class="pop">${hidden.map(cevHTML).join("")}</span></span>` : ""}</div>`;
    }
    const monthEvents = events.filter(e => parseDay(e.date).getMonth() === calMonth.getMonth() && e.date >= today);
    body = `<div class="calgrid">${grid}</div><div class="calagenda panel agenda">${monthEvents.length ? agendaHTML(monthEvents) : '<div class="small muted">Nothing left this month.</div>'}</div>`;
  }
  const errs = Object.entries(j.errors || {});
  const regNote = src.radarr ? ` · cinema dates: ${reg.cinema ? esc(reg.cinema) : "original release"}, digital: ${reg.digital ? esc(reg.digital) : "original release"} <a class="score" href="#/settings/look/country">change</a>` : "";
  page.innerHTML = `<h1 class="h1">Calendar</h1><p class="sub">Movie releases from Radarr and new episodes from Sonarr${src.sonarr ? "" : src.tmdb ? " (TMDB while Sonarr is not connected)" : ""}${regNote}</p>
    ${!src.radarr && !src.sonarr && !src.tmdb ? needBox("The calendar", "arr", "Release dates and new episodes come from Radarr and Sonarr (or TMDB).") : ""}
    ${errs.map(([k, v]) => `<div class="banner"><b>${esc(SRC_NAME[k] || k)}</b><span class="muted">${esc(v)}</span>${checkBtn(k)}</div>`).join("")}
    <div class="bar"><div class="calnav"><button id="cprev" aria-label="Previous" ${mode === "day" && isoDay(calDay) <= today ? 'disabled title="Past days are not shown"' : ""}>‹</button><b class="caltitle" title="${esc(title)}">${esc(title)}</b><button id="cnext" aria-label="Next">›</button><button class="btn-g ${hasToday ? "now" : ""}" id="ctoday" ${hasToday ? 'aria-current="date" title="You are looking at today"' : ""}>Today</button></div>
      <div class="seg" id="cmode"><span data-m="month" class="${esc(mode === "month" ? "on" : "")}">Month</span><span data-m="week" class="${esc(mode === "week" ? "on" : "")}">Week</span><span data-m="day" class="${esc(mode === "day" ? "on" : "")}">Day</span></div>
      <span class="sp"></span><div class="chips" id="ckind">${[["all", "All"], ["movie", "Movies"], ["episode", "Episodes"]].map(([k, l]) => `<span class="chip ${kind === k ? "on" : ""}" data-k="${k}">${l}</span>`).join("")}</div>
      <span class="legend"><span class="srcb radarr">Radarr</span> <span class="srcb sonarr">Sonarr</span> ${src.tmdb && !src.sonarr ? '<span class="srcb tmdb">TMDB</span>' : ""}</span></div>${body}`;
  const again = () => { if (location.hash !== "#/calendar") location.hash = "#/calendar"; else viewCalendar(); };   // a #/calendar/<day> address would pin the day
  const step = n => { if (mode === "day") { calDay.setDate(calDay.getDate() + n); again(); return; }
    if (mode === "week") calWeek.setDate(calWeek.getDate() + 7 * n); else calMonth = new Date(calMonth.getFullYear(), calMonth.getMonth() + n, 1); viewCalendar(); };
  $("cprev").onclick = () => step(-1); $("cnext").onclick = () => step(1);
  $("ctoday").onclick = () => { calMonth = null; calWeek = null; calDay = null; again(); };
  const day = page.querySelector(".dvlist");
  if (day) {
    const hp = hoverPlayer(day, pref("hoverTrailers", true));
    dvFit(day);
    // trailers still being looked up (seasons, shows, anime): asked again a few seconds later, the banners that got one start playing
    let tries = 0;
    const more = async () => {
      if (!day.isConnected || tries++ > 10) return;   // about a minute: AniList answers one request every two seconds
      const k = await api(calUrl); if (!day.isConnected) return;
      (k.events || []).forEach(e => {
        if (!YT_ID.test(e.trailer || "")) return;
        const ban = [...day.querySelectorAll(".dvban:not(.can)")].find(b => b.dataset.ev === dvKey(e)); if (!ban) return;
        ban.classList.add("can"); ban.dataset.yt = e.trailer; ban.setAttribute("role", "button"); ban.tabIndex = 0;
        ban.setAttribute("aria-label", "Play the trailer of " + e.title); ban.dataset.alt = dvAlt(e);
        hp.wire(ban);
      });
      if (k.trailers_pending) setTimeout(more, 5000);
    };
    if (j.trailers_pending) setTimeout(more, 4000);
  }
  const lit = (box, el) => box.querySelectorAll(".on").forEach(x => x.classList.toggle("on", x === el)) || el.classList.add("on");
  $("cmode").onclick = e => { const m = e.target.closest("[data-m]"); if (m) { lit($("cmode"), m); setPref("calMode", m.dataset.m); again(); } };
  $("ckind").onclick = e => { const c = e.target.closest("[data-k]"); if (c) { lit($("ckind"), c); setPref("calKind", c.dataset.k); viewCalendar(); } };
}

/* every Day card has the height of its picture: a plot longer than the room left gets a fade and "More" (which opens the card) */
function dvFit(list) {
  const fit = () => list.querySelectorAll(".dvcard").forEach(card => {
    const p = card.querySelector(".dvplot"); if (!p || card.classList.contains("open")) return;
    const over = p.scrollHeight > p.clientHeight + 2;
    p.classList.toggle("clip", over);
    let m = card.querySelector(".dvmore");
    if (over && !m) {
      m = document.createElement("button"); m.type = "button"; m.className = "dvmore"; m.textContent = "More";
      m.onclick = () => { const o = card.classList.toggle("open"); m.textContent = o ? "Less" : "More"; if (!o) fit(); };
      p.after(m);
    } else if (!over && m) m.remove();
  });
  fit();
  if (list.dvRO) list.dvRO.disconnect();
  list.dvRO = new ResizeObserver(() => { if (list.isConnected) fit(); else list.dvRO.disconnect(); });
  list.dvRO.observe(list);
}
