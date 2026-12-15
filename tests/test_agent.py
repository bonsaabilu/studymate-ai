"""Tests for the AI Agent Mode (Gemini is mocked via the ``fake_gemini`` fixture).

The agent runs a JSON planning loop, so each test feeds the model a scripted
sequence of planner replies (and, where a tool itself calls Gemini, the tool's
own reply too).
"""

from __future__ import annotations

import json
import uuid


def _unique_text() -> str:
    return (
        uuid.uuid4().hex
        + ". Photosynthesis converts light energy into chemical energy inside the "
        "chloroplasts. Oxygen is released as a by-product of the reaction."
    )


def _upload_and_index(client, text: str | None = None, filename: str = "notes.txt") -> str:
    from app.rag.ingestion import process_document

    response = client.post(
        "/api/documents/upload",
        files={"files": (filename, (text or _unique_text()).encode("utf-8"), "text/plain")},
    )
    assert response.status_code == 200, response.text
    document_id = response.json()["documents"][0]["id"]
    process_document(document_id)  # index synchronously for the test
    return document_id


def _plan(action: str, action_input: dict | None = None, thought: str = "thinking") -> str:
    return json.dumps({"thought": thought, "action": action, "action_input": action_input or {}})


def _final(answer: str, thought: str = "done") -> str:
    return json.dumps({"thought": thought, "final_answer": answer})


# --------------------------------------------------------------------------- #
# Tool discovery
# --------------------------------------------------------------------------- #
def test_agent_tools_endpoint_lists_tools(client):
    response = client.get("/api/agent/tools")
    assert response.status_code == 200
    names = {tool["name"] for tool in response.json()}
    assert {"list_documents", "search_documents", "summarize", "make_notes", "explain_topic", "make_quiz"}.issubset(
        names
    )


# --------------------------------------------------------------------------- #
# The decision loop
# --------------------------------------------------------------------------- #
def test_agent_searches_then_finalises(client, fake_gemini):
    document_id = _upload_and_index(client)
    # 1) plan -> search_documents, 2) the tool's own Gemini call, 3) plan -> final answer
    fake_gemini.queue = [
        _plan("search_documents", {"query": "Where does photosynthesis occur?"}),
        "Photosynthesis occurs in the chloroplasts [1].",
        _final("Photosynthesis occurs in the chloroplasts [1]."),
    ]

    response = client.post(
        "/api/agent",
        json={"message": "Where does photosynthesis occur?", "document_ids": [document_id]},
    )
    assert response.status_code == 200, response.text
    data = response.json()

    assert data["tools_used"] == ["search_documents"]
    assert "chloroplast" in data["answer"]
    assert data["stopped_reason"] == "final_answer"
    assert len(data["steps"]) == 2
    assert data["steps"][0]["tool"] == "search_documents"

    # A real citation from the student's own document, not an invented one.
    assert len(data["citations"]) == 1
    assert data["citations"][0]["filename"] == "notes.txt"


def test_agent_list_documents_tool(client, fake_gemini):
    _upload_and_index(client)
    fake_gemini.queue = [
        _plan("list_documents"),
        _final("You have one document."),
    ]

    data = client.post("/api/agent", json={"message": "What documents do I have?"}).json()
    assert data["tools_used"] == ["list_documents"]
    assert "notes.txt" in data["steps"][0]["observation"]


def test_agent_recovers_from_unknown_tool(client, fake_gemini):
    _upload_and_index(client)
    fake_gemini.queue = [
        _plan("does_not_exist"),
        _final("I could not use that tool."),
    ]

    data = client.post("/api/agent", json={"message": "hello"}).json()
    assert data["tools_used"] == ["does_not_exist"]
    assert "Unknown tool" in data["steps"][0]["observation"]
    assert data["answer"] == "I could not use that tool."


def test_agent_stops_at_max_steps(client, fake_gemini):
    _upload_and_index(client)
    # The model keeps asking for a tool and never finalises.
    fake_gemini.queue = [_plan("list_documents")]

    data = client.post(
        "/api/agent", json={"message": "keep going", "max_steps": 1}
    ).json()
    assert data["stopped_reason"] == "max_steps"
    assert "notes.txt" in data["answer"]


# --------------------------------------------------------------------------- #
# Conversation context + validation
# --------------------------------------------------------------------------- #
def test_agent_keeps_conversation_context(client, fake_gemini):
    document_id = _upload_and_index(client)

    fake_gemini.text = _final("First answer.")
    first = client.post(
        "/api/agent", json={"message": "Hello", "document_ids": [document_id]}
    ).json()

    fake_gemini.text = _final("Second answer.")
    second = client.post(
        "/api/agent", json={"message": "Follow up", "session_id": first["session_id"]}
    ).json()

    assert second["session_id"] == first["session_id"]

    # Both exchanges are stored in the shared chat history.
    detail = client.get(f"/api/chat/sessions/{first['session_id']}").json()
    roles = [message["role"] for message in detail["messages"]]
    assert roles == ["user", "assistant", "user", "assistant"]
    assert detail["messages"][-1]["content"] == "Second answer."


def test_agent_rejects_empty_message(client):
    response = client.post("/api/agent", json={"message": "   "})
    assert response.status_code == 400
