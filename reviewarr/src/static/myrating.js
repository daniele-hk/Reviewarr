/* ======================================================================
   YOUR RATINGS, ONE SET OF COLOURS (0.8.15): wherever the app shows the user's
   own rating (posters, lists, Home, the editor, the review, a person, Spotlight), 1-3 red, 4-6 yellow, 7-8 light
   blue, 9-10 green. They never follow the accent colour of Settings › Profile & look. Audience ratings keep the
   colours of their own source. mrc(v) gives the class (app.css: .mr1 ... .mr4); loaded before app.js.
   ====================================================================== */
function mrc(v) {
  const n = Number(v);
  if (v == null || v === "" || !isFinite(n)) return "";
  return n < 4 ? "mr1" : n < 7 ? "mr2" : n < 9 ? "mr3" : "mr4";
}
