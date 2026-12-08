from typing import Any

__all__ = ["embed_texts", "kb_search"]


# Lazy re-exports so pure helpers (app.rag.context) import without boto3/redis/qdrant.
def __getattr__(name: str) -> Any:
    if name == "embed_texts":
        from app.rag.embeddings import embed_texts

        return embed_texts
    if name == "kb_search":
        from app.rag.search import kb_search

        return kb_search
    raise AttributeError(f"module 'app.rag' has no attribute {name!r}")
