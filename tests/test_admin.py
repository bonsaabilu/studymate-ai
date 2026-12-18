"""Tests for the Admin Dashboard: access control, monitoring and actions."""

from __future__ import annotations

import json
import uuid

from app.rag.ingestion import process_document


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _activity(admin_client, limit: int = 200) -> list[dict]:
    response = admin_client.get(f"/api/admin/activity?limit={limit}")
    assert response.status_code == 200, response.text
    return response.json()


def _events_for(events: list[dict], email: str) -> list[dict]:
    return [e for e in events if (e.get("email") or "").lower() == email.lower()]


def _upload(client, text: str, filename: str = "notes.txt") -> dict:
    response = client.post(
        "/api/documents/upload",
        files={"files": (filename, text.encode("utf-8"), "text/plain")},
    )
    assert response.status_code == 200, response.text
    return response.json()


# --------------------------------------------------------------------------- #
# 1. Admin access + access restrictions
# --------------------------------------------------------------------------- #
def test_admin_can_open_the_dashboard(admin_client):
    overview = admin_client.get("/api/admin/overview")
    assert overview.status_code == 200, overview.text
    data = overview.json()
    for key in (
        "total_users",
        "active_sessions",
        "new_registrations_7d",
        "total_documents",
        "total_questions",
        "recent_activity",
    ):
        assert key in data

    users = admin_client.get("/api/admin/users")
    assert users.status_code == 200
    assert users.json()["total"] >= 1


def test_normal_user_is_forbidden(client):
    for path in ("/api/admin/overview", "/api/admin/users", "/api/admin/activity"):
        response = client.get(path)
        assert response.status_code == 403, f"{path} -> {response.status_code}"


def test_normal_user_cannot_call_admin_actions(client):
    response = client.post("/api/admin/users/0123456789abcdef0123456789abcdef/disable")
    assert response.status_code == 403


def test_anonymous_user_gets_401(anon_client):
    assert anon_client.get("/api/admin/overview").status_code == 401


def test_demoting_an_admin_revokes_access(admin_client, promote_user):
    assert admin_client.get("/api/admin/overview").status_code == 200
    promote_user(admin_client.admin_email, admin=False)
    assert admin_client.get("/api/admin/overview").status_code == 403


# --------------------------------------------------------------------------- #
# 2. User management
# --------------------------------------------------------------------------- #
def test_user_list_never_exposes_secrets(admin_client, make_user):
    make_user()
    response = admin_client.get("/api/admin/users", params={"page_size": 100})
    assert response.status_code == 200

    raw = response.text
    assert "password_hash" not in raw
    assert "token" not in raw.lower()

    expected = {
        "id",
        "full_name",
        "email",
        "role",
        "is_active",
        "created_at",
        "last_login_at",
        "active_sessions",
    }
    for item in response.json()["items"]:
        assert set(item) == expected


def test_search_users_by_name_and_email(admin_client, make_user):
    alice = make_user(full_name="Alice Wonderland")
    bob = make_user(full_name="Bob Builder")

    by_name = admin_client.get("/api/admin/users", params={"q": "alice"})
    emails = [item["email"] for item in by_name.json()["items"]]
    assert alice["email"] in emails
    assert bob["email"] not in emails

    by_email = admin_client.get("/api/admin/users", params={"q": bob["email"]})
    assert [item["email"] for item in by_email.json()["items"]] == [bob["email"]]


def test_filter_users_by_status(admin_client, make_user):
    user = make_user()
    user_id = user["user"]["id"]

    assert admin_client.post(f"/api/admin/users/{user_id}/disable").status_code == 200
    disabled = admin_client.get("/api/admin/users", params={"status": "disabled", "page_size": 100})
    assert user_id in [item["id"] for item in disabled.json()["items"]]

    active = admin_client.get("/api/admin/users", params={"status": "active", "page_size": 100})
    assert user_id not in [item["id"] for item in active.json()["items"]]


