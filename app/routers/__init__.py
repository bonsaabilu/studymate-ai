"""FastAPI routers."""

from app.routers import chat, documents, health, study  # noqa: F401

__all__ = ["chat", "documents", "health", "study"]
