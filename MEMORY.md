# State (overwrite, don't append; keep under 50 lines)

## Current phase: P3 conversions (P2.1 done 2026-12-18: target size + estimates, page-level merge)
P2 delivered: job pipeline (streamed raw-body uploads, libmagic, Policy limits, quotas), fast/heavy queues,
engine subprocess with kill-on-timeout, purge cron + orphan sweep + startup recovery, block purges files,
tools compress (3 modes) / merge / organize (pdf.js thumbnails + SortableJS) / split, admin usage column.
P2.1: compress LEVELS 1–6 + target mode; estimate = real gs runs on a 2-page sample (live: high 4.47 vs\n4.4 MB actual, small 2.79 vs 2.8; 2.1 s for 39 MB). Merge takes per-page specs across files (pages.js).

P3 checklist (conversions):
- [ ] engine/convert.py: images→PDF (img2pdf; page size + margin; HEIC/WebP via pyvips first)
- [ ] PDF→images (pypdfium2, PNG/JPG/WebP, 150/300 dpi, ZIP); image convert/compress (pyvips)
- [ ] tools.py entries + accepts image mimes; storage.EXTENSIONS for image types; upload.js accept list per tool
- [ ] tests: JPEG bytes embedded unchanged by img2pdf, HEIC decode, dpi of rendered pages

## Next phases
P4 protect/unlock, watermark/page numbers, OCR (heavy queue, max_ocr_pages) → P5 hardening + go-live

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
- Debian 13: libvips42t64, libmagic1t64 (now in the base image for web too).
- The repo is in OneDrive: the venv lives at /opt/venv inside images. Push to a remote. Dev machine is arm64.
