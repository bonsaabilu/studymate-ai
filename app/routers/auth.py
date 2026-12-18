"""Authentication endpoints: register, sign in, sign out and "who am I".

Sessions are opaque tokens delivered as an ``HttpOnly`` cookie, so the browser
never has to store a token in JavaScript-accessible storage.

Every sign-in attempt (success or failure) and every sign-out is written to the
activity log — see :mod:`app.services.activity`.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from app.database import User, get_db
from app.schemas import AuthResponse, LoginRequest, RegisterRequest, UserOut
from app.services import activity
from app.services import auth as auth_service
from app.services.auth import AuthError, get_current_user

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", response_model=AuthResponse, status_code=201)
def register(payload: RegisterRequest, response: Response, db: Session = Depends(get_db)) -> AuthResponse:
    """Create an account and sign the new user in straight away."""
    try:
        user = auth_service.create_user(db, payload.email, payload.full_name, payload.password)
    except AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    token, lifetime = auth_service.create_session(db, user, remember=False)
    auth_service.set_session_cookie(response, token, lifetime, remember=False)
    activity.log_event(db, activity.LOGIN_SUCCESS, user=user, detail="Registered and signed in")
    return AuthResponse(user=UserOut.model_validate(user))


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, response: Response, db: Session = Depends(get_db)) -> AuthResponse:
    """Verify credentials and start a session."""
    try:
        user = auth_service.authenticate(db, payload.email, payload.password)
    except AuthError as exc:
        # Record the failed attempt (email snapshot only — never the password).
        activity.log_event(
            db,
            activity.LOGIN_FAILED,
            email=auth_service.normalise_email(payload.email),
            detail="Invalid credentials",
        )
        raise HTTPException(status_code=401, detail=str(exc))

    token, lifetime = auth_service.create_session(db, user, remember=payload.remember)
    auth_service.set_session_cookie(response, token, lifetime, remember=payload.remember)
    activity.log_event(db, activity.LOGIN_SUCCESS, user=user)
    return AuthResponse(user=UserOut.model_validate(user))


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    """End the current session."""
    token = auth_service.read_token(request)
    user = auth_service.resolve_session(db, token)
    auth_service.revoke_session(db, token)
    if user is not None:
        activity.log_event(db, activity.LOGOUT, user=user)
    auth_service.clear_session_cookie(response)
    return {"signed_out": True}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> UserOut:
    """Return the currently signed-in user."""
    return UserOut.model_validate(user)
