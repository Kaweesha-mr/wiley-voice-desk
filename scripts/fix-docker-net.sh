#!/usr/bin/env bash
# Optional: fix Docker bridge FORWARD on some Linux VMs.
# On Docker Desktop / WSL this is usually unnecessary — never block on a sudo password.
set -euo pipefail

if ! command -v iptables >/dev/null 2>&1; then
  echo "docker net: skip (no iptables)"
  exit 0
fi

run_ipt() {
  # Prefer non-interactive; skip entirely if sudo would prompt
  if [[ "$(id -u)" -eq 0 ]]; then
    "$@" 2>/dev/null || true
  elif command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
    sudo -n "$@" 2>/dev/null || true
  else
    return 0
  fi
}

run_ipt iptables -P FORWARD ACCEPT
run_ipt iptables-legacy -P FORWARD ACCEPT

if run_ipt iptables -C FORWARD -i br+ -o br+ -j ACCEPT; then
  :
else
  run_ipt iptables -I FORWARD -i br+ -o br+ -j ACCEPT
fi

echo "docker net: ok (or skipped on Docker Desktop/WSL)"
