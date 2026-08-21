from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path

from .lexicon import DISALLOWED_WORDS, STOPWORDS, curated_words
from .models import WordEntry

_WORD_RE = re.compile(r"^[a-z][a-z0-9]*$")

SYSTEM_DICTIONARIES: tuple[Path, ...] = (
    Path("/usr/share/dict/words"),
    Path("/usr/share/dict/web2"),
    Path("/usr/share/dict/american-english"),
    Path("/usr/share/dict/british-english"),
    Path("/opt/homebrew/share/dict/words"),
    Path("/usr/local/share/dict/words"),
)


class WordSourceError(RuntimeError):
    pass


def normalize_word(raw: str) -> str | None:
    """Normalize a corpus token into an ASCII domain-label word."""

    value = unicodedata.normalize("NFKD", raw.strip().lower())
    value = "".join(character for character in value if not unicodedata.combining(character))
    value = value.replace("'", "").replace("’", "")
    if not _WORD_RE.fullmatch(value):
        return None
    return value


def _quality_from_rank(rank: int, total: int) -> float:
    if total <= 1:
        return 0.70
    normalized = math.log1p(rank) / math.log1p(total)
    return max(0.30, min(0.88, 0.92 - (0.62 * normalized)))


def load_curated() -> list[WordEntry]:
    return list(curated_words().values())


def _read_tokens(path: Path) -> list[str]:
    if not path.exists() or not path.is_file():
        raise WordSourceError(f"Word file does not exist: {path}")

    tokens: list[str] = []
    with path.open("r", encoding="utf-8", errors="ignore") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            # Plain word lists, TSV files, and one-column CSV files are accepted.
            first = line.split("\t", 1)[0].split(",", 1)[0].strip()
            normalized = normalize_word(first)
            if normalized:
                tokens.append(normalized)
    return tokens


def load_word_files(paths: Sequence[Path]) -> list[WordEntry]:
    entries: list[WordEntry] = []
    for path in paths:
        tokens = _read_tokens(path)
        total = len(tokens)
        for rank, word in enumerate(tokens, start=1):
            entries.append(
                WordEntry(
                    word=word,
                    source=f"file:{path.name}",
                    quality=_quality_from_rank(rank, total),
                    rank=rank,
                )
            )
    return entries


def load_system_words(limit: int | None = None) -> list[WordEntry]:
    for path in SYSTEM_DICTIONARIES:
        if path.exists():
            tokens = _read_tokens(path)
            if limit and limit > 0:
                tokens = tokens[:limit]
            total = len(tokens)
            return [
                WordEntry(
                    word=word,
                    source=f"system:{path.name}",
                    quality=_quality_from_rank(rank, total),
                    rank=rank,
                )
                for rank, word in enumerate(tokens, start=1)
            ]
    return []


def wordfreq_available() -> bool:
    try:
        import wordfreq  # noqa: F401
    except ImportError:
        return False
    return True


def load_wordfreq(limit: int = 50_000) -> list[WordEntry]:
    """Load frequent English words when the optional ``wordfreq`` extra exists."""

    try:
        from wordfreq import top_n_list, zipf_frequency
    except ImportError as exc:
        raise WordSourceError(
            "The wordfreq source requires the optional dependency. "
            "Install with: pip install -e '.[full]'"
        ) from exc

    raw_words = top_n_list("en", limit)
    entries: list[WordEntry] = []
    for rank, raw in enumerate(raw_words, start=1):
        word = normalize_word(raw)
        if not word:
            continue
        zipf = float(zipf_frequency(word, "en"))
        quality = max(0.28, min(0.98, (zipf - 1.8) / 5.0))
        entries.append(
            WordEntry(
                word=word,
                source="wordfreq",
                quality=quality,
                rank=rank,
            )
        )
    return entries


def merge_entries(entries: Iterable[WordEntry]) -> dict[str, WordEntry]:
    """Merge duplicate words, keeping the strongest lexical/commercial metadata."""

    curated = curated_words()
    merged: dict[str, WordEntry] = {}
    for entry in entries:
        existing = merged.get(entry.word)
        curated_entry = curated.get(entry.word)
        category = curated_entry.category if curated_entry else entry.category
        commercial = max(
            entry.commercial_weight,
            curated_entry.commercial_weight if curated_entry else 0.0,
            existing.commercial_weight if existing else 0.0,
        )
        quality = max(
            entry.quality,
            curated_entry.quality if curated_entry else 0.0,
            existing.quality if existing else 0.0,
        )
        source_parts = {
            *(existing.source.split("+") if existing else []),
            entry.source,
            *(curated_entry.source.split("+") if curated_entry else []),
        }
        source = "+".join(sorted(part for part in source_parts if part))
        rank_values = [value for value in (entry.rank, existing.rank if existing else None) if value]
        merged[entry.word] = WordEntry(
            word=entry.word,
            source=source,
            quality=quality,
            category=category,
            commercial_weight=commercial,
            rank=min(rank_values) if rank_values else None,
        )
    return merged


def collect_words(
    sources: Sequence[str],
    *,
    word_files: Sequence[Path] = (),
    word_limit: int = 50_000,
    min_length: int = 3,
    max_length: int = 18,
    include_stopwords: bool = False,
) -> list[WordEntry]:
    """Collect and normalize words from configured sources."""

    normalized_sources = {source.strip().lower() for source in sources if source.strip()}
    if not normalized_sources or "auto" in normalized_sources:
        normalized_sources.discard("auto")
        normalized_sources.add("curated")
        normalized_sources.add("wordfreq" if wordfreq_available() else "system")

    valid_sources = {"curated", "system", "wordfreq", "file"}
    invalid = normalized_sources - valid_sources
    if invalid:
        raise WordSourceError(f"Unknown word source(s): {', '.join(sorted(invalid))}")

    entries: list[WordEntry] = []
    if "curated" in normalized_sources:
        entries.extend(load_curated())
    if "system" in normalized_sources:
        entries.extend(load_system_words(limit=word_limit))
    if "wordfreq" in normalized_sources:
        entries.extend(load_wordfreq(limit=word_limit))
    if word_files or "file" in normalized_sources:
        if not word_files and "file" in normalized_sources:
            raise WordSourceError("--source file requires at least one --word-file")
        entries.extend(load_word_files(word_files))

    merged = merge_entries(entries)
    filtered: list[WordEntry] = []
    for entry in merged.values():
        word = entry.word
        if not (min_length <= len(word) <= max_length):
            continue
        if word in DISALLOWED_WORDS:
            continue
        if not include_stopwords and word in STOPWORDS:
            continue
        filtered.append(entry)

    filtered.sort(
        key=lambda item: (
            item.commercial_weight,
            item.quality,
            -(item.rank or 10**9),
            -len(item.word),
        ),
        reverse=True,
    )
    return filtered


def iter_words(entries: Sequence[WordEntry]) -> Iterator[WordEntry]:
    yield from entries
