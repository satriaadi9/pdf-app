# State (overwrite, don't append; keep under 50 lines)

## Current phase: live (deployed 2026-12-19 at https://pdf.sift-uc.id)
Prod: Cloudflare → campus gateway → Nginx Proxy Manager (proxy host → http://pdf-app:8080) → this stack
via compose.npm.yml on network proxy-network. Server .env: APP_ENV=prod, SITE_ADDRESS=:8080,
FORWARDED_ALLOW_IPS = private ranges + the gateway + Cloudflare ranges. Update: git pull && make up.
Open items:
- [ ] Google Console: redirect URI https://pdf.sift-uc.id/auth/callback; Internal consent screen if allowed
- [ ] Admin → Settings: max file size ≤ 95 MB (Cloudflare free plan caps a request at 100 MB)
- [ ] off-server copy of backups/ · restore drill on the server · origin firewall: Cloudflare-only
P5 delivered: rate limits, HSTS/COOP/CORP, timeouts, log rotation, memory caps, daily backups + restore,
`make egress`, README runbook. Renamed to PDF Tools (compose project pdf-app). Repo is public on GitHub.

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
- 2026-12-18 Rate limits in memory, not Redis: one web process; login per IP is generous (campus NAT)
- 2026-12-19 Behind NPM, not our Caddy TLS: Caddy stays as the internal edge (body limit, log filter)
- 2026-12-18 Office→PDF out of scope; PyMuPDF avoided (AGPL)

## Open questions
- App domain · campus IT: Internal consent screen? · server specs (see the go-live list)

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
- Public repo: never commit server IPs or hostnames of the origin (Cloudflare hides it).
- Dev backups/ sits inside OneDrive (gitignored but synced). Prod servers keep it outside OneDrive.
- The repo is in OneDrive: the venv lives at /opt/venv inside images. Push to a remote. Dev machine is arm64.
