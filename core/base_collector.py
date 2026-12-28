"""Abstract base class every collector must inherit from."""

from __future__ import annotations

import asyncio
import logging
import random
from abc import ABC, abstractmethod
from typing import Any, Optional

import httpx

from core.models import OpportunityItem, VALID_FREQUENCIES


class BaseCollector(ABC):
    """Contract for all opportunity collectors.

    Subclasses must set the class-level metadata and implement collect().
    The plugin loader refuses to register subclasses with invalid metadata.
    """

    name: str = ""
    category: str = ""
    frequency: str = "every_run"  # every_run | daily | weekly
    enabled: bool = True
    description: str = ""
    priority: int = 5  # 1 (highest) .. 10 (lowest), used for run ordering

    def __init__(self, settings: Any = None) -> None:
        self.settings = settings
        self.log = logging.getLogger(f"collector.{self.name}")
        self.validate_metadata()

    def validate_metadata(self) -> None:
        errors: list[str] = []
        if not getattr(self, "name", "") or not self.name.strip():
            errors.append("name must be a non-empty string")
        if not getattr(self, "category", "") or not self.category.strip():
            errors.append("category must be a non-empty string")
        if self.frequency not in VALID_FREQUENCIES:
            errors.append(f"frequency must be one of {sorted(VALID_FREQUENCIES)}, got {self.frequency!r}")
        if not isinstance(self.enabled, bool):
            errors.append("enabled must be a boolean")
        if errors:
            raise ValueError(f"Collector metadata invalid: {'; '.join(errors)}")

    @abstractmethod
    async def collect(self) -> list[OpportunityItem]:
        """Fetch and normalize opportunities from the source."""

    # -- shared HTTP helpers -------------------------------------------------
    DEFAULT_USER_AGENT = (
        "ScoutBot/1.0 (personal opportunity discovery; contact: local user)"
    )

    def make_client(self, base_url: Optional[str] = None, **kwargs: Any) -> httpx.AsyncClient:
        timeout = getattr(self.settings, "request_timeout", 30) if self.settings else 30
        max_retries = getattr(self.settings, "max_retries", 3) if self.settings else 3
        kwargs.setdefault("timeout", timeout)
        kwargs.setdefault("headers", {"User-Agent": self.DEFAULT_USER_AGENT})
        kwargs.setdefault("follow_redirects", True)
        client = httpx.AsyncClient(base_url=base_url, **kwargs)
        client.headers.update({"User-Agent": self.DEFAULT_USER_AGENT})
        self._max_retries = max_retries
        return client

    async def request_with_retry(
        self,
        client: httpx.AsyncClient,
        method: str,
        url: str,
        *,
        max_retries: Optional[int] = None,
        rate_limit_per_second: float = 1.0,
        **kwargs: Any,
    ) -> httpx.Response:
        """GET/POST with exponential backoff, honoring 429/Retry-After."""
        retries = max_retries if max_retries is not None else getattr(self, "_max_retries", 3)
        last_exc: Exception | None = None
        for attempt in range(1, retries + 1):
            await self._pace(rate_limit_per_second)
            try:
                response = await client.request(method, url, **kwargs)
                if response.status_code in (429, 503):
                    retry_after = float(response.headers.get("Retry-After", 0) or 0)
                    delay = max(retry_after, min(2 ** attempt, 30))
                    self.log.warning("Rate limited (HTTP %s); backing off %.0fs", response.status_code, delay)
                    await asyncio.sleep(delay)
                    last_exc = httpx.HTTPStatusError(
                        f"HTTP {response.status_code}", request=response.request, response=response
                    )
                    continue
                response.raise_for_status()
                return response
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                if attempt < retries:
                    delay = min(2 ** attempt, 30) + random.uniform(0, 0.5)
                    self.log.warning(
                        "Transient error (%s); retry %s/%s in %.1fs",
                        exc.__class__.__name__, attempt, retries, delay,
                    )
                    await asyncio.sleep(delay)
        raise RuntimeError(f"Request failed after {retries} attempts: {url} ({last_exc})")

    _next_request_at: float = 0.0

    async def _pace(self, rate_limit_per_second: float) -> None:
        loop = asyncio.get_running_loop()
        now = loop.time()
        wait = self._next_request_at - now
        if wait > 0:
            await asyncio.sleep(wait)
        self._next_request_at = max(loop.time(), self._next_request_at) + (1.0 / rate_limit_per_second)

    # -- parsing helpers -------------------------------------------------------
    def parse_soup(self, html: str):
        from bs4 import BeautifulSoup
        return BeautifulSoup(html, "lxml")

    def safe_float(self, text: str | None) -> Optional[float]:
        if not text:
            return None
        cleaned = "".join(ch for ch in str(text) if ch.isdigit() or ch == ".")
        try:
            return float(cleaned) if cleaned else None
        except ValueError:
            return None
