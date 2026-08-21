from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from aidomains.database import DomainDatabase
from aidomains.models import Availability, AvailabilityResult, Pattern, Price, WordEntry
from aidomains.scoring import candidate_from_word


def candidates():
    word = WordEntry(
        word="matter",
        source="test",
        quality=0.95,
        category="legal",
        commercial_weight=0.98,
    )
    return [
        candidate_from_word(word, "com", Pattern.SUFFIX),
        candidate_from_word(word, "dev", Pattern.PREFIX),
    ]


def test_database_persists_results_and_resets(tmp_path: Path) -> None:
    path = tmp_path / "domains.sqlite3"
    with DomainDatabase(path) as database:
        assert database.insert_candidates(candidates()) == 2
        assert database.count_candidates() == 2
        assert len(database.pending_candidates(min_score=0, limit=10)) == 2

        database.apply_results(
            [
                AvailabilityResult(
                    domain="matterai.com",
                    status=Availability.AVAILABLE,
                    provider="test",
                    authoritative=True,
                    price=Price(registration=10.0, renewal=12.0, currency="USD"),
                )
            ]
        )

        stored = database.get("matterai.com")
        assert stored is not None
        assert stored.availability is Availability.AVAILABLE
        assert stored.authoritative is True
        assert stored.registration_price == 10.0

        available = database.query_results(statuses=[Availability.AVAILABLE], limit=None)
        assert [item.domain for item in available] == ["matterai.com"]

        assert database.reset_checks([Availability.AVAILABLE]) == 1
        reset = database.get("matterai.com")
        assert reset is not None
        assert reset.availability is Availability.UNCHECKED
        assert reset.provider is None
        assert reset.final_score == reset.pre_score


def test_recent_errors_are_not_retried_inside_same_run(tmp_path: Path) -> None:
    path = tmp_path / "domains.sqlite3"
    candidate = candidates()[0]
    with DomainDatabase(path) as database:
        database.insert_candidates([candidate])
        checked_at = datetime.now(UTC)
        database.apply_results(
            [
                AvailabilityResult(
                    domain=candidate.domain,
                    status=Availability.ERROR,
                    provider="test",
                    authoritative=False,
                    checked_at=checked_at,
                    reason="temporary",
                )
            ]
        )

        same_run_start = (checked_at - timedelta(seconds=1)).isoformat()
        assert database.count_checkable(
            min_score=0,
            retry_errors=False,
        ) == 0
        assert database.count_checkable(
            min_score=0,
            retry_errors=True,
            retry_before=same_run_start,
        ) == 0
        assert not database.pending_candidates(
            min_score=0,
            limit=10,
            retry_errors=True,
            retry_before=same_run_start,
        )

        future_run_start = (checked_at + timedelta(seconds=1)).isoformat()
        assert database.count_checkable(
            min_score=0,
            retry_errors=True,
            retry_before=future_run_start,
        ) == 1
        assert database.pending_candidates(
            min_score=0,
            limit=10,
            retry_errors=True,
            retry_before=future_run_start,
        )
