#!/usr/bin/env bash
# Install backend deps from bundled wheelhouse (no PyPI access needed).
# Requires Python 3.12 on Linux x86_64 (WSL ok). Do NOT use Python 3.14.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WH="${ROOT}/wheelhouse"
REQ="${ROOT}/backend/requirements.txt"
VENV="${HOME}/wiley-vd-venv"

if [[ ! -d "${WH}" ]]; then
  echo "ERROR: missing ${WH}. Re-download the portable archive that includes wheelhouse/." >&2
  exit 1
fi

PY=""
for c in python3.12 python3; do
  if command -v "$c" >/dev/null 2>&1; then
    ver="$("$c" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
    if [[ "$ver" == "3.12" ]]; then
      PY="$c"
      break
    fi
  fi
done

if [[ -z "${PY}" ]]; then
  echo "ERROR: Python 3.12 is required (wheelhouse is cp312)." >&2
  echo "  sudo apt install -y python3.12 python3.12-venv python3.12-dev" >&2
  echo "  (avoid system Python 3.14 for this project)" >&2
  exit 1
fi

echo "Using ${PY} ($("${PY}" --version))"
rm -rf "${VENV}"
"${PY}" -m venv "${VENV}"
# shellcheck disable=SC1091
source "${VENV}/bin/activate"
python -m pip install --no-index --find-links="${WH}" --upgrade pip setuptools wheel || true
python -m pip install --no-index --find-links="${WH}" -r "${REQ}"
echo "OK — backend deps installed into ${VENV}"
echo "Next:"
echo "  source ${VENV}/bin/activate"
echo "  cd ${ROOT}/backend"
echo "  python -m app.ingest.cli --kb-dir ../data/kb"
echo "  python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload"
