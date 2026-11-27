"""Safe page fetching and text extraction.

URLs come from a search service and are therefore untrusted. Before any request we check
that the scheme is http(s) and that the host does not resolve to a private, loopback,
link-local or otherwise internal address (SSRF protection). Redirects are followed
manually so that every hop is validated again. Response size and time are capped.
"""
from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import httpx

MAX_BYTES = 1_500_000
MAX_REDIRECTS = 3
USER_AGENT = "ClarityResearchBot/1.0 (+local assistant; respectful fetch)"


class FetchBlocked(Exception):
    pass


def _is_public_ip(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return not (
        addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_multicast
        or addr.is_reserved or addr.is_unspecified
    )


async def assert_public_url(url: str, allow_private: bool = False) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise FetchBlocked("unsupported URL")
    if allow_private:
        return
    host = parsed.hostname
    try:
        ipaddress.ip_address(host)
        infos = [host]
    except ValueError:
        loop = asyncio.get_running_loop()
        try:
            res = await loop.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
        except socket.gaierror:
            raise FetchBlocked("host did not resolve")
        infos = [r[4][0] for r in res]
    if not infos or not all(_is_public_ip(ip) for ip in infos):
        raise FetchBlocked("URL points to a non-public address")


class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "nav", "header", "footer", "aside", "form", "svg", "iframe", "template"}
    BLOCK = {"p", "li", "h1", "h2", "h3", "h4", "tr", "pre", "blockquote", "td", "th", "div", "br", "section", "article"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self.published: str | None = None
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self._in_title = True
        if tag == "meta":
            key = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
            if key in {"article:published_time", "datepublished", "date", "pubdate", "og:article:published_time"} and a.get("content"):
                self.published = self.published or a["content"]
        if tag == "time" and a.get("datetime") and not self.published:
            self.published = a["datetime"]
        if tag in self.SKIP:
            self._skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def extract_text(html: str) -> tuple[str, str, str | None]:
    parser = _TextExtractor()
    try:
        parser.feed(html)
    except Exception:
        pass
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    lines = [ln.strip() for ln in text.split("\n") if len(ln.strip()) > 25 or ln.strip().endswith((".", ":"))]
    return "\n".join(lines), parser.title.strip(), parser.published


async def fetch_page(url: str, *, timeout: float, allow_private: bool = False, max_chars: int = 6000) -> dict | None:
    """Return ``{'text', 'title', 'published'}`` or ``None`` if the page cannot be used."""
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=6.0), follow_redirects=False, headers={"User-Agent": USER_AGENT}
        ) as client:
            current = url
            for _ in range(MAX_REDIRECTS + 1):
                await assert_public_url(current, allow_private)
                async with client.stream("GET", current) as resp:
                    if resp.status_code in (301, 302, 303, 307, 308) and resp.headers.get("location"):
                        current = urljoin(current, resp.headers["location"])
                        continue
                    if resp.status_code != 200:
                        return None
                    ctype = resp.headers.get("content-type", "").lower()
                    if not any(t in ctype for t in ("text/html", "text/plain", "application/xhtml")):
                        return None
                    chunks, size = [], 0
                    async for chunk in resp.aiter_bytes():
                        size += len(chunk)
                        chunks.append(chunk)
                        if size > MAX_BYTES:
                            break
                    raw = b"".join(chunks).decode(resp.encoding or "utf-8", "replace")
                    if "text/plain" in ctype:
                        return {"text": raw[:max_chars], "title": "", "published": None}
                    text, title, published = extract_text(raw)
                    if len(text) < 80:
                        return None
                    return {"text": text[:max_chars], "title": title, "published": published}
            return None
    except (FetchBlocked, httpx.HTTPError, UnicodeError, asyncio.TimeoutError):
        return None
