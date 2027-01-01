/* ======================================================================
   FIRST SIGN-IN (0.8.18): the admin's setup in a large window over the dimmed app (1 Welcome and master
   key, 2 Your library, 3 TMDB, 4 More services, 5 Ready), the Getting started list on Home, and a lighter setup for
   invited users (Welcome, Your accounts, Your preferences). Only the master key cannot be skipped.
   Everything is saved through the routes that already exist: /api/security (the key, shown once, after the password),
   /api/integrations/test and /api/settings/integrations (servers, TMDB, services), /api/scan, /api/import (libimport.js),
   /api/me/media (media.js), Settings › Profile & look (account.js). /api/onboard keeps only where the user is.
   Uses app.js helpers at call time (api, esc, toast, collect, copy, go, INTEG, integState...), so it loads before app.js.
   ====================================================================== */
const OB_SERVERS = ["plex", "jellyfin", "emby", "silo"];
const OB_MORE = ["history", "arr", "mdblist", "mal", "trakt", "ai"];   // INTEG_MAP groups of step 4
let OB = null;

async function maybeOnboard() {   // after every sign-in (app.js)
  const s = await api("/api/onboard");
  if (!s || s.ok === false) return;
  if (s.state === "todo") return obOpen(s);
  if (ME.onboard && !sessionStorage.getItem("rv.later")) masterKeyModal(false);   // an admin from before 0.8.18: the key notice as before
}

/* See the introduction again (the guide and Settings): from Home, so the pages it borrows (media.js, account.js) are not open */
async function obAgain() {
  const r = await api("/api/onboard", { action: "again" });
  if (!r.ok) { toast(r.msg || "It could not be opened", true); return; }
  if (current.split("/")[0] !== "home" && current !== "") { location.hash = "#/home"; await new Promise(r => setTimeout(r, 300)); }
  maybeOnboard();
}

/* only: one step alone (a line of Getting started) */
async function obOpen(s, only) {
  const admin = !!s.admin;
  const st = admin ? await api("/api/settings") : null;
  if (admin && (!st || st.ok === false)) {   // 0.9.9: it stopped here without a word
    modal('<h3 style="margin-top:0">Set up Reviewarr</h3><div id="obfail"></div><div class="row"><span class="sp"></span><button type="button" class="btn-g" id="obfailx">Close</button></div>');
    $("obfailx").onclick = closeModal;
    return boxFailed($("obfail"), st && st.msg, () => { closeModal(); obOpen(s, only); });
  }
  OB = { s, st, admin, only: only || "", at: 0, sum: {}, lib: "", srv: "plex", saved: [], tmdbOk: !!s.tmdb, keyOk: !!s.key_saved, keyNow: "", more: "" };
  OB.steps = admin ? ["welcome", "library", "tmdb", "more", "ready"] : ["hello", "accounts", "prefs"];
  if (admin) {
    OB.saved = OB_SERVERS.filter(id => integState(st, id).on);
    if (OB.saved.length) { OB.lib = "server"; OB.srv = OB.saved[0]; OB.sum.library = OB.saved.map(id => SERVER_NAMES[id] || id).join(" · "); }
    if (OB.keyOk) OB.sum.welcome = "Key saved";
    if (OB.tmdbOk) OB.sum.tmdb = "Connected";
  }
  if (only) OB.at = OB.steps.indexOf(only);
  let w = $("obwrap");
  if (!w) { w = document.createElement("div"); w.id = "obwrap"; w.className = "obwrap"; document.body.appendChild(w); }
  document.body.classList.add("obopen");
  obBehind(true);
  obDraw();
}

/* what is behind the window cannot be reached with Tab */
const obBehind = off => document.querySelectorAll(".app,#bnav").forEach(e => { e.inert = off; });
function obClose(done) {
  const w = $("obwrap"); if (w) w.remove();
  document.body.classList.remove("obopen");
  obBehind(false);
  if (done) api("/api/onboard", { action: "done" }).then(() => { if (current === "home" || current === "") onboardHome(); });
  OB = null;
}

const OB_NAMES = { welcome: "Welcome", library: "Your library", tmdb: "TMDB", more: "More services", ready: "Ready",
  hello: "Welcome", accounts: "Your accounts", prefs: "Your preferences" };
