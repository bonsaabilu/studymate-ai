"""Application activity / audit logging.

A thin, deliberately small wrapper around the ``activity_events`` table. Every
call records an event *type*, an optional short note and a timestamp.

Privacy rules baked into this module:

- passwords and password hashes are never accepted or stored,
- session tokens are never stored (only that a sign-out happened),
- document contents are never stored (only the file name),
- question text is never stored (only that a question was asked).
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.database import ActivityEvent, User

# --- Event types ----------------------------------------------------------- #
LOGIN_SUCCESS = "login_success"
LOGIN_FAILED = "login_failed"
LOGOUT = "logout"
DOCUMENT_UPLOAD = "document_upload"
DOCUMENT_DELETE = "document_delete"
QUESTION_ASKED = "question_asked"
ADMIN_ACTION = "admin_action"
PROFILE_UPDATED = "profile_updated"
PASSWORD_CHANGED = "password_changed"

# Longest note we keep, so a stray long string can never bloat the log.
_MAX_DETAIL = 300


def _clean_detail(detail: Optional[str]) -> Optional[str]:
    """Trim and cap a note, and drop it entirely when empty."""
    text = " ".join((detail or "").split())
    if not text:
        return None
    return text[:_MAX_DETAIL]


def log_event(
    db: Session,
    event_type: str,
    *,
    user: Optional[User] = None,
    user_id: Optional[str] = None,
    email: Optional[str] = None,
    detail: Optional[str] = None,
) -> Optional[ActivityEvent]:
    """Record one activity event.

    Logging must never break the request that triggered it, so any database
    error is swallowed after a rollback. ``email`` is a harmless snapshot that
    also lets us record *failed* sign-ins for an address that has no account.
    """
    if user is not None:
        user_id = user_id or user.id
        email = email or user.email

    event = ActivityEvent(
        user_id=user_id,
        email=email,
        event_type=event_type,
        detail=_clean_detail(detail),
    )
    db.add(event)
    try:
        db.commit()
    except Exception:  # pragma: no cover - defensive; logging is best-effort
        db.rollback()
        return None
    return event
