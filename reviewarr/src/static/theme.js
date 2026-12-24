/* ======================================================================
   THEMES (0.8.12): mode (System / Dark / Light), a theme for each mode, the accent (a named one or a
   colour of your own) and two light-mode comforts (Reduce glare, Reduce white point).
   Loaded in <head>, before the page is drawn, so the right colours show from the first frame (the sign-in page too).
   The token sets of each theme are in app.css (:root[data-theme=...]); here only the attributes and the accent maths.
   The last look is kept in this browser (localStorage) only to draw the first frame; the account keeps the real one.
   ====================================================================== */
const ACCENTS = {
  amber: "#f2b33d", crimson: "#f0546b", violet: "#9b7bff", ocean: "#3fa9f5", emerald: "#34c98a", rose: "#f472b6", teal: "#2dd4bf"
};
/* the colour each accent blends into (--acc3), a neighbour of it: the second lap of the rings in Stats */
const ACCENT_NEXT = {
  amber: "#ff6f3c", crimson: "#ffa15c", violet: "#f27be0", ocean: "#4fe3cf", emerald: "#bfe64c", rose: "#a78bfa", teal: "#4f9dff"
};
const LOOK_THEMES = { dark: ["midnight", "black", "slate", "ember", "forest", "plum"], light: ["paper", "linen", "harbor", "sage"] };
const LOOK_DEFAULT = { mode: "system", dark: "midnight", light: "paper", glare: false, white: false };
const LOOK_SYS = window.matchMedia("(prefers-color-scheme: light)");
let LOOK = Object.assign({}, LOOK_DEFAULT), ACCENT = "amber";

/* colour maths (WCAG): luminance, contrast, mixing */
const hexOk = c => typeof c === "string" && /^#[0-9a-f]{6}$/i.test(c);
const cRgb = c => { const n = parseInt(c.slice(1), 16); return [n >> 16, n >> 8 & 255, n & 255]; };
const cHex = a => "#" + a.map(v => Math.round(Math.max(0, Math.min(255, v))).toString(16).padStart(2, "0")).join("");
const cLum = c => cRgb(c).map(v => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }).reduce((s, v, i) => s + v * [.2126, .7152, .0722][i], 0);
const cCon = (a, b) => { const x = cLum(a), y = cLum(b); return (Math.max(x, y) + .05) / (Math.min(x, y) + .05); };
const cMix = (a, b, t) => { const x = cRgb(a), y = cRgb(b); return cHex(x.map((v, i) => v + (y[i] - v) * t)); };
const cHue = c => { const [r, g, b] = cRgb(c), x = Math.max(r, g, b), d = x - Math.min(r, g, b); return !d ? 0 : (x === r ? (g - b) / d + 6 : x === g ? (b - r) / d + 2 : (r - g) / d + 4) * 60 % 360; };
/* the neighbour of an accent; a colour of your own takes the one of the named accent nearest to it, a grey a lighter or darker grey */
function accentNext(acc) {
  const rgb = cRgb(acc);
  if (Math.max(...rgb) - Math.min(...rgb) < 24) return cMix(acc, cLum(acc) > .4 ? "#000000" : "#ffffff", .45);
  const far = n => { const d = Math.abs(cHue(ACCENTS[n]) - cHue(acc)); return Math.min(d, 360 - d); };
  return ACCENT_NEXT[Object.keys(ACCENTS).sort((a, b) => far(a) - far(b))[0]];
}
/* the accent as text on a surface: itself when it reads well, else darkened (light surface) or lightened (dark) */
function inkOn(c, surf, min) {
  const toward = cLum(surf) > .4 ? "#000000" : "#ffffff";
  let x = c;
  for (let t = .05; cCon(x, surf) < min && t <= 1; t += .05) x = cMix(c, toward, t);
  return x;
}
/* a token read back as #rrggbb ("" when it is not one) */
function tokenHex(name) {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim().toLowerCase();
  if (hexOk(v)) return v;
  return /^#[0-9a-f]{3}$/.test(v) ? "#" + [...v.slice(1)].map(x => x + x).join("") : "";
}
const lookMode = () => LOOK.mode === "system" ? (LOOK_SYS.matches ? "light" : "dark") : LOOK.mode;
const WHITE_TOKENS = ["--panel", "--panel2", "--field", "--side", "--text", "--pop"];