function obRail() {
  return `<aside class="obrail"><div class="obbrand"><img class="logoimg" src="/static/icon-64.png" alt="">Reviewarr</div><div class="obsteps">${OB.steps.map((k, n) => {
    const done = n < OB.at || (OB.only && OB.sum[k]), on = n === OB.at;
    const small = OB.sum[k] || (k === "welcome" && on ? "Required" : ["more", "accounts", "prefs"].includes(k) ? "Optional" : "");
    return `<div class="obsp ${esc(done ? "done" : on ? "on" : "")}"><span class="n">${esc(done ? "✓" : String(n + 1))}</span><span><b>${esc(OB_NAMES[k])}</b>${small ? `<small class="${esc(k === "welcome" && on && !OB.sum[k] ? "lock" : "")}">${esc(small)}</small>` : ""}</span></div>`;
  }).join("")}</div></aside>`;
}

function obDraw() {
  const w = $("obwrap"); if (!w || !OB) return;
  const k = OB.steps[OB.at];
  w.innerHTML = `<div class="obwin" role="dialog" aria-modal="true" aria-label="${esc("Set up Reviewarr")}">${obRail()}<div class="obbody"><div class="obinner" id="obin"></div><div class="obfoot" id="obfoot"></div></div>
    ${k !== "welcome" || OB.keyOk ? `<button class="obx" id="obx" title="${esc("Finish later: what is left waits in Getting started on Home")}" aria-label="${esc("Finish later")}">×</button>` : ""}</div>`;
  if ($("obx")) $("obx").onclick = () => obClose(true);
  /* Enter in a field presses the button that follows it */
  w.onkeydown = e => {
    if (e.key !== "Enter" || e.target.tagName !== "INPUT" || !/^(text|password)$/.test(e.target.type)) return;
    const b = (e.target.closest(".obkeyask") && $("obshow")) || $("obsvsave") || $("obgo");
    if (b && !b.disabled) { e.preventDefault(); b.click(); }
  };
  ({ welcome: obWelcome, library: obLibrary, tmdb: obTmdb, more: obMore, ready: obReady, hello: obHello, accounts: obAccounts, prefs: obPrefs })[k]($("obin"));
}

/* the footer: back, skip, continue (fn: what Continue does first; false = stay) */
function obFoot({ back = true, skip = "", go = "Continue", ok = true, fn = null, skipFn = null } = {}) {
  const f = $("obfoot"); if (!f) return;
  const first = OB.at === 0 || OB.only;
  f.innerHTML = `${back && !first ? `<button class="btn-g" id="obback">${esc("← Back")}</button>` : ""}<span style="flex:1"></span>
    ${skip ? `<button class="btn-g" id="obskip">${esc(skip)}</button>` : ""}<button class="btn-p" id="obgo" ${esc(ok ? "" : "disabled")}>${esc(go)}</button>`;
  if ($("obback")) $("obback").onclick = () => { OB.at--; obDraw(); };
  if ($("obskip")) $("obskip").onclick = async () => { if (skipFn) await skipFn(); obNext(); };
  $("obgo").onclick = async () => {
    const b = $("obgo"); b.disabled = true;
    const r = fn ? await fn() : true;
    if (!OB) return;
    if (r === false) { b.disabled = false; return; }
    obNext();
  };
}
function obNext() {
  if (!OB) return;
  if (OB.only || OB.at >= OB.steps.length - 1) {
    const last = OB.steps[OB.steps.length - 1];
    if (OB.only || last !== "ready") obClose(true);
    return;
  }
  OB.at++; obDraw();
}
const obOkBtn = on => { const b = $("obgo"); if (b) b.disabled = !on; };

