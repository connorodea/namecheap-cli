from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Sequence
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .models import (
    Availability,
    AvailabilityResult,
    Candidate,
    Pattern,
    StoredCandidate,
)
from .scoring import final_score

SCHEMA_VERSION = 1


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class DomainDatabase(AbstractContextManager["DomainDatabase"]):
    def __init__(self, path: Path | str):
        self.path = Path(path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA synchronous=NORMAL")
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.execute("PRAGMA busy_timeout=5000")
        self._initialize()

    def _initialize(self) -> None:
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL,
                completed_at TEXT,
                provider TEXT,
                config_json TEXT NOT NULL,
                generated_count INTEGER NOT NULL DEFAULT 0,
                checked_count INTEGER NOT NULL DEFAULT 0,
                error_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'running'
            );

            CREATE TABLE IF NOT EXISTS candidates (
                domain TEXT PRIMARY KEY,
                word TEXT NOT NULL,
                tld TEXT NOT NULL,
                pattern TEXT NOT NULL,
                source TEXT NOT NULL,
                category TEXT NOT NULL,
                pre_score REAL NOT NULL,
                final_score REAL NOT NULL,
                score_components TEXT NOT NULL,
                availability TEXT NOT NULL DEFAULT 'unchecked',
                provider TEXT,
                authoritative INTEGER NOT NULL DEFAULT 0,
                registration_price REAL,
                renewal_price REAL,
                currency TEXT,
                premium INTEGER NOT NULL DEFAULT 0,
                reason TEXT,
                checked_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_candidates_pending
                ON candidates(availability, pre_score DESC);
            CREATE INDEX IF NOT EXISTS idx_candidates_results
                ON candidates(availability, final_score DESC);
            CREATE INDEX IF NOT EXISTS idx_candidates_tld
                ON candidates(tld, final_score DESC);
            CREATE INDEX IF NOT EXISTS idx_candidates_word
                ON candidates(word);
            """
        )
        self.connection.execute(
            "INSERT INTO metadata(key, value) VALUES('schema_version', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (str(SCHEMA_VERSION),),
        )
        self.connection.commit()

    def close(self) -> None:
        self.connection.close()

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        if exc_type is None:
            self.connection.commit()
        else:
            self.connection.rollback()
        self.close()

    def create_run(self, provider: str, config: dict[str, Any]) -> int:
        cursor = self.connection.execute(
            "INSERT INTO runs(started_at, provider, config_json) VALUES(?, ?, ?)",
            (_now_iso(), provider, json.dumps(config, sort_keys=True)),
        )
        self.connection.commit()
        return int(cursor.lastrowid)

    def finish_run(
        self,
        run_id: int,
        *,
        generated_count: int,
        checked_count: int,
        error_count: int,
        status: str = "completed",
    ) -> None:
        self.connection.execute(
            """
            UPDATE runs
               SET completed_at=?, generated_count=?, checked_count=?,
                   error_count=?, status=?
             WHERE id=?
            """,
            (_now_iso(), generated_count, checked_count, error_count, status, run_id),
        )
        self.connection.commit()

    def insert_candidates(self, candidates: Iterable[Candidate], batch_size: int = 1_000) -> int:
        sql = """
            INSERT INTO candidates(
                domain, word, tld, pattern, source, category, pre_score,
                final_score, score_components, availability, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'unchecked', ?, ?)
            ON CONFLICT(domain) DO UPDATE SET
                word=excluded.word,
                tld=excluded.tld,
                pattern=excluded.pattern,
                source=excluded.source,
                category=excluded.category,
                final_score=(
                    candidates.final_score + (excluded.pre_score - candidates.pre_score)
                ),
                pre_score=excluded.pre_score,
                score_components=excluded.score_components,
                updated_at=excluded.updated_at
        """
        now = _now_iso()
        batch: list[tuple[Any, ...]] = []
        processed = 0
        for candidate in candidates:
            batch.append(
                (
                    candidate.domain,
                    candidate.word,
                    candidate.tld,
                    candidate.pattern.value,
                    candidate.source,
                    candidate.category,
                    candidate.pre_score,
                    candidate.pre_score,
                    json.dumps(candidate.score_components, sort_keys=True),
                    now,
                    now,
                )
            )
            if len(batch) >= batch_size:
                self.connection.executemany(sql, batch)
                processed += len(batch)
                batch.clear()
        if batch:
            self.connection.executemany(sql, batch)
            processed += len(batch)
        self.connection.commit()
        return processed

    def pending_candidates(
        self,
        *,
        min_score: float,
        limit: int,
        refresh_before: str | None = None,
        retry_errors: bool = True,
        retry_before: str | None = None,
    ) -> list[Candidate]:
        conditions = ["availability = ?"]
        parameters: list[Any] = [Availability.UNCHECKED.value]
        if retry_errors:
            conditions.append(
                "(availability IN (?, ?) AND (checked_at IS NULL OR checked_at < ?))"
            )
            parameters.extend(
                [
                    Availability.ERROR.value,
                    Availability.UNKNOWN.value,
                    retry_before or _now_iso(),
                ]
            )
        if refresh_before:
            conditions.append("(checked_at IS NOT NULL AND checked_at < ?)")
            parameters.append(refresh_before)
        where_check = " OR ".join(conditions)
        parameters.append(min_score)
        parameters.append(limit)

        rows = self.connection.execute(
            f"""
            SELECT domain, word, tld, pattern, source, category, pre_score,
                   score_components
              FROM candidates
             WHERE ({where_check}) AND pre_score >= ?
             ORDER BY pre_score DESC, domain ASC
             LIMIT ?
            """,
            parameters,
        ).fetchall()
        return [
            Candidate(
                domain=row["domain"],
                word=row["word"],
                tld=row["tld"],
                pattern=Pattern(row["pattern"]),
                source=row["source"],
                category=row["category"],
                pre_score=float(row["pre_score"]),
                score_components=json.loads(row["score_components"]),
            )
            for row in rows
        ]

    def apply_results(self, results: Sequence[AvailabilityResult]) -> None:
        if not results:
            return
        domains = [result.domain for result in results]
        placeholders = ",".join("?" for _ in domains)
        rows = self.connection.execute(
            f"SELECT domain, pre_score FROM candidates WHERE domain IN ({placeholders})",
            domains,
        ).fetchall()
        score_by_domain = {row["domain"]: float(row["pre_score"]) for row in rows}
        now = _now_iso()
        updates: list[tuple[Any, ...]] = []
        for result in results:
            pre_score = score_by_domain.get(result.domain, 0.0)
            updates.append(
                (
                    final_score(pre_score, result),
                    result.status.value,
                    result.provider,
                    int(result.authoritative),
                    result.price.registration,
                    result.price.renewal,
                    result.price.currency,
                    int(result.premium),
                    result.reason,
                    result.checked_at.isoformat(),
                    now,
                    result.domain,
                )
            )
        self.connection.executemany(
            """
            UPDATE candidates
               SET final_score=?, availability=?, provider=?, authoritative=?,
                   registration_price=?, renewal_price=?, currency=?, premium=?,
                   reason=?, checked_at=?, updated_at=?
             WHERE domain=?
            """,
            updates,
        )
        self.connection.commit()

    def count_candidates(self) -> int:
        row = self.connection.execute("SELECT COUNT(*) AS count FROM candidates").fetchone()
        return int(row["count"])

    def count_pending(self, min_score: float = 0.0) -> int:
        row = self.connection.execute(
            """
            SELECT COUNT(*) AS count
              FROM candidates
             WHERE availability IN ('unchecked', 'error', 'unknown')
               AND pre_score >= ?
            """,
            (min_score,),
        ).fetchone()
        return int(row["count"])

    def count_checkable(
        self,
        *,
        min_score: float,
        refresh_before: str | None = None,
        retry_errors: bool = True,
        retry_before: str | None = None,
    ) -> int:
        """Count candidates selectable by :meth:`pending_candidates`."""

        conditions = ["availability = ?"]
        parameters: list[Any] = [Availability.UNCHECKED.value]
        if retry_errors:
            conditions.append(
                "(availability IN (?, ?) AND (checked_at IS NULL OR checked_at < ?))"
            )
            parameters.extend(
                [
                    Availability.ERROR.value,
                    Availability.UNKNOWN.value,
                    retry_before or _now_iso(),
                ]
            )
        if refresh_before:
            conditions.append("(checked_at IS NOT NULL AND checked_at < ?)")
            parameters.append(refresh_before)
        parameters.append(min_score)

        row = self.connection.execute(
            f"""
            SELECT COUNT(*) AS count
              FROM candidates
             WHERE ({' OR '.join(conditions)}) AND pre_score >= ?
            """,
            parameters,
        ).fetchone()
        return int(row["count"])

    def get(self, domain: str) -> StoredCandidate | None:
        row = self.connection.execute(
            "SELECT * FROM candidates WHERE domain=?", (domain.lower(),)
        ).fetchone()
        return self._stored(row) if row else None

    def query_results(
        self,
        *,
        statuses: Sequence[Availability] | None = None,
        min_score: float = 0.0,
        tlds: Sequence[str] | None = None,
        limit: int | None = 100,
    ) -> list[StoredCandidate]:
        where = ["final_score >= ?"]
        parameters: list[Any] = [min_score]
        if statuses:
            placeholders = ",".join("?" for _ in statuses)
            where.append(f"availability IN ({placeholders})")
            parameters.extend(status.value for status in statuses)
        if tlds:
            normalized_tlds = [tld.lower().lstrip(".") for tld in tlds]
            placeholders = ",".join("?" for _ in normalized_tlds)
            where.append(f"tld IN ({placeholders})")
            parameters.extend(normalized_tlds)

        limit_clause = ""
        if limit is not None and limit > 0:
            limit_clause = " LIMIT ?"
            parameters.append(limit)

        rows = self.connection.execute(
            f"""
            SELECT * FROM candidates
             WHERE {' AND '.join(where)}
             ORDER BY final_score DESC, pre_score DESC, domain ASC
             {limit_clause}
            """,
            parameters,
        ).fetchall()
        return [self._stored(row) for row in rows]

    def stats(self) -> dict[str, Any]:
        totals = self.connection.execute(
            "SELECT COUNT(*) AS total, AVG(pre_score) AS avg_score FROM candidates"
        ).fetchone()
        by_status = self.connection.execute(
            """
            SELECT availability, COUNT(*) AS count
              FROM candidates
             GROUP BY availability
             ORDER BY count DESC
            """
        ).fetchall()
        by_tld = self.connection.execute(
            """
            SELECT tld, COUNT(*) AS count
              FROM candidates
             GROUP BY tld
             ORDER BY tld
            """
        ).fetchall()
        return {
            "database": str(self.path),
            "total": int(totals["total"]),
            "average_pre_score": round(float(totals["avg_score"] or 0.0), 2),
            "by_status": {row["availability"]: int(row["count"]) for row in by_status},
            "by_tld": {row["tld"]: int(row["count"]) for row in by_tld},
        }

    def reset_checks(self, statuses: Sequence[Availability] | None = None) -> int:
        parameters: list[Any] = []
        where = ""
        if statuses:
            placeholders = ",".join("?" for _ in statuses)
            where = f" WHERE availability IN ({placeholders})"
            parameters.extend(status.value for status in statuses)
        cursor = self.connection.execute(
            f"""
            UPDATE candidates
               SET final_score=pre_score, availability='unchecked', provider=NULL,
                   authoritative=0, registration_price=NULL, renewal_price=NULL,
                   currency=NULL, premium=0, reason=NULL, checked_at=NULL,
                   updated_at=?
             {where}
            """,
            [_now_iso(), *parameters],
        )
        self.connection.commit()
        return int(cursor.rowcount)

    @staticmethod
    def _stored(row: sqlite3.Row) -> StoredCandidate:
        return StoredCandidate(
            domain=row["domain"],
            word=row["word"],
            tld=row["tld"],
            pattern=row["pattern"],
            source=row["source"],
            category=row["category"],
            pre_score=float(row["pre_score"]),
            final_score=float(row["final_score"]),
            score_components=json.loads(row["score_components"]),
            availability=Availability(row["availability"]),
            provider=row["provider"],
            authoritative=bool(row["authoritative"]),
            registration_price=row["registration_price"],
            renewal_price=row["renewal_price"],
            currency=row["currency"],
            premium=bool(row["premium"]),
            reason=row["reason"],
            checked_at=row["checked_at"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
