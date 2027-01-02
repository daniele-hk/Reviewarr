/* ======================================================================
   SETTINGS › PROFILE & LOOK, REVIEWS, MY SERVERS, SIGN-IN & SECURITY (0.8.11: the old Account tab split in four,
   moved out of app.js in 0.6.9). Each setting is a row: label and short help on the left, the control
   on the right (srow, settings.js). Uses app.js state and helpers at call time (api, esc, sbox, pref, modal,
   confirmAuth, ...), so it loads before app.js.
   ====================================================================== */
const prefSwitch = (id, on) => `<span class="switch ${esc(on ? "on" : "")}" id="${esc(id)}" role="switch" aria-checked="${esc(on ? "true" : "false")}" tabindex="0"><i></i></span>`;
/* a personal on/off preference: flips the switch, saves it, says what changed */
function wirePref(id, key, def, onMsg, offMsg) {
  const el = $(id); if (!el) return;
  const flip = () => { const on = !pref(key, def); setPref(key, on); el.classList.toggle("on", on); el.setAttribute("aria-checked", String(on)); if (document.querySelector(".lkprev")) lookAside(); toast(on ? onMsg : offMsg); };
  el.onclick = flip;
  el.onkeydown = e => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); flip(); } };
}

/* ---------------- Profile & look ---------------- */
async function setLook() {
  const u = await api("/api/users");
  const photo = u.me ? `<span class="row" style="gap:10px;align-items:center"><span class="ava" id="avaBig" style="width:52px;height:52px;font-size:20px">${HAS_AVATAR ? `<img src="/api/avatar/${encodeURIComponent(u.me)}?v=${Date.now() % 1e7}" alt="">` : esc(u.me.slice(0, 1))}</span>
      <button id="av-up">Upload photo</button>${HAS_AVATAR ? '<button class="btn-g btn-d" id="av-del">Remove</button>' : ""}<input type="file" id="av-file" accept="image/jpeg,image/png,image/webp" hidden></span>` : "";
  const times = [["auto", "Automatic"], ["24", "24-hour · 23:10"], ["12", "12-hour · 11:10 PM"]];
  const dates = [["auto", "Automatic"], ["dmy", "26 Nov 2026"], ["mdy", "Nov 26, 2026"], ["dmy_num", "26/11/2026"], ["mdy_num", "11/26/2026"], ["iso", "2026-11-26"]];
  sbox().innerHTML = `
    <div class="panel"><h3>Look</h3>
      ${lookRowsHTML()}
      ${u.me ? srow("Profile photo", ["Shown in the sidebar and to the other users.", "JPG, PNG or WebP, up to 2 MB. Shown in the sidebar and to the other users."], photo) : ""}</div>
    <div class="panel"><h3>Dates and times</h3>
      ${srow("Time", ["How times are written everywhere.", "How times are written everywhere: pages, the bell, logs and settings."], `<div class="seg" id="w-time">${times.map(([k, l]) => `<span data-m="${esc(k)}" class="${esc(FORMATS.time === k ? "on" : "")}">${esc(l)}</span>`).join("")}</div>`)}
      ${srow("Date", ["Automatic follows your browser.", "Automatic: the way of your browser. It applies to every device you sign in from."], `<select id="w-date">${dates.map(([k, l]) => `<option value="${esc(k)}" ${esc(FORMATS.date === k ? "selected" : "")}>${esc(l)}</option>`).join("")}</select>`)}
      ${srow("Cinema releases", ["Your country for cinema dates.", "Where you go to the cinema. Used by the Calendar, Coming up and Soon in theaters (needs TMDB)."], `<select id="rg-c">${regionOptions(REGIONS.cinema)}</select>`)}
      ${srow("Digital and physical", ["Which digital and disc releases you follow.", "Which digital and disc releases you follow, for example the international ones if you watch in the original language."], `<select id="rg-d">${regionOptions(REGIONS.digital)}</select>`)}</div>
    <div class="panel"><h3>Posters and pages</h3>
      ${srow("Watched ✓", ["The ✓ on the posters of titles you watched.", "On the posters of the titles you watched: library, Home banners, title page, collections. Off: cleaner posters; the Watched filter still finds them."], prefSwitch("w-wcheck", pref("watchedCheck", true)))}
      ${srow("My ratings", ["Your rating in the corner of the posters.", "Your rating in the corner of the posters: library, To review, Home, collections. Off: only when you sort the library by your rating."], prefSwitch("w-prate", pref("posterRating", false)))}
      ${srow("Progress of a show", ["A bar with the episodes you watched.", "A bar at the bottom of the poster of a show you have started: how many of its episodes you watched."], prefSwitch("w-pbar", pref("posterProgress", false)))}
      ${srow("Quick notes ✎", ["The ✎ count in To review and My reviews.", "The ✎ and the number of your quick notes, in every view of To review and My reviews. Off: only the mark goes; the filter With notes still finds those titles."], prefSwitch("w-qnotes", pref("queueNotes", true)))}
      ${srow("Posted on marks", ["Where you posted, as marks in My reviews.", "The small marks of the sites where you posted each review, on the cards, list and banners of My reviews. Off: they still show on the review itself and while you use Select."], prefSwitch("w-pmarks", pref("rvPostedMarks", false)))}
      ${srow("Audience rating", ["The rating for Sort, posters and filters.", "The rating used by Sort, the posters and the custom filters, for each section. Automatic: the best one each title has. Ratings other than your media server's come from MDBList."],
        `<div class="audsel" id="w-aud">${AUD_CHOICES.map(([sec, ids]) => `<label><span class="small muted">${esc(CAT_NAMES[sec])}</span><select data-sec="${esc(sec)}">${["auto"].concat(ids).map(k => `<option value="${esc(k)}" ${esc(audSrc(sec) === k ? "selected" : "")}>${esc(k === "auto" ? "Automatic" : LF_SOURCES[k].name)}</option>`).join("")}</select></label>`).join("")}</div>`)}</div>
    <div class="panel"><h3>Trailers</h3>
      ${srow("Play on hover", ["Calendar › Day: trailers start under the pointer.", "Calendar › Day: the trailer plays, muted, while the pointer rests on the picture. Off: only when you click it. The player comes from YouTube (youtube-nocookie.com)."], prefSwitch("w-hovertr", pref("hoverTrailers", true)))}</div>`;
  if (!OB) {   // 0.8.18: the first sign-in again (onboard.js); not inside the setup itself
    sbox().insertAdjacentHTML("beforeend", `<div class="panel"><h3>${esc("Introduction")}</h3>${srow("See the introduction again", ["The short setup of the first sign-in.", "The short setup of the first sign-in, step by step. Nothing is lost: what is set up stays."], `<button id="w-intro">${esc("Open it")}</button>`)}</div>`);
    $("w-intro").onclick = () => obAgain();
  }
  wirePref("w-wcheck", "watchedCheck", true, "Watched titles show a ✓", "No ✓ on the posters");
  wirePref("w-prate", "posterRating", false, "Your ratings show on the posters", "No ratings on the posters");
  wirePref("w-pbar", "posterProgress", false, "Shows have their progress bar", "No progress bar on the posters");
  wirePref("w-qnotes", "queueNotes", true, "To review and My reviews show your notes", "The ✎ is hidden; the filter With notes still finds those titles");
  wirePref("w-pmarks", "rvPostedMarks", false, "My reviews shows the Posted on marks", "Posted on marks hidden in My reviews");
  wirePref("w-hovertr", "hoverTrailers", true, "Trailers play on hover", "Trailers play on click");
  const saveFormats = async one => {   // 0.8.2: the page is drawn again with the new style
    const was = FORMATS, still = pageStill(); FORMATS = Object.assign({}, was, one);
    const r = await api("/api/me/prefs", { formats: FORMATS });
    toast(r.ok ? "Dates and times updated" : r.msg || "Could not save", !r.ok);
    if (r.ok) { if (still()) route(); return; }
    FORMATS = was; if ($("w-date")) $("w-date").value = was.date;   // what is saved, not what was clicked
  };
  $("w-time").onclick = e => { const o = e.target.closest("[data-m]"); if (!o) return; saveFormats({ time: o.dataset.m }); };
  $("w-date").onchange = e => { saveFormats({ date: e.target.value }); };
  $("w-aud").onchange = async e => {   // 0.8.3: one source per section, the same on every device
    const sec = e.target.dataset.sec; if (!sec) return;
    const was = Object.assign({}, AUD_SRC); AUD_SRC[sec] = e.target.value;
    const r = await api("/api/me/prefs", { aud_src: AUD_SRC });
    if (!r.ok) { AUD_SRC = was; e.target.value = was[sec]; }
    if (r.ok && $("sas")) lookAside();
    toast(r.ok ? "Audience rating in " + CAT_NAMES[sec] + ": " + e.target.selectedOptions[0].textContent : r.msg, !r.ok);
  };
  wireLook();
  const saveRegions = async () => {
    const was = REGIONS; REGIONS = { cinema: $("rg-c").value, digital: $("rg-d").value };
    const r = await api("/api/me/prefs", { regions: REGIONS }); toast(r.ok ? "Release dates updated" : r.msg || "Could not save", !r.ok);
    if (r.ok) return;
    REGIONS = was; if ($("rg-c")) { $("rg-c").value = was.cinema || ""; $("rg-d").value = was.digital || ""; }
  };
  $("rg-c").onchange = saveRegions; $("rg-d").onchange = saveRegions;
  if (!u.me) return;
  $("av-up").onclick = () => $("av-file").click();
  $("av-file").onchange = async () => {
    const f = $("av-file").files[0]; if (!f) return;
    const square = await avatarSquare(f).catch(() => null);   // 0.8.15: a sharp 384 px square; never the file as it is
    if (!square) { toast("This file is not a picture the browser can read", true); return; }
    const fd = new FormData(); fd.append("file", square);
    const r = await api("/api/me/avatar", fd);
    if (!r.ok) { toast(r.msg || "Upload failed", true); return; }
    HAS_AVATAR = true; setAvatar(); setLook(); toast("Photo updated");
  };
  if ($("av-del")) $("av-del").onclick = async () => { if (!await took("/api/me/avatar/delete", {}, "Could not remove the picture")) return; HAS_AVATAR = false; setAvatar(); setLook(); };
}
/* ---------------- Look (0.8.12): mode, a theme for each mode, accent, two light-mode comforts ---------------- */
const LOOK_INFO = {
  midnight: "The classic", black: "True black, for OLED", slate: "Blue grey", ember: "Warm brown", forest: "Green black", plum: "Violet",
  paper: "Crisp white", linen: "Warm beige", harbor: "Cool, dark menu", sage: "Soft green"
};
const lookName = k => k[0].toUpperCase() + k.slice(1);
function lookCards(mode) {
  return `<div class="lkgrid" data-lkm="${esc(mode)}">${LOOK_THEMES[mode].map(k => `<button type="button" class="lkcard ${esc(LOOK[mode] === k ? "on" : "")}" data-k="${esc(k)}" aria-pressed="${esc(LOOK[mode] === k ? "true" : "false")}">
    <span class="lkmini" data-theme="${esc(k)}" data-mode="${esc(mode)}" aria-hidden="true"><i></i><span><u class="t"></u><u class="p"></u><u class="p"></u><u class="a"></u></span></span>
    <b>${esc(lookName(k))}</b><small>${esc(LOOK_INFO[k])}</small></button>`).join("")}</div>`;
}
function lookRowsHTML() {
  const own = /^#/.test(ACCENT) ? ACCENT : (ACCENTS[ACCENT] || ACCENTS.amber);
  return `${srow("Mode", ["System follows each device.", "System: light or dark like the device you are using (it changes with it). Dark and Light stay the same everywhere."],
      `<div class="seg" id="lk-mode">${[["system", "System", "screen"], ["dark", "Dark", "moon"], ["light", "Light", "sun"]].map(([k, l, i]) => `<span data-m="${esc(k)}" class="${esc(LOOK.mode === k ? "on" : "")}">${ico(i)} ${esc(l)}</span>`).join("")}</div>`)}
    ${srow("Dark theme", "Used when the app is dark.", lookCards("dark"), "lkdark")}
    ${srow("Light theme", "Used when the app is light.", lookCards("light"), "lklight")}
    ${srow("Accent colour", ["Buttons, links and highlights.", "Buttons, links and highlights. The text on it turns dark or white by itself; on light themes links use a deeper shade of it so they stay readable."],
      `<div class="lkacc"><div class="swatches" id="sw">${Object.entries(ACCENTS).map(([n, c]) => `<i data-c="${esc(n)}" title="${esc(lookName(n))}" class="${esc(n === ACCENT ? "on" : "")}" style="background:${esc(c)}"></i>`).join("")}</div>
      <label>Your own <input type="color" id="lk-own" value="${esc(own)}" aria-label="Accent colour of your own"></label></div>`)}
    ${srow("Reduce glare", ["Light mode: dimmer posters.", "Light mode only: posters and backdrops a little dimmer, so pictures do not glare on a bright page."], prefSwitch("lk-glare", LOOK.glare))}
    ${srow("Reduce white point", ["Light mode: softer whites.", "Light mode only: pure white panels become off-white and the text a touch softer, easier on the eyes on bare pages. Like Reduce white point on phones."], prefSwitch("lk-white", LOOK.white))}`;
}
/* rows shown for the mode: Dark hides the light themes and the light comforts, Light hides the dark themes */
function lookShow() {
  const m = LOOK.mode, box = sbox();
  box.querySelectorAll(".lkdark").forEach(r => { r.hidden = m === "light"; });
  box.querySelectorAll(".lklight").forEach(r => { r.hidden = m === "dark"; });
  ["lk-glare", "lk-white"].forEach(id => { const r = $(id) && $(id).closest(".srw"); if (r) r.hidden = m === "dark"; });
}
function wireLook() {
  let saved = { look: Object.assign({}, LOOK), accent: ACCENT };
  const row = sbox();
  const save = async (body, msg) => {
    const sent = JSON.parse(JSON.stringify(body)), r = await api("/api/me/prefs", body);
    toast(r.ok ? msg : r.msg || "Could not save", !r.ok);
    if (r.ok) Object.assign(saved, sent);
    else { useLook(saved.look, saved.accent); if (row.isConnected && $("lk-mode")) setLook(); return; }   // what is saved, not what was clicked
    if ($("sas")) lookAside();
  };
  const saveLook = msg => { useLook(LOOK, ACCENT); save({ look: LOOK }, msg); };
  lookShow();
  $("lk-mode").onclick = e => {
    const o = e.target.closest("[data-m]"); if (!o) return;
    LOOK.mode = o.dataset.m; $("lk-mode").querySelectorAll("[data-m]").forEach(x => x.classList.toggle("on", x === o));
    lookShow(); saveLook("Mode: " + o.textContent.replace(/^\W+/, ""));
  };
  sbox().querySelectorAll(".lkgrid").forEach(g => { g.onclick = e => {
    const c = e.target.closest("[data-k]"); if (!c) return;
    LOOK[g.dataset.lkm] = c.dataset.k;
    g.querySelectorAll(".lkcard").forEach(x => { x.classList.toggle("on", x === c); x.setAttribute("aria-pressed", String(x === c)); });
    saveLook(lookName(c.dataset.k) + " theme");
  }; });
  const setAcc = (a, msg) => { useLook(LOOK, a); document.querySelectorAll("#sw i").forEach(x => x.classList.toggle("on", x.dataset.c === a)); save({ accent: a }, msg); };
  $("sw").onclick = e => { const i = e.target.closest("[data-c]"); if (i) setAcc(i.dataset.c, "Accent: " + lookName(i.dataset.c)); };
  $("lk-own").oninput = e => useLook(LOOK, e.target.value);   // live while dragging; saved once chosen
  $("lk-own").onchange = e => setAcc(e.target.value.toLowerCase(), "Accent: your own colour");
  [["lk-glare", "glare", "Reduce glare on", "Reduce glare off"], ["lk-white", "white", "Softer whites on", "Softer whites off"]].forEach(([id, k, on, off]) => {
    const el = $(id); if (!el) return;
    const flip = () => { LOOK[k] = !LOOK[k]; el.classList.toggle("on", LOOK[k]); el.setAttribute("aria-checked", String(LOOK[k])); saveLook(LOOK[k] ? on : off); };
    el.onclick = flip; el.onkeydown = e => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); flip(); } };
  });
}
/* the preview on the right (0.9.0): three posters, a rating, buttons and a date, all as your choices make them */
function lookAside() {
  const box = $("sas"); if (!box) return;
  const when = new Date(); when.setHours(21, 40, 0, 0);
  const soon = new Date(when.getTime() + 3 * 864e5); soon.setHours(18, 0, 0, 0);
  const aud = audSrc("movie"), src = aud === "auto" || !LF_SOURCES[aud] ? "" : " " + LF_SOURCES[aud].name;
  box.innerHTML = `<div class="sasbox lkprev"><h4>Preview</h4>
    <div class="lkposts">${[["p1", 1, 0, "8.1", 8], ["p2", 0, 2, "7.4", 0], ["p3", 1, 0, "9.0", 10]].map(([c, seen, notes, n, mine]) => `<div><span class="lkpo ${esc(c)} ${esc(seen && pref("watchedCheck", true) ? "ck" : "")}">${pref("posterRating", false) && mine ? `<span class="rb3 me ${esc(mrc(mine))}">${esc(mine)}</span>` : ""}${pref("posterProgress", false) && !seen ? '<span class="pbar"><i style="width:60%"></i></span>' : ""}${notes && pref("queueNotes", true) ? `<i class="lkq">✎ ${esc(notes)}</i>` : ""}</span><small>★ ${esc(n + src)}</small></div>`).join("")}</div>
    <b>A title you watched</b><small>Watched ${esc(fmtWhen(when.toISOString()))}</small>
    <div class="lkrate">${[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map(k => `<i class="${esc(k <= 8 ? "on" : "")}"></i>`).join("")}<b>8</b></div>
    <div class="row" style="gap:8px;margin:10px 0 12px"><button type="button" class="btn-p btn-s" tabindex="-1">Write a review</button><span class="chip on">Movies</span><span class="chip">Shows</span></div>
    <div class="lksoon"><span>Coming up</span><b>A film you follow</b><small>${esc(fmtDate(soon.toISOString()))}</small></div>
    <p class="small muted" style="margin:12px 0 0">${esc(lookName(document.documentElement.dataset.mode || "dark") + " · " + lookName(document.documentElement.dataset.theme || "midnight"))}. It follows your choices: theme, accent, ✓, ✎, ratings, progress, dates and times.</p><a class="score" href="#/help/preferences">Guide →</a></div>`;
}

