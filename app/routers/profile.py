"""Profile and account-settings endpoints.

Every route depends on :func:`app.services.auth.get_current_user`, so a request
can only ever act on the account behind the caller's own session — there is no
id in any URL for a user to tamper with. Profile changes are written to the
activity log, and responses never contain a password hash or a session token.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.database import User, get_db
from app.schemas import (
    PasswordChangeRequest,
    ProfileOut,
    ProfileUpdateRequest,
    ThemeUpdateRequest,
)
from app.services import activity
from app.services import profile as profile_service
from app.services.auth import AuthError, get_current_user

router = APIRouter(prefix="/api/profile", tags=["profile"])


def _to_out(user: User) -> ProfileOut:
    return ProfileOut.model_validate(user)


@router.get("/me", response_model=ProfileOut)
def get_me(user: User = Depends(get_current_user)) -> ProfileOut:
    """Return the signed-in user's own profile."""
    return _to_out(user)


@router.patch("/me", response_model=ProfileOut)
def update_me(
    payload: ProfileUpdateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ProfileOut:
    """Change the display name (email and role are not editable here)."""
    try:
        user = profile_service.update_profile(db, user, full_name=payload.full_name)
    except AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    activity.log_event(db, activity.PROFILE_UPDATED, user=user, detail="Updated profile name")
    return _to_out(user)


@router.post("/me/avatar", response_model=ProfileOut)
async def upload_avatar(
    file: UploadFile = File(..., description="PNG, JPG, WEBP or GIF image"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ProfileOut:
    """Store a profile picture, replacing any previous one."""
    try:
        user = await profile_service.save_avatar(db, user, file)
    except AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    activity.log_event(db, activity.PROFILE_UPDATED, user=user, detail="Updated profile picture")
    return _to_out(user)


@router.delete("/me/avatar", response_model=ProfileOut)
def delete_avatar(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ProfileOut:
    """Remove the profile picture and fall back to initials."""
    user = profile_service.remove_avatar(db, user)
    activity.log_event(db, activity.PROFILE_UPDATED, user=user, detail="Removed profile picture")
    return _to_out(user)


@router.post("/me/password", response_model=ProfileOut)
def change_password(
    payload: PasswordChangeRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ProfileOut:
    """Change the password after re-checking the current one."""
    try:
        user = profile_service.change_password(
            db, user, payload.current_password, payload.new_password
        )
    except AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    activity.log_event(db, activity.PASSWORD_CHANGED, user=user, detail="Changed password")
    return _to_out(user)


@router.patch("/me/theme", response_model=ProfileOut)
def update_theme(
    payload: ThemeUpdateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ProfileOut:
    """Persist the appearance preference with the account."""
    try:
        user = profile_service.set_theme(db, user, payload.theme)
    except AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return _to_out(user)
