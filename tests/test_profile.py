"""Tests for the self-service profile, account settings and theme preference.

Every profile route acts on the *signed-in* account, so these tests also check
that there is no way for a caller to reach somebody else's profile and that no
sensitive field (password hash, session token) is ever returned.
"""

from __future__ import annotations

import json

from sqlalchemy import func

# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
# A tiny but valid-looking PNG (the service only checks the file signature and
# the size, never decodes the pixels).
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def _me(client) -> dict:
    response = client.get("/api/profile/me")
    assert response.status_code == 200, response.text
    return response.json()


# --------------------------------------------------------------------------- #
# 1. Profile is created for every registered user
# --------------------------------------------------------------------------- #
def test_profile_exists_after_registration(client):
    profile = _me(client)
    assert profile["full_name"] == "Test Student"
    assert profile["email"]
    assert profile["role"] == "user"
    assert profile["is_active"] is True
    assert profile["theme_preference"] in ("light", "dark", "system")
    assert profile["avatar_url"] is None  # falls back to initials
    assert profile["created_at"]


def test_profile_never_exposes_secrets(client):
    raw = json.dumps(_me(client))
    assert "password" not in raw
    assert "password_hash" not in raw
    assert "token" not in raw.lower()


# --------------------------------------------------------------------------- #
# 2. Editing the profile
# --------------------------------------------------------------------------- #
def test_update_full_name_persists(client):
    response = client.patch("/api/profile/me", json={"full_name": "Grace Hopper"})
    assert response.status_code == 200, response.text
    assert response.json()["full_name"] == "Grace Hopper"

    # Survives a fresh read ...
    assert _me(client)["full_name"] == "Grace Hopper"
    # ... and is reflected on the sign-in payload too.
    assert client.get("/api/auth/me").json()["full_name"] == "Grace Hopper"


def test_update_full_name_rejects_blank(client):
    assert client.patch("/api/profile/me", json={"full_name": " "}).status_code == 422


def test_user_cannot_change_own_role(client):
    # ``role`` is not an editable field, so it is silently ignored.
    response = client.patch("/api/profile/me", json={"full_name": "Me", "role": "admin"})
    assert response.status_code == 200
    assert response.json()["role"] == "user"
    assert client.get("/api/auth/me").json()["role"] == "user"


# --------------------------------------------------------------------------- #
# 3. Profile picture
# --------------------------------------------------------------------------- #
def test_upload_and_remove_avatar(client):
    upload = client.post(
        "/api/profile/me/avatar",
        files={"file": ("me.png", PNG_BYTES, "image/png")},
    )
    assert upload.status_code == 200, upload.text
    url = upload.json()["avatar_url"]
    assert url and url.startswith("/media/avatars/")
    assert _me(client)["avatar_url"] == url

    removed = client.delete("/api/profile/me/avatar")
    assert removed.status_code == 200
    assert removed.json()["avatar_url"] is None


def test_avatar_rejects_non_image(client):
    response = client.post(
        "/api/profile/me/avatar",
        files={"file": ("notes.txt", b"just some text", "text/plain")},
    )
    assert response.status_code == 400


# --------------------------------------------------------------------------- #
# 4. Password change
# --------------------------------------------------------------------------- #
def test_change_password_requires_the_current_one(client):
    response = client.post(
        "/api/profile/me/password",
        json={
            "current_password": "wrong-password",
            "new_password": "brand-new-123",
            "confirm_password": "brand-new-123",
        },
    )
    assert response.status_code == 400


def test_change_password_rejects_mismatch(client):
    response = client.post(
        "/api/profile/me/password",
        json={
            "current_password": "password123",
            "new_password": "brand-new-123",
            "confirm_password": "different-123",
        },
    )
    assert response.status_code == 422


def test_change_password_then_sign_in_with_new_password(client, anon_client):
    email = _me(client)["email"]
    response = client.post(
        "/api/profile/me/password",
        json={
            "current_password": "password123",
            "new_password": "brand-new-123",
            "confirm_password": "brand-new-123",
        },
    )
    assert response.status_code == 200, response.text

    client.post("/api/auth/logout")
    old = anon_client.post("/api/auth/login", json={"email": email, "password": "password123"})
    assert old.status_code == 401

    new = anon_client.post("/api/auth/login", json={"email": email, "password": "brand-new-123"})
    assert new.status_code == 200, new.text


# --------------------------------------------------------------------------- #
# 5. Theme preference (stored with the account)
# --------------------------------------------------------------------------- #
def test_theme_preference_is_persisted(client):
    assert _me(client)["theme_preference"] == "light"
    response = client.patch("/api/profile/me/theme", json={"theme": "dark"})
    assert response.status_code == 200, response.text
    assert response.json()["theme_preference"] == "dark"
    assert _me(client)["theme_preference"] == "dark"

    # "system" is a valid value too.
    assert client.patch("/api/profile/me/theme", json={"theme": "system"}).status_code == 200
    assert _me(client)["theme_preference"] == "system"


def test_theme_preference_rejects_unknown_value(client):
    assert client.patch("/api/profile/me/theme", json={"theme": "neon"}).status_code == 422


# --------------------------------------------------------------------------- #
# 6. Access control
# --------------------------------------------------------------------------- #
def test_profile_routes_require_authentication(anon_client):
    assert anon_client.get("/api/profile/me").status_code == 401
    assert anon_client.patch("/api/profile/me", json={"full_name": "Anon"}).status_code == 401
    assert anon_client.patch("/api/profile/me/theme", json={"theme": "dark"}).status_code == 401
    assert (
        anon_client.post(
            "/api/profile/me/password",
            json={
                "current_password": "x",
                "new_password": "abcdefgh",
                "confirm_password": "abcdefgh",
            },
        ).status_code
        == 401
    )


def test_profile_only_ever_returns_the_caller(client, make_user):
    other = make_user(full_name="Someone Else")
    me = _me(client)
    assert me["email"] != other["email"]
    # The route takes no id, so there is nothing to tamper with — and the
    # returned profile is always the caller's own.
    assert client.get("/api/profile/me").json()["id"] == me["id"]


# --------------------------------------------------------------------------- #
# 7. Admin dashboard counters equal a direct database query
# --------------------------------------------------------------------------- #
def test_admin_counters_match_the_database_exactly(admin_client):
    from app.database import SessionLocal, User

    db = SessionLocal()
    try:
        total = db.query(func.count(User.id)).scalar()
        admins = (
            db.query(func.count(User.id)).filter(User.role == "admin").scalar()
        )
        active = (
            db.query(func.count(User.id)).filter(User.is_active.is_(True)).scalar()
        )
    finally:
        db.close()

    data = admin_client.get("/api/admin/overview").json()
    assert data["total_users"] == total
    assert data["total_admins"] == admins
    assert data["active_users"] == active
    # Every account is counted exactly once.
    assert data["active_users"] + data["disabled_users"] == data["total_users"]


def test_user_list_counts_each_user_once(admin_client, make_user):
    make_user()
    response = admin_client.get("/api/admin/users", params={"page_size": 100})
    assert response.status_code == 200
    ids = [item["id"] for item in response.json()["items"]]
    assert len(ids) == len(set(ids))  # no duplicates from a JOIN
