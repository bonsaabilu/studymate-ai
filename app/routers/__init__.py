"""FastAPI routers."""

from app.routers import agent, auth, chat, documents, health, study  # noqa: F401

__all__ = ["agent", "auth", "chat", "documents", "health", "study"]
