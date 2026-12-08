import { CallControls } from "./components/CallControls";
import { ChatPanel } from "./components/ChatPanel";
import { MetricsPanel } from "./components/MetricsPanel";
import { useVoiceCall } from "./hooks/useVoiceCall";
import "./styles/app.css";

export default function App() {
  const {
    status,
    muted,
    greeting,
    statusNote,
    transcript,
    metrics,
    error,
    connect,
    endCall,
    toggleMute,
  } = useVoiceCall();

  const inCall = status === "connecting" || status === "connected" || status === "muted";

  return (
    <div className="shell">
      <div className="atmosphere" aria-hidden="true">
        <div className="orb orb-a" />
        <div className="orb orb-b" />
        <div className="wave" />
      </div>

      <main className="hero">
        <p className="brand">Wiley Service Desk</p>
        <h1 className="headline">JSM Operations help — chat or voice.</h1>
        <p className="support">
          Ask about alerts, on-call overrides, major-incident comms, mobile OTP setup,
          and related Wiley Operations guidance. Voice is below when your mic is ready.
        </p>
      </main>

      <ChatPanel />

      <section className="voice-panel" aria-label="Voice call">
        <header className="voice-header">
          <h2>Voice call</h2>
          <p className="voice-note">
            For full two-way voice, run this app on your laptop (see LOCAL.md) — cloud
            VMs usually have no mic/speakers. Agent audio can still play without a mic.
          </p>
        </header>

        <div className={`pulse ${inCall ? "live" : ""}`} aria-hidden="true">
          <span />
          <span />
          <span />
        </div>

        <CallControls
          inCall={inCall}
          muted={muted}
          onConnect={() => void connect()}
          onMute={toggleMute}
          onEnd={() => void endCall()}
        />

        <p className="status-line" role="status">
          {statusNote}
        </p>
        {greeting && status === "idle" && (
          <p className="greeting-hint">Expected greeting: “{greeting}”</p>
        )}
        {error && <p className="error">{error}</p>}

        {(transcript.length > 0 || inCall) && (
          <aside className="transcript" aria-live="polite">
            <h3>Live transcript</h3>
            <ul>
              {transcript.length === 0 && <li className="empty">Listening…</li>}
              {transcript.map((line) => (
                <li key={line.id} data-role={line.role}>
                  <span className="role">{line.role}</span>
                  <span>{line.text}</span>
                </li>
              ))}
            </ul>
          </aside>
        )}

        <MetricsPanel metrics={metrics} />
      </section>
    </div>
  );
}
