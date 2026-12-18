# State (overwrite, don't append; keep under 50 lines)

## Current phase: P4 extras (P3 conversions done 2026-12-18)
Done: P0 stack · P1 auth/RBAC · P2 pipeline + compress/merge/organize/split · P2.1 target size + estimates,
page-level merge · P3 images-to-pdf, pdf-to-images (heavy queue), convert-images (HEIC/WebP/AVIF/PNG/JPG).

P4 checklist:
- [ ] engine/security.py: protect (pikepdf AES-256, owner/user pw, permissions) and unlock (needs the password)
- [ ] engine/stamp.py: watermark (text, opacity, angle, size) and page numbers (position, format "{n} / {total}")
      via a reportlab overlay + pikepdf add_overlay; vector only, so no quality loss
- [ ] engine/ocr.py: OCRmyPDF ind+eng, --skip-text, heavy queue, refuse > policy.max_ocr_pages
- [ ] passwords: send only in the options at POST /start, never store them in jobs.options and never log them
- [ ] tests: protect→unlock round trip pixel-identical; OCR output has searchable text

## Next phase
P5 hardening + go-live: rate limits, egress test, Postgres backup (metadata), prod OAuth, DNS, README runbook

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
- 2026-12-18 Inputs are stored as in/NNN_<original stem>.<real ext>; outputs that keep the stem get the original
  name back inside ZIPs (duplicates get -N). Images→PDF passes JPEG/PNG/TIFF/GIF to img2pdf untouched; HEIC/WebP/AVIF
  → JPEG Q95, alpha → flattened PNG. convert-images drops EXIF/GPS unless asked (keeps the ICC profile)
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
- Option elements: radios/selects with data-number send numbers; checkboxes send booleans; disabled fieldsets are skipped.
- Debian 13: libvips42t64, libmagic1t64 (now in the base image for web too).
- The repo is in OneDrive: the venv lives at /opt/venv inside images. Push to a remote. Dev machine is arm64.
