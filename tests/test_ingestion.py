"""Tests for the document ingestion pipeline (validation, dedupe, indexing, resume)."""

from __future__ import annotations

import uuid

from app.database import Chunk, Document, SessionLocal
from app.rag.ingestion import (
    process_document,
    purge_document,
    register_upload,
    validate_upload,
)
from app.rag.vectorstore import get_vector_store


def _unique_text() -> str:
    return (
        uuid.uuid4().hex
        + ". Photosynthesis converts light energy into chemical energy inside "
        "the chloroplasts. Oxygen is released as a by-product."
    )


def _cleanup(document_id: str) -> None:
    db = SessionLocal()
    try:
        document = db.get(Document, document_id)
        if document is not None:
            purge_document(db, document)
    finally:
        db.close()


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
def test_validate_upload_rejects_unsupported_extension():
    assert validate_upload("resume.md", b"some text") is not None


def test_validate_upload_rejects_empty_file():
    assert validate_upload("empty.txt", b"") is not None


def test_validate_upload_accepts_supported_file():
    assert validate_upload("notes.txt", b"hello") is None


def test_register_upload_rejects_bad_type():
    db = SessionLocal()
    try:
        document, status, message = register_upload(db, "bad.md", b"hello")
    finally:
        db.close()
    assert document is None
    assert status == "rejected"
    assert "Unsupported" in message


# --------------------------------------------------------------------------- #
# Duplicate detection
# --------------------------------------------------------------------------- #
def test_duplicate_upload_is_detected():
    data = _unique_text().encode("utf-8")
    db = SessionLocal()
    try:
        first, first_status, _ = register_upload(db, "dup.txt", data)
        second, second_status, _ = register_upload(db, "dup.txt", data)
    finally:
        db.close()

    assert first_status == "created"
    assert second_status == "duplicate"
    assert second.id == first.id
    _cleanup(first.id)


# --------------------------------------------------------------------------- #
# Indexing
# --------------------------------------------------------------------------- #
def test_process_document_indexes_chunks_and_vectors():
    db = SessionLocal()
    try:
        document, status, _ = register_upload(db, "study.txt", _unique_text().encode("utf-8"))
    finally:
        db.close()
    assert status == "created"

    process_document(document.id)

    db = SessionLocal()
    try:
        stored = db.get(Document, document.id)
        assert stored.status == "indexed"
        assert stored.num_chunks >= 1
        chunks = db.query(Chunk).filter(Chunk.document_id == document.id).all()
        assert chunks and all(chunk.embedded for chunk in chunks)
    finally:
        db.close()

    # The same chunks must also be present in the vector store.
    assert get_vector_store().count_for_document(document.id) == stored.num_chunks
    _cleanup(document.id)


def test_ingestion_resumes_from_saved_chunk_rows():
    """If the process stopped after saving chunks, re-running embeds them."""
    text = _unique_text()
    db = SessionLocal()
    try:
        document, _, _ = register_upload(db, "resume.txt", text.encode("utf-8"))
        # Simulate an interruption: chunks exist but are not embedded yet.
        document.status = "processing"
        db.add(
            Chunk(
                id=f"{document.id}:0",
                document_id=document.id,
                chunk_index=0,
                page_number=None,
                text=text,
                char_count=len(text),
                embedded=False,
            )
        )
        db.commit()
        document_id = document.id
    finally:
        db.close()

    process_document(document_id)

    db = SessionLocal()
    try:
        stored = db.get(Document, document_id)
        assert stored.status == "indexed"
        chunks = db.query(Chunk).filter(Chunk.document_id == document_id).all()
        assert chunks and all(chunk.embedded for chunk in chunks)
    finally:
        db.close()

    _cleanup(document_id)


def test_purge_removes_document_chunks_and_vectors():
    db = SessionLocal()
    try:
        document, _, _ = register_upload(db, "gone.txt", _unique_text().encode("utf-8"))
    finally:
        db.close()

    process_document(document.id)
    assert get_vector_store().count_for_document(document.id) >= 1

    db = SessionLocal()
    try:
        stored = db.get(Document, document.id)
        purge_document(db, stored)
    finally:
        db.close()

    db = SessionLocal()
    try:
        assert db.get(Document, document.id) is None
        assert db.query(Chunk).filter(Chunk.document_id == document.id).count() == 0
    finally:
        db.close()
    assert get_vector_store().count_for_document(document.id) == 0
