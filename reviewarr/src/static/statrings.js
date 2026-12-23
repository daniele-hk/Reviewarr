/* ======================================================================
   STATS, THE FIRST ROW: six numbers in rings. The ring says how the number stands against its own measure: titles,
   hours and episodes against the year before, reviews against the titles watched, the rating out of 10, the streak against
   the best one. Above the year before the ring is full and a second lap starts again from the top over it, as long
   as the increase, blending from the accent into its neighbour colour (--acc3, theme.js). No measure: an empty ring.
   Uses app.js helpers at call time (esc, delta).
   ====================================================================== */
function statRing(label, val, note, part, diff, tip) {
  const has = part != null && isFinite(part), full = has ? Math.round(Math.max(0, Math.min(1, part)) * 100) : 0;
  const lap = has && part > 1 ? Math.round(Math.min(100, Math.max(5, (part - 1) * 100))) : 0;   // 5: a tiny increase still shows
  return `<div class="srg"${tip ? ` title="${esc(tip)}"` : ""}><div class="srgc"><svg viewBox="0 0 124 124" aria-hidden="true"><circle class="t" cx="62" cy="62" r="57"/>${full ? `<circle class="f" cx="62" cy="62" r="57" pathLength="100" stroke-dasharray="${esc(full)} ${esc(full === 100 ? 0 : 100)}"/>` : ""}</svg>${lap ? `<i class="lap" style="--n:${esc(lap)}"></i><i class="lapend" style="--n:${esc(lap)}"></i>` : ""}<div class="srgn"><b>${esc(val)}</b>${diff || ""}</div></div><small>${esc(label)}</small>${note ? `<span class="vs">${esc(note)}</span>` : ""}</div>`;
}
function statRings(s) {
  const k = s.kpis, prev = k.prev, py = s.period !== "all" ? Number(s.period) - 1 : null;
  const cov = (s.review_habits || {}).coverage || 0, now = k.streak_now || 0, best = Math.max(k.streak, now);
  const against = (cur, was) => prev && was > 0 ? cur / was : null;
  const tip = prev ? "A full ring is all of " + py + "; the second lap is how much more" : "";
  return `<div class="srgs">${[
    statRing("Titles watched", k.titles.toLocaleString(), prev ? py + ": " + prev.titles.toLocaleString() : "movies and shows", against(k.titles, prev && prev.titles), prev ? delta(k.titles, prev.titles) : "", tip),
    statRing("Hours watched", k.hours.toLocaleString(), prev ? py + ": " + prev.hours.toLocaleString() : "", against(k.hours, prev && prev.hours), prev ? delta(k.hours, prev.hours) : "", tip),
    statRing("Episodes", k.episodes.toLocaleString(), prev ? py + ": " + prev.episodes.toLocaleString() : "counted apart from titles", against(k.episodes, prev && prev.episodes), prev ? delta(k.episodes, prev.episodes) : "", tip),
    statRing("Reviews written", k.reviews.toLocaleString(), cov + "% of watched titles", cov / 100),
    statRing("Average rating", k.avg != null ? k.avg : "–", "of the titles you watched", k.avg != null ? k.avg / 10 : null),
    statRing("Streak in days", now, (s.period === "all" ? "Best ever: " : "Best in " + s.period + ": ") + best, best ? now / best : null)
  ].join("")}</div>`;
}
