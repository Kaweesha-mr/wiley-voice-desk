"""Convert Confluence Word/MIME .doc exports into clean markdown for ingest."""

from __future__ import annotations

import email
import quopri
import re
from html.parser import HTMLParser
from pathlib import Path


class _HtmlToText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skip = 0
        self._in_title = False
        self.title = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style"):
            self.skip += 1
            return
        if tag == "title":
            self._in_title = True
        if tag in ("p", "div", "br", "tr"):
            self.parts.append("\n")
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag in ("h1", "h2", "h3", "h4"):
            level = int(tag[1])
            self.parts.append("\n" + ("#" * level) + " ")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self.skip:
            self.skip -= 1
            return
        if tag == "title":
            self._in_title = False
        if tag in ("p", "div", "h1", "h2", "h3", "h4", "li", "tr"):
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.skip:
            return
        text = data.replace("\xa0", " ")
        if not text.strip():
            return
        if self._in_title:
            self.title += text
        else:
            self.parts.append(text)


def _extract_html(raw: bytes) -> str | None:
    msg = email.message_from_bytes(raw)
    for part in msg.walk():
        if part.get_content_type() != "text/html":
            continue
        encoding = (part.get("Content-Transfer-Encoding") or "").lower()
        payload = part.get_payload(decode=False)
        if encoding == "quoted-printable":
            if isinstance(payload, str):
                return quopri.decodestring(payload.encode("latin1", "replace")).decode(
                    "utf-8", "replace"
                )
            if isinstance(payload, bytes):
                return quopri.decodestring(payload).decode("utf-8", "replace")
        decoded = part.get_payload(decode=True)
        if isinstance(decoded, bytes):
            return decoded.decode("utf-8", "replace")
        if isinstance(decoded, str):
            return decoded
    return None


def confluence_doc_to_markdown(path: Path, *, category: str = "Wiley JSM Operations") -> str:
    html_body = _extract_html(path.read_bytes())
    if not html_body:
        raise ValueError(f"No HTML body in Confluence export: {path.name}")

    html_body = html_body.replace("=\n", "").replace("=3D", "=")
    parser = _HtmlToText()
    parser.feed(html_body)

    fallback_title = path.stem.replace("+", " ").replace("_", " ").strip()
    title = (parser.title or fallback_title).strip()
    text = "".join(parser.parts)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    for noise in (
        "Exported From Confluence",
        "Skip to main content",
        "Open sidebar",
    ):
        text = text.replace(noise, "")

    # Avoid duplicating the H1 if the body already starts with the same heading
    body = text
    if body.lstrip().startswith("# "):
        first_line, _, rest = body.lstrip().partition("\n")
        if first_line[2:].strip().lower() == title.lower():
            body = rest.strip()

    return (
        f"# {title}\n"
        f"Category: {category}\n"
        f"Audience: Wiley employees\n"
        f"Status: Approved\n\n"
        f"{body}\n"
    )


def slugify_title(title: str, *, max_len: int = 80) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return (slug[:max_len].rstrip("-") or "article")


def convert_kb_docs(kb_dir: Path, *, category: str = "Wiley JSM Operations") -> list[Path]:
    """Convert each *.doc Confluence export in kb_dir into a sibling *.md file."""
    written: list[Path] = []
    for path in sorted(kb_dir.glob("*.doc")):
        md = confluence_doc_to_markdown(path, category=category)
        title_line = next((ln[2:].strip() for ln in md.splitlines() if ln.startswith("# ")), path.stem)
        out = kb_dir / f"{slugify_title(title_line)}.md"
        out.write_text(md, encoding="utf-8")
        written.append(out)
    return written