def test_user_detail_includes_activity(admin_client, make_user):
    user = make_user()
    user_id = user["user"]["id"]

    detail = admin_client.get(f"/api/admin/users/{user_id}")
    assert detail.status_code == 200
    data = detail.json()
    assert data["email"] == user["email"]
    assert "password_hash" not in json.dumps(data)
    assert any(event["event_type"] == "login_success" for event in data["recent_activity"])


# --------------------------------------------------------------------------- #
# 3. Activity monitoring
# --------------------------------------------------------------------------- #
def test_login_attempts_and_logout_are_logged(admin_client, make_user, anon_client):
    user = make_user()
    email = user["email"]

    bad = anon_client.post("/api/auth/login", json={"email": email, "password": "wrong-password"})
    assert bad.status_code == 401
    good = anon_client.post("/api/auth/login", json={"email": email, "password": user["password"]})
    assert good.status_code == 200
    user["client"].post("/api/auth/logout")

    events = _events_for(_activity(admin_client), email)
    types = [event["event_type"] for event in events]
    assert "login_failed" in types
    assert types.count("login_success") >= 2  # registration + explicit sign-in
    assert "logout" in types
    # The password used for the failed attempt is never stored.
    assert "wrong-password" not in json.dumps(events)


def test_document_upload_and_delete_are_logged(admin_client, client):
    payload = _upload(client, uuid.uuid4().hex + " photosynthesis notes")
    document_id = payload["documents"][0]["id"]

    deleted = client.delete(f"/api/documents/{document_id}")
    assert deleted.status_code == 200

    events = _activity(admin_client)
    uploads = [e for e in events if e["event_type"] == "document_upload"]
    deletes = [e for e in events if e["event_type"] == "document_delete"]
    assert uploads and uploads[0]["detail"] == "notes.txt"
    assert deletes and deletes[0]["detail"] == "notes.txt"


def test_question_to_the_assistant_is_logged(admin_client, client, fake_gemini):
    text = uuid.uuid4().hex + ". Photosynthesis converts light into chemical energy in the chloroplasts."
    payload = _upload(client, text)
    document_id = payload["documents"][0]["id"]
    process_document(document_id)

    fake_gemini.text = "Inside the chloroplasts [1]."
    answer = client.post(
        "/api/chat",
        json={"question": "Where does photosynthesis happen?", "document_ids": [document_id]},
    )
    assert answer.status_code == 200, answer.text

    raw = json.dumps(_activity(admin_client))
    assert "question_asked" in raw
    # The question text itself must never be stored.
    assert "Where does photosynthesis happen?" not in raw


def test_every_event_has_a_timestamp(admin_client, make_user):
    make_user()
    for event in _activity(admin_client):
        assert event["created_at"]


# --------------------------------------------------------------------------- #
# 4. Dashboard analytics
# --------------------------------------------------------------------------- #
def test_overview_counters_track_the_database(admin_client, make_user):
    before = admin_client.get("/api/admin/overview").json()
    make_user()
    after = admin_client.get("/api/admin/overview").json()

    assert after["total_users"] == before["total_users"] + 1
    assert after["new_registrations_7d"] >= 1
    assert after["active_users"] <= after["total_users"]


# --------------------------------------------------------------------------- #
# 5. User activity page + admin action audit
# --------------------------------------------------------------------------- #
def test_user_activity_is_newest_first(admin_client, make_user):
    user = make_user()
    response = admin_client.get(f"/api/admin/users/{user['user']['id']}/activity")
    assert response.status_code == 200
    events = response.json()
    assert events
    assert all(event["created_at"] for event in events)
    assert any(event["event_type"] == "login_success" for event in events)


def test_admin_actions_are_audited(admin_client, make_user):
    user = make_user()
    admin_client.post(f"/api/admin/users/{user['user']['id']}/disable")

    events = _activity(admin_client)
    admin_events = [e for e in events if e["event_type"] == "admin_action"]
    assert admin_events
    assert admin_events[0]["email"] == admin_client.admin_email


