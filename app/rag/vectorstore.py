"""Persistent vector storage backed by ChromaDB.

Each stored record holds:

- ``id``        -> the chunk id (``"<document_id>:<index>"``)
- ``embedding`` -> the local, 384-dimensional vector
- ``document``  -> the chunk text
- ``metadata``  -> document_id, filename, page number, chunk index, timestamp

The collection uses cosine distance, so a stored *distance* of 0 means an exact
match. We convert that into a similarity *score* in ``retriever``.
"""

from __future__ import annotations

import threading
from typing import Any, Dict, List, Optional

from app.config import get_settings


class VectorStore:
    """A thin, well-commented wrapper around a ChromaDB collection."""

    def __init__(self, persist_dir: str, collection_name: str):
        import chromadb

        self._lock = threading.Lock()
        self.persist_dir = persist_dir
        self.collection_name = collection_name
        # PersistentClient writes to disk, so the index survives restarts.
        self._client = chromadb.PersistentClient(path=str(persist_dir))
        self.collection = self._client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    # -- writes ------------------------------------------------------------ #
    def add_chunks(
        self,
        ids: List[str],
        embeddings: List[List[float]],
        documents: List[str],
        metadatas: List[Dict[str, Any]],
    ) -> None:
        """Insert or update chunks. ``upsert`` makes re-indexing safe."""
        if not ids:
            return
        with self._lock:
            self.collection.upsert(
                ids=ids,
                embeddings=embeddings,
                documents=documents,
                metadatas=metadatas,
            )

    def delete_document(self, document_id: str) -> None:
        """Remove every chunk that belongs to a document."""
        with self._lock:
            self.collection.delete(where={"document_id": document_id})

    # -- reads ------------------------------------------------------------- #
    def query(
        self,
        embedding: List[float],
        top_k: int,
        document_ids: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Return the ``top_k`` nearest chunks, optionally restricted to docs."""
        where = None
        if document_ids:
            # Chroma's "$in" filter restricts the search to selected documents.
            where = {"document_id": {"$in": list(document_ids)}}

        return self.collection.query(
            query_embeddings=[embedding],
            n_results=top_k,
            where=where,
            include=["documents", "metadatas", "distances"],
        )

    def count(self) -> int:
        """Total number of chunks stored."""
        return int(self.collection.count())

    def count_for_document(self, document_id: str) -> int:
        """Number of chunks stored for one document."""
        result = self.collection.get(where={"document_id": document_id}, include=[])
        return len(result.get("ids", []))


_store: VectorStore | None = None
_store_lock = threading.Lock()


def get_vector_store() -> VectorStore:
    """Return the shared VectorStore instance."""
    global _store
    if _store is None:
        with _store_lock:
            if _store is None:
                settings = get_settings()
                _store = VectorStore(
                    persist_dir=str(settings.chroma_dir),
                    collection_name=settings.chroma_collection,
                )
    return _store
