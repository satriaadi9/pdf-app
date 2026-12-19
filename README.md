# PDF Tools

Self-hosted PDF and image tools for a university: compress, merge, organize, split, image ↔ PDF,
image conversion (HEIC), protect/unlock, watermark, page numbers and OCR.

- Files are processed on this server only. Google is used for sign-in and receives no files.
- Uploads and results are deleted automatically, 60 minutes after upload by default.
- Only Google accounts in `ALLOWED_DOMAINS` can sign in (for example `ciputra.ac.id,student.ciputra.ac.id`).
- The superadmin (`SUPERADMIN_EMAIL`) can block accounts, promote admins and change limits.

This file is the operations runbook. Design notes are in `docs/PLAN.md`, and conventions for contributors are in `CLAUDE.md`.

## Requirements

- Linux server with Docker Engine 24+ and the Compose plugin (`docker compose version`).
- Recommended: 4 CPU cores, 8 GB RAM and 40 GB disk. The workers can use up to 2 CPU/2 GB (fast) and
  2 CPU/4 GB (heavy); change this in `.env`.
- A DNS name such as `pdf.example.ac.id`, pointing at the server.
- Ports 80 and 443 (TCP, plus UDP 443 for HTTP/3) open from the internet. Caddy needs port 80 to get
  and renew the Let's Encrypt certificate.
- Outbound HTTPS from the server for Let's Encrypt, Google sign-in and image builds.

## 1. Google OAuth client

In Google Cloud Console, use a project under the university's Workspace organisation:

1. Under **OAuth consent screen**, choose User type **Internal** if campus IT allows it. Google then also refuses
   accounts outside the organisation. External works too, because the app checks the domain itself.
2. Under **Credentials → Create OAuth client ID**, choose type **Web application**.
   - Authorised redirect URI: `https://pdf.example.ac.id/auth/callback` (your `PUBLIC_URL` + `/auth/callback`).
3. Copy the client ID and secret into `.env` (step 2).

The only scopes the app asks for are `openid email profile`.

## 2. Install

```sh
git clone https://github.com/satriaadi9/pdf-app.git && cd pdf-app
make env                       # writes .env with random POSTGRES_PASSWORD and SESSION_SECRET
```

Edit `.env` for production:

```ini
# delete the COMPOSE_FILE line (it loads the dev overrides)
APP_ENV=prod
SITE_ADDRESS=pdf.example.ac.id
PUBLIC_URL=https://pdf.example.ac.id
HTTP_PORT=80
HTTPS_PORT=443
SUPERADMIN_EMAIL=superadmin@ciputra.ac.id
GOOGLE_CLIENT_ID=...
GOOGLE_CLIENT_SECRET=...
```

Then:

```sh
chmod 600 .env
mkdir -p backups && sudo chown 70:70 backups   # the backup container runs as uid 70
make up                                        # builds images, runs migrations, starts everything
make ps                                        # every service "Up"; web "healthy"
make ping                                      # both queues answer "pong"
make egress                                    # workers, db and redis have no internet; web reaches Google
```

Open `https://pdf.example.ac.id` and sign in with the superadmin account. In prod the app refuses to start
if `SESSION_SECRET` is short, the Google credentials are missing or `PUBLIC_URL` isn't https.

### Behind Nginx Proxy Manager (or another proxy that owns ports 80/443)

The proxy terminates TLS, and this stack's Caddy publishes no ports. Instead it joins the proxy's Docker
network as host `pdf-app`, listening on port 8080. In `.env`:

```ini
COMPOSE_FILE=docker-compose.yml:compose.npm.yml
PROXY_NETWORK=proxy-network          # docker inspect <npm container> shows its network
SITE_ADDRESS=:8080
PUBLIC_URL=https://pdf.example.ac.id
# behind Cloudflare too: add Cloudflare's ranges so rate limits see real client IPs
FORWARDED_ALLOW_IPS=127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,<cloudflare ranges>
```

In Nginx Proxy Manager, add a Proxy Host for the domain that forwards to `http://pdf-app:8080`, with
"Block Common Exploits" and "Websockets" off. Under SSL, request a certificate with "Force SSL" and HTTP/2 on.
Under Advanced, add:

