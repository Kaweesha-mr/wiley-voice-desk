import { useCallback, useEffect, useRef, useState } from "react";
import { MicCapture, PcmPlayer, pcm16ToBase64 } from "../lib/audio";

export type CallStatus =
  | "idle"
  | "connecting"
  | "connected"
  | "muted"
  | "ended"
  | "error";

export type TranscriptLine = {
  id: string;
  role: "user" | "assistant" | "system";
  text: string;
};

export type MetricLine = {
  id: string;
  name: string;
  ms: number | null;
  detail: Record<string, unknown>;
};

function wsUrl(): string {
  if (import.meta.env.VITE_WS_URL) return import.meta.env.VITE_WS_URL;
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}/ws/voice`;
}

export function useVoiceCall() {
  const [status, setStatus] = useState<CallStatus>("idle");
  const [muted, setMuted] = useState(false);
  const [greeting, setGreeting] = useState<string>("");
  const [statusNote, setStatusNote] = useState("Ready when you are.");
  const [transcript, setTranscript] = useState<TranscriptLine[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [metrics, setMetrics] = useState<MetricLine[]>([]);

  const wsRef = useRef<WebSocket | null>(null);
  const micRef = useRef<MicCapture | null>(null);
  const playerRef = useRef<PcmPlayer | null>(null);
  const mutedRef = useRef(false);

  useEffect(() => {
    mutedRef.current = muted;
  }, [muted]);

  const appendTranscript = useCallback((role: TranscriptLine["role"], text: string) => {
    setTranscript((prev) => [
      ...prev.slice(-40),
      { id: `${Date.now()}-${Math.random()}`, role, text },
    ]);
  }, []);

  const cleanup = useCallback(async () => {
    await micRef.current?.stop();
    micRef.current = null;
    await playerRef.current?.close();
    playerRef.current = null;
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "end_call" }));
      wsRef.current.close();
    }
    wsRef.current = null;
  }, []);

  const connect = useCallback(async () => {
    setError(null);
    setStatus("connecting");
    setStatusNote("Connecting to Wiley service desk…");
    setTranscript([]);
    setMetrics([]);

    const player = new PcmPlayer();
    await player.resume();
    playerRef.current = player;

    const ws = new WebSocket(wsUrl());
    wsRef.current = ws;

    ws.onopen = () => {
      ws.send(JSON.stringify({ type: "start_call" }));
    };

    ws.onmessage = async (ev) => {
      const msg = JSON.parse(ev.data as string);
      switch (msg.type) {
        case "ready":
          if (msg.greeting) setGreeting(msg.greeting);
          break;
        case "status":
          if (msg.status === "connected") {
            setStatus("connected");
            setStatusNote("Live with Nova Sonic — allow mic, speak after the greeting");
            if (msg.greeting) {
              setGreeting(msg.greeting);
              appendTranscript("system", msg.greeting);
            }
            await playerRef.current?.resume();
            // Mic is optional for hearing the agent. Cloud VMs often have no
            // capture device — still play greeting/audio from Nova Sonic.
            try {
              const mic = new MicCapture();
              micRef.current = mic;
              await mic.start((pcm) => {
                if (ws.readyState !== WebSocket.OPEN) return;
                // While muted, or while the agent's audio is still playing (plus a short
                // tail for room echo), send silence instead of dropping frames so Nova's
                // end-of-turn detection keeps a continuous stream.
                const blocked =
                  mutedRef.current || (playerRef.current?.isPlaying(400) ?? false);
                ws.send(
                  JSON.stringify({
                    type: "audio",
                    content: pcm16ToBase64(blocked ? new Int16Array(pcm.length) : pcm),
                  }),
                );
              });
              setStatusNote("Live with Nova Sonic — mic on; speak after the greeting");
            } catch (err) {
              const message =
                err instanceof Error
                  ? err.message
                  : "Microphone permission denied or unavailable";
              setError(
                `${message}. You should still hear the agent. For two-way voice, run this app on your laptop (see LOCAL.md) so your real mic/speakers are used.`,
              );
              setStatusNote(
                "Listening only (no mic on this machine) — agent audio should still play",
              );
            }
          } else if (msg.status === "ended") {
            setStatus("ended");
            setStatusNote("Call ended.");
          } else if (msg.status === "muted" || msg.status === "unmuted") {
            setStatusNote(msg.status === "muted" ? "Microphone muted" : "Microphone live");
          } else if (msg.status === "connecting") {
            setStatusNote("Opening Bedrock stream…");
          }
          break;
        case "transcript":
          appendTranscript(msg.role === "user" ? "user" : "assistant", msg.text);
          break;
        case "audio":
          playerRef.current?.stopBrowserSpeech();
          await playerRef.current?.resume();
          playerRef.current?.enqueueBase64(msg.content);
          break;
        case "filler":
          // Status only — never browser-TTS over Nova (that caused the "system voice")
          setStatusNote(msg.text);
          break;
        case "metric":
          setMetrics((prev) => [
            ...prev.slice(-59),
            {
              id: `${Date.now()}-${Math.random()}`,
              name: msg.name,
              ms: msg.ms ?? null,
              detail: msg.detail ?? {},
            },
          ]);
          break;
        case "tool_start":
          setStatusNote(`Looking up: ${msg.tool}…`);
          break;
        case "tool_result":
          setStatusNote("Got it — answering…");
          break;
        case "error":
          setError(msg.message);
          setStatus("error");
          setStatusNote("Something went wrong");
          break;
        default:
          break;
      }
    };

    ws.onerror = () => {
      setError("WebSocket connection failed. Is the backend running?");
      setStatus("error");
    };

    ws.onclose = () => {
      void cleanup();
      setStatus((s) => (s === "error" ? s : "ended"));
    };
  }, [appendTranscript, cleanup]);

  const endCall = useCallback(async () => {
    await cleanup();
    setStatus("ended");
    setStatusNote("Call ended.");
    setMuted(false);
  }, [cleanup]);

  const toggleMute = useCallback(() => {
    setMuted((m) => {
      const next = !m;
      wsRef.current?.send(JSON.stringify({ type: "mute", muted: next }));
      return next;
    });
  }, []);

  useEffect(() => {
    return () => {
      void cleanup();
    };
  }, [cleanup]);

  return {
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
  };
}
