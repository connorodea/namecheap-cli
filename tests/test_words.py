from __future__ import annotations

from pathlib import Path

import pytest

from aidomains.words import WordSourceError, collect_words, normalize_word


def test_normalize_word() -> None:
    assert normalize_word("Café") == "cafe"
    assert normalize_word("O'Reilly") == "oreilly"
    assert normalize_word("two words") is None
    assert normalize_word("-invalid") is None


def test_collects_and_deduplicates_custom_files(tmp_path: Path) -> None:
    first = tmp_path / "first.txt"
    second = tmp_path / "second.csv"
    first.write_text("# comment\nLegal\nproof\n", encoding="utf-8")
    second.write_text("legal,legal category\nvector,data\n", encoding="utf-8")

    entries = collect_words(
        ["file"],
        word_files=[first, second],
        min_length=3,
        max_length=18,
    )

    by_word = {entry.word: entry for entry in entries}
    assert set(by_word) == {"legal", "proof", "vector"}
    assert "file:first.txt" in by_word["legal"].source
    assert "file:second.csv" in by_word["legal"].source
    # Bundled metadata enriches matching custom terms.
    assert by_word["legal"].category == "legal"
    assert by_word["legal"].commercial_weight > 0.9


def test_file_source_requires_a_file() -> None:
    with pytest.raises(WordSourceError, match="requires at least one"):
        collect_words(["file"])
