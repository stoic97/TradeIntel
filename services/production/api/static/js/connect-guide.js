/* The docked connect guide (templates/connect/_guide.html). Without this script the guide and
   its button stay hidden, and the card's form and the steps beside it work alone.

   With it, the card's guide button shows. A tap opens the broker's page in a new tab and docks
   the steps: one open at a time, "Step k of N" with a bar. The guide's boxes mirror the main
   form's, both ways; the form's own boxes are what is sent. Paste reads the clipboard and,
   where the browser refuses, says to paste by hand. A step ticks from what he did: the page
   opened, the redirect URL copied, its boxes filled; a step with no such sign ticks once a
   later one has, and the last once the form is complete. On the last step the right button
   presses the form's own, and waits until every box is filled. Coming back to this tab lights
   the button that connects. The open step is kept for the session. */
(function () {
  if (window.scopeConnectGuide) return;
  window.scopeConnectGuide = true;

  function start() {
    var dock = document.querySelector("[data-connect-guide]");
    var opener = document.querySelector("[data-guide-open]");
    var form = document.querySelector("form[data-ready-form]");
    if (!dock || !opener || !form) return;
    var steps = Array.prototype.slice.call(dock.querySelectorAll("[data-guide-step]"));
    var back = dock.querySelector("[data-guide-back]");
    var next = dock.querySelector("[data-guide-next]");
    var go = dock.querySelector("[data-guide-connect]");
    var blocked = dock.querySelector(".guide__blocked");
    var url = dock.getAttribute("data-url");
    var redirect = dock.getAttribute("data-redirect");
    var store = "scope.connectGuide." + (dock.getAttribute("data-store") || dock.getAttribute("data-broker"));
    var openLabel = opener.textContent;
    var did = { opened: false, redirect: false };
    var at = 0;
    try { at = parseInt(window.sessionStorage.getItem(store), 10) || 0; } catch (e) { at = 0; }
    at = Math.max(0, Math.min(steps.length - 1, at));

    function box(name) { return form.querySelector('[name="' + name + '"]'); }
    function asks(step) {
      var a = step.getAttribute("data-asks");
      return a ? a.split(" ") : [];
    }
    function filled(names) {
      return names.every(function (n) { var i = box(n); return i && i.value.trim() !== ""; });
    }
    function ready() {
      return Array.prototype.every.call(form.querySelectorAll("[required]"), function (i) {
        return i.type === "checkbox" ? i.checked : i.value.trim() !== "";
      });
    }
    function own(step) {
      var when = step.getAttribute("data-done-when");
      var names = asks(step);
      if (!when && !names.length) return null;
      return (!when || did[when]) && filled(names);
    }
    function paint() {
      var later = false;
      for (var i = steps.length - 1; i >= 0; i--) {
        var mine = own(steps[i]);
        var done = mine === null ? (i === steps.length - 1 ? ready() : later) : mine;
        if (done) later = true;
        steps[i].querySelector("[data-guide-tick]").hidden = !done;
        steps[i].classList.toggle("is-done", done);
        var open = i === at;
        steps[i].classList.toggle("is-current", open);
        steps[i].querySelector("[data-guide-step-body]").hidden = !open;
        steps[i].querySelector("[data-guide-step-head]").setAttribute("aria-expanded", String(open));
      }
      dock.querySelector("[data-guide-count]").textContent = dock.getAttribute("data-step-of")
        .replace("{k}", String(at + 1)).replace("{n}", String(steps.length));
      dock.querySelector("[data-guide-bar]").style.width = ((at + 1) / steps.length) * 100 + "%";
      var last = at === steps.length - 1;
      back.disabled = at === 0;
      next.hidden = last;
      go.hidden = !last;
      go.disabled = !ready();
      dock.querySelector("[data-guide-agreement]").hidden = !last;
      try { window.sessionStorage.setItem(store, String(at)); } catch (e) { /* kept for this page only */ }
    }
    function mirror(name, value, from) {
      dock.querySelectorAll('[data-mirror="' + name + '"]').forEach(function (g) {
        if (g !== from && g.value !== value) g.value = value;
      });
      var note = dock.querySelector('[data-paste-blocked="' + name + '"]');
      if (note && value.trim() !== "") note.hidden = true;
    }
    function toStep(i) {
      at = Math.max(0, Math.min(steps.length - 1, i));
      paint();
    }
    function openBroker() {
      var w = window.open("", "_blank");
      if (w) {
        w.opener = null;
        w.location.href = url;
        did.opened = true;
      }
      if (blocked) blocked.hidden = !!w;
    }
    function show() {
      dock.hidden = false;
      document.documentElement.classList.add("has-guide-dock");
      opener.textContent = opener.getAttribute("data-shown") || openLabel;
      opener.setAttribute("aria-expanded", "true");
      paint();
      dock.focus();
    }
    function hide() {
      dock.hidden = true;
      document.documentElement.classList.remove("has-guide-dock");
      opener.textContent = openLabel;
      opener.setAttribute("aria-expanded", "false");
      opener.focus();
    }
    function paste(button) {
      var name = button.getAttribute("data-paste");
      var input = document.getElementById("guide-field-" + name);
      var note = dock.querySelector('[data-paste-blocked="' + name + '"]');
      function refused() { note.hidden = false; input.focus(); }
      if (!navigator.clipboard || !navigator.clipboard.readText) { refused(); return; }
      navigator.clipboard.readText().then(function (text) {
        text = (text || "").trim();
        if (!text) return;
        note.hidden = true;
        input.value = text;
        input.dispatchEvent(new Event("input", { bubbles: true }));
      }, refused);
    }
    function light(button) {
      if (!button || button.hidden) return;
      button.classList.remove("is-calling");
      void button.offsetWidth;
      button.classList.add("is-calling");
      window.setTimeout(function () { button.classList.remove("is-calling"); }, 3 * 800);  /* the pulse runs three times */
    }

    opener.hidden = false;
    opener.addEventListener("click", function () {
      if (dock.hidden && !did.opened) openBroker();
      show();
    });
    dock.addEventListener("input", function (e) {
      var name = e.target.getAttribute && e.target.getAttribute("data-mirror");
      if (!name) return;
      var main = box(name);
      if (main && main.value !== e.target.value) {
        main.value = e.target.value;
        main.dispatchEvent(new Event("input", { bubbles: true }));
      }
      mirror(name, e.target.value, e.target);
      paint();
    });
    form.addEventListener("input", function (e) {
      if (e.target.name) mirror(e.target.name, e.target.value, null);
      paint();
    });
    dock.addEventListener("click", function (e) {
      var t = e.target.closest ? e.target : e.target.parentNode;
      var head = t.closest("[data-guide-step-head]");
      if (head) { toStep(steps.indexOf(head.closest("[data-guide-step]"))); return; }
      var p = t.closest("[data-paste]");
      if (p) { paste(p); return; }
      if (t.closest("[data-guide-back]")) { toStep(at - 1); return; }
      if (t.closest("[data-guide-next]")) { toStep(at + 1); return; }
      if (t.closest("[data-guide-close]")) { hide(); return; }
      if (t.closest("[data-guide-connect]") && ready()) {
        if (form.requestSubmit) form.requestSubmit(); else form.submit();
      }
    });
    dock.addEventListener("keydown", function (e) {
      if (e.key === "Escape") hide();
    });
    document.addEventListener("click", function (e) {
      var t = e.target.closest ? e.target : e.target.parentNode;
      var link = t.closest("a[href]");
      if (link && link.getAttribute("href") === url) { did.opened = true; paint(); return; }
      var copy = t.closest("[data-copy]");
      if (copy && redirect && copy.getAttribute("data-copy") === redirect) { did.redirect = true; paint(); }
    });
    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState !== "visible" || !did.opened) return;
      light(form.querySelector("button[type=submit]"));
      if (!dock.hidden) light(go);
    });
    form.querySelectorAll("[name]").forEach(function (i) { if (i.value) mirror(i.name, i.value, null); });
    paint();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
