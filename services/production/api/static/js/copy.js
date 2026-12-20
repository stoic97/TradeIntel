/* Copy buttons (templates/_copy.html). Without this script the buttons stay hidden and the
   value beside each is plain text he can select. With it, each button shows; a tap copies
   its value and says "Copied" for two seconds. Where the browser refuses the clipboard, the
   value is selected instead, so a long-press or Ctrl+C copies it. */
(function () {
  if (window.scopeCopy) return;
  window.scopeCopy = true;
  function show() {
    document.querySelectorAll("[data-copy]").forEach(function (b) { b.hidden = false; });
  }
  function selectBeside(b) {
    var value = b.parentNode && b.parentNode.querySelector(".copy-row__value");
    if (!value || !window.getSelection) return;
    var range = document.createRange();
    range.selectNodeContents(value);
    var sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
  }
  function copied(b) {
    var was = b.textContent;
    b.textContent = b.getAttribute("data-copied") || was;
    window.setTimeout(function () { b.textContent = was; }, 2000);
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-copy]");
    if (!b) return;
    var text = b.getAttribute("data-copy");
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { copied(b); }, function () { selectBeside(b); });
    } else {
      selectBeside(b);
    }
  });
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", show);
  else show();
})();
