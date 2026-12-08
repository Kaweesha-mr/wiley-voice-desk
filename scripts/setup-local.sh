#!/usr/bin/env bash
# Local setup — uses AWS credentials you already have (no SSO login prompts).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "==> Wiley Voice Desk — local setup"
echo "    Project: $ROOT"

if ! command -v docker >/dev/null 2>&1; then
  echo "ERROR: Docker is required. Install Docker Desktop, then re-run." >&2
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
      echo "WARN: Could not export from profile '${PROFILE}'."
      echo "      If your shell already has AWS_ACCESS_KEY_ID / SECRET / SESSION_TOKEN, put them in .env"
      echo "      or: export AWS_PROFILE=${PROFILE} and fill .env manually from your existing session."
    fi
  else
    echo "WARN: AWS CLI not found. Put existing AWS_* values into .env (no SSO login needed)."
  fi
else
  echo "==> AWS keys already present in .env — leaving them as-is"
fi

# Ensure region / model defaults
grep -q '^AWS_REGION=.\+' .env || echo 'AWS_REGION=us-east-1' >> .env
grep -q '^NOVA_SONIC_MODEL_ID=.\+' .env || echo 'NOVA_SONIC_MODEL_ID=amazon.nova-2-5-sonic' >> .env
grep -q '^CHAT_MODEL_ID=.\+' .env || echo 'CHAT_MODEL_ID=amazon.nova-lite-v1:0' >> .env

echo "==> Starting infra (Qdrant + Redis + Postgres)"
bash scripts/fix-docker-net.sh 2>/dev/null || true
docker compose up -d

# Try full app images; on WSL pip-in-Docker often times out — fall back to host apps
echo "==> Building backend/frontend images (may take a few minutes)..."
if ! docker compose --profile app up -d --build; then
  echo "WARN: Docker app build failed (often pip timeout on WSL)."
  echo "      Using hybrid mode: infra in Docker, backend+frontend on host."
  HYBRID=1
else
  HYBRID=0
fi

if [[ "${HYBRID}" -eq 0 ]]; then
  echo "==> Waiting for backend health..."
  for _ in $(seq 1 30); do
    if curl -sf http://127.0.0.1:8000/health >/dev/null 2>&1; then
      curl -s http://127.0.0.1:8000/health | python3 -m json.tool || true
      break
    fi
    sleep 2
  done
fi

echo "==> Backend venv + (optional) KB ingest"
if [[ ! -d backend/.venv ]]; then
  python3 -m venv backend/.venv
fi
# shellcheck disable=SC1091
source backend/.venv/bin/activate
pip install -q -U pip
pip install -q --default-timeout=120 --retries 10 -r backend/requirements.txt
if grep -q '^AWS_ACCESS_KEY_ID=.\+' .env 2>/dev/null; then
  (cd backend && python -m app.ingest.cli --kb-dir "$ROOT/data/kb") || {
    echo "WARN: ingest failed — check Bedrock access"
  }
else
  echo "SKIP ingest — no AWS_ACCESS_KEY_ID in .env yet"
fi
deactivate || true

if [[ "${HYBRID}" -eq 1 ]]; then
  echo ""
  echo "Hybrid mode — start apps in two terminals:"
  echo "  make backend     # http://localhost:8000"
  echo "  make frontend    # http://localhost:5173  ← use this URL for voice"
else
  echo ""
  echo "Done."
  echo "  UI:  http://localhost:8080"
  echo "  API: http://localhost:8000/health"
fi
echo "Open Chrome → Start call → allow microphone."
echo "(No aws sso login was run by this script.)"
