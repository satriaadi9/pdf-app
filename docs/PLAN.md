# PDF Tools: self-hosted PDF & image toolkit

## Context
Staff at Universitas Ciputra compress, convert and merge PDFs on public sites (iLovePDF, Smallpdf…), which sends exam papers, grades and student data to third parties. The goal is a web app on a campus Docker server where:
- files never leave the server; Google is used only for login, and no file bytes go to it
- files are deleted automatically (default **1 hour**, superadmin can change it)
- only `@ciputra.ac.id` Google accounts can log in, with the configured `SUPERADMIN_EMAIL` as the fixed superadmin who can block accounts

The folder `compress-app/` is empty, so this is a new project. Answers so far: campus server with a public domain, size unknown (plan for medium and scale with env vars), extras are OCR, protect/unlock, watermark and page numbers. Office→PDF is out of scope.

---

## 1. Tech stack (and why each piece)

| Layer | Choice | Why |
|---|---|---|
| Language | **Python 3.13** + `uv` | The best PDF and image libraries are in Python, so one language covers everything. |
| Web | **FastAPI** + Uvicorn | Async, lean, typed, and uploads stream to disk. |
| UI | **Jinja2 + HTMX + Alpine (CSP build)**, hand-written CSS | No SPA and no Node build. All JS is vendored, with no CDN. |
| Page arranging | **pdf.js** + **SortableJS** (vendored) | Thumbnails are rendered in the browser, so the server does no work to draw them. |
| Queue | **Redis 7 + arq** | Small async job queue with a built-in cron for cleanup. |
| DB | **PostgreSQL 17** + SQLAlchemy 2 (async) + Alembic | Stores users, jobs metadata, settings and the audit log. |
| Auth | **Authlib** (Google OIDC) + signed session cookie | Standard OIDC, with the user's status checked on every request so a block takes effect at once. |
| Proxy | **Caddy 2** | Automatic HTTPS for the public domain and HTTP/3, with request-size limits. |

