"""End-to-end API tests using FastAPI's TestClient (Gemini is mocked)."""

from __future__ import annotations

import json
import uuid

from app.rag.ingestion import process_document


def _unique_text() -> str:
    return (
        uuid.uuid4().hex
        + ". Photosynthesis converts light energy into chemical energy inside the "
        "chloroplasts. Oxygen is released as a by-product of the reaction."
    )


def _upload(client, text: str, filename: str = "notes.txt"):
    response = client.post(
        "/api/documents/upload",
        files={"files": (filename, text.encode("utf-8"), "text/plain")},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _upload_and_index(client, text: str | None = None, filename: str = "notes.txt") -> str:
    payload = _upload(client, text or _unique_text(), filename)
    document_id = payload["documents"][0]["id"]
    process_document(document_id)  # run indexing synchronously for the test
    return document_id


# --------------------------------------------------------------------------- #
# System endpoints
# --------------------------------------------------------------------------- #
def test_health_endpoint(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["gemini_configured"] is True
    assert "MiniLM" in data["embedding_model"]


def test_settings_endpoint_hides_the_api_key(client):
    response = client.get("/api/settings")
    assert response.status_code == 200
    data = response.json()
    assert data["chunk_size"] > 0
    assert "gemini_api_key" not in data


def test_stats_endpoint(client):
    response = client.get("/api/stats")
    assert response.status_code == 200
    data = response.json()
    assert set(["documents", "indexed_documents", "chunks"]).issubset(data)


# --------------------------------------------------------------------------- #
# Document lifecycle
# --------------------------------------------------------------------------- #
def test_upload_index_and_list_document(client, monkeypatch):
    # Keep the upload + indexing fully synchronous.
    document_id = _upload_and_index(client)

    listing = client.get("/api/documents").json()
    match = next(doc for doc in listing if doc["id"] == document_id)
    assert match["status"] == "indexed"
    assert match["num_chunks"] >= 1

    detail = client.get(f"/api/documents/{document_id}").json()
    assert detail["filename"] == "notes.txt"

    deleted = client.delete(f"/api/documents/{document_id}")
    assert deleted.status_code == 200
    assert client.get(f"/api/documents/{document_id}").status_code == 404


def test_upload_rejects_unsupported_file_type(client):
    response = client.post(
        "/api/documents/upload",
        files={"files": ("resume.md", b"# heading", "text/markdown")},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["rejected"] and data["rejected"][0]["filename"] == "resume.md"


def test_upload_detects_duplicates(client):
    text = _unique_text()
    _upload(client, text)
    payload = _upload(client, text)
    assert payload["duplicates"] == ["notes.txt"]


# --------------------------------------------------------------------------- #
# Chat
# --------------------------------------------------------------------------- #
def test_chat_returns_answer_with_citations(client, fake_gemini):
    document_id = _upload_and_index(client)
    fake_gemini.text = "Photosynthesis occurs in the chloroplasts [1]."

    response = client.post(
        "/api/chat",
        json={"question": "Where does photosynthesis occur?", "document_ids": [document_id]},
    )
    assert response.status_code == 200, response.text
    data = response.json()

    assert "chloroplast" in data["answer"]
    assert data["session_id"]
    assert len(data["citations"]) == 1
    assert data["citations"][0]["filename"] == "notes.txt"

    sessions = client.get("/api/chat/sessions").json()
    assert any(session["id"] == data["session_id"] for session in sessions)

    detail = client.get(f"/api/chat/sessions/{data['session_id']}").json()
    roles = [message["role"] for message in detail["messages"]]
    assert roles == ["user", "assistant"]

    assert client.delete(f"/api/chat/sessions/{data['session_id']}").status_code == 200


def test_chat_follow_up_reuses_session(client, fake_gemini):
    document_id = _upload_and_index(client)
    fake_gemini.text = "First grounded answer [1]."
    first = client.post(
        "/api/chat", json={"question": "What is photosynthesis?", "document_ids": [document_id]}
    ).json()

    fake_gemini.text = "Follow-up answer [1]."
    second = client.post(
        "/api/chat",
        json={"question": "Why is it important?", "session_id": first["session_id"]},
    ).json()

    assert second["session_id"] == first["session_id"]


# --------------------------------------------------------------------------- #
# Study tools
# --------------------------------------------------------------------------- #
def test_summary_and_notes(client, fake_gemini):
    document_id = _upload_and_index(client)
    fake_gemini.text = "## Summary\n- Plants make food using sunlight [1]."

    summary = client.post("/api/study/summary", json={"document_ids": [document_id], "mode": "short"})
    assert summary.status_code == 200
    assert "Summary" in summary.json()["summary"]

    notes = client.post("/api/study/notes", json={"document_ids": [document_id]})
    assert notes.status_code == 200
    assert notes.json()["mode"] == "notes"


def test_explain_topic_uses_rag(client, fake_gemini):
    document_id = _upload_and_index(client)
    fake_gemini.text = "In simple terms, photosynthesis is how plants eat sunlight [1]."

    response = client.post(
        "/api/study/explain",
        json={"document_ids": [document_id], "question": "photosynthesis"},
    )
    assert response.status_code == 200
    assert "photosynthesis" in response.json()["summary"].lower()


def test_quiz_generation_and_scoring(client, fake_gemini):
    document_id = _upload_and_index(client)
    fake_gemini.text = json.dumps(
        {
            "questions": [
                {
                    "type": "mcq",
                    "question": "Where does photosynthesis occur?",
                    "options": ["Chloroplasts", "Nucleus", "Ribosome", "Vacuole"],
                    "answer": "Chloroplasts",
                    "explanation": "Chlorophyll is in the chloroplasts.",
                    "source": 1,
                },
                {
                    "type": "true_false",
                    "question": "Photosynthesis releases oxygen.",
                    "answer": "True",
                    "explanation": "Oxygen is a by-product.",
                    "source": 1,
                },
                {
                    "type": "short_answer",
                    "question": "Which gas do plants take in?",
                    "answer": "carbon dioxide",
                    "explanation": "CO2 is used to build glucose.",
                    "source": 1,
                },
            ]
        }
    )

    quiz = client.post(
        "/api/study/quiz",
        json={
            "document_ids": [document_id],
            "num_mcq": 1,
            "num_true_false": 1,
            "num_short_answer": 1,
        },
    )
    assert quiz.status_code == 200, quiz.text
    quiz_data = quiz.json()
    assert len(quiz_data["questions"]) == 3
    assert quiz_data["quiz_id"]

    result = client.post(
        "/api/study/quiz/score",
        json={
            "quiz_id": quiz_data["quiz_id"],
            # one deliberate mistake
            "answers": {"q1": "Nucleus", "q2": "True", "q3": "carbon dioxide"},
        },
    )
    assert result.status_code == 200
    scored = result.json()
    assert scored["total"] == 3
    assert scored["correct"] == 2
    assert abs(scored["score"] - 66.7) < 0.1
    assert all("explanation" in item for item in scored["details"])


def test_summary_without_documents_returns_friendly_error(client):
    response = client.post("/api/study/summary", json={"document_ids": ["does-not-exist"]})
    assert response.status_code == 400
    assert "indexed" in response.json()["detail"].lower()
