/* ======================================================================
   REVIEWS PEOPLE SHARE (0.9.7, version A of mockup v127): what the others of this Reviewarr wrote about a title.
   On the title page: their faces beside the tabs, their cards right under your own review (which is then cut at ten
   lines, with "Read it all"). A card opens the review on its own page (#/review/<id>). In the editor: who can read
   yours and, when others can, whether it contains spoilers. My reviews › Select: the same for many at once.
   Private unless its author says otherwise; server side in shared.py. Uses app.js helpers at call time.
   ====================================================================== */
const shOn = () => !!(T && T.people);
const shList = () => (shOn() && T.people.reviews) || [];
const shHue = n => [...String(n || "")].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7);   // the same colour for the same person
const shFace = (r, cls = "") => `<i class="sh-av ${esc(cls)}" style="--h:${esc(shHue(r.name))}">${r.photo ? `<img src="/api/shared/photo/${esc(encodeURIComponent(r.name))}" alt="">` : esc((r.name || "?").slice(0, 1))}</i>`;
const shScore = r => r.rating == null ? "" : `<i class="rb3 me ${esc(mrc(r.rating))}">${esc(fmtN(r.rating))}</i>`;

/* ---------- the title page ---------- */
function shFacesHTML() {
  const seen = new Set(), who = shList().filter(r => !seen.has(r.name) && seen.add(r.name));   // the newest review of each
  if (!who.length) return "";
  const rated = who.filter(r => r.rating != null), avg = rated.length ? rated.reduce((s, r) => s + r.rating, 0) / rated.length : null;
  return `<button type="button" class="sh-faces" id="shfaces" title="${esc(who.map(r => r.name).slice(0, 12).join(", ") + (who.length > 12 ? " and " + (who.length - 12) + " more" : ""))}">${who.slice(0, 3).map(r => shFace(r)).join("")}${who.length > 3 ? `<i class="sh-av sh-plus">+${esc(who.length - 3)}</i>` : ""}<span>${
    who.length === 1 ? `<b>${esc(who[0].name)}</b>${avg == null ? " reviewed it" : ` · <b>${esc(fmtN(avg))}</b>`}` : avg == null ? esc(who.length + " reviews") : `<b>${esc(avg.toFixed(1).replace(/\.0$/, ""))}</b> average`}</span></button>`;
}
function shCardsHTML() {
  const l = shList();
  if (!l.length) return "";
  // who only gave a rating: the same card, the rating large in the middle (A of mockup v128); there is no page to open
  const rated = r => `<div class="sh-card"><span class="sh-top">${shFace(r)}<span><b>${esc(r.name)}</b><small>${esc(fmtDate(r.created))}</small></span></span>
      <span class="sh-only big ${esc(mrc(r.rating))}">${esc(fmtN(r.rating))}<small> /10</small></span><small class="sh-ro">Rating only</small></div>`;
  const card = r => !r.sid ? rated(r) : `<a class="sh-card" href="#/review/${esc(r.sid)}"><span class="sh-top">${shFace(r)}<span><b>${esc(r.name)}</b><small>${esc(fmtDate(r.created))}</small></span>${shScore(r)}</span>
      ${r.title ? `<b class="sh-ti">${esc(r.title)}</b>` : ""}${r.spoilers === "no" ? `<p>${esc(r.start)}</p>` : `<p class="sh-cov">${ico("eye")} ${esc(r.spoilers === "yes" ? "Contains spoilers. Open it to read." : "May contain spoilers. Open it to read.")}</p>`}<small class="sh-cm">${cmCount(r.comments)}</small></a>`;
  return `<div class="h2" style="margin-top:34px">${esc(l.some(r => r.sid) ? "Reviews" : "Ratings")} from other users <span class="pill">${esc(l.length)}</span></div>${rowHTML(l.map(card).join(""), "sh-row" + (l.length > 3 ? " many" : l.length > 2 ? " three" : ""))}`;
}
function shWireTitle() {
  if ($("shfaces")) $("shfaces").onclick = () => $("shbox").scrollIntoView({ behavior: "smooth", block: "center" });
  if ($("shbox")) syncArrows($("shbox"));
}
/* your own review never pushes the others' off the page: ten lines, then a click. Only when there are others, and only
   when it hides more than three lines */
