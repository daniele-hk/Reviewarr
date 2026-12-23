"use strict";
/* THE DIARY, REVIEW CARDS (0.9.5): a title reviewed on a day it was not watched has no cover, which would look like a
   second viewing. One card says it all: the title, when it was seen, the rating and the first words. S.card[style] draws
   it; every text goes through esc(). diary.py (pieces) decides which reviews are cards. */
(() => {
const { S, rng, rnd, pick, PASTEL, TAPE } = DY;
const WD = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const MO = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const title = i => { const t = String(i.title || "").replace(/ \(\d{4}\)$/, ""); return esc(t.length > 64 ? t.slice(0, 62).trimEnd() + "…" : t); };
const when = i => { const m = /^(\d{4})-(\d\d)-(\d\d)$/.exec(i.seen || ""); return m ? new Date(+m[1], m[2] - 1, +m[3]) : null; };
const long = i => { const d = when(i); return d ? esc(`${WD[d.getDay()]} ${d.getDate()} ${MO[d.getMonth()]}${d.getFullYear() !== new Date().getFullYear() ? " " + d.getFullYear() : ""}`) : ""; };
const short = i => { const d = when(i); return d ? esc(`${d.getDate()} ${MO[d.getMonth()].slice(0, 3)} ${d.getFullYear()}`) : ""; };
const has = i => i.n != null, num = i => esc(+(+i.n).toFixed(1));
const stars = i => has(i) ? S.rating.stars({ n: i.n }).replace("d-rt d-stars", "d-ks") : "";
const text = (i, a = "", b = "") => i.text ? `<p>${a}${esc(i.text)}${b}</p>` : "";
const seen = (i, before = "Seen on ") => when(i) ? before + long(i) : "";
const row = (k, v) => v ? `<dt>${k}</dt><dd>${v}</dd>` : "";
const card = (name, inner, style = "") => `<div class="d-sh"><div class="d-k d-k-${name}" style="${esc(style)}">${inner}</div></div>`;
S.card = {
  library: i => card("library", `<h4>${title(i)}</h4><dl>${row("Seen", long(i))}${row("Rating", stars(i))}</dl>${text(i)}`),
  clapper: i => card("clapper", `<i></i><h4>${title(i)}</h4><dl>${when(i) ? `<div><dt>Seen</dt><dd>${short(i)}</dd></div>` : ""}${has(i) ? `<div><dt>Rating</dt><dd>${num(i)}</dd></div>` : ""}</dl>${text(i)}`),
  gazette: i => card("gazette", `<h6>The Daily Review</h6><h4>${title(i)}</h4><small>${seen(i)}</small>${stars(i)}${text(i)}`),
  filmstrip: i => card("filmstrip", `<div><h4>${title(i)}</h4><small>${seen(i)}</small></div>${i.text ? `<div>${text(i)}</div>` : ""}${has(i) ? `<div>${stars(i)}</div>` : ""}`),
  videotape: i => card("videotape", `<div class="d-kl"><h4>${title(i)}</h4><small>${seen(i, "Rec. ")}${has(i) ? `<b>${num(i)}</b>` : ""}</small></div><span><i></i><u></u><i></i></span>${i.text ? `<div class="d-kl">${text(i)}</div>` : ""}`),
  till: i => card("till", `<h6>REVIEW No. ${esc(String(Math.floor(rng(i.seed + "no")() * 9000) + 1000))}</h6><h4>${title(i)}</h4><dl>${row("SEEN", short(i))}${row("RATING", has(i) ? num(i) + " / 10" : "")}</dl>${text(i)}<em>THANK YOU, COME AGAIN</em><i></i>`),
  folder: i => card("folder", `<h4>${title(i)}</h4><div><small>${seen(i, "Last seen: ")}</small>${text(i)}${has(i) ? `<b>${num(i)}</b>` : ""}</div>`),
  postcard: i => card("postcard", `<div>${text(i) || "<p>Wish you were here.</p>"}</div><div><b>${has(i) ? num(i) : "★"}</b><h4>${title(i)}</h4><small>${seen(i, "seen ")}</small></div>`),
  sticky: (i, r) => card("sticky", `<h4>${title(i)}</h4>${text(i)}${stars(i)}<small>${seen(i, "seen ")}</small>`, "--pc:" + pick(r, PASTEL)),
  slate: i => card("slate", `<h4>${title(i)}</h4><small>${seen(i)}</small>${text(i)}${has(i) ? `<b>${num(i)}<u>/10</u></b>` : ""}`),
  report: i => card("report", `<h6>School report</h6><dl>${row("Subject", title(i))}${row("Seen", short(i))}${has(i) ? `<dt>Grade</dt><dd class="d-kg">${num(i)}</dd>` : ""}</dl>${i.text ? `<small>Teacher's notes</small>${text(i)}` : ""}`),
  marquee: i => card("marquee", `<div><h4>${title(i)}</h4><small>${seen(i)}</small>${stars(i)}</div>${text(i, "“", "”")}`),
  chat: i => card("chat", `<h4>${title(i)}</h4>${when(i) ? `<p class="d-kq">Did you like it?<small>seen ${short(i)}</small></p>` : ""}${text(i)}${has(i) ? `<p>${num(i)} out of 10</p>` : ""}`),
  spiral: (i, r) => card("spiral", `<h4><span style="background:${esc(pick(r, ["#ffe66d", "#b8f2c2", "#ffc6d9", "#bfe3ff"]))}">${title(i)}</span></h4>${text(i)}<small>${seen(i, "seen ")}</small>${has(i) ? `<b>${num(i)}</b>` : ""}`),
  blueprint: i => card("blueprint", `<h4>${title(i)}</h4>${text(i)}<dl>${when(i) ? `<div><dt>Seen</dt><dd>${short(i)}</dd></div>` : ""}${has(i) ? `<div><dt>Rating</dt><dd>${num(i)} / 10</dd></div>` : ""}</dl>`),
  diploma: i => card("diploma", `<h6>This is to certify that</h6><h4>${title(i)}</h4><small>${when(i) ? "was seen on " + long(i) : "was seen"}${has(i) ? " and given" : ""}</small>${stars(i)}${text(i)}`),
  cable: i => card("cable", `<h6>TELEGRAM</h6><dl>${row("RE", title(i))}${row("SEEN", short(i))}</dl>${text(Object.assign({}, i, { text: String(i.text || "").replace(/\. /g, " — stop — ") }))}${has(i) ? `<p>RATING ${num(i)} — STOP</p>` : ""}`),
  taped: (i, r) => card("taped", `<h4 style="background:${esc(pick(r, TAPE))}">${title(i)}</h4>${text(i)}<dl>${row("seen", long(i))}</dl>${stars(i)}`, `--kr:${rnd(r, -3, 3).toFixed(1)}deg`)
};
Object.setPrototypeOf(S.card, null);   // a style name from a saved page finds only these
/* the styles that go with a theme, tried first on its pages */
DY.CARDS = { war: ["cable", "folder"], scifi: ["blueprint", "chat"], horror: ["gazette", "videotape"], romance: ["postcard", "spiral"], tears: ["postcard", "sticky"], comedy: ["report", "chat"], noir: ["folder", "gazette"],
  western: ["cable", "gazette"], fantasy: ["diploma", "taped"], anime: ["sticky", "chat"], adventure: ["postcard", "clapper"], nature: ["library", "folder"], music: ["videotape", "marquee"], christmas: ["postcard"], newyear: ["marquee"], valentine: ["postcard", "spiral"] };
})();
