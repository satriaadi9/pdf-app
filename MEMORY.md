# State (overwrite, don't append; keep under 50 lines)

## Current phase: P5 hardening + go-live (P4 extras done 2026-12-18)
Done: P0 stack · P1 auth/RBAC · P2 pipeline + compress/merge/organize/split · P2.1 target size, page-level
merge · P3 image conversions · P4 protect/unlock, watermark, page numbers, OCR (live: 3-line scan in 2.1 s).

P5 checklist:
- [ ] rate limits (login, POST /jobs per user) · request timeouts · check container CPU/memory caps under load
- [ ] egress test in CI-like script: workers can't reach the internet, web only Google
- [ ] Postgres backup of metadata (pg_dump cron, retention) · restore drill
- [ ] prod: Google OAuth client + redirect URI, DNS + SITE_ADDRESS/PUBLIC_URL, APP_ENV=prod checks
- [ ] README runbook: install, update, backup/restore, rotate secrets, change superadmin, logs

## Decisions
- 2026-12-18 Superadmin superadmin@ciputra.ac.id; ALLOWED_DOMAINS=ciputra.ac.id,student.ciputra.ac.id
- 2026-12-18 Retention 60 min, counted from job creation, so abandoned uploads are purged too
- 2026-12-18 Uploads: one raw PUT per file. No multipart, nothing staged in /tmp, no DB connection held while streaming
- 2026-12-18 Engine runs as `python -m app.engine.run` in its own process group; on timeout the group is SIGKILLed
- 2026-12-18 Compress = min(original, lossless repack, gs+repack). gs params are explicit (no PDFSETTINGS), AutoRotate off
- 2026-12-18 Fixed arq `_job_id=job:{uuid}`, so re-enqueueing on worker startup is idempotent
- 2026-12-18 Compress uploads on pick (data-upload-early); options are final at POST /start; estimate cached in jobs.analysis
- 2026-12-18 Level sizes aren't monotonic (gs AutoFilter); always pick the best level that fits, never assume order
- 2026-12-18 Organize forbids duplicate pages (pikepdf foreign-page copy); deleted pages are omitted from the spec
- 2026-12-18 httpx2; no Alpine; CSP allows 'wasm-unsafe-eval' (pdf.js JPX/JBIG2 decoders)
- 2026-12-18 Inputs are in/NNN.<real ext> with original names in names.json (paths reach tracebacks/ocrmypdf
  logs); outputs named NNN.* get the original name back inside ZIPs (duplicates get -N). Images→PDF passes JPEG/PNG/TIFF/GIF to img2pdf untouched; HEIC/WebP/AVIF
  → JPEG Q95, alpha → flattened PNG. convert-images drops EXIF/GPS unless asked (keeps the ICC profile)
- 2026-12-18 Protect: AES-256 (R6), random owner password; Unlock removes everything given the open password
- 2026-12-18 OCR: --skip-text default, output_type=pdf (no PDF/A gs rewrite), optimize=1, rotate_pages on,
  deskew opt-in. max_pages comes from policy via Tool.policy_options, overriding the client
- 2026-12-18 Office→PDF out of scope; PyMuPDF avoided (AGPL)

## Open questions
- App domain (SITE_ADDRESS, PUBLIC_URL, Google redirect URI) · UC IT: Internal consent screen? · server specs

## Gotchas
- `hd` can be the primary domain for secondary-domain accounts; check hd and the email domain separately.
- Tests use the `app_test` DB (recreated per run) and DATA_DIR=/tmp/jobs in the dev container.
- X-File-Name is URL-encoded by the client (encodeURIComponent); `safe_name` unquotes it.
- Random-noise test scans are a worst case for JPEG; real scans gain mostly from 600→300 dpi downsampling.
- pytest monkeypatch can't patch Starlette `app.state` (attrs not in __dict__); use tests.conftest.app_redis
- htmx config is in a meta tag in base.html: 422 swaps, other errors show a toast. JS fetch errors are JSON {detail}.
- img2pdf assumes 96 dpi when an image has no dpi tag (phone photos in "fit" mode come out at 96 dpi page size).
- libvips has no BMP loader without ImageMagick, so BMP isn't accepted. The HEVC encoder (x265) is in the dev image only.
- pikepdf add_overlay already undoes /Rotate: draw overlays at the page's visual size, no own transform.
- Option elements: radios/selects with data-number send numbers; checkboxes send booleans; disabled fieldsets are skipped.
- Debian 13: libvips42t64, libmagic1t64 (now in the base image for web too).
- The repo is in OneDrive: the venv lives at /opt/venv inside images. Push to a remote. Dev machine is arm64.
