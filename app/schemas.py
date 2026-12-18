"""Pydantic schemas describing the JSON that the API sends and receives.

Keeping these in one place makes the API contract easy to read and means the
automatic FastAPI documentation (``/docs``) is always accurate.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# --------------------------------------------------------------------------- #
# Authentication
# --------------------------------------------------------------------------- #
class RegisterRequest(BaseModel):
    """Payload for creating a new account."""

    full_name: str = Field(min_length=1, max_length=80)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("full_name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        name = " ".join((value or "").split())
        if len(name) < 2:
            raise ValueError("Please enter your full name.")
        return name

    @field_validator("email")
    @classmethod
    def _check_email(cls, value: str) -> str:
        email = (value or "").strip().lower()
        if not _EMAIL_RE.match(email):
            raise ValueError("Please enter a valid email address.")
        return email


class LoginRequest(BaseModel):
    """Payload for signing in."""

    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)
    remember: bool = False


class UserOut(BaseModel):
    """The signed-in user, as returned to the browser (never the password).

    ``role`` is included so the UI can show or hide the Admin entry point.
    It is a display convenience only — the server still checks the role on
    every admin request.
    """

    id: str
    full_name: str
    email: str
    role: str = "user"
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class AuthResponse(BaseModel):
    """Returned after a successful sign-in or registration."""

    user: UserOut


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


# --------------------------------------------------------------------------- #
# Admin dashboard
# --------------------------------------------------------------------------- #
class AdminUserOut(BaseModel):
    """One account as shown in the admin user table.

    Only non-sensitive fields: never the password hash and never a session
    token. ``active_sessions`` is a count, not a list of tokens.
    """

    id: str
    full_name: str
    email: str
    role: str = "user"
    is_active: bool = True
    created_at: Optional[datetime] = None
    last_login_at: Optional[datetime] = None
    active_sessions: int = 0

    class Config:
        from_attributes = True


class AdminUserListOut(BaseModel):
    """A page of users plus the total match count (for pagination)."""

    items: List[AdminUserOut] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 20


class ActivityEventOut(BaseModel):
    """A single entry in the activity log."""

    id: int
    event_type: str
    detail: Optional[str] = None
    email: Optional[str] = None
    user_id: Optional[str] = None
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class AdminOverviewOut(BaseModel):
    """Database-backed counters and recent items for the dashboard."""

    total_users: int = 0
    total_admins: int = 0
    active_users: int = 0
    disabled_users: int = 0
    active_sessions: int = 0
    new_registrations_7d: int = 0
    new_registrations_30d: int = 0
    total_documents: int = 0
    total_questions: int = 0
    recent_activity: List[ActivityEventOut] = Field(default_factory=list)
    recent_users: List[AdminUserOut] = Field(default_factory=list)


class AdminUserDetailOut(AdminUserOut):
    """A single account plus its recent activity history."""

    recent_activity: List[ActivityEventOut] = Field(default_factory=list)


class AdminActionOut(BaseModel):
    """Result of an administrative action (disable, reactivate, revoke ...)."""

    ok: bool = True
    message: str = ""
    user: Optional[AdminUserOut] = None


# --------------------------------------------------------------------------- #
# Profile & account settings
# --------------------------------------------------------------------------- #
class ProfileOut(BaseModel):
    """The signed-in user's own profile.

    Deliberately excludes anything sensitive: no password hash, no session
    token. ``avatar_url`` is ``None`` while the initials are shown.
    """

    id: str
    full_name: str
    email: str
    role: str = "user"
    is_active: bool = True
    theme_preference: str = "light"
    avatar_url: Optional[str] = None
    created_at: Optional[datetime] = None
    last_login_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class ProfileUpdateRequest(BaseModel):
    """Editable profile fields. Email and role are intentionally absent."""

    full_name: str = Field(min_length=1, max_length=80)

    @field_validator("full_name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        name = " ".join((value or "").split())
        if len(name) < 2:
            raise ValueError("Please enter your full name.")
        return name


class PasswordChangeRequest(BaseModel):
    """Change the account password after proving the current one."""

    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)
    confirm_password: str = Field(min_length=8, max_length=128)

    @field_validator("confirm_password")
    @classmethod
    def _passwords_match(cls, value: str, info) -> str:
        new_password = info.data.get("new_password")
        if new_password is not None and value != new_password:
            raise ValueError("The two passwords do not match.")
        return value


class ThemeUpdateRequest(BaseModel):
    """The appearance preference: ``light``, ``dark`` or ``system``."""

    theme: str

    @field_validator("theme")
    @classmethod
    def _known_theme(cls, value: str) -> str:
        theme = (value or "").strip().lower()
        if theme not in ("light", "dark", "system"):
            raise ValueError("Unknown theme preference.")
        return theme
