from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from .lexicon import (
    COMMERCIAL_CATEGORIES,
    HIGH_RISK_SLDS,
    HIGH_RISK_WORDS,
    ORG_CATEGORIES,
    TECH_CATEGORIES,
)
from .models import AvailabilityResult, Candidate, Pattern, WordEntry

TLD_BASE: dict[str, float] = {"com": 18.0, "dev": 12.0, "org": 10.0}
VOWELS = frozenset("aeiouy")


@dataclass(frozen=True, slots=True)
class Score:
    total: float
    components: dict[str, float | str | list[str]]


def _clamp(value: float, lower: float = 0.0, upper: float = 100.0) -> float:
    return max(lower, min(upper, value))


def _length_score(length: int) -> float:
    if 5 <= length <= 8:
        return 17.0
    if length in {4, 9, 10}:
        return 15.0
    if length in {11, 12}:
        return 12.0
    if length == 3:
        return 10.0
    if 13 <= length <= 15:
        return 8.0
    if 16 <= length <= 18:
        return 4.0
    return 1.0


def _brandability_score(word: str, pattern: Pattern) -> float:
    vowel_ratio = sum(character in VOWELS for character in word) / max(1, len(word))
    if 0.25 <= vowel_ratio <= 0.65:
        vowel_points = 3.0
    elif 0.15 <= vowel_ratio <= 0.75:
        vowel_points = 1.8
    else:
        vowel_points = 0.5

    if 3 <= len(word) <= 9:
        length_points = 3.0
    elif len(word) <= 12:
        length_points = 2.0
    else:
        length_points = 0.8

    if pattern is Pattern.SUFFIX:
        if word.endswith("ai"):
            boundary_points = 0.0
        elif word.endswith("a"):
            boundary_points = 0.8
        elif word.endswith("i"):
            boundary_points = 1.0
        else:
            boundary_points = 2.0
    else:
        if word.startswith("ai"):
            boundary_points = 0.0
        elif word.startswith("i"):
            boundary_points = 0.8
        elif word.startswith("a"):
            boundary_points = 1.2
        else:
            boundary_points = 2.0

    has_triple = any(word[index : index + 3] == word[index] * 3 for index in range(len(word) - 2))
    repetition_points = 0.5 if has_triple else 2.0
    return vowel_points + length_points + boundary_points + repetition_points


def _tld_fit(tld: str, category: str, commercial_weight: float) -> float:
    if tld == "dev":
        return 7.0 if category in TECH_CATEGORIES else 1.5
    if tld == "org":
        return 7.0 if category in ORG_CATEGORIES else 2.0
    if tld == "com":
        base = 3.0 + (commercial_weight * 4.0)
        if category in COMMERCIAL_CATEGORIES:
            base += 0.5
        return min(7.0, base)
    return 0.0


def score_candidate(word: WordEntry, tld: str, pattern: Pattern) -> Score:
    """Score a candidate before any paid/authoritative availability lookup.

    The score is a deterministic acquisition heuristic, not a formal appraisal.
    """

    normalized_tld = tld.lower().lstrip(".")
    sld = pattern.build_sld(word.word)
    domain = f"{sld}.{normalized_tld}"

    components: dict[str, float | str | list[str]] = {
        "tld": TLD_BASE.get(normalized_tld, 0.0),
        "lexical_quality": 4.0 + (14.0 * _clamp(word.quality, 0.0, 1.0)),
        "commercial_intent": 20.0 * _clamp(word.commercial_weight, 0.0, 1.0),
        "length": _length_score(len(sld)),
        "pattern": 7.5 if pattern is Pattern.SUFFIX else 6.0,
        "brandability": _brandability_score(word.word, pattern),
        "tld_fit": _tld_fit(normalized_tld, word.category, word.commercial_weight),
        "scarcity": (
            2.0
            if len(word.word) <= 7 and word.commercial_weight >= 0.80
            else 1.0
            if len(word.word) <= 10 and word.commercial_weight >= 0.65
            else 0.0
        ),
    }

    risk_penalty = 0.0
    risk_flags: list[str] = []
    if sld in HIGH_RISK_SLDS:
        risk_penalty -= 45.0
        risk_flags.append("obvious_trademark_collision")
    elif word.word in HIGH_RISK_WORDS:
        risk_penalty -= 25.0
        risk_flags.append("known_brand_term")

    if len(sld) > 18:
        risk_penalty -= min(12.0, float(len(sld) - 18) * 1.5)
        risk_flags.append("long_label")

    raw_total = sum(value for value in components.values() if isinstance(value, float))
    total = _clamp(raw_total + risk_penalty)
    components["risk_penalty"] = risk_penalty
    components["risk_flags"] = risk_flags
    components["category"] = word.category
    components["word_source"] = word.source
    components["raw_total"] = round(raw_total, 2)

    return Score(total=round(total, 2), components=components)


def candidate_from_word(word: WordEntry, tld: str, pattern: Pattern) -> Candidate:
    score = score_candidate(word, tld, pattern)
    normalized_tld = tld.lower().lstrip(".")
    return Candidate(
        domain=f"{pattern.build_sld(word.word)}.{normalized_tld}",
        word=word.word,
        tld=normalized_tld,
        pattern=pattern,
        source=word.source,
        category=word.category,
        pre_score=score.total,
        score_components=score.components,
    )


def price_penalty(result: AvailabilityResult) -> float:
    penalty = 0.0
    if result.premium:
        penalty += 18.0

    registration = result.price.registration
    if registration is not None and registration > 20.0:
        penalty += min(22.0, 4.0 * math.log2(registration / 20.0 + 1.0))

    renewal = result.price.renewal
    if renewal is not None and renewal > 30.0:
        penalty += min(12.0, 3.0 * math.log2(renewal / 30.0 + 1.0))

    return round(penalty, 2)


def final_score(pre_score: float, result: AvailabilityResult) -> float:
    return round(_clamp(pre_score - price_penalty(result)), 2)


def investment_band(score: float) -> str:
    if score >= 85:
        return "exceptional"
    if score >= 75:
        return "strong"
    if score >= 65:
        return "speculative"
    if score >= 55:
        return "weak"
    return "skip"


def score_summary(components: dict[str, Any]) -> str:
    flags = components.get("risk_flags") or []
    category = components.get("category", "general")
    if flags:
        return f"category={category}; risks={','.join(str(flag) for flag in flags)}"
    return f"category={category}; no automatic collision flags"