let shWhole = null;
function shCut(box) {
  const b = box.querySelector(".rev .body");
  if (!b || !shList().length) return;
  b.classList.add("sh-cut");
  if (b.scrollHeight <= b.clientHeight * 1.3) { b.classList.remove("sh-cut"); return; }
  b.insertAdjacentHTML("afterend", '<button type="button" class="linkbtn sh-more" id="shmore"></button>');
  const show = () => { b.classList.toggle("sh-cut", shWhole !== T); $("shmore").textContent = shWhole === T ? "Show less" : "Read it all"; $("shmore").setAttribute("aria-expanded", String(shWhole === T)); };
  const flip = () => { shWhole = shWhole === T ? null : T; show(); if (shWhole !== T) b.scrollIntoView({ block: "nearest" }); };
  $("shmore").onclick = flip;
  if (matchMedia("(hover:hover) and (pointer:fine)").matches) {   // with a mouse the text itself opens and closes; a finger would do it by accident
    b.classList.add("sh-click"); b.title = "Click to open or close";
    // only a plain click: not the one that ends or takes away a selection, nor a double click, which selects a word
    let had = false, wait = 0, at = 0;
    const picked = () => !!String(getSelection());
    b.onmousedown = () => { had = picked(); };
    b.onclick = e => {
      clearTimeout(wait);
      if (e.detail === 2 && Date.now() - at < 600) { at = 0; flip(); return; }   // a slow double click: the first one had flipped it already, back as it was
      if (!had && e.detail < 2 && !picked()) wait = setTimeout(() => { if (b.isConnected && !picked()) { at = Date.now(); flip(); } }, 160);
    };
  }
  show();
}
/* on your review: that it is shared, and the question still open about spoilers */
const shMark = rv => shOn() && rv.shared && rv.sid ? `<a class="sh-on" href="#/review/${esc(rv.sid)}" title="${esc("People here can read it: see it as they do")}">${ico("eye")} Shared here${esc((T.people.talk || {})[rv.sid] ? " · " + plural(T.people.talk[rv.sid], "comment") : "")}</a>` : "";
const shAskHTML = rv => shOn() && rv.shared && !rv.spoilers ? `<div class="sh-ask" id="shask"><span>The others see this review covered, because it may contain spoilers. Does it?</span><button type="button" class="btn-s" data-sp="yes">Yes</button><button type="button" class="btn-s" data-sp="no">No</button></div>` : "";
function shAskWire() {
  if (!$("shask")) return;
  $("shask").onclick = async e => {
    const b = e.target.closest("[data-sp]"); if (!b) return;
    const t = T, r = await api("/api/reviews/bulk", { refs: [t.ref], action: "spoilers", spoilers: b.dataset.sp, seen: { [t.ref]: (t.review || {}).updated || "" } });
    if (T !== t) return;   // another title is open: the answer was about the one before
    if (!r.ok || r.stale) { toast(r.msg || "This review changed after the page was opened: reload it", true); return; }
    const yes = b.dataset.sp === "yes";   // as the server: "No" is about the review in front, one written before and marked with spoilers stays covered
    if (T.review) T.review.spoilers = b.dataset.sp;
    rvList().forEach(x => { if (yes || !x.id || x.spoilers !== "yes") x.spoilers = b.dataset.sp; });
    if (yes) [T.draft].concat(Object.values(T.more_drafts || {})).forEach(d => { if (d && d.shared != null) d.spoilers = "yes"; });
    toast(b.dataset.sp === "yes" ? "Marked: contains spoilers" : "Marked: no spoilers"); renderTab();
  };
}

