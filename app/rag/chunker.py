"""Markdown-aware chunker for Harness documentation and YAML templates."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from app.schemas import DocumentChunk

_HEADING_1_RE = re.compile(r"^#\s+(.+)$")
_HEADING_2_RE = re.compile(r"^##\s+(.+)$")
_TAG_TOKEN_RE = re.compile(r"\b[A-Z][A-Za-z0-9]{2,}\b")


def _extract_tags(title: str, section: str, body: str) -> list[str]:
    """Extract Harness step/stage identifiers as searchable tags."""
    seen: dict[str, None] = {}
    for text in (title, section, body):
        for token in _TAG_TOKEN_RE.findall(text):
            seen.setdefault(token, None)
    return list(seen.keys())


def _chunk_id(source: str, section: str, index: int) -> str:
    digest = hashlib.sha1(f"{source}:{section}:{index}".encode("utf-8")).hexdigest()[:12]
    return f"{Path(source).stem}-{digest}"


def chunk_markdown_file(path: Path) -> list[DocumentChunk]:
    """Split a Markdown file by `##` headings while preserving code blocks and title."""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()

    doc_title = path.stem.replace("_", " ").title()
    current_section = "Overview"
    buffer: list[str] = []
    chunks: list[DocumentChunk] = []
    in_code_block = False

    def _flush() -> None:
        body = "\n".join(buffer).strip()
        if not body:
            return
        full_content = f"# {doc_title}\n## {current_section}\n\n{body}"
        chunks.append(
            DocumentChunk(
                id=_chunk_id(path.name, current_section, len(chunks)),
                source=path.name,
                title=doc_title,
                section=current_section,
                tags=_extract_tags(doc_title, current_section, body),
                content=full_content,
            )
        )

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code_block = not in_code_block
            buffer.append(line)
            continue

        if not in_code_block:
            h1_match = _HEADING_1_RE.match(stripped)
            if h1_match:
                doc_title = h1_match.group(1).strip()
                continue

            h2_match = _HEADING_2_RE.match(stripped)
            if h2_match:
                _flush()
                buffer.clear()
                current_section = h2_match.group(1).strip()
                continue

        buffer.append(line)

    _flush()
    return chunks


def load_harness_chunks(docs_dir: Path) -> list[DocumentChunk]:
    """Load and chunk all Markdown files in `docs_dir` sorted by filename."""
    if not docs_dir.exists():
        raise FileNotFoundError(f"Harness docs directory not found: {docs_dir}")

    chunks: list[DocumentChunk] = []
    for path in sorted(docs_dir.glob("*.md")):
        chunks.extend(chunk_markdown_file(path))
    return chunks