```nginx
client_max_body_size 320m;
proxy_request_buffering off;
proxy_read_timeout 600s;
proxy_send_timeout 600s;
```

On Cloudflare's free plan a single upload can be at most 100 MB, so keep the per-file limit (Admin →
Settings) below that, for example 95 MB.

## 3. Day-to-day

| Task | Command / place |
|---|---|
| Logs | `make logs`, or `docker compose logs -f web worker-heavy`. Logs never contain file names or passwords. Docker rotates them (5 × 10 MB per service). |
| Retention, size limits, quotas, OCR page limit | Admin → Settings (superadmin). This takes effect at once. |
| Block / unblock someone | Admin → Users. Blocking signs the person out and deletes their files. |
| Promote an admin | Admin → Users → role (superadmin only). |
| Audit trail | Admin → Audit log. Every admin action is listed. |
| Check health | `curl -s https://pdf.example.ac.id/healthz` returns `{"db":"ok","redis":"ok"}`. |

## 4. Updates

```sh
git pull
make up          # rebuilds changed images; migrations run before web starts
make ping && make egress
```

Jobs that are running during a restart are marked failed ("Processing was interrupted"). Queued jobs are
started again. To avoid losing work, update outside teaching hours.

## 5. Backups and restore

The `backup` service runs `pg_dump` daily into `BACKUP_DIR` (default `./backups`) and keeps
`BACKUP_KEEP_DAYS` (default 14) days of dumps.

- **What's backed up:** users, roles and blocks, the audit log, settings, and job records (tool, sizes and times).
- **What isn't:** uploaded or result files, which are temporary by design.

```sh
make backup                                       # take one now
make restore f=backups/pdf-app-20261218T020000Z.dump   # stops the app, restores, starts it again
```

Copy `backups/` to another machine regularly, for example with a nightly `rsync` pulled from the backup
host. A backup kept on the same disk doesn't survive a disk failure. Practise a restore after setting up
a new server.

## 6. Secrets and accounts

- **SESSION_SECRET:** set a new random value (`openssl rand -hex 32`), then run `make up`. Everyone is signed out.
- **POSTGRES_PASSWORD:** Postgres reads this only when the volume is first created. To change it:
  ```sh
  docker compose exec postgres psql -U app -d app -c "ALTER USER app PASSWORD '<new hex>'"
  # then put the same value in .env and run: make up
  ```
- **Google client secret:** create a new secret in Cloud Console, update `.env`, run `make up`, then delete the old one.
- **Change the superadmin:** set `SUPERADMIN_EMAIL` to the new address (it must be in `ALLOWED_DOMAINS`)
  and run `make up`. The new account becomes superadmin when it signs in, and the old one becomes a
  plain user at the same moment. There is only ever one superadmin.
- **Allow another domain:** add it to `ALLOWED_DOMAINS` (comma-separated) and run `make up`.

## 7. Troubleshooting

| Symptom | Check |
|---|---|
| Browser certificate error | DNS points at this server; ports 80/443 are reachable from outside; `docker compose logs caddy`. |
| "Sign-in failed" | The redirect URI in Google Console matches `PUBLIC_URL/auth/callback` exactly; the server clock is correct. |
| "Sign in with your university Google account" | The account's domain isn't in `ALLOWED_DOMAINS`, or Google didn't mark the email as verified. |
| Jobs stay "Queued" | `make ping`; `docker compose logs worker-fast worker-heavy`; `docker compose restart worker-heavy`. |
| Jobs fail with "took too long" | The per-tool timeouts are in `app/jobs/tools.py`. Large OCR jobs can be split first. |
| "Too many requests" | Rate limits: 120 new jobs per hour per user, 200 sign-ins per 10 min per IP (`app/ratelimit.py`). |
| Disk filling up | `docker system df`; the jobs volume is purged every minute; old images go with `docker image prune`. |

## Development

The dev machine needs Docker only. `make env`, keep the `COMPOSE_FILE` line, `make up`, then open
http://localhost:8080. `make test`, `make lint`, `make fmt`. See `CLAUDE.md`.

## Copyright

© 2026 [satriaadi9](https://github.com/satriaadi9). All rights reserved.
