from __future__ import annotations

from qdrant_client import QdrantClient
from qdrant_client.http import models as qm

from app.config import Settings, get_settings


_clients: dict[str, QdrantClient] = {}


def get_qdrant(settings: Settings | None = None) -> QdrantClient:
    settings = settings or get_settings()
    if settings.qdrant_url not in _clients:
        _clients[settings.qdrant_url] = QdrantClient(url=settings.qdrant_url)
    return _clients[settings.qdrant_url]


def ensure_collection(
    client: QdrantClient,
    *,
    settings: Settings | None = None,
) -> None:
    settings = settings or get_settings()
    name = settings.qdrant_collection
    if client.collection_exists(name):
        return
    client.create_collection(
        collection_name=name,
        vectors_config=qm.VectorParams(
            size=settings.embedding_dimensions,
            distance=qm.Distance.COSINE,
        ),
    )


def upsert_chunks(
    client: QdrantClient,
    points: list[qm.PointStruct],
    *,
    settings: Settings | None = None,
) -> None:
    settings = settings or get_settings()
    ensure_collection(client, settings=settings)
    client.upsert(collection_name=settings.qdrant_collection, points=points)


def search_vectors(
    client: QdrantClient,
    vector: list[float],
    *,
    top_k: int,
    settings: Settings | None = None,
) -> list[qm.ScoredPoint]:
    settings = settings or get_settings()
    ensure_collection(client, settings=settings)
    return client.search(
        collection_name=settings.qdrant_collection,
        query_vector=vector,
        limit=top_k,
        with_payload=True,
    )
