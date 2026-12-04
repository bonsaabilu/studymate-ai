"""Tests for text extraction (TXT / DOCX / PDF) and text cleaning."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.rag.extractors import clean_text, extract


def make_pdf(path: Path, text: str = "Hello StudyMate PDF") -> Path:
    """Write a tiny but valid single-page PDF containing ``text``."""
    content = f"BT /F1 24 Tf 72 700 Td ({text}) Tj ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{index} 0 obj\n".encode() + body + b"\nendobj\n"

    xref_offset = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += b"trailer\n<< /Size " + str(len(objects) + 1).encode() + b" /Root 1 0 R >>\n"
    out += b"startxref\n" + str(xref_offset).encode() + b"\n%%EOF"

    path.write_bytes(bytes(out))
    return path


def make_docx(path: Path, paragraphs, table=None) -> Path:
    import docx

    document = docx.Document()
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    if table:
        doc_table = document.add_table(rows=0, cols=len(table[0]))
        for row in table:
            cells = doc_table.add_row().cells
            for cell, value in zip(cells, row):
                cell.text = value
    document.save(str(path))
    return path


# --------------------------------------------------------------------------- #
# clean_text
# --------------------------------------------------------------------------- #
def test_clean_text_replaces_special_characters():
    assert "\u00a0" not in clean_text("a\u00a0b")
    assert clean_text("it\u2019s") == "it's"


def test_clean_text_collapses_blank_lines_and_joins_hyphenation():
    assert clean_text("a\n\n\n\nb") == "a\n\nb"
    assert clean_text("exam-\nple") == "example"


# --------------------------------------------------------------------------- #
# TXT
# --------------------------------------------------------------------------- #
def test_extract_txt(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("Line one.\nLine two.", encoding="utf-8")
    document = extract(path)
    assert document.file_type == "txt"
    assert document.num_pages == 1
    assert "Line two." in document.full_text


# --------------------------------------------------------------------------- #
# DOCX
# --------------------------------------------------------------------------- #
def test_extract_docx_includes_paragraphs_and_tables(tmp_path):
    path = make_docx(
        tmp_path / "notes.docx",
        ["StudyMate introduction", "Chunking keeps context."],
        table=[["Term", "Meaning"], ["RAG", "Retrieval augmented generation"]],
    )
    document = extract(path)
    assert document.file_type == "docx"
    text = document.full_text
    assert "StudyMate introduction" in text
    assert "RAG" in text and "Retrieval augmented generation" in text


# --------------------------------------------------------------------------- #
# PDF
# --------------------------------------------------------------------------- #
def test_extract_pdf_reads_page_text(tmp_path):
    path = make_pdf(tmp_path / "doc.pdf", "Photosynthesis occurs in chloroplasts")
    document = extract(path)
    assert document.file_type == "pdf"
    assert document.num_pages == 1
    assert document.pages[0].page_number == 1
    assert "chloroplasts" in document.full_text


# --------------------------------------------------------------------------- #
# Dispatcher
# --------------------------------------------------------------------------- #
def test_extract_rejects_unknown_type(tmp_path):
    path = tmp_path / "file.xyz"
    path.write_text("data", encoding="utf-8")
    with pytest.raises(ValueError):
        extract(path)
