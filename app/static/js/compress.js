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

  const pctOut = document.getElementById("target-pct");

  let est = null;
  let pending = null;
  let userSetTarget = false;
  let original = 0; // bytes of the picked file; known before the estimate arrives

  const approx = (bytes) => (est && bytes >= est.original * 0.99 ? "about the same size" : `≈ ${fmt(bytes)}`);
  const pctOf = (bytes) => Math.round((bytes / original) * 100);
  const saved = (bytes) => (bytes < original ? ` (${100 - pctOf(bytes)}% smaller)` : "");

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
    if (!original) { prediction.textContent = "Choose a PDF first."; return; }
    if (!(mb > 0)) { prediction.textContent = "Enter a size in MB."; return; }
    const target = mb * MB;
    if (!est) {
      levelInput.value = "1";
      prediction.textContent = `The file will be made ${fmt(target)} or smaller if possible. Estimating…`;
      return;
    }
    if (est.lossless <= target) {
      levelInput.value = "1";
      prediction.textContent = `${approx(est.lossless)}${saved(est.lossless)}. Fits without any quality loss.`;
      return;
    }
    const fit = est.levels.find((lv) => lv.bytes <= target); // best quality that fits
    if (fit) {
      levelInput.value = String(fit.level);
      prediction.textContent = `${approx(fit.bytes)}${saved(fit.bytes)}, with images at about ${fit.dpi} dpi.`;
    } else {
      const smallest = Math.min(...est.levels.map((lv) => lv.bytes));
      levelInput.value = String(est.levels.length);
      prediction.textContent = `This file can't get that small. The smallest is about ${fmt(smallest)} (${pctOf(smallest)}%); you'll get that.`;
    }
  }

  function showPct(bytes) {
    pctOut.textContent = `${Math.min(100, Math.max(1, pctOf(bytes)))}%`;
  }

  function setBytes(bytes, fromSlider) {
    const mb = Math.min(Math.max(bytes / MB, 0.05), 1000);
    mbInput.value = mb < 10 ? mb.toFixed(1) : String(Math.round(mb));
    if (!fromSlider) range.value = String(Math.min(100, Math.max(Number(range.min), pctOf(mb * MB))));
    showPct(mb * MB);
    predict();
  }

  range.addEventListener("input", () => {
    selectTarget();
    userSetTarget = true;
    setBytes((Number(range.value) / 100) * original, true);
  });
  mbInput.addEventListener("input", () => {
    selectTarget();
    userSetTarget = true;
    const bytes = (Number(mbInput.value) || 0) * MB;
    if (original) { range.value = String(Math.min(100, Math.max(Number(range.min), pctOf(bytes)))); showPct(bytes); }
    predict();
  });
  form.querySelector(".choice.target").addEventListener("pointerdown", selectTarget);

  function setOriginal(bytes) {
    original = bytes;
    range.disabled = !bytes;
    range.min = "1";
    if (bytes && !userSetTarget) setBytes(bytes / 2, false);
    else predict();
  }

  function clear() {
    est = null;
    pending = null;
    status.textContent = "";
    spans.forEach((s) => { s.textContent = ""; });
    predict();
  }

  function show() {
    spans.forEach((s) => { s.textContent = approx(presetBytes(s.dataset.estimate)); });
    original = est.original;
    const smallest = Math.min(...est.levels.map((lv) => lv.bytes));
    range.min = String(Math.max(1, Math.floor(pctOf(smallest)))); // can't go below what's reachable
    status.textContent = est.sampled_pages < est.pages
      ? `· sizes estimated from ${est.sampled_pages} of ${est.pages} pages`
      : "· estimated sizes";
    setBytes(userSetTarget ? Number(mbInput.value) * MB : presetBytes("small"), false);
  }

  form.addEventListener("files-changed", (e) => {
    const [file] = e.detail.files;
    if (!file) { clear(); setOriginal(0); return; }
    if (file.size !== original) { userSetTarget = false; setOriginal(file.size); }
  });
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
