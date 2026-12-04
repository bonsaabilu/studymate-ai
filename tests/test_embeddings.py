"""Tests for the local embedding service (sentence-transformers, CPU only)."""

from __future__ import annotations

from app.rag.embeddings import get_embedding_service


def _cosine(a, b):
    return sum(x * y for x, y in zip(a, b))


def test_dimension_and_normalisation():
    service = get_embedding_service()
    vector = service.embed_query("photosynthesis")
    assert len(vector) == service.dimension
    assert service.dimension == 384  # all-MiniLM-L6-v2
    norm = sum(value * value for value in vector) ** 0.5
    assert abs(norm - 1.0) < 1e-3  # vectors are normalised for cosine search


def test_related_text_is_closer_than_unrelated_text():
    service = get_embedding_service()
    query = service.embed_query("How does photosynthesis work?")
    related = service.embed_query("Plants use sunlight to make food through photosynthesis.")
    unrelated = service.embed_query("The stock market fell sharply on Tuesday afternoon.")
    assert _cosine(query, related) > _cosine(query, unrelated)


def test_embed_documents_batch_and_empty_input():
    service = get_embedding_service()
    vectors = service.embed_documents(["first chunk of text", "second chunk of text"])
    assert len(vectors) == 2
    assert all(len(vector) == 384 for vector in vectors)
    assert service.embed_documents([]) == []