/* ---------------------------------------------------------------- 1 Welcome and master key */
async function obWelcome(box) {
  const sec = await api("/api/security");
  if (!OB) return;
  const shown = OB.keyNow ? `<div class="obkey"><span id="obkeyv">${esc(OB.keyNow)}</span><span class="row" style="gap:8px"><button class="btn-s" id="obcopy">${esc("Copy")}</button><button class="btn-s" id="obdl">${esc("Download")}</button></span></div>`
    : sec.key_revealed ? `<p class="obnote">${esc("The key was already shown on " + fmtWhen(sec.key_revealed_at) + ". Use the copy you saved then.")}</p>`
    : `<p class="small muted" style="margin:0 0 8px">${esc("It is shown once, after your password.")}</p><div class="row obkeyask"><input type="password" id="obpw" placeholder="${esc("Your password")}" autocomplete="current-password">${ME.mfa ? `<input type="text" id="obcode" placeholder="${esc("2FA code")}" inputmode="numeric" autocomplete="one-time-code">` : ""}<button id="obshow">${esc("Show the key")}</button></div><div id="obkmsg"></div>`;
  box.innerHTML = `<h3>${esc("Welcome to Reviewarr 👋")}</h3>
    <p>${esc("Your reviews, ratings and notes for movies, shows and anime, all in one place. First, one thing to keep safe: the master key.")}</p>
    ${shown}
    <div class="obwhy"><div><b>${esc("What it is")}</b>${esc("The spare key of your Reviewarr: it locks the passwords of the services you connect and your full backups.")}</div>
      <div><b>${esc("Why keep it")}</b>${esc("If you move Reviewarr or restore a backup, it opens everything again. You will not see it here a second time.")}</div>
      <div><b>${esc("If you lose it")}</b>${esc("Your reviews are safe. You would only type the services' passwords again.")}</div></div>
    <label class="obtick"><input type="checkbox" id="obsaved" ${esc(OB.keyOk ? "checked" : "")}> ${esc("I saved the key somewhere safe (a password manager is best)")}</label>`;
  const can = () => $("obsaved").checked && (OB.keyNow || sec.key_revealed || OB.keyOk);
  obFoot({ ok: can(), fn: async () => {
    const r = await api("/api/security/ack", {});
    if (!r.ok) { toast(r.msg || "Could not save", true); return false; }
    OB.keyOk = true; ME.onboard = false; OB.sum.welcome = "Key saved"; OB.keyNow = "";
  } });
  $("obsaved").onchange = () => obOkBtn(can());
  if ($("obshow")) $("obshow").onclick = async () => {
    const r = await api("/api/security/reveal", { password: $("obpw").value, code: $("obcode") ? $("obcode").value : "" });
    if (!r.ok) { $("obkmsg").innerHTML = `<div class="msg bad">${esc(r.msg || "Not shown")}</div>`; return; }
    OB.keyNow = r.key; obWelcome(box);
  };
  if ($("obcopy")) $("obcopy").onclick = () => copy(OB.keyNow, "Master key");
  if ($("obdl")) $("obdl").onclick = () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob(["Reviewarr master key\n" + OB.keyNow + "\n"], { type: "text/plain" }));
    a.download = "reviewarr-master-key.txt"; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
}

/* the fields of one service (INTEG, integrations.js); the optional "address for the buttons" fields stay in Settings */
function obFields(id) {
  const it = INTEG.flatMap(g => g.items).find(i => i.id === id);
  const src = (OB.st && OB.st.secrets) || {}, vals = OB.st ? integState(OB.st, id).vals : {};
  return it.fields.filter(([, name]) => !name.endsWith("_web_url")).map(([kind, name, label, ph]) => kind === "sec"
    ? `<div class="obfield">${secretField(name, label, src[name] || "", ph)}</div>`
    : `<div class="obfield"><span class="fl">${esc(label)}${id === "emby" && name === "emby_url" ? `<small class="obexpt">${esc("Experimental")}</small>` : ""}</span><input type="text" data-val="${esc(name)}" value="${esc(vals[name] || "")}" placeholder="${esc(ph)}"></div>`).join("") + keyHowHTML(it);
}
/* Test and Save of one service form; returns {ok, msg} */
async function obTest(box, id) {
  let r = await api("/api/integrations/test", Object.assign({ service: id }, collect(box)));
  if (r.reauth) { const c = await confirmAuth("Testing the stored key on a new address"); r = c ? await api("/api/integrations/test", Object.assign({ service: id }, collect(box), c)) : { ok: false, msg: "Not confirmed" }; }
  return r;
}
async function obSave(box) {
  const body = collect(box);
  if (!Object.values(body.values).some(Boolean) && !Object.values(body.secrets).some(Boolean)) return { ok: true, nothing: true };
  let r = await api("/api/settings/integrations", body);
  if (r.reauth) { const c = await confirmAuth("Sending the stored key to a new address"); r = c ? await api("/api/settings/integrations", Object.assign(body, c)) : { ok: false, msg: "Not confirmed" }; }
  if (r.ok) OB.st = await api("/api/settings");
  return r;
}
function obWireTest(box, id, after) {
  const b = box.querySelector("[data-obtest]"), m = box.querySelector(".obmsg") || $("obsvmsg");
  const run = b.onclick = async () => {
    b.disabled = true; b.textContent = "Testing…";
    const r = await obTest(box, id);
    b.disabled = false; b.textContent = r.ok ? "✓ Works" : "✗ Failed · retry";
    m.className = "obmsg " + (r.ok ? "ok" : "bad"); m.textContent = (r.ok ? "✓ " : "") + (r.msg || (r.ok ? "Connected" : "It did not answer"));
    if (after) after(r);
    return !!r.ok;
  };
  box.querySelectorAll("input").forEach(i => i.addEventListener("input", () => { b.textContent = "Test"; m.textContent = ""; m.className = "obmsg"; if (after) after(null); }));
  return run;
}
/* something typed in a form and not saved yet */
const obTyped = box => !!box && [...box.querySelectorAll("[data-val],[data-secret]")].some(i => i.value.trim() !== i.defaultValue.trim());

