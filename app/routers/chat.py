"""Chat endpoints: ask the tutor and manage conversations."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import ChatRequest, ChatResponse, ChatSessionDetail, ChatSessionOut
from app.services import chat as chat_service

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.post("", response_model=ChatResponse)
def ask(request: ChatRequest, db: Session = Depends(get_db)) -> ChatResponse:
    """Ask a question about the uploaded documents."""
    result = chat_service.ask_question(
        db,
        question=request.question,
        session_id=request.session_id,
        document_ids=request.document_ids,
        top_k=request.top_k,
    )
    return ChatResponse(**result)


@router.get("/sessions", response_model=List[ChatSessionOut])
def list_sessions(db: Session = Depends(get_db)) -> List[ChatSessionOut]:
    """List all conversations."""
    return [ChatSessionOut(**item) for item in chat_service.list_sessions(db)]


@router.get("/sessions/{session_id}", response_model=ChatSessionDetail)
def get_session(session_id: str, db: Session = Depends(get_db)) -> ChatSessionDetail:
    """Return one conversation with all of its messages."""
    detail = chat_service.get_session_detail(db, session_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Chat session not found.")
    return ChatSessionDetail(**detail)


@router.delete("/sessions/{session_id}")
def delete_session(session_id: str, db: Session = Depends(get_db)) -> dict:
    """Delete a conversation."""
    if not chat_service.delete_session(db, session_id):
        raise HTTPException(status_code=404, detail="Chat session not found.")
    return {"deleted": True, "id": session_id}
