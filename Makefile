DC := docker compose
UV_IMAGE := ghcr.io/astral-sh/uv:0.14-python3.13-trixie-slim

.PHONY: help env lock build up down logs ps test lint fmt migrate upgrade ping shell backup restore egress

help:
	@grep -E '^[a-z]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-9s %s\n", $$1, $$2}'

env: ## create .env from .env.example with random secrets
	@test ! -f .env || { echo ".env already exists"; exit 1; }
	@sed -e "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$$(openssl rand -hex 24)/" \
	     -e "s/^SESSION_SECRET=.*/SESSION_SECRET=$$(openssl rand -hex 32)/" .env.example > .env
	@echo "wrote .env"

lock: ## update uv.lock (runs uv in a container)
	docker run --rm -v "$(CURDIR)":/srv -w /srv -e UV_PROJECT_ENVIRONMENT=/tmp/venv $(UV_IMAGE) uv lock

build: ## build all images
	$(DC) build
	$(DC) --profile tools build dev

up: ## start the stack
	$(DC) up -d --build

down: ## stop the stack
	$(DC) down

logs: ## follow logs
	$(DC) logs -f --tail=100

ps: ## list services
	$(DC) ps

test: ## run pytest in the dev container (ARGS="-k name")
	$(DC) run --rm --build dev pytest -q -p no:cacheprovider $(ARGS)

lint: ## ruff check + format check
	$(DC) run --rm dev sh -c "ruff check . && ruff format --check ."

fmt: ## ruff autofix + format
	$(DC) run --rm dev sh -c "ruff check --fix . && ruff format ."

migrate: ## new alembic revision: make migrate m="add users"
	$(DC) run --rm dev alembic revision --autogenerate -m "$(m)"

upgrade: ## apply migrations
	$(DC) run --rm migrate

ping: ## check both worker queues answer
	$(DC) exec web python -m app.cli ping

shell: ## bash in the dev container
	$(DC) run --rm dev bash

backup: ## metadata backup now, into BACKUP_DIR (the backup service also runs daily)
	$(DC) exec backup sh -c 'umask 077 && pg_dump -h postgres -U app -d app -Fc -Z 6 -f /backups/pdf-app-manual-$$(date -u +%Y%m%dT%H%M%SZ).dump && ls -l /backups | tail -3'

restore: ## restore a backup: make restore f=backups/pdf-app-....dump (stops the app meanwhile)
	@test -f "$(f)" || { echo "usage: make restore f=backups/<file>.dump"; exit 1; }
	$(DC) stop caddy web worker-fast worker-heavy backup
	$(DC) exec -T postgres pg_restore -U app -d app --clean --if-exists --no-owner --single-transaction < "$(f)"
	$(DC) up -d

egress: ## check that workers/db/redis have no internet and web reaches Google
	./deploy/check-egress.sh
