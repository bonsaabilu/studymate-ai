"""Extract text from PDF / DOCX / TXT files and clean it.

The output keeps a *page* number for PDFs so answers can cite real pages.
For DOCX and TXT files page numbers do not exist, so we use ``None``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

# --- Cleaning helpers ------------------------------------------------------ #

# A few characters that commonly appear in PDFs but confuse text models.
_REPLACEMENTS = {
    "\u00a0": " ",   # non-breaking space
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2013": "-",   # en dash
    "\u2014": "-",   # em dash
    "\ufb01": "fi",  # fi ligature
    "\ufb02": "fl",  # fl ligature
    "\x00": "",
}


def clean_text(text: str) -> str:
    """Normalise raw extracted text so it is consistent and easy to chunk."""
    if not text:
        return ""

    # Replace odd unicode characters.
    for bad, good in _REPLACEMENTS.items():
        text = text.replace(bad, good)

    # Remove control characters (keep newline, carriage return and tab).
    text = re.sub(r"[^\S\n\r\t]+", " ", text)          # collapse runs of spaces/tabs
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)

    # Re-join words that were split across lines by hyphenation ("exam-\nple").
    text = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", text)

    # Normalise line endings and trim trailing spaces on each line.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(line.rstrip() for line in text.split("\n"))

    # Collapse three or more blank lines into a single blank line.
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


@dataclass
class ExtractedPage:
    """A single page (PDF) or the whole document (DOCX / TXT)."""

    page_number: Optional[int]
    text: str


@dataclass
class ExtractedDocument:
    """The result of extracting a file."""

    pages: List[ExtractedPage] = field(default_factory=list)
    file_type: str = ""

    @property
    def full_text(self) -> str:
        return "\n\n".join(p.text for p in self.pages if p.text)

    @property
    def num_pages(self) -> int:
        return len([p for p in self.pages if p.text.strip()])


# --- Per-format extractors ------------------------------------------------- #

def extract_pdf(path: Path) -> ExtractedDocument:
    """Extract text page by page from a PDF."""
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    pages: List[ExtractedPage] = []
    for index, page in enumerate(reader.pages):
        try:
            raw = page.extract_text() or ""
        except Exception:  # a single broken page should not fail the whole file
            raw = ""
        pages.append(ExtractedPage(page_number=index + 1, text=clean_text(raw)))
    return ExtractedDocument(pages=pages, file_type="pdf")


def extract_docx(path: Path) -> ExtractedDocument:
    """Extract text from a Word document (paragraphs + tables)."""
    import docx  # python-docx

    document = docx.Document(str(path))
    parts: List[str] = [p.text for p in document.paragraphs if p.text.strip()]

    # Include table cells too, row by row.
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))

    text = clean_text("\n".join(parts))
    # DOCX has no fixed pages, so we store the whole document as one block.
    return ExtractedDocument(pages=[ExtractedPage(page_number=None, text=text)], file_type="docx")


def extract_txt(path: Path) -> ExtractedDocument:
    """Extract text from a plain-text file (trying a couple of encodings)."""
    raw = ""
    for encoding in ("utf-8", "utf-16", "latin-1"):
        try:
            raw = path.read_text(encoding=encoding)
            break
        except (UnicodeDecodeError, UnicodeError):
            continue
    text = clean_text(raw)
    return ExtractedDocument(pages=[ExtractedPage(page_number=None, text=text)], file_type="txt")


_EXTRACTORS = {
    "pdf": extract_pdf,
    "docx": extract_docx,
    "txt": extract_txt,
}


def extract(path: Path, file_type: Optional[str] = None) -> ExtractedDocument:
    """Extract text from a file, choosing the extractor by extension."""
    file_type = (file_type or path.suffix.lstrip(".")).lower()
    extractor = _EXTRACTORS.get(file_type)
    if extractor is None:
        raise ValueError(f"Unsupported file type: {file_type}")
    return extractor(path)