/* ---------------------------------------------------------------- 2 Your library */
function obLibrary(box) {
  const ch = (k, ico, t, d) => `<div class="obch ${esc(OB.lib === k ? "on" : "")}" data-lib="${esc(k)}" role="button" tabindex="0"><span class="rd"></span><div class="ico">${esc(ico)}</div><b>${esc(t)}</b><p>${esc(d)}</p></div>`;
  box.innerHTML = `<h3>${esc("Where do your titles come from?")}</h3><p>${esc("You can change this later, and add a server or a file at any time.")}</p>
    <div class="obchoices">${ch("server", "🖥️", "My media server", "Plex, Jellyfin, Emby or Silo. Everything on it shows up here, with what you watched.")}
      ${ch("file", "📄", "A file of my ratings", "No server? Start from your IMDb, Letterboxd or Trakt export, or any CSV of ratings and reviews.")}
      ${ch("empty", "✨", "Start empty", "Add titles by hand later. The library starts with nothing in it.")}</div>
    <div id="oblib" style="margin-top:22px"></div>`;
  box.querySelector(".obchoices").onclick = e => { const c = e.target.closest("[data-lib]"); if (c) { OB.lib = c.dataset.lib; obLibrary(box); } };
  box.querySelector(".obchoices").onkeydown = e => { const c = e.target.closest("[data-lib]"); if (c && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); OB.lib = c.dataset.lib; obLibrary(box); } };
  const part = $("oblib");
  if (OB.lib === "server") return obServer(part);
  if (OB.lib === "file") {
    part.innerHTML = '<div id="obimp"></div>';
    impSaved = null;   // every import starts from the default options
    obFoot({ ok: false, fn: () => { if (!impSaved) return false; OB.sum.library = "File · " + impSaved.name; } });
    importReviews($("obimp"), { setup: true });
    const wait = setInterval(() => { if (!OB || OB.lib !== "file" || !$("obimp")) { clearInterval(wait); return; } obOkBtn(!!impSaved); }, 400);
    return;
  }
  if (OB.lib === "empty") {
    part.innerHTML = `<div class="obfound"><b>${esc("Your library starts empty")}</b><p class="small muted" style="margin:4px 0 0">${esc("Add a title from Search, from Discover (with TMDB) or import a file later from Media hub › Library sync. The TMDB step stays optional.")}</p></div>`;
    return obFoot({ fn: () => { OB.sum.library = "Empty"; } });
  }
  obFoot({ ok: false });
}

