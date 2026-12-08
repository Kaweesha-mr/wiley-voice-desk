from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from app.ingest.confluence_doc import slugify_title

# Front-matter keys copied into the Qdrant payload (besides id/title/category).
METADATA_KEYS = ("subcategory", "content_type", "status", "audience", "supported_systems")

# Header lines emitted by confluence_doc_to_markdown (legacy KB format).
_LEGACY_META_RE = re.compile(r"^(category|audience|status)\s*:\s*(.*)$", re.I)
_FRONT_MATTER_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")


@dataclass
class KbChunk:
    kb_id: str
    title: str
    category: str
    source_file: str
    chunk_index: int
    # Text that is embedded and returned to the LLM: breadcrumb line + section body.
    content: str
    # Heading path inside the article, e.g. "Disable Add-ins > Outlook Desktop App".
    section: str = ""
    metadata: dict[str, str | list[str]] = field(default_factory=dict)


@dataclass
class _Section:
    level: int
    heading: str
    body: list[str] = field(default_factory=list)
    children: list[_Section] = field(default_factory=list)


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def parse_front_matter(text: str) -> tuple[dict[str, str | list[str]], str]:
    """Split a leading YAML front-matter block from markdown.

    Supports the flat ``key: value`` and ``key:`` + ``- item`` list forms used by
    the KB articles; returns ({}, text) when there is no front matter.
    """
    text = text.lstrip("\ufeff")
    match = _FRONT_MATTER_RE.match(text)
    if not match:
        return {}, text

    meta: dict[str, str | list[str]] = {}
    list_key: str | None = None
    for raw in match.group(1).splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("- ") and list_key is not None:
            items = meta[list_key]
            assert isinstance(items, list)
            items.append(_unquote(stripped[2:]))
            continue
        key, sep, value = raw.partition(":")
        if not sep:
            continue
        key = key.strip()
        value = value.strip()
        if value.startswith("[") and value.endswith("]"):
            meta[key] = [_unquote(v) for v in value[1:-1].split(",") if v.strip()]
            list_key = None
        elif value:
            meta[key] = _unquote(value)
            list_key = None
        else:
            meta[key] = []
            list_key = key
    return meta, text[match.end():]


def _parse_sections(body: str) -> _Section:
    """Build a heading tree; '#' lines inside fenced code blocks are not headings."""
    root = _Section(level=0, heading="")
    stack = [root]
    in_fence = False
    for line in body.splitlines():
        if _FENCE_RE.match(line):
            in_fence = not in_fence
        heading = None if in_fence else _HEADING_RE.match(line)
        if heading:
            node = _Section(level=len(heading.group(1)), heading=heading.group(2).strip())
            while stack[-1].level >= node.level:
                stack.pop()
            stack[-1].children.append(node)
            stack.append(node)
        else:
            stack[-1].body.append(line)
    return root


def _clean_lines(lines: list[str]) -> str:
    """Drop Confluence-export noise (lone bullets) and collapse blank runs."""
    kept = [ln.rstrip() for ln in lines if ln.strip() not in {"-", "*", "•"}]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()


def _render(node: _Section) -> str:
    """Section body plus all descendant sections (with their headings)."""
    parts = [_clean_lines(node.body)]
    for child in node.children:
        child_text = _render(child)
        if child_text:
            parts.append(f"{'#' * child.level} {child.heading}\n{child_text}")
    return "\n\n".join(p for p in parts if p)


def _split_text(text: str, budget: int) -> list[str]:
    """Greedy pack whole lines into pieces <= budget; words only split as last resort."""
    pieces: list[str] = []
    current = ""
    for line in text.splitlines():
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) <= budget:
            current = candidate
            continue
        if current.strip():
            pieces.append(current.strip())
        current = line
        while len(current) > budget:
            cut = current.rfind(" ", 0, budget)
            cut = cut if cut > 0 else budget
            pieces.append(current[:cut].strip())
            current = current[cut:].strip()
    if current.strip():
        pieces.append(current.strip())
    return pieces


def _collect(
    node: _Section,
    path: list[str],
    *,
    budget_for: Callable[[list[str]], int],
    out: list[tuple[list[str], str]],
) -> None:
    """Emit a whole subtree when it fits; otherwise its own body, then each child."""
    whole = _render(node)
    if not whole:
        return
    if len(whole) <= budget_for(path):
        out.append((path, whole))
        return
    own = _clean_lines(node.body)
    for piece in _split_text(own, budget_for(path)) if own else []:
        out.append((path, piece))
    for child in node.children:
        _collect(child, path + [child.heading], budget_for=budget_for, out=out)


