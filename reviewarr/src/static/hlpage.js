/* ======================================================================
   SPOTLIGHT › HEADLINES, THE PAGE (0.9.5): a magazine by day. Each day opens with a large story and a short list beside
   it, then rows of pictures, a wide band and lists, repeated while there are stories: at every round the large story and
   its list come back on the other side, so no two stretches look the same.
   Stories with a picture take the picture places and the others the lists; what you follow is first in line for the
   large ones. Inside a block the newest comes first. Older headlines are added while you scroll (hlEndless), as far
   back as they are kept (7 days). spotlight.js reads the feeds, opens the reader and loads the pictures.
   ====================================================================== */
function hlDay(at) {
  const d = new Date(at), today = new Date(), y = new Date(); y.setDate(y.getDate() - 1);
  if (isNaN(d)) return "Earlier";
  if (d >= today || isoDay(d) === isoDay(today)) return "Today";
  return isoDay(d) === isoDay(y) ? "Yesterday" : d.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
}
function hlMeta(h, tint) {
  return `<span class="hbm"><span class="hsrc ${esc(tint(h.source))}">${esc(h.source)}</span><span class="dim">${esc(ago(h.at))}</span>${h.lang !== "en" ? `<span class="hlg">${esc(h.lang.toUpperCase())}</span>` : ""}</span>`;
}
function hlAbout(h) {
  return (h.about || []).length ? `<span class="hla">${h.about.map(a => `<span class="hlt ${esc(a.followed ? "fol" : "")}">${a.followed ? ico("bell") + " " : ""}${esc(a.name)}</span>`).join("")}</span>` : "";
}
/* one story; kind: lead, band (words over the picture), pic (picture above the words), row (a line of a list) */
function hlStory(h, kind, tint) {
  const img = h.image ? `<span class="hlim"><img data-qsrc="/api/headlines/img?id=${esc(h.id)}" alt=""></span>` : "";
  const text = kind !== "row" && h.summary ? `<small>${esc(h.summary)}</small>` : "";
  const words = `<span class="hltx">${hlMeta(h, tint)}<b>${esc(h.title)}</b>${text}${hlAbout(h)}</span>`;
  return `<a class="hlc ${esc(kind)}${h.image ? "" : " noim"}" href="${esc(safeHref(h.link))}" data-hid="${esc(h.id)}" target="_blank" rel="noopener noreferrer">${kind === "row" ? words + img : img + words}</a>`;
}
/* side: {left}: where the short list of the next large story goes, kept by the page from one stretch to the next;
   contDay: the day the page ends with; its other stories go on under it, without a second heading */
function hlPage(items, tint, side, contDay) {
  const days = [];
  items.forEach(h => { const d = hlDay(h.at), last = days[days.length - 1]; if (last && last.name === d) last.list.push(h); else days.push({ name: d, list: [h] }); });
  const followed = h => (h.about || []).some(a => a.followed);
  return days.map(day => {
    const cont = day.name === contDay;
    const left = day.list.slice();
    const withPic = () => left.filter(h => h.image).length;
    // the next story with a picture; for a large place, one you follow when it is among the next ten
    const pic = large => { const i = Math.max(large ? left.slice(0, 10).findIndex(h => h.image && followed(h)) : -1, -1), j = i >= 0 ? i : left.findIndex(h => h.image); return left.splice(j, 1)[0]; };
    const next = n => left.splice(0, n);
    const pics = n => Array.from({ length: n }, () => pic(false)).sort((a, b) => (a.at < b.at ? 1 : -1));
    const st = (h, k) => hlStory(h, k, tint), rows = l => `<div class="hllist">${l.map(h => st(h, "row")).join("")}</div>`;
    const two = l => l.length < 2 ? `<div class="hlcols one">${rows(l)}</div>` : `<div class="hlcols">${rows(l.slice(0, Math.ceil(l.length / 2)))}${rows(l.slice(Math.ceil(l.length / 2)))}</div>`;
    const strip = n => `<div class="hlrow n${esc(n)}">${pics(n).map(h => st(h, "pic")).join("")}</div>`;
    let out = "";
    const top = () => { const lead = pic(true), flip = side.left; side.left = !flip; return `<div class="hltop ${esc(flip ? "flip" : "")}">${st(lead, "lead")}${rows(next(4))}</div>`; };
    for (let n = 0; left.length; n++) {
      const step = n % 4;
      if (step === 0 && withPic() && left.length >= (n || cont ? 5 : 4)) out += top();
      const p = withPic();
      if (!left.length) break;
      if (step === 0 && p >= 4) out += strip(4);
      else if (step === 1 && p >= 1 && left.length >= 3) out += st(pic(true), "band");
      else if (step === 2 && p >= 3) out += strip(3);
      else if (step === 3 || !p || left.length < 4) out += p === left.length && p >= 2 ? strip(p > 4 ? 4 : p) : two(next(6));
    }
    return `<section class="hlday ${esc(cont ? "cont" : "")}">${cont ? "" : `<h2>${esc(day.name)}</h2>`}${out}</section>`;
  }).join("");
}
/* the next headlines, newest first; a stretch where nothing matches ("About you") is stepped over */
async function hlFetch(mine, lang, before) {
  for (;;) {
    const j = await api("/api/headlines?mine=" + (mine ? 1 : 0) + "&lang=" + encodeURIComponent(lang) + "&before=" + encodeURIComponent(before || ""));
    if (!j.next || (j.items || []).length) return j;
    before = j.next;
  }
}
/* adds older headlines well before the end of the page comes into view; items is the list the reader looks into */
function hlEndless(box, items, next, more) {
  const end = document.createElement("div"); end.className = "hlend"; box.after(end);
  let busy = false;
  const done = () => { io.disconnect(); end.textContent = "That's all: headlines are kept for 7 days."; };
  const io = new IntersectionObserver(async es => {
    if (busy || !es.some(x => x.isIntersecting)) return;
    if (!box.isConnected) return io.disconnect();
    busy = true; end.textContent = "Loading…";
    const j = await more(next).catch(() => ({}));
    if (!box.isConnected) return io.disconnect();
    busy = false; end.textContent = "";
    if (!j.items) { io.disconnect(); end.innerHTML = '<button class="btn-g btn-s">Load more</button>'; end.firstChild.onclick = () => { end.textContent = ""; io.observe(end); }; return; }
    next = j.next;
    const known = new Set(items.map(h => h.id)), fresh = j.items.filter(h => !known.has(h.id));
    box.dispatchEvent(new CustomEvent("hlmore", { detail: { fresh, next } }));
    if (!next) return done();
    io.unobserve(end); io.observe(end);   // still in view? go on
  }, { rootMargin: "1800px" });
  if (next) io.observe(end); else done();
}
