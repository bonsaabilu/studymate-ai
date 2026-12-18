"""Authentication tests: registration, sign-in, sessions and route protection."""

from __future__ import annotations

import uuid

# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _new_email() -> str:
    return f"user-{uuid.uuid4().hex}@example.com"


def _register(client, email: str | None = None, password: str = "password123", name: str = "Ada Lovelace"):
    return client.post(
        "/api/auth/register",
        json={"full_name": name, "email": email or _new_email(), "password": password},
    )


# --------------------------------------------------------------------------- #
# Registration
# --------------------------------------------------------------------------- #
def test_register_creates_account_and_signs_in(anon_client):
    email = _new_email()
    response = _register(anon_client, email=email)
    assert response.status_code == 201, response.text

    user = response.json()["user"]
    assert user["email"] == email
    assert user["full_name"] == "Ada Lovelace"
    assert "password" not in user  # the hash is never sent back

    # The registration also started a session.
    me = anon_client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == email


def test_register_rejects_duplicate_email(anon_client):
    email = _new_email()
    assert _register(anon_client, email=email).status_code == 201
    again = _register(anon_client, email=email)
    assert again.status_code == 400
    assert "already exists" in again.json()["detail"].lower()


def test_register_rejects_invalid_email(anon_client):
    response = _register(anon_client, email="not-an-email")
    assert response.status_code == 422


def test_register_rejects_short_password(anon_client):
    response = _register(anon_client, password="short")
    assert response.status_code == 422


def test_password_is_stored_hashed(anon_client):
    """The database must never contain the plain-text password."""
    from app.database import SessionLocal
    from app.services.auth import get_user_by_email

    email = _new_email()
    _register(anon_client, email=email, password="Sup3rSecret!")

    db = SessionLocal()
    try:
        user = get_user_by_email(db, email)
        assert user is not None
        assert user.password_hash != "Sup3rSecret!"
        assert user.password_hash.startswith("$2")  # bcrypt hash prefix
    finally:
        db.close()


# --------------------------------------------------------------------------- #
# Sign in
# --------------------------------------------------------------------------- #
def test_login_with_valid_credentials(anon_client):
    email = _new_email()
    _register(anon_client, email=email, password="password123")
    anon_client.post("/api/auth/logout")

    response = anon_client.post(
        "/api/auth/login", json={"email": email, "password": "password123"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["user"]["email"] == email
    assert anon_client.get("/api/auth/me").status_code == 200


def test_login_rejects_wrong_password(anon_client):
    email = _new_email()
    _register(anon_client, email=email, password="password123")
    anon_client.post("/api/auth/logout")

    response = anon_client.post(
        "/api/auth/login", json={"email": email, "password": "wrong-password"}
    )
    assert response.status_code == 401
    assert anon_client.get("/api/auth/me").status_code == 401


def test_login_rejects_unknown_email(anon_client):
    response = anon_client.post(
        "/api/auth/login", json={"email": _new_email(), "password": "password123"}
    )
    assert response.status_code == 401


# --------------------------------------------------------------------------- #
# Sessions, /me and logout
# --------------------------------------------------------------------------- #
def test_me_requires_authentication(anon_client):
    response = anon_client.get("/api/auth/me")
    assert response.status_code == 401


def test_logout_ends_the_session(anon_client):
    _register(anon_client)
    assert anon_client.get("/api/auth/me").status_code == 200

    assert anon_client.post("/api/auth/logout").status_code == 200
    assert anon_client.get("/api/auth/me").status_code == 401


# --------------------------------------------------------------------------- #
# Protected application routes
# --------------------------------------------------------------------------- #
def test_protected_routes_reject_anonymous_users(anon_client):
    assert anon_client.get("/api/documents").status_code == 401
    assert anon_client.get("/api/stats").status_code == 401
    assert anon_client.get("/api/chat/sessions").status_code == 401
    assert anon_client.get("/api/agent/tools").status_code == 401


def test_public_routes_still_work_without_authentication(anon_client):
    assert anon_client.get("/api/health").status_code == 200
    assert anon_client.get("/api/settings").status_code == 200


def test_protected_routes_work_when_signed_in(client):
    assert client.get("/api/documents").status_code == 200
    assert client.get("/api/stats").status_code == 200
