/* ======================================================================
   DATES AND TIMES (0.8.2): how each user wants them written (Settings › Account › Preferences › Dates and times),
   on every page, in the bell, logs and settings. The app writes dates and times with the browser's
   toLocaleDateString / toLocaleTimeString / toLocaleString everywhere, so those three follow the user's choice here:
   the hour style (24-hour or 12-hour) and the date style. "auto" = the browser's own way, as before.
   Loads first (before every other script). FORMATS is set by loadPrefs (app.js).
   ====================================================================== */
let FORMATS = { time: "auto", date: "auto" };
(() => {
  const D = Date.prototype, ds = D.toLocaleDateString, ts = D.toLocaleTimeString, ls = D.toLocaleString;
  // the language whose way of writing dates matches each style (for months and weekdays in words)
  const LOC = { dmy: "en-GB", mdy: "en-US", dmy_num: "en-GB", mdy_num: "en-US", iso: "en-CA" };
  const loc = l => LOC[FORMATS.date] || l;
  const tloc = l => (FORMATS.time === "12" ? "en-US" : FORMATS.time === "24" ? "en-GB" : loc(l));   // "11:10 PM" / "23:10"
  const withHour = o => {
    const out = Object.assign({}, o);
    if (FORMATS.time !== "auto" && out.hour12 === undefined && !out.hourCycle && (out.hour || out.timeStyle)) out.hourCycle = FORMATS.time === "24" ? "h23" : "h12";
    return out;
  };
  const whole = o => !o || (o.year && o.month && o.day && !o.weekday && !o.hour && !o.dateStyle);   // a complete date without a weekday
  const pad = n => String(n).padStart(2, "0");
  function numeric(d) {
    if (isNaN(d)) return null;
    const y = d.getFullYear(), m = pad(d.getMonth() + 1), day = pad(d.getDate());
    if (FORMATS.date === "iso") return `${y}-${m}-${day}`;
    if (FORMATS.date === "dmy_num") return `${day}/${m}/${y}`;
    if (FORMATS.date === "mdy_num") return `${m}/${day}/${y}`;
    return null;
  }
  D.toLocaleDateString = function (l, o) {
    if (FORMATS.date !== "auto" && whole(o)) { const n = numeric(this); if (n) return n; }
    return ds.call(this, loc(l), o);
  };
  D.toLocaleTimeString = function (l, o) {
    if (FORMATS.time === "auto" && FORMATS.date === "auto") return ts.call(this, l, o);
    return ts.call(this, tloc(l), withHour(o || { hour: "numeric", minute: "2-digit", second: "2-digit" }));
  };
  D.toLocaleString = function (l, o) {
    if (FORMATS.time === "auto" && FORMATS.date === "auto") return ls.call(this, l, o);
    if (!o) return this.toLocaleDateString(l, { year: "numeric", month: "numeric", day: "numeric" }) + ", " + this.toLocaleTimeString(l, { hour: "numeric", minute: "2-digit", second: "2-digit" });
    return ls.call(this, loc(l), withHour(o));
  };
})();
