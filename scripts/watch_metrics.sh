#!/usr/bin/env bash
# Live view of call timings and problems from the backend logs.
#
#   bash scripts/watch_metrics.sh              # follow new lines
#   bash scripts/watch_metrics.sh --since 30m  # include recent history first
#   CSV=metrics.csv bash scripts/watch_metrics.sh   # also append rows to a CSV file
#
# Reads only `timing ...` lines and known error patterns; never prints .env or secrets.
set -euo pipefail
cd "$(dirname "$0")/.."

SINCE="1s"
if [[ "${1:-}" == "--since" && -n "${2:-}" ]]; then
  SINCE="$2"
fi

CSV="${CSV:-}"
if [[ -n "$CSV" && ! -s "$CSV" ]]; then
  echo "time,metric,ms,detail" > "$CSV"
fi

echo "Watching backend timings (Ctrl+C to stop). Slow = response>3000ms, lookup>1000ms, first audio>1500ms"

docker compose --profile app logs -f --no-log-prefix --since "$SINCE" backend 2>&1 |
  grep --line-buffered -E "timing |ExpiredToken|expired|ValidationException|Nova Sonic error|Voice call connected|Client disconnected" |
  awk -v csv="$CSV" '
    function colour(c, s) { return "\033[" c "m" s "\033[0m" }
    function field(line, key,   m) {
      if (match(line, key "=[^ ]+")) return substr(line, RSTART + length(key) + 1, RLENGTH - length(key) - 1)
      return ""
    }
    function emit(t, name, ms, detail, limit,   txt) {
      txt = sprintf("%s  %-28s %6s ms  %s", t, name, ms, detail)
      if (limit > 0 && ms + 0 > limit) print colour("33", txt " SLOW"); else print txt
      if (csv != "") { print t "," name "," ms ",\"" detail "\"" >> csv; fflush(csv) }
    }
    {
      t = substr($2, 1, 8)
      if ($0 ~ /Voice call connected/) { print colour("36", t "  --- call started ---"); next }
      if ($0 ~ /Client disconnected/) { print colour("36", t "  --- call ended ---"); next }
      if ($0 ~ /ExpiredToken|expired/) { print colour("31", t "  CREDENTIALS EXPIRED: run aws sso login, then reload .env"); next }
      if ($0 ~ /ValidationException|Nova Sonic error/) { print colour("31", t "  " substr($0, index($0, $3))); next }
      if ($0 ~ /timing watchdog/) { print colour("35", t "  watchdog: agent announced a lookup but stalled, nudged it"); next }
      if ($0 ~ /timing response_latency/)  { emit(t, "you stopped -> agent audio", field($0, "ms"), "", 3000); next }
      if ($0 ~ /timing tool_result_to_first_audio/) { emit(t, "tool result -> first audio", field($0, "ms"), "", 1500); next }
      if ($0 ~ /timing tool:/) {
        name = $0; sub(/.*timing /, "", name); sub(/ .*/, "", name)
        emit(t, name, field($0, "ms"), "chars=" field($0, "result_chars"), 1000); next
      }
      if ($0 ~ /timing kb_search cache=hit/) { emit(t, "  search (cache hit)", field($0, "ms"), "", 0); next }
      if ($0 ~ /timing kb_search cache=miss/) {
        emit(t, "  search (cache miss)", field($0, "total_ms"), "embed=" field($0, "embed_ms") " qdrant=" field($0, "qdrant_ms"), 0); next
      }
    }'
