/* ======================================================================
   0.8.8 PLEX WATCHLIST: "Allow on plex.tv" in Discover › Requests › My lists › Link a list, and
   "Allow again" on a watchlist card. The same plex.tv sign-in as Link Plex: app.plex.tv opens in a new tab and this
   page asks every 2 s (at once when you come back to it) until plex.tv says yes. The SERVER then links the watchlist
   by itself (back from plex.tv the list must be there, no Link, no reload); after a reload the page
   picks up a sign-in still waiting. The key never reaches the page.
   Uses app.js helpers at call time (api, esc, toast, $, modal, closeModal, safeHref, current), so it loads before app.js.
   ====================================================================== */
const plexwl = { timer: null, box: null, url: "", busy: false, base: "/api/requests/plexwl", done: null };   // 0.8.15: base / done for Settings › My servers
function plexwlStop() { if (plexwl.timer) { clearTimeout(plexwl.timer); plexwl.timer = null; } plexwl.box = null; }

/* the Plex row of the Link a list form (or of the Allow again window). intent() gives {name, opts} or {reauth: id} */
function plexwlBox(box, plexInfo, intent) {
  if (!plexInfo || !plexInfo.linked) {
    plexwlStop();
    box.innerHTML = `<span class="rcbad">Link Plex first</span> in <a href="#/settings/media">Settings › My servers</a>: ${esc("the watchlist must belong to the Plex account you watch with.")}`;
    return;
  }
  if (plexInfo.allowed) {   // 0.8.15: allowed in Settings › My servers: no second plex.tv sign-in
    plexwlStop();
    box.innerHTML = `<span class="small muted">${esc("Already allowed on plex.tv (Settings › My servers): press Link.")}</span>`;
    return;
  }
  if (plexInfo.waiting > 0) { plexwlWait(box, plexInfo.waiting); return; }   // a sign-in started before a reload
  plexwlStop();
  box.innerHTML = `<button type="button" class="btn-g btn-s rcplexbtn" data-wl="go">Allow on plex.tv</button>
    <div class="small muted" style="margin-top:5px">${esc("Use the account linked on this Reviewarr: ")}<b>${esc(plexInfo.account || "?")}</b>${esc(". Once allowed, the watchlist is linked by itself.")}</div>`;
  box.querySelector("[data-wl=go]").onclick = () => plexwlAllow(box, intent ? intent() : {});
}

async function plexwlAllow(box, body, opts) {
  plexwl.base = (opts && opts.base) || "/api/requests/plexwl";
  plexwl.done = (opts && opts.done) || null;
  const tab = window.open("", "_blank");   // opened on the click, so no pop-up blocker stops it
  if (tab) tab.opener = null;
  const r = await api(plexwl.base + "/start", body || {});
  if (!r.ok) { if (tab) tab.close(); toast(r.msg || "plex.tv did not answer", true); return; }
  plexwl.url = safeHref(r.url);
  if (tab) tab.location.href = plexwl.url;
  plexwlWait(box, 15 * 60);
}

function plexwlShow(left) {
  const box = plexwl.box; if (!box || !document.body.contains(box)) return;
  box.innerHTML = `<span class="small muted">${esc("Waiting for plex.tv… " + Math.floor(left / 60) + ":" + String(left % 60).padStart(2, "0") + " left · ")}</span><a href="#" data-wl="no">Cancel</a>
    ${plexwl.url ? `<div class="small muted" style="margin-top:4px">Window blocked or closed? <a href="${esc(safeHref(plexwl.url))}" target="_blank" rel="noopener noreferrer">Open plex.tv again</a></div>` : ""}`;
  box.querySelector("[data-wl=no]").onclick = async e => { e.preventDefault(); const base = plexwl.base; plexwlStop(); await api(base + "/cancel", {}); plexwlDone(); };
}

function plexwlWait(box, left) {
  if (plexwl.timer) clearTimeout(plexwl.timer);
  plexwl.box = box;
  plexwlShow(left);
  plexwl.timer = setTimeout(plexwlPoll, 2000);
}

async function plexwlPoll() {
  if (plexwl.timer) { clearTimeout(plexwl.timer); plexwl.timer = null; }
  if (plexwl.busy || !plexwl.box) return;
  plexwl.busy = true;
  const c = await api(plexwl.base + "/check", {});
  plexwl.busy = false;
  if (!plexwl.box) return;   // cancelled meanwhile
  if (c.ok && c.waiting) { plexwlShow(c.left); plexwl.timer = setTimeout(plexwlPoll, 2000); return; }
  plexwlStop();
  if (!c.ok) { toast(c.msg || "plex.tv said no", true); plexwlDone(); return; }
  toast(plexwl.done ? "Plex watchlist allowed for " + c.account + (c.count != null ? " · " + c.count + " titles on it" : "")
    : "Plex watchlist linked as " + c.account + (c.count != null ? " · " + c.count + " titles on it, only noted" : ""));
  plexwlDone();
}

/* back on this tab after allowing on plex.tv: ask at once, not at the next tick */
document.addEventListener("visibilitychange", () => { if (!document.hidden && plexwl.box) plexwlPoll(); });

function plexwlDone() {
  const done = plexwl.done;
  plexwl.done = null; plexwl.base = "/api/requests/plexwl";
  if (done) { done(); return; }   // 0.8.15: Settings › My servers draws its own line again
  if ($("wl-again")) closeModal();
  if (typeof current !== "undefined" && current === "discover/requests/lists") viewRequests("lists");
}

/* Allow again, on a card whose key plex.tv refused: a small window with the same box */
function plexwlReauth(l) {
  modal(`<h3 style="margin-top:0">${esc("Allow " + l.label + " again")}</h3>
    <p class="small muted">${esc("plex.tv no longer accepts the key (signed out of all devices, or Reviewarr removed from plex.tv › Authorized devices). Allow it again with " + (l.account || "the same account") + ".")}</p>
    <div id="wl-again"></div><div class="row" style="margin-top:14px"><span class="sp"></span><button type="button" class="btn-g" id="wl-ano">Close</button></div>`);
  $("wl-ano").onclick = () => { if (plexwl.box) api("/api/requests/plexwl/cancel", {}); plexwlStop(); closeModal(); };
  plexwlBox($("wl-again"), { linked: true, account: l.account }, () => ({ reauth: l.id }));
}
