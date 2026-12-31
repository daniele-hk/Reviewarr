/* ======================================================================
   SUPPORT (0.9.3): the heart beside the version and its page, #/support. Only links: a donation is made on the other
   site, Reviewarr never sees it, and nothing in the app depends on it. No address = no button; no button = no heart.
   Uses app.js helpers at call time (page, esc, safeHref) and ico of uiicons.js, so it loads before app.js.
   ====================================================================== */
const SUPPORT_WAYS = [
  { url: "https://ko-fi.com/reviewarr", text: "Once, the amount you like", open: "Open Ko-fi", icon: "cup" },
  { url: "https://github.com/sponsors/daniele-hk", text: "Every month or once", open: "Open GitHub Sponsors", icon: "heart" }
];
const SUPPORT_REPO = "https://github.com/daniele-hk/reviewarr";
const supportWays = () => SUPPORT_WAYS.filter(w => /^https:\/\//.test(w.url));

function supportHearts() { document.querySelectorAll("[data-support]").forEach(a => { a.hidden = !supportWays().length; }); }

/* 0.9.9 (mockup v133): one card with the two ways, both buttons alike; under it the other ways to help */
function viewSupport() {
  const out = (url, inside, cls) => `<a class="${esc(cls)}" href="${esc(safeHref(url))}" target="_blank" rel="noopener noreferrer">${inside}</a>`;
  const ways = supportWays().map(w => `<div>${out(w.url, `${ico(w.icon)} ${esc(w.open)} ↗`, "btn")}<small>${esc(w.text)}</small></div>`).join("");
  const help = (path, icon, name, text) => out(SUPPORT_REPO + path, `<span class="spic">${ico(icon)}</span><span><b>${esc(name)} ↗</b><small>${esc(text)}</small></span>`, "panel");
  page.innerHTML = `<div class="sppage"><div class="panel spcard"><img src="/static/icon-180.png" alt="" width="104" height="104"><h1>Thank you for using Reviewarr</h1>
      <p>I build it in my free time, because I love movies and I like to remember them. It is free, with every feature included. If it has earned a place in your evenings and you feel like buying me a coffee, it really makes my day.</p>
      ${ways ? `<div class="spways">${ways}</div><p class="spnote">${esc(supportWays().length > 1 ? "They open" : "It opens")} in a new tab. A donation is a gift: it happens there, Reviewarr never sees it, and nothing changes in the app.</p>` : ""}</div>
    <div class="sphelp">${help("", "star", "Star it on GitHub", "Others find it more easily")}${help("/issues/new?template=bug.yml", "bug", "Report a problem", "A clear report helps everyone")}${help("/issues/new?template=idea.yml", "idea", "Share an idea", "What would you like to see?")}</div>
    <p class="spbye">Enjoy your next movie. And write down what you thought of it.</p></div>`;
}
document.addEventListener("DOMContentLoaded", supportHearts);