function obServer(part) {
  const tabs = OB_SERVERS.map(id => `<span class="${esc(OB.srv === id ? "on" : "")}" data-srv="${esc(id)}">${esc((OB.saved.includes(id) ? "✓ " : "") + SERVER_NAMES[id])}</span>`).join("");   // 0.8.19: every button the same size, Emby's tag next to its address
  const saved = OB.saved.length ? `<p class="small muted" style="margin:0 0 10px">${esc("Connected: " + OB.saved.map(id => SERVER_NAMES[id]).join(", ") + ". Pick another to add it too.")}</p>` : "";
  part.innerHTML = `${saved}<div class="obsrv">${tabs}</div><div id="obform">${obFields(OB.srv)}
      <div class="row" style="gap:8px;margin-top:4px"><button class="btest" data-obtest>${esc("Test")}</button>${OB.saved.includes(OB.srv) ? "" : `<button class="btn-g" id="obadd">${esc("Save and add another server")}</button>`}</div>
      <div class="obmsg"></div></div>`;
  part.querySelector(".obsrv").onclick = e => { const t = e.target.closest("[data-srv]"); if (t) { OB.srv = t.dataset.srv; obServer(part); } };
  const form = $("obform");
  let tested = false;
  const test = obWireTest(form, OB.srv, r => { tested = !!(r && r.ok); });
  const save = async () => {
    const r = await obSave(form);
    if (!r.ok) { toast(r.msg || "Could not save", true); return false; }
    if (!r.nothing && !OB.saved.includes(OB.srv)) OB.saved.push(OB.srv);
    if (!OB.saved.length) { toast("Test the server first", true); return false; }
    OB.sum.library = OB.saved.map(id => SERVER_NAMES[id]).join(" · ");
    return true;
  };
  if ($("obadd")) $("obadd").onclick = async () => { if (!tested && !await test()) return; if (await save()) { OB.srv = OB_SERVERS.find(id => !OB.saved.includes(id)) || OB.srv; obServer(part); } };
  // 0.9.5: Continue tests by itself what was typed; the answer shows under the fields
  obFoot({ fn: async () => {
    if (!obTyped(form) && !OB.saved.length) { toast("Write the address and the key of your server first", true); return false; }
    if (!tested && obTyped(form) && !await test()) return false;
    if (!tested && OB.saved.length) { OB.sum.library = OB.saved.map(id => SERVER_NAMES[id]).join(" · "); return true; } return save(); } });
}

/* ---------------------------------------------------------------- 3 TMDB */
function obTmdb(box) {
  const need = OB.lib === "file", rec = OB.lib === "server";
  const tag = need ? ["Required for your file", "need"] : rec ? ["Recommended", "no"] : ["Optional", "no"];
  // 0.8.18: said for someone who has not opened the app yet
  const what = "TMDB (The Movie Database) is a free online catalogue of movies and shows. Reviewarr asks it for what your library cannot tell: when new films and episodes come out, posters and pictures, actors and the films they made, film series, and titles to discover that you do not have yet.";
  const why = need ? "Your file only has names and years. TMDB turns each line into a real title, with its poster, cast, seasons and dates. Without it the library would be a list of plain names."
    : what + (rec ? " Your server's titles work without it: you only miss those extras." : " To add titles by hand you need it.");
  box.innerHTML = `<h3>${esc("Connect TMDB")} <span class="impst ${esc(tag[1])}">${esc(OB.tmdbOk ? "Connected" : tag[0])}</span></h3><p>${esc(why)}</p>
    <div id="obform">${obFields("tmdb")}<small class="dim">${esc("Free: themoviedb.org › Settings › API. Takes two minutes.")}</small>
      <div class="row" style="margin-top:10px"><button class="btest" data-obtest>${esc("Test")}</button></div><div class="obmsg"></div></div>`;
  let tested = false;
  const test = obWireTest($("obform"), "tmdb", r => { tested = !!(r && r.ok); });
  obFoot({ skip: need || OB.tmdbOk ? "" : "Skip", fn: async () => {
    if (!tested && obTyped($("obform")) && !await test()) return false;   // 0.9.5: a key typed and not tested was lost
    if (need && !tested && !OB.tmdbOk) { toast("Your file needs TMDB: paste its key first", true); return false; }
    if (tested) {
      const r = await obSave($("obform"));
      if (!r.ok) { toast(r.msg || "Could not save", true); return false; }
      OB.tmdbOk = true;
    }
    OB.sum.tmdb = OB.tmdbOk ? "Connected" : "Skipped";
  }, skipFn: () => { OB.sum.tmdb = "Skipped"; } });
}

