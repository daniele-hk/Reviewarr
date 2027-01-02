/* ======================================================================
   THE STATE OF A PAGE (0.9.9): the message of a page that could not be read, with Try again (never "nothing here", which
   would be untrue), and the name of the browser's tab.
   Uses app.js helpers at call time (page, esc, route, stopLoading...), so it loads before app.js.
   ====================================================================== */
/* a server error, no connection, or something unexpected in the data */
const failedHTML = (what, msg) => `<div class="empty"><p>${esc(what)}${msg ? " " + esc(/[.!?…]$/.test(msg) ? msg : msg + ".") : ""}</p><button type="button" id="pgagain">Try again</button></div>`;
function pageFailed(msg) {
  stopLoading();
  page.innerHTML = failedHTML("This page could not be opened.", msg);
  $("pgagain").onclick = () => route();
}
/* `has` is a part that every good answer carries: without it the page says that it failed. A page that is only read again
   by itself (soft) stays as it was. Returns true when there is nothing to draw */
function notRead(has, j, soft) {
  if (has) return false;
  if (!soft && !(j && j.login)) pageFailed(j && j.msg);
  return true;
}
/* the same inside a page that has more than one part: a box of Settings */
function boxFailed(box, msg, again) {
  if (!box) return;
  box.innerHTML = failedHTML("This could not be read.", msg);
  box.querySelector("#pgagain").onclick = again;
}
/* a part further down a title page (Cast, More like this) that did not come: one quiet line under its name, the rest of the page is fine */
function partFailed(box, name, again) {
  box.innerHTML = `<div class="h2" style="margin-top:34px">${esc(name)}</div><p class="small muted" style="margin:-4px 0 0">This could not be read. <button type="button" class="linkbtn">Try again</button></p>`;
  box.querySelector("button").onclick = e => { e.target.disabled = true; again(); };
}
/* "The Bear (2022) · Reviewarr": the open tabs and the browser's history can be told apart */
function tabName() {
  const h = page.querySelector("h1"), home = !current || current === "home";
  const name = home || !h ? "" : current === "support" ? "Support" : /^(title|ref)\//.test(current) && T && page.querySelector(".hero") ? T.label || T.title : h.textContent;
  document.title = (name ? String(name).replace(/\s+/g, " ").trim().slice(0, 120) + " · " : "") + "Reviewarr";
}

/* 0.9.9: an answer that arrives late. A section of Settings is drawn only while it is the one open */
const setHere = (...k) => !!setTab && k.includes(setTab.k) && !!$("sbox");
/* a section drawn again keeps what was typed and not saved yet (never a password): const back = typedKept(); draw; back() */
function typedKept() {
  const l = [...document.querySelectorAll("#sbox input[id]")].filter(i => /^(text|number|url|search)$/.test(i.type) && i.value !== i.defaultValue).map(i => [i.id, i.value, i.defaultValue]);
  return () => l.forEach(([id, v, was]) => { const i = $(id); if (i && i.defaultValue === was) i.value = v; });
}
/* the window open now, seen again after an answer: false when it was closed or another one took its place */
const winStill = () => { const w = $("modalbox").firstElementChild; return () => !$("modal").hidden && !!w && w.isConnected; };
/* something is being written on a title page: it is not drawn again under the user's hands */
const titleBusy = () => !!(QN.open || (E && (E.dirty || E.tab === "edit")));
/* choices pressed one after the other: each save waits for the one before and starts from what that one left */
let saveLine = Promise.resolve();
const inLine = fn => (saveLine = saveLine.then(fn, fn));

/* a change made with a click: true when the server took it, else it says why nothing changed */
async function took(path, data, msg) {
  const r = await api(path, data);
  if (r.ok === false) toast(r.msg || msg || "Could not save", true);
  return r.ok !== false;
}
