# State (overwrite, don't append; keep under 50 lines)

## Current phase: P2 (P1 done 2026-12-18, real Google login confirmed)
P1 delivered: Google OIDC (Authlib) + domain gate, superadmin bootstrap, block/unblock, promote/demote,
audit log, settings page (Policy), CSRF header middleware, CSP/security headers, admin UI.
81 tests pass (mocked Google claims through the real callback), lint clean. /auth/login → Google verified.

P2 checklist (jobs + core PDF):
- [ ] jobs model + migration; storage paths under DATA_DIR/{job_id}/{in,out}
- [ ] upload (stream to disk, libmagic, Policy limits), enqueue fast/heavy, status poll, download, delete
- [ ] purge cron (expired → rm, purged_at, null display_name) + orphan sweep + startup sweep
- [ ] re-enqueue `queued` jobs on worker startup (Redis has no persistence)
- [ ] blocking a user cancels their jobs and purges their files (hook into admin.service.block_user)
- [ ] engine: compress (lossless/high/small), merge, organize (reorder/rotate/delete), split
- [ ] organize UI: vendored pdf.js + SortableJS (thumbnails rendered in the browser)
- [ ] usage stats on admin users page (job counts, bytes saved)
- [ ] tests: engine (pixel-identical lossless, never bigger), user A gets 404 on B's job, purge

## Next phases
P3 conversions → P4 protect/stamp/OCR → P5 hardening + go-live

## Decisions
- 2026-12-18 Superadmin superadmin@ciputra.ac.id; ALLOWED_DOMAINS=ciputra.ac.id,student.ciputra.ac.id
- 2026-12-18 Retention 60 min default; campus server, public domain, Caddy
- 2026-12-18 Office→PDF out of scope; PyMuPDF avoided (AGPL)
- 2026-12-18 Redis without persistence; the migrate service runs before web
- 2026-12-18 Sessions: signed cookie {uid, csrf}, user reloaded every request; 12 h max age
- 2026-12-18 Only one superadmin, enforced by a partial unique index (uq_users_single_superadmin)
- 2026-12-18 Admins can block plain users only. The superadmin can block anyone but self and assigns user/admin roles
- 2026-12-18 httpx2 instead of httpx (Authlib and Starlette deprecate httpx)
- 2026-12-18 No Alpine yet; add the CSP build only when a page needs it

## Open questions
- App domain (SITE_ADDRESS, PUBLIC_URL, plus the redirect URI in Google Console)
- Will UC IT allow an "Internal" consent screen? Is student.ciputra.ac.id in the same Workspace org?
- Server specs (CPU/RAM/disk, arch)

## Gotchas
- `hd` can be the primary domain for secondary-domain accounts, so check `hd` and the email domain against the list separately.
- Tests use the `app_test` DB (dropped and recreated each run), never `app`. Tables are truncated after each test.
- htmx config is in a meta tag in base.html: 422 responses swap (form errors), other 4xx/5xx show a toast.
- Debian 13 names: libvips42t64, libmagic1t64. HEIC/AVIF need the libheif plugins (tests/test_toolchain.py).
- The repo is in OneDrive: the venv lives at /opt/venv inside images. Push to a remote; don't trust OneDrive with `.git`.
- Dev machine is arm64; build on the server for x86_64.
