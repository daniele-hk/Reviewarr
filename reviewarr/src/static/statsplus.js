/* ======================================================================
   STATS: WHICH SERVER (0.8.10). With Tracearr as the viewing history and more than one media server, one line at the
   bottom of "Your watching habits" says how your plays split between them (Plex, Jellyfin, Emby). No card of its own,
   so the dashboard grid stays as it is. Nothing shown without that data (Tautulli does not send it).
   ====================================================================== */
function statsServersLine(s) {
  const rows = s.servers || [];
  if (rows.length < 2) return "";
  return `<div class="small muted srvline">On your servers: ${rows.map(r => `<b>${esc(r.name)}</b> ${esc(r.pct ? r.pct + "%" : "<1%")}`).join(" · ")}</div>`;
}

/* ======================================================================
   YOUR WATCHING HABITS, THE BOTTOM (moved out of app.js in 0.8.10): Days of the week as seven bars
   side by side on the left, and on the right How you finish (Tracearr: in one go, in several sittings, left
   unfinished) or, without Tracearr, Hour by hour. Without either, Days of the week takes the whole width.
   ====================================================================== */
function habitBars(hb) {
  const wk = hb.week || [], wmax = Math.max(1, ...wk);
  if (!wk.some(Boolean)) return "";
  const days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], best = wk.indexOf(Math.max(...wk));
  const week = `<div><div class="hbl">Days of the week</div><div class="hbdays">${wk.map((n, i) => `<div class="${i === best ? "hbtop" : ""}" title="${esc(days[i])}: ${esc(n)} plays"><i style="height:${Math.round(8 + 52 * n / wmax)}px"></i><span>${esc(days[i][0])}</span></div>`).join("")}</div></div>`;
  const right = hb.finish ? habitFinish(hb.finish) : (hb.hours || []).length ? habitHours(hb.hours) : "";
  return `<div class="hbw ${esc(right ? "hb2" : "")}">${week}${right}</div>`;
}
function habitFinish(f) {
  const part = (cls, n, l) => `<em class="${esc(cls)}"></em><span>${esc(l)}</span><b>${esc(n)}%</b>`;
  return `<div><div class="hbl">How you finish</div><div class="hbfin"><i class="f1" style="flex:${esc(f.one_pct || 0)}"></i><i class="f2" style="flex:${esc(f.many_pct || 0)}"></i><i class="f3" style="flex:${esc(f.left_pct || 0)}"></i></div>
    <div class="hbfinl" title="Movies and episodes you started in this period">${part("f1", f.one_pct, "In one go")}${part("f2", f.many_pct, "In 2 or more sittings")}${part("f3", f.left_pct, "Left unfinished")}</div></div>`;
}
function habitHours(h) {
  const max = Math.max(1, ...h), best = h.indexOf(Math.max(...h));
  return `<div><div class="hbl">Hour by hour</div><div class="hbhours" style="height:60px">${h.map((n, i) => `<i class="${esc(i === best ? "hbtop" : "")}" style="height:${esc(Math.max(2, Math.round(60 * n / max)))}px" title="${esc(i)}:00 · ${esc(n)} plays"></i>`).join("")}</div>
    <div class="small muted" style="display:flex;justify-content:space-between;margin-top:4px"><span>0</span><span>6</span><span>12</span><span>18</span><span>23</span></div></div>`;
}

/* ======================================================================
   STATS › LOWEST RATED (moved out of app.js in 0.8.11): still while they fit, then the next ones flip in from left
   to right, as many as Top rated shows above it. 0.8.11: rebuilt when the width changes (a browser tab
   moved from a 32" to a 42" screen kept the short row until a reload).
   ====================================================================== */
/* ======================================================================
   STATS › HOT TAKES (moved out of app.js in 0.8.16): the top one fades out, the next one fades in at the bottom.
   Under the mouse it stops, and arrows (the same as the rows', turned upright) move one take up or down.
   ====================================================================== */
