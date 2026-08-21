from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Sequence

from .models import Candidate, Pattern, WordEntry
from .scoring import candidate_from_word

_TLD_RE = re.compile(r"^[a-z][a-z0-9-]{1,62}$")


class CandidateGenerationError(ValueError):
    pass


def normalize_tlds(tlds: Sequence[str]) -> tuple[str, ...]:
    normalized: list[str] = []
    for raw in tlds:
        tld = raw.strip().lower().lstrip(".")
        if not _TLD_RE.fullmatch(tld):
            raise CandidateGenerationError(f"Invalid TLD: {raw!r}")
        if tld not in normalized:
            normalized.append(tld)
    if not normalized:
        raise CandidateGenerationError("At least one TLD is required")
    return tuple(normalized)


def normalize_patterns(patterns: Sequence[str | Pattern]) -> tuple[Pattern, ...]:
    normalized: list[Pattern] = []
    for raw in patterns:
        try:
            pattern = raw if isinstance(raw, Pattern) else Pattern(raw.strip().lower())
        except ValueError as exc:
            raise CandidateGenerationError(
                f"Invalid pattern {raw!r}; expected 'prefix' or 'suffix'"
            ) from exc
        if pattern not in normalized:
            normalized.append(pattern)
    if not normalized:
        raise CandidateGenerationError("At least one pattern is required")
    return tuple(normalized)


def generate_candidates(
    words: Iterable[WordEntry],
    *,
    tlds: Sequence[str],
    patterns: Sequence[str | Pattern],
    min_score: float = 0.0,
) -> Iterator[Candidate]:
    normalized_tlds = normalize_tlds(tlds)
    normalized_patterns = normalize_patterns(patterns)
    seen: set[str] = set()

    for word in words:
        if word.word == "ai":
            continue
        for pattern in normalized_patterns:
            sld = pattern.build_sld(word.word)
            if len(sld) > 63:
                continue
            for tld in normalized_tlds:
                candidate = candidate_from_word(word, tld, pattern)
                if candidate.pre_score < min_score or candidate.domain in seen:
                    continue
                seen.add(candidate.domain)
                yield candidate
