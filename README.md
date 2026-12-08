# Wiley Service Desk Voice POC

Real-time voice agent for Wiley service desk (JSM Operations) using **Amazon Nova Sonic** (Bedrock bidirectional streaming), RAG over Wiley Confluence KB exports, and a tools layer (`kb_search`, stub `create_ticket`).

## Layout

```
wiley-voice-desk/
  frontend/          React + Vite + TypeScript voice UI
  backend/           FastAPI + Nova Sonic + RAG + tools
  data/kb/           Wiley KB (Confluence .doc exports + generated .md)
  docker-compose.yml Qdrant + Redis + PostgreSQL
  Makefile           compose-up / ingest / backend / frontend
```

## Prerequisites

- Docker + Docker Compose
- Python 3.11+
- Node.js 20+
- AWS credentials with Bedrock access to:
  - Nova Sonic (`amazon.nova-2-5-sonic` by default — override via env)
  - Titan Text Embeddings V2 (`amazon.titan-embed-text-v2:0` by default)

## Configure

```bash
cp .env.example .env
# Edit .env — set AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY,
# optional AWS_SESSION_TOKEN, and AWS_REGION
```

Never commit real secrets.

## Run

### Option A — full stack in Docker (recommended for demo)

```bash
cp .env.example .env
# AWS keys optional for now — add later for live Nova Sonic + ingest
make compose-app
make health
```

- UI: http://localhost:8080  
- API: http://localhost:8000/health  

### Option B — infra in Docker, apps on the host

```bash
make compose-up          # Qdrant + Redis + Postgres
make install-backend
make install-frontend
make backend             # :8000
make frontend            # :5173
```

### When you have AWS

Add credentials to `.env`, then:

```bash
make ingest              # Titan embeddings → Qdrant
# restart backend / compose-app so voice picks up credentials
```

### Make targets

| Target | What it does |
|--------|----------------|
| `compose-up` | Start Qdrant, Redis, Postgres (no AWS) |
| `compose-app` | Build/start infra + backend + frontend containers |
| `compose-down` | Stop all Compose services |
| `ingest` | Chunk `data/kb/*.md`, embed, upsert to Qdrant (needs AWS) |
| `eval` | Run the retrieval evaluation queries against Qdrant (needs AWS + `ingest`) |
| `install-backend-dev` | Add pytest to the backend venv |
| `test` | Run backend unit tests (no AWS / Docker needed) |
| `backend` | Run FastAPI on host `:8000` |
| `frontend` | Run Vite on host `:5173` |
| `health` | Check Qdrant / Redis / Postgres / backend / frontend |

## WebSocket protocol (browser ↔ backend)

- Client → server: `start_call`, `end_call`, `mute`, `audio` (base64 PCM16 @ 16 kHz)
- Server → client: `ready`, `status`, `transcript`, `audio` (base64 PCM16 @ 24 kHz), `filler`, `tool_start`, `tool_result`, `error`

Endpoint: `ws://localhost:8000/ws/voice` (Vite proxies `/ws` in dev).

## Knowledge base articles

Put articles in `data/kb/` as Markdown with YAML front matter (`id`, `title`, `category`,
`subcategory`, `content_type`, `supported_systems`, …) followed by `#`/`##`/`###` sections.
Legacy `# Title` + `Category:` articles and Confluence `.doc` exports are still accepted.

- Ingest chunks articles by section. Each chunk starts with a breadcrumb
  (`Article title > Section > Subsection`). A section is kept whole when it fits
  (~1200 chars), so a procedure is not split mid-way, and procedures under different
  headings (e.g. per browser, Disable vs Enable) can be retrieved on their own.
- Front-matter metadata is stored in the Qdrant payload. `kb_id` is the front-matter `id`.
- `kb_search` returns whole sections (up to `KB_CONTEXT_MAX_CHARS`) from the top `KB_TOP_K`
  hits that score at least `KB_MIN_SCORE`. If none qualify, it returns
  `status: "no_relevant_knowledge"`, and the agent offers a ticket instead of improvising.
- Re-run `make ingest` after adding or editing articles; the search cache is cleared automatically.
  Then run `make eval` to check retrieval and calibrate `KB_MIN_SCORE`.

## Notes

- Thinking cues (“mmm”, “umm”) are handled by the Nova Sonic voice prompt; the UI does not use browser `speechSynthesis` (that overlapped the agent voice).
- `create_ticket` writes a stub row to Postgres and returns a fake `WSD-…` ticket id.
- Without AWS credentials, Compose still runs; live Bedrock calls and ingest are blocked until credentials are set.
