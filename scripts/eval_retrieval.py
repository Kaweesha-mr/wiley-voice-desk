"""Retrieval evaluation for the KB pipeline against the live stack.

Needs AWS credentials (Titan query embeddings) and an ingested Qdrant (`make ingest`).
For each query it reports where the expected article/section ranks in the raw
top-k, the cosine scores (use them to calibrate KB_MIN_SCORE), and whether the
expected section is in the context actually handed to the LLM.

    python scripts/eval_retrieval.py [--top-k 5]

Exits 1 if any case fails.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
load_dotenv(ROOT / ".env")

from app.config import get_settings  # noqa: E402
from app.rag.context import _section_body, build_kb_context, clean_notes  # noqa: E402
from app.rag.search import kb_search  # noqa: E402

# (query, expected kb_id, expected section prefix); kb_id None = should find nothing.
CASES: list[tuple[str, str | None, str | None]] = [
    ("How do I clear the browser cache without deleting my cookies?", "KB-BROWSER-001", "Procedure >"),
    ("My taskbar is frozen. What can I do?", "KB-WINDOWS-001", "Procedure"),
    ("How do I disable an add-in in Outlook?", "KB-OUTLOOK-001", "Disable Add-ins"),
    ("I need to install a network printer using its IP address.", "KB-PRINT-001", "Procedure"),
    ("How can I generate a battery report on Windows?", "KB-WINDOWS-002", "Procedure"),
    ("My mail merge is sending duplicate emails.", "KB-MAIL-001", "Issue: Duplicate Emails"),
    ("How do I reset my VPN password?", None, None),
]


def _matches(hit: dict, kb_id: str | None, section: str | None) -> bool:
    return hit.get("kb_id") == kb_id and str(hit.get("section") or "").startswith(section or "")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--top-k", type=int, default=5, help="raw hits to inspect per query")
    args = parser.parse_args()

    settings = get_settings()
    if not settings.has_aws_credentials():
        print("ERROR: AWS credentials required (query embeddings).", file=sys.stderr)
        return 2

    failures = 0
    positive_scores: list[float] = []
    negative_scores: list[float] = []
    print(
        f"collection={settings.qdrant_collection} top_k={settings.kb_top_k} "
        f"min_score={settings.kb_min_score} context_max_chars={settings.kb_context_max_chars}"
    )

    for query, kb_id, section in CASES:
        raw = kb_search(query, top_k=args.top_k, min_score=0.0, settings=settings)
        served = kb_search(query, settings=settings)
        context = build_kb_context(query, served, max_chars=settings.kb_context_max_chars)

        print(f"\nQ: {query}")
        print(f"   expected: {kb_id or '(no relevant knowledge)'} / {section or '-'}")
        for rank, hit in enumerate(raw, 1):
            mark = "*" if kb_id and _matches(hit, kb_id, section) else " "
            print(f"   {mark}{rank}. {hit['score']:.3f}  {hit.get('kb_id')}  [{hit.get('section') or '-'}]")

        if kb_id is None:
            if raw:
                negative_scores.append(raw[0]["score"])
            ok = context["status"] == "no_relevant_knowledge"
            print(f"   context status={context['status']} -> {'PASS' if ok else 'FAIL'}")
        else:
            rank = next((i for i, h in enumerate(raw, 1) if _matches(h, kb_id, section)), None)
            if rank:
                positive_scores.append(raw[rank - 1]["score"])
            in_context = any(
                clean_notes(_section_body(hit)) in {r["notes"] for r in context["results"]}
                for hit in served
                if _matches(hit, kb_id, section)
            )
            ok = in_context
            print(
                f"   expected section rank={rank or 'not in top-'+str(args.top_k)} "
                f"in LLM context={in_context} -> {'PASS' if ok else 'FAIL'}"
            )
        failures += 0 if ok else 1

    print(f"\n{len(CASES) - failures}/{len(CASES)} passed")
    if positive_scores and negative_scores:
        print(
            f"calibration: lowest expected-hit score={min(positive_scores):.3f}, "
            f"highest top score for no-knowledge queries={max(negative_scores):.3f}"
        )
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
