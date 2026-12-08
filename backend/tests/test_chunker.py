from __future__ import annotations

from pathlib import Path

import pytest

from app.ingest.chunker import chunk_markdown, load_kb_dir, parse_front_matter

KB_DIR = Path(__file__).resolve().parents[2] / "data" / "kb"
KB_FILES = sorted(KB_DIR.glob("KB-*.md"))


def _chunks(name: str):
    path = KB_DIR / name
    return chunk_markdown(path.read_text(encoding="utf-8"), source_file=path.name)


def _by_section(chunks, section: str):
    matches = [c for c in chunks if c.section == section]
    assert len(matches) == 1, [c.section for c in chunks]
    return matches[0]


def test_parse_front_matter_scalars_and_lists():
    meta, body = parse_front_matter(
        "---\nid: KB-X-1\ntitle: \"Quoted Title\"\nsupported_systems:\n  - A\n  - B\n"
        "tags: [one, two]\n---\n# Heading\nBody\n"
    )
    assert meta == {
        "id": "KB-X-1",
        "title": "Quoted Title",
        "supported_systems": ["A", "B"],
        "tags": ["one", "two"],
    }
    assert body == "# Heading\nBody\n"


def test_parse_front_matter_absent_returns_text_unchanged():
    text = "# Title\n---\nnot front matter\n"
    assert parse_front_matter(text) == ({}, text)


@pytest.mark.parametrize("path", KB_FILES, ids=lambda p: p.name)
def test_kb_articles_have_no_front_matter_or_heading_only_chunks(path: Path):
    chunks = chunk_markdown(path.read_text(encoding="utf-8"), source_file=path.name)
    meta, _ = parse_front_matter(path.read_text(encoding="utf-8"))

    assert chunks
    for chunk in chunks:
        assert "\nid: KB-" not in chunk.content
        assert not chunk.content.startswith("---")
        breadcrumb, _, body = chunk.content.partition("\n\n")
        assert breadcrumb.startswith(meta["title"])
        assert body.strip(), f"empty section chunk: {chunk.content!r}"
        assert chunk.kb_id == meta["id"]
        assert chunk.category == meta["category"]
        assert chunk.metadata["subcategory"] == meta["subcategory"]
        assert chunk.metadata["supported_systems"] == meta["supported_systems"]


def test_browser_procedures_are_whole_and_independent():
    chunks = _chunks("KB-BROWSER-001-clearing-browser-cache.md")
    chrome = _by_section(chunks, "Procedure > Google Chrome")
    assert chrome.content.startswith(
        "Clearing Browser Cache to Resolve Web Application Issues > Procedure > Google Chrome\n\n"
    )
    assert "Uncheck **Cookies and other site data**" in chrome.content
    assert "8. Close and reopen Chrome (recommended)." in chrome.content
    assert "Edge" not in chrome.content
    _by_section(chunks, "Procedure > Microsoft Edge")
    _by_section(chunks, "Procedure > Mozilla Firefox")


def test_outlook_disable_and_enable_are_separate_chunks():
    chunks = _chunks("KB-OUTLOOK-001-manage-add-ins.md")
    disable = _by_section(chunks, "Disable Add-ins")
    enable = _by_section(chunks, "Enable Add-ins")
    assert "Uncheck the add-in you want to disable" in disable.content
    assert "toggle it off" in disable.content
    assert "enable" not in disable.content.split("\n\n", 1)[1].lower()
    assert "Check the add-in you want to enable" in enable.content


def test_small_multi_step_procedure_stays_in_one_chunk():
    chunks = _chunks("KB-PRINT-001-add-network-printer-ip.md")
    procedure = _by_section(chunks, "Procedure")
    for step in range(1, 6):
        assert f"### Step {step}:" in procedure.content


def test_oversized_section_splits_on_lines_with_breadcrumb_repeated():
    steps = "\n".join(f"{i}. Do the thing number {i} carefully." for i in range(1, 40))
    chunks = chunk_markdown(f"# Big\n\n## Procedure\n\n{steps}\n", source_file="big.md", max_chars=300)

    assert len(chunks) > 1
    seen_lines: list[str] = []
    for chunk in chunks:
        assert len(chunk.content) <= 300
        breadcrumb, _, body = chunk.content.partition("\n\n")
        assert breadcrumb == "Big > Procedure"
        seen_lines += body.splitlines()
    assert seen_lines == steps.splitlines()


def test_hash_lines_inside_code_fences_are_not_headings():
    text = "# T\n\n## Procedure\n\n```bash\n# not a heading\necho hi\n```\n"
    chunks = chunk_markdown(text, source_file="t.md")
    assert [c.section for c in chunks] == ["Procedure"]
    assert "# not a heading" in chunks[0].content


def test_legacy_header_lines_become_metadata():
    text = (
        "# Old Article\nCategory: Wiley JSM Operations\nAudience: Wiley employees\n"
        "Status: Approved\n\nIntro text.\n\n## Steps\n\n1. Do it.\n"
    )
    chunks = chunk_markdown(text, source_file="old-article.md")
    assert chunks[0].kb_id == "old-article"
    assert chunks[0].category == "Wiley JSM Operations"
    assert chunks[0].metadata == {"audience": "Wiley employees", "status": "Approved"}
    assert all("Category:" not in c.content for c in chunks)
    assert [c.section for c in chunks] == ["", "Steps"]


def test_reingest_produces_stable_unique_chunk_keys():
    first = load_kb_dir(KB_DIR)
    second = load_kb_dir(KB_DIR)
    keys = [(c.source_file, c.chunk_index) for c in first]
    assert len(keys) == len(set(keys))
    assert keys == [(c.source_file, c.chunk_index) for c in second]
    assert [c.content for c in first] == [c.content for c in second]
