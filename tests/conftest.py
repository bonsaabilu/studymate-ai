"""Shared pytest fixtures for the StudyMate AI test suite.

Important: the environment variables below are set **before** the application
is imported. ``app.config.get_settings`` builds its paths from those variables,
so the whole app (SQLite, uploads, ChromaDB) points at a throwaway temporary
folder and your real ``data/`` directory is never touched.
"""

from __future__ import annotations

import os
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

# --- Make the project root importable ------------------------------------- #
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# --- Redirect the app to a temporary data directory ----------------------- #
_TMP = Path(tempfile.mkdtemp(prefix="studymate_tests_"))
os.environ["UPLOAD_DIR"] = str(_TMP / "uploads")
os.environ["CHROMA_DIR"] = str(_TMP / "chroma")
os.environ["SQLITE_PATH"] = str(_TMP / "studymate_test.db")
os.environ["GEMINI_API_KEY"] = "test-api-key"
# Keep the tests fast and deterministic.
os.environ["GEMINI_CACHE_ENABLED"] = "false"
os.environ["GEMINI_MAX_RETRIES"] = "3"
os.environ["GEMINI_BASE_BACKOFF"] = "0.001"
os.environ["GEMINI_MAX_BACKOFF"] = "0.01"
os.environ["CHUNK_SIZE"] = "400"
os.environ["CHUNK_OVERLAP"] = "60"
os.environ["TOP_K"] = "4"

# These imports must come *after* the environment variables are set.
from app.database import Document, SessionLocal, init_db  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _prepare_database():
    """Create the SQLite tables once for the whole test session."""
    init_db()
    yield


# --------------------------------------------------------------------------- #
# Fake Gemini client
# --------------------------------------------------------------------------- #
class FakeGemini:
    """A stand-in for the real GeminiClient.

    It records the prompts it receives and returns whatever text the test set
    via ``text`` (or pops the next entry from ``queue``).
    """

    def __init__(self):
        self.text = "This is a fake answer [1]."
        self.model = "fake-gemini"
        self.queue = []
        self.calls = []
        self.raises = None

    def generate(
        self,
        prompt: str,
        system_instruction=None,
        temperature=None,
        max_output_tokens=None,
        json_mode: bool = False,
        use_cache: bool = True,
    ):
        from app.services.gemini import GenerationResult

        self.calls.append({"prompt": prompt, "json_mode": json_mode})
        if self.raises is not None:
            raise self.raises
        text = self.queue.pop(0) if self.queue else self.text
        return GenerationResult(text=text, model=self.model, cached=False)


@pytest.fixture
def fake_gemini(monkeypatch):
    """Replace the shared Gemini client with a fake for the duration of a test.

    Every module calls ``app.services.gemini.get_gemini_client()``, which returns
    the module-level ``_client``. Patching that one attribute therefore mocks
    Gemini everywhere (chat, summaries, quizzes, ...).
    """
    import app.services.gemini as gemini_module

    fake = FakeGemini()
    monkeypatch.setattr(gemini_module, "_client", fake, raising=False)
    yield fake


# --------------------------------------------------------------------------- #
# Document helpers
# --------------------------------------------------------------------------- #
PHOTOSYNTHESIS_TEXT = (
    "Photosynthesis is the process by which green plants convert light energy "
    "into chemical energy. It takes place inside the chloroplasts, which contain "
    "the green pigment chlorophyll. During photosynthesis, carbon dioxide and "
    "water are turned into glucose and oxygen. The oxygen is released into the "
    "air as a by-product. "
)


@pytest.fixture
def make_document():
    """Factory that uploads + indexes a text document and cleans it up after."""
    created_ids = []

    def _make(text: str | None = None, filename: str = "notes.txt") -> str:
        from app.rag.ingestion import process_document, register_upload

        if text is None:
            # A unique prefix stops duplicate-detection from collapsing fixtures.
            text = uuid.uuid4().hex + ". " + PHOTOSYNTHESIS_TEXT

        db = SessionLocal()
        try:
            document, status, _ = register_upload(db, filename, text.encode("utf-8"))
            document_id = document.id if document is not None else None
        finally:
            db.close()

        if status == "created" and document_id:
            process_document(document_id)
            created_ids.append(document_id)
        return document_id

    yield _make

    from app.rag.ingestion import purge_document

    db = SessionLocal()
    try:
        for document_id in created_ids:
            document = db.get(Document, document_id)
            if document is not None:
                purge_document(db, document)
    finally:
        db.close()


