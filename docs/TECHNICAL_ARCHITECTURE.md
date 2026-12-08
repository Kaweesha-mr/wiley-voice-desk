# Wiley Service Desk Voice Agent — Technical Architecture

| | |
|---|---|
| **Status** | Proof of Concept (POC) |
| **Document scope** | Current POC architecture + path to production |
| **Audience** | Engineering, tech leads, product / service-desk stakeholders |
| **Owner** | _TBD_ |
| **Last updated** | _TBD_ |

> **Confluence note:** diagrams are written in Mermaid. Paste each ```` ```mermaid ```` block into a Mermaid macro (e.g. "Mermaid Diagrams for Confluence") or render them to PNG before publishing.

---

## 1. Executive Summary

The Wiley Voice Desk POC is a **real-time AI service-desk agent** that employees can talk to (voice) or type to (chat). It answers IT how-to and troubleshooting questions **only from approved Wiley knowledge-base (KB) articles** and escalates by creating a ticket when guidance does not exist or the steps fail.

**What the POC proves**

- Natural, low-latency **speech-to-speech** conversations using **Amazon Nova 2.5 Sonic** on Bedrock (no separate STT → LLM → TTS chain).
- **Grounded answers (RAG):** KB articles are chunked by section, embedded with **Titan Text Embeddings V2**, stored in **Qdrant**, and returned to the model as private notes. If nothing relevant is found, the agent says so instead of improvising.
- **Tool use mid-call:** the model calls `kb_search` and `create_ticket` during the conversation while the call stays live.
- The same prompt and tools power both the **voice** and **text chat** channels.

**What it is not yet**

- Not production-hardened: no authentication, no call recording/transcript storage, single-instance, ticketing is a **Postgres stub** (to be replaced by the **JSM sandbox** integration).
- Runs locally via Docker Compose; the target hosting platform is not yet decided.

**Headline next steps** (see [§12 Roadmap](#12-improvement-roadmap)): JSM sandbox ticketing, authentication, Nova Sonic session renewal for long calls, zero-downtime KB ingest, hybrid retrieval, and audio pipeline modernisation.

---

## 2. Architecture Overview

### 2.1 System context

```mermaid
flowchart LR
  Employee([Wiley employee]) -- voice / text --> UI[Voice Desk Web UI]
  UI -- WebSocket + REST --> Backend[Voice Desk Backend]
  Backend -- speech-to-speech stream --> Sonic[Amazon Bedrock<br/>Nova 2.5 Sonic]
  Backend -- Converse API --> Lite[Amazon Bedrock<br/>Nova Lite]
  Backend -- embeddings --> Titan[Amazon Bedrock<br/>Titan Embed v2]
  Backend -- tickets --> Ticketing[(Ticketing<br/>POC: Postgres stub<br/>Next: JSM sandbox)]
  Confluence[(Confluence KB<br/>exports)] -. offline ingest .-> Backend
```

### 2.2 Component architecture

```mermaid
flowchart TB
  subgraph Browser["Frontend — React 18 + Vite + TypeScript"]
    App[App.tsx]
    Hook[useVoiceCall hook<br/>WebSocket client]
    Mic[MicCapture<br/>16 kHz PCM16 uplink]
    Player[PcmPlayer<br/>24 kHz PCM16 playback]
    ChatUI[ChatPanel]
    App --> Hook & ChatUI
    Hook --> Mic & Player
  end

  Nginx[nginx<br/>static SPA + /api, /ws proxy]

  subgraph Backend["Backend — FastAPI (Python 3.12)"]
    Main[main.py<br/>routes, lifespan, health]
    VS[VoiceSession<br/>browser WS bridge]
    NSC[NovaSonicClient<br/>bidirectional stream,<br/>keepalive, watchdog]
    Chat[chat_turn<br/>Converse tool loop]
    Prompt[System prompt<br/>+ greeting]
    Registry[Tool registry]
    KBTool[kb_search tool]
    Ticket[create_ticket tool]
    RAG[RAG: embeddings, search,<br/>context builder]
    Ingest[Ingest CLI:<br/>chunker + pipeline]
    Main --> VS --> NSC
    Main --> Chat
    NSC --> Prompt
    Chat --> Prompt
    NSC --> Registry
    Chat --> Registry
    Registry --> KBTool --> RAG
    Registry --> Ticket
    Ingest --> RAG
  end

  Browser --> Nginx --> Main
  NSC <--> Sonic[Bedrock Nova Sonic]
  Chat --> Lite[Bedrock Nova Lite]
  RAG --> Titan[Bedrock Titan Embed v2]
  RAG --> Qdrant[(Qdrant<br/>wiley_kb collection)]
  RAG --> Redis[(Redis<br/>embedding + search cache)]
  Ticket --> PG[(PostgreSQL<br/>tickets)]
  Ingest --> PG