/* ---------------- Reviews ---------------- */
async function setReviews() {
  sbox().innerHTML = `<div class="panel"><h3>Writing</h3>
      ${srow("Ask for a rating", ["Asks once when you save without a rating.", "When you save a review with no rating, Reviewarr asks once for one (Save without rating skips it). Off: it saves without asking."], prefSwitch("w-remind", pref("remindRating", true)))}</div>
    <div class="panel" id="shset" hidden></div><div class="panel" id="srvrating" hidden></div><div class="panel" id="rbbox"></div><div id="aipart"></div>`;
  wirePref("w-remind", "remindRating", true, "Rating reminder on", "Rating reminder off");
  await Promise.all([shSetting($("shset")), renderReviewButtons(), setAssistant(), setServerRating()]);
}

/* 0.8.13 + 0.8.14: what your actions change on the servers. Two switches (each user's own):
   the rating as soon as it is picked in the editor, and Mark watched / unwatched on a title page; the Jellyfin / Emby
   thresholds. "The servers", never "my servers": only an admin owns one. */
async function setServerRating() {
  const box = $("srvrating"); if (!box) return;
  const m = await api("/api/me/media");
  if (!box.isConnected || !m || !m.ok || !(m.can_push || (m.links || []).length)) return;
  box.hidden = false;
  const names = (m.links || []).map(l => SERVER_NAMES[l.server] || l.server);
  const thumbs = (m.thumbs || []).length;
  box.innerHTML = `<h3>Ratings and watched marks on the servers</h3>
    <p class="note">${esc(names.length ? "Your linked accounts: " + names.join(", ") + "." : "No account of your own linked (My servers): your rating goes to the Plex server account.")}</p>
    ${names.length ? srow("Mark watched / unwatched also changes it on the servers", [esc("The button on a title page."), esc("On: the title is marked on each server you linked that has it. Off: the mark stays in Reviewarr only.")], prefSwitch("w-pushw", m.push_watched !== false)) : ""}
    ${m.can_push ? srow("Also set my rating on the servers", [esc("As soon as you pick a rating in the editor."), esc("Plex and Silo get the number (1 to 10)" + (thumbs ? ", Jellyfin and Emby Like or Dislike (below)" : "") + ". Off: the rating stays in Reviewarr.")], prefSwitch("w-pushr", m.push !== false)) : ""}
    ${thumbs ? thumbsHTML(m).replace('style="margin:12px 0 0 42px"', 'style="margin:4px 0 0"') : ""}`;
  const wire = (id, field, on, off) => {
    const sw = $(id); if (!sw) return;
    const flip = async () => {
      const v = !sw.classList.contains("on");
      const r = await api("/api/me/media/push", { [field]: v });
      if (!r.ok) { toast(r.msg || "Not saved", true); return; }
      sw.classList.toggle("on", v); sw.setAttribute("aria-checked", v ? "true" : "false"); toast(v ? on : off);
    };
    sw.onclick = flip; sw.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); flip(); } };
  };
  wire("w-pushr", "on", "Your ratings also go to the servers", "Your ratings stay in Reviewarr");
  wire("w-pushw", "watched", "Mark watched also changes the servers", "Mark watched stays in Reviewarr");
  thumbsWire();
}

