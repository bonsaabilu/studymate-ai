"""Pydantic schemas describing the JSON that the API sends and receives.

Keeping these in one place makes the API contract easy to read and means the
automatic FastAPI documentation (``/docs``) is always accurate.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


# --------------------------------------------------------------------------- #
# Documents
# --------------------------------------------------------------------------- #
class DocumentOut(BaseModel):
    """A single document as returned by the API."""

    id: str
    filename: str
    file_type: str
    size_bytes: int = 0
    status: str = "pending"
    num_chunks: int = 0
    num_pages: int = 0
    error: Optional[str] = None
    uploaded_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class UploadResult(BaseModel):
    """Outcome of an upload request (may contain several files)."""

    documents: List[DocumentOut] = Field(default_factory=list)
    duplicates: List[str] = Field(default_factory=list)
    rejected: List[Dict[str, str]] = Field(default_factory=list)
    message: str = ""


# --------------------------------------------------------------------------- #
# Chat
# --------------------------------------------------------------------------- #
class ChatRequest(BaseModel):
    """A question sent to the tutor."""

    question: str
    session_id: Optional[str] = None
    document_ids: Optional[List[str]] = None
    top_k: Optional[int] = None


class Citation(BaseModel):
    """A source reference used to ground an answer."""

    document_id: str
    filename: str
    page: Optional[int] = None
    chunk_id: str
    score: float
    snippet: str


class ChatResponse(BaseModel):
    session_id: str
    answer: str
    citations: List[Citation] = Field(default_factory=list)
    model: str = ""
    cached: bool = False
    insufficient_evidence: bool = False


class ChatMessageOut(BaseModel):
    id: str
    role: str
    content: str
    citations: List[Citation] = Field(default_factory=list)
    created_at: Optional[datetime] = None


class ChatSessionOut(BaseModel):
    id: str
    title: str
    document_ids: List[str] = Field(default_factory=list)
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    message_count: int = 0


class ChatSessionDetail(ChatSessionOut):
    messages: List[ChatMessageOut] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Study tools
# --------------------------------------------------------------------------- #
class StudyRequest(BaseModel):
    """Request for a study artifact (summary, notes, explanation)."""

    document_ids: Optional[List[str]] = None
    question: Optional[str] = None   # used for topic explanations
    mode: Optional[str] = None       # "short" or "detailed" for summaries
    top_k: Optional[int] = None


class QuizRequest(BaseModel):
    """Request to build a quiz."""

    document_ids: Optional[List[str]] = None
    num_mcq: int = 3
    num_true_false: int = 2
    num_short_answer: int = 1



class SummaryOut(BaseModel):
    document_ids: List[str]
    summary: str
    mode: str                       # "short" or "detailed"
    citations: List[Citation] = Field(default_factory=list)
    cached: bool = False


class QuizQuestion(BaseModel):
    id: str
    type: str                       # mcq | true_false | short_answer
    question: str
    options: List[str] = Field(default_factory=list)  # for mcq
    answer: str = ""
    explanation: str = ""
    source: Optional[Citation] = None


class QuizOut(BaseModel):
    document_ids: List[str]
    quiz_id: str = ""
    questions: List[QuizQuestion]
    cached: bool = False


class QuizSubmission(BaseModel):
    quiz_id: str
    answers: Dict[str, str] = Field(default_factory=dict)  # question_id -> answer


class QuizResult(BaseModel):
    quiz_id: str
    score: float
    total: int
    correct: int
    details: List[Dict[str, Any]] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# AI Agent Mode
# --------------------------------------------------------------------------- #
class AgentRequest(BaseModel):
    """A request handed to the autonomous agent."""

    message: str
    session_id: Optional[str] = None
    document_ids: Optional[List[str]] = None
    max_steps: Optional[int] = None


class AgentStep(BaseModel):
    """One iteration of the agent's decision loop."""

    step: int
    thought: str = ""
    tool: str = ""                                  # a tool name, or "final_answer"
    arguments: Dict[str, Any] = Field(default_factory=dict)
    observation: str = ""
    citations: List[Citation] = Field(default_factory=list)


class AgentResponse(BaseModel):
    session_id: str
    answer: str
    citations: List[Citation] = Field(default_factory=list)
    steps: List[AgentStep] = Field(default_factory=list)
    tools_used: List[str] = Field(default_factory=list)
    model: str = ""
    cached: bool = False
    stopped_reason: str = "final_answer"            # "final_answer" or "max_steps"


class AgentToolInfo(BaseModel):
    """A description of one tool the agent can call."""

    name: str
    description: str
    arguments: Dict[str, str] = Field(default_factory=dict)


# --------------------------------------------------------------------------- #
# Health / settings
# --------------------------------------------------------------------------- #
class HealthOut(BaseModel):
    status: str
    version: str
    gemini_configured: bool
    embedding_model: str
    llm_model: str
    documents_indexed: int
    total_chunks: int


class PublicSettings(BaseModel):
    """Non-secret settings shown on the Settings page."""

    app_name: str
    gemini_configured: bool
    gemini_model: str
    gemini_max_concurrency: int
    gemini_cache_enabled: bool
    embedding_model: str
    chunk_size: int
    chunk_overlap: int
    top_k: int
    max_upload_mb: int


class StatsOut(BaseModel):
    documents: int
    indexed_documents: int
    chunks: int
    chat_sessions: int
    chat_messages: int
    study_artifacts: int
    recent_documents: List[DocumentOut] = Field(default_factory=list)