```

### 2.3 Technology stack

| Layer | Technology | Notes |
|---|---|---|
| Frontend | React 18, Vite, TypeScript | Web Audio API for mic capture and playback |
| Edge / static | nginx | Serves SPA, proxies `/api`, `/health`, `/livez`, `/ws` to the backend |
| Backend | FastAPI, Uvicorn, Pydantic Settings | Async; one process holds all live call state |
| Voice model | Amazon Nova 2.5 Sonic (`amazon.nova-2-5-sonic`) | `InvokeModelWithBidirectionalStream` via `aws_sdk_bedrock_runtime` (Smithy) |
| Chat model | Amazon Nova Lite (`amazon.nova-lite-v1:0`) | Bedrock Converse API via boto3 |
| Embeddings | Titan Text Embeddings V2, 1024 dims, normalised | boto3 `invoke_model` |
| Vector DB | Qdrant 1.13 | Cosine distance, collection `wiley_kb` |
| Cache | Redis 7.4 | Embedding cache (`emb:*`), search-result cache (`kbsearch:*`) |
| Relational DB | PostgreSQL 16 | `tickets` (stub), `kb_chunks` (ingest mirror) |
| Packaging | Docker, Docker Compose, offline `wheelhouse/` | Backend image installs Python deps with `--no-index` |

### 2.4 Repository layout

```
wiley-voice-desk/
  backend/app/
    main.py            FastAPI app: /health, /livez, /api/greeting, /api/chat, /ws/voice
    config.py          Pydantic Settings (env / .env)
    db.py              Async SQLAlchemy engine (asyncpg)
    voice/             VoiceSession (browser bridge), NovaSonicClient (Bedrock stream)
    chat/              Text chat tool loop (Bedrock Converse)
    prompts/           System prompt + time-of-day greeting
    tools/             Tool specs, dispatcher, kb_search, create_ticket
    rag/               Embeddings, Qdrant store, search + cache, context builder
    ingest/            Markdown/.doc loader, section-aware chunker, ingest pipeline, CLI
  backend/tests/       Unit tests (chunker, KB context)
  frontend/src/        App, ChatPanel, CallControls, useVoiceCall, audio helpers
  data/kb/             KB articles (Markdown with YAML front matter; Confluence .doc accepted)
  scripts/             DB init, retrieval eval, Nova Sonic smoke test, setup helpers
  docker-compose.yml   Qdrant, Redis, Postgres (+ backend, frontend under profile "app")
  Makefile             compose-*, ingest, eval, test, backend, frontend, health
```

---

## 3. Voice Call Flow

### 3.1 Call lifecycle (sequence)

```mermaid
sequenceDiagram
  autonumber
  participant U as Browser (useVoiceCall)
  participant B as Backend (VoiceSession)
  participant N as NovaSonicClient
  participant S as Bedrock Nova Sonic
  participant T as Tools (kb_search / create_ticket)

  U->>B: WS connect /ws/voice
  B-->>U: ready {greeting, has_aws, model_id}
  U->>B: start_call
  B-->>U: status: connecting
  B->>N: start_session()
  N->>S: open bidirectional stream
  N->>N: start response reader task
  N->>S: sessionStart, promptStart (voice, tools)
  N->>S: SYSTEM text = system prompt
  N->>S: USER text "Hello" (speaks-first kick)
  N->>S: AUDIO contentStart + silence frames
  N->>N: start keepalive loop (every 12 s if idle)
  B-->>U: status: connected
  S-->>N: audioOutput (greeting) + textOutput
  N-->>U: audio (24 kHz PCM16) / transcript
  U->>U: start mic, stream 16 kHz PCM16
  loop Conversation
    U->>B: audio (base64; silence while agent audio plays or muted)
    B->>N: send_audio_chunk
    N->>S: audioInput
    S-->>N: textOutput (USER transcript), audioOutput, textOutput (ASSISTANT)
    N-->>U: transcript / audio
    opt Model decides to call a tool
      S-->>N: toolUse + contentEnd(TOOL)
      N-->>U: filler, tool_start
      N->>T: execute_tool() (silence keepalive every ~1.5 s)
      T-->>N: result JSON
      N->>S: TOOL contentStart / toolResult / contentEnd
      N-->>U: tool_result
      S-->>N: audioOutput (answer)
    end
  end
  U->>B: end_call (or WS close)
  N->>S: AUDIO contentEnd, promptEnd, sessionEnd
  B-->>U: status: ended
