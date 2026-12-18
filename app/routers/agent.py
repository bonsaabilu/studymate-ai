"""AI Agent Mode endpoints.

Exposes the autonomous agent that plans its next step, calls tools and keeps
the conversation context in the existing chat sessions.
"""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import User, get_db
from app.schemas import AgentRequest, AgentResponse, AgentToolInfo
from app.services import activity
from app.services import agent as agent_service
from app.services.auth import get_current_user

router = APIRouter(prefix="/api/agent", tags=["agent"])


@router.post("", response_model=AgentResponse)
def run(
    request: AgentRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> AgentResponse:
    """Run the agent on one request and return its answer plus the decision trace."""
    if not request.message.strip():
        raise HTTPException(status_code=400, detail="Please type a request for the agent first.")

    result = agent_service.run_agent(
        db,
        message=request.message,
        session_id=request.session_id,
        document_ids=request.document_ids,
        max_steps=request.max_steps,
    )
    # Record that a question was asked. The message text itself is never stored.
    activity.log_event(db, activity.QUESTION_ASKED, user=user, detail="Agent mode")
    return AgentResponse(**result)


@router.get("/tools", response_model=List[AgentToolInfo])
def tools(user: User = Depends(get_current_user)) -> List[AgentToolInfo]:
    """List the tools the agent is allowed to use."""
    return [AgentToolInfo(**item) for item in agent_service.list_tools()]
