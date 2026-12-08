from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import Any

import redis

from app.config import Settings, get_settings
from app.rag.context import filter_by_score
from app.rag.embeddings import embed_query
from app.rag.qdrant_store import get_qdrant, search_vectors

logger = logging.getLogger(__name__)

_SEARCH_CACHE_PREFIX = "kbsearch:"
_METADATA_FIELDS = ("subcategory", "content_type", "supported_systems")


_redis_clients: dict[str, redis.Redis] = {}


def _redis_client(settings: Settings) -> redis.Redis | None:
    cached = _redis_clients.get(settings.redis_url)
    if cached is not None:
        return cached
    try:
        client = redis.from_url(settings.redis_url, decode_responses=True)
        client.ping()
        _redis_clients[settings.redis_url] = client
        return client
    except Exception as exc:
        logger.warning("Redis unavailable for search cache: %s", exc)
        return None


def _search_cache_key(query: str, top_k: int, collection: str) -> str:
    digest = hashlib.sha256(f"{collection}:{top_k}:{query}".encode("utf-8")).hexdigest()
    return f"{_SEARCH_CACHE_PREFIX}{digest}"


def clear_search_cache(settings: Settings | None = None) -> int:
    """Drop cached search results (call after re-ingest so stale hits are not served)."""
    settings = settings or get_settings()
    cache = _redis_client(settings)
    if cache is None:
        return 0
    keys = list(cache.scan_iter(match=f"{_SEARCH_CACHE_PREFIX}*", count=500))
    if keys:
        cache.delete(*keys)
    return len(keys)


def kb_search(
    query: str,
    *,
    top_k: int | None = None,
    min_score: float | None = None,
    settings: Settings | None = None,
) -> list[dict[str, Any]]:
    """Semantic KB search over Qdrant with Redis result caching.

    Hits scoring below ``min_score`` (default ``settings.kb_min_score``) are dropped;
    the cache stores unfiltered hits so threshold changes apply immediately.
    """
    settings = settings or get_settings()
    k = top_k or settings.kb_top_k
    threshold = settings.kb_min_score if min_score is None else min_score
    query = (query or "").strip()
    if not query:
        return []

    started = time.perf_counter()
    cache = _redis_client(settings)
    cache_key = _search_cache_key(query, k, settings.qdrant_collection)
    if cache is not None:
        cached = cache.get(cache_key)
        if cached:
            logger.info(
                "timing kb_search cache=hit ms=%.0f", (time.perf_counter() - started) * 1000
            )
            return filter_by_score(json.loads(cached), threshold)

    vector = embed_query(query, settings=settings)
    embedded = time.perf_counter()
    client = get_qdrant(settings)
    hits = search_vectors(client, vector, top_k=k, settings=settings)
    logger.info(
        "timing kb_search cache=miss embed_ms=%.0f qdrant_ms=%.0f total_ms=%.0f",
        (embedded - started) * 1000,
        (time.perf_counter() - embedded) * 1000,
        (time.perf_counter() - started) * 1000,
    )

    results: list[dict[str, Any]] = []
    for hit in hits:
        payload = hit.payload or {}
        result = {
            "score": float(hit.score or 0.0),
            "kb_id": payload.get("kb_id"),
            "title": payload.get("title"),
            "category": payload.get("category"),
            "source_file": payload.get("source_file"),
            "chunk_index": payload.get("chunk_index"),
            "content": payload.get("content"),
        }
        # Present only for chunks from the section-aware chunker.
        if "section" in payload:
            result["section"] = payload.get("section")
        for field in _METADATA_FIELDS:
            if field in payload:
                result[field] = payload[field]
        results.append(result)

    if cache is not None and results:
        cache.setex(cache_key, settings.redis_search_ttl, json.dumps(results))

    return filter_by_score(results, threshold)
