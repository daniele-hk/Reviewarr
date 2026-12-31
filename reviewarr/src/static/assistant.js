/* ======================================================================
   ACCOUNT › REVIEW ASSISTANT (moved out of app.js in 0.7.4; Your own keys with the same Model menu as the admin's).
   Uses app.js helpers at call time (api, esc, sbox, ask, confirmAuth, modelField, wireModels, isAdmin, ASSIST...),
   so it loads before app.js. Keys are never sent back by the server: only whether one is stored.
   ====================================================================== */
const OWN_AI = [
  { id: "anthropic", name: "Anthropic (Claude)", color: "#d97757", ph: "claude-sonnet-5-5" },
  { id: "openai", name: "OpenAI", color: "#10a37f", ph: "gpt-5" },
  { id: "gemini", name: "Google Gemini", color: "#4285f4", ph: "gemini-3-pro" },
  { id: "compatible", name: "OpenAI compatible", color: "#64748b", ph: "llama3.1:8b" }];

// A home server (0.7.4): st.home = {state: waiting | allowed | refused, origin, by, decided}
function homeLine(h) {
  if (!h) return "";
  if (h.state === "allowed") return `<div class="small dim kh">${esc(h.origin)} · ${esc(h.by ? "allowed by " + h.by + (h.decided ? " on " + fmtDate(h.decided) : "") : "your own server")}</div>`;
  if (h.state === "waiting") return `<div class="wait kh"><span>⏳</span><span>This address is on the home network. An admin must allow <code>${esc(h.origin)}</code> for you before Reviewarr connects to it. You get a notice when it is decided.</span></div>`;
  return `<div class="small dim kh">An admin did not allow ${esc(h.origin)}. Ask them, or use a public https:// address.</div>`;
}

function ownRow(it, st, ready, open) {
  const h = st.home, hp = h && h.state === "waiting" ? '<span class="pill warn">Waiting for an admin</span>' : h && h.state === "refused" ? '<span class="pill bad">Not allowed</span>' : "";
  const pill = hp || (ready ? `<span class="pill ok" title="${esc(st.model)}">Ready · ${esc(st.model)}</span>` : st.set ? '<span class="pill warn">Pick a model</span>' : '<span class="pill">Not set</span>');
  const btns = open ? "" : st.set ? `<span class="acts"><button class="btn-g btn-s" data-own-open="${esc(it.id)}">Change</button><button class="btn-g btn-s btn-d" data-own-rm="${esc(it.id)}">Remove</button></span>`
    : `<span class="acts"><button class="btn-g btn-s" data-own-open="${esc(it.id)}">${esc(it.id === "compatible" ? "Add server" : "Add key")}</button></span>`;
  const body = !open ? "" : `<div class="b">
      ${it.id === "compatible" ? `<span class="fl">Base address</span><input type="text" data-own="url" value="${esc(st.url)}" placeholder="https://openrouter.ai/api/v1 or http://192.168.1.20:11434/v1" spellcheck="false">${homeLine(h)}` : ""}
      <span class="fl">Key${esc(it.id === "compatible" ? " (optional, some servers need none)" : "")}</span><input type="password" data-own="key" autocomplete="off" placeholder="${esc(st.key ? "Leave empty to keep the stored one" : "Paste the key")}">
      ${modelField("model", "Model", it.ph, st.model)}
      <div class="row"><button class="btn-p btn-s" data-own-save="${esc(it.id)}">Save</button><button class="btn-g btn-s" data-own-close>Close</button>${st.set ? `<button class="btn-g btn-s btn-d" style="margin-left:auto" data-own-rm="${esc(it.id)}">Remove</button>` : ""}</div>
      <span class="msg" data-own-msg></span></div>`;
  return `<div class="kr${open ? " open" : ""}" data-own-row="${esc(it.id)}"><div class="h"><i class="sw" style="background:${esc(it.color)}"></i><span class="n">${esc(it.name)}</span>${pill}${btns}</div>${open ? "" : homeLine(h)}${!open && ready && st.drafts ? `<div class="cnt2">${esc(plural(st.drafts, "draft") + " this month")}</div>` : ""}${body}</div>`;
}

