"""StudyMate AI — a RAG-powered study assistant.

The package is split into small, focused modules so each part is easy to read:

- ``config``     -> application settings (loaded from environment / .env)
- ``database``   -> SQLite storage for documents, chat history and caches
- ``rag``        -> local retrieval-augmented-generation core
- ``services``   -> Gemini generation, study tools and chat orchestration
- ``routers``    -> FastAPI HTTP endpoints
"""

__version__ = "1.0.0"