```

### 3.2 Reliability mechanisms in the voice path

| Mechanism | Where | Why it exists |
|---|---|---|
| **Speaks-first kick** | `NovaSonicClient.start_session` sends USER text `"Hello"` | Nova Sonic waits for a user turn before speaking; this makes the agent greet immediately. |
| **Response reader started before content events** | `start_session` | So early greeting audio/transcript frames are never missed. |
| **Initial silence frames** | `start_audio_input` (20 × 200 ms frames) | Opening an AUDIO block without audio can cancel the stream. |
| **Idle keepalive loop** | `_stream_keepalive_loop` (12 s interval) | Bedrock drops the session if no audio/interactive input arrives for about 55 s. |
| **Keepalive during tool execution** | `_execute_tool_with_keepalive` | A slow embedding/DB call must not idle out the stream. |
| **Announce watchdog** | `_ANNOUNCE_RE` + `_announce_watchdog` | If the model says "let me check…" but then doesn't call a tool, after 1.5 s of silence it is nudged to call `kb_search`. |
| **Echo gating (client)** | `useVoiceCall` sends zeros while `PcmPlayer.isPlaying(400ms)` | Prevents the agent hearing itself through speakers; keeps a continuous stream for turn detection. |
| **Mute = silence, not drop** | `VoiceSession` and client | Keeps Nova's end-of-turn detection in sync. |
| **Transcript de-duplication** | `display_assistant_text` (SPECULATIVE stage only) | Shows each assistant utterance once in the UI. |
| **Warm-up** | FastAPI `lifespan`: one `kb_search` at startup + Titan ping every 120 s | Removes cold-connection latency from the first lookup in a call. |

### 3.3 Text chat (same brain, different channel)

`POST /api/chat` runs `chat_turn`: the same system prompt (plus a text-mode suffix) and the same two tools via the Bedrock **Converse** API with Nova Lite. It loops up to **4 tool rounds** and returns the reply plus a `tools_used` trace. The conversation history is held by the client and sent with every request (the server is stateless).

---

## 4. RAG: Ingestion and Retrieval

### 4.1 KB article format

Articles live in `data/kb/` as Markdown with YAML front matter:

```markdown
---
id: KB-OUTLOOK-001
title: How to Disable and Enable Add-ins in Outlook 365
category: End User Support
subcategory: Outlook Troubleshooting
content_type: how_to
status: approved
audience: Wiley Employees
supported_systems:
  - Outlook Desktop
  - Outlook on the Web
---
# How to Disable and Enable Add-ins in Outlook 365
## Disable Add-ins
### Outlook Desktop App
1. ...
```

Legacy formats are still accepted: `# Title` + `Category:` header lines, and Confluence `.doc` exports (converted to Markdown in memory).

### 4.2 Ingestion pipeline (`make ingest`)

```mermaid
flowchart LR
  A[data/kb/*.md + *.doc] --> B[parse front matter]
  B --> C[build heading tree<br/>ignores # in code fences]
  C --> D[section-aware chunking<br/>≤ 1200 chars incl. breadcrumb]
  D --> E[Titan embed, batches of 16<br/>Redis embedding cache]
  E --> F[Qdrant: delete + recreate<br/>collection, upsert points]
  E --> G[Postgres: replace kb_chunks]
  F & G --> H[clear Redis search cache]
```

**Chunking rules** (`ingest/chunker.py`):

1. Each chunk starts with a **breadcrumb**: `Article title > Section > Subsection`, followed by a blank line and the body. This makes every chunk self-describing for both the embedding and the LLM.
2. A section is kept **whole** (including its subsections) if it fits in the budget, so a procedure is never split mid-way.
3. If it does not fit, the section's own text is emitted first, then each child section recursively. Text that still doesn't fit is split on **line boundaries**, and words are split only as a last resort.
4. Variants under different headings (Chrome vs Edge, Disable vs Enable, Desktop vs Web) become **separately retrievable** chunks.
5. Point IDs are deterministic: `uuid5(source_file:chunk_index)`.

### 4.3 Retrieval and grounding (`kb_search` tool)

```mermaid
flowchart LR
  Q[query from model] --> C{Redis<br/>kbsearch cache?}
  C -- hit --> F
  C -- miss --> E[Titan embed query<br/>Redis emb cache] --> V[Qdrant cosine search<br/>top_k = KB_TOP_K]
  V --> S[cache raw hits<br/>TTL 600 s] --> F[filter score ≥ KB_MIN_SCORE]
  F --> X[build_kb_context:<br/>strip breadcrumb + markdown,<br/>de-duplicate, budget KB_CONTEXT_MAX_CHARS]
  X --> R1[status: ok<br/>notes + speaker_hint]
  X --> R2[status: no_relevant_knowledge<br/>+ 'offer a ticket' hint]
```

Key design points:

