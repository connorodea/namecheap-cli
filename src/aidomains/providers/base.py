from __future__ import annotations

import asyncio
import email.utils
import time
from abc import ABC, abstractmethod
from collections.abc import Sequence
from datetime import datetime
from typing import Any

import httpx

from ..models import Availability, AvailabilityResult


class ProviderConfigurationError(RuntimeError):
    pass


class ProviderRequestError(RuntimeError):
    pass


class RequestPacer:
    """A small process-local request rate limiter shared by concurrent workers."""

    def __init__(self, requests_per_second: float):
        self.interval = 0.0 if requests_per_second <= 0 else 1.0 / requests_per_second
        self._lock = asyncio.Lock()
        self._next_allowed = 0.0

    async def wait(self) -> None:
        if self.interval <= 0:
            return
        async with self._lock:
            now = time.monotonic()
            delay = self._next_allowed - now
            if delay > 0:
                await asyncio.sleep(delay)
            self._next_allowed = time.monotonic() + self.interval


class AvailabilityProvider(ABC):
    name = "base"
    max_batch_size = 1
    authoritative = False

    def __init__(
        self,
        *,
        requests_per_second: float = 1.0,
        timeout: float = 20.0,
        max_retries: int = 4,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.pacer = RequestPacer(requests_per_second)
        self.max_retries = max(0, max_retries)
        self._owns_client = client is None
        self.client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout),
            headers={"User-Agent": "ai-domain-scout/0.1 (+domain-acquisition-research)"},
            follow_redirects=True,
        )

    @abstractmethod
    async def check(self, domains: Sequence[str]) -> list[AvailabilityResult]:
        raise NotImplementedError

    async def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            await self.pacer.wait()
            try:
                response = await self.client.request(method, url, **kwargs)
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_error = exc
                if attempt >= self.max_retries:
                    break
                await asyncio.sleep(min(30.0, 0.75 * (2**attempt)))
                continue

            if response.status_code not in {408, 425, 429, 500, 502, 503, 504}:
                return response
            if attempt >= self.max_retries:
                return response
            await asyncio.sleep(self._retry_delay(response, attempt))

        raise ProviderRequestError(f"Request failed after retries: {last_error}")

    @staticmethod
    def _retry_delay(response: httpx.Response, attempt: int) -> float:
        retry_after = response.headers.get("Retry-After")
        if retry_after:
            try:
                return min(120.0, max(0.0, float(retry_after)))
            except ValueError:
                parsed: datetime | None = email.utils.parsedate_to_datetime(retry_after)
                if parsed:
                    return min(120.0, max(0.0, parsed.timestamp() - time.time()))
        return min(30.0, 0.75 * (2**attempt))

    def error_results(self, domains: Sequence[str], reason: str) -> list[AvailabilityResult]:
        return [
            AvailabilityResult(
                domain=domain,
                status=Availability.ERROR,
                provider=self.name,
                authoritative=False,
                reason=reason,
            )
            for domain in domains
        ]

    async def close(self) -> None:
        if self._owns_client:
            await self.client.aclose()

    async def __aenter__(self) -> "AvailabilityProvider":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        await self.close()
