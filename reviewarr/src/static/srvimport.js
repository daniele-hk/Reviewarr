/* ======================================================================
   IMPORT FROM THE SERVERS (0.9.7, v124): Settings › Users, admins. Three steps in one window:
   1 Choose: everybody Plex, Jellyfin, Emby and Silo know, by server; 2 Review: what is not certain is asked (the same name
   on two servers, a name that is already a user), nobody is ever joined on its own and who is left without an answer stays
   out; 3 Links: an invite for each new user. Nothing is created before Confirm and import (with the admin's password).
   Uses app.js / invite.js helpers at call time (api, esc, modal, closeModal, confirmAuth, copy, plural, setUsers, $).
   ====================================================================== */
let SI = null;   // {people, notes, servers, users, f, on: Set, dec: {question: answer}, names: {id: username}, join: {id: id}}
const siNorm = n => { const s = String(n || "").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase(); return s.replace(/[^\p{L}\p{N}\p{M}]/gu, "") || s.trim(); };   // a name of emoji only is compared as it is
const SI_MAX = 50;   // people in one import (srvpeople.MAX_IMPORT)
const siRow = id => SI.people.find(p => p.id === id);
const siTag = p => `<span class="sitag"><img class="msic" src="${esc(svcIconSrc(p.server))}" alt="">${esc(p.name)} <i>${esc(SERVER_NAMES[p.server] || p.server)}</i></span>`;
const siSteps = n => `<div class="sisteps">${["1 Choose", "2 Review", "3 Links"].map((x, i) => `<span class="${esc(i + 1 === n ? "on" : "")}">${esc(x)}</span>`).join("")}</div>`;

async function importServers(users, tracearr) {
  modal('<h3>Import from the servers</h3><p class="note"><span class="spin"></span> Reading who has an account on the servers…</p>');
  const r = await api("/api/users/server-people");
  if (!r.ok) { modal(`<h3>Import from the servers</h3><p class="note">${esc(r.msg || "The servers could not be read.")}</p><div class="row"><span class="sp"></span><button class="btn-p" id="si-no">Close</button></div>`); $("si-no").onclick = closeModal; return; }
  SI = { people: r.people || [], notes: r.notes || [], servers: r.servers || [], users, tracearr, f: "", on: new Set(), dec: {}, names: {}, join: {} };
  siChoose();
}
/* step 1 */
function siChoose() {
  const list = SI.people.filter(p => !SI.f || p.server === SI.f), chip = (k, n) => `<button type="button" class="chip ${esc(SI.f === k ? "on" : "")}" data-sif="${esc(k)}">${esc(n)}</button>`;
  const row = p => `<label class="sirow ${esc(p.user ? "off" : "")}"><input type="checkbox" data-sion="${esc(p.id)}" ${esc(p.user ? "disabled" : "")} ${esc(SI.on.has(p.id) ? "checked" : "")}><span>${siTag(p)}${p.note ? `<small>${esc(p.note)}</small>` : ""}</span><span class="small muted">${esc(p.user ? "Already " + p.user : "")}</span></label>`;
  modal(`<div class="siwin">${siSteps(1)}<h3>Import from the servers</h3><p class="note">Tick who should have an account. Nothing is created yet.</p>
    ${SI.notes.map(n => `<div class="invwarn">${esc(n.msg)}</div>`).join("")}
    ${SI.servers.length > 1 ? `<div class="chips">${chip("", "All")}${SI.servers.map(s => chip(s, SERVER_NAMES[s] || s)).join("")}</div>` : ""}
    <div class="silist">${list.map(row).join("") || `<div class="empty">${esc(SI.servers.length ? "Nobody here." : "Connect a media server first, in Settings › Integrations.")}</div>`}</div>
    ${SI.servers.includes("plex") && (!SI.f || SI.f === "plex") ? '<p class="small muted">Whoever owns the Plex server is not in this list: they link their account in Settings › My servers.</p>' : ""}
    ${SI.tracearr ? '<p class="small muted">You use Tracearr: <button type="button" class="linkbtn" id="si-tr">import from Tracearr instead</button> links their Tracearr history and can send the invites by email.</p>' : ""}
    <div class="row"><button class="btn-g" id="si-all">Tick all</button><span class="sp"></span><button class="btn-g" id="si-no">Cancel</button><button class="btn-p" id="si-next"></button></div></div>`);
  const next = () => { $("si-next").textContent = SI.on.size ? "Review " + SI.on.size : "Review"; $("si-next").disabled = !SI.on.size; };
  next();
  document.querySelectorAll("[data-sif]").forEach(b => { b.onclick = () => { SI.f = b.dataset.sif; siChoose(); }; });
  document.querySelectorAll("[data-sion]").forEach(c => { c.onchange = () => { SI.on[c.checked ? "add" : "delete"](c.dataset.sion); next(); }; });
  $("si-all").onclick = () => { list.filter(p => !p.user).forEach(p => SI.on.add(p.id)); siChoose(); };
  if ($("si-tr")) $("si-tr").onclick = importTracearr;
  $("si-no").onclick = closeModal;
  $("si-next").onclick = () => siReview();
}
/* What would be made of the ticked people: {same: names on several servers, units: one per person, with the question about
   an existing user, if any}. A unit is a list of accounts; ready: it has every answer */
