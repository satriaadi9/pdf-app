"use strict";

// Generic tool form: pick files → POST /jobs → PUT each file (raw body) → POST start → job page.
(() => {
  const form = document.getElementById("job-form");
  if (!form) return;

  const MB = 1024 * 1024;
  const input = document.getElementById("files");
  const list = document.getElementById("file-list");
  const submit = document.getElementById("submit");
  const errorBox = document.getElementById("form-error");
  const progress = document.getElementById("progress");
  const bar = progress.querySelector(".bar");
  const progressLabel = document.getElementById("progress-label");
  const cfg = {
    tool: form.dataset.tool,
    minFiles: Number(form.dataset.minFiles),
    maxFiles: Number(form.dataset.maxFiles),
    maxFile: Number(form.dataset.maxFileMb) * MB,
    maxJob: Number(form.dataset.maxJobMb) * MB,
  };
  const early = form.dataset.uploadEarly === "true"; // upload on pick, start later (compress)
  const late = early || form.dataset.secret === "true"; // options (passwords) only at start
  let files = [];
  let busy = false;
  let upload = null; // { id, promise } for the current file set in early mode

  const fmt = (n) => (n < MB ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / MB).toFixed(1)} MB`);

  function showError(message) {
    errorBox.textContent = message;
    errorBox.hidden = !message;
  }

  // The server checks real content with libmagic; this only catches obvious mistakes early.
  const accept = input.accept.split(",");
  const kind = form.dataset.kind; // "PDF" or "supported image"
  function accepted(file) {
    const ext = file.name.includes(".") ? `.${file.name.split(".").pop().toLowerCase()}` : "";
    return accept.some((a) => a === file.type || a === ext || (a.endsWith("/*") && file.type.startsWith(a.slice(0, -1))));
  }

  function addFiles(picked) {
    showError("");
    const rejected = [];
    for (const f of picked) {
      if (!accepted(f)) rejected.push(`${f.name} is not a ${kind}.`);
      else if (f.size > cfg.maxFile) rejected.push(`${f.name} is larger than ${fmt(cfg.maxFile)}.`);
      else if (f.size === 0) rejected.push(`${f.name} is empty.`);
      else files.push(f);
    }
    if (cfg.maxFiles === 1 && files.length > 1) files = [files[files.length - 1]];
    if (files.length > cfg.maxFiles) {
      rejected.push(`You can add at most ${cfg.maxFiles} files.`);
      files = files.slice(0, cfg.maxFiles);
    }
    const total = files.reduce((s, f) => s + f.size, 0);
    if (total > cfg.maxJob) rejected.push(`All files together must be under ${fmt(cfg.maxJob)}.`);
    showError(rejected.join(" "));
    render();
  }

  function move(i, delta) {
    const j = i + delta;
    if (j < 0 || j >= files.length) return;
    [files[i], files[j]] = [files[j], files[i]];
    render();
  }

  function button(label, title, onClick) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "btn icon";
    b.textContent = label;
    b.title = title;
    b.setAttribute("aria-label", title);
    b.addEventListener("click", onClick);
    return b;
  }

  function render() {
    list.replaceChildren();
    files.forEach((f, i) => {
      const li = document.createElement("li");
      li.dataset.index = String(i);
      const name = document.createElement("span");
      name.className = "name";
      name.textContent = f.name;
      const size = document.createElement("span");
      size.className = "muted small";
      size.textContent = fmt(f.size);
      const actions = document.createElement("span");
      actions.className = "row";
      if (cfg.maxFiles > 1) {
        actions.append(button("↑", "Move up", () => move(i, -1)), button("↓", "Move down", () => move(i, 1)));
      }
      actions.append(button("×", "Remove", () => { files.splice(i, 1); render(); }));
      li.append(name, size, actions);
      list.append(li);
    });
    const total = files.reduce((s, f) => s + f.size, 0);
    submit.disabled = busy || files.length < cfg.minFiles || total > cfg.maxJob;
    form.dispatchEvent(new CustomEvent("files-changed", { detail: { files } }));
    if (early) uploadEarly();
  }

  let uploadedKey = "";
  function uploadEarly() {
    const key = files.map((f) => `${f.name}:${f.size}:${f.lastModified}`).join("|");
    if (key === uploadedKey) return;
    uploadedKey = key;
    if (upload) discard(upload);
    upload = null;
    if (files.length < cfg.minFiles) return;
    const current = { id: null };
    current.promise = uploadAll(files.slice(), current).then((id) => {
      if (upload !== current) return id;
      progressLabel.textContent = "Uploaded.";
      form.dispatchEvent(new CustomEvent("uploaded", { detail: { id } }));
      return id;
    });
    current.promise.catch((err) => {
      if (upload !== current) return;
      showError(err.message);
      progress.hidden = true;
      upload = null;
      uploadedKey = ""; // the next submit retries
    });
    upload = current;
  }

  function discard(old) {
    old.promise.then((id) => api("POST", `/jobs/${id}/delete`)).catch(() => {});
  }

  if (window.Sortable && cfg.maxFiles > 1) {
    window.Sortable.create(list, {
      animation: 150,
      onEnd: (e) => {
        const [f] = files.splice(e.oldIndex, 1);
        files.splice(e.newIndex, 0, f);
        render();
      },
    });
  }

  input.addEventListener("change", () => { addFiles([...input.files]); input.value = ""; });
  const zone = form.querySelector(".dropzone");
  ["dragenter", "dragover"].forEach((t) => zone.addEventListener(t, (e) => { e.preventDefault(); zone.classList.add("over"); }));
  ["dragleave", "drop"].forEach((t) => zone.addEventListener(t, () => zone.classList.remove("over")));
  zone.addEventListener("drop", (e) => { e.preventDefault(); addFiles([...e.dataTransfer.files]); });

  function collectOptions() {
    const options = {};
    for (const el of form.elements) {
      if (!el.name?.startsWith("opt.") || el.matches(":disabled")) continue; // includes disabled fieldsets
      const key = el.name.slice(4);
      if (el.type === "radio") { if (el.checked) options[key] = el.dataset.number !== undefined ? Number(el.value) : el.value; }
      else if (el.type === "checkbox") options[key] = el.checked;
      else if (el.dataset.json !== undefined) options[key] = el.value ? JSON.parse(el.value) : null;
      else if (el.type === "number" || el.type === "range" || el.dataset.number !== undefined) options[key] = Number(el.value);
      else options[key] = el.value;
    }
    return options;
  }

  async function api(method, url, body) {
    const res = await fetch(url, {
      method,
      headers: { "Content-Type": "application/json", "X-CSRF-Token": window.csrfToken, Accept: "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const data = res.headers.get("content-type")?.includes("json") ? await res.json() : {};
    if (!res.ok) throw new Error(data.detail || `Request failed (${res.status}).`);
    return data;
  }

  function putFile(url, file, onProgress) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("PUT", url);
      xhr.setRequestHeader("X-CSRF-Token", window.csrfToken);
      xhr.setRequestHeader("X-File-Name", encodeURIComponent(file.name));
      xhr.setRequestHeader("Accept", "application/json");
      xhr.upload.addEventListener("progress", (e) => onProgress(e.loaded));
      xhr.addEventListener("load", () => {
        if (xhr.status < 300) return resolve();
        let detail = `Upload failed (${xhr.status}).`;
        try { detail = JSON.parse(xhr.responseText).detail || detail; } catch { /* not JSON */ }
        reject(new Error(detail));
      });
      xhr.addEventListener("error", () => reject(new Error("Upload failed. Check your connection.")));
      xhr.send(file);
    });
  }

  async function uploadAll(list, holder) {
    progress.hidden = false;
    const total = list.reduce((s, f) => s + f.size, 0);
    let done = 0;
    const { id } = await api("POST", "/jobs", { tool: cfg.tool, options: late ? {} : collectOptions() });
    holder.id = id;
    for (const [i, f] of list.entries()) {
      await putFile(`/jobs/${id}/files/${i}`, f, (loaded) => {
        const pct = Math.round(((done + loaded) / total) * 100);
        bar.style.width = `${pct}%`;
        progressLabel.textContent = `Uploading… ${pct}%`;
      });
      done += f.size;
    }
    return id;
  }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (busy) return;
    const invalid = form.dataset.invalid;
    if (invalid) { showError(invalid); return; }
    busy = true;
    submit.disabled = true;
    showError("");
    try {
      if (early && !upload) uploadEarly();
      const id = early ? await upload.promise : await uploadAll(files, {});
      progressLabel.textContent = "Starting…";
      const body = late ? { options: collectOptions() } : undefined;
      const { url } = await api("POST", `/jobs/${id}/start`, body);
      window.location.assign(url);
    } catch (err) {
      showError(err.message);
      if (!early) { progress.hidden = true; progressLabel.textContent = ""; }
      busy = false;
      render();
    }
  });

  window.pdftools = { api, fmt };
})();
