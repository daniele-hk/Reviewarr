/* ======================================================================
   SPOTLIGHT › HEADLINES, THE PAGE (0.9.5): a magazine by day. Each day opens with a large story and a short list beside
   it, then rows of pictures, a wide band and lists, repeated while there are stories, so no two stretches look the same.
   Stories with a picture take the picture places and the others the lists; what you follow is first in line for the
   large ones. Inside a block the newest comes first. spotlight.js reads the feeds, opens the reader and loads the pictures.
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
  return (h.about || []).length ? `<span class="hla">${h.about.map(a => `<span class="hlt ${esc(a.followed ? "fol" : "")}">${a.followed ? "🔔 " : ""}${esc(a.name)}</span>`).join("")}</span>` : "";
}
/* one story; kind: lead, band (words over the picture), pic (picture above the words), row (a line of a list) */
function hlStory(h, kind, tint) {
  const img = h.image ? `<span class="hlim"><img data-qsrc="/api/headlines/img?id=${esc(h.id)}" alt=""></span>` : "";
  const text = kind !== "row" && h.summary ? `<small>${esc(h.summary)}</small>` : "";
  const words = `<span class="hltx">${hlMeta(h, tint)}<b>${esc(h.title)}</b>${text}${hlAbout(h)}</span>`;
  return `<a class="hlc ${esc(kind)}${h.image ? "" : " noim"}" href="${esc(safeHref(h.link))}" data-hid="${esc(h.id)}" target="_blank" rel="noopener noreferrer">${kind === "row" ? words + img : img + words}</a>`;
}
function hlPage(items, tint) {
  const days = [];
  items.forEach(h => { const d = hlDay(h.at), last = days[days.length - 1]; if (last && last.name === d) last.list.push(h); else days.push({ name: d, list: [h] }); });
  const followed = h => (h.about || []).some(a => a.followed);
  return days.map(day => {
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
    if (withPic() && left.length >= 4) { const lead = pic(true); out += `<div class="hltop">${st(lead, "lead")}${rows(next(4))}</div>`; }
    for (let n = 0; left.length; n++) {
      const step = n % 4, p = withPic();
      if (step === 0 && p >= 4) out += strip(4);
      else if (step === 1 && p >= 1 && left.length >= 3) out += st(pic(true), "band");
      else if (step === 2 && p >= 3) out += strip(3);
      else if (step === 3 || !p || left.length < 4) out += p === left.length && p >= 2 ? strip(p > 4 ? 4 : p) : two(next(6));
    }
    return `<section class="hlday"><h2>${esc(day.name)}</h2>${out}</section>`;
  }).join("");
}