/* ---------------- My servers ---------------- */
async function setMyServers() {
  const srv = SERVER_IDS.filter(id => (STATE.servers || []).includes(id));
  sbox().innerHTML = `<div class="panel" id="mediabox"></div>${srv.length > 1 ? `<div class="panel"><h3>Title page button</h3>
      ${srow("Main server", ["The server named on a title's button.", "Titles on more than one of your media servers get one button: your main server on it."], `<div class="seg" id="w-mainsrv">${srv.map(id => `<span data-m="${esc(id)}" class="${esc(mainServer() === id ? "on" : "")}">${esc(SERVER_NAMES[id])}</span>`).join("")}</div>`)}
      ${srow("Other servers under ▾", ["The other servers' buttons, under ▾.", "Off: only the main server's button. A title on one server only always gets its plain button."], prefSwitch("w-othersrv", pref("otherServer", true)))}</div>` : ""}`;
  if ($("w-mainsrv")) {
    $("w-mainsrv").onclick = e => {
      const o = e.target.closest("[data-m]"); if (!o) return;
      setPref("mainServer", o.dataset.m); document.querySelectorAll("#w-mainsrv [data-m]").forEach(x => x.classList.toggle("on", x === o));
      toast("Main button: " + SERVER_NAMES[o.dataset.m]);
    };
    wirePref("w-othersrv", "otherServer", true, "The other servers are under ▾", "Only the main server's button");
  }
  await renderMediaPanel();
}

