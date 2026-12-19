// /questions (TICKET-1308): with script, the answers fold into details a reader opens one at a
// time. Without it they stay open text, so nothing is hidden from a page that has no script.
document.querySelectorAll("details.questions__item[open]").forEach(function (d) {
  d.removeAttribute("open");
});
