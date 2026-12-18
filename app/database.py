"""SQLite storage for application metadata, accounts and chat history.

We use SQLAlchemy's ORM. Nine small tables cover everything the app needs:

- ``users``           -> one row per registered account (role + status)
- ``user_sessions``   -> active sign-in sessions (opaque tokens)
- ``documents``       -> one row per uploaded file
- ``chunks``          -> one row per text chunk (lets ingestion resume)
- ``chat_sessions``   -> one row per conversation
- ``chat_messages``   -> the messages inside each conversation
- ``study_artifacts`` -> cached summaries / notes / quizzes
- ``llm_cache``       -> cached Gemini responses (avoids duplicate API calls)
- ``activity_events`` -> audit log of sign-ins, uploads, questions, admin actions

Vector data itself lives in ChromaDB; SQLite only stores metadata.

Schema changes are applied with ``init_db()``: new tables are created by
``create_all`` and new columns on existing tables are added by
:func:`_apply_lightweight_migrations` (there is no separate migration tool).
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


class User(Base):
    """A registered StudyMate AI account."""

    __tablename__ = "users"

    id = Column(String, primary_key=True)                    # uuid4 hex string
    email = Column(String, nullable=False, unique=True, index=True)  # stored lower-case
    full_name = Column(String, nullable=False)
    password_hash = Column(String, nullable=False)           # bcrypt hash, never plain text
    role = Column(String, nullable=False, default="user")    # "user" or "admin"
    is_active = Column(Boolean, nullable=False, default=True)  # admins can disable an account
    last_login_at = Column(DateTime, nullable=True)          # updated on every successful sign-in
    avatar_filename = Column(String, nullable=True)          # file name inside the avatar store
    theme_preference = Column(String, nullable=True, default="light")  # light | dark | system
    updated_at = Column(DateTime, nullable=True)             # last profile change
    created_at = Column(DateTime, default=utcnow)

    sessions = relationship(
        "UserSession", back_populates="user", cascade="all, delete-orphan"
    )

    @property
    def avatar_url(self) -> str | None:
        """Public URL of the profile picture, or ``None`` when the initials are used."""
        return f"/media/avatars/{self.avatar_filename}" if self.avatar_filename else None


class UserSession(Base):
    """An active sign-in session, referenced by an opaque cookie token."""

    __tablename__ = "user_sessions"

    token = Column(String, primary_key=True)                 # secrets.token_urlsafe
    user_id = Column(String, ForeignKey("users.id"), index=True, nullable=False)
    created_at = Column(DateTime, default=utcnow)
    expires_at = Column(DateTime, nullable=False)

    user = relationship("User", back_populates="sessions")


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


class ActivityEvent(Base):
    """One entry in the application activity / audit log.

    Deliberately minimal: an event type, an optional free-text note and a
    timestamp. It never stores passwords, session tokens or document contents.
    """

    __tablename__ = "activity_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, ForeignKey("users.id"), index=True, nullable=True)
    email = Column(String, nullable=True)                    # snapshot (also used for failed logins)
    event_type = Column(String, nullable=False, index=True)  # e.g. "login_success"
    detail = Column(String, nullable=True)                   # short, non-sensitive note
    created_at = Column(DateTime, default=utcnow, index=True)


def _apply_lightweight_migrations() -> None:
    """Add columns that were introduced after the database was first created.

    ``create_all`` creates missing *tables* but never alters an existing one,
    and this project has no migration tool, so the handful of new ``users``
    columns are added here when they are missing. Everything is additive and
    safe to run on every start-up.
    """
    with engine.begin() as conn:
        existing = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(users)")}
        if "role" not in existing:
            conn.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN role VARCHAR NOT NULL DEFAULT 'user'"
            )
        if "is_active" not in existing:
            conn.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT 1"
            )
        if "last_login_at" not in existing:
            conn.exec_driver_sql("ALTER TABLE users ADD COLUMN last_login_at DATETIME")
        if "avatar_filename" not in existing:
            conn.exec_driver_sql("ALTER TABLE users ADD COLUMN avatar_filename VARCHAR")
        if "theme_preference" not in existing:
            conn.exec_driver_sql("ALTER TABLE users ADD COLUMN theme_preference VARCHAR")
        if "updated_at" not in existing:
            conn.exec_driver_sql("ALTER TABLE users ADD COLUMN updated_at DATETIME")

        # Give every pre-existing account the default theme (only rows still unset).
        conn.exec_driver_sql(
            "UPDATE users SET theme_preference = 'light' WHERE theme_preference IS NULL"
        )


def init_db() -> None:
    """Create all tables and apply additive column migrations (safe to call repeatedly)."""
    Base.metadata.create_all(bind=engine)
    _apply_lightweight_migrations()


def get_db():
    """FastAPI dependency that yields a database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
