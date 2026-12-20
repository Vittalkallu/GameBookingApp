# CourtBook developer commands. Run `make help`.
# NATIVE=1 uses a natively installed PostgreSQL + Mailpit instead of Docker/Colima.

SHELL := /bin/bash
COMPOSE := docker compose -f infra/docker-compose.yml --env-file .env
CONTAINERS := docker compose -f infra/compose.containers.yml --env-file .env
OS := ./scripts/openshift.sh
BE := cd backend &&
FE := cd frontend &&

.DEFAULT_GOAL := help
.PHONY: help env install dev up down services-logs migrate migration seed create-owner \
        openapi lint fmt typecheck test test-backend test-frontend check e2e e2e-install \
        backup restore backup-verify icons clean \
        containers-up containers-down containers-smoke \
        os-deploy os-build os-status os-url os-seed os-owner os-mail os-smoke os-logs \
        os-backup os-restore os-stop os-start os-destroy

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

# --- Production images (Docker/Colima, run like OpenShift runs them) ---

containers-up: env ## Build the images and run the full stack from them: http://localhost:8080
	$(CONTAINERS) up -d --build --wait
	@echo "  App http://localhost:8080 · Mail http://localhost:8026"

containers-down: ## Stop the container stack (V=1 also deletes its data)
	$(CONTAINERS) down $(if $(V),-v,)

containers-smoke: ## Smoke-test the local container stack
	python3 scripts/smoke.py http://localhost:8080 --mailpit http://localhost:8026

# --- OpenShift (current `oc login` + `oc project`; see README "Deploying to OpenShift") ---

os-deploy: ## Deploy/update on OpenShift: secrets, resources, in-cluster builds, rollout
	@$(OS) deploy

os-build: ## Rebuild images from your working tree: make os-build [WHICH=api|web]
	@$(OS) build $(or $(WHICH),all)

os-status: ## Pods, builds, volumes and the public URL
	@$(OS) status

os-url: ## Print the public URL
	@$(OS) url

os-seed: ## Load demo data on OpenShift (random password, printed once)
	@$(OS) seed

os-owner: ## Create the platform owner: make os-owner EMAIL=you@x.com NAME="Your Name"
	@$(OS) owner "$(EMAIL)" "$(NAME)"

os-mail: ## Open the cluster's Mailpit inbox at http://localhost:8025
	@$(OS) mail

os-smoke: ## End-to-end smoke test against the public URL
	@$(OS) smoke

os-logs: ## Follow logs: make os-logs [C=api|web|db|mailpit]
	@$(OS) logs $(or $(C),api)

os-backup: ## Dump the cluster database to backups/
	@$(OS) backup

os-restore: ## Restore a dump into the cluster: make os-restore FILE=backups/x.dump
	@$(OS) restore "$(FILE)"

os-stop: ## Scale everything to zero (data kept)
	@$(OS) stop

os-start: ## Scale everything back up
	@$(OS) start

os-destroy: ## Delete CourtBook and all its data from the project (asks first)
	@$(OS) destroy
