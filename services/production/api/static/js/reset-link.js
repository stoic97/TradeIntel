/* The reset link's page (data-reset-link). The link carries its code after "#t=", which the
   browser never sends, so no access log can keep it. This reads it, takes it out of the
   address bar and the history, and posts it with the form. Without this script the form is
   there to paste the code from the email. */
(function () {
  var form = document.querySelector("[data-reset-link]");
  if (!form) return;
  var hash = window.location.hash;
  if (hash.indexOf("#t=") !== 0) return;
  var code = "";
  try {
    code = decodeURIComponent(hash.slice("#t=".length));
  } catch (malformed) {
    code = "";
  }
  if (window.history && window.history.replaceState) {
    window.history.replaceState(null, "", window.location.pathname);
  }
  if (!code) return;
  form.querySelector('input[name="token"]').value = code;
  form.submit();
})();
