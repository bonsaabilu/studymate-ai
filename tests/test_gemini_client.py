"""Tests for the rate-limit-aware Gemini client.

No real network calls are made: the inner google-genai client is replaced with
a fake that returns (or raises) whatever the test asks for.
"""

from __future__ import annotations

import types
import uuid

import pytest

from app.config import Settings
from app.services.gemini import GeminiClient, GeminiError, GeminiNotConfigured


class FakeAPIError(Exception):
    """Mimics a google-genai error that carries an HTTP status code."""

    def __init__(self, code: int, retry_after: float | None = None):
        super().__init__(f"fake api error {code}")
        headers = {}
        if retry_after is not None:
            headers["retry-after"] = str(retry_after)
        self.code = code
        self.response = types.SimpleNamespace(status_code=code, headers=headers)


class FakeModels:
    """Returns queued behaviours; a single item is repeated forever."""

    def __init__(self, behaviours):
        self._behaviours = list(behaviours)
        self.calls = 0

    def generate_content(self, model, contents, config):
        index = self.calls
        self.calls += 1
        item = self._behaviours[index] if index < len(self._behaviours) else self._behaviours[-1]
        if isinstance(item, Exception):
            raise item
        return types.SimpleNamespace(text=item)


def build_client(behaviours, **overrides):
    """Create a GeminiClient whose inner client is a fake."""
    settings = Settings(
        gemini_api_key="test-key",
        gemini_max_retries=3,
        gemini_base_backoff=0.001,
        gemini_max_backoff=0.01,
        gemini_cache_enabled=False,
        **overrides,
    )
    client = GeminiClient(settings)
    models = FakeModels(behaviours)
    client._client = types.SimpleNamespace(models=models)
    return client, models


def test_not_configured_raises_friendly_error():
    client = GeminiClient(Settings(gemini_api_key=""))
    with pytest.raises(GeminiNotConfigured):
        client.generate("hello")


def test_retries_on_429_then_succeeds():
    client, models = build_client([FakeAPIError(429), "final answer"])
    result = client.generate("unique-429-" + uuid.uuid4().hex)
    assert result.text == "final answer"
    assert models.calls == 2


def test_gives_up_after_max_retries_on_server_errors():
    client, models = build_client([FakeAPIError(503)])
    with pytest.raises(GeminiError):
        client.generate("unique-503-" + uuid.uuid4().hex)
    # 1 initial try + 3 retries
    assert models.calls == client.settings.gemini_max_retries + 1


def test_non_retryable_error_fails_immediately():
    client, models = build_client([FakeAPIError(400)])
    with pytest.raises(GeminiError):
        client.generate("unique-400-" + uuid.uuid4().hex)
    assert models.calls == 1


def test_retryable_detection():
    client = GeminiClient(Settings(gemini_api_key="test-key"))
    assert client._is_retryable(FakeAPIError(429))
    assert client._is_retryable(FakeAPIError(500))
    assert client._is_retryable(FakeAPIError(503))
    assert not client._is_retryable(FakeAPIError(400))
    assert not client._is_retryable(FakeAPIError(404))


def test_wait_seconds_respects_retry_after_header():
    client = GeminiClient(
        Settings(gemini_api_key="test-key", gemini_base_backoff=1.0, gemini_max_backoff=60.0)
    )
    assert client._wait_seconds(FakeAPIError(429, retry_after=7), attempt=0) == 7.0


def test_wait_seconds_uses_exponential_backoff_with_jitter():
    client = GeminiClient(
        Settings(gemini_api_key="test-key", gemini_base_backoff=1.0, gemini_max_backoff=60.0)
    )
    first_attempt = [client._wait_seconds(FakeAPIError(503), 0) for _ in range(20)]
    # base 1s plus up to 50% jitter
    assert all(1.0 <= wait <= 1.5 for wait in first_attempt)
    # jitter means the values are not all identical
    assert len(set(round(wait, 6) for wait in first_attempt)) > 1


def test_results_are_cached_to_avoid_repeat_calls():
    settings = Settings(
        gemini_api_key="test-key",
        gemini_cache_enabled=True,
        gemini_base_backoff=0.001,
    )
    client = GeminiClient(settings)
    models = FakeModels(["cached answer"])
    client._client = types.SimpleNamespace(models=models)

    unique_prompt = "cache-test-" + uuid.uuid4().hex
    first = client.generate(unique_prompt)
    second = client.generate(unique_prompt)

    assert first.text == second.text == "cached answer"
    assert first.cached is False
    assert second.cached is True
    assert models.calls == 1
