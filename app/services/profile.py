"""Self-service profile and account-settings operations.

Everything in this module acts on the **signed-in** account: the router always
passes the user it resolved from the session, so there is no code path that
lets a caller name somebody else's account.

Only three small pieces of data are stored — a display name, an optional
profile picture file and a theme preference. Passwords stay bcrypt hashes and
are never read back out; a password change must re-prove the current password.
"""

from __future__ import annotations

import secrets
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import User, utcnow
from app.services.auth import AuthError, hash_password, verify_password

settings = get_settings()

# --- Theme preferences ------------------------------------------------------ #
THEME_LIGHT = "light"
THEME_DARK = "dark"
THEME_SYSTEM = "system"
THEMES = (THEME_LIGHT, THEME_DARK, THEME_SYSTEM)
DEFAULT_THEME = THEME_LIGHT

# --- Profile pictures ------------------------------------------------------- #
# The extension is sniffed from the file *contents*, never trusted from the
# uploaded name, so a renamed script can not be stored as an "image".
_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"\xff\xd8\xff", ".jpg"),
    (b"GIF87a", ".gif"),
    (b"GIF89a", ".gif"),
)

MIN_NAME_LENGTH = 2
MAX_NAME_LENGTH = 80


def clean_name(full_name: str) -> str:
    """Collapse whitespace and enforce a sensible display-name length."""
    name = " ".join((full_name or "").split())
    if len(name) < MIN_NAME_LENGTH:
        raise AuthError("Please enter your full name.")
    if len(name) > MAX_NAME_LENGTH:
        raise AuthError(f"Your name must be {MAX_NAME_LENGTH} characters or fewer.")
    return name


def _touch(user: User) -> None:
    """Record that the profile changed."""
    user.updated_at = utcnow()


# --------------------------------------------------------------------------- #
# Profile details
# --------------------------------------------------------------------------- #
def update_profile(db: Session, user: User, *, full_name: str) -> User:
    """Change the display name of the signed-in account."""
    user.full_name = clean_name(full_name)
    _touch(user)
    db.commit()
    db.refresh(user)
    return user


# --------------------------------------------------------------------------- #
# Password
# --------------------------------------------------------------------------- #
def change_password(db: Session, user: User, current_password: str, new_password: str) -> User:
    """Replace the password after re-checking the current one."""
    if not verify_password(current_password, user.password_hash):
        raise AuthError("Your current password is incorrect.")
    if len(new_password or "") < settings.auth_min_password_length:
        raise AuthError(
            f"Your new password must be at least {settings.auth_min_password_length} characters."
        )
    if new_password == current_password:
        raise AuthError("Your new password must be different from your current password.")

    user.password_hash = hash_password(new_password)
    _touch(user)
    db.commit()
    db.refresh(user)
    return user


# --------------------------------------------------------------------------- #
# Theme preference (stored with the account so it follows the user across devices)
# --------------------------------------------------------------------------- #
def set_theme(db: Session, user: User, theme: str) -> User:
    """Persist the chosen appearance: ``light``, ``dark`` or ``system``."""
    value = (theme or "").strip().lower()
    if value not in THEMES:
        raise AuthError("Unknown theme preference.")
    user.theme_preference = value
    _touch(user)
    db.commit()
    db.refresh(user)
    return user


# --------------------------------------------------------------------------- #
# Profile picture
# --------------------------------------------------------------------------- #
def _sniff_extension(content: bytes) -> str | None:
    """Return the image extension for a known file signature (or ``None``)."""
    for signature, extension in _SIGNATURES:
        if content.startswith(signature):
            return extension
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return ".webp"
    return None


def _avatar_path(filename: str) -> Path:
    return settings.avatar_dir / filename


def _delete_file(filename: str | None) -> None:
    """Remove a stored picture, ignoring an already-missing file."""
    if not filename:
        return
    try:
        _avatar_path(filename).unlink(missing_ok=True)
    except OSError:  # pragma: no cover - the picture is already unusable
        pass


async def save_avatar(db: Session, user: User, upload: UploadFile) -> User:
    """Validate and store a profile picture, replacing any previous one."""
    content = await upload.read()
    if not content:
        raise AuthError("The selected file is empty.")
    if len(content) > settings.max_avatar_bytes:
        raise AuthError(f"Images must be {settings.max_avatar_mb} MB or smaller.")

    extension = _sniff_extension(content)
    if extension is None:
        raise AuthError("Please choose a PNG, JPG, WEBP or GIF image.")

    filename = f"{user.id}-{secrets.token_hex(6)}{extension}"
    _avatar_path(filename).write_bytes(content)

    _delete_file(user.avatar_filename)  # drop the previous picture
    user.avatar_filename = filename
    _touch(user)
    db.commit()
    db.refresh(user)
    return user


def remove_avatar(db: Session, user: User) -> User:
    """Go back to initials by deleting the stored picture."""
    _delete_file(user.avatar_filename)
    user.avatar_filename = None
    _touch(user)
    db.commit()
    db.refresh(user)
    return user