- **Unfiltered hits are cached**, so changing `KB_MIN_SCORE` takes effect immediately without a cache flush.
- **Whole sections are preferred.** Only the top hit may be truncated (on a line boundary) to fit the character budget, and lower-ranked sections that don't fit are skipped.
- **No-match is explicit.** The tool returns `no_relevant_knowledge`, and both the tool hint and the system prompt instruct the model not to answer from general knowledge.
- Tool results are **"private notes"**: the prompt forbids reading out article IDs, titles or filenames.

### 4.4 Grounding guardrails in the system prompt

- Call `kb_search` (without announcing it) for any how-to or troubleshooting question.
- Use only steps present in the notes; don't mix steps across articles or app variants; ask which variant the caller uses.
- Give one step at a time in short spoken turns.
- Never request passwords or MFA/OTP codes, and never put them in tickets.
- Escalate with `create_ticket` when steps fail, guidance is missing, several people are affected, security is a concern, or the caller asks.

---

## 5. Tools Layer

Tools are declared once per channel and dispatched by `tools/registry.py::execute_tool`.

| Tool | Input | Behaviour | Output |
|---|---|---|---|
| `kb_search` | `query` (string, required) | Embed → Qdrant → threshold → grounded context (see §4.3) | `{query, status, count, results[{score, notes}], speaker_hint}` |
| `create_ticket` | `summary` (required), `category`, `employee_id`, `device_name`, `error_message`, `steps_attempted`, `impact`, `urgency` (`low`/`medium`/`high`/`critical`) | **POC:** inserts a row into Postgres `tickets` and generates `WSD-XXXXXXXX`. **Next:** create an issue in the **JSM sandbox** (see §12). | `{ticket_id, status, summary, message}` |

Tool errors are caught and returned as `{"error": "..."}` so the model can recover in-conversation. On voice, the UI also receives `filler`, `tool_start` and `tool_result` events for status display (the spoken "mmm / umm" comes from the model itself, not browser TTS).

---

## 6. Data Model

### 6.1 PostgreSQL (`scripts/init-db.sql`)

**`tickets`** (POC stub, to be superseded by JSM)

| Column | Type | Notes |
|---|---|---|
| `id` | TEXT PK | `WSD-` + 8 hex chars |
| `summary` | TEXT NOT NULL | |
| `category`, `employee_id`, `device_name`, `error_message`, `steps_attempted`, `impact` | TEXT | Collected by the agent during the call |
| `urgency` | TEXT | Default `medium` |
| `status` | TEXT NOT NULL | Default `open` |
| `created_at` | TIMESTAMPTZ | Indexed (DESC) |

**`kb_chunks`** (relational mirror of what is in Qdrant; useful for audit and debugging)

| Column | Type |
|---|---|
| `id` | TEXT PK (= Qdrant point id) |
| `kb_id` | TEXT NOT NULL (indexed) |
| `source_file`, `title`, `category` | TEXT |
| `chunk_index` | INTEGER NOT NULL |
| `content` | TEXT NOT NULL |
| `qdrant_point_id` | TEXT |
| `created_at` | TIMESTAMPTZ |

### 6.2 Qdrant collection `wiley_kb`

- Vector: 1024-d, cosine distance.
- Payload: `kb_id`, `title`, `category`, `section`, `source_file`, `chunk_index`, `content`, plus front-matter metadata (`subcategory`, `content_type`, `status`, `audience`, `supported_systems`).

### 6.3 Redis keys

| Key pattern | Value | TTL (default) | Purpose |
|---|---|---|---|
| `emb:<sha256(model:dims:text)>` | JSON vector | `REDIS_EMBEDDING_TTL` = 3600 s | Avoid re-embedding identical text |
| `kbsearch:<sha256(collection:top_k:query)>` | JSON list of raw hits | `REDIS_SEARCH_TTL` = 600 s | Skip embed + Qdrant for repeated queries; cleared on ingest |

Redis is optional at runtime: if it is unreachable, caching is skipped with a warning.

---

## 7. API and WebSocket Protocol

### 7.1 HTTP endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/livez` | Cheap liveness check (no dependency calls); used by Docker health checks |
| GET | `/health` | Dependency probe: Postgres, Qdrant, Redis (2 s timeouts), AWS credential presence, model IDs. `status` = `ok` or `degraded` |
| GET | `/api/greeting` | Time-of-day greeting (America/New_York) |
| POST | `/api/chat` | Body `{message, history[{role, content}]}` → `{reply, greeting, model_id, tools_used, stop_reason}`. Returns 503 without AWS creds, 400 on bad input, 502 on model failure |
| WS | `/ws/voice` | Voice call (below) |

### 7.2 WebSocket `/ws/voice`

