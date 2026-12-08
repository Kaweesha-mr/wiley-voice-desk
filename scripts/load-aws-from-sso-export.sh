#!/usr/bin/env bash
# Apply temporary SSO credentials into the POC .env WITHOUT echoing secrets.
#
# On your laptop (after aws sso login --profile kaweeshamr):
#   aws configure export-credentials --profile kaweeshamr --format env > /tmp/wiley-aws.env
# Copy that file onto this VM (scp, Try Live editor, etc.) — do NOT paste into chat.
#
# On the VM:
#   bash scripts/load-aws-from-sso-export.sh /tmp/wiley-aws.env
#   make ingest
#   make restart-backend
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="${ROOT}/.env"
SRC="${1:-}"

if [[ -z "${SRC}" || ! -f "${SRC}" ]]; then
  echo "Usage: $0 /path/to/exported-aws.env" >&2
  echo "Export on laptop: aws configure export-credentials --profile kaweeshamr --format env" >&2
  exit 2
fi

# shellcheck disable=SC1090
source "${SRC}"

: "${AWS_ACCESS_KEY_ID:?missing AWS_ACCESS_KEY_ID in ${SRC}}"
: "${AWS_SECRET_ACCESS_KEY:?missing AWS_SECRET_ACCESS_KEY in ${SRC}}"
# SESSION_TOKEN required for SSO temp creds
: "${AWS_SESSION_TOKEN:?missing AWS_SESSION_TOKEN in ${SRC}}"

touch "${ENV_FILE}"
python3 - <<'PY' "${ENV_FILE}" "${AWS_ACCESS_KEY_ID}" "${AWS_SECRET_ACCESS_KEY}" "${AWS_SESSION_TOKEN}"
import sys
from pathlib import Path

path = Path(sys.argv[1])
ak, sk, tok = sys.argv[2], sys.argv[3], sys.argv[4]
text = path.read_text() if path.exists() else ""
lines = text.splitlines()
keys = {
    "AWS_ACCESS_KEY_ID": ak,
    "AWS_SECRET_ACCESS_KEY": sk,
    "AWS_SESSION_TOKEN": tok,
    "AWS_REGION": "us-east-1",
    "NOVA_SONIC_MODEL_ID": "amazon.nova-2-5-sonic",
}
out = []
seen = set()
for line in lines:
    if not line or line.startswith("#") or "=" not in line:
        out.append(line)
        continue
    k = line.split("=", 1)[0]
    if k in keys:
        out.append(f"{k}={keys[k]}")
        seen.add(k)
    else:
        out.append(line)
for k, v in keys.items():
    if k not in seen:
        out.append(f"{k}={v}")
path.write_text("\n".join(out) + "\n")
print(f"Updated {path} (secrets not printed)")
print("aws_credentials: set")
PY

echo "Next:"
echo "  cd ${ROOT} && make ingest && make restart-backend"
echo "Then open http://localhost:8080 → Start call"