function wireTakes(s) {
  const tw = $("takes"), all = s.hot_takes || [];
  if (!tw || all.length <= 6) return;
  const list = tw.querySelector(".takelist"), N = all.length;
  let start = 0, paused = false, busy = false;
  const take = i => takeHTML(all[((i % N) + N) % N]).replace('class="take"', 'class="take in"');
  const step = d => {
    if (busy) return;
    busy = true;
    if (d > 0) {   // the next one in at the bottom, the top one out
      const first = list.firstElementChild, h = first.offsetHeight;
      list.insertAdjacentHTML("beforeend", take(start + 6));
      const added = list.lastElementChild;
      first.classList.add("out");
      list.style.transition = "transform .9s ease"; list.style.transform = `translateY(-${h}px)`;
      requestAnimationFrame(() => requestAnimationFrame(() => added.classList.remove("in")));
      setTimeout(() => { list.style.transition = "none"; first.remove(); list.style.transform = "none"; start++; busy = false; }, 950);
    } else {   // the one before in at the top, the bottom one out
      list.insertAdjacentHTML("afterbegin", take(start - 1));
      const added = list.firstElementChild, last = list.lastElementChild, h = added.offsetHeight;
      list.style.transition = "none"; list.style.transform = `translateY(-${h}px)`;
      last.classList.add("out");
      requestAnimationFrame(() => requestAnimationFrame(() => { added.classList.remove("in"); list.style.transition = "transform .9s ease"; list.style.transform = "none"; }));
      setTimeout(() => { list.style.transition = "none"; last.remove(); start--; busy = false; }, 950);
    }
  };
  tw.classList.add("tkwrap");
  tw.insertAdjacentHTML("beforeend", '<button type="button" class="tkarr u" data-tk="-1" aria-label="Previous take">‹</button><button type="button" class="tkarr d" data-tk="1" aria-label="Next take">›</button>');
  tw.querySelectorAll("[data-tk]").forEach(b => { b.onclick = e => { e.stopPropagation(); step(Number(b.dataset.tk)); }; });
  tw.onmouseenter = () => { paused = true; }; tw.onmouseleave = () => { paused = false; };
  statTimers.push(setInterval(() => { if (!paused && !document.hidden) step(1); }, 6500));
}

let lowTimer = 0, lowResize = null;
function wireLowest(s, page) {
  const lg = $("lowg"); if (!lg) return;
  // as many whole covers as the row holds, then a third of the next one cut at the edge (0.8.17: the covers stretch by a
  // few pixels so the cut is always seen; with fixed 112 px it could land on a gap or show the next cover whole)
  const PEEK = 0.32, GAP = 12;
  const fitNow = () => { const w = lg.clientWidth; let n = Math.max(2, Math.round((w + GAP) / (112 + GAP) - PEEK));
    // a list that just fills the row still shows the cut cover, so it reads as more to come
    // (one cover fewer, and most of the next one shown, so the covers keep their size)
    exact = s.lowest.length === n && n > 2; return exact ? n - 1 : n; };
  let exact = false;
  const colW = n => { const p = exact ? 0.85 : PEEK; return Math.max(80, (lg.clientWidth - n * GAP) / (n + p)); };
  let fit = 0;
  const build = () => {
    clearInterval(lowTimer);
    const old = lg.closest(".lowwrap"); if (old) { old.before(lg); old.remove(); }   // a new page count: start again
    fit = fitNow();
    const pages = []; for (let i = 0; i < s.lowest.length; i += fit) pages.push(s.lowest.slice(i, i + fit));
    const lastPg = pages[pages.length - 1]; if (pages.length > 1 && lastPg.length < fit) lastPg.push(...s.lowest.slice(0, fit - lastPg.length));
    const cardOf = t => card(Object.assign({ level: "movie" }, t, { my_rating: null }), "your " + fmtN(t.score), { noRating: true });
    let pg = 0, paused = false;
    // 0.8.16: with more to come, the first cover of the next page starts at the edge, cut, as in Top rated
    const view = k => pages.length > 1 ? pages[k].concat([pages[(k + 1) % pages.length][0]]) : pages[k];
    lg.classList.toggle("peek", pages.length > 1);
    lg.style.setProperty("--lw", pages.length > 1 ? colW(fit).toFixed(1) + "px" : "112px");
    lg.innerHTML = view(0).map(t => `<div class="lowc">${cardOf(t)}</div>`).join("");
    // still under the mouse; ‹ › turn the page by hand, like Top rated
    if (pages.length > 1) {
      const box = document.createElement("div"); box.className = "rowwrap lowwrap";
      lg.before(box); box.append(lg);
      box.insertAdjacentHTML("afterbegin", '<button class="arr l lowarr" data-d="-1" aria-label="Previous">‹</button>');
      box.insertAdjacentHTML("beforeend", '<button class="arr r lowarr" data-d="1" aria-label="Next">›</button>');
    }
    const hold = lg.closest(".lowwrap") || lg;
    hold.onmouseenter = () => { paused = true; }; hold.onmouseleave = () => { paused = false; };
    hold.querySelectorAll(".lowarr").forEach(b => { b.onclick = () => turn(Number(b.dataset.d)); });
    if (pages.length > 1) { lowTimer = setInterval(() => { if (!paused && !document.hidden) turn(1); }, 9000); statTimers.push(lowTimer); }
    function turn(d) {
      pg = (pg + d + pages.length) % pages.length;
      const page2 = view(pg);
      for (let i = 0; i < page2.length; i++) {
        setTimeout(() => {
          let el = lg.children[i];
          if (!el) { if (!page2[i]) return; lg.insertAdjacentHTML("beforeend", '<div class="lowc"></div>'); el = lg.children[i]; }
          el.classList.add("flip");
          setTimeout(() => { el.innerHTML = page2[i] ? cardOf(page2[i]) : ""; el.classList.toggle("empty", !page2[i]); el.classList.remove("flip"); }, 300);
        }, i * 140);
      }
    }
  };
  build();
  // 0.8.17: watch the box itself, not the window: the stats page settles its widths after the first paint (scrollbar,
  // columns), and a row counted while the box was wider showed every cover whole, with no cut one at the edge
  if (lowResize) lowResize.disconnect();
  const box = lg.closest(".panel") || lg.parentElement;
  let t = 0;
  lowResize = new ResizeObserver(() => { clearTimeout(t); t = setTimeout(() => {
    if (!lg.isConnected) { lowResize.disconnect(); return; }
    if (fitNow() !== fit) build();
  }, 150); });
  lowResize.observe(box);
}

