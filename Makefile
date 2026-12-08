.PHONY: compose-up compose-app compose-infra compose-down compose-ps compose-logs ingest eval test backend frontend install-backend install-backend-dev install-frontend health restart-backend

APP_ROOT := $(CURDIR)
BACKEND  := $(APP_ROOT)/backend
FRONTEND := $(APP_ROOT)/frontend
# Prefer docker in PATH; fall back to sudo docker (common on fresh cloud VMs)
DOCKER  ?= $(shell docker info >/dev/null 2>&1 && echo docker || echo "sudo docker")

# Infra only (Qdrant + Redis + Postgres) — no AWS required
compose-up:
	@bash $(APP_ROOT)/scripts/fix-docker-net.sh || true
	$(DOCKER) compose up -d
	@echo "Waiting for healthy services..."
	@for i in 1 2 3 4 5 6 7 8 9 10 11 12; do \
	  $(DOCKER) compose ps --format json 2>/dev/null | grep -q '"Health":"healthy"' && break; \
	  sleep 2; \
	done
	@$(MAKE) compose-ps

# Infra only — use with host `make backend` / `make frontend` if Docker pip builds time out
compose-infra:
	@bash $(APP_ROOT)/scripts/fix-docker-net.sh || true
	$(DOCKER) compose up -d
	@$(MAKE) compose-ps

# Infra + backend + frontend containers (AWS optional; add keys to .env later)
compose-app:
	@bash $(APP_ROOT)/scripts/fix-docker-net.sh || true
	@test -f $(APP_ROOT)/.env || cp $(APP_ROOT)/.env.example $(APP_ROOT)/.env
	$(DOCKER) compose --profile app up -d --build
	@$(MAKE) compose-ps

compose-down:
	$(DOCKER) compose --profile app down

compose-ps:
	$(DOCKER) compose --profile app ps

compose-logs:
	$(DOCKER) compose --profile app logs -f --tail=100

health:
	@curl -sf http://localhost:6333/readyz >/dev/null && echo "qdrant: ok" || echo "qdrant: DOWN"
	@redis-cli -u $${REDIS_URL:-redis://localhost:6379/0} ping 2>/dev/null | grep -q PONG && echo "redis: ok" || ($(DOCKER) compose exec -T redis redis-cli ping 2>/dev/null | grep -q PONG && echo "redis: ok" || echo "redis: DOWN")
	@$(DOCKER) compose exec -T postgres pg_isready -U wiley -d wiley_voice_desk >/dev/null 2>&1 && echo "postgres: ok" || echo "postgres: DOWN"
	@curl -sf http://localhost:8000/health >/dev/null && echo "backend: ok" || echo "backend: not running (use make compose-app or make backend)"
	@curl -sf http://localhost:8080/ >/dev/null && echo "frontend: ok" || echo "frontend: not running (use make compose-app or make frontend)"

install-backend:
	cd $(BACKEND) && python3 -m venv .venv && . .venv/bin/activate && pip install -U pip && pip install -r requirements.txt

# Adds pytest on top of an existing backend venv (run install-backend first)
install-backend-dev:
	cd $(BACKEND) && . .venv/bin/activate && pip install -r requirements-dev.txt

install-frontend:
	cd $(FRONTEND) && npm install

ingest:
	cd $(BACKEND) && . .venv/bin/activate && python -m app.ingest.cli --kb-dir $(APP_ROOT)/data/kb

# Retrieval quality check against live Qdrant + Titan (needs AWS + make ingest)
eval:
	cd $(BACKEND) && . .venv/bin/activate && python $(APP_ROOT)/scripts/eval_retrieval.py

# Unit tests (no AWS / Docker needed)
test:
	cd $(BACKEND) && . .venv/bin/activate && python -m pytest

# Recreate backend container so it reloads .env (AWS keys, model ids)
restart-backend:
	@bash $(APP_ROOT)/scripts/fix-docker-net.sh || true
	$(DOCKER) compose --profile app up -d --force-recreate --no-deps backend
	@sleep 3
	@curl -sf http://localhost:8000/health | python3 -m json.tool || true

backend:
	cd $(BACKEND) && . .venv/bin/activate && uvicorn app.main:app --host $${BACKEND_HOST:-0.0.0.0} --port $${BACKEND_PORT:-8000} --reload

frontend:
	cd $(FRONTEND) && npm run dev -- --host 0.0.0.0 --port 5173
