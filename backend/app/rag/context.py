"""Turn retrieved KB chunks into the grounded context handed to the LLM.

Pure functions (no AWS / Redis / Qdrant imports) so they are easy to unit test.
"""

from __future__ import annotations

import re
from typing import Any

GROUNDED_HINT = (
    "Private notes only — never mention article names, ids or filenames. "
    "Use only the steps in these notes and give one step at a time in short sentences. "
    "If the notes cover several variants (for example different browsers or apps), "
    "ask which one the caller uses. If the notes do not address the caller's exact "
    "issue, say you do not have approved guidance for it and offer to open a ticket."
)

NO_MATCH_HINT = (
    "No approved guidance matched this request. Do not give troubleshooting steps "
    "from general knowledge. Tell the caller plainly, then gather details and offer "
    "to open a ticket."
)


def filter_by_score(results: list[dict[str, Any]], min_score: float) -> list[dict[str, Any]]:
    return [r for r in results if float(r.get("score") or 0.0) >= min_score]


def _section_body(result: dict[str, Any]) -> str:
    content = str(result.get("content") or "")
    # Chunks from the section-aware chunker start with a breadcrumb line; the
    # article/section fields already carry it. Older chunks have no "section" key.
    if "section" in result and "\n\n" in content:
        return content.split("\n\n", 1)[1]
    return content


def clean_notes(text: str) -> str:
    """Strip markdown markup but keep line breaks so numbered steps stay readable."""
    lines: list[str] = []
    for line in text.splitlines():
        if re.match(r"^\s*(```|~~~)", line):
            continue
        line = re.sub(r"^#{1,6}\s+", "", line)
        line = re.sub(r"\*\*|__|`", "", line)
        lines.append(line.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _truncate_lines(text: str, limit: int) -> str:
    kept: list[str] = []
    size = 0
    for line in text.splitlines():
        if size + len(line) + 1 > limit:
            break
        kept.append(line)
        size += len(line) + 1
    return ("\n".join(kept).rstrip() or text[:limit].rstrip()) + "…"


def build_kb_context(
    query: str,
    results: list[dict[str, Any]],
    *,
    max_chars: int,
) -> dict[str, Any]:
    """Build the kb_search tool result: whole, de-duplicated sections within a budget."""
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    used = 0
    for result in results:
        notes = clean_notes(_section_body(result))
        if not notes or notes in seen:
            continue
        remaining = max_chars - used
        if len(notes) > remaining:
            # Prefer whole sections; only the top hit may be shortened to fit.
            if items:
                continue
            notes = _truncate_lines(notes, remaining)
        seen.add(notes)
        used += len(notes)
        items.append(
            {
                "score": round(float(result.get("score") or 0.0), 4),
                "notes": notes,
            }
        )

    if not items:
        return {
            "query": query,
            "status": "no_relevant_knowledge",
            "count": 0,
            "results": [],
            "speaker_hint": NO_MATCH_HINT,
        }
    return {
        "query": query,
        "status": "ok",
        "count": len(items),
        "results": items,
        "speaker_hint": GROUNDED_HINT,
    }
