/* ======================================================================
   STATS, THE FIRST ROW: six numbers in rings. The ring says how the number stands against its own measure: titles,
   hours and episodes against the year before, reviews against the titles watched, the rating out of 10, the streak against
   the best one. Above the year before the ring is full and a second lap starts again from the top over it, as long
   as the increase, blending from the accent into its neighbour colour (--acc3, theme.js). No measure: an empty ring.
   0.9.9: in the running year a line above the circles says what they stand against: the whole year before, or the same
   days of it (from 1 January to today). Only the circles change, so it is theirs and not beside the years.
   Uses app.js helpers at call time (esc, delta, fmtDate, pref).
   ====================================================================== */
function statRing(label, val, note, part, diff, tip) {
  const has = part != null && isFinite(part), full = has ? Math.round(Math.max(0, Math.min(1, part)) * 100) : 0;
  const lap = has && part > 1 ? Math.round(Math.min(100, Math.max(5, (part - 1) * 100))) : 0;   // 5: a tiny increase still shows
  return `<div class="srg"${tip ? ` title="${esc(tip)}"` : ""}><div class="srgc"><svg viewBox="0 0 124 124" aria-hidden="true"><circle class="t" cx="62" cy="62" r="57"/>${full ? `<circle class="f" cx="62" cy="62" r="57" pathLength="100" stroke-dasharray="${esc(full)} ${esc(full === 100 ? 0 : 100)}"/>` : ""}</svg>${lap ? `<i class="lap" style="--n:${esc(lap)}"></i><i class="lapend" style="--n:${esc(lap)}"></i>` : ""}<div class="srgn"><b>${esc(val)}</b>${diff || ""}</div></div><small>${esc(label)}</small>${note ? `<span class="vs">${esc(note)}</span>` : ""}</div>`;
}
function statRings(s) {
  const k = s.kpis, same = !!k.same && pref("statSame", false), prev = same ? k.same : k.prev, py = s.period !== "all" ? Number(s.period) - 1 : null;
  const cov = (s.review_habits || {}).coverage || 0, over = k.streak_now == null, now = over ? k.streak : k.streak_now, best = Math.max(k.streak, now);   // over: a past year shows its longest streak
  const against = (cur, was) => !prev ? null : was > 0 ? cur / was : cur > 0 ? 1 : null;   // nothing the year before and something now: full
  const until = same ? fmtDate(k.same.day + "T12:00:00") : "", tip = prev ? "A full ring is " + (same ? "what you had by " + until : "all of " + py) + "; the second lap is how much more" : "";
  const was = v => v.toLocaleString() + (same ? " by " + until : " in all of " + py);
  const words = on => (on ? "the same days of " : "all of ") + py;   // one choice at a time, its two arrows say that a press swaps it
  const line = k.same ? `<div class="srcmp"><span>Compared with</span><button type="button" data-cmp="${esc(same ? "all" : "same")}" title="${esc("Compare with " + words(!same))}">${esc(words(same))}<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 4 3 8l4 4M3 8h18M17 12l4 4-4 4M21 16H3"/></svg></button></div>` : "";
  return `${line}<div class="srgs">${[
    statRing("Titles watched", k.titles.toLocaleString(), prev ? was(prev.titles) : "movies and shows", against(k.titles, prev && prev.titles), prev ? delta(k.titles, prev.titles) : "", tip),
    statRing("Hours watched", k.hours.toLocaleString(), prev ? was(prev.hours) : "", against(k.hours, prev && prev.hours), prev ? delta(k.hours, prev.hours) : "", tip),
    statRing("Episodes", k.episodes.toLocaleString(), prev ? was(prev.episodes) : "counted apart from titles", against(k.episodes, prev && prev.episodes), prev ? delta(k.episodes, prev.episodes) : "", tip),
    statRing("Reviews written", k.reviews.toLocaleString(), cov + "% of watched titles", cov / 100),
    statRing("Average rating", k.avg != null ? k.avg : "–", "of the titles you watched", k.avg != null ? k.avg / 10 : null),
    statRing("Streak in days", now, over ? "the longest of " + s.period : (s.period === "all" ? "Best ever: " : "Best in " + s.period + ": ") + best, best ? now / best : null)
  ].join("")}</div>`;
}
