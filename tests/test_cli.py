from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from aidomains.cli import app

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert "AI Domain Scout 0.1.0" in result.output


def test_help_lists_primary_commands() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "scan" in result.output
    assert "check" in result.output
    assert "export" in result.output


def test_dry_run_generates_and_displays_unchecked_candidates(tmp_path: Path) -> None:
    database = tmp_path / "domains.sqlite3"
    result = runner.invoke(
        app,
        [
            "scan",
            "--source",
            "curated",
            "--dry-run",
            "--min-score",
            "80",
            "--show",
            "3",
            "--db",
            str(database),
        ],
    )

    assert result.exit_code == 0, result.output
    assert database.exists()
    assert "Highest-ranked unchecked candidates" in result.output
    assert ".com" in result.output or ".dev" in result.output or ".org" in result.output


def test_invalid_pattern_fails_before_scanning(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        [
            "scan",
            "--source",
            "curated",
            "--pattern",
            "middle",
            "--dry-run",
            "--db",
            str(tmp_path / "domains.sqlite3"),
        ],
    )
    assert result.exit_code != 0
    assert "Invalid pattern" in result.output


def test_check_rejects_invalid_domain_label() -> None:
    result = runner.invoke(app, ["check", "example.-com", "--provider", "rdap"])
    assert result.exit_code != 0
    assert "Invalid fully-qualified domain" in result.output


def test_scan_end_to_end_with_mocked_registrar(
    tmp_path: Path,
    monkeypatch,
) -> None:
    from aidomains.models import Availability, AvailabilityResult, Price

    class FakeRegistrar:
        name = "fake"
        max_batch_size = 20

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def check(self, domains):
            return [
                AvailabilityResult(
                    domain=domain,
                    status=Availability.AVAILABLE,
                    provider=self.name,
                    authoritative=True,
                    price=Price(registration=9.99, renewal=12.99, currency="USD"),
                )
                for domain in domains
            ]

        def error_results(self, domains, reason):
            return [
                AvailabilityResult(
                    domain=domain,
                    status=Availability.ERROR,
                    provider=self.name,
                    authoritative=False,
                    reason=reason,
                )
                for domain in domains
            ]

    monkeypatch.setattr("aidomains.cli.create_provider", lambda *args, **kwargs: FakeRegistrar())
    words = tmp_path / "words.txt"
    words.write_text("juricratic\n", encoding="utf-8")
    database = tmp_path / "domains.sqlite3"

    result = runner.invoke(
        app,
        [
            "scan",
            "--source",
            "file",
            "--word-file",
            str(words),
            "--pattern",
            "suffix",
            "--tld",
            "com",
            "--min-score",
            "0",
            "--max-checks",
            "1",
            "--provider",
            "fake",
            "--show",
            "1",
            "--db",
            str(database),
        ],
    )

    assert result.exit_code == 0, result.output
    assert "juricraticai.com" in result.output
    assert "available" in result.output

    from aidomains.database import DomainDatabase

    with DomainDatabase(database) as stored:
        candidate = stored.get("juricraticai.com")
    assert candidate is not None
    assert candidate.registration_price == 9.99
    assert candidate.renewal_price == 12.99