All frames are JSON text messages.

**Client → server**

| `type` | Fields | Meaning |
|---|---|---|
| `start_call` | – | Open a Nova Sonic session |
| `audio` | `content`: base64 PCM16 mono 16 kHz | Microphone chunk |
| `mute` | `muted`: bool | Server substitutes silence while muted |
| `end_call` | – | Close the Nova Sonic session |
| `ping` | – | Replies `pong` |

**Server → client**

| `type` | Fields | Meaning |
|---|---|---|
| `ready` | `greeting`, `has_aws`, `model_id` | Sent on connect |
| `status` | `status`: `connecting` / `session_started` / `connected` / `already_active` / `muted` / `unmuted` / `ended`; optional `greeting` | Call state |
| `transcript` | `role`: `user` / `assistant`, `text` | Live captions |
| `audio` | `content`: base64 PCM16 mono 24 kHz, `sampleRate` | Agent speech |
| `filler` | `tool`, `text` | UI status cue while a tool runs |
| `tool_start` | `tool`, `toolUseId` | Tool invoked |
| `tool_result` | `tool`, `toolUseId`, `result` | Tool finished |
| `error` | `message` | Error (credentials, Bedrock, unknown message type) |
| `pong` | – | Reply to `ping` |

---

## 8. Configuration

All settings come from environment variables or `.env` (`backend/app/config.py`, template in `.env.example`). In Compose, service URLs are overridden to use container hostnames.

| Variable | Default | Purpose |
|---|---|---|
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN` | – | Bedrock credentials (voice, chat, ingest and eval require them) |
| `AWS_REGION` | `us-east-1` | Bedrock region |
| `NOVA_SONIC_MODEL_ID` | `amazon.nova-2-5-sonic` | Voice model |
| `NOVA_VOICE_ID` | `matthew` | Agent voice |
| `CHAT_MODEL_ID` | `amazon.nova-lite-v1:0` | Text chat model |
| `EMBEDDING_MODEL_ID` / `EMBEDDING_DIMENSIONS` | `amazon.titan-embed-text-v2:0` / `1024` | Embeddings |
| `QDRANT_URL` / `QDRANT_COLLECTION` | `http://localhost:6333` / `wiley_kb` | Vector store |
| `REDIS_URL` | `redis://localhost:6379/0` | Cache |
| `DATABASE_URL` | `postgresql+asyncpg://wiley:wiley@localhost:5432/wiley_voice_desk` | Postgres |
| `REDIS_EMBEDDING_TTL` / `REDIS_SEARCH_TTL` | `3600` / `600` | Cache TTLs (s) |
| `CORS_ORIGINS` | `http://localhost:5173,…` | Allowed browser origins |
| `KB_TOP_K` | `3` | Hits retrieved per search |
| `KB_MIN_SCORE` | `0.25` | Cosine floor; calibrate with `make eval` |
| `KB_CONTEXT_MAX_CHARS` | `1500` in code, **`3000` in `.env.example`** | Max KB characters returned to the model per call. Larger values slow Nova Sonic's response. Align the two defaults. |
| `VITE_WS_URL` (frontend build arg) | empty (same origin) | Override the WebSocket URL |

---

## 9. Deployment and Local Development

### 9.1 Current topology (Docker Compose)

```mermaid
flowchart LR
  subgraph Host
    subgraph Compose["docker compose (profile: app)"]
      FE["frontend: nginx :80<br/>(host :8080)"] --> BE["backend: uvicorn :8000"]
      BE --> QD[(qdrant :6333)]
      BE --> RD[(redis :6379)]
      BE --> PGS[(postgres :5432)]
    end
    KB[./data/kb] -. read-only mount .-> BE
  end
  BE --> AWS[(AWS Bedrock)]
```

### 9.2 How to run

| Goal | Commands |
|---|---|
| Full stack in Docker | `cp .env.example .env` → add AWS keys → `make compose-app` → `make health` → UI at http://localhost:8080 |
| Infra in Docker, apps on host | `make compose-up`, `make install-backend`, `make install-frontend`, `make backend` (:8000), `make frontend` (:5173) |
| Load or refresh the KB | `make ingest` (then `make eval`) |
| Pick up new `.env` values | `make restart-backend` |
| Unit tests | `make install-backend-dev` then `make test` |

**Notes**

- The backend image installs Python packages **offline** from `wheelhouse/` (Linux x86_64, CPython 3.12 wheels). Upgrading a dependency means refreshing the wheelhouse.
- Two-way voice needs a real microphone and speakers, so run it on a laptop (see `LOCAL.md`). Cloud VMs can still play the agent's audio.
- The backend starts without AWS credentials (health shows `aws_credentials: false`); voice, chat and ingest stay disabled until credentials are set.

