"""Read-side helpers for the admin dashboard.

Everything here is a thin query layer over the existing tables; no new storage
beyond the ``activity_events`` log. Nothing in this module returns password
hashes or session tokens.
"""

from __future__ import annotations

import datetime as dt
from typing import Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import ActivityEvent, Document, SessionLocal, User, UserSession, utcnow
from app.services.activity import QUESTION_ASKED
from app.services.auth import ROLE_ADMIN, count_active_sessions

# Page size guardrails for the user table.
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100


def _cutoff(days: int) -> dt.datetime:
    """A naive UTC timestamp ``days`` ago (SQLite stores naive datetimes)."""
    return (utcnow() - dt.timedelta(days=days)).replace(tzinfo=None)


def _is_live(expires_at: Optional[dt.datetime]) -> bool:
    """True when a session expiry is in the future."""
    if expires_at is None:
        return False
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=dt.timezone.utc)
    return expires_at > utcnow()


def active_session_counts(db: Session, user_ids: list[str]) -> dict[str, int]:
    """Map ``user_id`` -> number of live sessions (one query for the whole page)."""
    if not user_ids:
        return {}
    rows = db.query(UserSession).filter(UserSession.user_id.in_(user_ids)).all()
    counts: dict[str, int] = {}
    for row in rows:
        if _is_live(row.expires_at):
            counts[row.user_id] = counts.get(row.user_id, 0) + 1
    return counts


def list_users(
    db: Session,
    *,
    search: str = "",
    status: str = "all",
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> tuple[list[User], int]:
    """Return one page of users plus the total number of matches.

    ``search`` matches (case-insensitively) against the name or the email.
    ``status`` is one of ``all`` / ``active`` / ``disabled``.
    """
    query = db.query(User)

    term = (search or "").strip().lower()
    if term:
        like = f"%{term}%"
        query = query.filter(
            or_(func.lower(User.full_name).like(like), func.lower(User.email).like(like))
        )

    if status == "active":
        query = query.filter(User.is_active.is_(True))
    elif status == "disabled":
        query = query.filter(User.is_active.is_(False))

    total = query.count()
    page = max(1, page)
    page_size = max(1, min(page_size, MAX_PAGE_SIZE))
    rows = (
        query.order_by(User.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return rows, total


def recent_activity(db: Session, limit: int = 20) -> list[ActivityEvent]:
    """The most recent activity events across all users."""
    return (
        db.query(ActivityEvent)
        .order_by(ActivityEvent.created_at.desc(), ActivityEvent.id.desc())
        .limit(max(1, min(limit, 200)))
        .all()
    )


def user_activity(db: Session, user_id: str, limit: int = 100) -> list[ActivityEvent]:
    """The activity history for one user, newest first."""
    return (
        db.query(ActivityEvent)
        .filter(ActivityEvent.user_id == user_id)
        .order_by(ActivityEvent.created_at.desc(), ActivityEvent.id.desc())
        .limit(max(1, min(limit, 500)))
        .all()
    )


def overview(db: Session) -> dict:
    """Database-backed counters for the dashboard cards.

    Each counter is an independent ``COUNT(*)`` over a single table — there are
    no JOINs here, so one account can never be counted twice. ``disabled_users``
    is derived from the two user counters so it always matches the total.
    """
    total_users = db.query(User).count()
    active_users = db.query(User).filter(User.is_active.is_(True)).count()
    total_admins = db.query(User).filter(User.role == ROLE_ADMIN).count()
    return {
        "total_users": total_users,
        "total_admins": total_admins,
        "active_users": active_users,
        "disabled_users": total_users - active_users,
        "active_sessions": count_active_sessions(db),
        "new_registrations_7d": db.query(User).filter(User.created_at >= _cutoff(7)).count(),
        "new_registrations_30d": db.query(User).filter(User.created_at >= _cutoff(30)).count(),
        "total_documents": db.query(Document).count(),
        "total_questions": db.query(ActivityEvent)
        .filter(ActivityEvent.event_type == QUESTION_ASKED)
        .count(),
        "recent_activity": recent_activity(db, limit=15),
        "recent_users": db.query(User).order_by(User.created_at.desc()).limit(5).all(),
    }


def ensure_seed_admin() -> Optional[str]:
    """Grant the admin role to the account named by ``ADMIN_EMAIL``.

    Runs on start-up. Returns the promoted email, or ``None`` when the setting
    is empty or no matching account exists yet (in that case use the
    ``python -m app.promote_admin`` command after registering).
    """
    email = (get_settings().admin_email or "").strip().lower()
    if not email:
        return None

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == email).first()
        if user is None:
            return None
        if user.role != ROLE_ADMIN or not user.is_active:
            user.role = ROLE_ADMIN
            user.is_active = True
            db.commit()
        return user.email
    finally:
        db.close()
