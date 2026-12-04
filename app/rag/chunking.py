"""Split cleaned text into overlapping chunks.

Chunking is done *per page* so that every chunk can be traced back to the page
it came from. Sizes are measured in characters, which is simple and predictable
for a beginner to reason about.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from app.rag.extractors import ExtractedDocument

# Characters we like to break on (end of sentence / paragraph).
_BREAK_CHARS = (". ", "? ", "! ", "\n")


@dataclass
class ChunkData:
    """One chunk ready to be embedded and stored."""

    chunk_index: int
    page_number: Optional[int]
    text: str


def split_text(text: str, chunk_size: int, overlap: int) -> List[str]:
    """Split a string into overlapping pieces of roughly ``chunk_size`` chars.

    The splitter tries to end each chunk on a sentence or paragraph boundary so
    the pieces stay readable. ``overlap`` characters are repeated at the start
    of the next chunk so no information is lost at the edges.
    """
    text = text.strip()
    if not text:
        return []
    if len(text) <= chunk_size:
        return [text]

    # Keep overlap sane: it must be smaller than the chunk size.
    overlap = max(0, min(overlap, chunk_size - 1))

    chunks: List[str] = []
    start = 0
    length = len(text)

    while start < length:
        end = min(start + chunk_size, length)

        if end < length:
            # Look for a nice break point inside the last part of the window.
            window = text[start:end]
            best = -1
            for marker in _BREAK_CHARS:
                pos = window.rfind(marker)
                if pos > best:
                    best = pos
            if best > chunk_size * 0.5:
                end = start + best + 1  # keep the punctuation

        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)

        if end >= length:
            break
        # Step forward, leaving ``overlap`` characters of context behind.
        start = max(end - overlap, start + 1)

    return chunks


def chunk_document(
    document: ExtractedDocument,
    chunk_size: int,
    overlap: int,
) -> List[ChunkData]:
    """Chunk every page of an extracted document."""
    chunks: List[ChunkData] = []
    index = 0
    for page in document.pages:
        if not page.text.strip():
            continue
        for piece in split_text(page.text, chunk_size, overlap):
            chunks.append(
                ChunkData(chunk_index=index, page_number=page.page_number, text=piece)
            )
            index += 1
    return chunks
