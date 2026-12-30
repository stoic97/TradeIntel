// Scope home on a laptop: once the page has scrolled, the header bar gets shorter (72px to 56px),
// as plusev.in's does, so the dial card pinned under it has more room. Two thresholds, so the bar
// doesn't flicker when its own change of height moves the page. Without a script the bar keeps its
// full height and nothing else changes.
(function () {
  "use strict";
  var nav = document.querySelector(".bottom-nav");
  if (!nav) return;
  var SHORTEN_AT = 64;
  var RESTORE_AT = 24;
  function update() {
    var compact = nav.hasAttribute("data-compact");
    if (!compact && window.scrollY > SHORTEN_AT) nav.setAttribute("data-compact", "");
    else if (compact && window.scrollY < RESTORE_AT) nav.removeAttribute("data-compact");
  }
  window.addEventListener("scroll", update, { passive: true });
  update();
})();
