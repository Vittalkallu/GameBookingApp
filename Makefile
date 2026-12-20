# CourtBook developer commands. Run `make help`.
# NATIVE=1 uses a natively installed PostgreSQL + Mailpit instead of Docker/Colima.

SHELL := /bin/bash
COMPOSE := docker compose -f infra/docker-compose.yml --env-file .env
BE := cd backend &&
FE := cd frontend &&

.DEFAULT_GOAL := help
.PHONY: help env install dev up down services-logs migrate migration seed create-owner \
        openapi lint fmt typecheck test test-backend test-frontend check e2e e2e-install \
        backup restore backup-verify icons clean

help: ## Show this help
	@grep -E '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

env: ## Create .env with generated secrets (never overwrites)
	@python3 scripts/init_env.py

install: env ## Install backend + frontend dependencies
	$(BE) uv sync
	$(FE) npm ci

dev: ## Start everything: Postgres, Mailpit, migrations, API (:8000), web (:5173)
	@./scripts/dev.sh

up: env ## Start Postgres + Mailpit containers
	$(COMPOSE) up -d --wait

down: ## Stop Postgres + Mailpit containers (data is kept)
	$(COMPOSE) down

services-logs: ## Tail Postgres + Mailpit logs
	$(COMPOSE) logs -f

migrate: ## Apply database migrations
	$(BE) uv run alembic upgrade head

migration: ## Create a migration: make migration m="add courts"
	$(BE) uv run alembic revision --autogenerate -m "$(m)"

seed: migrate ## Load demo data (dev only, idempotent)
	$(BE) uv run python -m app.seed

create-owner: ## Create the platform owner: make create-owner EMAIL=you@x.com NAME="Your Name"
	$(BE) uv run python -m app.cli create-owner --email "$(EMAIL)" --name "$(NAME)"

openapi: ## Export OpenAPI schema and regenerate frontend API types
	$(BE) uv run python -m app.cli export-openapi --out openapi.json
	$(FE) npm run gen:api

lint: ## Lint + format check (Ruff, ESLint, Prettier)
	$(BE) uv run ruff check app tests migrations && uv run ruff format --check app tests migrations
	$(FE) npm run lint && npm run format:check

fmt: ## Auto-format all code
	$(BE) uv run ruff format app tests migrations && uv run ruff check --fix app tests migrations
	$(FE) npm run format

typecheck: ## mypy (strict) + tsc
	$(BE) uv run mypy app
	$(FE) npm run typecheck

test-backend: ## Backend tests (needs Postgres running)
	$(BE) uv run pytest

test-frontend: ## Frontend unit tests
	$(FE) npm test

test: test-backend test-frontend ## All unit + integration tests

check: lint typecheck test ## Everything CI runs: lint, type check, tests
	@echo "✔ make check passed"

e2e-install: ## Install Playwright + Chromium (one-time, ~150 MB download)
	cd e2e && npm ci && npx playwright install chromium

e2e: ## End-to-end tests (starts API + web app if not already running)
	cd e2e && npx playwright test

backup: ## Dump the database to backups/
	@./scripts/backup.sh

restore: ## Restore a dump: make restore FILE=backups/x.dump
	@./scripts/restore.sh "$(FILE)"

backup-verify: ## Back up, restore into a scratch DB, compare row counts
	@./scripts/backup_verify.sh

icons: ## Regenerate PWA icons
	$(BE) uv run python ../scripts/make_icons.py

clean: ## Remove caches and build output (keeps data and .env)
	rm -rf backend/.pytest_cache backend/.mypy_cache backend/.ruff_cache frontend/dist frontend/dev-dist
