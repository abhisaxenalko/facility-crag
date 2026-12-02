"""Heading- and table-aware chunking.

- Splits on Markdown headings and keeps the heading path as context on every chunk.
- Never splits inside a table; oversized tables are split by rows, repeating the header row
  (important for Excel PM checklists and fault-code tables).
- Target is about 700 tokens with about 80 tokens of overlap (approximated as 4 characters per token)."""

import re
from dataclasses import dataclass

from .parsers import ParsedDocument

TARGET_CHARS = 700 * 4
OVERLAP_CHARS = 80 * 4
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")


@dataclass(slots=True)
class TextChunk:
    text: str
    page: int | None
    heading: str


def _blocks(md: str) -> list[str]:
    """Paragraphs and whole tables as atomic blocks."""
    blocks: list[str] = []
    cur: list[str] = []
    in_table = False
    for line in md.splitlines():
        is_table = line.lstrip().startswith("|")
        if (not line.strip() and not in_table) or (is_table != in_table and cur):
            if cur:
                blocks.append("\n".join(cur))
            cur = []
        if line.strip():
            cur.append(line)
        in_table = is_table
    if cur:
        blocks.append("\n".join(cur))
    return blocks


def _split_table(table: str) -> list[str]:
    lines = table.splitlines()
    header = (
        lines[:2] if len(lines) > 1 and set(lines[1].replace("|", "").strip()) <= set("-: ") else lines[:1]
    )
    rows = lines[len(header) :]
    parts: list[str] = []
    cur: list[str] = []
    size = sum(len(h) for h in header)
    for r in rows:
        if cur and size + len(r) > TARGET_CHARS:
            parts.append("\n".join(header + cur))
            cur, size = [], sum(len(h) for h in header)
        cur.append(r)
        size += len(r)
    if cur or not parts:
        parts.append("\n".join(header + cur))
    return parts


def _split_long(text: str) -> list[str]:
    out, start = [], 0
    while start < len(text):
        end = min(len(text), start + TARGET_CHARS)
        if end < len(text):
            cut = text.rfind(". ", start, end)
            end = cut + 1 if cut > start + TARGET_CHARS // 2 else end
        out.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - OVERLAP_CHARS, start + 1)
    return out


def chunk_document(doc: ParsedDocument, title: str) -> list[TextChunk]:
    chunks: list[TextChunk] = []
    for page in doc.pages:
        headings: list[str] = []
        buf: list[str] = []

        def flush(
            buf: list[str] = buf, headings: list[str] = headings, page_no: int | None = page.number
        ) -> None:
            if buf:
                path = " > ".join([title, *headings])
                chunks.append(TextChunk(text="\n\n".join(buf), page=page_no, heading=path))
                buf.clear()

        for block in _blocks(page.markdown):
            m = _HEADING.match(block.splitlines()[0])
            if m and len(block.splitlines()) == 1:
                flush()
                level = len(m[1])
                headings[:] = headings[: level - 1] + [m[2].strip()]
                continue
            pieces = (
                _split_table(block)
                if block.lstrip().startswith("|")
                else (_split_long(block) if len(block) > TARGET_CHARS else [block])
            )
            for piece in pieces:
                if sum(len(b) for b in buf) + len(piece) > TARGET_CHARS:
                    flush()
                buf.append(piece)
        flush()
    return [c for c in chunks if c.text.strip()]
