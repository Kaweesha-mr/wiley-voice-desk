from __future__ import annotations

from pathlib import Path

from app.ingest.chunker import chunk_markdown
from app.rag.context import NO_MATCH_HINT, build_kb_context, filter_by_score

KB_DIR = Path(__file__).resolve().parents[2] / "data" / "kb"


def _hit(chunk, score: float) -> dict:
    """Shape of an app.rag.search.kb_search result for a chunk."""
    return {
        "score": score,
        "kb_id": chunk.kb_id,
        "title": chunk.title,
        "section": chunk.section,
        "content": chunk.content,
    }


def _chunk(name: str, section: str):
    path = KB_DIR / name
    chunks = chunk_markdown(path.read_text(encoding="utf-8"), source_file=path.name)
    return next(c for c in chunks if c.section == section)


def test_whole_procedure_reaches_llm_without_markdown_or_breadcrumb():
    chrome = _chunk("KB-BROWSER-001-clearing-browser-cache.md", "Procedure > Google Chrome")
    ctx = build_kb_context("clear cache keep cookies", [_hit(chrome, 0.61)], max_chars=3000)

    assert ctx["status"] == "ok"
    item = ctx["results"][0]
    assert "article" not in item and "section" not in item
    notes = item["notes"]
    assert notes.startswith("1. Open Chrome.")
    assert "6. Uncheck Cookies and other site data and Browsing history" in notes
    assert "8. Close and reopen Chrome (recommended)." in notes
    assert "**" not in notes


def test_code_fence_markers_are_removed_but_command_kept():
    battery = _chunk("KB-WINDOWS-002-generate-battery-report.md", "Procedure")
    notes = build_kb_context("battery", [_hit(battery, 0.7)], max_chars=3000)["results"][0]["notes"]
    assert "powercfg /batteryreport" in notes
    assert "```" not in notes


def test_no_results_returns_explicit_no_knowledge_status():
    ctx = build_kb_context("reset my VPN password", [], max_chars=3000)
    assert ctx["status"] == "no_relevant_knowledge"
    assert ctx["results"] == []
    assert ctx["speaker_hint"] == NO_MATCH_HINT
    assert "error" not in ctx


def test_filter_by_score_drops_hits_below_threshold():
    hits = [{"score": 0.6}, {"score": 0.25}, {"score": 0.1}, {"score": None}]
    assert filter_by_score(hits, 0.25) == [{"score": 0.6}, {"score": 0.25}]


def test_duplicate_sections_are_returned_once():
    duplicate = _chunk("KB-MAIL-001-mail-merge-issues.md", "Issue: Duplicate Emails")
    ctx = build_kb_context("dupes", [_hit(duplicate, 0.7), _hit(duplicate, 0.69)], max_chars=3000)
    assert ctx["count"] == 1


def test_budget_keeps_whole_sections_and_skips_ones_that_do_not_fit():
    big = {"score": 0.9, "title": "A", "section": "S1", "content": "A > S1\n\n" + "x" * 80}
    too_big = {"score": 0.8, "title": "B", "section": "S2", "content": "B > S2\n\n" + "y" * 80}
    small = {"score": 0.7, "title": "C", "section": "S3", "content": "C > S3\n\nshort"}
    ctx = build_kb_context("q", [big, too_big, small], max_chars=100)
    assert [r["section"] for r in ctx["results"]] == ["S1", "S3"]


def test_oversized_top_hit_is_truncated_on_a_line_boundary():
    content = "T > S\n\n" + "\n".join(f"{i}. step text here" for i in range(1, 20))
    ctx = build_kb_context("q", [{"score": 0.9, "title": "T", "section": "S", "content": content}], max_chars=60)
    notes = ctx["results"][0]["notes"]
    assert notes.endswith("…")
    assert len(notes) <= 61
    assert all(line.endswith("step text here") for line in notes[:-1].splitlines())


def test_legacy_chunks_without_section_keep_full_content():
    legacy = {"score": 0.5, "title": "Old", "content": "### Google Chrome\n\n1. Open Chrome."}
    notes = build_kb_context("q", [legacy], max_chars=3000)["results"][0]["notes"]
    assert notes == "Google Chrome\n\n1. Open Chrome."
