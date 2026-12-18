// Organize tool: page thumbnails rendered locally with pdf.js; nothing is uploaded until "Save PDF".
import * as pdfjs from "/static/vendor/pdfjs-6.5.438/pdf.min.mjs";

const BASE = "/static/vendor/pdfjs-6.5.438/";
const THUMB_PX = 150;
pdfjs.GlobalWorkerOptions.workerSrc = `${BASE}pdf.worker.min.mjs`;

const form = document.getElementById("job-form");
const grid = document.getElementById("pages");
const organizer = document.getElementById("organizer");
const loading = document.getElementById("organizer-loading");
const counter = document.getElementById("page-count");
const errorBox = document.getElementById("form-error");
const hidden = form.querySelector('input[name="opt.pages"]');

let current = null;
let doc = null;
let loadToken = 0;
let renderChain = Promise.resolve();

const observer = new IntersectionObserver((entries) => {
  for (const entry of entries) {
    if (!entry.isIntersecting) continue;
    observer.unobserve(entry.target);
    const card = entry.target;
    const token = loadToken;
    renderChain = renderChain.then(() => drawThumb(card, token)).catch(() => {});
  }
}, { rootMargin: "300px" });

async function drawThumb(card, token) {
  if (!doc || token !== loadToken) return;
  const page = await doc.getPage(Number(card.dataset.page) + 1);
  const base = page.getViewport({ scale: 1 });
  const scale = (THUMB_PX * window.devicePixelRatio) / Math.max(base.width, base.height);
  const viewport = page.getViewport({ scale });
  const canvas = card.querySelector("canvas");
  canvas.width = Math.ceil(viewport.width);
  canvas.height = Math.ceil(viewport.height);
  await page.render({ canvas, viewport }).promise;
  page.cleanup();
}

function setInvalid(message) {
  if (message) form.dataset.invalid = message;
  else delete form.dataset.invalid;
}

function sync() {
  const cards = [...grid.children];
  const kept = cards.filter((c) => !c.classList.contains("removed"));
  hidden.value = JSON.stringify(kept.map((c) => ({ page: Number(c.dataset.page), rotate: Number(c.dataset.rotate) })));
  counter.textContent = `${kept.length} of ${cards.length} pages kept`;
  setInvalid(kept.length ? "" : "Keep at least one page.");
}

function iconButton(label, title, onClick) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "btn icon";
  b.textContent = label;
  b.title = title;
  b.setAttribute("aria-label", title);
  b.addEventListener("click", onClick);
  return b;
}

function card(index) {
  const fig = document.createElement("figure");
  fig.className = "page";
  fig.dataset.page = String(index);
  fig.dataset.rotate = "0";
  const thumb = document.createElement("div");
  thumb.className = "thumb";
  thumb.dataset.rot = "0";
  thumb.append(document.createElement("canvas"));
  const caption = document.createElement("figcaption");
  const num = document.createElement("span");
  num.textContent = String(index + 1);
  const rotate = iconButton("⟳", "Rotate clockwise", () => {
    const r = (Number(fig.dataset.rotate) + 90) % 360;
    fig.dataset.rotate = String(r);
    thumb.dataset.rot = String(r);
    sync();
  });
  const remove = iconButton("×", "Remove page", () => {
    const removed = fig.classList.toggle("removed");
    remove.textContent = removed ? "↺" : "×";
    remove.title = removed ? "Keep page" : "Remove page";
    remove.setAttribute("aria-label", remove.title);
    sync();
  });
  caption.append(num, rotate, remove);
  fig.append(thumb, caption);
  return fig;
}

function reset() {
  loadToken += 1;
  observer.disconnect();
  grid.replaceChildren();
  organizer.hidden = true;
  hidden.value = "";
  setInvalid("");
}

form.addEventListener("files-changed", async (e) => {
  const [file] = e.detail.files;
  if (file === current) return;
  current = file;
  reset();
  if (doc) { await doc.destroy(); doc = null; }
  if (!file) return;

  const token = loadToken;
  loading.hidden = false;
  try {
    const data = new Uint8Array(await file.arrayBuffer());
    const opened = await pdfjs.getDocument({
      data,
      wasmUrl: `${BASE}wasm/`,
      standardFontDataUrl: `${BASE}standard_fonts/`,
      cMapUrl: `${BASE}cmaps/`,
      disableWorkerRendering: true,
    }).promise;
    if (token !== loadToken) { await opened.destroy(); return; }
    doc = opened;
    for (let i = 0; i < doc.numPages; i += 1) {
      const c = card(i);
      grid.append(c);
      observer.observe(c);
    }
    organizer.hidden = false;
    sync();
  } catch (err) {
    const message = err?.name === "PasswordException"
      ? "This PDF is password-protected. Remove the password first."
      : "This file can't be read as a PDF.";
    setInvalid(message);
    errorBox.textContent = message;
    errorBox.hidden = false;
  } finally {
    loading.hidden = true;
  }
});

if (window.Sortable) window.Sortable.create(grid, { animation: 150, onEnd: sync });