function applyLook() {
  const root = document.documentElement, st = root.style, mode = lookMode();
  const theme = LOOK_THEMES[mode].includes(LOOK[mode]) ? LOOK[mode] : LOOK_THEMES[mode][0];
  root.dataset.mode = mode; root.dataset.theme = theme;
  root.classList.toggle("glare", mode === "light" && !!LOOK.glare);
  /* Reduce white point: in light mode the white surfaces move toward the page colour and the text softens a little */
  WHITE_TOKENS.forEach(t => st.removeProperty(t));
  if (mode === "light" && LOOK.white) {
    const bg = tokenHex("--bg"), mute = tokenHex("--mute");
    WHITE_TOKENS.forEach(t => {
      const v = tokenHex(t); if (!v || !bg) return;
      if (t === "--text") { if (mute) st.setProperty(t, cMix(v, mute, .15)); return; }
      if (cLum(v) > .6) st.setProperty(t, cMix(v, bg, t === "--panel2" ? .35 : .45));
    });
  }
  const acc = hexOk(ACCENT) ? ACCENT.toLowerCase() : (ACCENTS[ACCENT] || ACCENTS.amber);
  const panel = tokenHex("--panel") || (mode === "light" ? "#ffffff" : "#1a1e28"), light = mode === "light";
  st.setProperty("--acc", acc);
  st.setProperty("--acc2", light ? cMix(acc, "#000000", .14) : cMix(acc, "#ffffff", .3));
  st.setProperty("--acc3", light ? cMix(accentNext(acc), "#000000", .14) : accentNext(acc));
  st.setProperty("--accbg", acc + (light ? "26" : "1f"));
  st.setProperty("--onacc", cCon(acc, "#ffffff") >= cCon(acc, "#14161c") ? "#ffffff" : "#14161c");
  /* links sit on the page, on panels and on accent-tinted chips: the ink is measured on the hardest of them */
  const bg = tokenHex("--bg") || panel, tint = cMix(bg, acc, light ? .15 : .12);
  const surf = [bg, panel, tint].sort((a, b) => light ? cLum(a) - cLum(b) : cLum(b) - cLum(a))[0];
  st.setProperty("--ink", inkOn(acc, surf, 4.8));
  const side = tokenHex("--side");   // the side menu (dark in Harbor) gets its own readable accent, on its tinted "on" row too
  if (side) { const dk = cLum(side) < .2, sideTint = cMix(side, acc, dk ? .22 : .15); st.setProperty("--side-ink", inkOn(acc, sideTint, 4.8)); }
  else st.setProperty("--side-ink", acc);
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", tokenHex("--bg") || "#0f1115");
}
/* called with what the account keeps (loadPrefs, Settings › Profile & look: useLook); anything unknown falls back to the defaults */
function useLook(look, accent) {
  const l = Object.assign({}, LOOK_DEFAULT);
  if (look && typeof look === "object") {
    if (["system", "dark", "light"].includes(look.mode)) l.mode = look.mode;
    if (LOOK_THEMES.dark.includes(look.dark)) l.dark = look.dark;
    if (LOOK_THEMES.light.includes(look.light)) l.light = look.light;
    l.glare = look.glare === true; l.white = look.white === true;
  }
  LOOK = l;
  if (accent !== undefined) ACCENT = hexOk(accent) || ACCENTS[accent] ? accent : "amber";
  applyLook();
  try { localStorage.setItem("rv.look", JSON.stringify({ look: LOOK, accent: ACCENT })); } catch (e) { /* private window */ }
}
/* first frame: the look kept in this browser, else the defaults (System, Midnight / Paper) */
(function () {
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem("rv.look") || "null"); } catch (e) { saved = null; }
  if (saved && typeof saved === "object") {
    LOOK = Object.assign({}, LOOK_DEFAULT);
    if (saved.look && typeof saved.look === "object") {
      if (["system", "dark", "light"].includes(saved.look.mode)) LOOK.mode = saved.look.mode;
      if (LOOK_THEMES.dark.includes(saved.look.dark)) LOOK.dark = saved.look.dark;
      if (LOOK_THEMES.light.includes(saved.look.light)) LOOK.light = saved.look.light;
      LOOK.glare = saved.look.glare === true; LOOK.white = saved.look.white === true;
    }
    if (hexOk(saved.accent) || ACCENTS[saved.accent]) ACCENT = saved.accent;
  }
  applyLook();
  LOOK_SYS.addEventListener("change", () => { if (LOOK.mode === "system") applyLook(); });
})();
