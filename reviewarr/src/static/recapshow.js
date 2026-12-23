/* THE YEAR IN REVIEW (0.9.1): the pages, full screen, one at a time (arrows, swipe, the bars at the top). Each one takes
   its shape from the cinema. recap.py says what every page holds; a page without data is not there. */
"use strict";
window.RC = window.RC || {};
(() => {
const ICON = d => `<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="${esc(d)}"/></svg>`;   // drawn, so it stands in the middle (a letter follows its font)
const NUM = n => Number(n || 0).toLocaleString("en");
const MN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
let D = null, H = null, P = null, list = [], cur = 0, box = null, S = null;   // S: what the user did here (the guess, the envelopes, the quote, the choices of the picture)
const kept = {};   // the place in each year, for coming back from a title

/* a poster: its picture over a plain one with the title, which shows when there is none */
const pic = (x, cls) => `<span class="rc-p ${esc(cls || "")}" style="${esc(grad(x.title || "?"))}"><b>${esc(x.title)}</b>${x.img ? `<img src="${esc(x.img)}" alt="">` : ""}</span>`;
const link = (x, html, cls) => x.key ? `<a class="${esc(cls || "")}" href="#/title/${esc(encodeURIComponent(x.key))}" title="${esc(x.title)}">${html}</a>` : `<span class="${esc(cls || "")}" title="${esc(x.title)}">${html}</span>`;

/* ---------- the pages: [name, dark bars, html] ---------- */
const PAGES = {
  opening: () => { const o = P.opening, n = list.filter(x => x !== "house" && x !== "totals").length, more = o.before && o.hours !== o.before ? `, ${esc(NUM(Math.abs(o.hours - o.before)))} ${esc(o.hours > o.before ? "more" : "fewer")} than in ${esc(D.year - 1)}` : "";
    const rows = [[o.hours, "hours on screen", more], [o.daily, "a day, on average", ""], [o.movies, o.movies === 1 ? "movie" : "movies", ""], [o.episodes, (o.episodes === 1 ? "episode" : "episodes") + " of " + plural(o.shows, "show"), ""], [o.reviews, (o.reviews === 1 ? "review" : "reviews") + " written", ""]].filter(r => r[0]);
    return `<div class="two">${o.mix == null ? `<div class="leader">${esc(D.year)}</div>` : `<div><div class="leader mix" style="--m:${esc(o.mix)}%"><span>${esc(D.year)}</span></div><div class="mixl"><span><i></i>Movies ${esc(o.mix)}%</span><span><i></i>Episodes ${esc(100 - o.mix)}%</span></div></div>`}<div><h2>Your year,<br>in ${esc(n)} scenes</h2><div class="nums">${rows.map(r => `<div><b>${esc(typeof r[0] === "string" ? r[0] : NUM(r[0]))}</b><span>${esc(r[1])}${r[2]}</span></div>`).join("")}</div>
      ${D.early ? '<p class="early">Preview for admins: it opens for everyone on 25 December.</p>' : ""}${D.years.length > 1 ? `<div class="ys">${D.years.map(y => y === D.year ? `<b>${esc(y)}</b>` : `<a href="#/recap/${esc(y)}">${esc(y)}</a>`).join("")}</div>` : ""}</div></div>`; },
  top: () => { const t = P.top;
    if (t.picks.length && S.guess == null) return `<h2>Which one kept you<br>on the sofa the longest?</h2><p class="rc-lead">Take a guess before the lights go down.</p><div class="guess">${t.picks.map((x, i) => `<button type="button" data-g="${esc(i)}" aria-label="${esc(x.title)}">${pic(x)}</button>`).join("")}</div>`;
    const g = t.picks[S.guess], yes = g && g.place === "first";
    return `<div class="marq ${esc(t.title.length > 22 ? "long" : "")}"><small>Now showing, all year long</small><b>${esc(t.title)}</b></div><div class="under">${link(t, pic(t))}<div>${g ? `<p class="rc-lead"><b>${yes ? "You knew it." : "Not " + esc(g.title) + ": that came " + esc(g.place) + "."}</b></p>` : ""}<p class="rc-lead">${esc(t.line)}</p></div></div>`; },
  months: () => `<h2>How every month began</h2><div class="months">${P.months.map((m, i) => `<figure>${m ? link(m, pic(m)) : '<span class="rc-p rc-none"></span>'}<figcaption><b>${esc(m ? m.day + " " : "")}${esc(MN[i])}</b> ${esc(m ? m.what : "")}</figcaption></figure>`).join("")}</div><p class="rc-lead rc-wide">The first thing you watched in each month. The year opened with ${esc(P.months.find(Boolean).title)}.</p>`,
  records: () => `<h2>Your box office records</h2><div class="tix">${P.records.map(t => `<div class="rc-tk"><div>${esc(t[0])}<small>${esc(t[1])}</small></div><div><b>${esc(t[2])}</b><span>${esc(t[3])}</span></div></div>`).join("")}</div>`,
  round: () => `<h2>Round numbers</h2><div class="cases ${esc(P.round.length > 5 ? "rows2" : "")}" style="--n:${esc(P.round.length > 5 ? Math.ceil(P.round.length / 2) : P.round.length)}">${P.round.map(r => link({ key: r.key, title: NUM(r.n) + "th " + r.what + "\n" + [r.title, r.ep, r.ep_title].filter(Boolean).join(" · ") + "\n" + r.day }, `${pic(r)}<span class="cap2"><b class="${esc(r.n > 9999 ? "lg" : "")}">${esc(NUM(r.n))}<sup>th</sup></b><em>${esc(r.what)}</em><small><span>${esc(r.title)}</span><span>${esc((r.ep ? "\u00a0" + r.ep : "") + " · " + r.day.replace(/(\D{4})\D+$/, "$1"))}</span></small></span>`, "case")).join("")}</div>`,
  film: () => { const f = P.film;
    return `<div class="two"><div class="film">${RC.poster(f)}<div class="tag">Reviewarr presents, in ${esc(D.year)}</div><div class="rc-ti">${esc(f.name)}</div><div class="cr">starring ${esc((ME.user || "you").toUpperCase())}${f.stars.length ? " with " + esc(f.stars.join(", ").toUpperCase()) : ""}</div></div>
      <div><h2>If your year<br>were a movie</h2><ul class="why">${f.facts.map(x => `<li><b>${esc(x[0])}</b> ${esc(x[1])}</li>`).join("")}</ul></div></div>`; },
  compare: () => { const c = P.compare;
    const move = g => g.move == null ? '<span class="rc-up">New</span>' : g.move > 0 ? `<span class="rc-up" title="${esc("Up " + plural(g.move, "place"))}">▲ ${esc(g.move)}</span>` : g.move < 0 ? `<span class="rc-dn" title="${esc("Down " + plural(-g.move, "place"))}">▼ ${esc(-g.move)}</span>` : '<span class="rc-eq" title="Same place">=</span>';
    return `<h2>Same sofa, ${esc(c.moved ? "another you" : "same you")}</h2><p class="rc-lead">Your genres in ${esc(D.year)}, and the places they won or lost since ${esc(D.year - 1)}.</p>
      <ol class="rc-gn">${c.genres.map((g, i) => `<li><i>${esc(i + 1)}</i><b>${esc(g.name)}</b>${move(g)}<small>${esc(plural(g.n, "title"))}</small>${g.hours ? `<small class="rc-hh">${esc(plural(g.hours, "hour"))}</small>` : ""}</li>`).join("")}</ol>
      <dl class="rc-nb">${c.rows.map(x => `<div><dt>${esc(x[0])}</dt><dd><s>${esc(x[1])}</s> → ${esc(x[2])}</dd></div>`).join("")}</dl><p class="rc-lead rc-wide">${esc(c.line)}</p>`; },
  face: () => { const a = P.face.actors, d = P.face.directors;
    return `<div class="two"><span class="face"><i>${esc(a.name[0])}</i><img src="/api/person-img?s=large&amp;name=${esc(encodeURIComponent(a.name))}" alt=""></span><div><h2>The face of your year:<br><a href="#/person/${esc(encodeURIComponent(a.name))}">${esc(a.name)}</a></h2>
      <div class="roles">${a.titles.map(x => link(x, pic(x) + `<small>${esc(x.title)}</small>`)).join("")}</div>${d && d.name !== a.name ? `<p class="rc-lead">Behind the camera it was ${esc(d.name)}, with ${esc(plural(d.n, "title"))}.</p>` : ""}</div></div>`; },
  words: () => { const w = P.words, q = w.quotes[S.q % (w.quotes.length || 1)];
    return `<div class="rc-sheet"><h2>You wrote ${esc(NUM(w.n))} words.</h2>${q ? `<blockquote>“${esc(q.text)}”</blockquote>` : ""}<p>${q ? `From your review of ${esc(q.title)}, ${esc(q.day)}. ` : ""}Your longest was about ${esc(w.longest[0])}, ${esc(plural(w.longest[1], "word"))}.${w.shortest ? ` Your shortest was about ${esc(w.shortest[0])}, ${esc(w.shortest[1])}.` : ""}</p>
      ${w.word ? `<p>Your word of the year: <mark>${esc(w.word.w)}</mark>, ${esc(w.word.n)} times. ${esc(w.word.line)}</p>` : ""}${w.quotes.length > 1 ? '<button type="button" class="rc-more" data-q>Another line</button>' : ""}</div>`; },
  jury: () => { const j = P.jury, most = j.votes[j.most - 1];
    return `<h2>You, the jury</h2><div class="jury ${esc(j.others.length ? "" : "alone")}"><div><div class="seats">${j.votes.map((v, i) => `<div class="${esc(v === most ? "max" : "")}"><small>${esc(v ? NUM(v) : "")}</small>${"<i></i>".repeat(v ? Math.max(1, Math.round(v / j.per)) : 0)}<b>${esc(i + 1)}</b></div>`).join("")}</div>
      <p>${esc(j.per > 1 ? "One seat is " + j.per + " ratings. " : "")}${esc(NUM(j.n))} ratings, ${esc(fmtN(j.avg))} on average${esc(most > 1 ? ", most often " + j.most : "")}.</p></div>
      ${j.others.length ? `<div><h3>You beside the others</h3><div class="src">${j.others.map(s => `<span>${esc(s[0])}</span><u class="${esc(s[1] < 0 ? "neg" : "")}" style="--d:${esc(Math.min(2.5, Math.abs(s[1])))}"></u><b>${esc((s[1] > 0 ? "+" : s[1] < 0 ? "−" : "") + Math.abs(s[1]).toFixed(1))}</b>`).join("")}</div><p>${esc(j.line)}</p></div>` : ""}</div>`; },
  against: () => { const a = P.against, side = (rows, h, p) => rows.length ? `<div class="ag"><div><h2>${esc(h)}</h2><p>${esc(p)}</p></div><ul>${rows.map(x => `<li>${link(x, pic(x))}<div><b>${esc(fmtN(x.mine))}</b><small>others ${esc(fmtN(x.aud))}</small></div></li>`).join("")}</ul></div>` : "";
    return side(a.up, "Your hidden gems", "You saw something in them that most people missed.") + side(a.down, "Not your cup of tea", "Others rated them higher. Tastes are tastes."); },
  ends: () => { const e = P.ends, more = e.n - e.done.length;
    return `<div class="ends ${esc(e.n && e.halfway.length ? "" : "alone")}">${e.n ? `<div><h2>Seen through to the end</h2><p class="rc-lead">${esc(plural(e.n, "show"))} finished this year.</p><div class="done">${(more > 0 ? e.done.slice(0, 23) : e.done).map(x => link(x, pic(x))).join("")}${more > 0 ? `<span class="more">+${esc(more + 1)}</span>` : ""}</div></div>` : ""}
      ${e.halfway.length ? `<div><h2>Left halfway</h2><p class="rc-lead">No judgement. Maybe you only forgot where you were.</p><div class="lh rc-n${esc(e.halfway.length)}">${e.halfway.map(x => link(x, `<span class="scr" style="${esc(grad(x.title))}">${x.back || x.img ? `<img src="${esc(x.back || x.img)}" alt="">` : ""}<i style="--p:${esc(x.pct)}%"></i></span><b>${esc(x.title)}</b><small>${esc(x.line)}</small>`)).join("")}</div></div>` : ""}</div>`; },
  awards: () => `<h2>And the award goes to…</h2><p class="rc-lead">Your own ratings were the jury. Open the envelopes.</p><div class="aw">${P.awards.map((a, i) => `<figure><button type="button" class="env${esc(S.open.has(i) ? " rc-o rc-done" : "")}" data-e="${esc(i)}" aria-label="${esc(S.open.has(i) ? a.award + ": " + a.title : "Open the envelope: " + a.award)}"><span class="back"></span>${pic(a)}<span class="front">${esc(a.award)}</span><span class="flap"></span><span class="seal">★</span></button>
      <figcaption><b>${esc(a.award)}</b>${link(a, esc(a.title))}. ${esc(a.line)}</figcaption></figure>`).join("")}</div>`,
  pages: () => `<h2>Three pages worth keeping</h2><div class="desk">${P.pages.days.map(d => `<a class="pg" href="#/diary/${esc(d.day)}"><span class="pgin" data-day="${esc(d.day)}"></span><em>${esc(d.why)}</em></a>`).join("")}</div><p class="rc-lead">${esc(P.pages.line)}</p>`,
  card: () => `<div class="two"><canvas class="rc-card" width="1080" height="1440" role="img" aria-label="Your ${esc(D.year)} in one picture"></canvas><div><h2>That’s a wrap</h2><p class="rc-lead narrow">A picture to keep or to send. Nothing leaves Reviewarr unless you do it.</p>
      <label class="opt"><input type="checkbox" data-o="name" ${S.name ? "checked" : ""}> My name</label>${P.words && P.words.quotes.length ? `<label class="opt"><input type="checkbox" data-o="line" ${S.line ? "checked" : ""}> A line from my review</label>` : ""}
      <div class="rc-act"><button type="button" data-save>Download the picture</button><button type="button" data-again>Watch again</button></div></div></div>`,
  house: () => `<h2>The whole house in ${esc(D.year)}</h2><p class="rc-lead rc-wide">For admins only. Most watched by everyone together, without names.</p><div class="srv">${H.charts.map(c => `<section><h3>${esc(c.name)}</h3><ol>${c.rows.map((x, i) => `<li><i>${esc(i + 1)}</i>${pic(x)}<span><b>${esc(x.title)}</b><small>${esc((x.people === 1 ? "1 person" : x.people + " people") + (x.hours ? " · " + NUM(x.hours) + " h" : ""))}</small></span></li>`).join("")}</ol></section>`).join("")}</div>`,
  totals: () => `<h2>The house in numbers</h2><p class="rc-lead">For admins only. Everyone together, without names.</p><dl class="rc-tot">${H.rows.map(x => `<div><dt>${esc(x[0])}</dt><dd>${esc(x[1])}</dd></div>`).join("")}</dl>`,
};
const DARK = ["records", "round", "compare", "words"];   // pages with a light colour: dark bars

/* ---------- showing them ---------- */
function draw(still) {
  const id = list[cur];
  box.innerHTML = `<div class="bars${esc(DARK.includes(id) ? " dk" : "")}">${list.map((_, i) => `<button type="button" data-p="${esc(i)}" class="${esc(i <= cur ? "rc-done" : "")}" aria-label="Page ${esc(i + 1)} of ${esc(list.length)}"></button>`).join("")}</div>
    <button type="button" class="rc-x" data-x aria-label="Close">${ICON("M6 6l12 12M18 6L6 18")}</button><button type="button" class="rc-nav" id="rcPrev" data-d="-1" aria-label="Previous page"${cur ? "" : " disabled"}>${ICON("M15 5l-7 7 7 7")}</button><button type="button" class="rc-nav" id="rcNext" data-d="1" aria-label="Next page"${cur < list.length - 1 ? "" : " disabled"}>${ICON("M9 5l7 7-7 7")}</button>
    <section class="rc-sc p-${esc(id)}${still ? " still" : ""}">${PAGES[id]()}</section>`;
  box.querySelectorAll("img").forEach(i => { i.onerror = () => i.remove(); });   // the plain poster under it shows
  if (id === "pages") diaryPages();
  if (id === "card") paint();
  kept[D.year] = cur;
}
const go = n => { const to = Math.max(0, Math.min(list.length - 1, n)); if (to !== cur) { cur = to; draw(); } };
/* the three pages are the Diary's own, drawn by it */
async function diaryPages() {
  const mine = box, days = P.pages.days.map(d => d.day);
  const j = await api("/api/diary/days");
  if (!Array.isArray(j.days) || mine !== box) return;
  DY.idx.splice(0, DY.idx.length, ...j.days);
  const at = days.map(d => DY.idx.findIndex(x => x[0] === d));
  if (!await DY.need(at.filter(n => n >= 0)) || mine !== box) return;
  box.querySelectorAll(".pgin").forEach(e => {
    const n = at[days.indexOf(e.dataset.day)];
    if (n < 0) return;
    e.innerHTML = DY.pageHTML(n, "n");
    e.firstChild.style.transform = `scale(${e.clientWidth / DY.PW})`;
  });
}
async function paint() { const c = box.querySelector(".rc-card"); if (c) await RC.card(c, D, { name: S.name ? ME.user : "", line: S.line && P.words ? P.words.quotes[S.q % (P.words.quotes.length || 1)] : null }); }
function save() {
  const c = box.querySelector(".rc-card");
  c.toBlob(b => {
    if (!b) { toast("The picture could not be made", true); return; }
    const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = "reviewarr-" + D.year + ".png";
    document.body.appendChild(a); a.click(); setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
  }, "image/png");
}
const close = () => { location.replace(recapFrom); };   // in the place of the show: Back does not open it again
function click(e) {
  const b = e.target.closest("button"); if (!b) return;
  const d = b.dataset;
  if ("x" in d) close();
  else if (d.d) go(cur + Number(d.d));
  else if (d.p) go(Number(d.p));
  else if (d.g) { S.guess = Number(d.g); draw(); }
  else if (d.e) { const i = Number(d.e); if (!S.open.has(i)) { S.open.add(i); b.classList.add("rc-o"); b.setAttribute("aria-label", P.awards[i].award + ": " + P.awards[i].title); } }
  else if ("q" in d) { S.q++; draw(true); }
  else if ("save" in d) save();
  else if ("again" in d) { fresh(); cur = 0; draw(); }
}
function key(e) {
  if (e.ctrlKey || e.metaKey || e.altKey || document.querySelector("#pal:not([hidden])")) return;   // the search on top keeps its own keys
  if (e.key === "ArrowRight") go(cur + 1); else if (e.key === "ArrowLeft") go(cur - 1); else if (e.key === "Escape") close(); else return;
  e.preventDefault();
}
const fresh = () => { S = { guess: null, open: new Set(), q: 0, name: true, line: true }; };
const states = {};
/* opens the show and returns what takes it away (the app calls it when the page changes) */
RC.open = (data, house) => {
  D = data; H = house; P = data.pages;
  list = ["opening", "top", "months", "records", "round", "awards", "film", "compare", "face", "words", "jury", "against", "ends", "pages"].filter(n => P[n]).concat("card", H && H.charts.length ? "house" : [], H && H.rows.length ? "totals" : []);
  S = states[D.year]; if (!S) { fresh(); states[D.year] = S; }
  cur = Math.min(kept[D.year] || 0, list.length - 1);
  box = document.createElement("div"); box.id = "rcshow"; box.tabIndex = -1; box.setAttribute("role", "dialog"); box.setAttribute("aria-label", "Your " + D.year + " in review");
  document.body.appendChild(box); document.documentElement.classList.add("rcon");
  let x0 = null;
  box.onclick = click;
  box.onchange = e => { const o = e.target.dataset.o; if (o) { S[o] = e.target.checked; paint(); } };
  box.addEventListener("touchstart", e => { x0 = e.touches.length === 1 ? e.touches[0].clientX : null; }, { passive: true });
  box.addEventListener("touchend", e => { const d = x0 == null ? 0 : e.changedTouches[0].clientX - x0; if (Math.abs(d) > 50) go(cur + (d < 0 ? 1 : -1)); });
  document.addEventListener("keydown", key);
  draw(); box.focus({ preventScroll: true });
  return async () => { document.removeEventListener("keydown", key); states[D.year] = S; box.remove(); box = null; document.documentElement.classList.remove("rcon"); await DY.flushed(); };
};
})();