/* ---------- the editor ---------- */
/* what the editor starts from: the draft's choice, else the saved review's, else the user's setting for new ones */
function shInto(e, draft, rv) {
  const people = shOn() ? T.people : {};
  e.share = draft && draft.shared != null ? !!draft.shared : rv && (rv.title || rv.body) ? !!rv.shared : people.new === true;
  e.spoil = (draft && draft.shared != null ? draft.spoilers : rv && rv.spoilers) || "";
  e.wasSpoil = (rv && rv.spoilers) || "";
  e.wasShared = !!(rv && rv.shared);   // 0.9.8: made private from another page since: the server asks again
}
const shArgs = () => shOn() ? { shared: !!E.share, spoilers: E.spoil || "", was_shared: !!E.wasShared, was_spoilers: E.wasSpoil || "" } : {};
/* and that it has spoilers: the answer is Yes, until it is changed here */
function shCovered(msg) {
  const x = E.target && E.target.mode === "older" ? rvList().find(r => r.id === E.target.id) : T.review;
  if (x) x.spoilers = "yes";
  E.spoil = E.wasSpoil = "yes";
  renderTab();
  if ($("e-msg")) $("e-msg").textContent = msg;
}
/* the server says it is private now: the choice starts again from Only me */
function shTakenBack(msg) {
  const x = E.target && E.target.mode === "older" ? rvList().find(r => r.id === E.target.id) : T.review;
  if (x) x.shared = 0;
  E.share = E.wasShared = false;
  renderTab();
  if ($("e-msg")) $("e-msg").textContent = msg;
}
const shSeg = (id, opts, on, label) => `<span class="seg" id="${esc(id)}" role="group" aria-label="${esc(label)}">${opts.map(([v, l, i]) => `<span data-v="${esc(v)}" class="${esc(v === on ? "on" : "")}">${i ? ico(i) + " " : ""}${esc(l)}</span>`).join("")}</span>`;
function shRowHTML() {
  if (!shOn() || !(T.people.others || E.share)) return "";   // nobody else here: nothing to ask
  return `<div class="sh-who" id="shwho"><label class="fl">Who can read it</label><div class="row" style="gap:10px 22px">${shSeg("e-share", [["me", "Only me", "lock"], ["all", "People here", "eye"]], E.share ? "all" : "me", "Who can read it")}
    <span class="sh-spq" id="e-spq" title="Does it contain spoilers?"><span>Spoilers?<small id="e-spo" ${esc(E.share ? "hidden" : "")}> optional</small></span>${shSeg("e-spoil", [["yes", "Yes"], ["no", "No"]], E.spoil, "Contains spoilers?")}</span></div>
    ${T.people.ratings ? `<div class="small muted" id="e-shr" style="margin-top:8px" ${esc(E.share ? "hidden" : "")}>The others still see your rating, not the text. <a class="score" href="#/settings/reviews/sharing">Change</a></div>` : ""}</div>`;
}
function shRowWire(touch) {
  if (!$("shwho")) return;
  const pick = (box, fn) => { $(box).onclick = e => { const o = e.target.closest("[data-v]"); if (!o) return; fn(o.dataset.v); $(box).querySelectorAll("[data-v]").forEach(x => { x.classList.toggle("on", x === o); }); touch(); }; };
  /* the question is on the bar of Save, always in sight, at its right end; on the phone, where the bar is small, only when
     the review is shared (then Save needs the answer), else it stays beside Who can read it */
  const q = $("e-spq"), row = q.parentElement, pc = document.querySelector(".savebar"), ph = document.querySelector(".edbar");
  const place = () => { if (pc) pc.insertBefore(q, pc.querySelector(".edicons")); else if (ph && E.share) ph.querySelector(".msg").after(q); else row.append(q); };
  place();
  pick("e-share", v => { E.share = v === "all"; place(); $("e-spo").hidden = E.share; if ($("e-shr")) $("e-shr").hidden = E.share; edClear("e-spq"); });
  pick("e-spoil", v => { E.spoil = v; edClear("e-spq"); });
}
/* Save stays lit: pressed too early it says everything that is missing and marks it in red, instead of being grey for a
   reason nobody tells. Gives the names of what is missing */
