"""Adapter for the ``/v1/messages`` style protocol (system prompt as a top-level field)."""
from __future__ import annotations

import json
from typing import AsyncIterator

import httpx

from .base import LLMError, LLMProvider, describe_http_error, translate_transport_error, with_retry

DEFAULT_BASE_URL = "https://api.anthropic.com"
API_VERSION = "2023-06-01"


class MessagesAPIProvider(LLMProvider):
    name = "anthropic"

    def __init__(self, *, api_key: str, base_url: str, model: str, max_tokens: int, temperature: float, timeout: float):
        self.api_key = api_key
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.timeout = timeout

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "x-api-key": self.api_key,
            "anthropic-version": API_VERSION,
        }

    def _payload(self, messages, system, max_tokens, temperature, stream: bool) -> dict:
        payload = {
            "model": self.model,
            "messages": list(messages),
            "max_tokens": max_tokens or self.max_tokens,
            "temperature": self.temperature if temperature is None else temperature,
            "stream": stream,
        }
        if system:
            payload["system"] = system
        return payload

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=httpx.Timeout(self.timeout, connect=10.0))

    async def complete(self, messages, *, system="", max_tokens=None, temperature=None) -> str:
        async def call() -> str:
            async with self._client() as client:
                resp = await client.post(
                    f"{self.base_url}/v1/messages",
                    headers=self._headers(),
                    json=self._payload(messages, system, max_tokens, temperature, False),
                )
            if resp.status_code != 200:
                raise describe_http_error(resp.status_code, resp.text)
            try:
                blocks = resp.json().get("content") or []
                return "".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()
            except (ValueError, AttributeError):
                raise LLMError("The AI service returned an unexpected response.", code="bad_response")

        return await with_retry(call)

    async def stream(self, messages, *, system="", max_tokens=None, temperature=None) -> AsyncIterator[str]:
        try:
            async with self._client() as client:
                async with client.stream(
                    "POST",
                    f"{self.base_url}/v1/messages",
                    headers=self._headers(),
                    json=self._payload(messages, system, max_tokens, temperature, True),
                ) as resp:
                    if resp.status_code != 200:
                        body = (await resp.aread()).decode("utf-8", "replace")
                        raise describe_http_error(resp.status_code, body)
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        try:
                            event = json.loads(line[5:].strip())
                        except ValueError:
                            continue
                        etype = event.get("type")
                        if etype == "content_block_delta":
                            piece = (event.get("delta") or {}).get("text")
                            if piece:
                                yield piece
                        elif etype == "error":
                            raise LLMError("The AI service reported an error while responding.", code="upstream_error")
                        elif etype == "message_stop":
                            break
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise translate_transport_error(exc)
