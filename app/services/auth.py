"""User accounts, password hashing and sign-in sessions.

We keep everything in the existing SQLite database (see ``app.database``):

- passwords are hashed with **bcrypt** (the library is already a dependency),
- a successful sign-in creates a random, opaque token stored in ``user_sessions``,
- the token travels in an ``HttpOnly`` cookie (or an ``Authorization: Bearer``
  header for API clients).

Nothing here is hard-coded: options such as the cookie name and session length
come from :mod:`app.config`.

This module also owns the two small authorization building blocks used by the
admin dashboard: :data:`ROLE_ADMIN` / :func:`is_admin`, and the
:func:`require_admin` FastAPI dependency. Admin permission is therefore always
decided on the server, never in the browser.
"""

from __future__ import annotations

import datetime as dt
import re
import secrets
import uuid

import bcrypt
from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import User, UserSession, get_db, utcnow

settings = get_settings()

# Role values stored in ``users.role``.
ROLE_USER = "user"
ROLE_ADMIN = "admin"

# A pragmatic email check (avoids pulling in an extra dependency).
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AuthError(Exception):
    """A recoverable account problem (duplicate email, bad credentials, ...)."""


# --------------------------------------------------------------------------- #
# Passwords
# --------------------------------------------------------------------------- #
def _password_bytes(password: str) -> bytes:
    """Encode a password for bcrypt.

    bcrypt only looks at the first 72 bytes; truncating keeps a very long
    passphrase from raising ``ValueError``.
    """
    return password.encode("utf-8")[:72]


