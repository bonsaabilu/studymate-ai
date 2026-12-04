"""Tests for the ChromaDB vector store (write, query, filter, persistence, delete)."""

from __future__ import annotations

from app.rag.vectorstore import VectorStore

VECTORS = [
    [1.0, 0.0, 0.0],
    [0.0, 1.0, 0.0],
    [0.0, 0.0, 1.0],
]
METADATAS = [
    {"document_id": "doc-a", "filename": "a.txt", "page": 1, "chunk_index": 0},
    {"document_id": "doc-a", "filename": "a.txt", "page": 2, "chunk_index": 1},
    {"document_id": "doc-b", "filename": "b.txt", "page": 0, "chunk_index": 0},
]


def _build_store(path) -> VectorStore:
    store = VectorStore(str(path), "test_collection")
    store.add_chunks(
        ids=["doc-a:0", "doc-a:1", "doc-b:0"],
        embeddings=VECTORS,
        documents=["alpha text", "beta text", "gamma text"],
        metadatas=METADATAS,
    )
    return store


def test_add_and_count(tmp_path):
    store = _build_store(tmp_path / "chroma")
    assert store.count() == 3
    assert store.count_for_document("doc-a") == 2


def test_query_returns_nearest_chunk(tmp_path):
    store = _build_store(tmp_path / "chroma")
    result = store.query([1.0, 0.0, 0.0], top_k=1)
    assert result["ids"][0][0] == "doc-a:0"
    assert result["documents"][0][0] == "alpha text"


def test_query_can_be_filtered_by_document(tmp_path):
    store = _build_store(tmp_path / "chroma")
    result = store.query([0.0, 1.0, 0.0], top_k=3, document_ids=["doc-b"])
    assert result["ids"][0] == ["doc-b:0"]


def test_index_persists_to_disk(tmp_path):
    path = tmp_path / "chroma"
    _build_store(path)
    # A brand-new store on the same folder must see the same chunks.
    reopened = VectorStore(str(path), "test_collection")
    assert reopened.count() == 3


def test_delete_document_removes_its_chunks(tmp_path):
    store = _build_store(tmp_path / "chroma")
    store.delete_document("doc-a")
    assert store.count() == 1
    assert store.count_for_document("doc-a") == 0
    assert store.count_for_document("doc-b") == 1
