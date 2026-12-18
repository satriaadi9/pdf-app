"use strict";

const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content ?? "";

document.addEventListener("htmx:configRequest", (e) => {
  e.detail.headers["X-CSRF-Token"] = csrfToken;
});

let toastTimer;
function toast(message) {
  const el = document.getElementById("toast");
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 6000);
}

document.addEventListener("htmx:responseError", (e) => {
  const text = e.detail.xhr.responseText;
  toast(text && text.length < 300 ? text : "Something went wrong. Try again.");
});
document.addEventListener("htmx:sendError", () => toast("Can't reach the server. Check your connection."));

// Close an open "Block" <details> when another opens.
document.addEventListener("toggle", (e) => {
  if (e.target.matches?.("details.inline") && e.target.open) {
    document.querySelectorAll("details.inline[open]").forEach((d) => { if (d !== e.target) d.open = false; });
  }
}, true);
