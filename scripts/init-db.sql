-- Ticket stubs and optional chunk metadata for Wiley voice desk POC

CREATE TABLE IF NOT EXISTS tickets (
    id              TEXT PRIMARY KEY,
    summary         TEXT NOT NULL,
    category        TEXT,
    employee_id     TEXT,
    device_name     TEXT,
    error_message   TEXT,
    steps_attempted TEXT,
    impact          TEXT,
    urgency         TEXT,
    status          TEXT NOT NULL DEFAULT 'open',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS kb_chunks (
    id              TEXT PRIMARY KEY,
    kb_id           TEXT NOT NULL,
    source_file     TEXT NOT NULL,
    title           TEXT,
    category        TEXT,
    chunk_index     INTEGER NOT NULL,
    content         TEXT NOT NULL,
    qdrant_point_id TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_kb_chunks_kb_id ON kb_chunks (kb_id);
CREATE INDEX IF NOT EXISTS idx_tickets_created_at ON tickets (created_at DESC);
