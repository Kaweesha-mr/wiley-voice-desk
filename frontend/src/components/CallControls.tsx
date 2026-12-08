type Props = {
  inCall: boolean;
  muted: boolean;
  onConnect: () => void;
  onMute: () => void;
  onEnd: () => void;
};

export function CallControls({ inCall, muted, onConnect, onMute, onEnd }: Props) {
  if (!inCall) {
    return (
      <div className="controls">
        <button type="button" className="btn primary" onClick={onConnect}>
          Start call
        </button>
      </div>
    );
  }

  return (
    <div className="controls">
      <button type="button" className={`btn ghost ${muted ? "active" : ""}`} onClick={onMute}>
        {muted ? "Unmute" : "Mute"}
      </button>
      <button type="button" className="btn danger" onClick={onEnd}>
        End call
      </button>
    </div>
  );
}
