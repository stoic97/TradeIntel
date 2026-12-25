// Scope home: the report filter opens as a dropdown (a details element, so it opens and closes
// with no script). With a script it also closes on Escape, on a click outside it, and when a
// choice is followed, the way a dropdown does.
(function () {
  "use strict";
  var menu = document.querySelector(".report-filter__phone");
  if (!menu) return;
  function close() {
    if (menu.hasAttribute("open")) menu.removeAttribute("open");
  }
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && menu.hasAttribute("open")) {
      close();
      menu.querySelector("summary").focus();
    }
  });
  document.addEventListener("click", function (event) {
    if (!menu.contains(event.target)) close();
  });
})();