---

## 10. Testing and Evaluation

| Layer | Tool | Coverage |
|---|---|---|
| Unit | `pytest` (`backend/tests`) | `test_chunker.py` (front matter, section tree, budgets, breadcrumbs); `test_kb_context.py` (score filter, de-duplication, truncation, no-match status) |
| Retrieval quality | `scripts/eval_retrieval.py` (`make eval`) | 7 labelled queries (6 positive, 1 negative). Reports where the expected section ranks, whether it reached the LLM context, and calibration scores for `KB_MIN_SCORE` |
| Voice smoke | `scripts/sonic_smoke.py` | End-to-end check of the Nova Sonic stream (speaks-first greeting) |
| Health | `/health`, `make health` | Dependency reachability |

**Calibrating the threshold:** after each ingest, `make eval` prints the lowest score of an expected hit and the highest top score for no-knowledge queries. Set `KB_MIN_SCORE` between those two values.

---

## 11. Known Limitations and Risks

| # | Area | Limitation / risk | Impact |
|---|---|---|---|
| L1 | Ticketing | `create_ticket` is a Postgres stub with fake `WSD-` IDs | No real escalation path yet |
| L2 | Security | No authentication on `/ws/voice` or `/api/chat`; the caller's identity is self-reported | Anyone who can reach the URL can use Bedrock capacity and create tickets |
| L3 | Security | Static AWS keys in `.env`; `NovaSonicClient` copies them into process-wide `os.environ` | Credential-leak risk; not compatible with IAM roles or short-lived credentials |
| L4 | Security | Raw exception text is returned to clients (`error` events, HTTP 500/502 detail) | Leaks internal details |
| L5 | Compliance | The system prompt tells the agent to act as "a human" service-desk agent | Conflicts with typical AI-disclosure requirements. Needs a policy decision |
| L6 | Voice | No handling of the **maximum Nova Sonic connection duration** (check the current limit in AWS docs) | Long calls will be cut off |
| L7 | Voice | Client-side echo gating (silence while the agent speaks) | The caller can't interrupt the agent (no barge-in) |
| L8 | Frontend | `ScriptProcessorNode` is deprecated; downsampling to 16 kHz has no low-pass filter; audio is sent as base64 JSON | Possible aliasing that hurts speech recognition, main-thread audio work, ~33% bandwidth overhead |
| L9 | Performance | `chat_turn` makes a **blocking** boto3 call inside an async handler and creates a client per request | One slow chat request stalls every live voice call on that worker |
| L10 | Scalability | All call state is in memory in one Uvicorn process | Several replicas need sticky WebSocket routing; a restart drops live calls |
| L11 | KB ops | Ingest deletes and recreates the Qdrant collection | Search is unavailable during ingest; a failed ingest leaves an empty index |
| L12 | Retrieval | Dense vectors only, top-3, single global threshold, no metadata filters or reranking | Weaker on exact terms (error codes, product names); the threshold needs re-tuning as the KB grows |
| L13 | Maintainability | Tool specs are duplicated in `tools/registry.py` and `chat/service.py` | The two can drift apart |
| L14 | Auditability | No storage of call transcripts, tool calls or outcomes | No QA, analytics, or evidence trail for escalations |
| L15 | Observability | Logs only (timing lines); no metrics, tracing or dashboards | Latency regressions and failures are hard to spot |
| L16 | Config | `KB_CONTEXT_MAX_CHARS` default differs between code (1500) and `.env.example` (3000); greeting time zone hardcoded | Surprising behaviour across environments |
| L17 | Heuristics | The announce watchdog relies on an English regex | Brittle; may miss phrasings or fire falsely |

---

## 12. Improvement Roadmap

Priorities: **P0** = needed before any pilot with real users, **P1** = needed for production, **P2** = optimisation.

### Phase 1 — Pilot readiness (P0)

| Item | Change | Addresses |
|---|---|---|
| **JSM sandbox integration** | Replace the `create_ticket` Postgres write with a JSM Service Management REST call (`POST /rest/servicedeskapi/request`) against the sandbox. Map tool fields to the request type's fields, return the real issue key (e.g. `WSD-123`), and keep a local audit row with the JSM key. Add timeouts and retries, and a fallback message ("I've noted the details; a specialist will contact you") if JSM is unavailable. Store the JSM API token in a secrets manager. | L1 |
| **Authentication** | Require SSO (OIDC/SAML via Wiley IdP) for the UI. Authenticate the WebSocket with a short-lived token on connect and fill `employee_id` from the token instead of asking the caller. | L2 |
| **AWS credentials** | Use the default credential chain (IAM role / SSO) and stop copying keys into `os.environ`. | L3 |
| **Safe errors** | Send generic error messages to clients and log details server-side with a correlation ID. | L4 |
| **AI disclosure** | Agree a policy with Legal/HR; update the prompt and greeting (e.g. "I'm Wiley's virtual service-desk assistant"). | L5 |
| **Non-blocking chat** | Run Converse in `asyncio.to_thread` (or use an async client) and cache the boto3 client. | L9 |
| **Single tool definition** | Generate the Converse and Nova Sonic tool specs from one schema (Sonic needs the JSON as a string, Converse as an object). | L13 |