/* ---------------- Sign-in & security ---------------- */
async function setSignin() {
  const u = await api("/api/users");
  if (!setHere("signin")) return;
  if (!u.me) return boxFailed(sbox(), u.msg, setSignin);   // not read: never shown as if two-factor authentication were off
  sbox().innerHTML = `<div class="panel"><h3>Password</h3>
      ${srow("Signed in as", "", `<b class="whoami">${esc(u.me)}</b>`)}
      ${srow("Current password", "", '<input type="password" id="p-cur" autocomplete="current-password" class="sinp">')}
      ${srow("New password", esc(PW_HINT) + ". Changing it signs you out on your other devices.", '<input type="password" id="p-new" autocomplete="new-password" class="sinp">')}
      ${srow("New password again", "", '<input type="password" id="p-new2" autocomplete="new-password" class="sinp">')}
      ${u.mfa ? srow("Two-factor code", "From your authenticator app, or a recovery code.", '<input type="text" id="p-code" autocomplete="one-time-code" class="sinp">') : ""}
      ${srow("", "", '<span class="row" style="gap:12px;align-items:center"><button class="btn-p" id="p-save">Change password</button><span class="msg" id="p-msg"></span></span>')}</div>
    <div class="panel"><h3>Two-factor authentication</h3>
      ${u.mfa ? srow("Status", `Sign-in asks for a code from your authenticator app. Recovery codes left: <b>${esc(u.recovery_left)}</b>.`, '<span class="ok">● On</span>')
        + srow("Confirm", ["For new recovery codes or to turn it off.", "Your password and a code from the app (or a recovery code), to make new recovery codes or turn it off."],
          '<div class="form" style="max-width:420px"><input type="password" id="m-pass" placeholder="Password" autocomplete="current-password"><input type="text" id="m-code" placeholder="Code from the app, or a recovery code" autocomplete="one-time-code"><div class="row"><button id="m-new">New recovery codes</button><button class="btn-d" id="m-off">Turn off</button></div><div class="msg" id="m-msg"></div></div>')
      : srow("Status", ["A 6 digit code from an authenticator app.", "Protect your account with a 6 digit code from an app like Google Authenticator, Microsoft Authenticator, Aegis or 1Password."], '<div><button class="btn-p" id="m-on">Turn on</button><div id="m-setup"></div></div>')}
      ${u.recovery_old ? srow("Recovery codes", "", '<span class="bad">Made before 0.6.0.</span> They still work, but new ones are stored more safely: enter a code above and press <b>New recovery codes</b>.') : ""}
      ${srow("Lost your phone?", "", 'Sign in with a recovery code, or ask another admin to reset your two-factor authentication. <a class="score" href="#/help/lost-2fa">More →</a>')}</div>
    <div class="panel"><h3>Where you are signed in</h3><p class="note">Every browser or phone signed in to your account. End the ones you do not recognise.</p><div id="sess"></div></div>`;
  renderSessions();
  $("p-save").onclick = () => rqOnce($("p-save"), async () => {
    if ($("p-new").value !== $("p-new2").value) { $("p-msg").textContent = "The two passwords are different"; return; }
    const r = await api("/api/users/password", { current: $("p-cur").value, new: $("p-new").value, code: $("p-code") ? $("p-code").value : "" });
    if (!$("p-msg")) { toast(r.ok ? "Password changed" : r.msg || "Could not change it", !r.ok); return; }   // another page is open now
    $("p-msg").textContent = r.ok ? "Password changed." : (r.msg || "Could not change it");
    if (r.ok) { $("p-cur").value = $("p-new").value = $("p-new2").value = ""; if ($("p-code")) $("p-code").value = ""; }
  });
  if (u.mfa) {
    $("m-off").onclick = async () => {
      const r = await api("/api/mfa/disable", { password: $("m-pass").value, code: $("m-code").value });
      if (!r.ok) { $("m-msg").textContent = r.msg; return; }
      toast("Two-factor authentication is off"); await refreshAuth(); setSignin();
    };
    $("m-new").onclick = async () => {
      const r = await api("/api/mfa/recovery", { password: $("m-pass").value, code: $("m-code").value });
      if (!r.ok) { $("m-msg").textContent = r.msg; return; }
      showCodes(r.recovery);
    };
  } else {
    $("m-on").onclick = async () => {
      const c = await confirmAuth("Turning on two-factor authentication");
      if (!c) return;
      const r = await api("/api/mfa/setup", c);
      if (!r.ok) { toast(r.msg, true); return; }
      $("m-on").hidden = true;
      $("m-setup").innerHTML = `<p class="note">1. Scan this code with your authenticator app${r.qr_img ? "" : " (or add the key by hand)"}.</p>
        ${r.qr_img ? `<div class="qr"><img src="${esc(r.qr_img.startsWith("data:image/svg+xml") ? r.qr_img : "")}" alt="QR code" width="200" height="200"></div>` : ""}<div class="small muted" style="margin:8px 0">Key: <code>${esc(r.secret.replace(/(.{4})/g, "$1 ").trim())}</code></div>
        <p class="note">2. Enter the 6 digit code it shows.</p><div class="row"><input type="text" id="m-first" placeholder="123456" inputmode="numeric" autocomplete="one-time-code" style="max-width:160px"><button class="btn-p" id="m-confirm">Turn on</button></div><div class="msg" id="m-msg"></div>`;
      $("m-confirm").onclick = async () => {
        const c = await api("/api/mfa/enable", { code: $("m-first").value });
        if (!c.ok) { $("m-msg").textContent = c.msg; return; }
        await refreshAuth(); showCodes(c.recovery, setSignin);
      };
    };
  }
}

