/* ======================================================================
   THE LOADING SENTENCE (moved out of app.js in 0.9.9): something fun while a page takes its time, for whom it is waiting
   when that is another service, and after 12 seconds a button to open it again.
   Uses app.js helpers at call time ($), so it loads before app.js.
   ====================================================================== */
const LOADING = ["Wait a moment, I'm reading your secrets…", "Preparing for the launch…", "Today is tough, man. Almost there…", "Rewinding the tape…",
  "Asking the projectionist nicely…", "Polishing the popcorn…", "Finding the remote under the couch…", "Counting every frame, by hand…",
  "Waking up the server hamster…", "Skipping the trailers for you…", "Bribing the usher for better seats…", "Buffering… just kidding. Mostly.",
  "Loading the director's cut…", "Arguing with the critics…", "Dimming the lights…", "Untangling the film reel…", "Looking for the subtitles…",
  "Your library is big. That's a compliment.", "Calibrating the opinions…", "One more minute, said every director ever."];
let loadT = null;
let loadSlow = null;   // 0.9.9: after 12 seconds a button to open the page again
let loadWhy = null;    // 0.9.9: after 3 seconds the pages that wait for other services say for whom
let loadNext = null;   // 0.8.10: a long wait shows a new sentence every few seconds, never the same twice in a row
/* the other services a page waits for; "" = none, the page is Reviewarr's own */
function waitsFor([p, sub]) {
  const who = p === "calendar" ? "Radarr and Sonarr" : p === "discover" && sub !== "requests" ? "TMDB, Radarr and Sonarr" : p === "theaters" ? "TMDB" : "";
  return who && "Waiting for " + who + ". Right after a start they can take a few seconds.";
}
function startLoading(ms = 350) {
  clearTimeout(loadT); clearInterval(loadNext); clearTimeout(loadSlow); clearTimeout(loadWhy);
  $("loadagain").hidden = $("loadwhy").hidden = true;
  loadWhy = setTimeout(() => { const w = waitsFor(location.hash.replace(/^#\/?/, "").split("/")); $("loadwhy").textContent = w; $("loadwhy").hidden = !w; }, 3000);
  loadSlow = setTimeout(() => { $("loadagain").hidden = false; }, 12000);
  const pick = () => { const b = $("loading").querySelector("b"); let t; do { t = LOADING[Math.floor(Math.random() * LOADING.length)]; } while (LOADING.length > 1 && t === b.textContent); b.textContent = t; };
  loadT = setTimeout(() => { pick(); $("loading").hidden = false; loadNext = setInterval(pick, 4500); }, ms);
}
function stopLoading() { clearTimeout(loadT); clearInterval(loadNext); clearTimeout(loadSlow); clearTimeout(loadWhy); $("loading").hidden = true; }
document.getElementById("loadagain").onclick = () => location.reload();
