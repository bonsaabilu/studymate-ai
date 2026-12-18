"""Admin dashboard endpoints.

Every route here depends on :func:`app.services.auth.require_admin`, so the
server rejects any non-administrator with ``403`` regardless of what the
browser shows. Administrative actions are written to the activity log.

The responses deliberately expose only non-sensitive fields — never a password
hash and never a session token (sessions are reported as counts).
"""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from app.database import User, get_db
from app.schemas import (
    ActivityEventOut,
    AdminActionOut,
    AdminOverviewOut,
    AdminUserDetailOut,
    AdminUserListOut,
    AdminUserOut,
)
from app.services import activity
from app.services import admin as admin_service
from app.services import auth as auth_service
from app.services.auth import require_admin

router = APIRouter(prefix="/api/admin", tags=["admin"])

# Path/query validation: ids are hex strings, so anything else is rejected early.
_USER_ID = Path(..., min_length=8, max_length=64, pattern=r"^[0-9a-fA-F]+$")


def _to_user_out(user: User, counts: dict[str, int] | None = None) -> AdminUserOut:
    """Build the safe, public representation of an account."""
    counts = counts or {}
    return AdminUserOut(
        id=user.id,
        full_name=user.full_name,
        email=user.email,
        role=user.role or "user",
        is_active=bool(user.is_active),
        created_at=user.created_at,
        last_login_at=user.last_login_at,
        active_sessions=counts.get(user.id, 0),
    )


def _load_user(db: Session, user_id: str) -> User:
    user = auth_service.get_user_by_id(db, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    return user


# --------------------------------------------------------------------------- #
# Overview
# --------------------------------------------------------------------------- #
@router.get("/overview", response_model=AdminOverviewOut)
def overview(
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> AdminOverviewOut:
    """Counters and recent activity for the dashboard cards."""
    data = admin_service.overview(db)
    recent_users = data.pop("recent_users")
    counts = admin_service.active_session_counts(db, [u.id for u in recent_users])
    return AdminOverviewOut(
        **data,
        recent_users=[_to_user_out(u, counts) for u in recent_users],
    )


# --------------------------------------------------------------------------- #
# Users
# --------------------------------------------------------------------------- #
@router.get("/users", response_model=AdminUserListOut)
def list_users(
    q: str = Query("", max_length=120, description="Search by name or email"),
    status: str = Query("all", pattern="^(all|active|disabled)$"),
    page: int = Query(1, ge=1, le=10_000),
    page_size: int = Query(admin_service.DEFAULT_PAGE_SIZE, ge=1, le=admin_service.MAX_PAGE_SIZE),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> AdminUserListOut:
    """Paginated, searchable list of accounts."""
    rows, total = admin_service.list_users(
        db, search=q, status=status, page=page, page_size=page_size
    )
    counts = admin_service.active_session_counts(db, [u.id for u in rows])
    return AdminUserListOut(
        items=[_to_user_out(u, counts) for u in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/users/{user_id}", response_model=AdminUserDetailOut)
def user_detail(
    user_id: str = _USER_ID,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> AdminUserDetailOut:
    """One account plus its recent activity history."""
    user = _load_user(db, user_id)
    counts = admin_service.active_session_counts(db, [user.id])
    base = _to_user_out(user, counts)
    events = admin_service.user_activity(db, user.id, limit=50)
    return AdminUserDetailOut(
        **base.model_dump(),
        recent_activity=[ActivityEventOut.model_validate(e) for e in events],
    )


@router.get("/users/{user_id}/activity", response_model=List[ActivityEventOut])
def user_activity(
    user_id: str = _USER_ID,
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> List[ActivityEventOut]:
    """Full activity history for one account, newest first."""
    _load_user(db, user_id)
    return [ActivityEventOut.model_validate(e) for e in admin_service.user_activity(db, user_id, limit)]


# --------------------------------------------------------------------------- #
# Actions
# --------------------------------------------------------------------------- #
@router.post("/users/{user_id}/disable", response_model=AdminActionOut)
def disable_user(
    user_id: str = _USER_ID,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> AdminActionOut:
    """Disable an account and end its active sessions."""
    user = _load_user(db, user_id)
    if user.id == admin.id:
        raise HTTPException(status_code=400, detail="You cannot disable your own account.")

    auth_service.set_user_active(db, user, False)
    revoked = auth_service.revoke_user_sessions(db, user.id)
    activity.log_event(
        db,
        activity.ADMIN_ACTION,
        user=admin,
        detail=f"Disabled account {user.email}",
    )
    counts = admin_service.active_session_counts(db, [user.id])
    return AdminActionOut(
        ok=True,
        message=f"Account disabled. {revoked} active session(s) revoked.",
        user=_to_user_out(user, counts),
    )


@router.post("/users/{user_id}/reactivate", response_model=AdminActionOut)
def reactivate_user(
    user_id: str = _USER_ID,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> AdminActionOut:
    """Re-enable a previously disabled account."""
    user = _load_user(db, user_id)
    auth_service.set_user_active(db, user, True)
    activity.log_event(
        db,
        activity.ADMIN_ACTION,
        user=admin,
        detail=f"Reactivated account {user.email}",
    )
    counts = admin_service.active_session_counts(db, [user.id])
    return AdminActionOut(
        ok=True,
        message="Account reactivated.",
        user=_to_user_out(user, counts),
    )


@router.post("/users/{user_id}/revoke-sessions", response_model=AdminActionOut)
def revoke_sessions(
    user_id: str = _USER_ID,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> AdminActionOut:
    """Sign an account out of every device by deleting its sessions."""
    user = _load_user(db, user_id)
    revoked = auth_service.revoke_user_sessions(db, user.id)
    activity.log_event(
        db,
        activity.ADMIN_ACTION,
        user=admin,
        detail=f"Revoked {revoked} session(s) for {user.email}",
    )
    counts = admin_service.active_session_counts(db, [user.id])
    return AdminActionOut(
        ok=True,
        message=f"Revoked {revoked} active session(s).",
        user=_to_user_out(user, counts),
    )


# --------------------------------------------------------------------------- #
# Global activity feed
# --------------------------------------------------------------------------- #
@router.get("/activity", response_model=List[ActivityEventOut])
def recent_activity(
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> List[ActivityEventOut]:
    """The most recent application activity across all users."""
    return [
        ActivityEventOut.model_validate(e) for e in admin_service.recent_activity(db, limit=limit)
    ]
