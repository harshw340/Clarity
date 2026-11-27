"""Shared FastAPI dependencies and helpers."""
from __future__ import annotations

import json
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import AsyncIterator

from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse

from .config import Settings
from .db import Database
from .services.chat_service import ChatService
from .services.llm.base import LLMProvider
from .services.research.search import SearchProvider


@dataclass
class Container:
    settings: Settings
    db: Database
    llm: LLMProvider
    search: SearchProvider | None
    chat: ChatService


def container(request: Request) -> Container:
    return request.app.state.c


class RateLimiter:
    """Small in-memory sliding-window limiter for endpoints that call the AI service."""

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self.hits: dict[str, deque] = defaultdict(deque)

    def check(self, key: str) -> None:
        if self.per_minute <= 0:
            return
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= self.per_minute:
            raise HTTPException(429, "You're sending requests too quickly. Please wait a moment.")
        q.append(now)


def rate_limit(request: Request) -> None:
    limiter: RateLimiter = request.app.state.limiter
    limiter.check(request.client.host if request.client else "local")


def sse_response(events: AsyncIterator[dict]) -> StreamingResponse:
    async def gen():
        try:
            async for ev in events:
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
        finally:
            await events.aclose()

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )
