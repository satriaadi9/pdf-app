# State (overwrite, don't append; keep under 50 lines)

## Current phase: P1 Auth + RBAC (next)
P0 done 2026-12-18: stack up, /healthz 200, both queues answer ping, 18 tests pass, lint clean,
workers have no egress, read-only rootfs, uid 10001.

P1 checklist:
- [ ] models: users (role, status), audit_log, settings + first migration
- [ ] auth/google.py: Authlib OIDC, login gate (rules 6–7 in CLAUDE.md), first-login provisioning
- [ ] session middleware (signed cookie, 12 h), per-request user reload, CSRF header
- [ ] auth/rbac.py Perm matrix + `require_perm`; admin users page (block/unblock, promote/demote)
- [ ] base template + vendored htmx/alpine-csp; login page
- [ ] tests for every RBAC rule in docs/PLAN.md §3

## Next phases
P2 jobs+compress/merge/organize/split+purge → P3 conversions → P4 protect/stamp/OCR → P5 hardening+go-live

## Decisions
- 2026-12-18 Superadmin superadmin@ciputra.ac.id (`SUPERADMIN_EMAIL`)
- 2026-12-18 `ALLOWED_DOMAINS=ciputra.ac.id,student.ciputra.ac.id` (exact match per domain)
- 2026-12-18 Retention 60 min default; hosting is a campus server with a public domain behind Caddy
- 2026-12-18 Office→PDF out of scope; PyMuPDF avoided (AGPL)
- 2026-12-18 Redis runs without persistence (privacy). Jobs stuck in `queued` after a restart get re-enqueued from the DB in P2
- 2026-12-18 The migrate service runs `alembic upgrade head` before web and the workers start

## Open questions
- App domain name (Caddyfile `SITE_ADDRESS` + OAuth redirect URI)
- Will UC IT allow an "Internal" OAuth consent screen? Is student.ciputra.ac.id in the same Workspace org?
- Server specs (CPU/RAM/disk, arch)

## Gotchas
- The `hd` claim may hold the primary Workspace domain for students on a secondary domain. Check `hd` and the
  email domain against ALLOWED_DOMAINS separately; don't require them to be equal. Send the auth hint as
  `hd=*` because there are 2 domains.
- Debian 13 package names: libvips42t64, libmagic1t64. HEIC needs libheif-plugin-libde265; AVIF
  needs aomdec/aomenc (all in the worker image, covered by tests/test_toolchain.py).
- Caddy log filter: `request>uri query` needs a param name, so the query is stripped with `regexp`.
- arq WorkerSettings `functions` must be a tuple (ruff RUF012).
- Starlette warns that httpx is deprecated in TestClient (wants httpx2). Harmless for now.
- The repo is in OneDrive: the venv lives at /opt/venv inside images, never in the repo. `.git` in OneDrive can
  corrupt if two machines edit at once, so push to a remote and don't rely on the sync.
- Dev machine is arm64; build on the server (or buildx --platform linux/amd64) for x86_64.
