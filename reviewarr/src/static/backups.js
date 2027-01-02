/* SETTINGS › BACKUPS (moved out of app.js in 0.8.13): daily backups, the portable full backup, restores.
   0.8.13: before a restore, and before the password is asked, a window shows what comes back (accounts, admins this
   installation does not have today, reviews; for a full backup also the integration addresses that would change), and
   warns when a daily backup is not signed by this Reviewarr (made before 0.8.13, copied in by hand, or changed). */

/* restorePreview: resolves true only for the Restore button. s: the summary the server read from the file;
   o.unsigned: the warning text for an unsigned daily backup; o.what: what the restore replaces. */
function restorePreview(title, s, o = {}) {
  s = s || {};
  const users = Array.isArray(s.users) ? s.users : [], fresh = Array.isArray(s.new_admins) ? s.new_admins : [];
  const integ = Array.isArray(s.integrations) ? s.integrations : [];
  const back = Array.isArray(s.back) ? s.back : [], left = Array.isArray(s.left) ? s.left : [];
  const m = s.more || {};   // a full backup: what comes with the database
  const isBack = new Set(back.map(n => String(n).toLowerCase()));
  const isNew = new Set(fresh.map(n => String(n).toLowerCase()));
  const more = (s.users_total || 0) - users.length;
  return new Promise(resolve => {
    modal(`<h3>${esc(title)}</h3>
      ${o.unsigned ? `<div class="banner"><b>Not signed by this Reviewarr</b><span class="muted">${esc(o.unsigned)}</span></div>` : ""}
      ${s.other_key ? `<div class="banner"><b>From another installation</b><span class="muted">${esc("It was locked with another master key. Its stored keys are moved to this installation's key.")}</span></div>` : ""}
      ${s.lost_keys ? `<div class="banner"><b>Keys that cannot be read</b><span class="muted">${esc(plural(s.lost_keys, "stored key") + " in this backup were locked with another master key, not the one of today nor the one in the backup: after the restore they must be typed again, and who had 2FA cannot sign in with the code.")}</span></div>` : ""}
      ${fresh.length ? `<div class="banner"><b>Admins that do not exist today</b><span class="muted">${esc(fresh.join(", ") + ". They get full control of Reviewarr after the restore: go on only if you know them.")}</span></div>` : ""}
      ${Array.isArray(s.changed_admins) && s.changed_admins.length ? `<div class="banner"><b>Admins with another password or 2FA</b><span class="muted">${esc(s.changed_admins.join(", ") + ". After the restore they sign in as when this backup was made: go on only if that is what you expect.")}</span></div>` : ""}
      ${Array.isArray(s.changed_users) && s.changed_users.length ? `<div class="banner"><b>Users with another password or 2FA</b><span class="muted">${esc(s.changed_users.slice(0, 10).join(", ") + (s.changed_users.length > 10 ? " and more" : "") + ". They sign in again as when this backup was made. Tell them, or give them a new password after the restore.")}</span></div>` : ""}
      ${Array.isArray(s.other_people) && s.other_people.length ? `<div class="banner"><b>The same name, another account</b><span class="muted">${esc(s.other_people.slice(0, 10).join(", ") + ". Today this name belongs to an account made at another time: the one in the backup comes back in its place, and the photo and files of today's are put aside.")}</span></div>` : ""}
      ${s.undated ? `<div class="banner"><b>Signed the old way</b><span class="muted">${esc("Its signature is from before 0.9.8 and does not say when it was made or under which name: check below that it is the one you expect.")}</span></div>` : ""}
      ${back.length ? `<div class="banner"><b>Accounts that do not exist today</b><span class="muted">${esc(back.slice(0, 10).join(", ") + (back.length > 10 ? " and more" : "") + ". They can sign in again with the password they had: delete them again after the restore if they must not.")}</span></div>` : ""}
      <p class="note">${esc(o.what || "")}</p>
      <p class="note">${esc(plural(s.users_total || 0, "account") + " (" + plural(s.admins || 0, "admin") + ") · " + plural(s.reviews || 0, "review") + (s.made ? " · made " + fmtWhen(s.made) : ""))}</p>
      ${s.more ? `<p class="note">${esc("Also inside: " + plural(m.plays || 0, "play") + " of the viewing history, " + plural(m.corrections || 0, "correction") + " by hand, " + plural(m.photos || 0, "photo") + ", " + plural(m.artwork || 0, "picture") + " of your own artwork. They only add what is missing here.")}</p>` : ""}
      ${users.length ? `<div style="max-height:200px;overflow:auto"><table><tbody>${users.map(u => `<tr><td>${esc(u.username)}</td><td class="small ${esc(isNew.has(String(u.username).toLowerCase()) ? "bad" : "dim")}">${esc(u.role === "admin" ? (isNew.has(String(u.username).toLowerCase()) ? "admin · new" : "admin") : isBack.has(String(u.username).toLowerCase()) ? "user · not here today" : "user")}</td></tr>`).join("")}</tbody></table></div>` : ""}
      ${more > 0 ? `<div class="small dim">${esc("and " + plural(more, "more account"))}</div>` : ""}
      ${integ.length ? `<h4>Settings that change</h4><table><tbody>${integ.map(c => `<tr><td>${esc(c.key)}</td><td class="small">${esc((c.now || "none") + " → " + (c.then || "none"))}</td></tr>`).join("")}</tbody></table>` : ""}
      ${left.length ? `<h4>Settings to set again by hand</h4><p class="note">${esc("They stay as they are here: " + left.join(", ") + ".")}</p>` : ""}
      <div class="row" style="margin-top:14px"><span style="flex:1"></span><button type="button" class="btn-g" id="rp-no">Cancel</button><button type="button" class="btn-d" id="rp-ok">Restore</button></div>`);
    modalCancel = () => resolve(false);
    $("rp-no").onclick = () => closeModal();
    $("rp-ok").onclick = () => { modalCancel = null; closeModal(); resolve(true); };
    $("rp-no").focus();
  });
}

