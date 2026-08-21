from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class Pattern(StrEnum):
    """Supported ways to combine a word with the token ``ai``."""

    PREFIX = "prefix"  # ai + word
    SUFFIX = "suffix"  # word + ai

    def build_sld(self, word: str) -> str:
        if self is Pattern.PREFIX:
            return f"ai{word}"
        return f"{word}ai"


class Availability(StrEnum):
    UNCHECKED = "unchecked"
    AVAILABLE = "available"
    POSSIBLY_AVAILABLE = "possibly_available"
    TAKEN = "taken"
    PREMIUM = "premium"
    RESERVED = "reserved"
    UNSUPPORTED = "unsupported"
    UNKNOWN = "unknown"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class WordEntry:
    word: str
    source: str
    quality: float
    category: str = "general"
    commercial_weight: float = 0.0
    rank: int | None = None


@dataclass(frozen=True, slots=True)
class Candidate:
    domain: str
    word: str
    tld: str
    pattern: Pattern
    source: str
    category: str
    pre_score: float
    score_components: dict[str, float | str | list[str]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Price:
    registration: float | None = None
    renewal: float | None = None
    currency: str | None = None


@dataclass(frozen=True, slots=True)
class AvailabilityResult:
    domain: str
    status: Availability
    provider: str
    authoritative: bool
    price: Price = field(default_factory=Price)
    premium: bool = False
    reason: str | None = None
    checked_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    raw: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class StoredCandidate:
    domain: str
    word: str
    tld: str
    pattern: str
    source: str
    category: str
    pre_score: float
    final_score: float
    score_components: dict[str, Any]
    availability: Availability
    provider: str | None
    authoritative: bool
    registration_price: float | None
    renewal_price: float | None
    currency: str | None
    premium: bool
    reason: str | None
    checked_at: str | None
    created_at: str
    updated_at: str