function agentName(a) {
  a = a || "";
  const os = /iPhone|iPad/.test(a) ? "iPhone / iPad" : /Android/.test(a) ? "Android" : /Windows/.test(a) ? "Windows" : /Mac OS X/.test(a) ? "Mac" : /Linux/.test(a) ? "Linux" : "";
  const br = /Edg\//.test(a) ? "Edge" : /Firefox\//.test(a) ? "Firefox" : /Chrome\//.test(a) ? "Chrome" : /Safari\//.test(a) ? "Safari" : "";
  return [br, os].filter(Boolean).join(" on ") || "Unknown browser";
}
async function renderSessions() {
  const box = $("sess"); if (!box) return;
  const j = await api("/api/me/sessions"), items = j.items || [];
  if (!j.items) { box.innerHTML = `<p class="small muted">${esc(j.msg || "Your devices could not be read.")}</p>`; return; }
  box.innerHTML = items.map(s => `<div class="srw"><div class="srl"><b>${esc(agentName(s.agent))}</b>
      <small>${esc(s.ip || "")} · last used ${esc(ago(s.seen))} · signed in ${esc(fmtDate(s.created))}</small></div>
      <div class="src">${s.current ? '<span class="small muted">This one</span>' : `<button class="btn-g btn-s btn-d" data-send="${esc(s.id)}">Sign out</button>`}</div></div>`).join("")
    + (items.length > 1 ? srow("All the others", "Only this device stays signed in.", '<button class="btn-g" id="sess-all">Sign out everywhere else</button>') : "");   // 0.9.0: in the middle, like every other control
  box.onclick = async e => {
    const b = e.target.closest("[data-send]"), all = e.target.closest("#sess-all");
    if (!b && !all) return;
    const r = await api("/api/me/sessions/end", all ? { others: true } : { id: b.dataset.send });
    toast(r.ok ? (all ? "Signed out on your other devices" : "Signed out there") : r.msg, !r.ok); renderSessions();
  };
}
function showCodes(codes, after) {
  modal(`<h3>Your recovery codes</h3><p class="note">Each code works once, if you lose your phone. Store them somewhere safe: they will not be shown again.</p>
    <div class="codes">${codes.map(c => `<span>${esc(c)}</span>`).join("")}</div><div class="row"><button id="mc-copy">Copy</button><button class="btn-p" id="mc-ok">I saved them</button></div>`);
  $("mc-copy").onclick = () => copy(codes.join("\n"), "Codes");
  $("mc-ok").onclick = () => { closeModal(); if (after) after(); };
}

