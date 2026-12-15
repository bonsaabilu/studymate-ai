"""FastAPI routers."""

from app.routers import agent, chat, documents, health, study  # noqa: F401

__all__ = ["agent", "chat", "documents", "health", "study"]
