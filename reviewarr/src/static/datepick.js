/* ======================================================================
   THE CALENDAR TO PICK A DAY (moved out of app.js in 0.9.1): "Written on" of a review, the replay of a timeline, the day
   a title was watched. It writes the day the way the user chose (datefmt.js). Uses app.js helpers at call time (esc,
   isoDay, parseDay, zW, zH).
   ====================================================================== */
/* a small calendar in the app's style (the browser's own date picker cannot be styled): box = .dpick with a hidden input and a button.
   opts.min: first day that can be picked; opts.end: label of the footer button that picks max (default "Today").
   0.9.1: opts.icon: the button is only the small icon (the day is written beside it); opts.float: the calendar lies over the
   page, for places that clip what comes out of them (the top of a title page, a dialog); opts.clear: { label, run } adds a
   button to the footer that takes the day away */
function datePicker(box, max, onPick, opts) {
  const min = (opts && opts.min) || "", endLabel = (opts && opts.end) || "Today";
  const inp = box.querySelector("input"), btn = box.querySelector("button");
  const icon = !!(opts && opts.icon), float = !!(opts && opts.float), clear = opts && opts.clear;
  const show = () => { btn.innerHTML = `<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="16" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><path d="M3 10h18M8 3v4M16 3v4" stroke="currentColor" stroke-width="2"/></svg>${icon ? "" : esc(parseDay(inp.value).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }))}`; };
  show();
  let cur = null;
  const close = () => { const p = box.querySelector(".dpop"); if (p) p.remove(); document.removeEventListener("mousedown", out, true); window.removeEventListener("scroll", close, true); document.removeEventListener("keydown", key, true); };
  const key = e => { if (e.key === "Escape" && box.querySelector(".dpop")) { e.preventDefault(); e.stopPropagation(); close(); btn.focus(); } };   // only the calendar closes, not what it lies on
  const out = e => { if (!box.contains(e.target)) close(); };
  const draw = () => {
    const y = cur.getFullYear(), m = cur.getMonth(), first = (new Date(y, m, 1).getDay() + 6) % 7, days = new Date(y, m + 1, 0).getDate();
    const cells = [...Array(first)].map(() => "<span></span>").concat([...Array(days)].map((_, i) => {
      const d = isoDay(new Date(y, m, i + 1));
      return `<button type="button" data-d="${d}" class="${esc(d === inp.value ? "on" : "")} ${esc(d === max ? "today" : "")}" ${esc(d > max || (min && d < min) ? "disabled" : "")}>${i + 1}</button>`;
    }));
    let p = box.querySelector(".dpop");
    if (!p) { box.insertAdjacentHTML("beforeend", '<div class="dpop"></div>'); p = box.querySelector(".dpop"); }
    const next = isoDay(new Date(y, m + 1, 1)) <= max, prev = !min || isoDay(new Date(y, m, 0)) >= min, prevY = !min || isoDay(new Date(y - 1, m + 1, 0)) >= min;
    p.innerHTML = `<div class="dph"><button type="button" data-n="-12" ${esc(prevY ? "" : "disabled")} title="Previous year">«</button><button type="button" data-n="-1" ${esc(prev ? "" : "disabled")} title="Previous month">‹</button>
      <b>${esc(cur.toLocaleDateString(undefined, { month: "long", year: "numeric" }))}</b>
      <button type="button" data-n="1" ${esc(next ? "" : "disabled")} title="Next month">›</button><button type="button" data-n="12" ${isoDay(new Date(y + 1, m, 1)) <= max ? "" : "disabled"} title="Next year">»</button></div>
      <div class="dpw">${[...Array(7)].map((_, i) => `<i>${esc(new Date(2024, 0, 1 + i).toLocaleDateString(undefined, { weekday: "short" }).slice(0, 2))}</i>`).join("")}</div><div class="dpg">${cells.join("")}</div>
      <div class="dpf">${clear ? `<button type="button" class="dpclear" data-clear>${esc(clear.label)}</button>` : ""}<button type="button" data-today>${esc(endLabel)}</button></div>`;
    if (float) {
      const r = btn.rvRect(), h = p.rvRect().height;
      p.classList.add("dpfix");
      p.style.left = Math.max(8, Math.min(r.left, zW() - 276)) + "px";
      p.style.top = (r.bottom + 8 + h > zH() - 8 && r.top - h - 8 > 8 ? r.top - h - 8 : r.bottom + 8) + "px";
    }
  };
  btn.onclick = () => {
    if (box.querySelector(".dpop")) { close(); return; }
    cur = parseDay(inp.value); cur.setDate(1); draw();
    document.addEventListener("mousedown", out, true);
    document.addEventListener("keydown", key, true);
    if (float) window.addEventListener("scroll", close, true);
  };
  box.addEventListener("click", e => {
    const n = e.target.closest("[data-n]");
    if (n && !n.disabled) { cur.setMonth(cur.getMonth() + Number(n.dataset.n)); draw(); return; }
    if (clear && e.target.closest("[data-clear]")) { close(); clear.run(); return; }
    const d = e.target.closest("[data-d]") || (e.target.closest("[data-today]") ? { dataset: { d: max } } : null);
    if (d && !d.disabled) { inp.value = d.dataset.d; show(); close(); onPick(d.dataset.d); }
  });
}
