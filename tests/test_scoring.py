from __future__ import annotations

from aidomains.models import Availability, AvailabilityResult, Pattern, Price, WordEntry
from aidomains.scoring import final_score, investment_band, price_penalty, score_candidate


def test_high_intent_com_domain_scores_well() -> None:
    legal = WordEntry(
        word="legal",
        source="test",
        quality=0.98,
        category="legal",
        commercial_weight=0.98,
    )
    com = score_candidate(legal, "com", Pattern.SUFFIX)
    dev = score_candidate(legal, "dev", Pattern.SUFFIX)

    assert com.total > dev.total
    assert com.total >= 75
    assert com.components["category"] == "legal"


def test_obvious_collision_is_flagged_and_penalized() -> None:
    open_word = WordEntry(
        word="open",
        source="test",
        quality=0.95,
        category="ai",
        commercial_weight=1.0,
    )
    result = score_candidate(open_word, "com", Pattern.SUFFIX)

    assert "obvious_trademark_collision" in result.components["risk_flags"]
    assert result.components["risk_penalty"] == -45.0


def test_premium_and_high_prices_reduce_final_score() -> None:
    availability = AvailabilityResult(
        domain="exampleai.com",
        status=Availability.AVAILABLE,
        provider="test",
        authoritative=True,
        premium=True,
        price=Price(registration=2_500.0, renewal=500.0, currency="USD"),
    )

    assert price_penalty(availability) > 30
    assert final_score(90.0, availability) < 60


def test_investment_bands() -> None:
    assert investment_band(90) == "exceptional"
    assert investment_band(80) == "strong"
    assert investment_band(70) == "speculative"
    assert investment_band(60) == "weak"
    assert investment_band(40) == "skip"
