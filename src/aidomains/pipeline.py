from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from .database import DomainDatabase
from .models import Availability, AvailabilityResult, Candidate
from .providers.base import AvailabilityProvider


@dataclass(slots=True)
class CheckSummary:
    attempted: int = 0
    errors: int = 0
    by_status: Counter[str] = field(default_factory=Counter)

    @property
    def available(self) -> int:
        return self.by_status[Availability.AVAILABLE.value]

    @property
    def possibly_available(self) -> int:
        return self.by_status[Availability.POSSIBLY_AVAILABLE.value]


ProgressCallback = Callable[[CheckSummary, list[AvailabilityResult]], None]


def _chunks(items: Sequence[Candidate], size: int) -> list[list[Candidate]]:
    return [list(items[index : index + size]) for index in range(0, len(items), size)]


async def check_database(
    database: DomainDatabase,
    provider: AvailabilityProvider,
    *,
    min_score: float,
    max_checks: int = 5_000,
    concurrency: int = 5,
    refresh_before: str | None = None,
    retry_errors: bool = True,
    progress: ProgressCallback | None = None,
) -> CheckSummary:
    """Check queued candidates and persist every completed batch immediately."""

    if concurrency < 1:
        raise ValueError("concurrency must be at least 1")

    summary = CheckSummary()
    run_started = datetime.now(UTC).isoformat()
    semaphore = asyncio.Semaphore(concurrency)
    window_size = max(200, provider.max_batch_size * concurrency * 10)

    async def run_batch(batch: list[Candidate]) -> list[AvailabilityResult]:
        domains = [candidate.domain for candidate in batch]
        async with semaphore:
            try:
                results = await provider.check(domains)
            except Exception as exc:
                return provider.error_results(domains, f"unhandled_provider_error: {exc}")
        result_by_domain = {result.domain: result for result in results}
        return [
            result_by_domain.get(domain)
            or AvailabilityResult(
                domain=domain,
                status=Availability.UNKNOWN,
                provider=provider.name,
                authoritative=False,
                reason="provider_returned_no_result",
            )
            for domain in domains
        ]

    while max_checks <= 0 or summary.attempted < max_checks:
        remaining = window_size
        if max_checks > 0:
            remaining = min(remaining, max_checks - summary.attempted)
        if remaining <= 0:
            break

        candidates = database.pending_candidates(
            min_score=min_score,
            limit=remaining,
            refresh_before=refresh_before,
            retry_errors=retry_errors,
            retry_before=run_started,
        )
        if not candidates:
            break

        batches = _chunks(candidates, provider.max_batch_size)
        tasks = [asyncio.create_task(run_batch(batch)) for batch in batches]
        try:
            for completed in asyncio.as_completed(tasks):
                results = await completed
                database.apply_results(results)
                summary.attempted += len(results)
                for result in results:
                    summary.by_status[result.status.value] += 1
                    if result.status is Availability.ERROR:
                        summary.errors += 1
                if progress:
                    progress(summary, results)
        except BaseException:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise

    return summary


async def check_explicit_domains(
    provider: AvailabilityProvider,
    domains: Sequence[str],
    *,
    concurrency: int = 5,
) -> list[AvailabilityResult]:
    normalized = list(dict.fromkeys(domain.strip().lower() for domain in domains if domain.strip()))
    if not normalized:
        return []
    semaphore = asyncio.Semaphore(max(1, concurrency))
    domain_batches = [
        normalized[index : index + provider.max_batch_size]
        for index in range(0, len(normalized), provider.max_batch_size)
    ]

    async def run(batch: list[str]) -> list[AvailabilityResult]:
        async with semaphore:
            try:
                return await provider.check(batch)
            except Exception as exc:
                return provider.error_results(batch, f"unhandled_provider_error: {exc}")

    nested = await asyncio.gather(*(run(batch) for batch in domain_batches))
    return [result for batch in nested for result in batch]
