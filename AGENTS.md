# AGENTS.md

## Purpose

AI Domain Scout generates, scores, checks, persists, and exports AI-related domain candidates.

## Safe operating rules

- Never register or purchase a domain automatically.
- Treat availability and price as time-sensitive; recheck immediately before acquisition.
- Prefer `--dry-run` until provider credentials and scan scope are verified.
- Never commit `.env`, API keys, SQLite databases, exports, or generated credentials.
- Use bounded concurrency and honor provider terms, quotas, and rate limits.
- Treat RDAP absence only as preliminary evidence, not authoritative availability.

## Machine-friendly commands

```bash
# Inspect supported providers
aidomains providers

# Generate and rank without network calls
aidomains scan --source curated --dry-run --min-score 70 --show 50

# Explain a score
aidomains explain legalai.com

# Show persisted results
aidomains results --status available --min-score 70 --limit 100

# Export structured results
aidomains export results.jsonl --format jsonl --status available
```

## Development verification

```bash
python -m pytest -q
python -m compileall -q src
python -m aidomains --help
```

## Repository boundaries

- Source code lives in `src/aidomains/`.
- Provider integrations live in `src/aidomains/providers/`.
- Tests must mock external provider responses.
- Do not make live registrar calls in CI.
- Keep scoring explainable and deterministic.
