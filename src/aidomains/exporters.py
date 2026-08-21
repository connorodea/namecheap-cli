from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from .models import StoredCandidate
from .scoring import investment_band


EXPORT_COLUMNS = (
    "domain",
    "word",
    "tld",
    "pattern",
    "category",
    "availability",
    "authoritative",
    "provider",
    "pre_score",
    "final_score",
    "investment_band",
    "registration_price",
    "renewal_price",
    "currency",
    "premium",
    "reason",
    "checked_at",
    "source",
    "risk_flags",
    "score_components",
)


def _row(candidate: StoredCandidate) -> dict[str, Any]:
    return {
        "domain": candidate.domain,
        "word": candidate.word,
        "tld": candidate.tld,
        "pattern": candidate.pattern,
        "category": candidate.category,
        "availability": candidate.availability.value,
        "authoritative": candidate.authoritative,
        "provider": candidate.provider,
        "pre_score": candidate.pre_score,
        "final_score": candidate.final_score,
        "investment_band": investment_band(candidate.final_score),
        "registration_price": candidate.registration_price,
        "renewal_price": candidate.renewal_price,
        "currency": candidate.currency,
        "premium": candidate.premium,
        "reason": candidate.reason,
        "checked_at": candidate.checked_at,
        "source": candidate.source,
        "risk_flags": candidate.score_components.get("risk_flags", []),
        "score_components": candidate.score_components,
    }


def export_results(rows: list[StoredCandidate], output: Path | str, format: str | None = None) -> Path:
    path = Path(output).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized_format = (format or path.suffix.lstrip(".") or "csv").lower()
    if normalized_format == "json":
        normalized_format = "jsonl"

    if normalized_format == "csv":
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=EXPORT_COLUMNS)
            writer.writeheader()
            for candidate in rows:
                item = _row(candidate)
                item["risk_flags"] = json.dumps(item["risk_flags"], separators=(",", ":"))
                item["score_components"] = json.dumps(
                    item["score_components"], sort_keys=True, separators=(",", ":")
                )
                writer.writerow(item)
    elif normalized_format == "jsonl":
        with path.open("w", encoding="utf-8") as handle:
            for candidate in rows:
                handle.write(json.dumps(_row(candidate), sort_keys=True) + "\n")
    elif normalized_format == "json":
        # Kept for defensive completeness if the normalization above changes.
        path.write_text(json.dumps([_row(candidate) for candidate in rows], indent=2), "utf-8")
    else:
        raise ValueError("Export format must be csv or jsonl")
    return path