const edPlain = s => s.toLowerCase().replace(/\s+/g, " ").replace(/[\s.!?…]+$/, "").trim();   // as reviewstack.twice() on the server
function edMissing() {
  const words = E.title.trim() || E.body.trim(), out = [];
  if (!words && E.target && E.target.mode === "again") out.push(["e-body", "Write what you think this time."]);   // a second review is made of words
  else if (!words && E.rating == null) out.push(["rate", "Nothing to save yet: pick a rating or write something."], ["e-body", ""]);
  if (E.body.trim() && E.title.trim() && edPlain(E.title) === edPlain(E.body)) out.push(["e-title", "The title and the review are the same: change one, or leave the title empty."]);
  if (words && shOn() && E.share && !E.spoil) out.push(["e-spq", "Say whether it contains spoilers."]);
  return out;
}
function edClear(id) { if ($(id)) $(id).classList.remove("ed-miss"); if (!document.querySelector(".ed-miss") && $("e-msg")) $("e-msg").textContent = ""; }
/* something was written or picked: the marks of an empty review go */
function edDone() { edClear("e-title"); if ((E.rating != null && !(E.target && E.target.mode === "again")) || E.title.trim() || E.body.trim()) { edClear("rate"); edClear("e-body"); } }
function edCheck() {
  document.querySelectorAll(".ed-miss").forEach(x => x.classList.remove("ed-miss"));
  const m = edMissing();
  if (!m.length) return true;
  m.forEach(([id]) => { if ($(id)) $(id).classList.add("ed-miss"); });
  $("e-msg").textContent = m.map(x => x[1]).filter(Boolean).join(" ");
  if (!$(m[0][0]).closest(".savebar,.edbar")) $(m[0][0]).scrollIntoView({ behavior: "smooth", block: "center" });
  return false;
}
/* every word of a saved review was taken out: Save would keep the rating alone, so it asks */
async function edEmptied() {
  const x = !E.target ? T.review : E.target.mode === "older" ? rvList().find(r => r.id === E.target.id) : null;
  return !x || !(x.title || x.body) || !!(E.title.trim() || E.body.trim()) || await ask("The review has no words any more. Save only the rating? The text you had written is erased.", "Erase the text", true);
}
/* the first time a review is shared: the next ones too? The answer is the setting in Settings › Reviews */
async function shFirst(rv) {
  if (!shOn() || !rv || !rv.shared || T.people.new != null) return;
  modal(`<h3>Your review is shared</h3><p class="note">Everybody with an account on this Reviewarr can read it, with your name. Share the next ones you write too? You can still choose for each review, and change this in Settings › Reviews.</p>
    <div class="row" style="margin-top:14px"><span class="sp"></span><button type="button" class="btn-g" id="sh-no">No, only this one</button><button type="button" class="btn-p" id="sh-yes">Yes, the next ones too</button></div>`);
  const t = T, say = async on => { closeModal(); const r = await api("/api/me/share-new", { on }); if (r.ok) { t.people.new = on; toast(on ? "New reviews are shared" : "New reviews stay private"); } else toast(r.msg || "Could not save", true); };
  $("sh-no").onclick = () => say(false); $("sh-yes").onclick = () => say(true);
}

