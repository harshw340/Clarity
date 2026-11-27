"""Web-search providers behind one interface."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

import httpx

from ...config import Settings


class SearchError(Exception):
    pass


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str = ""
    published: str | None = None
    provider_score: float = 0.5
    content: str | None = None
    extra: dict = field(default_factory=dict)


class SearchProvider(ABC):
    name = "base"

    @abstractmethod
    async def search(self, query: str, max_results: int = 6) -> list[SearchResult]:
        ...


def _client(timeout: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=8.0), follow_redirects=False)


def _raise_for(resp: httpx.Response, name: str) -> None:
    if resp.status_code in (401, 403):
        raise SearchError(f"The {name} search service rejected the credentials (check SEARCH_API_KEY).")
    if resp.status_code == 429:
        raise SearchError(f"The {name} search service is rate-limiting requests.")
    if resp.status_code >= 400:
        raise SearchError(f"The {name} search service returned HTTP {resp.status_code}.")


class TavilySearch(SearchProvider):
    name = "tavily"

    def __init__(self, api_key: str, base_url: str = "", timeout: float = 12.0):
        self.api_key = api_key
        self.base_url = (base_url or "https://api.tavily.com").rstrip("/")
        self.timeout = timeout

    async def search(self, query, max_results=6):
        try:
            async with _client(self.timeout) as c:
                resp = await c.post(
                    f"{self.base_url}/search",
                    headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                    json={"query": query, "max_results": max_results, "search_depth": "basic"},
                )
        except httpx.HTTPError as exc:
            raise SearchError(f"Could not reach the search service ({type(exc).__name__}).")
        _raise_for(resp, "web")
        try:
            items = resp.json().get("results") or []
        except ValueError:
            raise SearchError("The search service returned an unreadable response.")
        out = []
        for it in items:
            if not it.get("url"):
                continue
            out.append(SearchResult(
                title=(it.get("title") or it["url"])[:200],
                url=it["url"],
                snippet=(it.get("content") or "")[:1200],
                published=it.get("published_date"),
                provider_score=float(it.get("score") or 0.5),
            ))
        return out


class BraveSearch(SearchProvider):
    name = "brave"

    def __init__(self, api_key: str, base_url: str = "", timeout: float = 12.0):
        self.api_key = api_key
        self.base_url = (base_url or "https://api.search.brave.com/res/v1").rstrip("/")
        self.timeout = timeout

    async def search(self, query, max_results=6):
        try:
            async with _client(self.timeout) as c:
                resp = await c.get(
                    f"{self.base_url}/web/search",
                    headers={"X-Subscription-Token": self.api_key, "Accept": "application/json"},
                    params={"q": query, "count": max_results},
                )
        except httpx.HTTPError as exc:
            raise SearchError(f"Could not reach the search service ({type(exc).__name__}).")
        _raise_for(resp, "web")
        try:
            items = (resp.json().get("web") or {}).get("results") or []
        except ValueError:
            raise SearchError("The search service returned an unreadable response.")
        return [
            SearchResult(
                title=(it.get("title") or it.get("url", ""))[:200],
                url=it["url"],
                snippet=(it.get("description") or "")[:1200],
                published=it.get("page_age") or it.get("age"),
            )
            for it in items if it.get("url")
        ]


class SearXNGSearch(SearchProvider):
    name = "searxng"

    def __init__(self, base_url: str, timeout: float = 12.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def search(self, query, max_results=6):
        try:
            async with _client(self.timeout) as c:
                resp = await c.get(f"{self.base_url}/search", params={"q": query, "format": "json"})
        except httpx.HTTPError as exc:
            raise SearchError(f"Could not reach the search service ({type(exc).__name__}).")
        _raise_for(resp, "web")
        try:
            items = resp.json().get("results") or []
        except ValueError:
            raise SearchError("The search service returned an unreadable response.")
        return [
            SearchResult(
                title=(it.get("title") or it.get("url", ""))[:200],
                url=it["url"],
                snippet=(it.get("content") or "")[:1200],
                published=it.get("publishedDate"),
                provider_score=float(it.get("score") or 0.5) if isinstance(it.get("score"), (int, float)) else 0.5,
            )
            for it in items[:max_results] if it.get("url")
        ]


def build_search_provider(settings: Settings) -> SearchProvider | None:
    kind = settings.resolved_search_provider
    if kind == "tavily":
        return TavilySearch(settings.search_api_key, settings.search_base_url, settings.research_timeout)
    if kind == "brave":
        return BraveSearch(settings.search_api_key, settings.search_base_url, settings.research_timeout)
    if kind == "searxng":
        return SearXNGSearch(settings.search_base_url, settings.research_timeout)
    return None
