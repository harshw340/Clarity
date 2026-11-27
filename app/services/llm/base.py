"""Provider-independent LLM interface.

The rest of the application only depends on ``LLMProvider``. To add a new model
provider, implement ``complete`` and ``stream`` and register it in ``factory.py``.
"""
from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from typing import AsyncIterator

import httpx


class LLMError(Exception):
    """An AI-service failure with a message that is safe to show to the user."""

    def __init__(self, user_message: str, *, code: str = "llm_error", retryable: bool = False):
        super().__init__(user_message)
        self.user_message = user_message
        self.code = code
        self.retryable = retryable


def describe_http_error(status: int, body: str = "") -> LLMError:
    if status in (401, 403):
        return LLMError(
            "The AI service rejected the credentials. Check LLM_API_KEY on the server.",
            code="auth_failed",
        )
    if status == 404:
        return LLMError(
            "The AI service could not find the configured model or endpoint. "
            "Check LLM_MODEL and LLM_BASE_URL.",
            code="not_found",
        )
    if status == 429:
        return LLMError(
            "The AI service is rate-limiting requests. Please wait a moment and try again.",
            code="rate_limited",
            retryable=True,
        )
    if status >= 500:
        return LLMError(
            "The AI service is temporarily unavailable. Please try again shortly.",
            code="upstream_error",
            retryable=True,
        )
    return LLMError(f"The AI service returned an error (HTTP {status}).", code="bad_request")


class LLMProvider(ABC):
    name: str = "base"
    is_demo: bool = False

    @abstractmethod
    async def complete(
        self,
        messages: list[dict],
        *,
        system: str = "",
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> str:
        ...

    @abstractmethod
    def stream(
        self,
        messages: list[dict],
        *,
        system: str = "",
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> AsyncIterator[str]:
        ...


async def with_retry(factory, attempts: int = 2):
    """Retry a coroutine factory once for transient failures."""
    last: Exception | None = None
    for i in range(attempts):
        try:
            return await factory()
        except LLMError as exc:
            last = exc
            if not exc.retryable or i == attempts - 1:
                raise
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last = exc
            if i == attempts - 1:
                raise translate_transport_error(exc)
        await asyncio.sleep(0.8 * (i + 1))
    raise last  # pragma: no cover


def translate_transport_error(exc: Exception) -> LLMError:
    if isinstance(exc, httpx.TimeoutException):
        return LLMError("The AI service took too long to respond. Please try again.", code="timeout", retryable=True)
    return LLMError(
        "Could not reach the AI service. Check your network connection and LLM_BASE_URL.",
        code="unreachable",
        retryable=True,
    )
