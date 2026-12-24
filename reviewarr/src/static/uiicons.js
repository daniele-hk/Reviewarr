/* ======================================================================
   DRAWN ICONS (0.9.6, mockup v117): the small icons of buttons, in the same line as the ones of the menu (the symbols are
   in index.html). They replace characters that every system draws its own way. Also the switch between the views of a
   list (moved here from app.js). Loads before the pages; esc (app.js) is used at call time.
   ====================================================================== */
const ico = name => `<svg class="uic" viewBox="0 0 24 24" aria-hidden="true"><use href="#i-${esc(name)}"/></svg>`;

/* the views of a list as icons; extra: the name of a view this page calls its own way */
function viewSwitch(id, mode, modes = ["grid", "list", "banner"], extra = {}) {
  const names = Object.assign({ grid: "Posters", cards: "Cards", list: "List", banner: "Banners", coll: "Collections" }, extra);
  return `<div class="seg" id="${esc(id)}">${modes.map(m => `<span data-m="${esc(m)}" class="${esc(m === mode ? "on" : "")}" title="${esc(names[m])}">${m === "coll" ? "◫" : ico(m)}</span>`).join("")}</div>`;
}
