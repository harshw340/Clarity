"""Adapter for any server that speaks the OpenAI-style ``/chat/completions`` protocol.

That covers most hosted providers, gateways and local runtimes: point LLM_BASE_URL at
the server and set LLM_MODEL (and LLM_API_KEY when the server needs one).
"""
from __future__ import annotations

import json
from typing import AsyncIterator

import httpx

from .base import LLMError, LLMProvider, describe_http_error, translate_transport_error, with_retry

DEFAULT_BASE_URL = "https://api.openai.com/v1"


class OpenAICompatibleProvider(LLMProvider):
    name = "openai_compatible"

    def __init__(self, *, api_key: str, base_url: str, model: str, max_tokens: int, temperature: float, timeout: float):
        self.api_key = api_key
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.timeout = timeout

    # -- helpers ---------------------------------------------------------
    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _payload(self, messages, system, max_tokens, temperature, stream: bool) -> dict:
        msgs = ([{"role": "system", "content": system}] if system else []) + list(messages)
        return {
            "model": self.model,
            "messages": msgs,
            "max_tokens": max_tokens or self.max_tokens,
            "temperature": self.temperature if temperature is None else temperature,
            "stream": stream,
        }

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=httpx.Timeout(self.timeout, connect=10.0))

    # -- API ---------------------------------------------------------------
    async def complete(self, messages, *, system="", max_tokens=None, temperature=None) -> str:
        async def call() -> str:
            async with self._client() as client:
                resp = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json=self._payload(messages, system, max_tokens, temperature, False),
                )
            if resp.status_code != 200:
                raise describe_http_error(resp.status_code, resp.text)
            try:
                data = resp.json()
                return (data["choices"][0]["message"].get("content") or "").strip()
            except (ValueError, KeyError, IndexError, TypeError):
                raise LLMError("The AI service returned an unexpected response.", code="bad_response")

        return await with_retry(call)

    async def stream(self, messages, *, system="", max_tokens=None, temperature=None) -> AsyncIterator[str]:
        try:
            async with self._client() as client:
                async with client.stream(
                    "POST",
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json=self._payload(messages, system, max_tokens, temperature, True),
                ) as resp:
                    if resp.status_code != 200:
                        body = (await resp.aread()).decode("utf-8", "replace")
                        raise describe_http_error(resp.status_code, body)
                    async for line in resp.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        raw = line[5:].strip()
                        if raw == "[DONE]":
                            break
                        try:
                            chunk = json.loads(raw)
                            choices = chunk.get("choices") or []
                            if not choices:
                                continue
                            piece = (choices[0].get("delta") or {}).get("content")
                        except (ValueError, AttributeError):
                            continue
                        if piece:
                            yield piece
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise translate_transport_error(exc)
