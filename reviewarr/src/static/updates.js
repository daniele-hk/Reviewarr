/* ======================================================================
   SETTINGS › SYSTEM › VERSION AND UPDATES (0.9.0, admins): the version that runs and its notes, what is newer on GitHub
   with the notes of each version, the daily check, and a few facts useful when asking for help. Nothing is installed
   from here. Uses app.js helpers at call time (api, esc, toast, safeHref, srow, prefSwitch, bytes), so it loads before app.js.
   ====================================================================== */
/* the notes are Markdown written for GitHub: only lists, small titles, **bold**, *italic* and `code`; every piece escaped, links as text */
function notesHTML(t) {
  const inline = s => String(s).replace(/\[([^\]]*)\]\([^)]*\)/g, "$1").split(/(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*)/).map(p => /^\*\*.+\*\*$/.test(p) ? `<b>${esc(p.slice(2, -2))}</b>` : /^`.+`$/.test(p) ? `<code>${esc(p.slice(1, -1))}</code>` : /^\*[^*]+\*$/.test(p) ? `<i>${esc(p.slice(1, -1))}</i>` : esc(p)).join("");
  let out = "", open = false;
  const end = () => { if (open) out += "</ul>"; open = false; };
  for (const l of String(t || "").split("\n")) {
    const li = l.match(/^\s*[-*] (.*)/), h = l.match(/^#+ (.*)/);
    if (li) { if (!open) out += "<ul>"; open = true; out += `<li>${inline(li[1])}</li>`; continue; }
    end();
    if (h) out += `<h5>${inline(h[1])}</h5>`; else if (l.trim()) out += `<p>${inline(l)}</p>`;
  }
  end();
  return out;
}
async function setUpdates(answer) {
  const box = $("updbox"); if (!box) return;
  const u = answer || await api("/api/system/updates");
  if (!box.isConnected) return;
  if (!u.ok) { box.innerHTML = `<h3>Version and updates</h3><p class="small muted">${esc(u.msg || "Could not be read")}</p>`; return; }
  const dev = u.channel === "develop", a = u.about || {}, many = (u.newer || []).length;
  const ver = "Reviewarr " + u.version + (dev ? " · develop" + (u.commit ? " " + u.commit : "") : u.channel === "stable" ? " · stable" : " · own build");
  const state = many ? ["new", dev ? plural(u.count, "change") + " available" : "Reviewarr " + u.newer[0].id + " is available"] : u.error ? (/not public/.test(u.error) ? ["", "Not available yet"] : ["bad", "Could not check"]) : u.at ? ["ok", "Up to date"] : ["", "Not checked yet"];
  const item = x => dev ? `<li><code>${esc(x.id)}</code> ${esc(x.name)} <small>${esc(fmtDate(x.at))}</small></li>`
    : `<details class="more updv" ${x === u.newer[0] ? "open" : ""}><summary>${esc(x.name)} <small>${esc(fmtDate(x.at))}</small></summary><div class="updn">${notesHTML(x.notes) || "<p>No notes.</p>"}<a class="score" href="${esc(safeHref(x.link))}" target="_blank" rel="noopener noreferrer">On GitHub ↗</a></div></details>`;
  box.innerHTML = `<h3>Version and updates</h3>
    ${srow(ver, u.error && !many ? esc(u.error) : "Last check: " + esc(u.at ? fmtWhen(u.at) : "never"), `<span class="updst ${esc(state[0])}">${esc(state[1])}</span><button type="button" id="upd-now">Check now</button>`)}
    ${many ? `<div class="updnew"><h4>What an update brings</h4>${dev ? `<ul>${u.newer.map(item).join("")}</ul>${u.count > many ? `<p class="small muted">and ${esc(u.count - many)} more</p>` : ""}<a class="score" href="${esc(safeHref(u.newer[0].link))}" target="_blank" rel="noopener noreferrer">All the changes on GitHub ↗</a>` : u.newer.map(item).join("")}
      <p class="small muted">To update: on Unraid, Docker › reviewarr › <b>Apply update</b>; elsewhere, pull the image again and recreate the container. Then reload the page with Ctrl+F5.</p></div>` : ""}
    ${srow("Check for updates", ["Once a day, on GitHub.", "Once a day Reviewarr asks its project page on GitHub whether a newer version is out, and tells the admins (Notifications › For admins › Updates). Nothing about you or your library is sent, and nothing is installed by itself."], prefSwitch("upd-auto", u.check))}
    ${u.notes ? `<details class="more updv"><summary>What's new in this version <small>${esc(u.when)}</small></summary><div class="updn">${notesHTML(u.notes)}<a class="score" href="${esc(safeHref(u.link))}" target="_blank" rel="noopener noreferrer">On GitHub ↗</a></div></details>` : ""}
    <div class="updfacts">${[["Running since", fmtWhen(new Date((a.started || 0) * 1000).toISOString())], ["Databases", a.databases ? bytes(a.databases) : "–"], ["Time zone", a.zone || "–"], ["Python", a.python], ["SQLite", a.sqlite], ["Processor", a.arch || "–"]].map(([k, v]) => `<div><small>${esc(k)}</small><b>${esc(v)}</b></div>`).join("")}</div>`;
  $("upd-now").onclick = async e => {
    e.target.disabled = true; e.target.textContent = "Checking…";
    const r = await api("/api/system/updates/check", {});
    toast(!r.ok ? r.msg || "Could not check" : (r.newer || []).length ? "An update is available" : "Reviewarr is up to date", !r.ok);
    setUpdates(r.ok ? r : null);
  };
  const sw = $("upd-auto"), flip = async () => {
    const on = !sw.classList.contains("on"), r = await api("/api/system/updates/auto", { on });
    if (r.ok) { sw.classList.toggle("on", on); sw.setAttribute("aria-checked", String(on)); }
    toast(r.ok ? (on ? "Checks for updates once a day" : "No more daily checks") : r.msg, !r.ok);
  };
  sw.onclick = flip; sw.onkeydown = e => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); flip(); } };
}
