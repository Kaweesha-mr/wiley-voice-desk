import { FormEvent, useEffect, useRef, useState } from "react";

type ChatMessage = {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  meta?: string;
};

type ChatResponse = {
  reply: string;
  model_id?: string;
  tools_used?: Array<{ name: string; input?: unknown }>;
};

export function ChatPanel() {
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      id: "welcome",
      role: "system",
      content:
        "Ask about Wiley JSM Operations — for example on-call overrides, JSM alerts, or mobile OTP setup.",
    },
  ]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, busy]);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const text = input.trim();
    if (!text || busy) return;

    setError(null);
    setInput("");
    const userMsg: ChatMessage = {
      id: `u-${Date.now()}`,
      role: "user",
      content: text,
    };
    setMessages((prev) => [...prev, userMsg]);
    setBusy(true);

    const history = [...messages, userMsg]
      .filter((m) => m.role === "user" || m.role === "assistant")
      .map((m) => ({ role: m.role, content: m.content }));

    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text, history: history.slice(0, -1) }),
      });
      const data = (await res.json()) as ChatResponse & { detail?: string };
      if (!res.ok) {
        throw new Error(data.detail || `Chat failed (${res.status})`);
      }
      const tools = (data.tools_used || [])
        .map((t) => t.name)
        .filter(Boolean)
        .join(", ");
      setMessages((prev) => [
        ...prev,
        {
          id: `a-${Date.now()}`,
          role: "assistant",
          content: data.reply,
          meta: [data.model_id, tools ? `tools: ${tools}` : ""]
            .filter(Boolean)
            .join(" · "),
        },
      ]);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Chat request failed";
      setError(message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="chat-panel" aria-label="Service desk chat">
      <header className="chat-header">
        <h2>Text chat</h2>
        <p>Verify KB search and tickets here. Voice call is optional below.</p>
      </header>

      <div className="chat-thread" role="log" aria-live="polite">
        {messages.map((m) => (
          <div key={m.id} className="chat-bubble" data-role={m.role}>
            <span className="role">{m.role}</span>
            <p>{m.content}</p>
            {m.meta && <span className="meta">{m.meta}</span>}
          </div>
        ))}
        {busy && (
          <div className="chat-bubble" data-role="system">
            <span className="role">assistant</span>
            <p>Checking the knowledge base…</p>
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      <form className="chat-compose" onSubmit={(e) => void onSubmit(e)}>
        <label className="sr-only" htmlFor="chat-input">
          Message
        </label>
        <input
          id="chat-input"
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="e.g. VPN fails after I changed my password"
          disabled={busy}
          autoComplete="off"
        />
        <button type="submit" className="btn primary" disabled={busy || !input.trim()}>
          Send
        </button>
      </form>
      {error && <p className="error">{error}</p>}
    </section>
  );
}
