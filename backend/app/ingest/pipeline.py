from __future__ import annotations

import logging
import uuid
from pathlib import Path

from qdrant_client.http import models as qm
from sqlalchemy import text

from app.config import Settings, get_settings
from app.db import get_session_factory
from app.ingest.chunker import load_kb_dir
from app.rag.embeddings import embed_texts
from app.rag.qdrant_store import get_qdrant, upsert_chunks
from app.rag.search import clear_search_cache

logger = logging.getLogger(__name__)


async def ingest_kb(
    kb_dir: Path | None = None,
    *,
    settings: Settings | None = None,
    batch_size: int = 16,
) -> dict:
    settings = settings or get_settings()
    kb_path = Path(kb_dir or settings.kb_dir)
    if not kb_path.exists():
        raise FileNotFoundError(f"KB directory not found: {kb_path}")

    chunks = load_kb_dir(kb_path)
    if not chunks:
        return {"ingested": 0, "files": 0, "message": "No markdown files found"}

    logger.info("Loaded %s chunks from %s", len(chunks), kb_path)

    vectors: list[list[float]] = []
    for i in range(0, len(chunks), batch_size):
        batch = chunks[i : i + batch_size]
        vectors.extend(embed_texts([c.content for c in batch], settings=settings))

    points: list[qm.PointStruct] = []
    rows: list[dict] = []
    for chunk, vector in zip(chunks, vectors):
        point_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{chunk.source_file}:{chunk.chunk_index}"))
        points.append(
            qm.PointStruct(
                id=point_id,
                vector=vector,
                payload={
                    "kb_id": chunk.kb_id,
                    "title": chunk.title,
                    "category": chunk.category,
                    "section": chunk.section,
                    "source_file": chunk.source_file,
                    "chunk_index": chunk.chunk_index,
                    "content": chunk.content,
                    **chunk.metadata,
                },
            )
        )
        rows.append(
            {
                "id": point_id,
                "kb_id": chunk.kb_id,
                "source_file": chunk.source_file,
                "title": chunk.title,
                "category": chunk.category,
                "chunk_index": chunk.chunk_index,
                "content": chunk.content,
                "qdrant_point_id": point_id,
            }
        )

    client = get_qdrant(settings)
    # Recreate collection for a clean ingest in the POC
    if client.collection_exists(settings.qdrant_collection):
        client.delete_collection(settings.qdrant_collection)
    upsert_chunks(client, points, settings=settings)

    factory = get_session_factory()
    async with factory() as session:
        await session.execute(text("DELETE FROM kb_chunks"))
        for row in rows:
            await session.execute(
                text(
                    """
                    INSERT INTO kb_chunks (
                        id, kb_id, source_file, title, category,
                        chunk_index, content, qdrant_point_id
                    ) VALUES (
                        :id, :kb_id, :source_file, :title, :category,
                        :chunk_index, :content, :qdrant_point_id
                    )
                    """
                ),
                row,
            )
        await session.commit()

    # Cached search hits reference the previous chunk set.
    cleared = clear_search_cache(settings)

    files = len({c.source_file for c in chunks})
    return {
        "ingested": len(chunks),
        "files": files,
        "collection": settings.qdrant_collection,
        "embedding_model": settings.embedding_model_id,
        "search_cache_cleared": cleared,
    }
