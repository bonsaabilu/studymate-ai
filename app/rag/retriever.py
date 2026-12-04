"""Semantic retrieval.

The question is embedded locally and compared against the stored chunk vectors.
ChromaDB returns a cosine *distance* (0 = identical); we convert it to a
similarity *score* between 0 and 1 for readability.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from app.config import get_settings
from app.rag.embeddings import get_embedding_service
from app.rag.vectorstore import get_vector_store


@dataclass
class RetrievedChunk:
    """A chunk returned from the vector store, with its source metadata."""

    chunk_id: str
    document_id: str
    filename: str
    page_number: Optional[int]
    text: str
    score: float


def retrieve(
    question: str,
    top_k: Optional[int] = None,
    document_ids: Optional[List[str]] = None,
) -> List[RetrievedChunk]:
    """Return the ``top_k`` chunks most similar to ``question``."""
    settings = get_settings()
    top_k = top_k or settings.top_k

    store = get_vector_store()
    if store.count() == 0:
        return []

    query_vector = get_embedding_service().embed_query(question)
    result = store.query(query_vector, top_k=top_k, document_ids=document_ids)

    # Chroma returns one list per query; we only sent one query.
    ids = result.get("ids", [[]])[0]
    documents = result.get("documents", [[]])[0]
    metadatas = result.get("metadatas", [[]])[0]
    distances = result.get("distances", [[]])[0]

    chunks: List[RetrievedChunk] = []
    for chunk_id, text, meta, distance in zip(ids, documents, metadatas, distances):
        meta = meta or {}
        page = meta.get("page", 0)
        chunks.append(
            RetrievedChunk(
                chunk_id=chunk_id,
                document_id=str(meta.get("document_id", "")),
                filename=str(meta.get("filename", "unknown")),
                page_number=int(page) if page else None,
                text=text or "",
                score=max(0.0, 1.0 - float(distance)),
            )
        )
    return chunks
