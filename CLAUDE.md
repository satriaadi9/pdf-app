# PDF Tools

Self-hosted PDF/image toolkit for university staff and students. Files never leave the server and are auto-deleted (default 60 min).
Full design: `docs/PLAN.md` (read only when a task needs architecture detail). Current state: `MEMORY.md`.

## Stack
Python 3.13 + uv · FastAPI · Jinja2 + HTMX + Alpine (CSP build) · Postgres 17 + SQLAlchemy 2 async + Alembic
Redis 7 + arq (queues: `fast`, `heavy`) · Authlib Google OIDC · Caddy 2 · Docker Compose
Engines: pikepdf (structure, lossless, encrypt) · Ghostscript (image compression) · pypdfium2 (render)
img2pdf (img→pdf) · pyvips (images, HEIC) · reportlab (overlays) · OCRmyPDF/Tesseract ind+eng · python-magic

## Commands (everything runs in Docker; the host has no uv or py3.13)
- `make env` once, then `make up` / `make down` / `make logs`. Dev URL: http://localhost:8080
- `make test` (ARGS="-k x") and `make lint` / `make fmt` run in the `dev` container (worker image + dev deps)
- `make ping` checks both queues · `make egress` checks network isolation · `make lock` after editing deps
- `make backup` / `make restore f=...`: metadata pg_dump (service `backup`, daily). Ops runbook: `README.md`
- `make migrate m="msg"` then `make upgrade`. The `migrate` service also runs before web on every `up`
- `.env` `COMPOSE_FILE` adds `compose.dev.yml` (reload, bind mounts, `dev` service). Prod `.env` leaves it out

## Layout
- `app/engine/`: pure functions `(inputs: list[Path], opts, out_dir: Path) -> list[Path]`; options in `options.py`
  (pure pydantic, web imports it). `run.py` is the subprocess entry; register new tools in `run.TOOLS`
- `app/auth/`: `google.py` (OIDC, domain gate), `deps.py` (`current_user`, `require_perm`), `rbac.py` (Role, Perm, matrix)
- `app/jobs/`: `tools.py` (registry: queue, accepts, limits, timeout), `service.py` (create/upload/start/delete),
  `runner.py` (worker: engine subprocess, finalize, recover), `purge.py`, `storage.py` · `app/admin/`: users, settings, audit
- Job flow: POST /jobs → PUT /jobs/{id}/files/{n} (raw body, streamed) → POST /jobs/{id}/start → worker `run_job`
- `app/worker.py`: arq `FastWorker`/`HeavyWorker` (queue names in `app/queues.py`) · `app/cli.py`: ops commands
- `app/config.py`: `get_settings()` · `app/db.py`: engine, `get_session` · `app/models.py`: all tables
- `app/policy.py`: superadmin-editable limits (`load_policy`) · `app/security.py`: CSRF, CSP, HSTS (prod)
- `app/ratelimit.py`: in-process limits as route dependencies (web runs one process; keep it that way)
- `app/templating.py`: `templates` with `user`/`csrf_token` injected · `app/static/js/app.js` sets the CSRF header for htmx
- `tests/conftest.py`: `login(client, mock_google, email)` signs in via the real callback with mocked Google claims;
  `enqueued` fixture captures jobs (call `run_job({}, id)` yourself) · `tests/samples.py` generates PDFs

## Hard rules
1. `app/engine/` imports nothing from web, db, auth or jobs. Engine errors raise `EngineError(user_message)`.
2. Never log file names, file contents or passwords. Log only job_id, tool, byte sizes and duration.
   Paths hold no user text (`in/000.pdf`; names in `names.json`). Passwords are `Tool.secret_fields`:
   sent only at POST /start, held in Redis by `jobs/vault.py` (read once), never in Postgres.
3. No external resources in the frontend: no CDN, fonts or analytics. Vendor everything into `static/vendor/`.
   Plain outbound links (the footer's GitHub credit) are fine: they load nothing.
4. Permission checks go only through `require_perm(Perm.X)`. Never compare roles inline in routers.
5. Nobody, superadmin included, can read another user's files. Job lookups always filter by `user_id`, and a miss returns 404, not 403.
6. `SUPERADMIN_EMAIL` (set in .env only; never write the real address into the public repo) is forced to superadmin at login and cannot be blocked or demoted. No other superadmin can exist.
7. The login gate checks `email_verified`, the `hd` claim and the email suffix against `ALLOWED_DOMAINS`. The `hd` request param is only a hint.
8. Every admin mutation writes an `audit_log` row in the same transaction.
9. Compress never returns a file larger than its input; if the result is not smaller, return the original. Ghostscript always runs with `-dSAFER`, and every subprocess has a timeout.
10. Every engine function has a test. Lossless paths are checked to be pixel-identical with pypdfium2.
11. Workers sit on the `internal` network only (no egress). Do not add network calls to workers.
12. Validate uploads with libmagic, never by extension. Size and count limits come from `load_policy()`.
13. No inline `<script>`, `<style>`, `style=` or `hx-on`: the CSP forbids them. Put JS in `static/js/`.
    Reference assets as `{{ static('js/x.js') }}` (content-hashed URL): Cloudflare caches /static for hours.
14. Mutations are POST through htmx so the CSRF header gets sent. Plain `<form method=post>` will get a 403.

## Style
- Type hints everywhere, small functions, no speculative abstractions, no comments restating code.
- UI text is plain English. Keep it short, with no marketing tone.
- At the end of each phase, overwrite `MEMORY.md` (keep it under 50 lines; it is not a changelog).
