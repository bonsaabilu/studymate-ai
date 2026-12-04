"""SQLite storage for application metadata and chat history.

We use SQLAlchemy's ORM. Six small tables cover everything the app needs:

- ``documents``       -> one row per uploaded file
- ``chunks``          -> one row per text chunk (lets ingestion resume)
- ``chat_sessions``   -> one row per conversation
- ``chat_messages``   -> the messages inside each conversation
- ``study_artifacts`` -> cached summaries / notes / quizzes
- ``llm_cache``       -> cached Gemini responses (avoids duplicate API calls)

Vector data itself lives in ChromaDB; SQLite only stores metadata.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
)
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

from app.config import get_settings

settings = get_settings()

# ``check_same_thread=False`` is required because FastAPI handles requests on
# several worker threads that all share this one engine.
engine = create_engine(
    f"sqlite:///{settings.sqlite_path}",
    connect_args={"check_same_thread": False},
    future=True,
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
Base = declarative_base()


def utcnow() -> dt.datetime:
    """Return the current UTC time (used for timestamps)."""
    return dt.datetime.now(dt.timezone.utc)


class Document(Base):
    """An uploaded study document."""

    __tablename__ = "documents"

    id = Column(String, primary_key=True)                    # uuid4 hex string
    filename = Column(String, nullable=False)
    file_hash = Column(String, nullable=False, index=True)   # sha256, used for dedupe
    file_type = Column(String, nullable=False)               # pdf / txt / docx
    size_bytes = Column(Integer, default=0)
    status = Column(String, default="pending")               # pending|processing|indexed|failed
    num_chunks = Column(Integer, default=0)
    num_pages = Column(Integer, default=0)
    error = Column(Text, nullable=True)
    stored_path = Column(String, nullable=True)              # where the raw file lives
    uploaded_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)

    chunks = relationship("Chunk", back_populates="document", cascade="all, delete-orphan")


class Chunk(Base):
    """A single text chunk belonging to a document."""

    __tablename__ = "chunks"

    id = Column(String, primary_key=True)                    # "<document_id>:<index>"
    document_id = Column(String, ForeignKey("documents.id"), index=True, nullable=False)
    chunk_index = Column(Integer, nullable=False)
    page_number = Column(Integer, nullable=True)
    text = Column(Text, nullable=False)
    char_count = Column(Integer, default=0)
    embedded = Column(Boolean, default=False)                # True once stored in ChromaDB

    document = relationship("Document", back_populates="chunks")


class ChatSession(Base):
    """A conversation between the student and the tutor."""

    __tablename__ = "chat_sessions"

    id = Column(String, primary_key=True)
    title = Column(String, default="New chat")
    document_ids = Column(Text, default="[]")                # JSON list of document ids
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)

    messages = relationship(
        "ChatMessage", back_populates="session", cascade="all, delete-orphan"
    )


class ChatMessage(Base):
    """One message (user or assistant) inside a chat session."""

    __tablename__ = "chat_messages"

    id = Column(String, primary_key=True)
    session_id = Column(String, ForeignKey("chat_sessions.id"), index=True, nullable=False)
    role = Column(String, nullable=False)                    # "user" or "assistant"
    content = Column(Text, nullable=False)
    citations = Column(Text, default="[]")                   # JSON list of citations
    created_at = Column(DateTime, default=utcnow)

    session = relationship("ChatSession", back_populates="messages")


class StudyArtifact(Base):
    """A generated study artifact (summary, notes, quiz, ...)."""

    __tablename__ = "study_artifacts"

    id = Column(String, primary_key=True)
    document_ids = Column(Text, default="[]")                # JSON list of document ids
    kind = Column(String, nullable=False)                    # summary|notes|explanation|quiz
    payload = Column(Text, default="{}")                     # JSON payload
    created_at = Column(DateTime, default=utcnow)


class LLMCache(Base):
    """A cached Gemini response, keyed by a hash of the request."""

    __tablename__ = "llm_cache"

    key = Column(String, primary_key=True)                   # sha256 of model+messages+params
    model = Column(String, nullable=False)
    response = Column(Text, nullable=False)
    created_at = Column(DateTime, default=utcnow)


def init_db() -> None:
    """Create all tables (safe to call repeatedly)."""
    Base.metadata.create_all(bind=engine)


def get_db():
    """FastAPI dependency that yields a database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