/* ---------------------------------------------------------------- 4 More services */
function obMore(box) {
  const groups = integMapState(OB.st).filter(g => OB_MORE.includes(g.k));
  const card = g => {
    const open = OB.more && g.any.includes(OB.more);
    const state = g.k === "mal" && g.state === "ok" ? "Built in" : g.state === "ok" ? "Connected" : g.state === "err" ? "Problem" : "Set up";
    const pick = open && g.any.length > 1 ? `<div class="obsrv sm">${g.any.map(id => `<span class="${esc(OB.more === id ? "on" : "")}" data-more="${esc(id)}">${esc(INTEG.flatMap(x => x.items).find(i => i.id === id).name)}</span>`).join("")}</div>` : "";
    const form = open ? `${pick}<div class="obinl" id="obform">${obFields(OB.more)}<div class="row" style="gap:8px;align-items:end"><button class="btest" data-obtest>${esc("Test")}</button><button class="btn-p" id="obsvsave">${esc("Save")}</button></div></div><div class="obmsg" id="obsvmsg"></div>` : "";
    // 0.8.18: a click anywhere on a closed card opens it; Close or a click outside closes it
    return `<div class="obsvc ${esc(open ? "open" : "")}" ${open ? "" : `data-card="${esc(g.first)}" role="button" tabindex="0"`}><header><b>${esc(g.name)}</b><button class="impst ${esc(g.state === "ok" ? "ok" : "no")}" data-more="${esc(open ? "" : g.first)}">${esc(open ? "Close" : state)}</button></header><p>${esc(g.feats[0])}.</p>${form}</div>`;
  };
  box.innerHTML = `<h3>${esc("Anything else?")}</h3><p>${esc("Each one adds something. Set them up now, or later in Settings › Integrations.")}</p><div class="obmap">${groups.map(card).join("")}</div>`;
  box.onclick = e => {
    const b = e.target.closest("[data-more], [data-card]");
    if (b) { OB.more = b.dataset.more !== undefined ? b.dataset.more : b.dataset.card; obMore(box); return; }
    if (OB.more && !e.target.closest(".obsvc.open")) { OB.more = ""; obMore(box); }   // a click outside the open card
  };
  box.onkeydown = e => { const c = e.target.closest("[data-card]"); if (c && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); OB.more = c.dataset.card; obMore(box); } };
  if ($("obform")) {
    obWireTest($("obform"), OB.more);
    $("obsvsave").onclick = async () => {
      const r = await obSave($("obform"));
      if (!r.ok) { $("obsvmsg").className = "obmsg bad"; $("obsvmsg").textContent = r.msg || "Could not save"; return; }
      toast("Saved"); OB.more = ""; obMore(box);
    };
  }
  const n = groups.filter(g => g.state === "ok" && g.k !== "mal").length;
  OB.sum.more = n ? plural(n, "service") + " set up" : "";
  obFoot({ skip: "Skip these", fn: async () => {
    if (obTyped($("obform"))) { $("obsvsave").click(); return false; }   // what was typed is saved first
    OB.sum.more = n ? plural(n, "service") + " set up" : "Skipped"; } });
}

/* ---------------------------------------------------------------- 5 Ready */
function obReady(box) {
  const row = (t, v, ok) => `<div><span>${esc(t)}</span><span class="${esc(ok ? "impst ok" : "muted")}">${esc(v)}</span></div>`;
  const reading = OB.saved.length ? "Your library is being read in the background." : OB.lib === "file" ? "Your file is being imported in the background." : "";
  box.innerHTML = `<h3>${esc("You're all set 🎬")}</h3><p>${esc("Here is what is ready. What you skipped waits in the Getting started list on Home.")}</p>
    <div class="obsum">${row("Master key", OB.keyOk ? "Saved" : "Not saved", OB.keyOk)}${row("Library", OB.sum.library || "Not set up", !!OB.sum.library)}
      ${row("TMDB", OB.tmdbOk ? "Connected" : "Skipped", OB.tmdbOk)}${row("More services", OB.sum.more || "Skipped", false)}</div>
    <p class="small muted" style="margin:0 0 6px"><b style="color:var(--text)">${esc("When you are in")}</b> ${esc("(whenever you like):")}</p>
    <ul class="small muted obul"><li>${esc("Link your own account on the servers, to see your stats and watched titles (Settings › My servers).")}</li>
      <li>${esc("Turn on daily backups (Settings › Backups).")}</li><li>${esc("Invite the people who use your server (Settings › Users).")}</li>
      <li>${esc("Bring your reviews from Letterboxd or any CSV (Media hub › Library sync › Reviews).")}</li></ul>
    ${reading ? `<div class="obbg"><span>⏳</span><span><b>${esc(reading)}</b> ${esc("The first time takes a few minutes (a large library can take longer). Look around meanwhile: titles appear as they are read.")}</span></div>` : ""}`;
  obFoot({ back: true, go: "Open Reviewarr", fn: async () => {
    if (OB.saved.length) { const s = await api("/api/scan", {}); if (s.away) { toast(s.msg, true); return false; } }
    if (OB.lib === "file" && impSaved) { const r = await impStartSaved(); if (!r.ok && r.msg) toast(r.msg, true); }
    obClose(true); go("home");
    return false;
  } });
}

