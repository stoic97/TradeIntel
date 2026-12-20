/* A form whose button waits until every box is filled (data-ready-form). Without this script
   the button is live and the server checks what he sent, as it always does. With it, the
   button is disabled while any required box is empty or any required tick is missing, and the
   hint under it (data-ready-hint) swaps from what is missing to what happens next. */
(function () {
  if (window.scopeFormReady) return;
  window.scopeFormReady = true;
  function filled(input) {
    if (input.type === "checkbox") return input.checked;
    return input.value.trim() !== "";
  }
  function check(form) {
    var ready = Array.prototype.every.call(form.querySelectorAll("[required]"), filled);
    var button = form.querySelector("button[type=submit]");
    if (button) button.disabled = !ready;
    var hint = form.querySelector("[data-ready-hint]");
    if (hint) hint.textContent = hint.getAttribute(ready ? "data-ready" : "data-empty");
  }
  function start() {
    document.querySelectorAll("[data-ready-form]").forEach(function (form) {
      check(form);
      form.addEventListener("input", function () { check(form); });
      form.addEventListener("change", function () { check(form); });
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
