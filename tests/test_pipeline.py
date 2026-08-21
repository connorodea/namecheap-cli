from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Sequence

import httpx

from aidomains.database import DomainDatabase
from aidomains.models import Availability, AvailabilityResult, Pattern, WordEntry
from aidomains.pipeline import check_database
from aidomains.providers.base import AvailabilityProvider
from aidomains.scoring import candidate_from_word


class FakeProvider(AvailabilityProvider):
    name = "fake"
    max_batch_size = 2
    authoritative = True

    def __init__(self, client: httpx.AsyncClient) -> None:
        super().__init__(requests_per_second=0, max_retries=0, client=client)
        self.batches: list[list[str]] = []

    async def check(self, domains: Sequence[str]) -> list[AvailabilityResult]:
        self.batches.append(list(domains))
        return [
            AvailabilityResult(
                domain=domain,
                status=(
                    Availability.AVAILABLE if domain.endswith(".com") else Availability.TAKEN
                ),
                provider=self.name,
                authoritative=True,
            )
            for domain in domains
        ]


def test_pipeline_batches_persists_and_honors_max_checks(tmp_path: Path) -> None:
    words = [
        WordEntry(
            word=word,
            source="test",
            quality=0.9,
            category="ai",
            commercial_weight=0.9,
        )
        for word in ("agent", "vector")
    ]
    candidates = [
        candidate_from_word(word, tld, Pattern.SUFFIX)
        for word in words
        for tld in ("com", "dev")
    ]

    async def scenario(database: DomainDatabase):
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(500))) as client:
            provider = FakeProvider(client)
            summary = await check_database(
                database,
                provider,
                min_score=0,
                max_checks=3,
                concurrency=2,
            )
            return provider, summary

    with DomainDatabase(tmp_path / "domains.sqlite3") as database:
        database.insert_candidates(candidates)
        provider, summary = asyncio.run(scenario(database))

        assert summary.attempted == 3
        assert sum(len(batch) for batch in provider.batches) == 3
        assert all(len(batch) <= 2 for batch in provider.batches)
        checked = database.query_results(
            statuses=[Availability.AVAILABLE, Availability.TAKEN],
            limit=None,
        )
        assert len(checked) == 3
        assert database.count_pending() == 1