/* ---------------------------------------------------------------- invited users */
function obHello(box) {
  box.innerHTML = `<h3>${esc("Welcome to Reviewarr 👋")}</h3>
    <p>${esc("Your reviews, ratings and notes for movies, shows and anime, all in one place. The library comes from the servers you were invited to; what you write is yours.")}</p>
    <p class="small muted">${esc("Two short steps, both optional: link your own accounts and bring your reviews, then pick how dates and the app look.")}</p>`;
  obFoot({ skip: "Skip all", skipFn: () => { OB.at = OB.steps.length - 1; } });
}
function obAccounts(box) {
  box.innerHTML = `<h3>${esc("Bring what is yours")}</h3><p>${esc("Link your account on the servers so your watched titles and ratings show up, and import the reviews you keep elsewhere.")}</p>
    <div class="panel obpanel" id="${esc($("mediabox") ? "obmedia" : "mediabox")}"></div>
    <div class="obfound"><b>${esc("Your ratings and reviews")}</b><p class="small muted" style="margin:2px 0 8px">${esc("IMDb, Letterboxd, Trakt or any CSV: they become your reviews here.")}</p><div id="obimp"></div></div>`;
  renderMediaPanel();
  importReviews($("obimp"));
  obFoot({ skip: "Skip" });
}
async function obPrefs(box) {
  box.innerHTML = `<h3>${esc("Your preferences")}</h3><p>${esc("Your country for release dates, how dates are written, and the look. All of it stays in Settings › Profile & look.")}</p><div id="sbox" class="obsbox"></div>`;
  obFoot({ go: "Done", skip: "" });
  if (document.querySelectorAll("#sbox").length > 1) { $("obin").querySelector(".obsbox").outerHTML = `<p class="small muted">${esc("Settings is open behind this window: pick them there, in Profile & look.")}</p>`; return; }
  await setLook();
}

/* ---------------------------------------------------------------- Home › Getting started (admins) */
async function onboardHome() {
  const box = $("gsbox"); if (!box || !isAdmin()) return;
  const s = await api("/api/onboard");
  if (!s || s.ok === false || s.state !== "done" || s.gs_closed || !$("gsbox")) { if ($("gsbox")) $("gsbox").innerHTML = ""; return; }
  const lines = [["Save the master key", s.key_saved, "welcome"], ["Connect a media server", s.server, "library"], ["Connect TMDB", s.tmdb, "tmdb"],
    ["Add more integrations", s.services > 0, "more"], ["Invite the people who use your server", s.people, "#/settings/users"],
    ["Import or write your first review", s.reviews > 0, "#/discover/requests/sync-reviews"]];
  const done = lines.filter(l => l[1]).length;
  if (done === lines.length) { box.innerHTML = ""; return; }
  if ($("nosrv")) $("nosrv").remove();   // the list says it already
  box.innerHTML = `<div class="gs"><button class="gsx" id="gsx" title="${esc("Close the list")}" aria-label="${esc("Close the list")}">×</button>
    <b>${esc("Getting started")}</b> <span class="small muted">${esc("· " + done + " of " + lines.length + " done")}</span>
    <div class="gsbar"><i style="width:${esc(Math.round(done * 100 / lines.length))}%"></i></div>
    <div class="gsl">${lines.map(([t, ok, to]) => ok ? `<div class="d"><span class="c">✓</span>${esc(t)}</div>`
      : `<div><span class="o">○</span><a data-gs="${esc(to)}" role="button" tabindex="0">${esc(t + " ›")}</a></div>`).join("")}</div></div>`;
  $("gsx").onclick = async () => { if (await took("/api/onboard", { action: "close" })) box.innerHTML = ""; };
  box.querySelectorAll("[data-gs]").forEach(a => a.onclick = () => { const to = a.dataset.gs; if (to.startsWith("#/")) location.hash = to; else obOpen(s, to); });
}