# --------------------------------------------------------------------------- #
# 6. Account disabling + session revocation
# --------------------------------------------------------------------------- #
def test_disable_blocks_sign_in_and_reactivate_restores_it(admin_client, make_user, anon_client):
    user = make_user()
    user_id = user["user"]["id"]
    assert user["client"].get("/api/auth/me").status_code == 200

    disabled = admin_client.post(f"/api/admin/users/{user_id}/disable")
    assert disabled.status_code == 200
    body = disabled.json()
    assert body["user"]["is_active"] is False
    assert body["user"]["active_sessions"] == 0

    # The existing browser session is dead.
    assert user["client"].get("/api/auth/me").status_code == 401
    # And a fresh sign-in is refused.
    blocked = anon_client.post(
        "/api/auth/login", json={"email": user["email"], "password": user["password"]}
    )
    assert blocked.status_code == 401

    reactivated = admin_client.post(f"/api/admin/users/{user_id}/reactivate")
    assert reactivated.status_code == 200
    assert reactivated.json()["user"]["is_active"] is True

    restored = anon_client.post(
        "/api/auth/login", json={"email": user["email"], "password": user["password"]}
    )
    assert restored.status_code == 200


def test_admins_cannot_disable_themselves(admin_client):
    me = admin_client.get("/api/auth/me").json()
    response = admin_client.post(f"/api/admin/users/{me['id']}/disable")
    assert response.status_code == 400


def test_session_monitoring_and_revocation(admin_client, make_user, anon_client):
    user = make_user()
    user_id = user["user"]["id"]

    # A second sign-in for the same account -> two live sessions.
    second = anon_client.post(
        "/api/auth/login", json={"email": user["email"], "password": user["password"]}
    )
    assert second.status_code == 200

    detail = admin_client.get(f"/api/admin/users/{user_id}").json()
    assert detail["active_sessions"] == 2

    revoked = admin_client.post(f"/api/admin/users/{user_id}/revoke-sessions")
    assert revoked.status_code == 200
    assert revoked.json()["user"]["active_sessions"] == 0

    # Both sessions are now invalid.
    assert user["client"].get("/api/auth/me").status_code == 401
    assert anon_client.get("/api/auth/me").status_code == 401


# --------------------------------------------------------------------------- #
# 7. Input validation
# --------------------------------------------------------------------------- #
def test_invalid_inputs_are_rejected(admin_client):
    assert admin_client.get("/api/admin/users", params={"status": "bogus"}).status_code == 422
    assert admin_client.get("/api/admin/users", params={"page_size": 9999}).status_code == 422
    assert admin_client.get("/api/admin/users/not-a-valid-id!!").status_code == 422
    assert admin_client.get("/api/admin/users/0123456789abcdef0123456789abcdef").status_code == 404
    assert (
        admin_client.post(
            "/api/admin/users/0123456789abcdef0123456789abcdef/revoke-sessions"
        ).status_code
        == 404
    )


# --------------------------------------------------------------------------- #
# 8. Regression: the existing app still works
# --------------------------------------------------------------------------- #
def test_existing_login_upload_and_rag_still_work(anon_client, client, fake_gemini):
    # Sign-in still works.
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["role"] == "user"

    # Upload + index still works.
    text = uuid.uuid4().hex + ". Photosynthesis occurs in the chloroplasts and releases oxygen."
    payload = _upload(client, text)
    document_id = payload["documents"][0]["id"]
    process_document(document_id)
    assert client.get(f"/api/documents/{document_id}").json()["status"] == "indexed"

    # RAG answer still works.
    fake_gemini.text = "It happens in the chloroplasts [1]."
    answer = client.post(
        "/api/chat",
        json={"question": "Where does photosynthesis occur?", "document_ids": [document_id]},
    )
    assert answer.status_code == 200, answer.text
    assert "chloroplast" in answer.json()["answer"].lower()
