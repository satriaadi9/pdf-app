"use strict";

// Watermark: live values next to the sliders.
(() => {
  const pairs = [["opacity", "%"], ["size", " pt"]];
  for (const [id, unit] of pairs) {
    const input = document.getElementById(id);
    const output = document.getElementById(`${id}-value`);
    if (!input || !output) continue;
    const sync = () => { output.textContent = `${input.value}${unit}`; };
    input.addEventListener("input", sync);
    sync();
  }
})();
