from __future__ import annotations

import asyncio
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated
from urllib.parse import urlparse

import typer
from rich.console import Console
from rich.panel import Panel
from rich.progress import BarColumn, Progress, SpinnerColumn, TaskProgressColumn, TextColumn
from rich.table import Table

from . import __version__
from .config import default_database_path, load_env_file
from .database import DomainDatabase
from .exporters import export_results
from .generator import (
    CandidateGenerationError,
    generate_candidates,
    normalize_patterns,
    normalize_tlds,
)
from .lexicon import curated_words
from .models import Availability, AvailabilityResult, Candidate, Pattern, StoredCandidate, WordEntry
from .pipeline import CheckSummary, check_database, check_explicit_domains
from .providers import ProviderConfigurationError, create_provider, provider_statuses
from .scoring import candidate_from_word, investment_band, score_summary
from .words import WordSourceError, collect_words

app = typer.Typer(
    name="aidomains",
    help="Generate, rank, check, and export AI-related domain acquisition candidates.",
    no_args_is_help=True,
    add_completion=False,
)
console = Console()
_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"AI Domain Scout {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    env_file: Annotated[
        Path | None,
        typer.Option(
            "--env-file",
            help="Load registrar credentials from this KEY=VALUE file. Defaults to ./.env when present.",
        ),
    ] = None,
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_version_callback,
            is_eager=True,
            help="Show the installed version and exit.",
        ),
    ] = False,
) -> None:
    try:
        load_env_file(env_file)
    except FileNotFoundError as exc:
        raise typer.BadParameter(str(exc), param_hint="--env-file") from exc


def _normalize_domain(raw: str) -> str:
    value = raw.strip().lower().rstrip(".")
    if "://" in value:
        value = urlparse(value).hostname or ""
    value = value.split("/", 1)[0]
    try:
        value = value.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise typer.BadParameter(f"Invalid internationalized domain: {raw}") from exc
    labels = value.split(".")
    if (
        len(value) > 253
        or len(labels) < 2
        or len(labels[-1]) < 2
        or any(not _LABEL_RE.fullmatch(label) for label in labels)
    ):
        raise typer.BadParameter(f"Invalid fully-qualified domain: {raw}")
    return value


def _parse_statuses(values: list[str] | None, *, default_available: bool = True) -> list[Availability] | None:
    if not values:
        if not default_available:
            return None
        return [
            Availability.AVAILABLE,
            Availability.POSSIBLY_AVAILABLE,
            Availability.PREMIUM,
        ]
    if any(value.lower() == "all" for value in values):
        return None
    parsed: list[Availability] = []
    for value in values:
        try:
            status = Availability(value.strip().lower())
        except ValueError as exc:
            valid = ", ".join(item.value for item in Availability)
            raise typer.BadParameter(f"Unknown status {value!r}. Valid: {valid}, all") from exc
        if status not in parsed:
            parsed.append(status)
    return parsed


def _money(value: float | None, currency: str | None) -> str:
    if value is None:
        return "—"
    symbol = "$" if currency == "USD" else f"{currency or ''} "
    return f"{symbol}{value:,.2f}"


def _show_rdap_warning() -> None:
    console.print(
        Panel(
            "RDAP is a preliminary, credential-free screen. A 404 is stored as "
            "possibly_available and must be verified with a registrar before purchase.",
            title="Availability confidence",
        )
    )


def _render_candidates(rows: list[StoredCandidate], *, title: str, limit: int | None = None) -> None:
    shown = rows if limit is None else rows[:limit]
    table = Table(title=title, show_lines=False)
    table.add_column("#", justify="right", style="dim")
    table.add_column("Domain", no_wrap=True)
    table.add_column("Score", justify="right")
    table.add_column("Band")
    table.add_column("Status")
    table.add_column("Premium")
    table.add_column("Verified")
    table.add_column("Register")
    table.add_column("Renew")
    table.add_column("Category")
    table.add_column("Pattern")
    for index, row in enumerate(shown, start=1):
        table.add_row(
            str(index),
            row.domain,
            f"{row.final_score:.1f}",
            investment_band(row.final_score),
            row.availability.value,
            "yes" if row.premium else "no",
            "yes" if row.authoritative else "no",
            _money(row.registration_price, row.currency),
            _money(row.renewal_price, row.currency),
            row.category,
            row.pattern,
        )
    console.print(table)
    if not shown:
        console.print("No matching candidates.")


