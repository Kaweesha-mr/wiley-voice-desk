from __future__ import annotations

import hashlib
import json
import logging
import time
from functools import lru_cache
from typing import Sequence

import boto3
import redis

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)


_redis_clients: dict[str, redis.Redis] = {}


def _redis_client(settings: Settings) -> redis.Redis | None:
    cached = _redis_clients.get(settings.redis_url)
    if cached is not None:
        return cached
    try:
        client = redis.from_url(settings.redis_url, decode_responses=False)
        client.ping()
        _redis_clients[settings.redis_url] = client
        return client
    except Exception as exc:
        logger.warning("Redis unavailable for embedding cache: %s", exc)
        return None


def _cache_key(model_id: str, text: str, dims: int) -> str:
    digest = hashlib.sha256(f"{model_id}:{dims}:{text}".encode("utf-8")).hexdigest()
    return f"emb:{digest}"


@lru_cache(maxsize=4)
def _bedrock_runtime_cached(region, key, secret, token):
    kwargs: dict = {"region_name": region}
    if key and secret:
        kwargs["aws_access_key_id"] = key
        kwargs["aws_secret_access_key"] = secret
        if token:
            kwargs["aws_session_token"] = token
    return boto3.client("bedrock-runtime", **kwargs)


def _bedrock_runtime(settings: Settings):
    return _bedrock_runtime_cached(
        settings.aws_region,
        settings.aws_access_key_id,
        settings.aws_secret_access_key,
        settings.aws_session_token,
    )


def embed_texts(
    texts: Sequence[str],
    *,
    settings: Settings | None = None,
    use_cache: bool = True,
) -> list[list[float]]:
    """Embed texts with Titan Text Embeddings V2 (env-overridable model id)."""
    settings = settings or get_settings()
    if not texts:
        return []
    if not settings.has_aws_credentials():
        raise RuntimeError(
            "AWS credentials are required for Bedrock embeddings. "
            "Set AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY."
        )

    cache = _redis_client(settings) if use_cache else None
    vectors: list[list[float] | None] = [None] * len(texts)
    missing: list[tuple[int, str]] = []

    for idx, text in enumerate(texts):
        if cache is not None:
            key = _cache_key(settings.embedding_model_id, text, settings.embedding_dimensions)
            raw = cache.get(key)
            if raw:
                vectors[idx] = json.loads(raw)
                continue
        missing.append((idx, text))

    if missing:
        client = _bedrock_runtime(settings)
        for idx, text in missing:
            body = {
                "inputText": text,
                "dimensions": settings.embedding_dimensions,
                "normalize": True,
            }
            response = client.invoke_model(
                modelId=settings.embedding_model_id,
                contentType="application/json",
                accept="application/json",
                body=json.dumps(body),
            )
            payload = json.loads(response["body"].read())
            embedding = payload["embedding"]
            vectors[idx] = embedding
            if cache is not None:
                key = _cache_key(
                    settings.embedding_model_id, text, settings.embedding_dimensions
                )
                cache.setex(key, settings.redis_embedding_ttl, json.dumps(embedding))

    return [v if v is not None else [] for v in vectors]


def embed_query(text: str, *, settings: Settings | None = None) -> list[float]:
    started = time.perf_counter()
    vector = embed_texts([text], settings=settings)[0]
    logger.info("timing embed_query ms=%.0f", (time.perf_counter() - started) * 1000)
    return vector
