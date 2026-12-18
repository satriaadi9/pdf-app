// Page grid for Organize (one file) and Merge (many files): thumbnails are rendered locally
// with pdf.js; drag to reorder (across files), rotate, remove. Nothing uploads until submit.
import * as pdfjs from "/static/vendor/pdfjs-6.5.438/pdf.min.mjs";

const BASE = "/static/vendor/pdfjs-6.5.438/";
const THUMB_PX = 150;
const FILE_COLORS = 8;
pdfjs.GlobalWorkerOptions.workerSrc = `${BASE}pdf.worker.min.mjs`;

const form = document.getElementById("job-form");
const grid = document.getElementById("pages");
const organizer = document.getElementById("organizer");
const loading = document.getElementById("organizer-loading");
const counter = document.getElementById("page-count");
const errorBox = document.getElementById("form-error");
const hidden = form.querySelector('input[name="opt.pages"]');
const multi = form.dataset.tool === "merge";

const docs = new Map(); // File → Promise<PDFDocumentProxy>
const fileIds = new WeakMap(); // File → stable id for page state
const state = new Map(); // "fileId:page" → { rotate, removed }
let nextId = 0;
let files = [];
let filesKey = "";
let buildToken = 0;
let renderChain = Promise.resolve();

const idOf = (f) => {
  if (!fileIds.has(f)) fileIds.set(f, nextId++);
  return fileIds.get(f);
};

function openDoc(file) {
  if (!docs.has(file)) {
    docs.set(file, file.arrayBuffer().then((buf) => pdfjs.getDocument({
      data: new Uint8Array(buf),
      wasmUrl: `${BASE}wasm/`,
      standardFontDataUrl: `${BASE}standard_fonts/`,
      cMapUrl: `${BASE}cmaps/`,
      disableWorkerRendering: true,
    }).promise));
  }
  return docs.get(file);
}

const observer = new IntersectionObserver((entries) => {
  for (const entry of entries) {
    if (!entry.isIntersecting) continue;
    observer.unobserve(entry.target);
    const token = buildToken;
    renderChain = renderChain.then(() => drawThumb(entry.target, token)).catch(() => {});
  }
}, { rootMargin: "300px" });

async function drawThumb(card, token) {
  if (token !== buildToken) return;
  const doc = await openDoc(card.file);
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
  const specs = kept.map((c) => {
    const spec = { page: Number(c.dataset.page), rotate: Number(c.dataset.rotate) };
    if (multi) spec.file = files.indexOf(c.file);
    return spec;
  });
  hidden.value = cards.length ? JSON.stringify(specs) : "";
  counter.textContent = `${kept.length} of ${cards.length} pages kept`;
  setInvalid(cards.length && !kept.length ? "Keep at least one page." : "");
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

function card(file, fileIndex, page) {
  const key = `${idOf(file)}:${page}`;
  const st = state.get(key) ?? { rotate: 0, removed: false };
  state.set(key, st);

  const fig = document.createElement("figure");
  fig.className = multi ? `page f${fileIndex % FILE_COLORS}` : "page";
  fig.file = file;
  fig.dataset.page = String(page);
  fig.dataset.rotate = String(st.rotate);
  fig.classList.toggle("removed", st.removed);
  const thumb = document.createElement("div");
  thumb.className = "thumb";
  thumb.dataset.rot = String(st.rotate);
  thumb.append(document.createElement("canvas"));

  const caption = document.createElement("figcaption");
  const label = document.createElement("span");
  label.textContent = multi ? `File ${fileIndex + 1} · p${page + 1}` : String(page + 1);
  label.title = multi ? `${file.name}, page ${page + 1}` : "";
  const rotate = iconButton("⟳", "Rotate clockwise", () => {
    st.rotate = (st.rotate + 90) % 360;
    fig.dataset.rotate = String(st.rotate);
    thumb.dataset.rot = String(st.rotate);
    sync();
  });
  const remove = iconButton(st.removed ? "↺" : "×", st.removed ? "Keep page" : "Remove page", () => {
    st.removed = fig.classList.toggle("removed");
    remove.textContent = st.removed ? "↺" : "×";
    remove.title = st.removed ? "Keep page" : "Remove page";
    remove.setAttribute("aria-label", remove.title);
    sync();
  });
  caption.append(label, rotate, remove);
  fig.append(thumb, caption);
  return fig;
}

function showReadError(file, err) {
  const name = multi ? `${file.name}: ` : "";
  const message = err?.name === "PasswordException"
    ? `${name}This PDF is password-protected. Remove the password first.`
    : `${name}This file can't be read as a PDF.`;
  setInvalid(message);
  errorBox.textContent = message;
  errorBox.hidden = false;
}

// Rebuild in file order whenever the file set or order changes. Rotations and removals are kept.
async function rebuild() {
  const token = ++buildToken;
  observer.disconnect();
  grid.replaceChildren();
  setInvalid("");
  for (const [file, doc] of docs) {
    if (!files.includes(file)) { docs.delete(file); doc.then((d) => d.destroy()).catch(() => {}); }
  }
  if (!files.length) { organizer.hidden = true; hidden.value = ""; return; }

  loading.hidden = false;
  const cards = [];
  for (const [i, file] of files.entries()) {
    try {
      const doc = await openDoc(file);
      if (token !== buildToken) return;
      for (let p = 0; p < doc.numPages; p += 1) cards.push(card(file, i, p));
    } catch (err) {
      if (token !== buildToken) return;
      showReadError(file, err);
      loading.hidden = true;
      return;
    }
  }
  grid.append(...cards);
  cards.forEach((c) => observer.observe(c));
  organizer.hidden = false;
  loading.hidden = true;
  sync();
}

form.addEventListener("files-changed", (e) => {
  files = [...e.detail.files];
  const key = files.map((f) => idOf(f)).join(",");
  if (key === filesKey) return;
  filesKey = key;
  rebuild();
});

if (window.Sortable) window.Sortable.create(grid, { animation: 150, onEnd: sync });
