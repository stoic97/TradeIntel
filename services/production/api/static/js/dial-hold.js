// Scope home's dial on a touch screen: press and hold a wedge, or the centre, and the line
// under the dial says what it opens, in the words a laptop shows on hover (each link's own
// <title>, drawn by the server). A plain tap still opens the screen in one tap. Without a
// script the titles stay as they are and the list under the dial says each group in words.
(function () {
  "use strict";
  var HOLD_MS = 450;
  document.querySelectorAll("[data-dial-hold]").forEach(function (stage) {
    var line = stage.querySelector(".dial-hold");
    if (!line) return;
    var links = stage.querySelectorAll(".scope__slice, .scope__centre-link");
    var timer = null;
    var held = null;
    function words(a) {
      var t = a.querySelector("title");
      return t ? t.textContent : "";
    }
    function show(a) {
      var said = words(a);
      if (!said) return;
      line.textContent = said;
      line.hidden = false;
      held = a;
    }
    function hide() {
      line.hidden = true;
      line.textContent = "";
    }
    function stop() {
      if (timer) { clearTimeout(timer); timer = null; }
    }
    links.forEach(function (a) {
      a.addEventListener("pointerdown", function (e) {
        if (e.pointerType === "mouse") return; // a mouse has the hover title
        stop();
        held = null;
        timer = setTimeout(function () { timer = null; show(a); }, HOLD_MS);
      });
      a.addEventListener("pointerup", stop);
      a.addEventListener("pointercancel", stop);
      a.addEventListener("pointerleave", stop);
      // A phone's own long-press menu would cover the words: the hold says them instead.
      a.addEventListener("contextmenu", function (e) {
        if (held === a || timer) { e.preventDefault(); stop(); show(a); }
      });
      // A hold is a read, not a tap: it opens nothing. A plain tap goes through untouched.
      a.addEventListener("click", function (e) {
        if (held === a) { e.preventDefault(); held = null; }
      });
    });
    document.addEventListener("pointerdown", function (e) {
      if (!line.hidden && !stage.contains(e.target)) hide();
    });
  });
})();