def _legacy_metadata(intro_lines: list[str]) -> tuple[dict[str, str], list[str]]:
    """Pull 'Category:/Audience:/Status:' header lines out of a legacy article intro."""
    meta: dict[str, str] = {}
    kept: list[str] = []
    for line in intro_lines:
        match = _LEGACY_META_RE.match(line.strip())
        if match and match.group(1).lower() not in meta:
            meta[match.group(1).lower()] = match.group(2).strip()
        else:
            kept.append(line)
    return meta, kept


def chunk_markdown(
    text: str,
    *,
    source_file: str,
    max_chars: int = 1200,
) -> list[KbChunk]:
    """Split a KB article into section-aware chunks.

    Every chunk starts with a breadcrumb line ("Article title > Section > Subsection")
    so it is self-describing for embeddings and for the LLM. Sections below the
    article title are kept whole when they fit in ``max_chars`` (so a procedure is
    not fragmented); larger sections are split into child sections, and only text
    that still does not fit is split on line boundaries.
    """
    front, body = parse_front_matter(text)
    root = _parse_sections(body)

    # The article H1 is the title; its children are the top-level sections.
    h1 = next((c for c in root.children if c.level == 1), None)
    title_meta = str(front.get("title") or "").strip()
    title = title_meta or (h1.heading if h1 else "")
    # Strip legacy "KB-001: " prefixes if present
    title = re.sub(r"^KB-\d+\s*:\s*", "", title).strip() or title
    if not title:
        title = Path(source_file).stem.replace("+", " ").replace("-", " ").strip() or "Untitled"

    intro_lines = list(root.body)
    top_sections: list[_Section] = []
    for child in root.children:
        if child is h1:
            intro_lines += child.body
            top_sections += child.children
        else:
            top_sections.append(child)

    legacy, intro_lines = _legacy_metadata(intro_lines)
    metadata: dict[str, str | list[str]] = {
        k: front[k] for k in METADATA_KEYS if front.get(k) not in (None, "", [])
    }
    for key in ("audience", "status"):
        if key in legacy and key not in metadata:
            metadata[key] = legacy[key]
    category = str(front.get("category") or legacy.get("category") or "").strip()
    kb_id = str(front.get("id") or "").strip() or slugify_title(title)

    def breadcrumb(path: list[str]) -> str:
        return " > ".join([title, *path])

    def budget_for(path: list[str]) -> int:
        return max(200, max_chars - len(breadcrumb(path)) - 2)

    sections: list[tuple[list[str], str]] = []
    intro = _clean_lines(intro_lines)
    for piece in _split_text(intro, budget_for([])) if intro else []:
        sections.append(([], piece))
    for top in top_sections:
        _collect(top, [top.heading], budget_for=budget_for, out=sections)

    return [
        KbChunk(
            kb_id=kb_id,
            title=title,
            category=category,
            source_file=source_file,
            chunk_index=idx,
            content=f"{breadcrumb(path)}\n\n{piece}",
            section=" > ".join(path),
            metadata=dict(metadata),
        )
        for idx, (path, piece) in enumerate(sections)
    ]


def load_kb_dir(kb_dir: Path) -> list[KbChunk]:
    """Load KB articles from *.md; convert Confluence *.doc exports when needed.

    The Docker compose mount for data/kb is read-only, so conversion prefers
    in-memory markdown when writing sibling *.md files is not possible.
    """
    from app.ingest.confluence_doc import confluence_doc_to_markdown

    all_chunks: list[KbChunk] = []
    seen_sources: set[str] = set()

    for path in sorted(kb_dir.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        all_chunks.extend(chunk_markdown(text, source_file=path.name))
        seen_sources.add(path.name)

    for path in sorted(kb_dir.glob("*.doc")):
        try:
            md = confluence_doc_to_markdown(path)
        except Exception:
            continue
        title_line = next(
            (ln[2:].strip() for ln in md.splitlines() if ln.startswith("# ")),
            path.stem,
        )
        source_name = f"{slugify_title(title_line)}.md"
        if source_name in seen_sources:
            continue
        # Best-effort write for host/dev; ignore read-only mounts
        try:
            out = kb_dir / source_name
            if not out.exists():
                out.write_text(md, encoding="utf-8")
        except OSError:
            pass
        all_chunks.extend(chunk_markdown(md, source_file=source_name))
        seen_sources.add(source_name)

    return all_chunks
