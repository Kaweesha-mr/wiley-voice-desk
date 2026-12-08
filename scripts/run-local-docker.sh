#!/usr/bin/env bash
# Full local stack via Docker — backend uses offline wheelhouse (no host Python 3.12 / PyPI).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "==> Wiley Voice Desk — Docker local run"
echo "    Project: $ROOT"

if [[ ! -d wheelhouse ]]; then
  echo "ERROR: missing wheelhouse/. Unpack the portable archive that includes wheels." >&2
  exit 1
fi
if [[ ! -f Dockerfile ]]; then
  echo "ERROR: missing root Dockerfile (offline wheelhouse build)." >&2
  exit 1
fi
if ! command -v docker >/dev/null 2>&1; then
  echo "ERROR: Docker is required." >&2
  exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
  echo "ERROR: Docker Compose v2 plugin missing." >&2
  exit 1
fi

if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "Created .env from .env.example"
fi

# Prefer credentials already on this machine. Do NOT run aws sso login.
PROFILE="${AWS_PROFILE:-kaweeshamr}"
if ! grep -q '^AWS_ACCESS_KEY_ID=.\+' .env 2>/dev/null; then
  if command -v aws >/dev/null 2>&1; then
    echo "==> Loading existing AWS credentials from profile '${PROFILE}' (no login)"
    if aws configure export-credentials --profile "${PROFILE}" --format env > /tmp/wiley-aws.env 2>/dev/null; then
      bash scripts/load-aws-from-sso-export.sh /tmp/wiley-aws.env
      rm -f /tmp/wiley-aws.env
    else
      echo "WARN: Could not export from profile '${PROFILE}'. Put AWS_* into .env manually."
    fi
  else
    echo "WARN: AWS CLI not found. Put existing AWS_* values into .env."
  fi
else
  echo "==> AWS keys already present in .env — leaving them as-is"
fi

grep -q '^AWS_REGION=.\+' .env || echo 'AWS_REGION=us-east-1' >> .env
grep -q '^NOVA_SONIC_MODEL_ID=.\+' .env || echo 'NOVA_SONIC_MODEL_ID=amazon.nova-2-5-sonic' >> .env
grep -q '^CHAT_MODEL_ID=.\+' .env || echo 'CHAT_MODEL_ID=amazon.nova-lite-v1:0' >> .env

echo "==> Fix Docker networking (if needed)"
bash scripts/fix-docker-net.sh 2>/dev/null || true

echo "==> Building + starting all services (infra + backend + frontend)"
docker compose --profile app up -d --build

echo "==> Waiting for backend /livez..."
ok=0
for _ in $(seq 1 60); do
  if curl -sf http://127.0.0.1:8000/livez >/dev/null 2>&1; then
    ok=1
    break
  fi
  sleep 2
done
if [[ "$ok" -ne 1 ]]; then
  echo "ERROR: backend did not become live. Recent logs:" >&2
  docker compose --profile app logs --tail=80 backend || true
  exit 1
fi

echo "==> Ingesting KB into Qdrant (needs AWS for Titan embeddings)"
if grep -q '^AWS_ACCESS_KEY_ID=.\+' .env 2>/dev/null; then
  docker compose --profile app exec -T backend \
    python -m app.ingest.cli --kb-dir /app/data/kb || {
      echo "WARN: ingest failed — chat RAG may be empty until ingest succeeds"
    }
else
  echo "SKIP ingest — no AWS_ACCESS_KEY_ID in .env"
fi

echo ""
echo "Done."
docker compose --profile app ps
echo ""
echo "  UI:     http://localhost:8080"
echo "  API:    http://localhost:8000/livez"
echo "  Health: http://localhost:8000/health"
echo ""
echo "Open the UI → Start call → allow mic/speakers."
echo "(No aws sso login was run by this script.)"
