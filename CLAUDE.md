# UC PDF Tools

Self-hosted PDF/image toolkit for Universitas Ciputra staff. Files never leave the server and are auto-deleted (default 60 min).
Full design: `docs/PLAN.md` (read only when a task needs architecture detail). Current state: `MEMORY.md`.

## Stack
Python 3.13 + uv · FastAPI · Jinja2 + HTMX + Alpine (CSP build) · Postgres 17 + SQLAlchemy 2 async + Alembic
Redis 7 + arq (queues: `fast`, `heavy`) · Authlib Google OIDC · Caddy 2 · Docker Compose
Engines: pikepdf (structure, lossless, encrypt) · Ghostscript (image compression) · pypdfium2 (render)
img2pdf (img→pdf) · pyvips (images, HEIC) · reportlab (overlays) · OCRmyPDF/Tesseract ind+eng · python-magic

## Commands (everything runs in Docker; the host has no uv or py3.13)
- `make env` once, then `make up` / `make down` / `make logs`. Dev URL: http://localhost:8080
- `make test` (ARGS="-k x") and `make lint` / `make fmt` run in the `dev` container (worker image + dev deps)
- `make ping` checks both queues · `make lock` after editing pyproject deps
- `make migrate m="msg"` then `make upgrade`. The `migrate` service also runs before web on every `up`
- `.env` `COMPOSE_FILE` adds `compose.dev.yml` (reload, bind mounts, `dev` service). Prod `.env` leaves it out

## Layout
- `app/engine/`: pure functions `(inputs: list[Path], opts, out_dir: Path) -> list[Path]`
- `app/auth/`: `google.py` (OIDC, domain gate), `deps.py` (`current_user`, `require_perm`), `rbac.py` (Role, Perm, matrix)
- `app/jobs/`: upload, enqueue, status, download, purge · `app/admin/`: users, settings, audit
- `app/worker.py`: arq `FastWorker`/`HeavyWorker` (queue names in `app/queues.py`) · `app/cli.py`: ops commands
- `app/config.py`: `get_settings()` · `app/db.py`: engine, `get_session` · `app/models.py`: `Base`
- `app/templates/`, `app/static/vendor/` (vendored JS only)
- `tests/`: fixtures are generated in `conftest.py`; no binary fixtures committed

## Hard rules
1. `app/engine/` imports nothing from web, db, auth or jobs. Engine errors raise `EngineError(user_message)`.
2. Never log file names, file contents or passwords. Log only job_id, tool, byte sizes and duration.
3. No external URLs in the frontend: no CDN, fonts or analytics. Vendor everything into `static/vendor/`.
4. Permission checks go only through `require_perm(Perm.X)`. Never compare roles inline in routers.
5. Nobody, superadmin included, can read another user's files. Job lookups always filter by `user_id`, and a miss returns 404, not 403.
6. `SUPERADMIN_EMAIL` is forced to superadmin at login and cannot be blocked or demoted. No other superadmin can exist.
7. The login gate checks `email_verified`, the `hd` claim and the email suffix against `ALLOWED_DOMAINS`. The `hd` request param is only a hint.
8. Every admin mutation writes an `audit_log` row in the same transaction.
9. Compress never returns a file larger than its input; if the result is not smaller, return the original. Ghostscript always runs with `-dSAFER`, and every subprocess has a timeout.
10. Every engine function has a test. Lossless paths are checked to be pixel-identical with pypdfium2.
11. Workers sit on the `internal` network only (no egress). Do not add network calls to workers.
12. Validate uploads with libmagic, never by extension. Size and count limits come from the `settings` table.

## Style
- Type hints everywhere, small functions, no speculative abstractions, no comments restating code.
- UI text is plain English. Keep it short, with no marketing tone.
- At the end of each phase, overwrite `MEMORY.md` (keep it under 50 lines; it is not a changelog).