/* ---------- a review on its own page ---------- */
async function viewShared(sid, cid) {   // cid: the comment a notice is about
  const still = pageStill(), r = await api("/api/shared/" + encodeURIComponent(sid || ""));
  if (!still()) return;
  if (!r.ok) { page.innerHTML = `<div class="empty">This review is not shared any more. <a class="score" href="#/home">Back home</a></div>`; return; }
  const covered = r.covered === true, to = r.key ? "#/title/" + encodeURIComponent(r.key) : "";
  page.innerHTML = `<div class="sh-page">${to ? `<a class="jumpback" id="shback" href="${esc(to)}">← ${esc(r.label)}</a>` : ""}
    <div class="sh-head">${to ? `<a href="${esc(to)}">${poster(r.poster, r.label)}</a>` : poster("", r.label)}<div class="sh-by">
      <div class="row" style="gap:12px;flex-wrap:nowrap">${shFace(r, "big")}<div><b>${esc(r.mine ? r.name + " (you)" : r.name)}</b><small>${esc(r.label)} · ${esc(fmtDate(r.created))}${esc(r.updated && r.updated !== r.created ? " · edited " + fmtDate(r.updated) : "")}</small></div></div>
      ${r.rating == null ? "" : `<div class="big ${esc(mrc(r.rating))}">${esc(fmtN(r.rating))}<small> /10</small></div>`}</div></div>
    ${r.mine ? `<p class="small muted">${esc(r.spoilers === "no" ? "This is how the others read it." : "The others see the text covered until they choose to read it.")}</p>` : ""}
    <div class="rev"><h3 id="shtitle" ${esc(r.title ? "" : "hidden")}>${esc(r.title)}</h3>${covered ? `<div class="sh-veil" id="shveil"><p>${ico("eye")} ${esc(r.spoilers === "yes" ? r.name + " says this review contains spoilers." : r.name + " has not said yet whether this review contains spoilers.")}</p><button type="button" class="btn-p" id="shshow">Read it anyway</button></div>` : ""}
      <div class="body" id="shbody" ${esc(covered ? "hidden" : "")}>${r.body ? esc(r.body) : '<span class="dim">(no text)</span>'}</div></div>${cmBoxHTML()}</div>`;
  if (!covered) cmStart(r.sid, cid);   // comments.js; they may tell the story too: covered with the text
  if ($("shshow")) $("shshow").onclick = async () => {   // 0.9.8: its words come only now
    const w = await api("/api/shared/" + encodeURIComponent(r.sid) + "?open=1");
    if (!$("shveil")) return;
    if (!w.ok) { toast(w.msg || "Could not read it", true); return; }
    $("shtitle").textContent = w.title || ""; $("shtitle").hidden = !w.title;
    if (w.body) $("shbody").textContent = w.body;
    $("shveil").remove(); $("shbody").hidden = false; cmStart(r.sid, cid, true);
  };
}

/* ---------- Settings › Reviews, and the admin's switch in Settings › Users ---------- */
async function shSetting(box) {
  const p = await api("/api/me/prefs?device=" + encodeURIComponent(DEVICE));
  if (!box.isConnected || !p || !p.share_on) return;
  box.hidden = false;
  box.innerHTML = `<h3>Who sees your reviews and ratings</h3>
    ${srow("New reviews", ["Where the choice starts when you write.", "People here are the users of this Reviewarr, signed in. You can choose again for every review. The ones you already wrote do not change: My reviews › Select › Who reads."], shSeg("sh-new", [["me", "Only me", "lock"], ["all", "People here", "eye"]], p.share_new === true ? "all" : "me", "New reviews"))}
    ${srow("All your ratings", ["One choice for every rating, given and to come.", "People here: the others see your rating of every title, also where the review is only yours; its text stays private. Only me: they see a rating only with a review you share."], shSeg("sh-rat", [["me", "Only me", "lock"], ["all", "People here", "eye"]], p.share_ratings ? "all" : "me", "All your ratings"))}`;
  $("sh-rat").onclick = async e => {
    const o = e.target.closest("[data-v]"); if (!o || o.classList.contains("on")) return;
    const on = o.dataset.v === "all", r = await api("/api/me/share-ratings", { on });
    if (!r.ok) { toast(r.msg || "Could not save", true); return; }
    $("sh-rat").querySelectorAll("[data-v]").forEach(x => x.classList.toggle("on", x === o));
    toast(on ? "The people here see all your ratings" : "Your ratings are private");
  };
  $("sh-new").onclick = async e => {
    const o = e.target.closest("[data-v]"); if (!o || o.classList.contains("on")) return;
    const on = o.dataset.v === "all", r = await api("/api/me/share-new", { on });
    if (!r.ok) { toast(r.msg || "Could not save", true); return; }
    $("sh-new").querySelectorAll("[data-v]").forEach(x => x.classList.toggle("on", x === o));
    toast(on ? "New reviews are shared, unless you say otherwise" : "New reviews stay private");
  };
}
async function shAdmin(box) {
  const p = await api("/api/me/prefs?device=" + encodeURIComponent(DEVICE));
  if (!box || !box.isConnected || !p) return;
  let on = !!p.share_on;
  box.innerHTML = `<h3>Reviews and ratings between users</h3>${srow("Users can share them", ["Everything is private until its author shares it.", "Off: nobody sees the others' reviews and ratings, not even the ones already shared. Turn it on again and they come back as they were."], prefSwitch("sh-adm", on))}`;
  const flip = async () => {
    const r = await api("/api/settings/people", { reviews: !on });
    if (!r.ok) { toast(r.msg || "Could not save", true); return; }
    on = r.reviews; $("sh-adm").classList.toggle("on", on); $("sh-adm").setAttribute("aria-checked", String(on));
    toast(on ? "Users can share reviews and ratings" : "Reviews and ratings are no longer shared");
  };
  $("sh-adm").onclick = flip;
  $("sh-adm").onkeydown = e => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); flip(); } };
}

