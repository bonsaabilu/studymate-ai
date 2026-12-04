"""Tests for text chunking."""

from __future__ import annotations

from app.rag.chunking import chunk_document, split_text
from app.rag.extractors import ExtractedDocument, ExtractedPage


def test_short_text_returns_single_chunk():
    assert split_text("hello world", 100, 20) == ["hello world"]


def test_blank_text_returns_no_chunks():
    assert split_text("    \n  ", 100, 20) == []


def test_long_text_is_split_into_readable_overlapping_chunks():
    text = "Sentence number one is here. " * 40
    chunks = split_text(text, 120, 30)
    assert len(chunks) > 1
    assert all(len(chunk) <= 120 for chunk in chunks)
    # Overlap means consecutive chunks share some text.
    assert chunks[0][-10:] in chunks[1] or chunks[1][:10] in chunks[0]


def test_chunk_document_keeps_page_numbers_and_order():
    document = ExtractedDocument(
        pages=[
            ExtractedPage(page_number=1, text="First page content."),
            ExtractedPage(page_number=2, text="Second page content."),
        ],
        file_type="pdf",
    )
    chunks = chunk_document(document, 200, 40)
    assert [chunk.page_number for chunk in chunks] == [1, 2]
    assert [chunk.chunk_index for chunk in chunks] == [0, 1]