function siPlan() {
  const lead = id => { const seen = new Set(); while (SI.join[id] && SI.on.has(SI.join[id]) && !seen.has(id)) { seen.add(id); id = SI.join[id]; } return id; };
  const by = new Map();
  SI.people.filter(p => SI.on.has(p.id)).forEach(p => { const k = lead(p.id); by.set(k, (by.get(k) || []).concat(p)); });
  let units = [...by.entries()].map(([id, acc]) => ({ id, acc: acc.sort((a, b) => (b.id === id) - (a.id === id)), key: siNorm(siRow(id).name) }));
  const groups = new Map();
  units.forEach(u => groups.set(u.key, (groups.get(u.key) || []).concat(u)));
  const same = [...groups.values()].filter(g => g.length > 1).map(g => ({ q: "same:" + g.map(u => u.id).join("|"), units: g }));
  let out = 0;
  same.forEach(s => {
    const a = SI.dec[s.q];
    if (a === "one") { units = units.filter(u => !s.units.includes(u)); units.push({ id: s.units[0].id, acc: s.units.flatMap(u => u.acc), key: s.units[0].key }); }
    else if (a !== "two") { units = units.filter(u => !s.units.includes(u)); out += s.units.length; }
  });
  const taken = new Set(SI.users.map(n => n.toLowerCase()));
  units.forEach(u => {
    const p = siRow(u.id), who = SI.users.find(n => siNorm(n) === u.key);
    if (who) { u.who = who; u.q = "user:" + u.id; u.a = SI.dec[u.q] || ""; }
    let n = p.username;
    if (taken.has(n.toLowerCase())) n = (p.username.slice(0, 22) + "." + p.server).slice(0, 32);
    for (let k = 2; taken.has(n.toLowerCase()); k++) n = p.username.slice(0, 28) + k;
    u.name = SI.names[u.id] !== undefined ? SI.names[u.id] : n;
    if (u.a !== "link") taken.add(n.toLowerCase());
  });
  out += units.filter(u => u.who && (!u.a || u.a === "skip")).length;
  const go = units.filter(u => !u.who || u.a === "link" || u.a === "new");
  return { same, units, go, out };
}
function siProblem(go) {
  if (go.length > SI_MAX) return `At most ${SI_MAX} people at a time: leave out ${go.length - SI_MAX} and import them after.`;
  const names = go.filter(u => u.a !== "link").map(u => u.name);
  const bad = names.find(n => !/^[A-Za-z0-9._-]{3,32}$/.test(n));
  if (bad !== undefined) return "“" + bad + "”: a username has 3 to 32 letters, numbers, dots, dashes or underscores.";
  const low = names.map(n => n.toLowerCase()), users = SI.users.map(n => n.toLowerCase());
  const dup = names.find((n, i) => low.indexOf(low[i]) !== i || users.includes(low[i]));
  return dup !== undefined ? "“" + dup + "” is already taken: change one of the two." : "";
}
/* step 2 */
function siReview(msg) {
  const at = $("modalbox").scrollTop, P = siPlan(), problem = siProblem(P.go);
  const seg = (q, a, opts) => `<div class="sians">${opts.map(([v, l]) => `<button type="button" class="chip ${esc(a === v ? "on" : "")}" data-siq="${esc(q)}" data-sia="${esc(v)}">${esc(l)}</button>`).join("")}</div>`;
  const name = u => `<input type="text" class="siname" data-sin="${esc(u.id)}" maxlength="32" autocomplete="off" aria-label="Username" title="Username" value="${esc(u.name)}">`;
  const tags = u => u.acc.map(siTag).join("");
  const askSame = s => { const a = SI.dec[s.q] || "", all = s.units.flatMap(u => u.acc), done = a === "two" ? P.units.filter(u => s.units.some(x => x.id === u.id) && !u.who) : a === "one" ? P.units.filter(u => u.id === s.units[0].id && !u.who) : [];
    return `<div class="siq ${esc(a ? "done" : "")}"><b>${esc((all.length === 2 ? "Two accounts are" : all.length + " accounts are") + " called “" + all[0].name + "”. The same person?")}</b><div>${all.map(siTag).join("")}</div>
      ${seg(s.q, a, [["one", "Same person: one user"], ["two", "Different people"], ["skip", "Leave them out"]])}${done.map(u => `<div class="siline">${tags(u)}${name(u)}</div>`).join("")}</div>`; };
  const askUser = u => `<div class="siq ${esc(u.a ? "done" : "")}"><b>${esc("There is already a user called “" + u.who + "”. Is it them?")}</b><div>${tags(u)}</div>
      ${seg(u.q, u.a, [["link", "Yes, add it to " + u.who], ["new", "No, someone else"], ["skip", "Leave out"]])}${u.a === "new" ? `<div class="siline">${name(u)}</div>` : ""}</div>`;
  const asked = new Set(P.same.flatMap(s => s.units.map(u => u.id)));
  const plain = P.units.filter(u => !u.who && !asked.has(u.id));
  const ready = u => `<div class="siready"><div>${tags(u)}${u.acc.length > 1 ? ` <button type="button" class="linkbtn small" data-sisep="${esc(u.id)}">Separate</button>` : ""}</div>${name(u)}
      ${plain.length > 1 ? `<select data-sij="${esc(u.id)}" aria-label="Join with another account" title="The same person with another name on another server"><option value="">Same person as…</option>${plain.filter(x => x !== u).map(x => `<option value="${esc(x.id)}">${esc(siRow(x.id).name + " (" + (SERVER_NAMES[siRow(x.id).server] || "") + ")")}</option>`).join("")}</select>` : ""}
      <button type="button" class="btn-g btn-s" data-siskip="${esc(u.id)}">Skip</button></div>`;
  const made = P.go.filter(u => u.a !== "link").length, linked = P.go.length - made, users = P.units.filter(u => u.who);
  const sum = [made ? plural(made, "new user") : "", linked ? linked + " added to a user you have" : "", P.out ? P.out + " left out" : ""].filter(Boolean).join(" · ") || "Nobody to import";
  modal(`<div class="siwin">${siSteps(2)}<h3>Review</h3><p class="note">Nothing is created until you confirm. Who is left without an answer stays out, and the others go in.</p>
    ${P.same.length || users.length ? `<h4>To decide</h4>${P.same.map(askSame).join("")}${users.map(askUser).join("")}` : ""}
    ${plain.length ? `<h4>Ready</h4>${plain.map(ready).join("")}` : ""}
    <div class="msg" id="si-msg">${esc(problem || msg || "")}</div>
    <div class="row"><button class="btn-g" id="si-back">Back</button><span class="small muted">${esc(sum)}</span><span class="sp"></span><button class="btn-p" id="si-go" ${esc(P.go.length && !problem ? "" : "disabled")}>Confirm and import</button></div></div>`);
  $("modalbox").scrollTop = at;
  document.querySelectorAll("[data-siq]").forEach(b => { b.onclick = () => { SI.dec[b.dataset.siq] = b.dataset.sia; siReview(); }; });
  document.querySelectorAll("[data-sin]").forEach(i => { i.oninput = () => {   // checked in place: drawing the window again here would swallow the click on Confirm
    SI.names[i.dataset.sin] = i.value.trim();
    const go = siPlan().go, p = siProblem(go);
    $("si-msg").textContent = p;
    $("si-go").disabled = !go.length || !!p;
  }; });
  document.querySelectorAll("[data-sij]").forEach(s => { s.onchange = () => { if (s.value) SI.join[s.value] = s.dataset.sij; siReview(); }; });
  document.querySelectorAll("[data-sisep]").forEach(b => { b.onclick = () => { P.units.find(u => u.id === b.dataset.sisep).acc.forEach(p => { delete SI.join[p.id]; }); siReview(); }; });
  document.querySelectorAll("[data-siskip]").forEach(b => { b.onclick = () => { plain.find(u => u.id === b.dataset.siskip).acc.forEach(p => { SI.on.delete(p.id); delete SI.join[p.id]; }); if (SI.on.size) siReview(); else siChoose(); }; });
  $("si-back").onclick = siChoose;
  $("si-go").onclick = async () => {
    const plan = siPlan(), people = plan.go.map(u => Object.assign({ accounts: u.acc.map(p => p.id) }, u.a === "link" ? { link_to: u.who } : { username: u.name }));
    const c = await confirmAuth("Importing " + plural(people.length, "person", "people"));
    if (!c) { siReview(); return; }
    modal('<p class="note"><span class="spin"></span> Importing…</p>');
    const r = await api("/api/users/server-import", Object.assign({ people }, c));
    if (!r.ok) { siReview(r.msg || "Could not import"); return; }
    siLinks(r.results || [], plan.out);
  };
}
/* step 3 */
function siLinks(rows, out) {
  const btn = (n, k, l) => rows[n].links[k] ? `<button type="button" class="btn-s" data-sicopy="${esc(n)}" data-sik="${esc(k)}">${esc(l)}</button>` : "";
  const line = (x, n) => `<div class="siready"><div><b>${esc(x.username)}</b> <span class="small ${esc(x.ok ? "okline" : "badline")}">${esc(!x.ok ? x.msg : x.linked ? "accounts added, no link needed" : "invited")}</span></div>${x.links ? btn(n, "home", "Copy home link") + btn(n, "outside", "Copy outside link") : ""}</div>`;
  modal(`<div class="siwin">${siSteps(3)}<h3>Done</h3><p class="note">Send each new user their link, in a private message: it works once, for 72 hours. The links are shown only now; a new one can be made from Users.</p>
    ${rows.map(line).join("")}
    <p class="small muted">${esc("What Reviewarr recorded of their plays is theirs already. For their watched marks, each one links their account in Settings › My servers." + (out ? " " + out + " left out: import them whenever you like." : ""))}</p>
    <div class="row"><span class="sp"></span><button class="btn-p" id="si-done">Done</button></div></div>`);
  document.querySelectorAll("[data-sicopy]").forEach(b => { b.onclick = () => copy(rows[Number(b.dataset.sicopy)].links[b.dataset.sik], "Link"); });
  $("si-done").onclick = () => { SI = null; closeModal(); setUsers(); };
}