### Processing engines (each one is the most efficient tool for its job)
| Task | Engine | Notes |
|---|---|---|
| Lossless optimize, merge, split, reorder, rotate, delete pages, protect/unlock | **pikepdf** (qpdf, C++) | Very fast and keeps the bytes of untouched content. AES-256 for passwords. |
| Image-aware compression | **Ghostscript 10** (`pdfwrite`, `-dSAFER`, `-dPassThroughJPEGImages=true`) | Downsamples only images above a threshold. Existing JPEGs are not re-encoded. |
| PDF → image | **pypdfium2** (Chrome's PDFium) | Fastest renderer. Apache/BSD licence (PyMuPDF is AGPL, so it is avoided). |
| Image → PDF | **img2pdf** | Embeds JPEGs bit-for-bit with **zero re-encoding**. PNGs stay lossless. |
| Image convert/compress (JPG/PNG/WebP/AVIF/HEIC) | **pyvips** (libvips + libheif) | 4–8× faster and uses less memory than Pillow. Reads iPhone HEIC. |
| Watermark / page numbers | **reportlab** overlay + pikepdf `add_overlay` | Vector text, so there is no quality loss. |
| OCR | **OCRmyPDF** + Tesseract (`ind+eng`) | Uses `--skip-text`, so pages that already have text are left alone. |
| File type check | **libmagic** (python-magic) | Checks the file's magic bytes and never trusts the extension. |

### What "compress without changing quality" really means
There is no setting that keeps full quality and also gives big savings. Most of a PDF's size is images. The app offers three honest modes:
1. **Lossless**: pikepdf repacks the file (object streams, flate level 9, unused objects removed). Pages render **pixel-identical** to the original. Typically saves 0–20%.
2. **High quality** (default): Ghostscript downsamples only images **above 300 dpi** to 300 dpi (print quality), with JPEG Q≈90, then the lossless pass. The difference is not visible. Typically saves 30–70% on scans.
3. **Small** (for LMS/WhatsApp): 150 dpi with Q≈80.

Rules for all modes: **if the output is not smaller, return the original and label it "already optimized"**. If Ghostscript fails on an odd PDF, fall back to Lossless.

---

## 2. Architecture (Docker Compose)

```
Internet ─► caddy:443 ──► web (FastAPI) ──┬─► postgres
                         │  needs egress  ├─► redis ◄── worker-fast  (merge/split/organize/convert/stamp/protect)
                         │  for Google    │          ◄── worker-heavy (compress/ocr)
                         └────────────────┴── shared volume /data/jobs/{job_id}/{in,out}
```
- **Networks:** `edge` connects caddy and web. `internal` (with `internal: true`) connects web, the workers, postgres and redis. **The workers have no internet access**, so no processing library can send a file out. Only `web` can reach Google, and it uses that only for token exchange.
- **Two worker pools** keep a 10-minute OCR job from blocking a 1-second merge. Concurrency is set by env vars (`FAST_CONCURRENCY=4`, `HEAVY_CONCURRENCY=2`), and memory and CPU are capped per container.
- **One Dockerfile with two targets:** `web`, which is slim, and `worker`, which adds ghostscript, qpdf, libvips, libheif, tesseract-ocr-ind/eng and libmagic. The base is `python:3.13-slim`. Containers run as a non-root user with a read-only root filesystem. The only writable paths are `/data/jobs` and `/tmp` (tmpfs).
- **Privacy:** no CDN, no analytics and no external fonts. Logs record job ID, tool, sizes and duration, but **never file names or contents**.

---

## 3. RBAC

**Roles:** `superadmin`, `admin`, `user`. **Status** is a separate field (`active` or `blocked`), so a blocked admin is simply blocked.

| Permission | user | admin | superadmin |
|---|:-:|:-:|:-:|
| Use all tools, see/download/delete **own** jobs | ✓ | ✓ | ✓ |
| Access **anyone else's files** | ✗ | ✗ | ✗ (no one, by design) |
| View user list + usage stats (counts and bytes only) | ✗ | ✓ | ✓ |
| Block / unblock (with a reason) | ✗ | `user` role only | anyone except self |
| Promote / demote admin | ✗ | ✗ | ✓ |
| Edit settings (retention, size limits, quotas) | ✗ | ✗ | ✓ |
| View audit log | ✗ | ✓ | ✓ |

Rules enforced in the service layer, with a test for each:
- **Superadmin bootstrap:** `SUPERADMIN_EMAIL` comes from env. On every login that email is forced to `superadmin`. It cannot be blocked or demoted, and no other account can be made superadmin.
- **Login gate:** Authlib OIDC sends `hd=ciputra.ac.id`, which is only a hint. The server then checks the ID token: `email_verified == true`, `hd == "ciputra.ac.id"`, and that the email ends with `@ciputra.ac.id`. `ALLOWED_DOMAINS` is a list in env, so `student.ciputra.ac.id` can be added later.
- **First login** creates the user with role `user`. A blocked user is refused at callback, and every request rechecks the DB, so a block applies to an open session at once. Blocking also cancels the user's running jobs and purges their files.
- **Google Cloud:** set the OAuth consent screen to **Internal** under the UC Workspace org. That gives a second domain lock. If UC IT doesn't allow it, use External and rely on the server checks.
- **Every admin action** writes an `audit_log` row: actor, action, target, reason and time.
- Sessions use an HttpOnly, Secure, SameSite=Lax cookie that lasts 12 hours. A CSRF token goes in a header on every POST/DELETE through the htmx config.

---

## 4. Data model
```
users      id, email UQ, name, role, status, blocked_reason, blocked_by, created_at, last_login_at
jobs       id uuid, user_id, tool, status(queued|running|done|failed|expired), options jsonb,
           display_name (nulled on purge), input_bytes, output_bytes, error, created_at,
           finished_at, expires_at, purged_at
settings   key PK, value jsonb   -- retention_minutes=60, max_file_mb=100, max_job_mb=300,
                                 -- max_files_per_job=50, max_active_jobs_per_user=3, max_ocr_pages=300
audit_log  id, actor_id, action, target_user_id, detail jsonb, created_at
```
Stats such as job counts, bytes saved and tool popularity outlive the files, but the file names do not.

---

## 5. Job lifecycle & auto-deletion
1. `POST /jobs` (tool, options, files) checks auth, quota, size and magic bytes. It streams the files to `/data/jobs/{id}/in/`, writes the DB row with `expires_at = now + retention`, and enqueues the job on the fast or heavy queue.
2. The worker runs `engine.<tool>(inputs, opts, out_dir)` with a per-tool timeout (60 s for light jobs, 300 s for compress, 900 s for OCR), then writes the result and status.
3. The UI polls `GET /jobs/{id}` through htmx every second. Download is `GET /jobs/{id}/download` with an owner check, and is a single file or a ZIP for multi-page images. **Delete now** is available, and so is an optional "delete after download".
4. **Cleanup** has three independent layers:
   - an arq cron job every minute that runs `rm -rf` on expired job folders and then sets `purged_at` and nulls `display_name`
   - an orphan sweep that deletes any folder in `/data/jobs` older than retention + 15 min with no DB row
   - the same sweep at worker startup
   - The countdown is shown on every job card ("deleted in 42 min").

---

## 6. Code layout
```
compress-app/
├─ CLAUDE.md  MEMORY.md  README.md  .env.example  Makefile
├─ docker-compose.yml  compose.dev.yml  Caddyfile  Dockerfile  pyproject.toml  uv.lock
├─ app/
│  ├─ main.py  config.py (pydantic-settings)  db.py  models.py
│  ├─ auth/     google.py (OIDC + domain checks)  deps.py (current_user, require_perm)  rbac.py (Role, Perm, matrix)
│  ├─ jobs/     router.py  service.py (quota, enqueue)  storage.py (paths, purge)
│  ├─ admin/    router.py  service.py (block, promote, settings, audit)
│  ├─ engine/   pure functions with no web or DB imports; they take paths in and give paths out
│  │   compress.py  organize.py (merge/split/reorder/rotate/delete)  convert.py
│  │   stamp.py (watermark/page numbers)  security.py (protect/unlock)  ocr.py  validate.py
│  ├─ worker.py (arq settings, task wrappers, cron purge)
│  ├─ templates/  static/ (css/app.css, vendor/{htmx,alpine-csp,pdfjs,sortable})
├─ migrations/ (alembic)
└─ tests/  conftest.py (generates sample PDFs/images)  test_engine_*.py  test_auth.py  test_rbac.py  test_purge.py
```
Keeping the engine separate from the web code is the key design rule: engine code can be tested without Docker, auth or the DB.

---

## 7. Phases (each ends with something that runs)

| # | Phase | Deliverable / done when |
|---|---|---|
| **P0** | Foundation | Compose with caddy, web, the two workers, postgres and redis; Alembic; `/healthz`; a worker ping task. `make up` and `make test` work, and ruff and pytest are set up. |
| **P1** | Auth + RBAC | Google login with the domain gate, superadmin bootstrap, blocking, admin Users page, audit log. Tests cover each rule in §3. |
| **P2** | Job pipeline + core PDF | Upload, queue, status, download, delete, **retention purge**, quotas. Tools: **compress (3 modes), merge, organize (drag thumbnails, rotate, delete), split** (by range or every N pages). |
| **P3** | Conversions | Image→PDF (multiple images, page size and margin), PDF→image (PNG/JPG/WebP at 150 or 300 dpi, ZIP), image convert/compress (including HEIC). |
| **P4** | Extras | Protect/unlock, watermark (text, opacity, angle), page numbers (position, format), OCR on the heavy queue. |
| **P5** | Hardening + go-live | CSP and security headers, rate limits, timeouts, resource caps, non-root and read-only FS, egress test, Postgres backup (metadata only), production Google OAuth client, DNS, README runbook. |

---

## 8. CLAUDE.md & MEMORY.md (written right after this plan is approved)
- **`CLAUDE.md`**, at most 60 lines, for things that rarely change: a one-line purpose, the stack, `make` commands, the layout map, and hard rules. The hard rules are: engine stays pure; never log file names or contents; no external URLs in frontend; every admin action goes to the audit log; RBAC only through `require_perm`; every engine function has a test; never return a file bigger than its input. It ends with "Current state → MEMORY.md".
- **`MEMORY.md`**, at most 50 lines and **overwritten rather than appended**: the current phase with a checklist, decisions with dates, open questions (UC IT: Internal consent screen? student domain?) and gotchas found along the way. It is updated at the end of each phase.
- I'll also save a short user memory in Claude's own memory folder: you are a UC lecturer and the superadmin, and you prefer plain writing with no filler.

---

## 9. Verification
- **Engine (pytest, no Docker):**
  - Lossless compress gives pixel-identical output (render every page with pypdfium2 and compare hashes).
  - All modes return output no larger than the input.
  - img2pdf JPEG bytes in the output equal the source bytes.
  - Merge, organize and split give the right page count and order.
  - Protect then unlock gives back the same content.
  - OCR output contains searchable text.
- **Auth/RBAC:**
  - Mocked ID tokens: `gmail.com` rejected, `hd` mismatch rejected, `email_verified=false` rejected, blocked user rejected.
  - The superadmin email gets superadmin and cannot be blocked or demoted.
  - An admin cannot block another admin.
  - User A gets 404 on user B's job.
- **Purge:** a job with `expires_at` in the past has its folder gone after one cron tick and its `display_name` nulled.
- **End to end (`docker compose up`):**
  - Log in with a real UC account and run every tool once.
  - `docker compose exec worker-fast curl -m5 https://example.com` must **fail**, which proves there is no egress.
  - Set retention to 2 min and confirm `/data/jobs` is empty afterwards.
  - Log in with a non-UC Google account and confirm it is refused.
