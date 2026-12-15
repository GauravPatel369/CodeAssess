# CodeAssess microservices: common tasks.
#   make help    lists everything
#
# The whole system runs in Docker Compose (8 services, their workers,
# Postgres, RabbitMQ and the NGINX gateway). Python tooling for tests and lint
# runs from one dev virtualenv at .venv with every package installed editable.

COMPOSE  := docker compose -f infra/docker-compose.yml
VENV     := .venv/bin
PY       := $(VENV)/python
SERVICES := auth question submission execution assessment rating ai room

.DEFAULT_GOAL := help
.PHONY: help keys up down build restart ps logs log seed reseed smoke \
        dev-install test test-unit test-sandbox lint fmt check \
        images reap doctor clean nuke

help:  ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

# ------------------------------------------------------------------- system --

keys:  ## Generate the JWT key pair (once)
	$(PY) scripts/generate_keys.py

up: keys  ## Build and start everything
	$(COMPOSE) up -d --build
	@echo "gateway: http://localhost:8080   rabbitmq: http://localhost:15672"

down:  ## Stop everything (data is kept)
	$(COMPOSE) down

build:  ## Rebuild the service images
	$(COMPOSE) build

restart: down up  ## Restart everything

ps:  ## What is running
	@$(COMPOSE) ps --format 'table {{.Name}}\t{{.Status}}'
	@echo "--- sandbox containers ---"
	@docker ps --filter label=codeassess.sandbox=1 --format 'table {{.Names}}\t{{.Status}}'

logs:  ## Tail every container
	$(COMPOSE) logs -f --tail=30

log:  ## Tail one service: make log s=submission-grader
	$(COMPOSE) logs -f --tail=100 $(s)

# ------------------------------------------------------------------- data --

seed:  ## Demo accounts (auth) + question bank (question)
	$(COMPOSE) exec auth python -m auth_service.scripts.seed
	$(COMPOSE) exec question python -m question_service.scripts.seed

reseed:  ## Wipe and reload the seeded data
	$(COMPOSE) exec auth python -m auth_service.scripts.seed --reset
	$(COMPOSE) exec question python -m question_service.scripts.seed --reset

smoke:  ## End-to-end test through the gateway (stack must be up + seeded)
	$(PY) scripts/smoke_test.py

# -------------------------------------------------------------- dev & test --

dev-install:  ## Create .venv with every package installed editable
	python3 -m venv .venv
	$(VENV)/pip install -e libs/common $(foreach s,$(SERVICES),-e services/$(s)[dev]) ruff

test: test-unit  ## All tests that need no infrastructure

test-unit:  ## Each service's unit tests, in its own process
	@for s in common $(SERVICES); do \
		dir=$$( [ $$s = common ] && echo libs/common || echo services/$$s ); \
		[ -d $$dir/tests ] || continue; \
		echo "--- $$s"; (cd $$dir && ../../$(VENV)/pytest -q -m "not sandbox") || exit 1; \
	done

test-sandbox:  ## Real attack cases against real containers (needs Docker)
	cd services/execution && ../../$(VENV)/pytest -m sandbox -q

lint:  ## Check formatting and lint
	$(VENV)/ruff check libs services scripts
	$(VENV)/ruff format --check libs services scripts

fmt:  ## Auto-fix formatting and lint
	$(VENV)/ruff check --fix libs services scripts
	$(VENV)/ruff format libs services scripts

check: lint test-unit  ## What CI runs

# ------------------------------------------------------------------ sandbox --

images:  ## Pre-pull the language images (do this once)
	docker pull python:3.12-alpine
	docker pull node:20-alpine
	docker pull gcc:13
	@echo "pulled. gcc is ~2GB; skip it with SANDBOX_ENABLED_LANGUAGES=python,javascript"

reap:  ## Destroy orphaned sandbox containers
	@docker ps -aq --filter label=codeassess.sandbox=1 | xargs -r docker rm -f
	@echo "orphaned sandbox containers removed"

doctor:  ## Diagnose a broken local setup
	@echo "docker daemon  : $$(docker info >/dev/null 2>&1 && echo reachable || echo UNREACHABLE)"
	@echo "jwt keys       : $$([ -f infra/keys/jwt_public.pem ] && echo present || echo 'MISSING - run make keys')"
	@echo "gateway        : $$(curl -s --max-time 2 localhost:8080/health/live >/dev/null && echo up || echo down)"
	@for p in 8001 8002 8003 8004 8005 8006 8007 8008; do \
		echo "service :$$p  : $$(curl -s --max-time 2 localhost:$$p/health/ready | head -c 120 || echo down)"; done
	@echo "grading queue  : $$(docker exec codeassess-postgres psql -U codeassess -d codeassess_submission -tAc "select count(*) from submissions where status='queued'" 2>/dev/null || echo n/a)"
	@echo "dead letters   : $$(docker exec codeassess-rabbitmq rabbitmqctl -q list_queues name messages 2>/dev/null | grep '\.dead' | tr '\n' ' ' || echo n/a)"

# ------------------------------------------------------------------ cleanup --

clean:  ## Remove caches
	find . -type d \( -name __pycache__ -o -name .pytest_cache -o -name .ruff_cache \) -prune -exec rm -rf {} + 2>/dev/null || true

nuke:  ## Delete containers AND data volumes. Destructive.
	$(COMPOSE) down -v
	@docker ps -aq --filter label=codeassess.sandbox=1 | xargs -r docker rm -f
	@echo "all containers and volumes removed. Run: make up seed"