/* your people: the top three on a podium, the next three below */
function podiumHTML(list) {
  const photo = p => `<span class="pph" style="${grad(p.name + " bd", 140)}"><span>${esc(p.name.slice(0, 1))}</span><img loading="lazy" src="/api/person-img?name=${encodeURIComponent(p.name)}" alt=""></span>`;
  const top = list.slice(0, 3), order = top.length === 3 ? [1, 0, 2] : top.length === 2 ? [1, 0] : [0];
  const step = (p, rank) => `<a class="pstep r${rank}" href="#/person/${encodeURIComponent(p.name)}" title="${esc(p.name + (p.best ? " · your favourite: " + p.best : ""))}">${photo(p)}
      <b>${esc(p.name)}</b><small>${plural(p.n, "title")}</small><span class="blk">${rank}</span></a>`;
  return `<div class="podium">${order.map(i => step(top[i], i + 1)).join("")}</div>
    ${list.length > 3 ? `<div class="prest">${list.slice(3, 6).map((p, i) => `<a href="#/person/${encodeURIComponent(p.name)}"><span><i>${i + 4}</i>${esc(p.name)}</span><small>${plural(p.n, "title")}</small></a>`).join("")}</div>` : ""}`;
}
/* 0.9.0: Directors / Actors draws this box only: the rest of the page (the curiosities of About you) stays as it is */
function peopleBox(s) {
  const box = $("ppl"); if (!box) return;
  const people = s.people || { Director: [], Actor: [] }, prole = pref("peopleRole", "Director");
  box.innerHTML = `<div class="row" style="justify-content:space-between"><h3 style="margin:0">Your people</h3><div class="chips" id="prole"><span class="chip ${prole === "Director" ? "on" : ""}" data-r="Director">Directors</span><span class="chip ${prole === "Actor" ? "on" : ""}" data-r="Actor">Actors</span></div></div>
     <div class="small muted" style="margin:6px 0">The ${prole === "Director" ? "directors" : "actors"} you watched the most. Open one to see all their titles in your library.</div>
     ${(people[prole] || []).length ? podiumHTML(people[prole]) : '<div class="small muted">Appears once you have watched at least two titles by the same person (scan again after updating).</div>'}`;
  $("prole").onclick = e => { const c = e.target.closest("[data-r]"); if (c && c.dataset.r !== prole) { setPref("peopleRole", c.dataset.r); peopleBox(s); } };
}
