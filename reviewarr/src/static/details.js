/* ======================================================================
   DETAILS (moved out of app.js in 0.8.2): the Details box of the title page, the rows the page knows at once
   (released, runtime, director, plays) and the ones the server adds a moment later (writers, stars, awards, budget,
   gross; 0.8.2: rated, releases, country, language, production; episodes: aired, network, rating, show status),
   in one fixed order; and "Did you know". Uses app.js state and helpers at call time (T, api, esc, fmtDate...).
   ====================================================================== */
const DET_ORDER = ["Rated", "Released", "Releases", "Aired", "Runtime", "Length", "Episode length", "Director", "Created by", "Writers", "Stars",
  "Network", "Seasons", "Status", "Show status", "Studio", "Studios", "Source", "Season", "MAL ranking", "Country", "Language", "Production",
  "Awards", "Budget", "Worldwide gross", "Plays", "Last watched"];

function detClientRows(j) {
  const rows = [];
  if (j.released && !(j.level === "show" && !j.anime) && j.level !== "episode") rows.push(["Released", fmtDate(j.released)]);   // a TV show has Aired (first – last); an episode gets Aired from the server
  const hm = min => (Math.floor(min / 60) ? Math.floor(min / 60) + " h " : "") + Math.round(min % 60) + " min";
  if (j.minutes) rows.push(["Runtime", hm(j.minutes)]);
  if ((j.directors || []).length) rows.push(["Director", j.directors.join(", ")]);
  // a show's plays and time watched are on its timeline (Your journey), not here
  if (j.plays && j.level === "movie") rows.push(["Plays", String(j.plays.count)], ["Last watched", fmtDate(j.plays.last)]);
  if (j.plays && j.level === "episode") rows.push(["Last watched", fmtDate(j.plays.last)]);
  T.detRows = rows.slice();
  return rows;
}
/* a value: plain text, a day {d} (with its time {t} in UTC, 0.8.19: shown in the time of who is looking), the releases {rel: [[label, day, country]]} one under the other, a rating {cert, cs} */
function detVal(v) {
  if (v == null) return "";
  if (typeof v !== "object") return esc(v);
  if (v.t) return esc(new Date(v.t).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }));
  if (v.d) return esc(new Date(v.d + "T12:00:00").toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric" }));
  if (Array.isArray(v.rel)) return v.rel.map(([label, day, c]) => `<span class="drel"><span class="dim">${esc(label)}</span> ${esc(fmtDate(day + "T12:00:00"))} <span class="dim">(${esc(c)})</span></span>`).join("");
  if (v.cert || v.cs) return [v.cert ? `<span class="certb">${esc(v.cert)}</span>` : "", v.cs ? `Common Sense ${esc(v.cs)}+` : ""].filter(Boolean).join(' <span class="dim">·</span> ');
  return "";
}
function detRowsHTML(rows) {
  const pos = k => { const i = DET_ORDER.indexOf(k); return i < 0 ? DET_ORDER.length - 2.5 : i; };   // an unknown row goes before Plays
  return rows.map((r, n) => [r, n]).sort((a, b) => pos(a[0][0]) - pos(b[0][0]) || a[1] - b[1])
    .map(([[k, v]]) => `<span>${esc(k)}</span><span>${detVal(v)}</span>`).join("");
}
/* the rows from the server (TMDB, MDBList, MyAnimeList, Wikidata; cached there) and "Did you know" */
async function loadExtra(key) {
  const x = await api("/api/item/extra?key=" + encodeURIComponent(key));
  if (!T || T.key !== key || !$("detkv")) return;
  const have = new Set((T.detRows || []).map(r => r[0]));
  const add = (x.details || []).filter(r => Array.isArray(r) && !have.has(r[0]));
  if (add.length) {
    $("dethead").hidden = false;
    $("detkv").innerHTML = detRowsHTML((T.detRows || []).concat(add));
  }
  if ((x.facts || []).length && $("dyk")) {
    $("dyk").hidden = false;
    const wp = x.facts.some(f => f && f.src);
    $("dyk").innerHTML = `<h4 style="margin-top:0">Did you know</h4><ul>${x.facts.map(f => typeof f === "string" ? `<li>${esc(f)}</li>` : `<li>${esc(f.x)} <span class="dyksrc">— ${esc(f.src)}</span></li>`).join("")}</ul>
      <div class="small dim">From Wikidata${wp ? `, <a class="dim" href="https://en.wikipedia.org/wiki/${esc(encodeURIComponent((x.wiki || "").replace(/ /g, "_")))}" target="_blank" rel="noopener noreferrer">Wikipedia</a> (CC BY-SA)` : ""} and TMDB.</div>`;
  }
}
