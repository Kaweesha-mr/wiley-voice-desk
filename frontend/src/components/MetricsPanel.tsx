import type { MetricLine } from "../hooks/useVoiceCall";

const LABELS: Record<string, string> = {
  response_latency: "You stopped → agent audio",
  tool_result_to_first_audio: "Tool result → agent audio",
  "tool:kb_search": "Knowledge lookup",
  "tool:create_ticket": "Create ticket",
  watchdog_nudge: "Watchdog nudge (agent announced a lookup but stalled)",
};

const SLOW_MS: Record<string, number> = {
  response_latency: 3000,
  tool_result_to_first_audio: 1500,
  "tool:kb_search": 1000,
};

function avg(metrics: MetricLine[], name: string): number | null {
  const values = metrics.filter((m) => m.name === name && m.ms !== null).map((m) => m.ms!);
  return values.length ? values.reduce((a, b) => a + b, 0) / values.length : null;
}

export function MetricsPanel({ metrics }: { metrics: MetricLine[] }) {
  if (metrics.length === 0) return null;

  const latency = avg(metrics, "response_latency");
  const lookup = avg(metrics, "tool:kb_search");

  return (
    <aside className="metrics" aria-label="Call timing">
      <h3>Timing</h3>
      <div className="metrics-summary">
        {latency !== null && <span>avg response {Math.round(latency)} ms</span>}
        {lookup !== null && <span>avg lookup {Math.round(lookup)} ms</span>}
      </div>
      <ul>
        {metrics.map((m) => {
          const slow = m.ms !== null && m.name in SLOW_MS && m.ms > SLOW_MS[m.name]!;
          const extra = Object.entries(m.detail)
            .map(([k, v]) => `${k}=${String(v)}`)
            .join(" ");
          return (
            <li
              key={m.id}
              className={m.name === "watchdog_nudge" ? "warn" : slow ? "slow" : ""}
            >
              <span>
                {LABELS[m.name] ?? m.name}
                {extra && ` (${extra})`}
              </span>
              <span className="ms">{m.ms !== null ? `${Math.round(m.ms)} ms` : "!"}</span>
            </li>
          );
        })}
      </ul>
    </aside>
  );
}