def _render_live_results(results: list[AvailabilityResult], *, title: str) -> None:
    table = Table(title=title)
    table.add_column("Domain")
    table.add_column("Status")
    table.add_column("Premium")
    table.add_column("Verified")
    table.add_column("Provider")
    table.add_column("Register")
    table.add_column("Renew")
    table.add_column("Reason")
    for result in results:
        table.add_row(
            result.domain,
            result.status.value,
            "yes" if result.premium else "no",
            "yes" if result.authoritative else "no",
            result.provider,
            _money(result.price.registration, result.price.currency),
            _money(result.price.renewal, result.price.currency),
            result.reason or "—",
        )
    console.print(table)


@app.command()
def scan(
    source: Annotated[
        list[str] | None,
        typer.Option(
            "--source",
            "-s",
            help="Word source: auto, curated, system, wordfreq, or file. Repeatable.",
        ),
    ] = None,
    word_file: Annotated[
        list[Path] | None,
        typer.Option("--word-file", "-w", help="Plain/CSV/TSV word file. Repeatable."),
    ] = None,
    word_limit: Annotated[
        int,
        typer.Option("--word-limit", min=1, help="Maximum words loaded from wordfreq/system."),
    ] = 50_000,
    min_word_length: Annotated[int, typer.Option("--min-word-length", min=1, max=50)] = 3,
    max_word_length: Annotated[int, typer.Option("--max-word-length", min=1, max=61)] = 18,
    include_stopwords: Annotated[
        bool, typer.Option("--include-stopwords", help="Retain common function words.")
    ] = False,
    pattern: Annotated[
        list[str] | None,
        typer.Option(
            "--pattern",
            "-p",
            help="Combination pattern: suffix=wordai, prefix=aiword. Repeatable.",
        ),
    ] = None,
    tld: Annotated[
        list[str] | None,
        typer.Option("--tld", "-t", help="TLD without the dot. Repeatable."),
    ] = None,
    min_score: Annotated[
        float,
        typer.Option("--min-score", min=0.0, max=100.0, help="Minimum local acquisition score."),
    ] = 60.0,
    max_checks: Annotated[
        int,
        typer.Option(
            "--max-checks",
            min=0,
            help="Maximum registrar checks this run. Use 0 for every queued candidate.",
        ),
    ] = 5_000,
    provider_name: Annotated[
        str,
        typer.Option(
            "--provider",
            help="auto, cloudflare, namecheap, godaddy, or rdap.",
        ),
    ] = "auto",
    concurrency: Annotated[int, typer.Option("--concurrency", min=1, max=100)] = 5,
    requests_per_second: Annotated[
        float | None,
        typer.Option(
            "--requests-per-second",
            min=0.01,
            help="Override the provider's conservative request rate.",
        ),
    ] = None,
    timeout: Annotated[float, typer.Option("--timeout", min=1.0, max=300.0)] = 25.0,
    refresh_hours: Annotated[
        float | None,
        typer.Option(
            "--refresh-hours",
            min=0.0,
            help="Recheck results older than this many hours.",
        ),
    ] = None,
    retry_errors: Annotated[
        bool,
        typer.Option("--retry-errors/--no-retry-errors", help="Retry prior unknown/error results."),
    ] = True,
    database_path: Annotated[
        Path,
        typer.Option("--db", help="SQLite database path."),
    ] = default_database_path(),
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Generate/rank candidates without network checks."),
    ] = False,
    export_path: Annotated[
        Path | None,
        typer.Option("--export", help="Export ranked available results to CSV or JSONL."),
    ] = None,
    show: Annotated[int, typer.Option("--show", min=0, max=500)] = 25,
) -> None:
    """Generate combinations, score them locally, and check the strongest domains."""

    sources = source or ["auto"]
    word_files = word_file or []
    raw_patterns = pattern or ["suffix", "prefix"]
    raw_tlds = tld or ["com", "dev", "org"]
    if min_word_length > max_word_length:
        raise typer.BadParameter("--min-word-length cannot exceed --max-word-length")

    try:
        patterns = normalize_patterns(raw_patterns)
        tlds = normalize_tlds(raw_tlds)
    except CandidateGenerationError as exc:
        raise typer.BadParameter(str(exc), param_hint="--pattern/--tld") from exc

    provider = None
    provider_label = "dry-run"
    if not dry_run:
        try:
            provider = create_provider(
                provider_name,
                requests_per_second=requests_per_second,
                timeout=timeout,
            )
        except ProviderConfigurationError as exc:
            raise typer.BadParameter(str(exc), param_hint="--provider") from exc
        provider_label = provider.name
        if provider.name == "rdap":
            _show_rdap_warning()

    try:
        words = collect_words(
            sources,
            word_files=word_files,
            word_limit=word_limit,
            min_length=min_word_length,
            max_length=max_word_length,
            include_stopwords=include_stopwords,
        )
    except WordSourceError as exc:
        raise typer.BadParameter(str(exc), param_hint="--source") from exc

    estimated = len(words) * len(patterns) * len(tlds)
    console.print(
        f"Loaded [bold]{len(words):,}[/bold] unique words; evaluating up to "
        f"[bold]{estimated:,}[/bold] combinations."
    )

    generated_count = 0
    checked_count = 0
    error_count = 0
    run_id: int | None = None

    with DomainDatabase(database_path) as database:
        before = database.count_candidates()
        candidate_iter = generate_candidates(
            words,
            tlds=tlds,
            patterns=patterns,
            min_score=min_score,
        )

        with Progress(
            SpinnerColumn(),
            TextColumn("{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            console=console,
        ) as progress:
            task_id = progress.add_task("Generating and scoring", total=estimated)

            def tracked_candidates():
                nonlocal generated_count
                for candidate in candidate_iter:
                    generated_count += 1
                    progress.advance(task_id, 1)
                    yield candidate
                # Candidates below the score threshold are intentionally not yielded.
                progress.update(task_id, completed=estimated)

            database.insert_candidates(tracked_candidates())

        after = database.count_candidates()
        console.print(
            f"Stored [bold]{generated_count:,}[/bold] qualifying combinations "
            f"([bold]{after - before:,}[/bold] new) in {database.path}."
        )

        config = {
            "sources": sources,
            "word_files": [str(path) for path in word_files],
            "word_limit": word_limit,
            "patterns": [item.value for item in patterns],
            "tlds": list(tlds),
            "min_score": min_score,
            "max_checks": max_checks,
            "provider": provider_label,
            "concurrency": concurrency,
            "requests_per_second": requests_per_second,
        }
        run_id = database.create_run(provider_label, config)

        if provider is not None:
            refresh_before = None
            if refresh_hours is not None:
                refresh_before = (
                    datetime.now(UTC) - timedelta(hours=refresh_hours)
                ).isoformat()

            queued = database.count_checkable(
                min_score=min_score,
                refresh_before=refresh_before,
                retry_errors=retry_errors,
            )
            target = queued if max_checks == 0 else min(queued, max_checks)
            with Progress(
                SpinnerColumn(),
                TextColumn("{task.description}"),
                BarColumn(),
                TaskProgressColumn(),
                console=console,
            ) as progress:
                task_id = progress.add_task(
                    f"Checking with {provider.name}", total=max(1, target)
                )
                last_attempted = 0

                def on_progress(summary: CheckSummary, _: list[AvailabilityResult]) -> None:
                    nonlocal last_attempted, checked_count, error_count
                    checked_count = summary.attempted
                    error_count = summary.errors
                    delta = summary.attempted - last_attempted
                    last_attempted = summary.attempted
                    progress.advance(task_id, delta)
                    progress.update(
                        task_id,
                        description=(
                            f"Checking with {provider.name}: "
                            f"{summary.available} available, "
                            f"{summary.possibly_available} possible, {summary.errors} errors"
                        ),
                    )

                async def execute_checks() -> CheckSummary:
                    async with provider:
                        return await check_database(
                            database,
                            provider,
                            min_score=min_score,
                            max_checks=max_checks,
                            concurrency=concurrency,
                            refresh_before=refresh_before,
                            retry_errors=retry_errors,
                            progress=on_progress,
                        )

                try:
                    summary = asyncio.run(execute_checks())
                except KeyboardInterrupt:
                    database.finish_run(
                        run_id,
                        generated_count=generated_count,
                        checked_count=checked_count,
                        error_count=error_count,
                        status="interrupted",
                    )
                    console.print("Scan interrupted. Completed results are already saved; rerun to resume.")
                    raise typer.Exit(130)
                except Exception:
                    database.finish_run(
                        run_id,
                        generated_count=generated_count,
                        checked_count=checked_count,
                        error_count=error_count,
                        status="failed",
                    )
                    raise
                checked_count = summary.attempted
                error_count = summary.errors

        database.finish_run(
            run_id,
            generated_count=generated_count,
            checked_count=checked_count,
            error_count=error_count,
        )

        result_statuses = (
            [Availability.UNCHECKED]
            if dry_run
            else [
                Availability.AVAILABLE,
                Availability.POSSIBLY_AVAILABLE,
                Availability.PREMIUM,
            ]
        )
        ranked = database.query_results(
            statuses=result_statuses,
            min_score=min_score,
            limit=None if export_path else max(show, 1),
        )
        if show:
            title = (
                "Highest-ranked unchecked candidates"
                if dry_run
                else "Highest-ranked acquisition candidates"
            )
            _render_candidates(ranked, title=title, limit=show)
        if export_path:
            output = export_results(ranked, export_path)
            console.print(f"Exported [bold]{len(ranked):,}[/bold] rows to {output}")


@app.command("check")
def check_domains(
    domains: Annotated[list[str], typer.Argument(help="One or more fully-qualified domains.")],
    provider_name: Annotated[str, typer.Option("--provider")] = "auto",
    concurrency: Annotated[int, typer.Option("--concurrency", min=1, max=100)] = 5,
    requests_per_second: Annotated[
        float | None, typer.Option("--requests-per-second", min=0.01)
    ] = None,
    timeout: Annotated[float, typer.Option("--timeout", min=1.0, max=300.0)] = 25.0,
    save: Annotated[
        bool, typer.Option("--save/--no-save", help="Persist recognizable aiword/wordai domains.")
    ] = True,
    database_path: Annotated[Path, typer.Option("--db")] = default_database_path(),
) -> None:
    """Check specific domains immediately."""

    normalized = [_normalize_domain(domain) for domain in domains]
    try:
        provider = create_provider(
            provider_name,
            requests_per_second=requests_per_second,
            timeout=timeout,
        )
    except ProviderConfigurationError as exc:
        raise typer.BadParameter(str(exc), param_hint="--provider") from exc
    if provider.name == "rdap":
        _show_rdap_warning()

    async def execute() -> list[AvailabilityResult]:
        async with provider:
            return await check_explicit_domains(provider, normalized, concurrency=concurrency)

    results = asyncio.run(execute())
    _render_live_results(results, title=f"Availability via {provider.name}")

    if save:
        candidates: list[Candidate] = []
        known = curated_words()
        for domain in normalized:
            sld, tld = domain.rsplit(".", 1)
            if sld.endswith("ai") and len(sld) > 2:
                pattern = Pattern.SUFFIX
                word = sld[:-2]
            elif sld.startswith("ai") and len(sld) > 2:
                pattern = Pattern.PREFIX
                word = sld[2:]
            else:
                continue
            entry = known.get(word) or WordEntry(
                word=word,
                source="explicit",
                quality=0.55,
                category="general",
                commercial_weight=0.0,
            )
            candidate = candidate_from_word(entry, tld, pattern)
            if candidate.domain == domain:
                candidates.append(candidate)

        if candidates:
            with DomainDatabase(database_path) as database:
                database.insert_candidates(candidates)
                result_domains = {candidate.domain for candidate in candidates}
                database.apply_results(
                    [result for result in results if result.domain in result_domains]
                )
            console.print(f"Saved {len(candidates)} AI-pattern domain result(s) to {database_path}.")


@app.command("results")
def results_command(
    status: Annotated[
        list[str] | None,
        typer.Option("--status", help="Repeatable status filter, or 'all'."),
    ] = None,
    min_score: Annotated[float, typer.Option("--min-score", min=0.0, max=100.0)] = 0.0,
    tld: Annotated[list[str] | None, typer.Option("--tld", "-t")] = None,
    limit: Annotated[int, typer.Option("--limit", min=1, max=100_000)] = 100,
    database_path: Annotated[Path, typer.Option("--db")] = default_database_path(),
) -> None:
    """Show ranked results already stored in SQLite."""

    statuses = _parse_statuses(status)
    with DomainDatabase(database_path) as database:
        rows = database.query_results(
            statuses=statuses,
            min_score=min_score,
            tlds=tld,
            limit=limit,
        )
    _render_candidates(rows, title="AI domain results")


@app.command("export")
def export_command(
    output: Annotated[Path, typer.Argument(help="Destination .csv or .jsonl file.")],
    status: Annotated[
        list[str] | None,
        typer.Option("--status", help="Repeatable status filter, or 'all'."),
    ] = None,
    min_score: Annotated[float, typer.Option("--min-score", min=0.0, max=100.0)] = 0.0,
    tld: Annotated[list[str] | None, typer.Option("--tld", "-t")] = None,
    limit: Annotated[
        int,
        typer.Option("--limit", min=0, help="Maximum rows; 0 exports all matching rows."),
    ] = 0,
    format_name: Annotated[str | None, typer.Option("--format", help="csv or jsonl.")] = None,
    database_path: Annotated[Path, typer.Option("--db")] = default_database_path(),
) -> None:
    """Export acquisition candidates for spreadsheet review or automation."""

    statuses = _parse_statuses(status)
    with DomainDatabase(database_path) as database:
        rows = database.query_results(
            statuses=statuses,
            min_score=min_score,
            tlds=tld,
            limit=None if limit == 0 else limit,
        )
    try:
        path = export_results(rows, output, format_name)
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--format") from exc
    console.print(f"Exported [bold]{len(rows):,}[/bold] rows to {path}")


@app.command("explain")
def explain_command(
    domain: Annotated[str, typer.Argument()],
    as_json: Annotated[bool, typer.Option("--json")] = False,
    database_path: Annotated[Path, typer.Option("--db")] = default_database_path(),
) -> None:
    """Explain why a candidate received its score."""

    normalized = _normalize_domain(domain)
    with DomainDatabase(database_path) as database:
        row = database.get(normalized)
    if row is None:
        console.print(f"Domain not found in database: {normalized}")
        raise typer.Exit(1)

    payload = {
        "domain": row.domain,
        "pre_score": row.pre_score,
        "final_score": row.final_score,
        "band": investment_band(row.final_score),
        "availability": row.availability.value,
        "authoritative": row.authoritative,
        "provider": row.provider,
        "registration_price": row.registration_price,
        "renewal_price": row.renewal_price,
        "currency": row.currency,
        "premium": row.premium,
        "reason": row.reason,
        "score_summary": score_summary(row.score_components),
        "score_components": row.score_components,
    }
    if as_json:
        console.print_json(json.dumps(payload))
        return

    console.print(Panel(f"[bold]{row.domain}[/bold]", title="Score explanation"))
    table = Table(show_header=True)
    table.add_column("Field")
    table.add_column("Value")
    table.add_row("Pre-price score", f"{row.pre_score:.2f}")
    table.add_row("Final score", f"{row.final_score:.2f} ({investment_band(row.final_score)})")
    table.add_row("Availability", row.availability.value)
    table.add_row("Authoritative", "yes" if row.authoritative else "no")
    table.add_row("Provider", row.provider or "—")
    table.add_row("Registration", _money(row.registration_price, row.currency))
    table.add_row("Renewal", _money(row.renewal_price, row.currency))
    table.add_row("Reason", row.reason or "—")
    for key, value in sorted(row.score_components.items()):
        table.add_row(f"score.{key}", json.dumps(value) if isinstance(value, (dict, list)) else str(value))
    console.print(table)


@app.command("stats")
def stats_command(
    database_path: Annotated[Path, typer.Option("--db")] = default_database_path(),
) -> None:
    """Show database coverage and availability counts."""

    with DomainDatabase(database_path) as database:
        stats = database.stats()
    table = Table(title="AI Domain Scout database")
    table.add_column("Metric")
    table.add_column("Value", justify="right")
    table.add_row("Database", stats["database"])
    table.add_row("Candidates", f"{stats['total']:,}")
    table.add_row("Average pre-score", f"{stats['average_pre_score']:.2f}")
    for status, count in stats["by_status"].items():
        table.add_row(f"status.{status}", f"{count:,}")
    for tld, count in stats["by_tld"].items():
        table.add_row(f"tld.{tld}", f"{count:,}")
    console.print(table)


@app.command("providers")
def providers_command() -> None:
    """Show which availability backends are ready from environment variables."""

    table = Table(title="Availability providers")
    table.add_column("Provider")
    table.add_column("Configured")
    table.add_column("Authoritative")
    table.add_column("Batch")
    table.add_column("Missing configuration")
    for status in provider_statuses():
        table.add_row(
            status.name,
            "yes" if status.configured else "no",
            "yes" if status.authoritative else "preliminary",
            str(status.batch_size),
            ", ".join(status.missing) or "—",
        )
    console.print(table)


@app.command("reset")
def reset_command(
    status: Annotated[
        list[str] | None,
        typer.Option("--status", help="Statuses to reset; omit to reset every check."),
    ] = None,
    yes: Annotated[bool, typer.Option("--yes", help="Required safety acknowledgement.")] = False,
    database_path: Annotated[Path, typer.Option("--db")] = default_database_path(),
) -> None:
    """Reset selected availability checks so a later scan rechecks them."""

    if not yes:
        console.print("Refusing to reset checks without --yes.")
        raise typer.Exit(2)
    statuses = _parse_statuses(status, default_available=False)
    with DomainDatabase(database_path) as database:
        changed = database.reset_checks(statuses)
    console.print(f"Reset [bold]{changed:,}[/bold] candidate checks.")