def hash_password(password: str) -> str:
    """Return a bcrypt hash for ``password`` (never the plain text)."""
    return bcrypt.hashpw(_password_bytes(password), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Check a password against a stored bcrypt hash."""
    if not password or not password_hash:
        return False
    try:
        return bcrypt.checkpw(_password_bytes(password), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


# --------------------------------------------------------------------------- #
# Accounts
# --------------------------------------------------------------------------- #
def normalise_email(email: str) -> str:
    return (email or "").strip().lower()


def is_valid_email(email: str) -> bool:
    return bool(_EMAIL_RE.match(email or ""))


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.query(User).filter(User.email == normalise_email(email)).first()


def get_user_by_id(db: Session, user_id: str) -> User | None:
    return db.get(User, user_id)


def create_user(db: Session, email: str, full_name: str, password: str) -> User:
    """Register a new account. Raises :class:`AuthError` if the email is taken."""
    email = normalise_email(email)
    if not is_valid_email(email):
        raise AuthError("Please enter a valid email address.")
    if len(password or "") < settings.auth_min_password_length:
        raise AuthError(
            f"Your password must be at least {settings.auth_min_password_length} characters."
        )
    if get_user_by_email(db, email) is not None:
        raise AuthError("An account with this email already exists.")

    user = User(
        id=uuid.uuid4().hex,
        email=email,
        full_name=(full_name or "").strip(),
        password_hash=hash_password(password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def authenticate(db: Session, email: str, password: str) -> User:
    """Return the matching user, or raise :class:`AuthError` for bad credentials.

    A disabled account is rejected *after* the password check, so the message
    never reveals whether an email exists to someone who does not know the
    password.
    """
    user = get_user_by_email(db, email)
    if user is None or not verify_password(password, user.password_hash):
        # Same message either way so we don't reveal which emails exist.
        raise AuthError("Incorrect email or password.")
    if not user.is_active:
        raise AuthError("This account has been disabled. Please contact an administrator.")

    user.last_login_at = utcnow()
    db.commit()
    db.refresh(user)
    return user


# --------------------------------------------------------------------------- #
# Sessions
# --------------------------------------------------------------------------- #
def _is_expired(expires_at: dt.datetime | None) -> bool:
    if expires_at is None:
        return True
    if expires_at.tzinfo is None:  # SQLite returns naive datetimes
        expires_at = expires_at.replace(tzinfo=dt.timezone.utc)
    return expires_at <= utcnow()


def create_session(db: Session, user: User, remember: bool = False) -> tuple[str, int]:
    """Create a session row and return ``(token, lifetime_seconds)``."""
    if remember:
        lifetime = dt.timedelta(days=settings.auth_session_days)
    else:
        lifetime = dt.timedelta(hours=settings.auth_session_hours)

    token = secrets.token_urlsafe(32)
    db.add(
        UserSession(
            token=token,
            user_id=user.id,
            expires_at=utcnow() + lifetime,
        )
    )
    db.commit()
    return token, int(lifetime.total_seconds())


def resolve_session(db: Session, token: str | None) -> User | None:
    """Return the user behind a session token, or ``None`` if it is invalid."""
    if not token:
        return None
    session = db.get(UserSession, token)
    if session is None:
        return None
    if _is_expired(session.expires_at):
        db.delete(session)  # opportunistic clean-up of the expired row
        db.commit()
        return None
    return db.get(User, session.user_id)


def revoke_session(db: Session, token: str | None) -> None:
    """Delete one session (used by logout)."""
    if not token:
        return
    session = db.get(UserSession, token)
    if session is not None:
        db.delete(session)
        db.commit()


def active_sessions_for_user(db: Session, user_id: str) -> list[UserSession]:
    """Every non-expired session belonging to ``user_id`` (newest first)."""
    rows = (
        db.query(UserSession)
        .filter(UserSession.user_id == user_id)
        .order_by(UserSession.created_at.desc())
        .all()
    )
    return [row for row in rows if not _is_expired(row.expires_at)]


def session_is_active(session: UserSession) -> bool:
    """True when a session row has not expired yet."""
    return not _is_expired(session.expires_at)


def count_active_sessions(db: Session, user_id: str | None = None) -> int:
    """Number of live sessions, for one user or for the whole app."""
    query = db.query(UserSession)
    if user_id is not None:
        query = query.filter(UserSession.user_id == user_id)
    return sum(1 for row in query.all() if not _is_expired(row.expires_at))


def revoke_user_sessions(db: Session, user_id: str) -> int:
    """Delete **all** sessions for a user and return how many were removed.

    Used when an administrator disables an account or revokes its sessions.
    """
    deleted = (
        db.query(UserSession)
        .filter(UserSession.user_id == user_id)
        .delete(synchronize_session=False)
    )
    db.commit()
    return int(deleted or 0)


# --------------------------------------------------------------------------- #
# Authorization helpers (roles)
# --------------------------------------------------------------------------- #
def is_admin(user: User | None) -> bool:
    """True only when the account carries the administrator role."""
    return bool(user is not None and getattr(user, "role", ROLE_USER) == ROLE_ADMIN)


def promote_to_admin(db: Session, user: User) -> User:
    """Grant the administrator role to an existing account."""
    user.role = ROLE_ADMIN
    db.commit()
    db.refresh(user)
    return user


def set_user_active(db: Session, user: User, active: bool) -> User:
    """Enable or disable an account."""
    user.is_active = bool(active)
    db.commit()
    db.refresh(user)
    return user


# --------------------------------------------------------------------------- #
# Cookie helpers + FastAPI dependency
# --------------------------------------------------------------------------- #
def set_session_cookie(response: Response, token: str, lifetime_seconds: int, remember: bool) -> None:
    """Attach the session cookie to a response."""
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=token,
        max_age=lifetime_seconds if remember else None,
        httponly=True,
        samesite="lax",
        secure=settings.auth_cookie_secure,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=settings.auth_cookie_name, path="/")


def read_token(request: Request) -> str | None:
    """Read the session token from the cookie or an Authorization header."""
    token = request.cookies.get(settings.auth_cookie_name)
    if token:
        return token
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return None


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """FastAPI dependency: require a valid session, else respond with 401."""
    user = resolve_session(db, read_token(request))
    if user is None:
        raise HTTPException(
            status_code=401,
            detail="You need to sign in to do that.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        # A disabled account loses access even if a session row still exists.
        raise HTTPException(
            status_code=401,
            detail="This account has been disabled.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    """FastAPI dependency: require an authenticated administrator.

    Authorization is enforced here on the server for every admin endpoint, so
    hiding the dashboard in the browser is never the only line of defence.
    """
    if not is_admin(user):
        raise HTTPException(status_code=403, detail="Administrator access required.")
    return user
