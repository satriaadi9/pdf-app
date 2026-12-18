"use strict";

// Protect: both password fields must match before Start is allowed.
(() => {
  const form = document.getElementById("job-form");
  const a = document.getElementById("password");
  const b = document.getElementById("password-again");
  if (!form || !a || !b) return;
  const note = document.getElementById("password-mismatch");
  const check = () => {
    const ok = a.value.length >= 4 && a.value === b.value;
    note.hidden = !b.value || a.value === b.value;
    b.setCustomValidity(ok ? "" : "Passwords must match and be at least 4 characters.");
    return ok;
  };
  a.addEventListener("input", check);
  b.addEventListener("input", check);
  form.addEventListener("submit", (e) => {
    if (!check()) { e.preventDefault(); e.stopImmediatePropagation(); b.reportValidity(); }
  }, true); // capture: runs before upload.js starts uploading
})();
