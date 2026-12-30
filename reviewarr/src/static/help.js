/* ======================================================================
   HELP (the in-app guide: search, sticky index, quick start, folded details)
   Loaded before app.js; uses its globals (page, VERSION, esc) only when called.
   ====================================================================== */
"use strict";
let HELP = null;

async function viewHelp(anchor) {
  const still = pageStill();
  if (!HELP) {
    const r = await fetch("/static/help.html?v=" + VERSION, { credentials: "same-origin" });
    HELP = r.ok ? await r.text() : "<p>The guide could not be loaded.</p>";
  }
  if (!still()) return pageGone();
  page.innerHTML = `<div class="helpw"><nav class="hidx" aria-label="Guide sections"></nav><div class="help">${HELP}</div></div>`;
  const root = page.querySelector(".help"), idx = page.querySelector(".hidx");
  helpBackLink(page.querySelector(".hsearch"));
  const secs = [...root.querySelectorAll("section.hsec")];
  // the index, grouped like the sections
  let last = "";
  idx.innerHTML = secs.map(s => {
    const h = s.querySelector("h2"), g = s.dataset.g || "";
    const head = g !== last ? `<div class="g">${esc(g)}</div>` : "";
    last = g;
    return `${head}<a href="#${esc(h.id)}" data-sec="${esc(h.id)}">${esc(h.textContent)}</a>`;
  }).join("");

  const jump = (t, smooth) => {
    if (!t) return;
    const d = t.closest("details"); if (d) d.open = true;   // an anchor inside folded details opens them first
    const sd = t.querySelector && t.querySelector(":scope > details"); if (sd) sd.open = true;
    // 0.6.8: the target lands just under the sticky search bar (its place and height change with the width), never under it
    const bar = page.querySelector(".hsearch");
    const off = bar ? (parseFloat(getComputedStyle(bar).top) || 0) + bar.offsetHeight + 14 : 90;
    window.scrollTo({ top: Math.max(0, t.getBoundingClientRect().top + window.scrollY - off), behavior: smooth ? "smooth" : "auto" });
    t.classList.add("flash"); setTimeout(() => t.classList.remove("flash"), 2200);
  };
  page.querySelectorAll(".helpw a[href^='#help-']").forEach(a => a.onclick = e => {
    e.preventDefault();
    const t = document.getElementById(a.getAttribute("href").slice(1));
    jump(t && t.tagName === "H2" ? t.closest("section") || t : t, true);
  });

  // the section on screen is lit in the index
  const links = Object.fromEntries([...idx.querySelectorAll("a")].map(a => [a.dataset.sec, a]));
  const io = new IntersectionObserver(es => es.forEach(en => {
    if (!en.isIntersecting) return;
    const id = en.target.querySelector("h2").id;
    Object.values(links).forEach(a => a.classList.toggle("on", a.dataset.sec === id));
  }), { rootMargin: "-90px 0px -65% 0px" });
  secs.forEach(s => io.observe(s));

  // search: hides what does not match, opens and marks what does
  const q = root.querySelector("#help-q"), qn = root.querySelector("#help-qn"), none = root.querySelector("#help-none");
  const quick = root.querySelector(".hquick");
  const unmark = () => root.querySelectorAll("mark.hq").forEach(m => m.replaceWith(document.createTextNode(m.textContent)));
  const markIn = (el, word) => {
    const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), hits = [];
    while (w.nextNode()) if (w.currentNode.nodeValue.toLowerCase().includes(word)) hits.push(w.currentNode);
    hits.forEach(n => {
      const v = n.nodeValue, low = v.toLowerCase(), frag = document.createDocumentFragment();
      let i = 0, j;
      while ((j = low.indexOf(word, i)) >= 0) {
        frag.append(v.slice(i, j));
        const m = document.createElement("mark"); m.className = "hq"; m.textContent = v.slice(j, j + word.length); frag.append(m);
        i = j + word.length;
      }
      frag.append(v.slice(i)); n.replaceWith(frag);
    });
  };
  let timer = 0;
  const run = () => {
    unmark(); root.normalize();
    const word = q.value.trim().toLowerCase();
    if (word.length < 2) {
      secs.forEach(s => { s.hidden = false; const d = s.querySelector("details.more"); if (d) d.open = d.hasAttribute("data-open0"); });
      Object.values(links).forEach(a => a.classList.remove("off"));
      quick.hidden = false; none.hidden = true; qn.textContent = "";
      return;
    }
    let n = 0;
    secs.forEach(s => {
      const hit = s.textContent.toLowerCase().includes(word);
      s.hidden = !hit; links[s.querySelector("h2").id].classList.toggle("off", !hit);
      if (hit) { n++; const d = s.querySelector("details.more"); if (d) d.open = true; markIn(s, word); }
    });
    quick.hidden = true; none.hidden = n > 0;
    qn.textContent = n ? n + (n === 1 ? " section" : " sections") : "";
  };
  secs.forEach(s => { const d = s.querySelector("details.more"); if (d && d.open) d.setAttribute("data-open0", ""); });
  q.oninput = () => { clearTimeout(timer); timer = setTimeout(run, 120); };
  q.onkeydown = e => {
    if (e.key === "Escape") { q.value = ""; run(); q.blur(); }
    else if (e.key === "Enter") { const first = root.querySelector("mark.hq"); if (first) jump(first.closest("li,p,h3,section"), true); }
  };
  const slash = e => {
    if (!document.body.contains(q)) { document.removeEventListener("keydown", slash); return; }
    if (e.key === "/" && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName)) { e.preventDefault(); q.focus(); }
  };
  document.addEventListener("keydown", slash);

  if (anchor) requestAnimationFrame(() => {
    const t = document.getElementById("help-" + anchor);
    jump(t && t.tagName === "H2" ? t.closest("section") || t : t, false);
  });
}

/* 0.8.12: opened from another page (a Settings tab, a title...), a plain "← Back to ..." link sits right beside the
   guide's own search field; it goes back to that page where it was scrolled (route() restores the scroll of a page you come back to) */
let helpFrom = null;
function helpBack(v, from) {   // called by route() before the page changes: remembers where the guide was opened from
  if (v !== "help") { helpFrom = null; return; }
  if (from && !/^help(\/|$)/.test(from)) helpFrom = from;
}
function helpBackLink(bar) {
  if (!bar || !helpFrom) return;
  const [p, sub] = helpFrom.split("/");
  const tab = p === "settings" && typeof SET_TABS !== "undefined" ? SET_TABS.find(t => t.k === (SET_ALIAS[sub] || sub)) : null;
  const name = p === "settings" ? "Settings" + (tab ? " › " + tab.t : "") : p === "title" || p === "ref" ? "the title" : p.charAt(0).toUpperCase() + p.slice(1);
  const a = document.createElement("a");
  a.className = "score hback"; a.textContent = "← Go back to " + name;
  a.href = "#/" + helpFrom.split("/").map(encodeURIComponent).join("/");
  const q = bar.querySelector("input"); if (q) q.after(a); else bar.appendChild(a);   // right beside the guide's search field
}