/* Settings › Reviews › Review buttons (moved from app.js in 0.7.0): where you write reviews, and the default per section */
const SEC_NAMES = { movie: "Movies", show: "Shows", anime: "Anime" };
let RB = null;
async function renderReviewButtons(fresh) {
  if (!RB || fresh !== false) RB = await api("/api/me/review-buttons");
  const box = $("rbbox"); if (!box) return;
  if (!RB.buttons) { const msg = RB.msg; RB = null; box.innerHTML = "<h3>Review buttons</h3><div></div>"; return boxFailed(box.lastElementChild, msg, () => renderReviewButtons()); }
  const secChips = (b, attr) => RB.sections.map(s => `<span class="chip ${esc(b.sections.includes(s) ? "on" : "")}" data-${attr}="${esc(b.id)}" data-s="${s}">${esc(SEC_NAMES[s])}</span>`).join("");
  const initials = n => n.replace(/[^A-Za-z0-9 ]/g, "").split(/\s+/).map(w => w[0]).join("").slice(0, 3).toUpperCase() || "?";
  const icon = b => b.icon ? `<img class="rbic" src="/static/icons/${esc(b.icon)}.svg?v=${esc(VERSION)}" alt="">` : `<span class="rbic" style="background:${esc(siteColor(b.color))}">${esc(initials(b.name))}</span>`;
  box.innerHTML = `<div class="row" style="justify-content:space-between;align-items:baseline"><h3 style="margin:0">Review buttons</h3><span class="small muted">Personal: other users keep their own</span></div>
    <p class="note" style="margin:6px 0 12px">Where a title page's review button takes you: pick each site's sections and each section's default (the rest under ▾).</p>
    <div class="rbgrid"><div class="rbl2">${RB.buttons.map(b => `<div class="rbr2" title="${esc(b.posted_only ? "Only a Posted on mark: the title page's own " + b.name + " button opens the title on your server, where you write the review" : b.url)}">${icon(b)}<b>${esc(b.name)}${b.posted_only ? "<small>Posted on only</small>" : ""}</b><div class="chips small">${secChips(b, "rsec")}</div>
        ${b.builtin ? "<span></span>" : `<button class="btn-g btn-s btn-d" data-rdel="${esc(b.id)}" title="Remove">×</button>`}</div>`).join("")}</div>
      <div class="kv rbdef">${RB.sections.map(s => `<span>${SEC_NAMES[s]}</span><span><select data-rdef="${s}">${RB.buttons.filter(b => !b.posted_only && b.sections.includes(s)).map(b => `<option value="${esc(b.id)}" ${RB.defaults[s] === b.id ? "selected" : ""}>${esc(b.name)}</option>`).join("")}</select></span>`).join("")}</div></div>
        <details class="rbadd"><summary>+ Add another site</summary><div class="form" style="margin-top:10px"><input id="rb-name" placeholder="Name, for example Serializd" maxlength="30"><input id="rb-url" placeholder="https://… with {imdb} {tmdb} {mal} {anilist} {title} {year}">
          <div class="row"><div class="chips small" id="rb-secs">${RB.sections.map(s => `<span class="chip ${s === "movie" ? "on" : ""}" data-s="${s}">${SEC_NAMES[s]}</span>`).join("")}</div><span class="sp"></span><button class="btn-p" id="rb-add">Add</button></div>
          <div class="small muted">The placeholders become the title's ids; a site is left out on titles that miss one.</div><div class="msg" id="rb-msg"></div></div></details>`;
  const send = make => inLine(async () => {   // 0.9.9: the change is made on what is saved now, so a site added on another device stays
    const now = await api("/api/me/review-buttons");
    if (now.buttons) RB = now;
    const r = now.buttons ? await api("/api/me/review-buttons", make()) : now;
    if (!r.ok) {   // under the form when it is open, else in the toast: the form is folded most of the time. A refused choice goes back to what is saved
      const m = $("rb-msg");
      if (m && m.closest("details").open) m.textContent = r.msg || "Could not save"; else { toast(r.msg || "Could not save", true); renderReviewButtons(false); }
      return false;
    }
    RB = Object.assign(RB, r); renderReviewButtons(false); toast("Review buttons saved"); return true;
  });
  const custom = () => RB.buttons.filter(b => !b.builtin).map(b => ({ id: b.id, name: b.name, url: b.url, sections: b.sections }));
  box.onclick = e => {
    const c = e.target.closest("[data-rsec]");
    if (c) {
      const s = c.dataset.s, on = !c.classList.contains("on"), id = c.dataset.rsec;
      send(() => {
        const b = RB.buttons.find(x => x.id === id);
        if (!b) return {};   // removed meanwhile
        const secs = b.sections.filter(x => x !== s).concat(on ? s : []), all = {};
        if (!b.builtin) return { custom: custom().map(x => x.id === id ? Object.assign(x, { sections: secs }) : x) };
        RB.buttons.filter(x => x.builtin).forEach(x => { all[x.id] = x.id === id ? secs : x.sections; });
        return { sections: all };
      });
      return;
    }
    const d = e.target.closest("[data-rdel]");
    if (d) { ask("Remove this site?", "Remove", true).then(ok => { if (ok) send(() => ({ custom: custom().filter(x => x.id !== d.dataset.rdel) })); }); return; }
    const ns = e.target.closest("#rb-secs [data-s]"); if (ns) ns.classList.toggle("on");
  };
  box.onchange = e => { const s = e.target.closest("[data-rdef]"); if (s) { const k = s.dataset.rdef, v = s.value; send(() => ({ defaults: Object.assign({}, RB.defaults, { [k]: v }) })); } };
  $("rb-add").onclick = () => {
    const secs = [...document.querySelectorAll("#rb-secs .chip.on")].map(x => x.dataset.s);
    const one = { name: $("rb-name").value, url: $("rb-url").value, sections: secs };
    $("rb-add").disabled = true;
    send(() => ({ custom: custom().concat(one) })).then(ok => { if (!ok && $("rb-add")) $("rb-add").disabled = false; });
  };
}

