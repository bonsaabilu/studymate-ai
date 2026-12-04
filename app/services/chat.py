"""Chat sessions and the tutor conversation flow.

This module stores conversations in SQLite and, when a question is asked, calls
the RAG pipeline (``app.rag.pipeline``) using the previous messages as context
so follow-up questions work naturally.
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List, Optional

from app.database import ChatMessage, ChatSession, SessionLocal, utcnow
from app.rag.pipeline import answer_question


def create_session(
    db,
    title: Optional[str] = None,
    document_ids: Optional[List[str]] = None,
) -> ChatSession:
    """Create and store a new chat session."""
    session = ChatSession(
        id=uuid.uuid4().hex,
        title=(title or "New chat").strip()[:80] or "New chat",
        document_ids=json.dumps(document_ids or []),
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


def list_sessions(db) -> List[Dict[str, Any]]:
    """Return all chat sessions, newest first."""
    sessions = db.query(ChatSession).order_by(ChatSession.updated_at.desc()).all()
    out = []
    for session in sessions:
        count = db.query(ChatMessage).filter(ChatMessage.session_id == session.id).count()
        out.append(
            {
                "id": session.id,
                "title": session.title,
                "document_ids": json.loads(session.document_ids or "[]"),
                "created_at": session.created_at,
                "updated_at": session.updated_at,
                "message_count": count,
            }
        )
    return out


def get_session_detail(db, session_id: str) -> Optional[Dict[str, Any]]:
    """Return one session together with its messages."""
    session = db.get(ChatSession, session_id)
    if session is None:
        return None
    messages = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.created_at)
        .all()
    )
    return {
        "id": session.id,
        "title": session.title,
        "document_ids": json.loads(session.document_ids or "[]"),
        "created_at": session.created_at,
        "updated_at": session.updated_at,
        "message_count": len(messages),
        "messages": [
            {
                "id": message.id,
                "role": message.role,
                "content": message.content,
                "citations": json.loads(message.citations or "[]"),
                "created_at": message.created_at,
            }
            for message in messages
        ],
    }


def delete_session(db, session_id: str) -> bool:
    """Delete a session and all of its messages."""
    session = db.get(ChatSession, session_id)
    if session is None:
        return False
    db.delete(session)  # cascades to messages
    db.commit()
    return True


def _add_message(db, session_id: str, role: str, content: str, citations: Optional[List[Dict]] = None) -> None:
    db.add(
        ChatMessage(
            id=uuid.uuid4().hex,
            session_id=session_id,
            role=role,
            content=content,
            citations=json.dumps(citations or []),
        )
    )
    db.commit()


def ask_question(
    db,
    question: str,
    session_id: Optional[str] = None,
    document_ids: Optional[List[str]] = None,
    top_k: Optional[int] = None,
) -> Dict[str, Any]:
    """Ask the tutor a question and store the exchange in the session."""
    question = (question or "").strip()
    if not question:
        raise ValueError("Please type a question first.")

    session = db.get(ChatSession, session_id) if session_id else None
    if session is None:
        session = create_session(db, title=question[:60], document_ids=document_ids)
    elif document_ids is not None:
        # Remember which documents this conversation is focused on.
        session.document_ids = json.dumps(document_ids)
        db.commit()

    effective_ids = document_ids if document_ids is not None else json.loads(session.document_ids or "[]")

    # Build the conversation history (before adding the new question).
    history = [
        {"role": message.role, "content": message.content}
        for message in db.query(ChatMessage)
        .filter(ChatMessage.session_id == session.id)
        .order_by(ChatMessage.created_at)
        .all()
    ]

    _add_message(db, session.id, "user", question)

    result = answer_question(
        question,
        document_ids=effective_ids or None,
        top_k=top_k,
        history=history,
    )

    _add_message(db, session.id, "assistant", result.answer, result.citations)

    session.updated_at = utcnow()
    db.commit()

    return {
        "session_id": session.id,
        "answer": result.answer,
        "citations": result.citations,
        "model": result.model,
        "cached": result.cached,
        "insufficient_evidence": result.insufficient_evidence,
    }
