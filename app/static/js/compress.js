"use strict";

// Compress tool: show predicted sizes per preset and drive the "target size" slider.
(() => {
  const form = document.getElementById("job-form");
  if (!form || form.dataset.tool !== "compress") return;

  const { api, fmt } = window.pdftools;
  const MB = 1024 * 1024;
  const status = document.getElementById("estimate-status");
  const range = document.getElementById("target-range");
  const mbInput = document.getElementById("target-mb");
  const levelInput = document.getElementById("target-level");
  const prediction = document.getElementById("target-prediction");
  const targetRadio = document.getElementById("mode-target");
  const spans = form.querySelectorAll("[data-estimate]");

  let est = null;
  let pending = null;
  let userSetTarget = false;
  let lo = 0.05;
  let hi = 100;

  const approx = (bytes) => (est && bytes >= est.original * 0.99 ? "about the same size" : `≈ ${fmt(bytes)}`);
  const posToMb = (pos) => lo * (hi / lo) ** (pos / 1000);
  const mbToPos = (mb) => Math.round((1000 * Math.log(mb / lo)) / Math.log(hi / lo));

  function presetBytes(name) {
    if (name === "lossless") return est.lossless;
    const level = est.levels[est.presets[name] - 1];
    return Math.min(est.lossless, level.bytes);
  }

  function selectTarget() {
    if (!targetRadio.checked) targetRadio.checked = true;
  }

  function predict() {
    const mb = Number(mbInput.value);
    if (!(mb > 0)) { prediction.textContent = "Enter a size in MB."; return; }
    if (!est) {
      prediction.textContent = `The file will be made ${mb} MB or smaller if possible.`;
      levelInput.value = "1";
      return;
    }
    const target = mb * MB;
    if (est.lossless <= target) {
      levelInput.value = "1";
      prediction.textContent = `${approx(est.lossless)}. Fits without any quality loss.`;
      return;
    }
    const fit = est.levels.find((lv) => lv.bytes <= target); // best quality that fits
    if (fit) {
      levelInput.value = String(fit.level);
      prediction.textContent = `${approx(fit.bytes)}, with images at about ${fit.dpi} dpi.`;
    } else {
      const smallest = Math.min(...est.levels.map((lv) => lv.bytes));
      levelInput.value = String(est.levels.length);
      prediction.textContent = `This file can't get that small. The smallest is about ${fmt(smallest)}; you'll get that.`;
    }
  }

  function setTarget(mb, fromSlider) {
    const clamped = Math.min(Math.max(mb, 0.05), 1000);
    mbInput.value = clamped < 10 ? clamped.toFixed(1) : String(Math.round(clamped));
    if (!fromSlider) range.value = String(Math.min(1000, Math.max(0, mbToPos(clamped))));
    predict();
  }

  range.addEventListener("input", () => { selectTarget(); userSetTarget = true; setTarget(posToMb(Number(range.value)), true); });
  mbInput.addEventListener("input", () => { selectTarget(); userSetTarget = true; range.value = String(mbToPos(Number(mbInput.value) || lo)); predict(); });
  form.querySelector(".choice.target").addEventListener("pointerdown", selectTarget);

  function clear() {
    est = null;
    pending = null;
    status.textContent = "";
    spans.forEach((s) => { s.textContent = ""; });
    predict();
  }

  function show() {
    spans.forEach((s) => { s.textContent = approx(presetBytes(s.dataset.estimate)); });
    const smallest = Math.min(...est.levels.map((lv) => lv.bytes));
    lo = Math.max(0.05, (smallest / MB) * 0.5);
    hi = Math.max(lo * 1.5, est.original / MB);
    status.textContent = est.sampled_pages < est.pages
      ? `· sizes estimated from ${est.sampled_pages} of ${est.pages} pages`
      : "· estimated sizes";
    setTarget(userSetTarget ? Number(mbInput.value) : presetBytes("small") / MB, false);
  }

  form.addEventListener("files-changed", (e) => { if (!e.detail.files.length) clear(); });
  form.addEventListener("uploaded", async (e) => {
    clear();
    const { id } = e.detail;
    pending = id;
    status.textContent = "· estimating sizes…";
    try {
      const data = await api("POST", `/jobs/${id}/estimate`);
      if (pending !== id) return;
      est = data;
      show();
    } catch (err) {
      if (pending !== id) return;
      status.textContent = `· ${err.message}`;
    }
  });

  predict();
})();
