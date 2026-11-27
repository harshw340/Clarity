"""Application settings, read from environment variables (and an optional .env file).

API credentials are only ever read here, on the server. Nothing in this module is
sent to the browser except coarse booleans exposed by ``/api/config``.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


def _bool(value: str | None, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(value: str | None, default: int) -> int:
    try:
        return int(value) if value not in (None, "") else default
    except ValueError:
        return default


def _float(value: str | None, default: float) -> float:
    try:
        return float(value) if value not in (None, "") else default
    except ValueError:
        return default


@dataclass
class Settings:
    # --- AI service -------------------------------------------------------
    llm_provider: str = "auto"  # auto | chat_completions | messages | demo  (aliases: openai_compatible, anthropic)
    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_model: str = ""
    llm_max_tokens: int = 2048
    llm_temperature: float = 0.4
    llm_timeout: float = 90.0

    # --- Web research -----------------------------------------------------
    search_provider: str = "auto"  # auto | tavily | brave | searxng | none
    search_api_key: str = ""
    search_base_url: str = ""  # SearXNG instance URL
    research_max_sources: int = 6
    research_fetch_pages: int = 4
    research_timeout: float = 12.0
    # Development/test only: allows fetching pages on private networks.
    research_allow_private_networks: bool = False

    # --- Storage / server -------------------------------------------------
    database_path: str = str(ROOT / "data" / "clarity.db")
    host: str = "127.0.0.1"
    port: int = 8000
    rate_limit_per_minute: int = 60
    max_message_chars: int = 12000
    max_attachment_bytes: int = 2 * 1024 * 1024
    max_attachment_chars: int = 40000

    # --- Learning ---------------------------------------------------------
    similarity_threshold: float = 0.30

    extra: dict = field(default_factory=dict)

    # ------------------------------------------------------------------
    @classmethod
    def from_env(cls, load_env_file: bool = True) -> "Settings":
        if load_env_file:
            load_dotenv(ROOT / ".env", override=False)
        e = os.environ.get
        return cls(
            llm_provider=(e("LLM_PROVIDER") or "auto").strip().lower(),
            llm_api_key=(e("LLM_API_KEY") or "").strip(),
            llm_base_url=(e("LLM_BASE_URL") or "").strip().rstrip("/"),
            llm_model=(e("LLM_MODEL") or "").strip(),
            llm_max_tokens=_int(e("LLM_MAX_TOKENS"), 2048),
            llm_temperature=_float(e("LLM_TEMPERATURE"), 0.4),
            llm_timeout=_float(e("LLM_TIMEOUT"), 90.0),
            search_provider=(e("SEARCH_PROVIDER") or "auto").strip().lower(),
            search_api_key=(e("SEARCH_API_KEY") or "").strip(),
            search_base_url=(e("SEARCH_BASE_URL") or "").strip().rstrip("/"),
            research_max_sources=_int(e("RESEARCH_MAX_SOURCES"), 6),
            research_fetch_pages=_int(e("RESEARCH_FETCH_PAGES"), 4),
            research_timeout=_float(e("RESEARCH_TIMEOUT"), 12.0),
            research_allow_private_networks=_bool(e("RESEARCH_ALLOW_PRIVATE_NETWORKS")),
            database_path=e("DATABASE_PATH") or str(ROOT / "data" / "clarity.db"),
            host=e("HOST") or "127.0.0.1",
            port=_int(e("PORT"), 8000),
            rate_limit_per_minute=_int(e("RATE_LIMIT_PER_MINUTE"), 60),
        )

    # ------------------------------------------------------------------
    @property
    def resolved_llm_provider(self) -> str:
        """Which provider will actually be used (never raises)."""
        p = {"chat_completions": "openai_compatible", "openai": "openai_compatible", "messages": "anthropic"}.get(
            self.llm_provider, self.llm_provider
        )
        if p == "demo":
            return "demo"
        if p in {"openai_compatible", "anthropic"}:
            return p if self._llm_configured(p) else "demo"
        # auto: configured when a key + model exist (or a keyless local server URL)
        if self.llm_model and (self.llm_api_key or self.llm_base_url):
            return "openai_compatible"
        return "demo"

    def _llm_configured(self, provider: str) -> bool:
        if provider == "anthropic":
            return bool(self.llm_api_key and self.llm_model)
        # OpenAI-compatible: local servers (e.g. Ollama) may not need a key.
        return bool(self.llm_model and (self.llm_api_key or self.llm_base_url))

    @property
    def llm_is_demo(self) -> bool:
        return self.resolved_llm_provider == "demo"

    @property
    def resolved_search_provider(self) -> str:
        p = self.search_provider
        if p == "none":
            return "none"
        if p == "searxng":
            return "searxng" if self.search_base_url else "none"
        if p in {"tavily", "brave"}:
            return p if self.search_api_key else "none"
        # auto
        if self.search_base_url and not self.search_api_key:
            return "searxng"
        if self.search_api_key:
            return "tavily"
        return "none"

    @property
    def research_configured(self) -> bool:
        return self.resolved_search_provider != "none"