@pytest.fixture
def client(monkeypatch):
    """A FastAPI TestClient with background indexing disabled.

    The client signs in a throwaway account so the now-protected API routes are
    reachable; the session cookie is kept in the client's cookie jar. Tests that
    need an indexed document call ``process_document`` themselves so they never
    have to wait for a background worker.
    """
    from fastapi.testclient import TestClient

    import app.main as main
    import app.rag.ingestion as ingestion
    import app.routers.documents as documents_router

    monkeypatch.setattr(documents_router, "submit_processing", lambda document_id: None)
    monkeypatch.setattr(ingestion, "submit_processing", lambda document_id: None)

    with TestClient(main.app) as test_client:
        response = test_client.post(
            "/api/auth/register",
            json={
                "full_name": "Test Student",
                "email": f"student-{uuid.uuid4().hex}@example.com",
                "password": "password123",
            },
        )
        assert response.status_code == 201, response.text
        yield test_client


@pytest.fixture
def anon_client(monkeypatch):
    """A TestClient that is *not* signed in (for auth-specific tests)."""
    from fastapi.testclient import TestClient

    import app.main as main
    import app.rag.ingestion as ingestion
    import app.routers.documents as documents_router

    monkeypatch.setattr(documents_router, "submit_processing", lambda document_id: None)
    monkeypatch.setattr(ingestion, "submit_processing", lambda document_id: None)

    with TestClient(main.app) as test_client:
        yield test_client


# --------------------------------------------------------------------------- #
# Admin fixtures
# --------------------------------------------------------------------------- #
def _quiet_background(monkeypatch) -> None:
    """Make uploads index synchronously-ish by disabling the worker submit."""
    import app.rag.ingestion as ingestion
    import app.routers.documents as documents_router

    monkeypatch.setattr(documents_router, "submit_processing", lambda document_id: None)
    monkeypatch.setattr(ingestion, "submit_processing", lambda document_id: None)


@pytest.fixture
def promote_user():
    """Grant or remove the administrator role directly in the database.

    Tests use this to create an admin without going through the CLI, which
    keeps them fast while still exercising the *server-side* role check.
    """
    from app.database import SessionLocal, User
    from app.services.auth import ROLE_ADMIN, ROLE_USER

    def _promote(email: str, admin: bool = True) -> None:
        db = SessionLocal()
        try:
            user = db.query(User).filter(User.email == email.strip().lower()).first()
            assert user is not None, f"no account for {email}"
            user.role = ROLE_ADMIN if admin else ROLE_USER
            db.commit()
        finally:
            db.close()

    return _promote


@pytest.fixture
def admin_client(monkeypatch, promote_user):
    """A signed-in TestClient whose account has the administrator role."""
    from fastapi.testclient import TestClient

    import app.main as main

    _quiet_background(monkeypatch)

    email = f"admin-{uuid.uuid4().hex}@example.com"
    with TestClient(main.app) as test_client:
        response = test_client.post(
            "/api/auth/register",
            json={"full_name": "Test Admin", "email": email, "password": "password123"},
        )
        assert response.status_code == 201, response.text
        promote_user(email)
        test_client.admin_email = email  # handy for tests
        yield test_client


@pytest.fixture
def make_user(monkeypatch):
    """Factory that registers an extra account with its own signed-in client.

    Returns a dict with ``email``, ``password``, ``client`` and the created
    ``user`` payload, so tests can drive that account independently.
    """
    from contextlib import ExitStack

    from fastapi.testclient import TestClient

    import app.main as main

    _quiet_background(monkeypatch)

    with ExitStack() as stack:
        def _make(full_name: str = "Second Student", password: str = "password123") -> dict:
            email = f"user-{uuid.uuid4().hex}@example.com"
            test_client = stack.enter_context(TestClient(main.app))
            response = test_client.post(
                "/api/auth/register",
                json={"full_name": full_name, "email": email, "password": password},
            )
            assert response.status_code == 201, response.text
            return {
                "email": email,
                "password": password,
                "client": test_client,
                "user": response.json()["user"],
            }

        yield _make
