"""Source reliability and recency scoring.

These are transparent heuristics, not a ground-truth judgement: they only decide which
sources are read first and how they are labelled. Unknown domains get a neutral score.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urlparse

HIGH_SUFFIXES = (".gov", ".edu", ".mil", ".int")
HIGH_SECOND_LEVEL = re.compile(r"\.(gov|edu|ac|mil)\.[a-z]{2}$")
HIGH_DOMAINS = {
    "who.int", "un.org", "europa.eu", "nih.gov", "nasa.gov", "arxiv.org", "doi.org", "nature.com", "science.org",
    "sciencedirect.com", "springer.com", "ieee.org", "acm.org", "pubmed.ncbi.nlm.nih.gov", "ncbi.nlm.nih.gov",
    "reuters.com", "apnews.com", "bbc.com", "bbc.co.uk", "w3.org", "ietf.org", "iso.org", "python.org",
    "developer.mozilla.org", "learn.microsoft.com", "kubernetes.io", "rust-lang.org", "nodejs.org", "postgresql.org",
    "oecd.org", "worldbank.org", "imf.org", "mit.edu", "stanford.edu", "britannica.com", "ourworldindata.org",
    "cdc.gov", "noaa.gov", "scientificamerican.com", "nationalgeographic.com", "economist.com", "ft.com",
    "wsj.com", "nytimes.com", "theguardian.com", "washingtonpost.com", "bloomberg.com", "thehindu.com",
}
DOC_PATTERN = re.compile(r"^(docs?|developer|developers|api|support|help|learn|man|reference)\.|readthedocs\.io$")
MEDIUM_DOMAINS = {"wikipedia.org", "github.com", "stackoverflow.com", "stackexchange.com", "mozilla.org", "techcrunch.com",
                  "wired.com", "arstechnica.com", "theverge.com", "investopedia.com", "healthline.com", "mayoclinic.org",
                  "geeksforgeeks.org", "w3schools.com", "freecodecamp.org", "huggingface.co", "kaggle.com"}
LOW_DOMAINS = {"reddit.com", "quora.com", "pinterest.com", "facebook.com", "twitter.com", "x.com", "tiktok.com",
               "instagram.com", "medium.com", "blogspot.com", "wordpress.com", "tumblr.com", "answers.com", "ehow.com"}


def domain_of(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _matches(domain: str, candidates: set[str]) -> bool:
    return any(domain == d or domain.endswith("." + d) for d in candidates)


def reliability_for(url: str) -> tuple[str, float]:
    domain = domain_of(url)
    if not domain:
        return "low", 0.2
    if domain.endswith(HIGH_SUFFIXES) or HIGH_SECOND_LEVEL.search(domain) or _matches(domain, HIGH_DOMAINS):
        return "high", 0.9
    if DOC_PATTERN.search(domain):
        return "high", 0.8
    if _matches(domain, LOW_DOMAINS):
        return "low", 0.25
    if _matches(domain, MEDIUM_DOMAINS):
        return "medium", 0.6
    return "medium", 0.5


_DATE_FORMATS = ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%Y/%m/%d",
                 "%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y", "%a, %d %b %Y %H:%M:%S %Z", "%a, %d %b %Y %H:%M:%S %z")


def parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    text = str(value).strip().replace("Z", "+0000") if re.search(r"\d{2}:\d{2}:\d{2}(\.\d+)?Z$", str(value).strip()) else str(value).strip()
    text = re.sub(r"([+-]\d{2}):(\d{2})$", r"\1\2", text)
    for fmt in _DATE_FORMATS:
        try:
            dt = datetime.strptime(text, fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    m = re.search(r"(20\d{2}|19\d{2})-(\d{2})-(\d{2})", text)
    if m:
        try:
            return datetime(int(m[1]), int(m[2]), int(m[3]), tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def recency_score(published: str | None, now: datetime | None = None) -> float:
    """1.0 for very recent, decaying over ~3 years; 0.5 when the date is unknown."""
    dt = parse_date(published)
    if not dt:
        return 0.5
    now = now or datetime.now(timezone.utc)
    age_days = max((now - dt).days, 0)
    if age_days <= 30:
        return 1.0
    if age_days >= 365 * 3:
        return 0.1
    return max(0.1, 1.0 - age_days / (365 * 3))


def normalise_date(published: str | None) -> str | None:
    dt = parse_date(published)
    return dt.strftime("%Y-%m-%d") if dt else None