function apiChoices(a, cur) {
  const own = (a.choices || []).filter(c => c.startsWith("own:")), shared = a.api || [];
  const name = k => (a.api_names || {})[k] || k;
  const pick = cur === "ask" ? '<option value="ask" selected>Choose one…</option>' : "";   // the key it used was removed
  const lost = cur && cur !== "ask" && !(a.choices || []).includes(cur) ? `<option value="${esc(cur)}" selected>${esc(name(cur.replace(/^own:/, "")))} (not ready)</option>` : "";
  return `${pick}<option value="">First available</option>${lost}` +
    (own.length ? `<optgroup label="Your keys">${own.map(k => `<option value="${esc(k)}" ${k === cur ? "selected" : ""}>${esc(name(k.slice(4)))} · your key</option>`).join("")}</optgroup>` : "") +
    (shared.length ? `<optgroup label="Shared by the admin">${shared.map(k => `<option value="${esc(k)}" ${k === cur ? "selected" : ""}>${esc(name(k))}</option>`).join("")}</optgroup>` : "");
}

let asKept = null;   // 0.9.9: instructions typed and not saved yet: still there when the page is opened again
async function setAssistant() {
  ASSIST = null;
  const a = await loadAssistant(); let p = a.prefs;
  if (!p) return boxFailed(sbox(), a.msg, setAssistant);
  let openId = "";
  ($("aipart") || sbox()).innerHTML = `<div class="cols2"><div class="panel" id="aspanel"><h3>Review assistant</h3><p class="note">Your own settings: other users never see them.</p>
    <div class="form" style="max-width:none">
      <span class="fl">How to draft</span><div class="seg" id="as-mode"><span data-m="web" class="${esc(p.mode === "web" ? "on" : "")}">Copy &amp; open a web chat</span><span data-m="api" class="${esc(p.mode === "api" ? "on" : "")}">API (inside the app)</span></div>
      <div id="as-web" ${esc(p.mode === "web" ? "" : "hidden")}>
        <span class="fl">Assistant</span><select id="as-provider">${Object.entries(a.web).map(([k, n]) => `<option value="${esc(k)}" ${k === p.provider ? "selected" : ""}>${esc(n)}${esc(k === "custom" ? " (your link)" : "")}</option>`).join("")}</select>
        <span class="fl">Chat or project link (optional)</span><input type="text" id="as-link" value="${esc(p.link)}" placeholder="https://… e.g. a Claude project or a custom GPT">
        <div class="small muted" style="margin-top:4px">With a link the prompt is copied and you paste it there. Without, a new chat opens with the prompt already in it (Claude, ChatGPT, Perplexity); a very long prompt is copied, and you paste it.</div>
        <span class="fl">Button label</span><input type="text" id="as-label" value="${esc(p.label)}" maxlength="40" placeholder="${esc("Open " + a.web[p.provider])}">
      </div>
      <div id="as-api" ${esc(p.mode === "api" ? "" : "hidden")}>
        <span class="fl">Your own keys</span>
        <div class="small muted">Billed to your account at the provider. Stored encrypted and never shown again; who runs the server could still reach them, so prefer a key with a spending limit.</div>
        <div class="kl" id="as-own"></div>
        <div id="as-use"></div>
      </div>
      <span class="fl">Your instructions</span><textarea id="as-ins" rows="6">${esc(p.instructions)}</textarea><div class="small muted" id="as-insn" aria-live="polite"></div>
      <div class="row" style="gap:14px"><div style="flex:1;min-width:120px"><span class="fl">Min characters</span><input type="number" id="as-min" value="${esc(p.min_chars)}" min="100"></div>
        <div style="flex:1;min-width:120px"><span class="fl">Max characters</span><input type="number" id="as-max" value="${esc(p.max_chars)}" min="200"></div>
        <div style="flex:1;min-width:120px"><span class="fl">Language</span><input type="text" id="as-lang" value="${esc(p.language)}"></div></div>
      <label class="chk" style="margin-top:8px"><input type="checkbox" id="as-samples" ${esc(p.samples ? "checked" : "")}> Add the start of my last two reviews, private ones included, as voice samples</label>
      <div class="row" style="margin-top:6px"><button class="btn-p" id="as-save">Save</button><span class="msg" id="as-msg"></span></div>
    </div></div></div>`;
  /* what the assistant receives: in the right column, shown while Review assistant is lit in the index; a panel when there is no column */
  const recv = `<p class="note">The title, year, genres and IMDb link, your rating (only to set the tone, with the rule never to write it), your notes, your instructions and the length you chose. With <i>voice samples</i> on, also the title and the first 600 characters of your last two reviews, private ones included. It answers with a title and a review that you paste back.</p>
      <p class="note">If the answer has no <code>TITLE:</code> and <code>REVIEW:</code> markers, the first line becomes the title and the rest the review.</p>
      <p class="note">With your own key the prompt goes straight from Reviewarr to that provider. With a key an admin shares, who runs that service can read what is sent. <a class="score" href="#/help/ai">Guide →</a></p>`, sas = $("sas");
  if (sas && getComputedStyle(sas).display !== "none") {
    sas.querySelectorAll('[data-for="Review assistant"]').forEach(b => b.remove());
    sas.insertAdjacentHTML("beforeend", `<div class="sasbox" data-for="Review assistant"><h4>What the assistant receives</h4>${recv}</div>`);
    if (typeof setAsidePlace === "function") setAsidePlace();
  } else $("aspanel").insertAdjacentHTML("afterend", `<div class="panel"><h3>What the assistant receives</h3>${recv}</div>`);

  const drawUse = () => {
    const cur = $("as-apiprov") ? $("as-apiprov").value : p.api;
    const none = isAdmin() ? 'No key yet. Add your own above, or one for everybody in <a class="score" href="#/settings/integrations">Integrations</a>. You can still copy the prompt.'
      : "No key yet. Add your own above, or ask an admin to share one. You can still copy the prompt.";
    if (!(a.choices || []).length && !cur) { $("as-use").innerHTML = '<div class="empty small" style="margin-top:12px"></div>'; $("as-use").firstChild.innerHTML = none; return; }
    $("as-use").innerHTML = `<span class="fl">Use for “Generate here”</span><select id="as-apiprov" style="width:100%">${apiChoices(a, cur)}</select>
        <div class="small muted" style="margin-top:4px">“First available” tries your keys first, then the ones an admin shares. API usage is billed by the provider.</div>
        ${a.shared_left ? `<div class="small dim" style="margin-top:4px">${esc("Shared keys: " + a.shared_left[0] + " of " + a.shared_left[1] + " drafts used this month.")}</div>` : ""}`;
  };
  const drawOwn = () => {
    $("as-own").innerHTML = OWN_AI.map(it => ownRow(it, a.own[it.id], (a.choices || []).includes("own:" + it.id), it.id === openId)).join("");
    const row = openId && [...$("as-own").querySelectorAll("[data-own-row]")].find(r => r.dataset.ownRow === openId);
    if (row) {
      const it = OWN_AI.find(x => x.id === openId), st = a.own[openId];
      wireModels(row, it, null, { stored: st.set, body: () => ownBody(row, it) });
      const u = row.querySelector('[data-own="url"]'); if (u) u.focus(); else row.querySelector('[data-own="key"]').focus();
    }
    drawUse();
  };
  const ownBody = (row, it) => {
    const b = { provider: it.id, model: row.querySelector(".mdl input").value.trim() };
    const k = row.querySelector('[data-own="key"]').value.trim(), u = row.querySelector('[data-own="url"]');
    if (k) b.key = k;
    if (u) b.url = u.value.trim();
    return b;
  };
  const refresh = r => { if (r.own) a.own = r.own; if (r.choices) a.choices = r.choices; ASSIST = null; };

  $("as-own").onclick = async e => {
    const t = e.target.closest("button"); if (!t) return;
    if (t.dataset.ownOpen) { openId = t.dataset.ownOpen; drawOwn(); return; }
    if (t.hasAttribute("data-own-close")) { openId = ""; drawOwn(); return; }
    if (t.dataset.ownRm) {
      const it = OWN_AI.find(x => x.id === t.dataset.ownRm);
      if (!await ask("Remove your own " + it.name + " key? Drafts with it stop until you add one again.", "Remove", true)) return;
      const r = await api("/api/me/ai/remove", { provider: it.id });
      if (r.ok) {
        if (($("as-apiprov") ? $("as-apiprov").value : p.api) === "own:" + it.id) { p.api = "ask"; $("as-use").innerHTML = ""; }   // no other key takes its place by itself
        refresh(r); openId = ""; drawOwn(); toast(it.name + " key removed"); } else toast(r.msg || "Could not remove it", true);
      return;
    }
    if (t.dataset.ownSave) {
      const row = t.closest("[data-own-row]"), it = OWN_AI.find(x => x.id === t.dataset.ownSave), msg = row.querySelector("[data-own-msg]");
      const body = ownBody(row, it);
      t.disabled = true; msg.textContent = "Saving…"; msg.className = "msg";
      let r = await api("/api/me/ai/key", body);
      if (r.reauth) {   // the stored key would go to a new address: confirm it is you
        const c = await confirmAuth("Sending your stored key to a new address");
        r = c ? await api("/api/me/ai/key", Object.assign(body, c)) : { ok: false, msg: "Not confirmed" };
      }
      if (!row.isConnected) return;
      t.disabled = false;
      if (!r.ok) { msg.textContent = r.msg || "Could not save"; msg.className = "msg bad"; return; }
      refresh(r); openId = ""; drawOwn(); toast(it.name + " saved");
    }
  };
  drawOwn();

  let mode = p.mode;
  $("as-mode").onclick = e => { const m = e.target.closest("[data-m]"); if (!m) return; mode = m.dataset.m; $("as-mode").querySelectorAll("span").forEach(s => s.classList.toggle("on", s === m)); $("as-web").hidden = mode !== "web"; $("as-api").hidden = mode !== "api"; };
  $("as-provider").onchange = e => { $("as-label").placeholder = "Open " + a.web[e.target.value]; };
  const ins = $("as-ins"), typed = () => ins.value.trim() !== String(p.instructions).replace(/\r\n/g, "\n").trim();
  if (asKept != null) { ins.value = asKept; if (typed()) $("as-msg").textContent = "Your instructions are not saved yet"; else asKept = null; }
  ins.addEventListener("input", () => { asKept = typed() ? ins.value : null; });
  textRoom(ins, $("as-insn"), a.limits.instructions);
  // 0.9.9: only what was changed on this page is sent; newer instructions of another device are never replaced without asking
  const save = async () => {
    const all = { mode, provider: $("as-provider").value, link: $("as-link").value, label: $("as-label").value, ...($("as-apiprov") ? { api: $("as-apiprov").value } : {}),
      min_chars: $("as-min").value, max_chars: $("as-max").value, language: $("as-lang").value, samples: $("as-samples").checked };
    const data = Object.fromEntries(Object.entries(all).filter(([k, v]) => String(v) !== String(p[k])));
    if (typed()) Object.assign(data, { instructions: ins.value, seen: p.instructions });
    const sent = ins.value, r = await api("/api/me/assistant", data);
    if (r.need === "newer" && ins.isConnected) {
      const v = await opAsk({ body: r.instructions }, "version of your instructions");   // otherpage.js
      if (!v) return;
      p.instructions = r.instructions;
      if (v === "other") { ins.value = r.instructions; ins.dispatchEvent(new Event("input")); }
      return save();
    }
    if (r.ok) { ASSIST = null; p = r.prefs; if (asKept === sent) asKept = null; }
    if ($("as-msg")) $("as-msg").textContent = r.ok ? "Saved." : (r.msg || "Could not save");
  };
  $("as-save").onclick = save;
}
/* 0.9.9: how much of a text box is used. Over the limit the count turns red and says by how much: nothing is ever cut in silence */
function textRoom(box, out, max) {
  const show = () => {
    const n = box.value.trim().length, over = n - max;
    out.textContent = n.toLocaleString() + " of " + max.toLocaleString() + " characters" + (over > 0 ? " · too long by " + over.toLocaleString() + ": shorten it" : "");
    out.classList.toggle("toolong", over > 0);
  };
  box.addEventListener("input", show); show();
}
