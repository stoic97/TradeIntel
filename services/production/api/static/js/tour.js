/* "Guide me" on a fact page: a short tour of cards, each pointing at one part of the page.
   It opens by itself once per trader, on the first fact page he visits, not once per page.
   One mark for every fact page is kept in this browser's local storage (scope-tour-seen:facts)
   and never sent anywhere; it is set when the tour opens by itself, when he closes it, presses
   Esc or reaches its end. After that it opens only from the Guide me button, on any fact page.
   Close, Next and Esc always work. Without this script, the button and the tour stay hidden and
   the page reads as it always did.
   Home's guide (data-tour-auto="off") never opens by itself, only from the button, and never
   sets the fact pages' mark. A card's steps (data-tour-step) each light their own part of the
   page when tapped; a step whose part isn't on the page stays as words, not a button to
   nothing. */
(function () {
  "use strict";
  var root = document.querySelector("[data-tour]");
  var button = document.querySelector("[data-tour-open]");
  if (!root || !button) {
    return;
  }
  var cards = Array.prototype.slice.call(root.querySelectorAll("[data-tour-card]"));
  var auto = root.getAttribute("data-tour-auto") !== "off";
  var key = "scope-tour-seen:facts";
  var at = -1;
  var lit = null;

  function partOf(card) {
    return document.querySelector(card.getAttribute("data-tour-target"));
  }

  function unlight() {
    if (lit) {
      lit.classList.remove("tour-lit");
      lit = null;
    }
  }

  function markSeen() {
    if (!auto) {
      return;
    }
    try {
      window.localStorage.setItem(key, "1");
    } catch (e) {
      /* storage refused: the tour simply opens again next time */
    }
  }

  function show(from) {
    for (var i = from; i < cards.length; i += 1) {
      var part = partOf(cards[i]);
      if (part) {
        cards.forEach(function (c) { c.hidden = true; });
        unlight();
        at = i;
        cards[i].hidden = false;
        root.removeAttribute("hidden");
        document.body.classList.add("tour-open-page");
        part.classList.add("tour-lit");
        lit = part;
        part.scrollIntoView({ block: "start", behavior: "smooth" });
        Array.prototype.forEach.call(cards[i].querySelectorAll("[data-tour-step]"), function (s) {
          s.disabled = !document.querySelector(s.getAttribute("data-tour-step"));
        });
        var go = cards[i].querySelector("[data-tour-action]:last-child");
        if (go) {
          go.focus({ preventScroll: true });
        }
        return;
      }
    }
    close();
  }

  function close() {
    cards.forEach(function (c) { c.hidden = true; });
    root.setAttribute("hidden", "");
    document.body.classList.remove("tour-open-page");
    unlight();
    at = -1;
    markSeen();
  }

  function point(step) {
    var part = document.querySelector(step.getAttribute("data-tour-step"));
    if (!part) {
      return;
    }
    unlight();
    part.classList.add("tour-lit");
    lit = part;
    part.scrollIntoView({ block: "start", behavior: "smooth" });
  }

  root.addEventListener("click", function (event) {
    var step = event.target.closest("[data-tour-step]");
    if (step) {
      point(step);
      return;
    }
    var action = event.target.closest("[data-tour-action]");
    if (!action) {
      return;
    }
    var kind = action.getAttribute("data-tour-action");
    if (kind === "next") {
      show(at + 1);
    } else if (kind === "close") {
      close();
      button.focus();
    }
  });

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && !root.hasAttribute("hidden")) {
      close();
      button.focus();
    }
  });

  button.removeAttribute("hidden");
  button.addEventListener("click", function () {
    show(0);
  });

  if (!auto) {
    return;
  }
  var seen = false;
  try {
    seen = window.localStorage.getItem(key) === "1";
  } catch (e) {
    seen = true; /* no storage: never open by itself, so it can't open on every visit */
  }
  if (!seen) {
    markSeen();
    show(0);
  }
})();
