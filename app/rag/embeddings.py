"""Local embedding service.

Embeddings are generated **locally on the CPU** with sentence-transformers.
Nothing here ever talks to Gemini — that is important both for cost and for
making document ingestion work even when Gemini is unavailable.

The model (``all-MiniLM-L6-v2``, 384 dimensions) is loaded lazily on first use
so that starting the server stays fast.
"""

from __future__ import annotations

import threading
from typing import List

from app.config import get_settings


class EmbeddingService:
    """Wraps a SentenceTransformer model with simple helpers."""

    def __init__(self, model_name: str, device: str = "cpu", batch_size: int = 32):
        self.model_name = model_name
        self.device = device
        self.batch_size = batch_size
        self._model = None
        self._lock = threading.Lock()

    @property
    def model(self):
        """Load the model on first access (thread-safe, loaded only once)."""
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from sentence_transformers import SentenceTransformer

                    self._model = SentenceTransformer(self.model_name, device=self.device)
        return self._model

    @property
    def dimension(self) -> int:
        """Number of dimensions produced by this model (384 for MiniLM-L6)."""
        model = self.model
        # Newer sentence-transformers versions renamed this method.
        getter = getattr(model, "get_embedding_dimension", None) or getattr(
            model, "get_sentence_embedding_dimension"
        )
        return int(getter())

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        """Embed a batch of document chunks."""
        if not texts:
            return []
        vectors = self.model.encode(
            texts,
            batch_size=self.batch_size,
            normalize_embeddings=True,  # unit vectors -> cosine similarity
            show_progress_bar=False,
            convert_to_numpy=True,
        )
        return [vector.tolist() for vector in vectors]

    def embed_query(self, text: str) -> List[float]:
        """Embed a single search query."""
        vector = self.model.encode(
            [text],
            normalize_embeddings=True,
            show_progress_bar=False,
            convert_to_numpy=True,
        )
        return vector[0].tolist()


_service: EmbeddingService | None = None
_service_lock = threading.Lock()


def get_embedding_service() -> EmbeddingService:
    """Return the shared EmbeddingService instance."""
    global _service
    if _service is None:
        with _service_lock:
            if _service is None:
                settings = get_settings()
                _service = EmbeddingService(
                    model_name=settings.embedding_model,
                    device=settings.embedding_device,
                    batch_size=settings.embedding_batch_size,
                )
    return _service