### Phase 2 — Production (P1)

| Item | Change | Addresses |
|---|---|---|
| **Session renewal for long calls** | Before the connection limit, open a new Sonic stream, replay the system prompt plus a condensed conversation history, then switch audio over to it seamlessly. | L6 |
| **Zero-downtime ingest** | Ingest into a versioned collection (`wiley_kb_v{n}`), run `make eval` as a gate, then switch a Qdrant **alias**. Keep the previous version for rollback. | L11 |
| **Automated KB sync** | Scheduled Confluence → Markdown sync (Confluence API), only ingest `status: approved`, and run incremental upserts keyed by `kb_id`/section. | L11 |
| **Conversation records** | Store per-call transcripts, tool calls, KB hits/scores, outcome (resolved / ticket / abandoned) and latency, with a retention policy and PII redaction. Link the JSM ticket to the transcript. | L14 |
| **Observability** | OpenTelemetry traces (WS → Sonic → tool → Bedrock/Qdrant). Metrics: time to first audio, tool latency, `no_relevant_knowledge` rate, ticket rate, session drops. Dashboards and alerts. | L15 |
| **Horizontal scale** | Stateless API tier plus sticky WebSocket routing (or a dedicated voice-gateway service), graceful drain on deploy, connection limits per user. Choose the platform (ECS/EKS/other) at this stage. | L10 |
| **Expand evaluation** | Grow the eval set alongside the KB (one or more queries per article/section plus negatives), run it in CI after ingest, and add a conversation-level test harness (scripted audio/text dialogues). | L12 |

### Phase 3 — Quality and UX (P2)

| Item | Change | Addresses |
|---|---|---|
| **Hybrid retrieval** | Qdrant sparse vectors (BM25/SPLADE) + dense, fused with RRF. Optional reranker (e.g. Bedrock Rerank / Cohere) over the top 10–20. Metadata filters (`supported_systems`, `status: approved`). | L12 |
| **Audio pipeline** | Move capture to `AudioWorklet`, resample properly (low-pass filter), send binary WS frames, and measure end-to-end latency. | L8 |
| **Barge-in** | Rely on browser AEC plus Nova Sonic's interruption handling rather than full echo gating; flush playback on `userSpeechStart`. | L7 |
| **Telephony channel** | Evaluate Amazon Connect / SIP integration so employees can dial in. Reuse the backend tool and RAG layers. | – |
| **Config hygiene** | Align `KB_CONTEXT_MAX_CHARS` defaults; make the greeting time zone configurable or per-user. | L16 |
| **Watchdog robustness** | Replace the regex with a structured signal (e.g. a timeout since the last assistant turn with no tool use). | L17 |

### Target architecture (platform-neutral)

```mermaid
flowchart LR
  User([Employee]) --> SSO[Wiley SSO / IdP]
  User --> CDN[Static SPA / CDN]
  CDN --> LB[Load balancer<br/>WS sticky sessions]
  LB --> API[Voice Desk API<br/>N replicas]
  API --> Sonic[Bedrock Nova Sonic]
  API --> LLM[Bedrock chat model]
  API --> RAG[RAG service]
  RAG --> Titan[Titan Embeddings]
  RAG --> Qdrant[(Qdrant cluster<br/>alias: wiley_kb)]
  RAG --> Redis[(Managed Redis)]
  API --> JSM[JSM Service Management<br/>sandbox → prod]
  API --> Store[(Postgres: call records,<br/>audit, ticket links)]
  API --> OTel[Metrics / traces / logs]
  Sync[KB sync job<br/>Confluence → ingest → eval gate] --> Qdrant
  Secrets[Secrets manager] -.-> API
```

---

## 13. Architecture Decision Records (ADRs)

### ADR-001: Speech-to-speech model (Nova Sonic) instead of an STT → LLM → TTS pipeline
- **Context:** The voice agent must feel like a natural phone call with low latency and good turn-taking.
- **Decision:** Use Amazon Nova 2.5 Sonic over Bedrock bidirectional streaming.
- **Consequences:** ➕ One model handles speech recognition, reasoning, tool calls and speech output; built-in turn detection; fewer services. ➖ Coupled to one AWS model and its limits (idle timeout, connection duration); needs keepalives and session renewal; voices and languages limited to what Sonic offers; harder to swap components individually.