/* ---------- My reviews › Select ---------- */
const SH_SP = [["no", "No spoilers", "Nobody finds them covered."], ["yes", "They contain spoilers", "The others see that they do, and choose whether to read."]];
const shRadios = l => l.map(([v, t, d]) => `<label class="sh-opt"><input type="radio" name="sh-sp" value="${esc(v)}"><span><b>${esc(t)}</b><small>${esc(d)}</small></span></label>`).join("");
const shPicked = () => (document.querySelector('[name="sh-sp"]:checked') || {}).value || "";
const shHidden = n => n ? `<p class="note"><b>${esc(plural(n, "of them is", "of them are"))} hidden by the filters or the search</b>, and changes too.</p>` : "";
function shBulkWho(n, send, hidden) {
  let all = null;
  modal(`<h3>Who reads · ${esc(plural(n, "review"))}</h3>${shHidden(hidden)}<div id="sh-bw">${shSeg("sh-bseg", [["me", "Only me", "lock"], ["all", "People here", "eye"]], "", "Who reads")}</div>
    <div id="sh-bsp" hidden><p class="note" style="margin-top:14px">Do they contain spoilers? If you do not know for all of them, the others see the ones without an answer covered until you give it, on the review or from here with <b>Spoilers</b>.</p>
      <div id="sh-bopts">${shRadios(SH_SP.concat([["later", "I will say later", "Covered until I answer. Answers already given stay."]]))}</div></div>
    <div class="msg" id="sh-bmsg"></div><div class="row" style="margin-top:14px"><button type="button" class="btn-g" id="bkx">Cancel</button><span class="sp"></span><button type="button" class="btn-p" id="bkok">Apply</button></div>`);
  const clear = () => { document.querySelectorAll("#modalbox .ed-miss").forEach(x => x.classList.remove("ed-miss")); $("sh-bmsg").textContent = ""; };
  $("sh-bseg").onclick = e => { const o = e.target.closest("[data-v]"); if (!o) return; all = o.dataset.v === "all"; $("sh-bseg").querySelectorAll("[data-v]").forEach(x => x.classList.toggle("on", x === o)); $("sh-bsp").hidden = !all; clear(); };
  $("sh-bopts").onchange = clear;
  $("bkx").onclick = closeModal;
  $("bkok").onclick = () => {
    if (all == null) { $("sh-bw").classList.add("ed-miss"); $("sh-bmsg").textContent = "Choose who can read them."; return; }
    if (all && !shPicked()) { $("sh-bopts").classList.add("ed-miss"); $("sh-bmsg").textContent = "Say whether they contain spoilers."; return; }
    send("share", { shared: all, spoilers: shPicked() });
  };
}
function shBulkSpoilers(n, send, hidden) {
  modal(`<h3>Spoilers · ${esc(plural(n, "review"))}</h3>${shHidden(hidden)}<p class="note">The answer goes on all of them. It does not change who can read them.</p><div id="sh-bopts">${shRadios(SH_SP)}</div>
    <div class="msg" id="sh-bmsg"></div><div class="row" style="margin-top:14px"><button type="button" class="btn-g" id="bkx">Cancel</button><span class="sp"></span><button type="button" class="btn-p" id="bkok">Apply</button></div>`);
  $("sh-bopts").onchange = () => { $("sh-bopts").classList.remove("ed-miss"); $("sh-bmsg").textContent = ""; };
  $("bkx").onclick = closeModal;
  $("bkok").onclick = () => { if (!shPicked()) { $("sh-bopts").classList.add("ed-miss"); $("sh-bmsg").textContent = "Choose one of the two."; return; } send("spoilers", { spoilers: shPicked() }); };
}
