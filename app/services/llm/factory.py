from __future__ import annotations

from ...config import Settings
from .anthropic_style import MessagesAPIProvider
from .base import LLMError, LLMProvider
from .demo import DemoProvider
from .openai_compat import OpenAICompatibleProvider

__all__ = ["build_provider", "LLMProvider", "LLMError"]


def build_provider(settings: Settings) -> LLMProvider:
    kind = settings.resolved_llm_provider
    common = dict(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        max_tokens=settings.llm_max_tokens,
        temperature=settings.llm_temperature,
        timeout=settings.llm_timeout,
    )
    if kind == "anthropic":
        return MessagesAPIProvider(**common)
    if kind == "openai_compatible":
        return OpenAICompatibleProvider(**common)
    return DemoProvider()
