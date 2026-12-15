"""Resilient Gemini client.

Gemini is used **only** for text generation (answers and study tools) — never
for embeddings. This wrapper adds everything we need to stay inside the free
tier limits:

- a semaphore that caps how many requests run at once,
- exponential backoff **with jitter** for HTTP 429 and temporary 5xx errors,
- respect for the ``Retry-After`` response header,
- a SQLite cache so identical prompts are never sent twice,
- friendly, typed errors for the API layer.

Because embeddings are local, uploading and indexing documents keeps working
even when Gemini is rate limited or offline.
"""

from __future__ import annotations

import hashlib
import logging
import random
import threading
import time
from dataclasses import dataclass
from typing import Optional

from app.config import Settings, get_settings
from app.database import LLMCache, SessionLocal

logger = logging.getLogger(__name__)

# HTTP status codes worth retrying.
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class GeminiError(Exception):
    """Raised when Gemini cannot produce a response."""


class GeminiNotConfigured(GeminiError):
    """Raised when no API key is set."""


@dataclass
class GenerationResult:
    """The text returned by Gemini plus some metadata."""

    text: str
    model: str
    cached: bool = False


class GeminiClient:
    """A small, safe wrapper around ``google-genai``."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._client = None
        self._client_lock = threading.Lock()
        # Caps the number of simultaneous Gemini requests.
        self._semaphore = threading.Semaphore(settings.gemini_max_concurrency)

    # ------------------------------------------------------------------ #
    # Setup
    # ------------------------------------------------------------------ #
    @property
    def configured(self) -> bool:
        return bool(self.settings.gemini_api_key)

    def _client_instance(self):
        """Create the underlying google-genai client on first use."""
        if self._client is None:
            with self._client_lock:
                if self._client is None:
                    from google import genai

                    self._client = genai.Client(api_key=self.settings.gemini_api_key)
        return self._client

    # ------------------------------------------------------------------ #
    # Cache
    # ------------------------------------------------------------------ #
    def _cache_key(
        self,
        prompt: str,
        system_instruction: str,
        temperature: float,
        json_mode: bool,
        max_output_tokens: int,
    ) -> str:
        raw = (
            f"{self.settings.gemini_model}|{system_instruction}|{temperature}|"
            f"{json_mode}|{max_output_tokens}|{prompt}"
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _cache_get(self, key: str) -> Optional[str]:
        if not self.settings.gemini_cache_enabled:
            return None
        db = SessionLocal()
        try:
            row = db.get(LLMCache, key)
            return row.response if row else None
        finally:
            db.close()

    def _cache_set(self, key: str, response: str) -> None:
        if not self.settings.gemini_cache_enabled:
            return
        db = SessionLocal()
        try:
            if db.get(LLMCache, key) is None:
                db.add(LLMCache(key=key, model=self.settings.gemini_model, response=response))
                db.commit()
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # Retry helpers
    # ------------------------------------------------------------------ #
    @staticmethod
    def _status_code(exc: Exception) -> Optional[int]:
        """Best-effort extraction of an HTTP status code from an exception."""
        code = getattr(exc, "code", None)
        if isinstance(code, int):
            return code
        response = getattr(exc, "response", None)
        status = getattr(response, "status_code", None)
        if isinstance(status, int):
            return status
        return None

    @staticmethod
    def _retry_after(exc: Exception) -> Optional[float]:
        """Read the ``Retry-After`` header if the server sent one."""
        response = getattr(exc, "response", None)
        headers = getattr(response, "headers", None)
        if not headers:
            return None
        try:
            value = headers.get("retry-after") or headers.get("Retry-After")
        except Exception:
            return None
        if not value:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def _is_retryable(self, exc: Exception) -> bool:
        """Decide whether it is worth trying again."""
        code = self._status_code(exc)
        if code in _RETRYABLE_STATUS:
            return True
        # Network hiccups (timeouts / connection resets) are also retryable.
        name = type(exc).__name__.lower()
        return any(token in name for token in ("timeout", "connect", "temporary", "servererror"))

    def _wait_seconds(self, exc: Exception, attempt: int) -> float:
        """Compute how long to sleep before the next attempt."""
        retry_after = self._retry_after(exc)
        if retry_after is not None and retry_after > 0:
            return min(retry_after, self.settings.gemini_max_backoff)

        # Exponential backoff: 1s, 2s, 4s, ... capped, plus random jitter so
        # many clients do not retry at exactly the same moment.
        base = self.settings.gemini_base_backoff * (2 ** attempt)
        base = min(base, self.settings.gemini_max_backoff)
        jitter = random.uniform(0, base * 0.5)
        return base + jitter

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def generate(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        temperature: Optional[float] = None,
        max_output_tokens: Optional[int] = None,
        json_mode: bool = False,
        use_cache: bool = True,
    ) -> GenerationResult:
        """Generate text with Gemini, retrying on rate limits and server errors."""
        if not self.configured:
            raise GeminiNotConfigured(
                "Gemini API key is not configured. Add GEMINI_API_KEY to your .env file."
            )

        system_instruction = system_instruction or ""
        temperature = self.settings.gemini_temperature if temperature is None else temperature
        max_output_tokens = max_output_tokens or self.settings.gemini_max_output_tokens

        cache_key = self._cache_key(prompt, system_instruction, temperature, json_mode, max_output_tokens)
        if use_cache:
            cached = self._cache_get(cache_key)
            if cached is not None:
                return GenerationResult(text=cached, model=self.settings.gemini_model, cached=True)

        text = self._generate_with_retry(
            prompt=prompt,
            system_instruction=system_instruction,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            json_mode=json_mode,
        )

        if use_cache:
            self._cache_set(cache_key, text)

        return GenerationResult(text=text, model=self.settings.gemini_model, cached=False)

    def _generate_with_retry(
        self,
        prompt: str,
        system_instruction: str,
        temperature: float,
        max_output_tokens: int,
        json_mode: bool,
    ) -> str:
        from google.genai import types

        config = types.GenerateContentConfig(
            system_instruction=system_instruction or None,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            response_mime_type="application/json" if json_mode else None,
        )

        last_error: Optional[Exception] = None
        for attempt in range(self.settings.gemini_max_retries + 1):
            try:
                # The semaphore enforces the maximum request concurrency.
                with self._semaphore:
                    response = self._client_instance().models.generate_content(
                        model=self.settings.gemini_model,
                        contents=prompt,
                        config=config,
                    )
                text = getattr(response, "text", None)
                if not text:
                    raise GeminiError(
                        "Gemini returned an empty response (it may have been blocked by safety filters)."
                    )
                return text
            except GeminiError:
                raise
            except Exception as exc:  # noqa: BLE001 - inspect and decide
                last_error = exc
                if not self._is_retryable(exc) or attempt >= self.settings.gemini_max_retries:
                    raise GeminiError(f"Gemini request failed: {exc}") from exc

                wait = self._wait_seconds(exc, attempt)
                logger.warning(
                    "Gemini attempt %d/%d failed (%s). Retrying in %.1fs.",
                    attempt + 1,
                    self.settings.gemini_max_retries,
                    self._status_code(exc) or type(exc).__name__,
                    wait,
                )
                time.sleep(wait)

        raise GeminiError(f"Gemini request failed after retries: {last_error}")


_client: Optional[GeminiClient] = None
_client_lock = threading.Lock()


def get_gemini_client() -> GeminiClient:
    """Return the shared GeminiClient instance."""
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:
                _client = GeminiClient(get_settings())
    return _client
