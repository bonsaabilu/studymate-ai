"""Document ingestion pipeline.

Steps for every uploaded file::

    validate -> deduplicate -> save -> extract -> clean -> chunk
             -> store chunk rows (SQLite) -> embed locally -> store vectors (Chroma)

Ingestion is **resumable**: chunk rows are saved *before* embedding starts, and
each chunk is flagged ``embedded=True`` only after its vector is safely stored.
If the process stops halfway (or Gemini/local errors occur elsewhere), re-running
``process_document`` continues from the first chunk that is not embedded yet,
without re-extracting the original file.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import List, Optional, Tuple

from app.config import get_settings
from app.database import Chunk, Document, SessionLocal
from app.rag.chunking import chunk_document
from app.rag.embeddings import get_embedding_service
from app.rag.extractors import extract
from app.rag.vectorstore import get_vector_store

logger = logging.getLogger(__name__)


def sha256_of_bytes(data: bytes) -> str:
    """Return the SHA-256 hash of the file bytes (used for duplicate detection)."""
    return hashlib.sha256(data).hexdigest()


def validate_upload(filename: str, data: bytes) -> Optional[str]:
    """Return an error message if the upload is invalid, otherwise ``None``."""
    settings = get_settings()
    suffix = Path(filename).suffix.lower()
    if suffix not in settings.allowed_extensions:
        allowed = ", ".join(settings.allowed_extensions)
        return f"Unsupported file type '{suffix or 'unknown'}'. Allowed types: {allowed}."
    if not data:
        return "The file is empty."
    if len(data) > settings.max_upload_bytes:
        return f"The file is larger than the {settings.max_upload_mb} MB limit."
    return None


def _delete_files(document: Document) -> None:
    """Remove the raw file from disk if it still exists."""
    if document.stored_path:
        path = Path(document.stored_path)
        if path.exists():
            try:
                path.unlink()
            except OSError:
                logger.warning("Could not delete file %s", path)


def purge_document(db, document: Document) -> None:
    """Remove a document from Chroma, disk and the database."""
    try:
        get_vector_store().delete_document(document.id)
    except Exception:  # the vector store may not have the doc yet
        logger.warning("Failed to delete vectors for %s", document.id)
    _delete_files(document)
    db.delete(document)  # cascades to the chunk rows
    db.commit()


def register_upload(db, filename: str, data: bytes) -> Tuple[Optional[Document], str, str]:
    """Validate, deduplicate and store an uploaded file.

    Returns ``(document, status, message)`` where ``status`` is one of
    ``"created"``, ``"duplicate"`` or ``"rejected"``.
    """
    settings = get_settings()

    error = validate_upload(filename, data)
    if error:
        return None, "rejected", error

    file_hash = sha256_of_bytes(data)
    existing = db.query(Document).filter(Document.file_hash == file_hash).first()
    if existing is not None and existing.status != "failed":
        return existing, "duplicate", f"'{filename}' is already in your library."

    if existing is not None:
        # A previous attempt failed — clear it so we can try again cleanly.
        purge_document(db, existing)

    document_id = uuid.uuid4().hex
    suffix = Path(filename).suffix.lower()
    stored_path = settings.upload_dir / f"{document_id}{suffix}"
    stored_path.write_bytes(data)

    document = Document(
        id=document_id,
        filename=filename,
        file_hash=file_hash,
        file_type=suffix.lstrip("."),
        size_bytes=len(data),
        status="pending",
        stored_path=str(stored_path),
    )
    db.add(document)
    db.commit()
    db.refresh(document)
    return document, "created", f"'{filename}' uploaded."


def _chunk_rows(db, document_id: str) -> List[Chunk]:
    return (
        db.query(Chunk)
        .filter(Chunk.document_id == document_id)
        .order_by(Chunk.chunk_index)
        .all()
    )


def process_document(document_id: str) -> None:
    """Extract, chunk and index one document. Safe to call again to resume."""
    db = SessionLocal()
    try:
        document = db.get(Document, document_id)
        if document is None:
            return

        settings = get_settings()
        store = get_vector_store()
        embedder = get_embedding_service()

        # --- 1. Decide whether we can resume an interrupted run ------------- #
        can_resume = document.status == "processing" and len(_chunk_rows(db, document_id)) > 0

        if can_resume:
            logger.info("Resuming ingestion for %s", document.filename)
            chunk_rows = _chunk_rows(db, document_id)
        else:
            logger.info("Starting ingestion for %s", document.filename)
            document.status = "processing"
            document.error = None
            db.commit()

            # Extract and clean the text.
            extracted = extract(Path(document.stored_path), document.file_type)
            if extracted.num_pages == 0:
                raise ValueError("No readable text was found in this file.")

            # Split into chunks.
            pieces = chunk_document(extracted, settings.chunk_size, settings.chunk_overlap)
            if not pieces:
                raise ValueError("The document produced no text chunks.")

            # Replace any old rows/vectors so the index always matches the file.
            db.query(Chunk).filter(Chunk.document_id == document_id).delete()
            try:
                store.delete_document(document_id)
            except Exception:
                logger.warning("Could not clear old vectors for %s", document_id)

            for piece in pieces:
                db.add(
                    Chunk(
                        id=f"{document_id}:{piece.chunk_index}",
                        document_id=document_id,
                        chunk_index=piece.chunk_index,
                        page_number=piece.page_number,
                        text=piece.text,
                        char_count=len(piece.text),
                        embedded=False,
                    )
                )
            document.num_pages = extracted.num_pages
            document.num_chunks = len(pieces)
            db.commit()
            chunk_rows = _chunk_rows(db, document_id)

        # --- 2. Embed everything that is not embedded yet ------------------- #
        pending = [row for row in chunk_rows if not row.embedded]
        batch_size = settings.embedding_batch_size
        for start in range(0, len(pending), batch_size):
            batch = pending[start : start + batch_size]
            texts = [row.text for row in batch]
            vectors = embedder.embed_documents(texts)  # local, CPU only

            ids = [row.id for row in batch]
            metadatas = [
                {
                    "document_id": document_id,
                    "filename": document.filename,
                    "page": int(row.page_number or 0),
                    "chunk_index": int(row.chunk_index),
                }
                for row in batch
            ]
            store.add_chunks(ids, vectors, texts, metadatas)

            for row in batch:
                row.embedded = True
            db.commit()

        # --- 3. Mark the document as fully indexed ------------------------- #
        document.num_chunks = len(chunk_rows)
        document.status = "indexed"
        document.error = None
        db.commit()
        logger.info("Indexed %s (%d chunks)", document.filename, len(chunk_rows))

    except Exception as exc:  # noqa: BLE001 - we want to record any failure
        logger.exception("Ingestion failed for %s", document_id)
        try:
            document = db.get(Document, document_id)
            if document is not None:
                document.status = "failed"
                document.error = str(exc)[:500]
                db.commit()
        except Exception:
            db.rollback()
    finally:
        db.close()


# --------------------------------------------------------------------------- #
# Background processing
# --------------------------------------------------------------------------- #
# A small worker pool keeps heavy CPU work (extraction + embeddings) off the
# request threads without spawning unlimited threads.
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ingest")


def submit_processing(document_id: str) -> None:
    """Queue a document for background ingestion."""
    _executor.submit(process_document, document_id)


def requeue_unfinished_documents() -> int:
    """Re-queue documents that were interrupted by a restart.

    Returns the number of documents that were re-queued.
    """
    db = SessionLocal()
    try:
        unfinished = (
            db.query(Document)
            .filter(Document.status.in_(["pending", "processing"]))
            .all()
        )
        for document in unfinished:
            submit_processing(document.id)
        if unfinished:
            logger.info("Re-queued %d unfinished document(s).", len(unfinished))
        return len(unfinished)
    finally:
        db.close()
