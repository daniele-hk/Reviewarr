/* ======================================================================
   MENU PILLS (0.9.9, mockup v133): a pill that opens a small window with more choices, for what would make a row of
   pills too long: the extra filters of My reviews, the older years and the people of Stats.
   One is open at a time; a click outside or Esc closes it. A page that draws itself again keeps its menu open.
   Uses app.js helpers at call time (esc, showTip, hideTip), so it loads before app.js.
   ====================================================================== */
let pillOpen = "";   // the id of the open one

/* id, the words on the pill, the choices (HTML, already escaped by the caller), opt: { on, cls, name (read aloud), tip } */
function pillMenu(id, label, rows, opt = {}) {
  const open = pillOpen === id;
  return `<span class="pillm ${esc(opt.cls || "")}" id="${esc(id)}"><button type="button" class="chip ${esc(opt.on ? "on" : "")}" data-pillm aria-expanded="${esc(String(open))}" ${opt.name ? `aria-label="${esc(opt.name + ": " + label)}"` : ""} ${opt.tip ? `data-tip="${esc(opt.tip)}"` : ""}><span>${esc(label)}</span><i aria-hidden="true">▾</i></button><span class="pillw" ${open ? "" : "hidden"}>${rows}</span></span>`;
}
function pillShut(focus) {
  const box = pillOpen && $(pillOpen); pillOpen = "";
  if (!box) return;
  box.querySelector(".pillw").hidden = true;
  const b = box.querySelector("[data-pillm]"); b.setAttribute("aria-expanded", "false");
  if (focus) b.focus();
}
document.addEventListener("click", e => {
  const b = e.target.closest("[data-pillm]"), at = e.target.closest(".pillm");
  if (!b) { if (pillOpen && e.target.isConnected && !(at && at.id === pillOpen)) pillShut(); return; }
  const again = pillOpen === at.id;
  pillShut(); hideTip();
  if (again) return;
  pillOpen = at.id; at.querySelector(".pillw").hidden = false; b.setAttribute("aria-expanded", "true");
});
document.addEventListener("keydown", e => { if (e.key === "Escape" && pillOpen) pillShut(true); });
window.addEventListener("hashchange", () => pillShut());
function pillTip(t) {
  showTip(t, esc(t.dataset.tip));
  const list = t.closest(".pillw"), tip = $("tip"); if (!list) return;   // in the open list: at its left, so it covers no other name
  const r = t.rvRect();
  tip.style.left = Math.max(8, list.rvRect().left - tip.offsetWidth - 8) + "px"; tip.style.top = r.top + (r.height - tip.offsetHeight) / 2 + "px";
}
/* the accounts of a person: only when the name is pointed at, or reached with the keyboard */
for (const [on, off] of [["mouseover", "mouseout"], ["focusin", "focusout"]]) {
  document.addEventListener(on, e => { const t = e.target.closest(".pillm [data-tip]"); if (t) pillTip(t); });
  document.addEventListener(off, e => { if (e.target.closest(".pillm [data-tip]")) hideTip(); });
}

/* Stats: the years. On the computer up to five are all there; of more, the last four and "Earlier"; on the phone one pill */
function yearPills(years, period) {
  const pill = (p, text) => `<button type="button" class="chip ${esc(String(p) === period ? "on" : "")}" data-p="${esc(p)}">${esc(text)}</button>`;
  const grid = list => `<span class="pillg">${list.map(y => `<button type="button" class="${esc(String(y) === period ? "on" : "")}" data-p="${esc(y)}">${esc(y)}</button>`).join("")}</span>`;
  const near = years.length > 5 ? years.slice(0, 4) : years, far = years.slice(near.length), old = far.some(y => String(y) === period);
  return `<div class="chips" id="speriod">${pill("all", "All time")}<span class="yrw">${near.map(y => pill(y, y)).join("")}${far.length ? pillMenu("syold", old ? period : "Earlier", grid(far), { on: old, name: "Earlier years" }) : ""}</span>${years.length ? pillMenu("syear", period === "all" ? "Year" : period, grid(years), { on: period !== "all", cls: "yrn", name: "Year" }) : ""}</div>`;
}

/* Stats, admins: whose plays. Only the name; the accounts it brings together show when it is pointed at (a touch screen, that cannot point, writes them small in the list) */
function peoplePill(list, cur) {
  const users = list.filter(p => p.group === "users"), others = list.filter(p => p.group !== "users"), now = list.find(p => String(p.id) === String(cur));
  const row = p => `<button type="button" class="${esc(String(p.id) === String(cur) ? "on" : "")}" data-who="${esc(p.id)}" ${p.where ? `data-tip="${esc(p.where)}"` : ""}><b>${esc(p.name)}</b>${p.where ? `<small>${esc(p.where)}</small>` : ""}</button>`;
  const part = (name, l) => l.length ? `<em>${esc(name)}</em>${l.map(row).join("")}` : "";
  return pillMenu("suser", now ? now.name : "All users", `<span class="pilll">${row({ id: "all", name: "All users" })}${part("Reviewarr users", users)}${part("Other people (no Reviewarr account)", others)}</span>`,
    { cls: "end", name: "Plays of", tip: now && now.where });
}