async function setBackups() {
  const b = await api("/api/backups");
  if (!setHere("backups")) return;
  if (!b.config) return boxFailed(sbox(), b.msg, setBackups);
  const cfg = b.config || {}, list = b.backups || [], fold = b.folder || {}, res = cfg.result;
  // 0.6.7: the outcome of the last backup or restore, without opening the log
  const WHAT = { daily: "Daily backup", manual: "Backup", restore: "Restore", full: "Full backup", import: "Full backup restore" };
  const result = res ? `<div class="bkres ${res.ok ? "ok" : "bad"}" role="status"><i>${res.ok ? "✓" : "!"}</i><div><b>${esc(WHAT[res.what] || "Backup")} ${res.ok ? (res.what === "full" ? "prepared and sent to your browser" : res.what === "import" || res.what === "restore" ? "done" : "saved") : "failed"}</b>
    <small>${esc(fmtWhen(res.at))}${res.ok ? (res.msg ? " · " + esc(res.msg) : "") : " · " + esc(res.msg || "the log has the details")}</small></div></div>` : "";
  const where = fold.external ? `in <code>${esc(fold.path)}</code>, the backup folder mapped in the Docker template` : "in <code>data/backups</code>, inside the data folder";
  const back = typedKept();   // pagestate.js
  sbox().innerHTML = `${result}<div class="cols2"><div class="panel"><h3>Daily backups</h3><p class="note">A copy of the database (reviews, users, drafts, each user's settings, encrypted keys) is saved every day ${where}. <a class="score" href="#/help/backups">More →</a></p>
      ${fold.problem ? `<div class="banner"><b>Backup folder</b><span class="muted">${esc(fold.problem)}</span></div>` : ""}
      ${srow("Daily backup", cfg.last ? "Last backup " + esc(fmtWhen(cfg.last)) : "No backup made yet", setTog("b-on", cfg.enabled))}
      ${srow("Keep the latest", "Older copies are removed.", `<input type="number" id="b-keep" value="${esc(cfg.keep || 14)}" min="1" max="365" style="width:80px"> backups <button class="btn-s" id="b-save">Save</button>`)}
      ${srow("Back up now", "A copy right away, beside the daily ones.", '<button id="b-run">Back up now</button>')}
      ${list.length ? `<table style="margin-top:12px"><tbody>${list.slice(0, 10).map(f => `<tr><td>${esc(fmtWhen(f.at))}<div class="small dim">${Math.max(1, Math.round(f.size / 1024))} KB${/-(manual|prerestore)/.test(f.name) ? " · " + (f.name.includes("prerestore") ? "before restore" : "manual") : ""}${esc(f.signed ? "" : " · not signed")}</div></td>
        <td style="text-align:right">${f.old_place ? '<span class="small dim" title="Made before the backup folder changed: it stays in data/backups">data folder · </span>' : ""}<button class="btn-s" data-dl="${esc(f.name)}">Download</button> <button class="btn-s" data-restore="${esc(f.name)}">Restore</button></td></tr>`).join("")}</tbody></table>` : ""}</div>
    <div class="panel"><h3>Full backup (portable)</h3><p class="note">One encrypted file with everything: reviews, users, settings, stored keys, viewing history, corrections by hand, photos, ratings files and your own artwork. Use it to move Reviewarr to another server or to recover after a disk failure. It is locked with your <b>master key</b>, which is not inside: the file alone is useless to anyone else. Keep the master key in your password manager.</p><p class="note"><b>It is a download:</b> your browser saves the file in its downloads folder, on the computer you are using now. Nothing is kept on the server: move it somewhere safe.</p>
      ${srow("Download", "Your browser saves it; nothing stays on the server.", '<button class="btn-p" id="fx-go">Download full backup</button>')}
      <h4>Restore a full backup</h4>
      ${srow("Backup file", "A .rvbk full backup.", '<input type="file" id="fi-file" accept=".rvbk">')}
      ${srow("Master key", "Only if the backup comes from another installation.", '<input type="password" id="fi-key" placeholder="Master key" autocomplete="off">')}
      ${srow("Passphrase", "Only for backups made with version 0.2.0.", '<input type="password" id="fi-pass" placeholder="Passphrase" autocomplete="off">')}
      ${srow("Restore", "The current state is saved as a backup first, so a restore can be undone.", '<button id="fi-go">Restore</button>')}<div class="msg" id="fi-msg"></div></div></div>`;
  back();
  $("b-on").onchange = () => { $("b-keep").value = cfg.keep || 14; $("b-save").click(); };   // 0.8.17: the switch saves at once (only itself)
  $("b-save").onclick = async () => { const body = { enabled: $("b-on").checked, keep: Number($("b-keep").value) || null };
    let r = await api("/api/backups/config", body);
    if (!r.ok && r.reauth) { const a = await confirmAuth("Deleting " + plural(r.removes || 0, "older backup")); if (a) r = await api("/api/backups/config", Object.assign(body, a)); else { setBackups(); return; } }
    toast(r.ok ? "Saved" : r.msg || "Could not save", !r.ok); setBackups(); };
  $("b-run").onclick = async () => { $("b-run").disabled = true; const r = await api("/api/backups/run", {}); toast(r.ok ? "Backup saved" : "Backup failed: " + (r.msg || "see the log"), !r.ok); setBackups(); };
  sbox().onclick = async e => {
    const dl = e.target.closest("[data-dl]");
    if (dl) { const a = await confirmAuth("Downloading a backup"); if (a) await download("/api/backups/download", Object.assign({ name: dl.dataset.dl }, a), dl.dataset.dl); return; }
    const r0 = e.target.closest("[data-restore]"); if (!r0) return;
    const name = r0.dataset.restore;
    const c = await api("/api/backups/check", { name });   // what it holds and whether it is signed, before the password
    if (!c.ok) { toast(c.msg || "The backup cannot be read", true); return; }
    if (!await restorePreview("Restore this backup?", c.summary, { unsigned: c.signed ? "" : c.msg,
      what: "Reviews and users go back to that moment" + ((c.summary || {}).settings ? ", and so do the settings the full backup had changed" : "") + ". The current state is saved first." })) return;
    const a = await confirmAuth("Restoring a backup"); if (!a) return;
    // an unsigned backup is restored only if it is still the file shown in the window (its fingerprint)
    const body = Object.assign({ name }, a, c.signed ? {} : { unsigned_ok: true, fingerprint: (c.summary || {}).fingerprint || "" });
    const r = await api("/api/backups/restore", body);
    if (!r.ok) { toast(r.unsigned ? "The backup changed after you checked it. Nothing was restored: try again." : r.msg || "Restore failed", true); setBackups(); return; }
    toast("Backup restored" + ((r.left || []).length ? ". To set again by hand: " + r.left.join(", ") : "")); await afterRestore();
  };
  $("fx-go").onclick = fullBackup;
  $("fi-go").onclick = async () => {
    const f = $("fi-file").files[0]; if (!f) { $("fi-msg").textContent = "Choose a file"; return; }
    // 0.8.13: first the file is only opened, to show what it holds; the password comes after
    const pv = new FormData(); pv.append("file", f); pv.append("master_key", $("fi-key").value); pv.append("passphrase", $("fi-pass").value); pv.append("preview", "1");
    $("fi-msg").textContent = "Opening the backup…";
    const p = await api("/api/backups/import", pv);
    $("fi-msg").textContent = p.ok ? "" : p.msg || "The backup cannot be read";
    if (!p.ok) return;
    if (!await restorePreview("Restore this full backup?", p.preview,
      { what: "Reviews, users and settings are replaced by the ones below. The current state is saved first." })) return;
    const a = await confirmAuth("Restoring a full backup"); if (!a) return;
    const fd = new FormData(); fd.append("file", f); fd.append("master_key", $("fi-key").value); fd.append("passphrase", $("fi-pass").value);
    fd.append("password", a.password || ""); fd.append("code", a.code || "");
    const r = await api("/api/backups/import", fd);
    if (!r.ok) { $("fi-msg").textContent = r.msg || "Restore failed"; setBackups(); return; }
    toast("Full backup restored" + ((r.left || []).length ? ". To set again by hand: " + r.left.join(", ") : "")); await afterRestore();
  };
}
async function fullBackup() {
  const a = await confirmAuth("Downloading a full backup"); if (!a) return false;
  const ok = await download("/api/backups/export", a, "reviewarr-full.rvbk");
  if (ok) toast("Full backup downloaded: your browser saved it in its downloads folder");
  if (location.hash.startsWith("#/settings/backups")) setBackups();   // the tick (or the reason) at the top
  return ok;
}
async function afterRestore() {
  ASSIST = null; await refreshAuth();
  if (!ME.user) { showLogin(); return; }
  setBackups(); poll();
}
