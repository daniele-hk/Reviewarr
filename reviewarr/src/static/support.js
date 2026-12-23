/* ======================================================================
   SUPPORT (0.9.3): the heart beside the version and its page, #/support. Only links: a donation is made on the other
   site, Reviewarr never sees it, and nothing in the app depends on it. No address = no button; no button = no heart.
   Uses app.js helpers at call time (page, esc, safeHref), so it loads before app.js.
   ====================================================================== */
const SUPPORT_WAYS = [
  { url: "https://ko-fi.com/reviewarr", text: "Once, the amount you like", open: "Open Ko-fi" },
  { url: "https://github.com/sponsors/daniele-hk", text: "Every month or once", open: "Open GitHub Sponsors" }
];
const SUPPORT_REPO = "https://github.com/daniele-hk/reviewarr";
const supportWays = () => SUPPORT_WAYS.filter(w => /^https:\/\//.test(w.url));

function supportHearts() { document.querySelectorAll("[data-support]").forEach(a => { a.hidden = !supportWays().length; }); }

function viewSupport() {
  const out = (url, text, cls) => `<a class="${esc(cls)}" href="${esc(safeHref(url))}" target="_blank" rel="noopener noreferrer">${esc(text)} ↗</a>`;
  const ways = supportWays().map((w, i) => `<div>${out(w.url, w.open, i ? "btn" : "btn btn-p")}<small>${esc(w.text)}</small></div>`).join("");
  page.innerHTML = `<div class="sppage">
    <div class="sphero"><img src="/static/icon-180.png" alt="" width="104" height="104"><div><h1>Thank you for using Reviewarr</h1>
      <p>I build it in my free time, because I love movies and I like to remember them. It is free, with every feature included. If it has earned a place in your evenings and you feel like buying me a coffee, it really makes my day.</p></div></div>
    ${ways ? `<div class="spways">${ways}</div><p class="spnote">${esc(supportWays().length > 1 ? "They open" : "It opens")} in a new tab. A donation is a gift: it happens there, Reviewarr never sees it, and nothing changes in the app.</p>` : ""}
    <div class="spfree"><h2>Other ways to help, just as welcome</h2><p>A star helps other people find the project. A clear bug report helps everyone who uses it.</p>
      <div class="splinks">${out(SUPPORT_REPO, "Star it on GitHub", "")}${out(SUPPORT_REPO + "/issues/new?template=bug.yml", "Report a problem", "")}${out(SUPPORT_REPO + "/issues/new?template=idea.yml", "Share an idea", "")}</div></div>
    <p class="spbye">Enjoy your next movie. And write down what you thought of it.</p></div>`;
}
document.addEventListener("DOMContentLoaded", supportHearts);
