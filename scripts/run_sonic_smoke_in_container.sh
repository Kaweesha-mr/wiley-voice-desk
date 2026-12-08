#!/usr/bin/env bash
set -euo pipefail
# Load AWS env from file into this process, then run smoke.
ENV_FILE="${1:-/tmp/wiley-aws-smoke.env}"
SMOKE="${2:-/tmp/sonic_smoke.py}"
set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a
echo "key_present=${AWS_ACCESS_KEY_ID:+yes} model=${NOVA_SONIC_MODEL_ID:-} region=${AWS_REGION:-}"
exec python "$SMOKE"
