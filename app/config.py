"""Application configuration.

Every setting below can be overridden with an environment variable or an entry
inside a ``.env`` file placed in the project root. For example::

    GEMINI_API_KEY=abc123
    CHUNK_SIZE=1000

The defaults are chosen so the application runs on a normal laptop CPU.
"""

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict

# Project root = the folder that contains the ``app/`` package.
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"


class Settings(BaseSettings):
    """Typed application settings."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- General ---
    app_name: str = "StudyMate AI"
    debug: bool = False

    # --- Gemini (used ONLY for answer generation and study tools) ---
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_max_concurrency: int = 3      # how many Gemini calls may run at once
    gemini_max_retries: int = 5          # retries for 429 / temporary 5xx errors
    gemini_base_backoff: float = 1.0     # seconds, doubles every attempt
    gemini_max_backoff: float = 60.0     # upper bound for a single sleep
    gemini_request_timeout: float = 120.0
    gemini_cache_enabled: bool = True    # cache identical prompts to avoid repeat calls
    gemini_temperature: float = 0.3
    gemini_max_output_tokens: int = 2048

    # --- AI Agent Mode (decision loop + tool calling) ---
    agent_enabled: bool = True
    agent_max_steps: int = 6             # how many think->act->observe cycles to allow
    agent_temperature: float = 0.2       # planning should be fairly deterministic

    # --- Embeddings (ALWAYS local, on CPU) ---
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_batch_size: int = 32
    embedding_device: str = "cpu"

    # --- Chunking and retrieval ---
    chunk_size: int = 900     # characters per chunk
    chunk_overlap: int = 150  # characters shared between neighbouring chunks
    top_k: int = 5            # how many chunks to retrieve per question
    chroma_collection: str = "studymate_chunks"

    # --- Authentication ---
    auth_session_days: int = 14        # lifetime of a "remember me" session
    auth_session_hours: int = 12       # lifetime when "remember me" is off
    auth_cookie_name: str = "studymate_session"
    auth_cookie_secure: bool = False   # set True when the app is served over HTTPS
    auth_min_password_length: int = 8

    # --- Admin dashboard ---
    # Optional convenience: on start-up, the account with this email is granted
    # (or re-granted) the administrator role. Leave it empty and promote an
    # account once with ``python -m app.promote_admin <email>`` instead.
    admin_email: str = ""

    # --- File storage ---
    upload_dir: Path = DATA_DIR / "uploads"
    chroma_dir: Path = DATA_DIR / "chroma"
    avatar_dir: Path = DATA_DIR / "avatars"     # profile pictures (one small image per user)
    sqlite_path: Path = DATA_DIR / "studymate.db"
    max_upload_mb: int = 25
    max_avatar_mb: int = 2                       # profile pictures are deliberately small

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def max_avatar_bytes(self) -> int:
        return self.max_avatar_mb * 1024 * 1024

    @property
    def allowed_extensions(self) -> List[str]:
        return [".pdf", ".txt", ".docx"]

    def ensure_dirs(self) -> None:
        """Create the runtime folders if they do not exist yet."""
        for path in (DATA_DIR, self.upload_dir, self.chroma_dir, self.avatar_dir):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    """Return a cached, ready-to-use Settings object."""
    settings = Settings()
    settings.ensure_dirs()
    return settings
