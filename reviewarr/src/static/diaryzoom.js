/* THE DIARY: closer to the page (0.9.5). Two fingers on the book enlarge it, up to four times, inside its own frame: the
   menus stay where they are. While it is enlarged one finger moves it, a tap on a cover still opens the title, two quick
   taps or "Whole page" go back. Turning a page, Arrange and All pages always start from the whole page. */
"use strict";
(() => {
const MAX = 4;
let k = 1, x = 0, y = 0, b = null, pinch = null, pan = null, tap = 0;
const stage = () => b && b.closest(".dystage");
const span = t => Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY) || 1;
/* the middle of the two fingers inside the frame, in page pixels (app.js: ZF, rvRect) */
const middle = t => { const r = stage().rvRect(), z = ZF(); return [(t[0].clientX + t[1].clientX) / 2 / z - r.left, (t[0].clientY + t[1].clientY) / 2 / z - r.top]; };
/* the enlarged book never leaves an empty side; still narrower than the frame, it stays in the middle */
function put(soft) {
  const s = stage(); if (!s) return;
  const side = (at, room, own, off) => own * k > room ? Math.min(-off, Math.max(room - own * k - off, at)) : (room - own * k) / 2 - off;
  x = side(x, s.clientWidth, b.offsetWidth, b.offsetLeft); y = side(y, s.clientHeight, b.offsetHeight, b.offsetTop);
  b.style.transition = soft && !matchMedia("(prefers-reduced-motion:reduce)").matches ? "transform .22s ease-out" : "";
  b.style.transform = k > 1 ? `translate(${x.toFixed(1)}px,${y.toFixed(1)}px) scale(${k.toFixed(3)})` : "";
  s.classList.toggle("dyzoom", k > 1);
  let whole = s.querySelector(".dywhole");
  if (k > 1 && !whole) {
    whole = document.createElement("button"); whole.type = "button"; whole.className = "dywhole"; whole.textContent = "Whole page";
    whole.onclick = () => DY.zoom.off(true); s.append(whole);
  } else if (k <= 1 && whole) whole.remove();
}
DY.zoom = {
  on: () => k > 1,
  busy: () => !!pinch,
  off(soft) { if (k === 1 && !pinch) return; k = 1; x = y = 0; pinch = pan = null; put(soft); },
  /* free: true when the book lets go of the page it was turning (diarybook.js) */
  wire(book, free) {
    b = book; k = 1; x = y = 0; pinch = pan = null;
    b.addEventListener("touchstart", e => {
      if (e.touches.length !== 2 || !free()) return;
      e.preventDefault();   // the page under it does not scroll
      const [mx, my] = middle(e.touches);
      pan = null; pinch = { d: span(e.touches), k, u: (mx - b.offsetLeft - x) / k, v: (my - b.offsetTop - y) / k };   // u, v: the point of the book between the fingers
    }, { passive: false });
    b.addEventListener("touchmove", e => {
      if (!pinch || e.touches.length !== 2) return;
      e.preventDefault();
      const [mx, my] = middle(e.touches);
      k = Math.max(1, Math.min(MAX, pinch.k * span(e.touches) / pinch.d));
      x = mx - b.offsetLeft - pinch.u * k; y = my - b.offsetTop - pinch.v * k;
      put();
    }, { passive: false });
    const end = e => { if (!pinch || e.touches.length > 1) return; pinch = null; if (k < 1.08) DY.zoom.off(true); };
    b.addEventListener("touchend", end); b.addEventListener("touchcancel", end);
  },
  /* one finger (or the mouse) on the enlarged book; up() says which title was tapped */
  down(e) {
    const it = e.target.closest(".d-it[data-key]");
    pan = { id: e.pointerId, cx: e.clientX, cy: e.clientY, x, y, key: it && it.dataset.key, on: false };
  },
  move(e) {
    if (!pan || e.pointerId !== pan.id) return;
    const dx = (e.clientX - pan.cx) / ZF(), dy = (e.clientY - pan.cy) / ZF();
    if (!pan.on) { if (Math.hypot(dx, dy) < 6) return; pan.on = true; try { b.setPointerCapture(pan.id); } catch (err) { /* the pointer is gone */ } }
    x = pan.x + dx; y = pan.y + dy; put();
  },
  up(e) {
    const p = pan; pan = null;
    if (!p || p.on || e.type !== "pointerup") return "";
    if (p.key) return p.key;
    const now = e.timeStamp;
    if (now - tap < 350) { tap = 0; DY.zoom.off(true); } else tap = now;
    return "";
  },
};
})();
