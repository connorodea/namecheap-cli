from __future__ import annotations

import pytest

from aidomains.generator import CandidateGenerationError, generate_candidates
from aidomains.models import Pattern, WordEntry


def test_generates_both_patterns_for_each_tld() -> None:
    word = WordEntry(
        word="legal",
        source="test",
        quality=0.95,
        category="legal",
        commercial_weight=0.98,
    )

    candidates = list(
        generate_candidates(
            [word],
            tlds=[".com", "DEV", "org"],
            patterns=["suffix", Pattern.PREFIX],
            min_score=0,
        )
    )

    assert {candidate.domain for candidate in candidates} == {
        "legalai.com",
        "legalai.dev",
        "legalai.org",
        "ailegal.com",
        "ailegal.dev",
        "ailegal.org",
    }
    assert all(0 <= candidate.pre_score <= 100 for candidate in candidates)


def test_generation_deduplicates_tlds_and_patterns() -> None:
    word = WordEntry(word="proof", source="test", quality=0.8)
    candidates = list(
        generate_candidates(
            [word],
            tlds=["com", ".com"],
            patterns=["suffix", Pattern.SUFFIX],
        )
    )
    assert [candidate.domain for candidate in candidates] == ["proofai.com"]


def test_generation_rejects_invalid_inputs() -> None:
    word = WordEntry(word="proof", source="test", quality=0.8)
    with pytest.raises(CandidateGenerationError, match="Invalid TLD"):
        list(generate_candidates([word], tlds=["not valid"], patterns=["suffix"]))
    with pytest.raises(CandidateGenerationError, match="Invalid pattern"):
        list(generate_candidates([word], tlds=["com"], patterns=["middle"]))


def test_generation_respects_score_threshold() -> None:
    low_value = WordEntry(word="abcdefghijklmnopqr", source="test", quality=0.1)
    assert not list(
        generate_candidates(
            [low_value],
            tlds=["org"],
            patterns=["prefix"],
            min_score=99,
        )
    )