### ADR-002: Answers grounded only in approved KB content, with explicit no-match handling
- **Context:** Service-desk answers must follow approved Wiley procedures; made-up steps carry operational and security risk.
- **Decision:** All how-to answers come from `kb_search`. Below `KB_MIN_SCORE`, the tool returns `no_relevant_knowledge` and the agent offers a ticket.
- **Consequences:** ➕ Predictable, auditable answers; safe failure mode. ➖ Coverage depends on KB quality; the threshold needs calibrating as content grows; some benign questions get escalated.

### ADR-003: Section-aware chunking with breadcrumbs
- **Context:** Fixed-size chunks split procedures mid-way and mix variants (e.g. Desktop vs Web).
- **Decision:** Chunk along the Markdown heading tree, keep sections whole up to ~1200 characters, and prefix each chunk with a breadcrumb.
- **Consequences:** ➕ Complete procedures per hit; variants retrievable on their own; self-describing chunks. ➖ Relies on authors using consistent headings; very long sections still need splitting.

### ADR-004: Qdrant as the vector store
- **Context:** A POC needs a simple, self-hostable vector DB with payload storage and filtering.
- **Decision:** Qdrant (cosine, 1024-d Titan V2 vectors), with full payload stored alongside vectors.
- **Consequences:** ➕ Easy local setup; supports aliases, sparse/hybrid search and filters for later phases. ➖ Another stateful service to operate (vs. managed options such as OpenSearch Serverless or Bedrock Knowledge Bases). Revisit when the hosting platform is chosen.

### ADR-005: Redis caching for embeddings and search results
- **Context:** Query embedding (a Bedrock round-trip) dominates `kb_search` latency, and voice users notice every 100 ms.
- **Decision:** Cache embeddings (1 h) and raw search hits (10 min); store hits unfiltered; clear the search cache on ingest; treat Redis as optional.
- **Consequences:** ➕ Lower latency for repeated questions; graceful degradation without Redis. ➖ Exact-text cache keys mean a low hit rate for paraphrased questions; one more service.

### ADR-006: Backend-proxied WebSocket (browser never talks to Bedrock directly)
- **Context:** Browsers can't safely hold AWS credentials, and tool execution needs backend resources.
- **Decision:** The browser streams PCM over a WebSocket to FastAPI, which owns the Bedrock stream and runs the tools.
- **Consequences:** ➕ Credentials and tools stay server-side; one place for guardrails and logging. ➖ The backend is in the audio path (latency, bandwidth, stateful connections), so it needs sticky routing to scale.

### ADR-007: One prompt and tool set across voice and chat
- **Context:** Both channels should give the same answers and follow the same escalation rules.
- **Decision:** Both channels share `build_system_prompt()` and the tool implementations; chat adds a text-mode suffix and uses Nova Lite via Converse.
- **Consequences:** ➕ Consistent behaviour; text chat is a cheap way to test prompt and RAG changes. ➖ Tool *specs* are currently duplicated (L13); voice-specific instructions (fillers, short turns) leak into chat unless the prompts are split further.

### ADR-008: Offline wheelhouse for backend builds
- **Context:** Build environments had unreliable or no PyPI access.
- **Decision:** Vendor Linux x86_64 / CPython 3.12 wheels in `wheelhouse/` and install with `--no-index`.
- **Consequences:** ➕ Reproducible, network-independent builds. ➖ Large repo; wheels must be refreshed manually on upgrades and for other architectures (e.g. ARM/Graviton). Replace with a private package mirror in CI/CD.

### ADR-009 (proposed): JSM sandbox as the ticketing system of record
- **Context:** The Postgres ticket stub cannot reach service-desk agents.
- **Decision:** Integrate `create_ticket` with the JSM Service Management REST API (sandbox first, then production), with the local DB keeping only an audit link.
- **Consequences:** ➕ Real escalations visible to the service desk; SLAs and queues apply. ➖ Needs a service account, field mapping per request type, handling of rate limits and errors, and secret management.

---

## Appendix A — Glossary

| Term | Meaning |
|---|---|
| **Nova Sonic** | Amazon Bedrock speech-to-speech foundation model with bidirectional streaming |
| **RAG** | Retrieval-Augmented Generation: fetch relevant documents and give them to the model as context |
| **Breadcrumb** | `Article > Section > Subsection` prefix on each chunk |
| **Speaks-first kick** | Synthetic USER text turn that makes the agent greet before the caller speaks |
| **Keepalive** | Silence audio frames sent to stop Bedrock's idle timeout |
| **JSM** | Jira Service Management |
