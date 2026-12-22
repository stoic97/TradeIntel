// Home's Account progress: the candles' O/H/L/C as a readout, on hover or a first tap.
// Without a script each candle's <title> says the same, and a tap opens its day.
(function () {
  "use strict";
  document.querySelectorAll("[data-hs-candles]").forEach(function (wrap) {
    var box = wrap.querySelector(".hs-readout");
    var svg = wrap.querySelector("svg");
    if (!box || !svg) return;
    var shown = null;
    var candles = wrap.querySelectorAll(".hy-candle");
    candles.forEach(function (a) {
      var t = a.querySelector("title");
      if (t) { a.setAttribute("aria-label", t.textContent); t.remove(); }
    });
    function el(tag, cls, text) {
      var e = document.createElement(tag);
      if (cls) e.className = cls;
      if (text) e.textContent = text;
      return e;
    }
    function show(a) {
      var parts = (a.getAttribute("data-ohlc") || "").split("|");
      box.textContent = "";
      box.appendChild(el("b", "", parts[0]));
      var grid = el("div", "hs-readout__ohlc");
      for (var i = 1; i <= 4; i++) grid.appendChild(el("span", "", parts[i] || ""));
      box.appendChild(grid);
      box.appendChild(el("div", "hs-readout__foot", parts[5] || ""));
      box.hidden = false;
      var w = wrap.getBoundingClientRect();
      var r = a.querySelector(".hy-body").getBoundingClientRect();
      var x = r.left - w.left + r.width / 2;
      var tw = box.offsetWidth;
      var left = Math.max(0, Math.min(w.width - tw, x - tw / 2));
      var top = r.top - w.top - box.offsetHeight - 10;
      if (top < 0) top = r.bottom - w.top + 10;
      box.style.left = left + "px";
      box.style.top = top + "px";
      if (shown) shown.classList.remove("is-read");
      a.classList.add("is-read");
      shown = a;
    }
    function hide() {
      box.hidden = true;
      if (shown) shown.classList.remove("is-read");
      shown = null;
    }
    candles.forEach(function (a) {
      a.addEventListener("pointerenter", function (e) { if (e.pointerType === "mouse") show(a); });
      a.addEventListener("focus", function () { show(a); });
      a.addEventListener("blur", hide);
      // On a touch screen the first tap shows the candle; a second tap on it opens its day.
      a.addEventListener("click", function (e) {
        if (shown !== a && window.matchMedia("(hover: none)").matches) { e.preventDefault(); show(a); }
      });
    });
    svg.addEventListener("pointerleave", function (e) { if (e.pointerType === "mouse") hide(); });
  });
})();

// First paint, once a session: the KPI figures count up from 0 (~600ms) and the candles draw in
// (~800ms, CSS). Never under prefers-reduced-motion; with no script the final figures stand.
(function () {
  "use strict";
  var card = document.querySelector("[data-hs-ap]");
  if (!card) return;
  try {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    if (sessionStorage.getItem("hs-first-paint")) return;
    sessionStorage.setItem("hs-first-paint", "1");
  } catch (e) { return; }
  card.classList.add("hs-anim");
  function indian(n) {
    var s = String(n), last = s.slice(-3), rest = s.slice(0, -3);
    return rest ? rest.replace(/\B(?=(\d{2})+(?!\d))/g, ",") + "," + last : last;
  }
  card.querySelectorAll(".hs-kpi__fig").forEach(function (el) {
    var node = el.querySelector("a") || el;
    var text = node.textContent;
    var m = text.match(/[\d,]+(\.\d+)?/);
    if (!m) return;
    var target = parseFloat(m[0].replace(/,/g, ""));
    var dec = m[1] ? m[1].length - 1 : 0;
    var t0 = null;
    function frame(t) {
      if (t0 === null) t0 = t;
      var k = Math.min(1, (t - t0) / 600), e = 1 - Math.pow(1 - k, 3);
      var v = target * e;
      var shown = dec ? v.toFixed(dec) : indian(Math.round(v));
      node.textContent = k < 1 ? text.replace(m[0], shown) : text;
      if (k < 1) requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  });
})();
