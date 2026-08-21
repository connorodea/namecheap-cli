from __future__ import annotations

import csv
import json
from pathlib import Path

from aidomains.database import DomainDatabase
from aidomains.exporters import export_results
from aidomains.models import Availability, AvailabilityResult, Pattern, WordEntry
from aidomains.scoring import candidate_from_word


def stored_row(tmp_path: Path):
    database = DomainDatabase(tmp_path / "domains.sqlite3")
    candidate = candidate_from_word(
        WordEntry(
            word="proof",
            source="test",
            quality=0.95,
            category="legal",
            commercial_weight=0.95,
        ),
        "com",
        Pattern.SUFFIX,
    )
    database.insert_candidates([candidate])
    database.apply_results(
        [
            AvailabilityResult(
                domain=candidate.domain,
                status=Availability.AVAILABLE,
                provider="test",
                authoritative=True,
            )
        ]
    )
    row = database.get(candidate.domain)
    database.close()
    assert row is not None
    return row


def test_csv_export(tmp_path: Path) -> None:
    row = stored_row(tmp_path)
    output = export_results([row], tmp_path / "result.csv")
    with output.open(newline="", encoding="utf-8") as handle:
        records = list(csv.DictReader(handle))
    assert records[0]["domain"] == "proofai.com"
    assert records[0]["availability"] == "available"


def test_jsonl_export(tmp_path: Path) -> None:
    row = stored_row(tmp_path)
    output = export_results([row], tmp_path / "result.jsonl")
    payload = json.loads(output.read_text(encoding="utf-8").strip())
    assert payload["domain"] == "proofai.com"
    assert payload["investment_band"]
