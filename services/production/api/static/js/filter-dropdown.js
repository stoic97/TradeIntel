// Scope home: the report filter, the charges and the broker's Manage open as dropdowns (details elements, so they open
// and close with no script). With a script each also closes on Escape or a click outside it, the
// way a dropdown does.
(function () {
  "use strict";
  var menus = document.querySelectorAll(".report-filter__phone, .home-charges, .account-chip__manage");
  if (!menus.length) return;
  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") return;
    menus.forEach(function (menu) {
      if (!menu.hasAttribute("open")) return;
      menu.removeAttribute("open");
      menu.querySelector("summary").focus();
    });
  });
  document.addEventListener("click", function (event) {
    menus.forEach(function (menu) {
      if (!menu.contains(event.target)) menu.removeAttribute("open");
    });
  });
})();
