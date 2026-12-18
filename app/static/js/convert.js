"use strict";

// Option dependencies for the image tools.
(() => {
  const form = document.getElementById("job-form");
  if (!form) return;

  const layout = document.getElementById("page-layout");
  if (layout) {
    const sync = () => {
      const fit = form.querySelector('input[name="opt.page_size"]:checked')?.value === "fit";
      layout.disabled = fit; // disabled fields are left out of the options
    };
    form.addEventListener("change", sync);
    sync();
  }

  const quality = document.getElementById("quality");
  if (quality) {
    const field = document.getElementById("quality-field");
    const value = document.getElementById("quality-value");
    const sync = () => {
      value.textContent = quality.value;
      field.hidden = form.querySelector('input[name="opt.format"]:checked')?.value === "png";
    };
    form.addEventListener("input", sync);
    form.addEventListener("change", sync);
    sync();
  }
})();
