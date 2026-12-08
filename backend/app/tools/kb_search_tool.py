from __future__ import annotations

import asyncio
from typing import Any

from app.config import get_settings
from app.rag.context import build_kb_context
from app.rag.search import kb_search


async def run_kb_search(arguments: dict[str, Any]) -> dict[str, Any]:
    query = str(arguments.get("query") or "").strip()
    if not query:
        return {"results": [], "error": "query is required"}

    settings = get_settings()
    # Whole sections, but bounded: very large tool results make Nova Sonic think
    # too long and risk the ~55s idle timeout (see kb_context_max_chars).
    results = await asyncio.to_thread(
        kb_search, query, top_k=settings.kb_top_k, settings=settings
    )
    return build_kb_context(query, results, max_chars=settings.kb_context_max_chars)
