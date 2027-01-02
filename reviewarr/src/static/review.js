/* ======================================================================
   REVIEW (moved out of app.js in 0.6.9): reading the review on the title page, the editor, Posted on.
   Uses app.js state and helpers at call time (T, E, ASSIST, api, esc, toast, renderTitle, renderTab, datePicker...),
   so it loads before app.js.
   ====================================================================== */
/* a long review starts with a large first letter; quotes before it stay small beside it (the browser alone would enlarge them too) */
function rvBodyHTML(text) {
  const m = /^(["'“”„‟«»‹›‘’‚¿¡([]{0,3})([\p{L}\p{N}]\p{M}*)( (?=\S))?/u.exec(text);
  if (!m || Array.from(text).length <= 200) return esc(text);
  // "I came": the letter has its own room, the space after it would double it (still there for who copies the text)
  return `<span class="${esc(m[1] ? "cap q" : "cap")}">${m[1] ? `<i>${esc(m[1])}</i>` : ""}${esc(m[2])}</span>${m[3] ? '<span class="capsp"> </span>' : ""}${esc(text.slice(m[0].length))}`;
}
function renderRead() {
  if (E.target && !E.dirty) { E.target = null; resetEditorFromSource(); }   // back to reading: the editor follows the newest again
  const rv = rvShown(), box = $("tbody");   // reviewstack.js: the review in front of the fan
  if (!rv) {
    box.innerHTML = `<div class="empty"><div style="font-size:16px;color:var(--text);margin-bottom:6px">No review yet</div>
      ${T.draft ? "You have a draft saved " + esc(ago(T.draft.updated)) + "." : "Write it yourself, or let your AI assistant draft it from your notes."}
      <div style="margin-top:14px"><button class="btn-p" id="goedit">${esc(T.draft ? "Continue the draft" : "Write a review")}</button></div></div>`;
    $("goedit").onclick = () => { E.tab = "edit"; renderTab(); };
    return;
  }
  if (!rv.title && !rv.body && !T.review.told) {   // 0.9.6: a rating alone is not a review: the title stays in To review
    box.innerHTML = `<div class="empty">${rv.rating != null ? `<div class="big ${esc(mrc(rv.rating))}">${esc(fmtN(rv.rating))}<small> /10</small></div>` : ""}
      <div style="font-size:16px;color:var(--text);margin:6px 0">Rated, not reviewed yet</div>
      ${T.draft ? "You have a draft saved " + esc(ago(T.draft.updated)) + "." : "Your rating is saved. The title stays in To review until you write about it."}
      <div style="margin-top:14px"><button class="btn-p" id="goedit">${esc(T.draft ? "Continue the draft" : "Write a review")}</button></div></div>`;
    $("goedit").onclick = () => { E.tab = "edit"; renderTab(); };
    return;
  }
  box.innerHTML = rvWrap(`<div class="rev mag">${shAskHTML(rv)}
    <div class="head"><div>${rvHeadHTML(rv)}</div>${rv.rating != null ? `<div class="stamp score ${esc(mrc(rv.rating))}"><b>${esc(fmtN(rv.rating))}<small>/10</small></b><span>${esc(fmtDate(rv.created))}</span></div>` : ""}</div>
    <h3>${rv.title ? esc(rv.title) : '<span class="dim">(no title)</span>'}</h3>
    <div class="body">${rv.body ? rvBodyHTML(rv.body) : '<span class="dim">(no text)</span>'}</div>
    <div class="tools"><button class="btn-g" id="r-again" title="${esc("Write a new review of this title: this one stays")}">${esc((T.more_drafts || {}).again ? "Continue your new review · draft" : "＋ Review it again")}</button><span style="flex:1"></span>
      <button id="c-t">Copy title</button><button id="c-b">Copy review</button><button id="c-a">Copy both</button></div></div>`);
  rvWire(box);
  shCut(box);      // sharedreviews.js: ten lines when others wrote about it too
  shAskWire();
  rvTags();   // reviewon.js: the "posted" words in the menu are of the review in front
  $("r-again").onclick = () => rvEdit(true);
  $("c-t").onclick = () => copy(rv.title || "", "Title");
  $("c-b").onclick = () => copy(rv.body || "", "Review");
  $("c-a").onclick = () => copy((rv.title ? rv.title + "\n\n" : "") + (rv.body || ""), "Title and review");
}

/* ---------- editor ---------- */
let draftTimer = null;
/* 0.8.13: a rating picked with the switch on goes to the servers at once (the draft keeps it too), without Save */
let pushTimer = 0, pushDone = "";   // the last rating the servers took from here
/* 0.9.9: Save no longer waits for the media servers (one that sleeps kept it for half a minute): the review first, then its rating */
function pushAfterSave(key, rating, said) {
  clearTimeout(pushTimer);
  const had = pushDone === key + "|" + rating;   // sent when it was picked, a moment ago
  pushDone = "";
  if (had) return;
  api("/api/reviews/rating-push", { key, rating }, { keep: true }).then(r => {
    const msg = r.ok ? r.push_msg : "rating not sent to the servers: " + (r.msg || "no answer");
    if (msg) toast(said + " · " + msg, !r.pushed);
  });
}
function pushRatingSoon() {
  clearTimeout(pushTimer);
  if (!T || !T.can_push || !E || !E.push || E.rating == null || !T.key) return;
  const key = T.key, rating = E.rating;
  pushTimer = setTimeout(async () => {
    const r = await api("/api/reviews/rating-push", { key, rating });
    if (r && r.ok && r.pushed) pushDone = key + "|" + rating;
    if (r && r.ok && r.push_msg) toast(r.push_msg, !r.pushed);
    else if (r && !r.ok && r.msg) toast(r.msg, true);
  }, 1500);
}
const saveDraftSoon = () => { if (E) E.fresh = true; (draftTimer = draftTimer || debounce(saveDraft, 1200))(); };   // debounce comes from app.js, loaded after this file
let draftSent = null;   // the draft on its way to the server: Save waits for it, or it would come back after the review
async function saveDraft(keep) {
  if (!E || !E.dirty || !T || E.saving || E.clash) return;   // clash: a newer draft was written elsewhere (otherpage.js)
  // 0.9.6: a second review and an earlier one have a draft of their own (reviewstack.js). What is sent is what is kept: meanwhile the page may show another one
  const e = E, t = T, target = E.target, d = { title: E.title, body: E.body, notes: E.notes, rating: E.rating, ...shArgs() };
  if (target) d.written = E.written || "";
  const data = { ref: t.ref, key: t.key, ...d, ...rvSaveArgs() }, slot = draftKey(t.ref, target);
  e.fresh = false;
  const r = await (draftSent = dropUnsent(slot).then(() => opDraft(e, data, keep === true)));
  if (!r.ok && !e.saving) {   // unsaved.js: kept, and sent again until it is taken
    const kept = { ...d, updated: new Date().toISOString(), seen: data.seen, known: [...e.known] };
    if (r.need === "newer") e.clash = r.draft;
    keepUnsent(slot, { path: "/api/drafts", data, name: t.label || t.title || "this title", refused: r.away ? "" : r.msg || "refused", ref: t.ref, target, d: kept });
    rvKeepDraft(t, target, kept); unsentShow();
    return;
  }
  if (!r.ok || E !== e || e.target !== target) { if (r.ok) rvKeepDraft(t, target, { ...d, updated: r.at }); return; }
  e.savedAt = new Date(); unsentShow(); const s = $("e-saved"); if (s) s.textContent = "● Draft saved automatically · " + e.savedAt.toLocaleTimeString();
  rvKeepDraft(t, target, { ...d, updated: r.at });
}
/* above the title: what it is and how long, then where it was posted, who reads it, the last change. The day it was written is on the stamp;
   without a rating there is no stamp, and it is said here */
function rvHeadHTML(rv) {
  const n = plural(Array.from(rv.body || "").length, "character"), day = s => fmtDate(s), changed = rv.updated && day(rv.updated) !== day(rv.created);
  const more = [rv.rating == null ? "Written " + day(rv.created) : "", changed ? "Edited " + day(rv.updated) : ""].filter(Boolean).join(" · "), marks = postedMarks(rv.posted, T.posted_sites) + shMark(rv);
  return `<div class="rvh"><b>${esc(LEVEL[T.level] || "")} review</b><span class="saved">${esc(n)}</span></div>${marks || more ? `<div class="rvh rvm">${marks}${more ? `<span class="saved">${esc(more)}</span>` : ""}</div>` : ""}`;
}
/* the service "Generate here" writes with: the one chosen in Settings, else the first that is ready (the user's own come first) */
function aiWith() {
  const c = ASSIST.prefs.api || (ASSIST.choices || [])[0] || "", own = c.startsWith("own:"), n = (ASSIST.api_names || {})[c.replace(/^own:/, "")];
  return n ? (own ? "your own " : "the shared ") + n : "";
}
function counterHTML() {
  const p = ASSIST.prefs, n = Array.from(E.body || "").length;
  const cls = !n ? "" : n < p.min_chars ? "lowc" : n > p.max_chars ? "lowc" : "okc";
  return `<span class="${cls}">${n.toLocaleString()} characters · target ${esc(p.min_chars.toLocaleString())} to ${esc(p.max_chars.toLocaleString())}${cls === "okc" ? " ✓" : ""}</span>${imdbHint(n)}`;
}
/* IMDb's review form refuses fewer than 300 characters: a hint while IMDb is where this review goes
   (marked in Posted on, or the title's Review on… button opens IMDb) and the text is still shorter */
const IMDB_MIN = 300;
function imdbHint(n) {
  const first = (((T.review_buttons || {}).buttons || [])[0] || {}).id;
  if (!n || n >= IMDB_MIN || !((E.posted || []).includes("imdb") || first === "imdb")) return "";
  return ` <span class="lowc" id="e-imdb-min">· IMDb asks for at least ${IMDB_MIN} (${(IMDB_MIN - n).toLocaleString()} to go)</span>`;
}
/* 0.8.13: the user's own Silo rating, suggested while the review has none */
async function siloRateHint(touch) {
  if (!T.silo_rate || E.rating != null) return;
  const key = T.key, r = await api("/api/me/silo-rating?key=" + encodeURIComponent(key));
  const box = $("silorate");
  if (!box || !r.ok || r.rating == null || T.key !== key || E.rating != null) return;
  box.innerHTML = `Your Silo rating: <b>${esc(r.rating)}</b> · <a class="score" href="#" id="silouse">Use it</a>`;
  box.hidden = false;
  $("silouse").onclick = e => {
    e.preventDefault(); E.rating = Number(r.rating);
    document.querySelectorAll("#rate span").forEach(x => x.classList.toggle("on", Number(x.dataset.v) === E.rating));
    box.hidden = true; touch();
  };
}
function renderEditor() {
  const box = $("tbody");
  const apiOn = (ASSIST.choices || []).length > 0;   // 0.7.4: own keys too
  const note = rvEditorNote();   // reviewstack.js: which of the title's reviews this is
  /* 0.9.5: the pieces are the same on every screen, only their order changes. On the phone (version B of mockup v112): the
     rating, the title and the text first, the assistant in the panel of libphone.js, Save on a bar that stays in view.
     0.9.6 (mockup v120): the computer has the same order, with the assistant in a box that opens and closes */
  const phone = lpOn();
  const top = `${note ? `<div class="rvnote small">${esc(note)}</div>` : ""}
    <label class="fl" style="margin-top:0">Your rating</label>
    <div class="rate" id="rate">${[...Array(10)].map((_, i) => `<span data-v="${i + 1}" class="${E.rating != null && Math.round(E.rating) === i + 1 ? "on" : ""}">${i + 1}</span>`).join("")}</div>
    <div class="small muted" id="silorate" hidden></div>`;
  const push = T.can_push ? `<div class="small muted" style="margin-top:8px">${esc(E.push ? "Your rating also goes to the servers as soon as you pick it." : "Your rating stays in Reviewarr.")} <a class="score" href="#/settings/reviews/marks">${esc("Change")}</a></div>` : "";
  const ai = T.in_library ? `<div class="ai">
      <div class="small muted">Your instructions from Settings, your rating and your notes go into the prompt${esc(ASSIST.prefs && ASSIST.prefs.samples ? ", with the start of your last two reviews as voice samples" : "")}.${esc(apiOn && aiWith() ? " Generate here sends it to " + aiWith() + "." : "")} The rating only sets the tone: it never appears in the text.</div>
      <div class="steps">
        <div><div style="font-weight:600;margin-bottom:6px"><span class="n">1</span>Your impressions (optional)</div>
          <textarea id="e-notes" rows="4" placeholder="e.g. slow start, great ending, the lead was wasted">${esc(E.notes)}</textarea><div class="small muted" id="e-notesn" aria-live="polite"></div>${impSwitchHTML()}${qnAiSwitch()}
          <div class="row" style="margin-top:8px"><button class="btn-p" id="ai-web">Copy prompt &amp; ${esc(ASSIST.label)} ↗</button>${apiOn ? `<button id="ai-api">Generate here</button>` : ""}<button class="btn-g btn-s" id="ai-copy" title="Only copy the prompt">Copy prompt</button></div></div>
        <div><div style="font-weight:600;margin-bottom:6px"><span class="n">2</span>Paste the answer</div>
          <textarea id="e-paste" rows="4" placeholder="TITLE: … REVIEW: …  or: first line = title, the rest = review"></textarea>
          <div class="row" style="margin-top:8px"><button id="ai-use">Use as review</button><span class="small muted" id="ai-msg"></span></div></div>
      </div></div>` : "";
  const title = `<label class="fl">Review title</label><input type="text" id="e-title" maxlength="300" value="${esc(E.title)}">`;
  const text = `<label class="fl">Review</label><textarea id="e-body" rows="10">${esc(E.body)}</textarea>`;
  const saved = `<span class="saved" id="e-saved">${rvDraft() ? "● Draft saved " + esc(ago(rvDraft().updated)) : "Changes are saved as a draft while you type"}</span>`;
  const count = `<span id="e-count">${counterHTML()}</span>`, save = '<button class="btn-p" id="e-save">Save review</button>', msg = '<div class="msg" id="e-msg" style="margin-top:8px"></div>';
  // 0.9.7 (B of mockup v129): only Save is a button; the day is words, Cancel and Delete are icons
  const drop = rvDraft() ? "Discard draft" : "Cancel", del = T.review && T.review.told ? "Delete review" : "Remove rating";
  const rest = `<span class="wdate" title="Written on: keep the original date of a review you are bringing over from IMDb or Plex">
        <span class="dpick" id="e-dp"><input type="hidden" id="e-date" value="${esc(E.written || (T.review && T.review.told && T.review.created ? T.review.created.slice(0, 10) : isoDay(new Date())))}">
        <button type="button" class="dpbtn" id="e-dpb"></button></span></span>
      <span class="edicons">${T.review || T.draft ? `<button type="button" class="edico" id="e-cancel" title="${esc(drop)}" aria-label="${esc(drop)}">✕</button>` : ""}${T.review && !(E.target && E.target.mode === "again") ? `<button type="button" class="edico del" id="e-del" title="${esc(del)}" aria-label="${esc(del)}">${ico("trash")}</button>` : ""}</span>`;
  box.innerHTML = phone ? `<div class="edph">${top}${title}${text}<div class="cnt">${count}</div>
    <div class="qnwrap">${qnEditorHTML()}</div>${push}${postedRow()}${shRowHTML()}
    <div class="row" style="margin-top:18px">${rest}</div>
    <div class="edbar">${msg}${ai ? '<button type="button" id="lpopen" aria-haspopup="dialog" title="Draft with AI">' + ico("spark") + ' AI</button>' : ""}${saved}${save}</div>
    ${ai ? lpPanel(ai, "Draft with AI", false) : ""}</div>`
    : `<div class="edpc">${top}${title}${text}<div class="cnt">${saved}${count}</div>
    <div class="qnwrap">${qnEditorHTML()}</div>
    ${ai ? `<details class="aiz" id="aiz"><summary>${ico("spark")} Draft with AI <small>from your impressions and notes</small></summary><div class="aifold">${ai}</div></details>` : ""}
    ${push}${postedRow()}${shRowHTML()}
    <div class="savebar">${msg}${save}${rest}</div></div>`;
  if ($("aiz")) $("aiz").firstElementChild.onclick = e => { e.preventDefault(); aiFold(!$("aiz").open); };   // always closed when the page opens
  if ($("lpsheet")) lpPanelWire();
  lpRedraw("e-body", renderTab);
  const touch = () => { E.dirty = true; saveDraftSoon(); };
  unsentShow();   // unsaved.js
  shRowWire(touch);
  $("rate").onclick = e => { const s = e.target.closest("[data-v]"); if (!s) return; const v = Number(s.dataset.v); E.rating = E.rating === v ? null : v; document.querySelectorAll("#rate span").forEach(x => x.classList.toggle("on", Number(x.dataset.v) === E.rating)); edDone(); touch(); pushRatingSoon(); };
  // 0.8.14: the switch lives in Settings › Reviews (Also set my rating on the servers); a rating goes out as soon as it is picked
  siloRateHint(touch);   // 0.8.13: "Your Silo rating: N · Use it" while the review has no rating
  wirePosted();
  $("e-title").oninput = e => { E.title = e.target.value; edDone(); touch(); };
  $("e-body").oninput = e => { E.body = e.target.value; $("e-count").innerHTML = counterHTML(); edDone(); touch(); };
  if ($("e-notes")) { $("e-notes").oninput = e => { E.notes = e.target.value; touch(); }; textRoom($("e-notes"), $("e-notesn"), ASSIST.limits.notes); }   // assistant.js
  $("e-save").onclick = saveReview;
  datePicker($("e-dp"), isoDay(new Date()), v => { E.written = v; });
  if ($("e-cancel")) $("e-cancel").onclick = async () => {
    if (rvDraft()) {
      if (!await ask(E.target && E.target.mode === "again" ? "Throw away the draft of the new review? The one you wrote before stays." : "Throw away the draft and go back to the saved version?", "Throw away", true)) return;
      E.dirty = E.fresh = false;   // nothing saves it again meanwhile
      await dropUnsent(draftKey(T.ref, E.target));
      const r = await api("/api/drafts/delete", { ref: T.ref, ...rvSaveArgs() });
      if (!r.ok) { toast(r.msg || "Could not delete the draft", true); return; }
      rvKeepDraft(T, E.target, null);
    }
    E.target = null;
    resetEditorFromSource(); E.tab = T.review ? "review" : "edit"; renderTitle();
  };
  if ($("e-del")) $("e-del").onclick = async () => {
    if (!await ask(T.review && !T.review.told ? "Remove your rating from Reviewarr?" : "Delete this review" + (rvDraft(E.target) ? " and the draft of its changes" : "") + "? This cannot be undone (except from a backup).", T.review && !T.review.told ? "Remove" : "Delete", true)) return;
    await rvDelete();   // reviewstack.js: the next review of the title comes forward
  };
  if (T.in_library) wireAssistant();
  wireQnEditor(); wireQnAi(); wireImpSwitch();   // notes.js
  leaveHook = async () => { if (!E || !E.dirty || !T) return; const slot = draftKey(T.ref, E.target); if (E.fresh || UNSENT.has(slot)) await saveDraft(); unsentTell(slot); };
}
/* 0.9.6: the box of the assistant opens and closes in one movement of our own: it grows while the page glides just enough
   to show it whole above the bar of Save. The browser's own smooth scroll is short when the way is short (a tall screen),
   and the box appeared at once: it looked like a jump. toTop: back to the text once a draft was taken */
const AI_FOLD_MS = 700;
function aiFold(open, toTop) {
  const box = $("aiz"), fold = box && box.querySelector(".aifold");
  if (!fold || box.dataset.moving) return;
  const y0 = window.scrollY, calm = matchMedia("(prefers-reduced-motion:reduce)").matches;
  let y1 = toTop ? 0 : y0;
  if (open) {
    box.open = true;
    box.scrollIntoView({ block: "nearest" });   // where the page has to be at the end (the margins are in app.css)...
    y1 = window.scrollY;
    if (!calm) window.scrollTo(0, y0);          // ...and back, before anything is painted
  }
  if (calm) { box.open = open; if (toTop) window.scrollTo(0, 0); return; }
  const full = parseFloat(getComputedStyle(fold).height) || 0;
  let from = 0, free = false;
  const hand = () => { free = true; };          // the wheel or a finger: the page is theirs, only the box goes on
  window.addEventListener("wheel", hand, { passive: true, once: true }); window.addEventListener("touchmove", hand, { passive: true, once: true });
  box.dataset.moving = "1";
  const step = now => {
    from = from || now;
    const t = Math.min(1, (now - from) / AI_FOLD_MS), k = (1 - Math.cos(Math.PI * t)) / 2, part = open ? k : 1 - k;
    fold.style.height = full * part + "px"; fold.style.opacity = String(part);
    if (!free && y1 !== y0) window.scrollTo(0, y0 + (y1 - y0) * k);
    if (t < 1 && box.isConnected) { requestAnimationFrame(step); return; }
    window.removeEventListener("wheel", hand); window.removeEventListener("touchmove", hand);
    fold.style.height = fold.style.opacity = ""; box.open = open; delete box.dataset.moving;
  };
  if (open) fold.style.height = "0px";
  requestAnimationFrame(step);
}
function wireAssistant() {
  const msg = t => { $("ai-msg").textContent = t; };
  /* the panel (on the computer, the box) closes on the text it filled, and the words of the panel go to a notice */
  const aiDone = t => {
    msg(t);
    if ($("lpsheet")) { lpClose(); $("e-body").scrollIntoView({ block: "center" }); } else { aiFold(false, true); }   // the computer: closed, back to the text
    toast(t);
  };
  const prompt = () => api("/api/review-prompt", { key: T.key, notes: E.notes, rating: E.rating, quick_notes: E.qnAi === true });
  $("ai-web").onclick = async () => {
    // copy first, while this page still has the focus (a chat opened before steals it and the browser refuses the copy)
    const r = await prompt();
    if (!r.ok) { toast(r.msg || "Could not build the prompt", true); return; }
    await copy(r.prompt, "Prompt");
    impKeep();   // notes.js
    const w = window.open(safeHref(r.url), "_blank", "noopener");
    if (w) { try { w.opener = null; } catch (e) { /* */ } }
    else { msg(""); $("ai-msg").innerHTML = `Prompt copied. <a class="score" href="${esc(safeHref(r.url))}" target="_blank" rel="noopener noreferrer">Open the chat ↗</a>`; return; }
    msg(r.prefilled ? "The chat opens with the prompt (it is copied too, in case the chat is empty). Paste the answer here." : "Prompt copied: paste it in the chat, then paste the answer here.");
  };
  $("ai-copy").onclick = async () => { const r = await prompt(); if (r.ok) { copy(r.prompt, "Prompt"); impKeep(); } else toast(r.msg, true); };
  if ($("ai-api")) $("ai-api").onclick = async () => {
    const b = $("ai-api"); b.disabled = true; msg("Writing…");
    const t = T, send = service => api("/api/review-draft", { key: t.key, notes: E.notes, rating: E.rating, quick_notes: E.qnAi === true, service });
    let r = await send();
    if (r.service && T === t) {
      if (!await ask(`Your own AI service is not ready. Send your notes to the shared ${r.name} instead?`, "Send them")) { b.disabled = false; msg(r.msg); return; }
      r = await send(r.service);
    }
    b.disabled = false;
    if (T !== t) return;   // another title is open now: the draft is not of that one
    if (!r.ok) { msg(r.msg || ""); toast(r.msg || "Drafting failed", true); return; }   // 0.7.4: the reason stays under the buttons (monthly limit)
    impKeep();
    if (await useDraft(r.title, r.body)) aiDone("Draft ready: read it, adjust it, then Save.");
  };
  $("ai-use").onclick = async () => {
    const t = T, r = await api("/api/parse-draft", { text: $("e-paste").value });
    if (T !== t || !$("e-paste")) return;
    if (!r.ok) { msg("Paste the answer first"); return; }
    if (await useDraft(r.title, r.body)) { $("e-paste").value = ""; aiDone("Imported: read it, adjust it, then Save."); }
  };
}
async function useDraft(title, body) {
  const e = E;
  if (E.body.trim() && E.body.trim() !== body.trim() && !await ask("Replace the text you already have?", "Replace")) return false;
  if (E !== e || !$("e-body")) return false;   // another title is open now
  if (title) E.title = title;
  E.body = body; E.dirty = true;
  $("e-title").value = E.title; $("e-body").value = E.body; $("e-count").innerHTML = counterHTML();
  saveDraft();
  return true;
}
async function saveReview(ev, noRating) {
  if (E.clash && !await opDraftAsk()) return;   // otherpage.js
  if (!edCheck() || !await edEmptied()) return;   // sharedreviews.js: what is missing, in red; a review left without words
  // a review without a rating: ask once (can be turned off in Settings › Reviews › Writing)
  if (E.rating == null && !noRating && (E.title.trim() || E.body.trim()) && pref("remindRating", true)) {
    modal(`<h3>No rating yet</h3><p class="small muted">You wrote the review but did not pick a rating. Add one?</p>
      <div class="rate" id="rr-rate" style="margin:10px 0 16px">${[...Array(10)].map((_, i) => `<span data-v="${i + 1}">${i + 1}</span>`).join("")}</div>
      <div class="row"><button class="btn-g" id="rr-skip">Save without rating</button><span class="sp"></span><button class="btn-g" id="rr-back">Back</button></div>
      <div class="small dim" style="margin-top:10px">This reminder can be turned off in Settings › Reviews › Writing.</div>`);
    $("rr-rate").onclick = e => { const s = e.target.closest("[data-v]"); if (!s) return; E.rating = Number(s.dataset.v); E.dirty = true; closeModal();
      document.querySelectorAll("#rate span").forEach(x => x.classList.toggle("on", Number(x.dataset.v) === E.rating)); saveReview(null, true); };
    $("rr-skip").onclick = () => { closeModal(); saveReview(null, true); };
    $("rr-back").onclick = closeModal;
    return;
  }
  const data = { ref: T.ref, key: T.key, title: E.title, body: E.body, rating: E.rating, push_rating: false,
    written: ($("e-date") || {}).value || "", ...shArgs(), ...rvSaveArgs() };
  if ((T.posted_sites || []).length) data.posted = E.posted || [];
  const e = E, t = T, still = pageStill(), here = () => still() && T === t && E === e;
  if (e.saving) return;   // a second click while it is being saved
  e.saving = true;   // no draft of a review that is being saved
  const push = !!(t.can_push && e.push) && !data.older, btn = $("e-save");
  if (btn) { btn.disabled = true; btn.textContent = "Saving…"; }
  let r = {};
  E.fresh = false;
  const slot = draftKey(t.ref, e.target);
  try { try { await draftSent; await dropUnsent(slot); } catch (x) { /* the draft failed: the review is saved all the same */ } r = await opReview(e, data); } finally { if (!r.ok) { e.saving = false; if (btn) { btn.disabled = false; btn.textContent = "Save review"; } } }
  const said = r.review && !r.review.told ? "Rating saved" : "Review saved";
  if (r.ok && push && data.rating != null && t.key) pushAfterSave(t.key, data.rating, said);
  if (!here()) {   // another page is open: the answer is about the title of before, and touches nothing of this one
    if (r.ok) { toast(said); return; }
    const kept = { ref: data.ref, key: data.key, title: data.title, body: data.body, notes: e.notes, rating: data.rating, shared: data.shared, spoilers: data.spoilers,
      ...(data.again ? { again: true } : data.older ? { older: data.older } : {}), ...(e.target ? { written: data.written } : {}) };
    const d = await opDraft(e, kept);
    if (d.away) keepUnsent(slot, { path: "/api/drafts", data: kept, name: t.label || t.title || "this title", refused: "", ref: t.ref, target: e.target, d: { ...kept, updated: new Date().toISOString(), known: [...e.known] } });
    toast("The review of " + (t.label || t.title || "the title before") + " was not saved: " + (r.msg || "no answer") + (d.ok ? " It is kept as a draft." : d.away ? " Keep Reviewarr open: it tries again by itself." : ""), true);
    return;
  }
  if (!r.ok) { if (r.need === "newer") opReviewAsk(r); else if (r.same) rvSame(r, $("e-msg")); else if (r.need === "share") shTakenBack(r.msg); else if (r.need === "covered") shCovered(r.msg); else $("e-msg").textContent = r.msg || "Could not save"; return; }
  await impKeep(true);   // notes.js
  if (!here()) { toast("Review saved"); return; }
  const wasDraft = !E.target || E.target.mode === "again";   // the server drops the draft unless an earlier review was edited (after a new one, the draft of the one before went with it)
  rvAfter(r, data.body.trim());   // reviewstack.js
  if (wasDraft) T.draft = null;
  resetEditorFromSource();   // the editor follows the newest review again: never the text of the earlier one just saved
  E.dirty = E.saving = false;
  toast(said);
  E.tab = "review"; leaveHook = null; renderTitle();
  if (data.shared) shFirst(rvList().find(x => x.shared));
}

/* ---------- Posted on ---------- */
const siteColor = c => /^#[0-9a-f]{3}([0-9a-f]{3})?$/i.test(c || "") ? c : "#64748b";
/* on the review: tiny pills in the editor's style, only for the sites the review was posted on (nothing posted = nothing at all);
   short names keep them discreet, the full name is in the tooltip */
const SITE_SHORT = { letterboxd: "LB", rt: "RT", mal: "MAL", anilist: "AL" };
const siteShort = s => SITE_SHORT[s.id] || (s.name.length > 8 ? s.name.slice(0, 7) + "…" : s.name);
/* room (0.9.9, lists): how many pixels the marks may take; the ones that do not fit become +N, with their names in the tooltip */
function postedMarks(ids, sites, room = 0) {
  const by = new Map((sites || []).map(s => [s.id, s]));
  const on = (ids || []).map(id => by.get(id)).filter(Boolean), wide = s => 18 + 6 * siteShort(s).length;
  let n = on.length;
  if (room) {
    n = Math.min(n, 3);
    const total = () => on.slice(0, n).reduce((t, s) => t + wide(s), 0) + (n < on.length ? 30 : 0);
    while (n > 1 && total() > room) n--;
  }
  const m = on.slice(0, n)
    .map(s => `<span class="pm" style="--c:${esc(siteColor(s.color))}" title="Posted on ${esc(s.name)}">${esc(siteShort(s))}</span>`);
  if (n < on.length) m.push(`<span class="pmore" title="${esc("Also posted on " + on.slice(n).map(s => s.name).join(", "))}">+${esc(on.length - n)}</span>`);
  return m.length ? `<span class="pms">${m.join("")}</span>` : "";
}
const SECTION_WORD = { movie: "movies", show: "shows", anime: "anime" };
function postedRow() {
  const sites = T.posted_sites || [];
  if (!sites.length) return "";
  const sec = SECTION_WORD[(T.review_buttons || {}).section] || "";
  return `<label class="fl">Posted on <span class="muted" style="text-transform:none;letter-spacing:0;font-weight:400">· your review sites${sec ? " for " + esc(sec) : ""}; click the ones where you published it</span></label>
    <div class="posted" id="e-posted">${sites.map(s => { const on = (E.posted || []).includes(s.id);
      return `<span class="ps ${on ? "on" : ""}" role="button" tabindex="0" aria-pressed="${on}" data-site="${esc(s.id)}" style="--c:${esc(siteColor(s.color))}">${esc(s.name)}</span>`; }).join("")}</div>`;
}
function wirePosted() {
  rvTags();   // reviewon.js
  const box = $("e-posted"); if (!box) return;
  const flip = el => {
    const id = el.dataset.site, on = !(E.posted || []).includes(id);
    E.posted = on ? (E.posted || []).concat(id) : E.posted.filter(x => x !== id);
    el.classList.toggle("on", on); el.setAttribute("aria-pressed", String(on));
    if (id === "imdb" && $("e-count")) $("e-count").innerHTML = counterHTML();
    // a review already saved keeps it at once (no Save needed, its "edited" date stays); a new one sends it with Save
    // 0.9.9: always the review being edited: an earlier one has its own marks
    const t = T, e = E, of = rvOf();
    rvTags();
    if (t.review && of !== "again") api("/api/reviews/posted", { ref: t.ref, posted: e.posted, ...(of ? { older: of } : {}) }).then(r => {
      if (r.ok) { rvSetPosted(t, of, r.posted); toast(on ? "Marked as posted" : "Mark removed"); }
      else { toast(r.msg || "Could not save", true); e.posted = (((of ? rvList().find(x => x.id === of) : t.review) || {}).posted || []).slice(); el.classList.toggle("on", !on); el.setAttribute("aria-pressed", String(!on)); }
    });
  };
  box.onclick = e => { const s = e.target.closest("[data-site]"); if (s) flip(s); };
  box.onkeydown = e => { const s = e.target.closest("[data-site]"); if (s && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); flip(s); } };
}
