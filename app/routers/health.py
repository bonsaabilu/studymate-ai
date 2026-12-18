"""Health, statistics and public-settings endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import __version__
from app.config import get_settings
from app.database import ChatMessage, ChatSession, Document, StudyArtifact, User, get_db
from app.rag.vectorstore import get_vector_store
from app.schemas import DocumentOut, HealthOut, PublicSettings, StatsOut
from app.services.auth import get_current_user

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health", response_model=HealthOut)
def health(db: Session = Depends(get_db)) -> HealthOut:
    """Basic health check plus a few useful counters."""
    settings = get_settings()
    indexed = db.query(Document).filter(Document.status == "indexed").count()
    return HealthOut(
        status="ok",
        version=__version__,
        gemini_configured=bool(settings.gemini_api_key),
        embedding_model=settings.embedding_model,
        llm_model=settings.gemini_model,
        documents_indexed=indexed,
        total_chunks=get_vector_store().count(),
    )


@router.get("/stats", response_model=StatsOut)
def stats(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> StatsOut:
    """Counts used by the dashboard."""
    recent = db.query(Document).order_by(Document.uploaded_at.desc()).limit(5).all()
    return StatsOut(
        documents=db.query(Document).count(),
        indexed_documents=db.query(Document).filter(Document.status == "indexed").count(),
        chunks=get_vector_store().count(),
        chat_sessions=db.query(ChatSession).count(),
        chat_messages=db.query(ChatMessage).count(),
        study_artifacts=db.query(StudyArtifact).count(),
        recent_documents=[DocumentOut.model_validate(doc) for doc in recent],
    )


@router.get("/settings", response_model=PublicSettings)
def public_settings() -> PublicSettings:
    """Settings that are safe to show in the browser (no API key)."""
    settings = get_settings()
    return PublicSettings(
        app_name=settings.app_name,
        gemini_configured=bool(settings.gemini_api_key),
        gemini_model=settings.gemini_model,
        gemini_max_concurrency=settings.gemini_max_concurrency,
        gemini_cache_enabled=settings.gemini_cache_enabled,
        embedding_model=settings.embedding_model,
        chunk_size=settings.chunk_size,
        chunk_overlap=settings.chunk_overlap,
        top_k=settings.top_k,
        max_upload_mb=settings.max_upload_mb,
    )