/* 0.8.15: the photo is cut to a square and scaled down here, in halves with smoothing, to 384 px (sharp at 52 px on
   a high-density screen): a large photo shown at 30 px by the browser looked grainy. 0.9.8: a small one is drawn again too: what the file says of the place and the camera stays here. */
async function avatarSquare(file) {
  const img = await createImageBitmap(file);
  const side = Math.min(img.width, img.height), N = Math.min(384, side);
  let c = document.createElement("canvas"), w = side;
  c.width = c.height = side;
  let g = c.getContext("2d");
  g.drawImage(img, (img.width - side) / 2, (img.height - side) / 2, side, side, 0, 0, side, side);
  while (w / 2 >= N) {   // halving keeps the detail a single big step loses
    const h = document.createElement("canvas"); h.width = h.height = Math.round(w / 2);
    const hg = h.getContext("2d"); hg.imageSmoothingQuality = "high"; hg.drawImage(c, 0, 0, h.width, h.height);
    c = h; w = h.width;
  }
  const out = document.createElement("canvas"); out.width = out.height = N;
  g = out.getContext("2d"); g.imageSmoothingQuality = "high"; g.drawImage(c, 0, 0, N, N);
  const blob = await new Promise(res => out.toBlob(res, "image/webp", 0.92));
  return blob && blob.type === "image/webp" ? new File([blob], "avatar.webp", { type: "image/webp" })
    : await new Promise(res => out.toBlob(b => res(b ? new File([b], "avatar.jpg", { type: "image/jpeg" }) : null), "image/jpeg", 0.92));
}
